"""Skills inside the whole app before the joiner has joined them, and a small company to look at.

    python -m tests.crew_skills_fake --port 18791 [--many 0|5|200] [--one]

``wire`` does what the lines under "For the joiner" do, for as long as they are not in the files. The model is a script: it opens the skill,
reads every file, and writes each part of the result from the lines it read. Every name and figure is invented.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

from CortexOS.crew import (
    bots,
    company_app,
    helper_chat,
    policy,
    shared,
    signin,
    skills_routes,
    skills_store,
)
from CortexOS.crew.llm import LLMResult, ToolCall
from tests.crew_netie_fake import SPACE, Model, call

STYLE = '  <link rel="stylesheet" href="/co-skills.css" />\n</head>'
SCRIPT = '  <script src="/co-skills.js"></script>\n</body>'
RAIL = '    <a href="#/skills" data-page="skills" class="rail__extra"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 5.500h9.500l4.500 4.500v8.500H5zM14.500 5.500V10H19M8 11h4M8 14.500h7" /></svg><span>Skills</span></a>\n'
SEEN = {"skill_use": shared.THREAD, "skill_find": shared.THREAD, "skill_check": shared.THREAD, "skill_suggest": shared.COMPANY}


def wire(app: Any, patch: Any, folder: Path) -> None:
    """The joiner's lines, one for one."""
    crew = app.state.crew
    # company_app.py
    patch.setattr(company_app, "TOOL_NAMES", company_app.TOOL_NAMES | skills_store.TOOL_NAMES)
    plain_do = company_app._do
    patch.setattr(company_app, "_do", lambda name, args, who: skills_store.run_tool(name, args, who) if name in skills_store.TOOL_NAMES else plain_do(name, args, who))
    app.include_router(skills_routes.build_skills_router(crew))
    # policy.py, shared.py, signin.py
    patch.setattr(policy, "INTERNAL_TOOLS", policy.INTERNAL_TOOLS | skills_store.TOOL_NAMES)
    patch.setattr(shared, "SEEN_BY", {**shared.SEEN_BY, **SEEN})
    patch.setattr(signin, "PARTS", (*signin.PARTS, "/crew/skills"))
    patch.setattr(helper_chat, "_DID", {**helper_chat._DID, **HELPER_CHAT})
    # runtime.py: the end of _toolspecs, and the line after bots.fit_manager
    specs = type(crew.runtime)._toolspecs
    patch.setattr(type(crew.runtime), "_toolspecs", lambda self, is_manager, row=None: skills_store.fit_specs(specs(self, is_manager, row), row, is_manager))
    fit, history = bots.fit_manager, type(crew.runtime)._manager_history

    def fit_manager(messages: list[dict[str, Any]], store: Any, mem: Any, space_id: str) -> None:
        fit(messages, store, mem, space_id)
        messages.append({"role": "user", "content": next((str(m["content"]) for m in reversed(history(crew.runtime, space_id)) if m["role"] == "user"), "")})
        skills_store.fit_prompt(messages, space_id)
        messages.pop()

    patch.setattr(bots, "fit_manager", fit_manager)
    # server.py: the desk's own POST /crew/skills is not for a customer's copy
    from fastapi import HTTPException

    async def not_here() -> None:
        raise HTTPException(404, "Not Found")

    app.post("/crew/skills")(not_here)
    app.router.routes.insert(0, app.router.routes.pop())

    # app.html and server.py
    ui = folder / "ui"
    if not ui.exists():
        shutil.copytree(crew.settings.ui_dir, ui)
        html = (ui / "app.html").read_text(encoding="utf-8")
        if "co-skills.js" not in html:
            html = html.replace("</head>", STYLE, 1).replace("</body>", SCRIPT, 1).replace('    <a href="#/trail"', RAIL + '    <a href="#/trail"', 1)
            (ui / "app.html").write_text(html, encoding="utf-8")
        object.__setattr__(crew.settings, "ui_dir", ui)
    from fastapi.responses import FileResponse

    for name, media in (("co-skills.js", "text/javascript"), ("co-skills.css", "text/css")):
        if not any(getattr(r, "path", "") == f"/{name}" for r in app.routes):
            app.get(f"/{name}")(lambda name=name, media=media: FileResponse(ui / name, media_type=media))


HELPER_CHAT = {
    "skill_use": ("Opened a skill", False), "skill_find": ("Looked through its skills", False), "skill_check": ("Had the result checked", True), "skill_suggest": ("Proposed a change to a skill", True),
}  # fmt: skip


class Scripted(Model):
    """The app's scripted model, and for a try a worker that really follows the page: open, read all, write each part from what it read."""

    def __init__(self) -> None:
        super().__init__()
        self.first: list[Any] = []  # steps a try takes before it opens anything
        self.wrong = ""  # a line it adds that nobody told it
        self.leave_out = ""  # a part it forgets
        self.reads = True  # what the second reader answers
        self.look_wrong: dict[int, str] = {}

    async def __call__(self, model: str, messages: list[dict[str, Any]], *, tools: Any = None, **more: Any) -> LLMResult:
        system = str(messages[0]["content"])
        if system.startswith("You check the work of somebody else"):
            self.calls.append({"system": system, "messages": [dict(m) for m in messages], "tools": []})
            if not self.reads:
                raise TimeoutError("nobody there")
            asked = json.loads(messages[1]["content"])["check"]
            return LLMResult(text=json.dumps({"checks": [{"n": c["n"], "ok": c["n"] not in self.look_wrong, "why": self.look_wrong.get(c["n"], "It is there.")} for c in asked]}), prompt_tokens=300, completion_tokens=80, model=model)
        if "asks for the skill" in str(messages[1]["content"]) and str(messages[-1 if len(messages) == 3 else 2]["content"]).startswith("/") and not self.room:
            return self._work(model, messages, tools)
        return await super().__call__(model, messages, tools=tools, **more)

    def _work(self, model: str, messages: list[dict[str, Any]], tools: Any) -> LLMResult:
        self.calls.append({"system": str(messages[0]["content"]), "messages": [dict(m) for m in messages], "tools": [t["function"]["name"] for t in tools or []]})
        used = {"prompt_tokens": 900, "completion_tokens": 120, "model": model}
        turn = sum(m["role"] == "assistant" for m in messages)
        said = str(messages[2]["content"])
        slug = said.split()[0].lstrip("/")
        files = [f.strip() for f in said.split("Files added: ")[1].split(", ")] if "Files added: " in said else []
        if turn == 0:
            return LLMResult(tool_calls=[call("skill_use", name=slug)], **used)
        if turn == 1 and (self.first or files):
            return LLMResult(tool_calls=[*self.first, *(ToolCall(id=f"r{n}", name="ws_read", args={"path": f}) for n, f in enumerate(files))], **used)
        page = next(str(m["content"]) for m in messages if m["role"] == "tool" and "<skill_page>" in str(m["content"]))
        read = [str(m["content"]) for m in messages if m["role"] == "tool" and str(m["content"]).startswith("# ")]
        lines = [ln.strip() for text in read for ln in text.split("\n")[1:] if ln.strip()] or [said.split(" ", 1)[1].split("\n")[0]]
        want = page.split("## What the result looks like")[1].split("\n## ")[0] if "## What the result looks like" in page else ""
        names = [n for n in re.findall(r"^- ([^:\n]{1,60})(?::|$)", want, re.M) if not n.startswith("At most")]
        out = []
        for n, name in enumerate(x for x in names if x != self.leave_out):
            out.append(f"## {name}\n\n{lines[n % len(lines)][:240]}")
        if self.wrong:
            out.append(self.wrong)
        return LLMResult(text="\n\n".join(out) or "Done.", **used)


# -- a small company to look at ----------------------------------------------------------------------------


def fill(http: Any, many: int) -> None:
    """Helpers, skills in every state, and one finished job. Through the routes, as a person would."""
    ids = {}
    for name, kind in (("Sales", "sales"), ("Accounts", "accounts"), ("Marketing", "marketing"), ("Inbox", "inbox"), ("Operations", "operations")):
        ids[name] = http.post("/crew/bots", json={"name": name, "kind": kind, "job": ""}).json()["id"]
    if not many:
        return
    take = {"quotation": ["Sales"], "weekly-report": ["Operations", "netie"], "follow-up": ["Sales", "Accounts"], "minutes": ["netie"], "weekday-series": []}
    for name, who in take.items():
        made = http.post(f"/crew/skills/ready/{name}").json()
        for w in who:
            res = http.put(f"/crew/skills/{made['id']}/on", json={"helper": ids.get(w, w), "on": True})
            if res.status_code == 409:
                http.put(f"/crew/skills/{made['id']}/on", json={"helper": ids.get(w, w), "on": True, "knows_missing": res.json()["detail"]["missing"]})
    store = skills_store.current()
    for row in store.rows("SELECT id, slug FROM skills"):
        good, bad = {"quotation": (13, 2), "weekly-report": (6, 0), "follow-up": (3, 1), "minutes": (31, 3)}.get(row["slug"], (0, 0))
        for n in range(good + bad):
            store.used(row["id"], 1, f"old-{n}", n, "Sales")
            store.judge(store.rows("SELECT id FROM uses ORDER BY rowid DESC LIMIT 1")[0]["id"], "corrected" if n in {4, 11, 20}.intersection(range(good + bad)) and bad else "worked", "person")
    things = ["Stock note", "Delivery plan", "Price letter", "Site visit", "Thank-you mail", "Shop sign", "Return form", "Training sheet", "Menu change", "Opening list"]
    where = ["the shop", "the warehouse", "new customers", "the north branch", "schools", "Friday", "the website", "the van", "old customers", "the yard"]
    for n in range(max(0, many - len(take))):
        made = http.post("/crew/skills/new", json={"parts": {"title": f"{things[n % 10]} for {where[(n // 10) % 10]}" + (f" {n // 100 + 1}" if n >= 100 else ""), "what": f"Writes the {things[n % 10].lower()} the way we like it, with a short list at the end.", "steps": ["Read what is there.", "Write it.", "Look at it once more."], "result": ["Text", "List"]}}).json()
        if n % 3 == 0:
            http.put(f"/crew/skills/{made['id']}/on", json={"helper": list(ids.values())[n % 5], "on": True})


def main() -> None:
    import argparse
    import tempfile

    import pytest

    from tests.crew_joined import Joined

    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--many", type=int, default=5)
    ap.add_argument("--one", action="store_true", help="one person, no sign-in")
    got = ap.parse_args()
    patch = pytest.MonkeyPatch()
    with tempfile.TemporaryDirectory() as tmp:
        app = joined(Joined, Path(tmp) / "data", patch, people=not got.one)
        fill(app.owner, got.many)
        print(app.base + "/app#/skills", flush=True)
        try:
            app.thread.join()
        finally:
            app.close()
            patch.undo()


def joined(kind: Any, folder: Path, patch: Any, *, people: bool = True) -> Any:
    """The whole app with skills in it, on a port of its own."""
    from tests import crew_joined

    folder.mkdir(parents=True, exist_ok=True)
    skills_store._open.clear()
    patch.setattr(crew_joined, "Model", Scripted)
    made = kind(folder, patch, people=people)
    wire(made.app, patch, folder.parent / f"{folder.name}-ui")
    return made


__all__ = ["SPACE", "Scripted", "fill", "joined", "wire"]

if __name__ == "__main__":
    main()

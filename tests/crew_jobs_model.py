"""A made-up AI model that plays everybody in a job: the lead that plans, the helpers, the checker and the judge.

    CREW_SIGNIN=0 python -m tests.crew_jobs_model --port 18970 [--slow 3] [--empty] [--job-tokens 60000]

The server, the runtime, the store and the files are the real ones, and so is everything the engine does. Only the model is a script. It
reads who it is from its rules and what to do from its brief: it opens the files under "Read:" that are not open yet, saves the one under
"Save:", and the checker does not say anything before the result is open. So a job you make on the page runs from the plan to the end, with any goal and any files.

``--slow`` is about the seconds between two things a helper does. The server starts with jobs in every state, and with a chat, Office Manager, whose
files (stock.csv, sales.csv, late.csv) a job can use. In a goal of your own these words make something happen: "ask me" (a helper
asks you), "send back" (the checker sends it back once), "not sure" (the checker is never satisfied), "break" (a helper breaks
off), "tariff" (a helper wants to open a web page and needs your yes). In a chat, a message with "job" in it gets a plan.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from CortexOS.crew.jobs_plan import short_title
from CortexOS.crew.llm import LLMError, LLMResult, ToolCall
from tests.crew_team_fake import LATE, STOCK, build, call

SALES = "month,product,amount\n2026-09,Tiles,18200\n2026-10,Tiles,21400\n2026-11,Tiles,26900\n2026-11,Grout,3100\n"
STOCK = STOCK.replace("Grout,65,40", "Grout,31,40")
MONTH = "Close November for me: what must we order, how did sales go, and who pays late? One page I can read in a minute."


def step(key: str, title: str, who: str, out: str, brief: str, needs: list[str] | None = None) -> dict[str, Any]:
    return {"key": key, "title": title, "brief": brief, "who": who, "needs": needs or [], "out": out}


MONTH_PLAN = {
    "title": "Close November for the shop",
    "steps": [
        step("short", "What is short", "Stock checker", "to-order.csv", "Read stock.csv. List every product that is under its reorder level, with how many are missing. Done when each such product has one row."),
        step("sales", "How sales moved", "Sales reader", "sales-by-month.csv", "Read sales.csv. Add up each month and say how much it moved from the month before. Done when each month has one row."),
        step("late", "Who pays late", "Writer", "reminders.md", "Read late.csv. Write one short and polite reminder for each customer. Do not send anything. Done when each customer has one."),
        step("page", "One page for you", "Office Manager", "one-page.md", "Put the three results together on one page that can be read in a minute: what to order, how sales went, who pays late.", ["short", "sales", "late"]),
    ],
}  # fmt: skip
RACE_GOAL = "One line for the shop window. It must work in Malay and in Chinese too."
LINES = {
    "Quick": "Floors that stay. Prices that do too.",
    "Careful": "Walk in with a room. Walk out with a floor.",
    "Clear": "Tiles by people who lay them.",
}
PAGE = """# November on one page

Sales reached **RM 30,000**, up 40.2% from October.

## Do now

- Order 60 Tiles, 38 Spacers and 9 Grout. All three are under their level.
- Harbour Lane (RM 4,200.00) and Sunrise Clinic (RM 1,850.50) pay late. Two reminders are ready in reminders.md.

| Month | Total | Change |
|---|---|---|
| 2026-09 | 18,200 | |
| 2026-10 | 21,400 | 17.6% |
| 2026-11 | 30,000 | 40.2% |

Nothing was sent and nothing was ordered.
"""
REMINDERS = "# Reminders\n\nHello Harbour Lane,\n\nInvoice INV-204 over RM 4,200.00 is 31 days late. Could you tell us when to expect it?\n\nHello Sunrise Clinic,\n\nInvoice INV-198 over RM 1,850.50 is 12 days late. Could you look at it this week?\n"


class Hold:
    """A helper that waits here until the test lets it go on, and then does ``then``."""

    def __init__(self, then: Any = "") -> None:
        self.then, self.gate, self.reached = then, threading.Event(), threading.Event()

    async def wait(self) -> None:
        self.reached.set()
        while not self.gate.is_set():
            await asyncio.sleep(0.005)

    def go(self) -> None:
        self.gate.set()


def text_of(messages: list[dict[str, Any]]) -> str:
    return "\n".join(str(m.get("content") or "") for m in messages)


def after(label: str, text: str) -> str:
    """The rest of the last line that begins with ``label``. A brief is quoted with a bar before each line."""
    found = re.findall(rf"^(?:\| )?{re.escape(label)} ?(.*)$", text, re.M)
    return found[-1].strip() if found else ""


def open_now(messages: list[dict[str, Any]]) -> set[str]:
    """The files that lie open in front of a helper."""
    return {json.loads(c["function"]["arguments"])["path"] for m in messages for c in m.get("tool_calls") or [] if c["function"]["name"] == "ws_read"}


def names(line: str) -> list[str]:
    return [n.strip() for n in line.split(",") if n.strip()]


class JobsModel:
    """Everybody at once. What a test puts into ``plans``, ``turns``, ``verdicts``, ``picks`` or ``ends`` is said first, in that order.

    ``turns["Stock checker"]`` is a list with one script for each brief this helper gets. A script is a list of steps: a tool call,
    several of them, words, an error to raise, a ``Hold``, or a function that is given the messages and gives one of these.
    """

    def __init__(self, slow: float = 0.0) -> None:
        self.slow = slow
        self.plans: list[Any] = []
        self.turns: dict[str, list[list[Any]]] = {}
        self.verdicts: list[Any] = []
        self.picks: list[Any] = []
        self.ends: list[Any] = []
        self.lead: list[Any] = []
        self.calls: list[tuple[str, list[dict[str, Any]], dict[str, Any]]] = []
        self.at_once = self.most_at_once = 0
        self.cannot_force = False  # a provider that refuses to be told which tool to call
        self._playing: dict[tuple[int, str], Iterator[Any]] = {}

    # -- who speaks

    @staticmethod
    def who(messages: list[dict[str, Any]]) -> str:
        head = str(messages[0]["content"])
        for sign, name in (("You are the lead of a few", "plan"), ("You put the end of a job", "end"), ("You are the checker", "checker"), ("You are the judge", "judge")):
            if head.startswith(sign):
                return name
        if head.startswith("You are a helper on a small team"):
            found = re.search(r'"name": "([^"]+)"', head)
            return " ".join(found[1].replace("_", " ").split()) if found else "Helper"
        return "lead"

    def said_to(self, who: str) -> list[list[dict[str, Any]]]:
        """Every turn of one of them: the messages it was given."""
        return [m for w, m, _ in self.calls if w == who]

    async def __call__(self, model: str, messages: list[dict[str, Any]], **how: Any) -> LLMResult:
        who = self.who(messages)
        self.calls.append((who, [dict(m) for m in messages], {**how, "model": model}))
        if how.get("tool") and self.cannot_force:
            raise LLMError("BadRequestError: tool_choice is not supported by this model")
        works = who not in {"plan", "end", "lead"}
        self.at_once += works
        self.most_at_once = max(self.most_at_once, self.at_once)
        try:
            turn = self._next(who, messages)
            while callable(turn) or isinstance(turn, Hold):
                if isinstance(turn, Hold):
                    await turn.wait()
                    turn = turn.then
                else:
                    turn = turn(messages)
            await asyncio.sleep(self.slow * (0.6 + len(str(turn)) % 7 / 10) + 0.001)
        finally:
            self.at_once -= works
        if isinstance(turn, Exception):
            raise turn
        used = {"prompt_tokens": 700 + 60 * len(messages), "completion_tokens": 60, "model": model}
        if isinstance(turn, str):
            return LLMResult(text=turn, **used)
        return LLMResult(tool_calls=turn if isinstance(turn, list) else [turn], **used)

    def _next(self, who: str, messages: list[dict[str, Any]]) -> Any:
        if who == "plan":
            told = json.loads(messages[-1]["content"])
            made = self.plans.pop(0) if self.plans else plan_for(told)
            return json.dumps(made, ensure_ascii=False) if isinstance(made, dict) else made
        if who == "end":
            return self.ends.pop(0) if self.ends else end_for(json.loads(messages[-1]["content"]))
        if who == "lead":
            return self.lead.pop(0) if self.lead else chat_for(messages)
        brief = next((str(m["content"]) for m in reversed(messages) if str(m.get("content") or "").startswith("[brief")), "")
        key = (id(asyncio.current_task()), brief)
        if key not in self._playing:
            own = self.turns.get(who)
            script: Any = own.pop(0) if own else {"checker": self._check, "judge": self._judge}.get(who, self._work)(brief, open_now(messages))
            self._playing[key] = iter(script)
        return next(self._playing[key], "That is all from me.")

    # -- what they do when nobody wrote a script for them

    def _work(self, brief: str, seen: set[str]) -> Iterator[Any]:
        goal, out = after("The whole job, in the person's words:", brief), re.sub(r" \(made with.*", "", after("Save:", brief))
        reads = names(after("Read:", brief))
        first = out in {"what-is-there.md", "line.md"}  # only one of them has something to ask
        if shut := [n for n in reads if n not in seen]:
            yield [call("ws_read", path=n) for n in shut[:3]]
        if first and "tariff" in goal.lower():
            yield call("web_fetch", url="https://port.example/tariff-2027")
        if first and "ask me" in goal.lower():
            yield call("ask_person", question="Which price list counts for Harbour Lane?", options=[{"label": "The one from January", "hint": "RM 14.50 for a 60x60 tile"}, {"label": "The new one", "hint": "RM 15.20, valid from 1 December"}], other=True)
            yield "I asked which price list counts."
        if "break" in goal.lower():
            yield LLMError("503 the model is gone")
        if out.endswith(".csv") and reads:
            yield call("table_calc", sql="")
        content, words = result_for(out, reads, goal, brief)
        yield call("ws_write", path=out, content=content)
        yield words

    def _check(self, brief: str, seen: set[str]) -> Iterator[Any]:
        made = next((names(re.sub(r",? which they read first, with ", ", ", line)) for line in [after("The result is", brief) or after("The result:", brief)]), [])
        made, sources = [n.rstrip(".") for n in made if n != "no file."], [s for s in names(after("The sources:", brief)) if s.startswith("sources/")]
        for shut in ([n for n in names_ if n not in seen] for names_ in (made, sources)):
            if shut:
                yield [call("ws_read", path=n) for n in shut[:3]]
        if self.verdicts:
            yield self.verdicts.pop(0)
            return
        yield lambda messages: call("verdict", **verdict_for(brief, made, text_of(messages)))

    def _judge(self, brief: str, seen: set[str]) -> Iterator[Any]:
        rows = re.findall(r"^(?:\| )?(\d+): (.+)$", brief, re.M)
        if shut := [n for _, line in rows for n in names(line)[:1] if n not in seen]:
            yield [call("ws_read", path=n) for n in shut]
        yield self.picks.pop(0) if self.picks else call("pick_best", n=int(rows[len(rows) // 2][0]), why="It says what happens in the shop, and it works in all three languages.")


# -- the words ------------------------------------------------------------------------------


def plan_for(told: dict[str, Any]) -> dict[str, Any]:
    """A plan for any goal, out of the files that are there."""
    goal, files = told["goal"], [f["name"] for f in told.get("files that are there", [])]
    if "plan now" in told:
        now = told["plan now"]
        wish = told["wish"]
        more = step(f"more{len(now['steps'])}", short_title(wish), "Sales reader", f"more-{len(now['steps'])}.md", f"{wish.strip(' .')}. Done when it stands in the file.")
        steps = [*now["steps"][:5], more]
        for s in steps:
            if s["needs"]:
                s["needs"].append(more["key"])
        return {"title": now["title"], "steps": steps}
    if "one step only" in told:
        return {"title": short_title(goal), "steps": [step("line", short_title(goal), "Writer", "line.md", goal)]}
    if {"stock.csv", "sales.csv", "late.csv"} <= set(files) and not re.search(r"ask me|break|tariff|not sure|send back", goal, re.I):
        return json.loads(json.dumps({**MONTH_PLAN, "title": MONTH_PLAN["title"] if goal == MONTH else short_title(goal)}))
    came = f"Read {', '.join(files[:4])}. " if files else ""
    return {
        "title": short_title(goal),
        "steps": [
            step("read", "Read what is there", "Sales reader", "what-is-there.md", f"{came}Write down what is there about this and what is missing. Done when both lists stand in the file."),
            step("work", "Work it out", "Stock checker", "worked-out.csv", f"{came}Put what matters in one table, one row for each thing. Done when the table is complete."),
            step("page", "Write it on one page", "Writer", "one-page.md", "Put both results together on one page that can be read in a minute.", ["read", "work"]),
        ],
    }  # fmt: skip


def result_for(out: str, reads: list[str], goal: str, brief: str) -> tuple[str, str]:
    again = "came back" in brief
    if out == "to-order.csv" and "stock.csv" in reads:
        rows = ["Tiles,140,200,60", *(["Grout,31,40,9"] if again else []), "Spacers,12,50,38"]
        return "product,on hand,reorder at,short\n" + "\n".join(rows) + "\n", f"{'Three' if again else 'Two'} products are under their level: Tiles (60 short){', Grout (9 short)' if again else ''} and Spacers (38 short)."
    if out == "sales-by-month.csv":
        return "month,total,change\n2026-09,18200,\n2026-10,21400,17.6%\n2026-11,30000,40.2%\n", "Sales rose each month: 18,200, then 21,400, then 30,000 in November."
    if out == "reminders.md":
        return REMINDERS, "Two reminders are written, for Harbour Lane and Sunrise Clinic. Nothing was sent."
    if out == "one-page.md" and "to-order.csv" in reads:
        return PAGE, "November is on one page: sales reached RM 30,000, three products must be ordered, and two customers pay late."
    if "window" in goal.lower():
        found = re.search(r"Your way of working: (\w+)", brief)
        line = {"Find": LINES["Quick"], "Look": LINES["Careful"], "Think": LINES["Clear"]}.get(found[1] if found else "", LINES["Clear"])
        return line + "\n", line
    said = after("The person says:", brief)
    if out.endswith(".csv"):
        return "thing,where it stands\n" + "\n".join(f"{n},read" for n in (reads or ["nothing came with it"])) + "\n", "What matters is in one table."
    title = out.rsplit(".", 1)[0].replace("-", " ").capitalize()
    return f"# {title}\n\n{goal}\n\n" + "".join(f"- {n} was read.\n" for n in reads) + (f"\nChanged: {said}\n" if said or "The person says" in brief else "") + ("\nPut right.\n" if again else ""), f"{title} is written down."


def verdict_for(brief: str, made: list[str], seen: str) -> dict[str, Any]:
    if "to-order.csv" in made and "answer.md" not in made and "Grout,31,40,9" not in seen:
        return {"passed": False, "looked": "each product against its level", "reasons": ["Grout has 31 and its level is 40, and it is not in the list."]}
    if "not sure" in brief.lower():
        return {"passed": False, "looked": "each line against the files", "reasons": ["Seven rows have no source, so their figures are a guess.", "One price went up by more than half. Nothing in the files says why."]}
    if "send back" in brief.lower() and "Put right." not in seen and "answer.md" not in made:
        return {"passed": False, "looked": "each line against the goal", "reasons": ["It does not say what to do first."]}
    return {"passed": True, "looked": "each row against the files", "reasons": []}


def end_for(told: dict[str, Any]) -> str:
    came = [s["what came out"] for s in told["steps"] if s["what came out"]]
    last = came[-1] if came else "It is done."
    return f"{last}\n\nNothing was sent, and nothing was ordered."


def chat_for(messages: list[dict[str, Any]]) -> Any:
    """The lead of a chat: a small thing it does itself, for a job it makes a plan."""
    last = messages[-1]
    said = str(last.get("content") or "")
    if last.get("role") == "tool":
        return "The plan is there. Have a look, and press Start when it is right." if said.startswith("PLAN") else "I could not make a plan of that."
    if re.search(r"\bjob\b|\bplan\b", said, re.I):
        return call("plan_job", title=MONTH_PLAN["title"], goal=said[:400], steps=MONTH_PLAN["steps"])
    return "Tiles, Grout and Spacers are under their level. Say \"make a job of it\" when you want the whole month closed."


# -- a server with jobs in every state ------------------------------------------------------------


def asks_first(crew: Any) -> None:
    """Opening a web page asks the person, and gives a made-up page. Nothing here goes online."""
    really = crew.runtime._execute_tool

    async def run(ctx: Any, row: Any, tc: ToolCall, **how: Any) -> str:
        if tc.name != "web_fetch":
            return await really(ctx, row, tc, **how)
        yes = await crew.runtime._await_confirm(ctx, row, tc.name, tc.args) == "approved"
        said = "The page says: 40 foot container, RM 720, valid from 1 January 2027." if yes else "DENIED: the person did not allow it"
        crew.runtime._persist_tool(ctx, row, tc.name, tc.args, said)
        return said

    crew.runtime._execute_tool = run


def office(crew: Any) -> str:
    """The chat of a helper that has the files of a small shop."""
    from CortexOS.crew.bots import BotStore
    from CortexOS.crew.workspace import workspace_for

    data = BotStore(crew.store)
    if not data.rooms("company"):
        data.make_room("Netie", "company")
    for title, job in (("Stock checker", "Watches the stock and says what runs out."), ("Sales reader", "Reads the sales every morning."), ("Writer", "Writes letters and pages.")):
        crew.runtime.ensure_manager(space := crew.store.create_space(title)["id"])
        data.set_job(space, job)
    chat = str(crew.store.create_space("Office Manager")["id"])
    crew.runtime.ensure_manager(chat)
    data.set_job(chat, "Keeps the month together: sales, stock and who pays late.")
    ws = workspace_for(crew.settings.data_dir, chat)
    for name, text in (("sales.csv", SALES), ("stock.csv", STOCK), ("late.csv", LATE)):
        ws.write(name, text)
    return chat


def fill(base: str, chat: str, model: JobsModel, slow: float) -> None:
    """Jobs in every state, made the way a person makes them: over the routes of the running server."""
    import httpx

    with httpx.Client(base_url=base, timeout=60, trust_env=False) as http:

        def until(job: str, *states: str) -> dict[str, Any]:
            for _ in range(3000):
                got = http.get(f"/crew/jobs/{job}").json()
                if got["state"] in states:
                    return got
                time.sleep(0.02)
            raise SystemExit(f"a job stayed at {got['state']}: {got['why']}")

        def make(goal: str, **more: Any) -> dict[str, Any]:
            res = http.post("/crew/jobs", json={"goal": goal, "mode": "team", "files": [], "room": "", "about": "", "start": False, **more})
            res.raise_for_status()
            return until(res.json()["id"], "plan")

        def start(job: dict[str, Any], *states: str) -> dict[str, Any]:
            http.post(f"/crew/jobs/{job['id']}/start", json={"seal": job["seal"]}).raise_for_status()
            return until(job["id"], *states) if states else job

        month = [{"name": n, "path": n} for n in ("sales.csv", "stock.csv", "late.csv")]
        done = start(make("The safety sheet for the store, in plain words."), "ready")
        http.post(f"/crew/jobs/{done['id']}/accept").raise_for_status()
        start(make("Read the old invoices. They may break."), "failed")
        stopped = make("A list of all our suppliers.")
        http.post(f"/crew/jobs/{stopped['id']}/stop").raise_for_status()
        start(make("New prices for 2027. I am not sure about all of them."), "needs_you")
        start(make(RACE_GOAL, mode="race"), "ready")
        start(make(MONTH, files=month, room=chat), "ready")
        start(make("What the port charges in 2027. Look up the tariff."), "needs_you")
        start(make("Reply to the open customer questions. If you do not know something, ask me."), "needs_you")
        make("Compare tile prices with three suppliers, and write to ours if we pay too much.")
        model.slow = slow
        start(make("Close November once more, slowly this time.", files=month, room=chat))


class Shop:
    """The real app on a folder with this model, and what a person does there. Everything goes over the routes."""

    def __init__(self, folder: Path, model: JobsModel | None = None) -> None:
        self.folder, self.model, self.chat = folder, model or JobsModel(), ""
        self.open()
        self.chat = office(self.crew)

    def open(self) -> None:
        from fastapi.testclient import TestClient

        self.app = build(self.folder, self.model)
        self.crew = self.app.state.crew
        self.http = TestClient(self.app)
        self.http.__enter__()

    def close(self) -> None:
        from CortexOS.crew import computers_routes, mail

        self.http.__exit__(None, None, None)
        mail.stop()
        computers_routes.stop_for(self.folder)

    def restart(self) -> None:
        """The service stops in the middle of whatever it does, and starts again on the same folder."""
        self.close()
        self.open()

    @property
    def jobs(self) -> Any:
        from CortexOS.crew import jobs

        return jobs.current()

    def get(self, job: str = "", **q: Any) -> dict[str, Any]:
        res = self.http.get(f"/crew/jobs/{job}" if job else "/crew/jobs", params=q)
        assert res.status_code == 200, res.text
        return res.json()

    def until(self, job: str, ok: Any, seconds: float = 30) -> dict[str, Any]:
        """``ok``: a state, or a function that is given the job."""
        true = ok if callable(ok) else lambda j: j["state"] == ok
        end = time.monotonic() + seconds
        while True:
            seen = self.get(job)
            if true(seen):
                return seen
            assert time.monotonic() < end, json.dumps({k: v for k, v in seen.items() if k != "steps"} | {"steps": [(s["key"], s["state"], s["why"], s["now"]) for s in seen["steps"]]}, indent=1)[:4000]
            time.sleep(0.01)

    def post(self, path: str, body: Any = None, code: int = 200) -> dict[str, Any]:
        res = self.http.post(f"/crew/jobs{path}", json=body or {})
        assert res.status_code == code, f"{res.status_code} {res.text}"
        return res.json()

    def make(self, goal: str = MONTH, **more: Any) -> dict[str, Any]:
        """A job with its plan, asked for in the chat of the office unless ``room`` says something else."""
        made = self.post("", {"goal": goal, "room": self.chat, **more})
        return self.until(made["id"], "plan")

    def start(self, job: dict[str, Any], ok: Any = None) -> dict[str, Any]:
        begun = self.post(f"/{job['id']}/start", {"seal": job["seal"]})
        return self.until(job["id"], ok) if ok else begun

    def run(self, goal: str = MONTH, ok: Any = "ready", **more: Any) -> dict[str, Any]:
        return self.start(self.make(goal, **more), ok)

    def look(self, job: dict[str, Any], path: str, what: str = "preview") -> Any:
        """A file of a job, the way the pages open it."""
        return self.http.get(f"/crew/bots/{job['room']}/{what}", params={"path": path})


def one(job: dict[str, Any], key: str) -> dict[str, Any]:
    return next(s for s in job["steps"] if s["key"] == key)


def main() -> None:
    import uvicorn

    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18970)
    ap.add_argument("--slow", type=float, default=3.0)
    ap.add_argument("--job-tokens", default="")
    ap.add_argument("--empty", action="store_true")
    got = ap.parse_args()
    os.environ.update(CREW_AUDIENCE="customer", CREW_MODEL="test/made-up", CREW_OPENVAULT="0", CREW_LIVE_PROBES="0", CREW_ALLOW_OLLAMA="0", CREW_ROUTINES="0", CREW_JOB_TOKENS=got.job_tokens)
    os.environ.setdefault("CREW_SIGNIN", "0")
    with tempfile.TemporaryDirectory() as tmp:
        model = JobsModel(got.slow if got.empty else 0.0)
        app = build(Path(tmp), model)
        asks_first(app.state.crew)
        chat = office(app.state.crew)
        base = f"http://127.0.0.1:{got.port}"
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=got.port, log_level="warning", timeout_graceful_shutdown=1))

        def then() -> None:
            while not server.started:
                time.sleep(0.05)
            if not got.empty:
                fill(base, chat, model, got.slow)
            print(f"{base}/app#/jobs  chat {base}/app#/messages/{chat}", flush=True)

        threading.Thread(target=then, daemon=True).start()
        server.run()


Turn = Callable[[list[dict[str, Any]]], Any]

if __name__ == "__main__":
    main()

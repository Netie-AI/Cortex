"""Every state a chat can be in, on the real server with a scripted model: to look at Chat, and to test it.

    CREW_SIGNIN=0 python -m tests.crew_chat_fake --port 18953 [--many 1500] [--slow 3]

Helpers that need you, work, wait, failed and were stopped, one that writes Chinese, one with nothing said yet, one
with a very long chat. The server, the runtime, the store and the files are the real ones. Only the AI model is a
script: it reads whose job it is from its rules and takes the next line of that helper. Every name is invented.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import struct
import tempfile
import threading
import time
import zlib
from pathlib import Path
from typing import Any

from CortexOS.crew.llm import LLMError, LLMResult, ToolCall
from tests.crew_netie_fake import World

SALES = "month,product,amount\n2026-09,Tiles,18200\n2026-10,Tiles,21400\n2026-11,Tiles,26900\n2026-11,Grout,3100\n"
STOCK = "product,on_hand,reorder_at\nTiles,140,200\nGrout,65,40\nSpacers,12,50\n"
OWED = "customer,invoice,amount,days_late\nTembok Hardware,INV-2204,38200.00,52\nSinar Jaya,INV-2231,21648.26,41\nMutiara Homes,INV-2240,14900.00,33\n"
WIDE = (
    "Here is all of it, by branch.\n\n| Branch and what it sells | Sep | Oct | Nov | Change | Owed | Late | Days | Who looks after it |\n|---|---|---|---|---|---|---|---|---|\n"
    "| Klang, tiles and grout | 18,200 | 21,400 | 30,000 | 40.2% | 38,200.00 | 21,648.26 | 52 | Ben Ooi |\n| Ipoh, spacers | 9,100 | 8,700 | 9,900 | 13.8% | 14,900.00 | 0.00 | 0 | Mei Tan |\n| Penang | 12,040 | 12,900 | 12,100 | -6.2% | 9,150.75 | 9,150.75 | 18 | Aina Rahman |\n\n"
    "Klang carries the month. **Penang** is the one to call: it fell, and all it owes is late.\n\n1. Call Penang today.\n2. Send Klang the new price list.\n3. Leave Ipoh as it is."
)


def call(name: str, /, **args: Any) -> ToolCall:
    return ToolCall(id=f"{name}-{len(json.dumps(args, default=str))}-{time.monotonic_ns() % 10**7}", name=name, args=args)


def picture(wide: int = 240, high: int = 150) -> bytes:
    """A real PNG: three bars on paper."""
    rows = b""
    for y in range(high):
        rows += b"\0"
        for x in range(wide):
            bar = [(30, 70, 60), (95, 135, 95), (160, 200, 125)]
            on = any(a <= x < b and y >= high - tall for a, b, tall in bar)
            rows += b"\x0d\x6b\x5c" if on else b"\xfd\xfd\xfc"
    part = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))  # noqa: E731
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", wide, high, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(rows)) + part(b"IEND", b"")


class ChatModel:
    """The next line of whoever is asked. A step is a tool call, a list of them, words, an error, or (seconds, step)."""

    def __init__(self) -> None:
        self.scripts: dict[str, list[Any]] = {}
        self.slow: dict[str, float] = {}
        self.calls: list[dict[str, Any]] = []
        self.room: list[Any] = []
        self.gate: dict[str, threading.Event] = {}  # a helper that waits until a test lets it go on
        self.always: dict[str, Any] = {}  # name -> the steps it takes whenever it has nothing else to do

    def heard(self, name: str) -> list[str]:
        """Everything a person wrote that this helper was given, once for each call."""
        return [str(m["content"]) for c in self.calls if c["who"] == name for m in c["messages"] if m["role"] == "user"]

    async def __call__(self, model: str, messages: list[dict[str, Any]], *, stream_cb: Any = None, tools: Any = None, **_: Any) -> LLMResult:
        head = str(messages[0]["content"])
        who = next((n for n in sorted(self.scripts, key=len, reverse=True) if f'"name": {json.dumps(n, ensure_ascii=False)}' in head), "")
        self.calls.append({"who": who, "messages": [dict(m) for m in messages], "tools": [t["function"]["name"] for t in tools or []]})
        steps = self.scripts.get(who) if who else self.room
        if not steps and who in self.always and messages[-1]["role"] == "user":
            steps = self.scripts[who] = self.always[who]()
        step = steps.pop(0) if steps else "That is all from me."
        wait = self.slow.get(who, 0.0)
        if isinstance(step, tuple):
            wait, step = step
        while who in self.gate and not self.gate[who].is_set():
            await asyncio.sleep(0.002)
        used = {"prompt_tokens": 900 + 90 * len(messages), "completion_tokens": 60, "model": model}
        await asyncio.sleep(wait + 0.001)
        if isinstance(step, str) and stream_cb is not None and wait:
            words = step.split(" ")
            for n, word in enumerate(words):  # as a model writes: a few letters at a time
                await stream_cb(word + (" " if n < len(words) - 1 else ""))
                await asyncio.sleep(0.04)
        if isinstance(step, Exception):
            raise step
        if isinstance(step, str):
            return LLMResult(text=step, **used)
        return LLMResult(tool_calls=step if isinstance(step, list) else [step], **used)


class Chats:
    """The helpers and what they did, by the routes a page uses."""

    def __init__(self, w: World) -> None:
        self.w, self.ids, self.model = w, {}, ChatModel()
        w.model = self.model  # type: ignore[assignment]
        w.crew.runtime._llm = self.model

    def helper(self, name: str, job: str = "", **more: Any) -> str:
        self.ids[name] = str(self.w.ask("POST", "/bots", {"name": name, "job": job, **more})["id"])
        self.model.scripts.setdefault(name, [])
        return self.ids[name]

    def file(self, name: str, path: str, data: str | bytes) -> None:
        from CortexOS.crew.workspace import workspace_for

        root = workspace_for(self.w.crew.settings.data_dir, self.ids[name]).root
        (root / path).write_bytes(data.encode() if isinstance(data, str) else data)

    def say(self, name: str, text: str, *steps: Any, wait: bool = True) -> dict[str, Any]:
        self.model.scripts[name] = list(steps)
        got = self.w.ask("POST", f"/spaces/{self.ids[name]}/messages", {"text": text})
        if wait:
            self.idle(name)
        return got

    def idle(self, name: str, seconds: float = 20) -> None:
        end = time.monotonic() + seconds
        while self.w.crew.runtime._space_run.get(self.ids[name]):
            assert time.monotonic() < end, f"{name} still works"
            time.sleep(0.02)

    def until(self, true: Any, seconds: float = 10) -> Any:
        end = time.monotonic() + seconds
        while not (got := true()):
            assert time.monotonic() < end, "it did not come"
            time.sleep(0.02)
        return got

    def chat(self, name: str) -> dict[str, Any]:
        return self.w.ask("GET", f"/bots/{self.ids[name]}/chat")

    def long(self, name: str, many: int) -> None:
        """A chat of years, written straight into the store."""
        store, space = self.w.crew.store, self.ids[name]
        lead = self.w.crew.runtime.ensure_manager(space)["id"]
        with store._lock:
            rows = []
            for n in range(1, many + 1):
                at = f"2026-{1 + n * 11 // many:02d}-{1 + n % 28:02d}T{8 + n % 10:02d}:{n % 60:02d}:00+00:00"
                mine = n % 2 == 1
                words = f"What did branch {n % 9} sell in week {n % 52}?" if mine else f"Branch {n % 9} sold **RM {n * 37:,}** in that week.\n\n- Tiles: {n * 3}\n- Grout: {n}\n\n| Day | Sold |\n|---|---|\n| Monday | {n * 5} |\n| Friday | {n * 7} |" if n % 6 == 0 else f"It sold RM {n * 37:,}, a little more than the week before."
                rows.append((f"old{space[:4]}{n:07d}", space, n, "user" if mine else "assistant", None if mine else lead, words, at))
            store._db.executemany("INSERT INTO messages (id, space_id, seq, role, agent_id, content, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
            store._db.commit()


def month_end() -> dict[str, list[Any]]:
    from tests.crew_team_fake import month_end as team

    steps = team()
    return {"Month End": steps.pop("lead"), **steps}


def at_work() -> list[Any]:
    """What Reports does with anything you write to it: enough steps and words to watch it work, stop it and write meanwhile."""
    return [
        call("ws_ls"), call("ws_read", path="branches.csv"), call("find_records", kind="accounts", q="Penang"), call("ws_write", path="penang.md", content="# Penang\n\nOwes RM 9,150.75, 18 days late.\n"),
        "Penang owes **RM 9,150.75**, and all of it is late.\n\n| Invoice | Amount | Days late |\n|---|---|---|\n| INV-2257 | 6,150.75 | 18 |\n| INV-2261 | 3,000.00 | 11 |\n\nThe first one was promised for Friday.\n\n- Call them today.\n- Ask for a date, and write it down.",
    ]  # fmt: skip


def fill(c: Chats, *, many: int = 1500, slow: float = 3.0) -> Chats:
    """One helper for each state, oldest first."""
    say, m = c.say, c.model
    c.helper("Archive", "Knows what each branch sold.")
    c.long("Archive", many)
    c.helper("New start", "Closes the month: sales, stock and late payments.")
    c.file("New start", "sales.csv", SALES)
    c.file("New start", "stock.csv", STOCK)
    c.helper("Reports", "Makes the reports.")
    c.file("Reports", "bars.png", picture())
    say("Reports", "All branches, please.", call("ws_write", path="branches.csv", content=SALES), WIDE)
    c.helper("\u91c7\u8d2d\u52a9\u624b", "\u6bd4\u8f83\u4f9b\u5e94\u5546\u4ef7\u683c\uff0c\u4e0b\u5355\u524d\u5148\u95ee\u6211\u3002")
    say("\u91c7\u8d2d\u52a9\u624b", "\u4e09\u5bb6\u4f9b\u5e94\u5546\u7684\u80f6\u5e26\u4ef7\u683c\uff0c\u54ea\u5bb6\u6700\u4fbf\u5b9c\uff1f", call("ws_write", path="\u80f6\u5e26\u4ef7\u683c.csv", content="\u4f9b\u5e94\u5546,\u4ef7\u683c\nTriwira,2.18\nKencana,2.35\n"), "Triwira \u6700\u4fbf\u5b9c\uff1a\u6bcf\u5377 **RM 2.18**\uff0cKencana \u662f RM 2.35\u3002\n\nOne Box \u7684\u4ef7\u683c\u662f 12 \u6708 15 \u65e5\u7684\uff0c\u56e0\u4e3a\u4ed6\u4eec\u7684\u7f51\u9875\u6253\u4e0d\u5f00\u3002")
    c.helper("Buying", "Compares supplier prices.")
    m.slow["Buying"] = 60
    say("Buying", "Compare tape prices from all suppliers.", "later", wait=False)
    time.sleep(0.2)
    c.w.ask("POST", f"/runs/{c.chat('Buying')['run_id']}/cancel", {})
    c.idle("Buying")
    c.helper("Marketing", "Writes short posts.")
    say("Marketing", "Three posts for next week.", LLMError("the provider said 500"))
    c.helper("Accounts", "Chases what is owed.")
    c.file("Accounts", "open-invoices.csv", OWED)
    say("Accounts", "Draft the reminders. Keep them friendly.", call("ws_read", path="open-invoices.csv"), call("ws_write", path="reminders.md", content="# Reminders\n\nDear Tembok Hardware,\n\nInvoice INV-2204 for RM 38,200.00 was due on 31 October.\n"), call("ask_person", question="Sinar Jaya says one delivery was short. Should their reminder wait?", options=[{"label": "Leave them out today", "hint": "I check the delivery first"}, {"label": "Send it to them too", "hint": "The full amount, as on the invoice"}], other=True), "Two reminders are drafted. For Sinar Jaya I need you to choose.")
    c.helper("Sales", "Looks after open deals.")
    say("Sales", "Which quotes have gone quiet?", "Three quotes have no answer. Q-118 is the largest: RM 64,200.00, sent 18 days ago.")
    lead = c.w.crew.runtime.ensure_manager(c.ids["Sales"])
    c.w.crew.store.create_confirm(c.ids["Sales"], run_id="made-up", agent_id=lead["id"], tool="pointer.pointer_act", args={"actions": [{"type": "open", "target": "Quote book.xlsx"}, {"type": "click", "x": 412, "y": 233}, {"type": "type", "value": "Follow up 23 December"}]})
    m.slow["Reports"], m.always["Reports"] = slow / 3, at_work
    c.helper("Office", "Keeps the lists.")
    c.w.ask("PUT", f"/bots/{c.ids['Office']}/asks", {"kind": "add_task", "first": True})
    say("Office", "Put on my list what I must not forget about Penang.", call("find_records", kind="accounts", q="Penang"), call("add_task", title="Call Penang about INV-2257", about="It was promised for Friday. Ask for a date and write it down."), "It is on your list.", wait=False)
    c.helper("Month End", "Closes the month: sales, stock and late payments.")
    for name, text in (("sales.csv", SALES), ("stock.csv", STOCK), ("late.csv", OWED)):
        c.file("Month End", name, text)
    if slow:
        m.scripts.update(month_end())
        m.slow.update(dict.fromkeys(("Month End", "Sales_reader", "Stock_checker", "Payment_chaser"), slow))
        c.w.ask("POST", f"/spaces/{c.ids['Month End']}/messages", {"text": "Close the month for me: sales, stock and late payments. The files are here."})
    return c


def main() -> None:
    import httpx
    import uvicorn

    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18953)
    ap.add_argument("--many", type=int, default=1500)
    ap.add_argument("--slow", type=float, default=3.0)
    got = ap.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        from datetime import datetime

        from tests.crew_netie_fake import SGT

        w = World(Path(tmp) / "data")
        served = threading.Thread(target=uvicorn.Server(uvicorn.Config(w.app, host="127.0.0.1", port=got.port, log_level="warning", timeout_graceful_shutdown=1)).run)
        served.start()
        w.http = httpx.Client(base_url=f"http://127.0.0.1:{got.port}", timeout=60, trust_env=False)
        time.sleep(1.5)
        w.clock.at = datetime.now(SGT)
        c = fill(Chats(w), many=got.many, slow=got.slow)
        print(json.dumps(c.ids), flush=True)
        print(f"http://127.0.0.1:{got.port}/app#/messages", flush=True)

        def tick() -> None:  # the made-up world has its own time; here it is now
            while served.is_alive():
                w.clock.at = datetime.now(SGT)
                time.sleep(0.5)

        threading.Thread(target=tick, daemon=True).start()
        served.join()


if __name__ == "__main__":
    main()

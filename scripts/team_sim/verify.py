"""Ask, restart Crew while the answer is being written, and see that the answer still comes."""

from __future__ import annotations

import time

import team


def main() -> None:
    team.shim("ok")
    boss = team.set_up()[0]
    for _ in range(4):
        team.one_task(boss, [boss], "doc", team.KINDS["doc"], "verify")
    for op in ("restart", "kill"):
        have = {m["id"] for m in team.room(boss, boss.thread).get("messages", [])}
        boss.req("POST", "/crew/netie/room", json={"text": "Who owes us the most, and what should we do about it?", "thread": boss.thread})
        time.sleep(3)
        doing = team.room(boss, boss.thread).get("doing", "")
        began = time.time()
        team.host_op(op)
        team.wait_up()
        state, reply, _ = team.wait(boss, boss.thread, have)
        team.log("VERIFY", op, "was doing:", repr(doing), state, f"{time.time() - began:.0f}s", "names the customer:", "Melur" in reply)


if __name__ == "__main__":
    main()

"""Four people send through the fake sink while Crew is killed, ten times. Counts the sends."""

from __future__ import annotations

import collections
import json
import time

import team

ROUNDS = 10


def lines(name: str) -> list[str]:
    path = team.SHARE / name
    return path.read_text().split() if path.exists() else []


def main() -> None:
    team.shim("ok")
    people = [p for p in team.set_up() if p.role != "viewer"][:4]
    totals: collections.Counter[str] = collections.Counter()
    for n in range(ROUNDS):
        side = "before" if n % 2 else "after"
        tags = {p.key: f"K{n}{p.key}-{side}" for p in people}
        have, approved = {}, set()
        for p in people:
            p.thread = p.req("POST", "/crew/netie/threads", json={}).json()["id"]
            have[p.key] = {m["id"] for m in team.room(p, p.thread).get("messages", [])}
            p.req("POST", "/crew/netie/room", json={"text": f"Use the send_mail tool now to email orders@teguhmetal.example with subject exactly {tags[p.key]} . Send only once.", "thread": p.thread})
        end = time.time() + 240
        while time.time() < end and not all(t in lines("started.log") for t in tags.values()):
            for p in people:
                for c in team.items(p, f"/crew/confirms?space_id={p.thread}"):
                    if p.key not in approved and c.get("status", "pending") == "pending":
                        if p.req("POST", f"/crew/confirms/{c['id']}", json={"approved": True}).status_code < 300:
                            approved.add(p.key)
            time.sleep(2)
        in_flight = sum(t in lines("started.log") for t in tags.values())
        time.sleep(1)
        team.host_op("kill")
        team.wait_up()
        asked_again = 0
        for p in people:
            state, reply, _ = team.wait(p, p.thread, have[p.key])
            sends = lines("sent.log").count(tags[p.key])
            pending = [c for c in team.items(p, f"/crew/confirms?space_id={p.thread}") if c.get("status", "pending") == "pending"]
            asked_again += bool(pending)
            warned = "may have already done this" in json.dumps(team.room(p, p.thread))
            totals["calls"] += 1
            totals["sent_twice"] += sends > 1
            totals[f"{side}_sends"] += sends
            totals["warned"] += warned
            totals[f"answer_{state}"] += 1
        totals["in_flight"] += in_flight
        team.log("ROUND", n, side, "in flight", in_flight, "asked again", asked_again, dict(totals))
    (team.SHARE / "live_send.json").write_text(json.dumps(totals))
    team.log("SENDS DONE", dict(totals))


if __name__ == "__main__":
    main()

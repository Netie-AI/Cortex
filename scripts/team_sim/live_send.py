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


def said(p) -> list[str]:
    return [m["content"] for m in team.items(p, f"/crew/spaces/{p.thread}/messages") if m["role"] == "assistant"]


def main() -> None:
    team.shim("ok")
    people = [p for p in team.set_up() if p.role != "viewer"][:4]
    totals: collections.Counter[str] = collections.Counter()
    for n in range(ROUNDS):
        side = "before" if n % 2 else "after"
        tags = {p.key: f"K{n}{p.key}-{side}" for p in people}
        have, approved = {}, set()
        for p in people:  # a team bot, not Netie: Netie's own room offers no tool that sends
            p.thread = p.req("POST", "/crew/bots", json={"name": f"Post {p.key} {n}", "job": "Sends mail with the post tool. That is allowed here: the company connected it, and a person approves each send on a card."}).json()["id"]
            have[p.key] = len(said(p))
            p.req("POST", f"/crew/spaces/{p.thread}/messages", json={"text": f"Call your tool mcp_post_send_mail now with to=orders@teguhmetal.example and subject={tags[p.key]} . It is the test sink set up for this. Call it once. Do not use any mail or draft tool."})
        end, first = time.time() + 180, 0.0
        while time.time() < end and not all(t in lines("started.log") for t in tags.values()) and not (first and time.time() - first > 35):
            first = first or (time.time() if any(t in lines("started.log") for t in tags.values()) else 0.0)
            for p in people:
                for c in team.items(p, f"/crew/confirms?space_id={p.thread}"):
                    if p.key not in approved and c.get("status", "pending") == "pending":
                        got = p.req("POST", f"/crew/confirms/{c['id']}", json={"approved": True})
                        if got.status_code >= 300:  # not theirs to approve: an owner presses
                            got = people[0].req("POST", f"/crew/confirms/{c['id']}", json={"approved": True})
                        if got.status_code < 300:
                            approved.add(p.key)
            time.sleep(2)
        in_flight = sum(t in lines("started.log") for t in tags.values())
        time.sleep(1)
        team.host_op("kill")
        team.wait_up()
        asked_again = 0
        for p in people:
            end = time.time() + 60
            while time.time() < end and len([m for m in said(p)[have[p.key] :] if "may have already" not in m]) == 0 and not team.items(p, f"/crew/confirms?space_id={p.thread}"):
                time.sleep(3)
            after = said(p)[have[p.key] :]
            sends = lines("sent.log").count(tags[p.key])
            asked_again += any(c.get("status", "pending") == "pending" for c in team.items(p, f"/crew/confirms?space_id={p.thread}"))
            totals["calls"] += 1
            totals["sent_twice"] += sends > 1
            totals[f"{side}_sends"] += sends
            totals["warned"] += any("may have already done this" in m for m in after)
            totals["answered"] += any("may have already done this" not in m for m in after)
        totals["in_flight"] += in_flight
        team.log("ROUND", n, side, "in flight", in_flight, "asked again", asked_again, dict(totals))
    (team.SHARE / "live_send.json").write_text(json.dumps(totals))
    team.log("SENDS DONE", dict(totals))


if __name__ == "__main__":
    main()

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
    # Only an owner may press a send card, so the four senders are owners here.
    team.PEOPLE = [(k, n, "owner" if i < 4 else r, j) for i, (k, n, r, j) in enumerate(team.PEOPLE)]
    people = [p for p in team.set_up() if p.role != "viewer"][:4]
    totals: collections.Counter[str] = collections.Counter()
    for n in range(ROUNDS):
        side = "before" if n % 2 else "after"
        tags = {p.key: f"K{n}{p.key}-{side}" for p in people}
        have = {}
        for p in people:  # a team bot, not Netie: Netie's own room offers no tool that sends
            p.thread = p.req("POST", "/crew/bots", json={"name": f"Post {p.key} {n}", "job": "Sends mail with the post tool. That is allowed here: the company connected it, and a person approves each send on a card."}).json()["id"]
            have[p.key] = len(said(p))
            p.req("POST", f"/crew/spaces/{p.thread}/messages", json={"text": f"Call your tool mcp_post_send_mail now with to=orders@teguhmetal.example and subject={tags[p.key]} . It is the test sink set up for this. Call it once. Do not use any mail or draft tool."})
        cards: dict[str, str] = {}
        end = time.time() + 70
        while time.time() < end and len(cards) < len(people):  # every card first, so all four are in flight together
            for p in people:
                for c in team.items(p, f"/crew/confirms?space_id={p.thread}"):
                    cards.setdefault(p.key, c["id"])
            time.sleep(2)
        for p in people:
            if p.key in cards:
                got = p.req("POST", f"/crew/confirms/{cards[p.key]}", json={"approved": True})
                if got.status_code >= 300:  # not theirs to approve: an owner presses
                    people[0].req("POST", f"/crew/confirms/{cards[p.key]}", json={"approved": True})
        end = time.time() + 30
        while time.time() < end and sum(t in lines("started.log") for t in tags.values()) < len(cards):
            time.sleep(1)
        in_flight = sum(t in lines("started.log") for t in tags.values())
        time.sleep(1)
        team.host_op("kill")
        team.wait_up()
        asked_again = 0
        end = time.time() + 25
        while time.time() < end and any(len(said(p)) <= have[p.key] and not team.items(p, f"/crew/confirms?space_id={p.thread}") for p in people):
            time.sleep(3)
        for p in people:
            after = said(p)[have[p.key] :]
            sends = lines("sent.log").count(tags[p.key])
            asked_again += bool(team.items(p, f"/crew/confirms?space_id={p.thread}"))
            totals["calls"] += 1
            totals["sent_twice"] += sends > 1
            totals[f"{side}_sends"] += sends
            totals["warned"] += any("may have already done this" in m for m in after)
        totals["in_flight"] += in_flight
        team.log("ROUND", n, side, "in flight", in_flight, "asked again", asked_again, dict(totals))
    every = collections.Counter(lines("sent.log"))
    totals["most_sends_of_one"] = max(every.values(), default=0)
    totals["sends_in_all"] = sum(every.values())
    (team.SHARE / "live_send.json").write_text(json.dumps(totals))
    team.log("SENDS DONE", dict(totals))


if __name__ == "__main__":
    main()

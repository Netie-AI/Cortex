"""A job on the page that checks one by one: its plan before the start, its result, what the checker could not settle, what broke off.

A press here is a press on the page of the job. It makes the same call, and the seal says which plan or which result was on the
screen. What a helper of a job asks stands on the list by itself (``question/``, ``approval/``), so the job is not there a second
time for it. Who may know of a job is the engine's rule (``Jobs.one``): somebody else's private job is not here, and nothing tells
that there is one.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from CortexOS.crew import jobs
from CortexOS.crew.check import At, Over, Seen, call, ended, made, name
from CortexOS.crew.check_proof import data_room, place

OPEN = "Open the job"
_RUNS = frozenset({"planning", "waiting", "working", "checking", "needs_you"})


def _and(words: Iterable[str]) -> str:
    said = list(dict.fromkeys(words))
    return f"{', '.join(said[:-1])} and {said[-1]}" if len(said) > 1 else "".join(said)


def _last(step: Mapping[str, Any]) -> dict[str, Any]:
    """The try that counts: the one that was picked, or the last one of the helper that has the step."""
    mine = [t for t in step["tries"] if t["who"]["id"] == step["who"]["id"]] or step["tries"]
    return next((t for t in step["tries"] if t["n"] == step["picked"]), mine[-1] if mine else {"words": "", "files": [], "check": None})


def _files(j: Mapping[str, Any], found: list[dict[str, Any]], steps: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """The files themselves, for the viewer of the job page. ``at`` is when they were finished. With the folder of the try in each
    path it says which result this is: one that was made again may have the same words, names and sizes."""
    return {"form": "files", "title": "", "room": j["room"], "files": found, "at": max((s["ended_at"] or "" for s in steps), default="")} if found else {}


def _text(words: str) -> dict[str, Any]:
    return {"form": "text", "title": "", "text": words, "md": True, "cut": False} if words else {}


def _asked(j: Mapping[str, Any]) -> dict[str, Any]:
    came = [f["name"] for f in j["given"]]
    return {"form": "asked", "text": j["goal"] if j["goal"].strip() != j["title"].strip() else "", "files": came} if came or j["goal"].strip() != j["title"].strip() else {}


def _raced(j: Mapping[str, Any]) -> dict[str, Any]:
    """Several did the same step. ``who`` is empty while nobody was picked."""
    step = j["steps"][0]
    tried = len({t["who"]["id"] for t in step["tries"]})
    if j["mode"] != "race" or tried < 2:
        return {}
    none = step["state"] == "needs_you" and not _doubted(step)
    return {"form": "race", "tried": tried, "who": "" if none else step["who"]["name"], "why": step["why"] if step["picked"] or none else ""}


def _doubted(step: Mapping[str, Any]) -> bool:
    return step["state"] == "needs_you" and (_last(step)["check"] or {}).get("state") == "unsure"


def _tried(step: Mapping[str, Any]) -> int:
    """How often its helper had it in a row: the last time, and each one before it that came back."""
    mine, n = [t for t in step["tries"] if t["who"]["id"] == step["who"]["id"]], 1
    while n < len(mine) and (mine[-n - 1]["check"] or {}).get("state") == "sent_back":
        n += 1
    return n


# -- one look for each state -------------------------------------------------------------------------------------


def _plan(j: Mapping[str, Any], to: str) -> dict[str, Any]:
    steps = [{"title": s["title"], "brief": s["brief"], "who": s["who"], "out": s["out"], "wave": s["wave"]} for s in j["steps"]]
    does = list(dict.fromkeys(s["who"]["name"] for s in steps))
    first = "Two or three helpers try it, each in its own way, and the best is picked." if j["mode"] == "race" else f"{_and(does)} {'begins' if len(does) == 1 else 'begin'}."
    return {
        "result": [_asked(j), {"form": "plan", "title": "", "steps": steps, "race": j["mode"] == "race", "note": j["why"]}], "team": [j["lead"]], "at": j["changed_at"],
        "yes": _press("Start", [first, "The result is checked, and comes back to this list.", "Nothing is sent, paid or ordered without your yes."], call(f"{to}/start", {"seal": j["seal"]})), "page": "Change the plan",
    }  # fmt: skip


def _accept(at: At, j: Mapping[str, Any]) -> list[str]:
    """What a yes to a result does."""
    n, chat = len(j["result"]["files"]), at.crew.store.get_space(j["chat"]) if j["chat"] else None
    where = "Netie" if chat and data_room(at.crew, j["chat"]) else str((chat or {}).get("title") or "")
    went = f"{'The file goes' if n == 1 else f'The {n} files go'} into the chat with {where}." if n and where else f"The {'file stays' if n == 1 else 'files stay'} with the job." if n else ""
    return [went, "Nothing is sent to anybody.", "A comment on the job opens it again."]


def _result(at: At, j: Mapping[str, Any], to: str) -> dict[str, Any]:
    """Finished. The last look can have found something, or can have broken off: then the word of the person counts."""
    r, check, race = j["result"], j["result"]["check"] or {}, _raced(j)
    pieces = [_text(r["words"]), _files(j, r["files"], j["steps"])]
    out = {"team": [s["who"] for s in j["steps"]], "at": j["ended_at"] or j["changed_at"], "page": OPEN}
    if check.get("state") == "unsure":
        note = {"step": "", "file": "", "where": ""}
        found = {**note, "text": " ".join(check["reasons"])}
        yes = _press("It is fine", ["Your word counts here, not the checker's.", *_accept(at, j)], call(f"{to}/accept"), after="It is done, by your word.")
        puts = f"{j['lead']['name']} puts it together again"
        no = _back(f"{puts}, with what the checker found and your line.", call(f"{to}/notes", {"notes": [found]}), call(f"{to}/notes", {"notes": [found, {**note, "text": ""}]}), (f"{puts}.", f"{puts}, with your line."))
        return {**out, "result": [_asked(j), _odd(check, ""), race, *pieces], "yes": yes, "no": no}
    back = [t["check"]["reasons"] for s in j["steps"] for t in s["tries"] if (t["check"] or {}).get("state") == "sent_back"]
    done = {"form": "checked", "looked": check["looked"], "back": len(back), "last": next(iter(back[-1]), "") if back else ""} if check else {}
    odd = {"form": "steps", "title": "Not checked", "lines": [j["why"]], "numbered": False} if j["state"] == "needs_you" and j["why"] else {}
    return {**out, "result": [_asked(j), odd, race, done, *pieces], "yes": _press("Accept", _accept(at, j), call(f"{to}/accept"), after="It is done.")}


def _odd(check: Mapping[str, Any], step: str, tried: int = 0) -> dict[str, Any]:
    return {"form": "odd", "by": check["by"], "looked": check["looked"], "step": step, "reasons": check["reasons"], "tried": tried}


def _doubt(j: Mapping[str, Any], odd: list[dict[str, Any]], to: str) -> dict[str, Any]:
    """One step the checker is not sure about. The next one comes after it, in the same place."""
    s, last, more = odd[0], _last(odd[0]), len(odd) > 1
    own, goes = s["title"] if len(j["steps"]) > 1 else "", f"{s['who']['name']} goes on with your line."
    return {
        "result": [_asked(j), _odd(last["check"], own, _tried(s)), _raced(j), _text(last["words"]), _files(j, last["files"], [s])], "team": [s["who"]], "at": s["ended_at"] or j["changed_at"], "page": OPEN,
        "yes": _press("It is fine", ["It is kept as it is, and the job goes on with it."], call(f"{to}/steps/{s['key']}/pass"), after="It was kept as it is, and the job went on.", again="Kept. There is one more." if more else ""),
        "no": _back(f"{goes} Without one a new helper begins again.", call(f"{to}/steps/{s['key']}/again"), call(f"{to}/steps/{s['key']}/tell", {"text": ""}), ("A new helper begins again.", goes), again="Sent back. There is one more." if more else ""),
    }  # fmt: skip


def _broke(j: Mapping[str, Any], to: str) -> dict[str, Any]:
    """What did not finish. A reason that several steps have is said once."""
    bad, why = [s for s in j["steps"] if s["state"] == "failed"], dict[str, list[str]]()
    for s in bad:
        why.setdefault(s["why"] or "It broke off.", []).append(s["title"])
    lines = [{"text": words, "of": _and(titles) if len(j["steps"]) > 1 else ""} for words, titles in why.items()]
    titles, kept = _and(s["title"] for s in bad), any(s["state"] == "done" for s in j["steps"])
    will = [f"{titles} {'begins' if len(bad) == 1 else 'begin'} again, with a new helper{'' if len(bad) == 1 else ' each'}.", "What is done already stays." if kept else ""]
    return {
        "result": [_asked(j), {"form": "broke", "lines": lines}], "team": [s["who"] for s in bad], "at": j["ended_at"] or j["changed_at"],
        "yes": _press("Try again", will, call(f"{to}/again"), after="It runs again."), "page": OPEN,
    }  # fmt: skip


def _press(words: str, will: Iterable[str], to: dict[str, Any], **more: Any) -> dict[str, Any]:
    """``as``: under which answer it is written down. ``now``: no line is asked for with it. ``again``: what is said when the next part of the same thing comes."""
    return {"text": words, "will": [w for w in will if w], "call": to, **{k: v for k, v in more.items() if v}}


def _back(will: str, without: dict[str, Any], line: dict[str, Any], after: tuple[str, str], **more: Any) -> dict[str, Any]:
    """Send back. What came back twice for the same reason needs a word how, so the person is asked for one. ``after``: what is said when it went without a line, and with one."""
    return _press("Send back", [will], without, line={**line, "after": after[1]}, hint="What should it do?", after=after[0], **{"as": "changed"}, **more)


def look(at: At, rid: str) -> Seen:
    engine = jobs.current()
    if engine is None:
        raise Over
    try:
        j = engine.board.view(engine.one(rid, at.me), at.me)
    except jobs.JobError:
        raise Over from None
    state, to, odd = j["state"], f"/jobs/{j['id']}", [s for s in j["steps"] if _doubted(s)]
    if state == "plan":
        got = _plan(j, to)
    elif state == "needs_you" and odd:
        got = _doubt(j, odd, to)
    elif state in {"ready", "needs_you"} and j["result"]:
        got = _result(at, j, to)
    elif state == "needs_you" and not j["asks"] and _raced(j):  # nobody could say which one is the best
        got = {"result": [_asked(j), _raced(j)], "team": [], "at": j["changed_at"], "page": "Pick one", "stop": "You pick one on the page of the job, where they stand side by side."}
    elif state == "failed":
        got = _broke(j, to)
    else:
        raise _over(j)
    look_ = made(j["title"], got.pop("result"), who=j["lead"]["name"], open=j["open"], job=state, alone="Each job is looked at by itself.", rests=False, **got)
    if at.me.role == "viewer":
        look_.update(page=OPEN, stop="")
    if at.deep:
        look_["asked"] = {"who": j["by"]["name"], "words": "", "at": j["made_at"], "itself": ""}
        look_["steps"] = [] if state == "plan" else [_did(s) for s in j["steps"]]
        look_["changed"] = [f"{name(n['by']['name'])} asked: {n['text']}" for s in j["steps"] for n in s["notes"]]
        look_["links"] = [{"text": "The chat it was asked in", "go": place(at.crew, j["chat"])}] if j["chat"] else []
    return look_


def _did(s: Mapping[str, Any]) -> dict[str, Any]:
    return {"text": s["title"], "ok": s["state"] not in {"failed", "stopped"}, "why": s["why"], "at": s["ended_at"] or "", "read": [{"text": s["who"]["name"], "go": ""}], "made": [f["name"] for f in s["files"]], "soon": s["state"] in {"waiting", "working", "checking"}}


def _over(j: Mapping[str, Any]) -> Over:
    """Why a job does not wait for anybody here."""
    if j["asks"]:
        return Over("What it asks stands on this list by itself.")
    if j["state"] == "planning":
        return Over("The plan is being written.")
    if j["state"] == "done":
        return ended("This", j["ended_at"], "was accepted")
    if j["state"] == "stopped":
        return Over(f"{ended('This', j['ended_at'], 'was stopped')} {j['why'] or 'What was made is kept.'}")
    return Over("It is being worked on.")


def back(at: At, rid: str, came: Mapping[str, Any], answer: str) -> dict[str, Any]:
    """A start is taken back by stopping it. After every other press the job went on from there."""
    path, engine = str(came.get("path") or ""), jobs.current()
    if answer == "yes" and path.endswith("/start") and engine is not None:
        try:
            runs = engine.board.state(engine.one(rid, at.me)) in _RUNS
        except jobs.JobError as exc:
            return {"why": str(exc)}
        return {"call": call(f"/jobs/{rid}/stop")} if runs else {"why": "It does not run any more."}
    return {"why": "It is done. A comment on the job opens it again." if path.endswith("/accept") else "The job went on from there."}

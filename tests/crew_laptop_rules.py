"""Takes each safety rule of My laptop out, one at a time, and shows that a test then fails.

    python -m tests.crew_laptop_rules [--only WORD]
"""

from __future__ import annotations

import sys

from tests import crew_mail_rules

ONE, WHOLE, NOTE = "tests/test_crew_laptop.py", "tests/test_crew_laptop_whole.py", "tests/test_crew_laptop_note.py"
HERE, THERE, DOOR = "laptop.py", "laptop_link.py", "laptop_routes.py"
#: rule, file under CortexOS/crew, what is there, what stands there instead, the test file, the words that choose its tests
RULES: list[tuple[str, str, str, str, str, str]] = [
    # -- on the server
    ("a code dies after five wrong tries", HERE, 'and row["tries"] < CODE_TRIES', "", ONE, "five_wrong"),
    ("a code lives ten minutes", HERE, ' and now - row["made"] <= CODE_S', "", ONE, "five_wrong"),
    ("a code is used once", HERE, 'good = hmac.compare_digest(row["key"], digest(key))', "good = True", ONE, "one_laptop"),
    ("the key is kept as a hash", HERE, '_one_line(body.get("os"), 60), digest(key), digest(bye)', '_one_line(body.get("os"), 60), key, digest(bye)', ONE, "only_hashes"),
    ("a yes is used up", HERE, 'db.execute("UPDATE yeses SET used = ? WHERE id = ?", (now, row["id"]))', "pass", ONE, "two_minutes"),
    ("a yes is for exactly these steps", HERE, "who = ? AND hash = ? AND", "who = ? AND ? != '' AND", ONE, "two_minutes"),
    ("a yes counts two minutes", HERE, "now - VALID_S, now + 1", "now - 99999, now + 1", ONE, "two_minutes"),
    ("a yes is the owner's of the laptop", HERE, "laptop = ? AND who = ?", "laptop = ? AND ? != ''", ONE, "two_minutes"),
    ("nobody says yes for another one's laptop", HERE, "for whose in (writers or set()) - {presser.id, \"\"}:", "for whose in ():", ONE, "somebody_elses or press_on_the_card"),
    ("only your own laptop", HERE, "WHERE id = ? AND owner = ? AND gone IS NULL", "WHERE id = ? AND ? != '' AND gone IS NULL", ONE, "somebody_elses"),
    ("go only while somebody waits", HERE, 'job.kind != "do" or job.state != "sent"', 'job.kind != "do"', ONE, "go_is_said_once"),
    ("go only for the same steps", HERE, 'if not hmac.compare_digest(job.hash, str(body.get("hash") or "")):', "if False:", ONE, "go_is_said_once"),
    ("go only while the yes is young", HERE, "if time.time() - job.said_at > VALID_S:", "if False:", ONE, "go_is_said_once"),
    ("no go after a tick was taken away", HERE, 'if row["dropped"] != "[]":', "if False:", ONE, "go_is_said_once"),
    ("no go when it is switched off", HERE, '            if row["off"]:\n                return no(', '            if False:\n                return no(', ONE, "go_is_said_once"),
    ("called off when the laptop is gone", HERE, 'if not self.online(row["id"]):\n                            self._end', 'if False:\n                            self._end', ONE, "nobody_there"),
    ("a copied key ends the link", HERE, "if run == line.before and now - line.run_at > 5:", "if False:", ONE, "copied_key"),
    ("who left takes the laptop along", HERE, 'return any(p["id"] == row["owner"] and signin.may(p["role"], "POST", "/crew/bots") for p in signin.SigninStore(self.dir).people())', "return True", ONE, "their_own"),
    ("Cortex must say a clear yes", HERE, 'or not isinstance(got.get("blocked"), bool)', "", ONE, "clear_yes"),
    ("without Cortex nothing is pressed", HERE, "            if not clear:\n", "            if False:\n", WHOLE, "without_cortex"),
    ("the content of a look is not kept", HERE, 'return json.dumps({"ok": out.get("ok") is True, "reason"', 'return json.dumps({"text": hands.get("text"), "ok": out.get("ok") is True, "reason"', ONE, "kept_of_a_look"),
    ("a job with nobody behind it reaches no laptop", HERE, "return None if signin.enabled() else Person(ALONE, ALONE)", "return Person(ALONE, ALONE)", ONE, "nobody_behind"),
    # -- the door
    ("no browser at the door of laptops", DOOR, 'if "cookie" in request.headers or request.headers.get("sec-fetch-site"):', "if False:", ONE, "door_for_laptops"),
    ("another website presses nothing", DOOR, 'if where not in {"", "same-origin", "none"} or (origin and urlsplit(origin).netloc != request.headers.get("host", "")):', "if False:", ONE, "keeps_strangers"),
    ("a helper's hands give nothing", DOOR, "    if wait > 0:", "    if False:", ONE, "keeps_strangers"),
    ("without sign-in only from this computer", DOOR, "    if not signin.enabled() and not _here(request):\n        raise HTTPException(403, ELSEWHERE, {", "    if False:\n        raise HTTPException(403, ELSEWHERE, {", ONE, "only_from_this_computer"),
    ("the file names no other address", DOOR, "if urlsplit(at).netloc.lower() != host.lower():", "if False:", ONE, "file_to_download"),
    ("the steps of the trial are the ones shown", DOOR, 'if body.get("hash") != laptop_link.fingerprint(card):', "if False:", ONE, "wrong_kinds"),
    # -- on the laptop, by itself
    ("only ticked programs are seen", THERE, "if self.rules.open(hit[3]) and not ours(title, self.host):", "if True:", WHOLE, "not_ticked_is_not_seen"),
    ("a look of another program does not leave", THERE, "if not self.rules.open(head[4]) or ours(title, self.host):", "if False:", ONE, "not_what_was_asked"),
    ("Netie's own page is known by its address", THERE, "if box and (ours(box[2], self.host) or our_address(box[1], self.host)):", "if False:", ONE, "not_what_was_asked"),
    ("the title of another window stays there", THERE, 'return hit[0] if self.rules.open(proc) and not ours(hit[0], self.host) else "another window"', "return hit[0]", ONE, "not_what_was_asked"),
    ("the steps are the hashed ones", THERE, 'if not hmac.compare_digest(str(job.get("hash")), fingerprint(args)):', "if False:", ONE, "changed_on_the_way"),
    ("the words are of these steps", THERE, 'if args.get("plain") != said:', "if False:", ONE, "changed_on_the_way"),
    ("the window on the card is this one", THERE, 'if args["where"] != heading:', "if False:", ONE, "changed_on_the_way"),
    ("the program of the steps is ticked", THERE, "if not self.rules.open(where[\"proc\"]) or ours(where[\"title\"], self.host):", "if False:", ONE, "changed_on_the_way"),
    ("the look is one that went out", THERE, 'if self.looks.get(str(args["look"])) != where:', "if False:", ONE, "changed_on_the_way"),
    ("the laptop counts the two minutes too", THERE, "or age + began.ago() > VALID_S", "", ONE, "slept_with"),
    ("asleep counts as time", THERE, "return max(time.monotonic() - self.steady, time.time() - self.wall, 0.0)", "return max(time.monotonic() - self.steady, 0.0)", ONE, "slept_with"),
    ("nothing is done twice", THERE, "if not ident or ident in self.used:", "if not ident:", ONE, "changed_on_the_way"),
    ("Netie must say go", THERE, 'if got.get("go") is not True:', "if False:", ONE, "took_it_back"),
    ("no note, no work", THERE, "        if not self.shown():\n", "        if False:\n", ONE, "no_note"),
    ("the steps are drawn first", THERE, "            while self.drawn != self.said and not self.halt.wait(0.02):", "            while False:", ONE, "on_the_note"),
    ("what was not drawn is not shown", THERE, "            self.draw(view)\n            self.shown = view\n", "            self.link.showed(view)\n            self.draw(view)\n            self.shown = view\n", NOTE, "could_not_be_drawn"),
    ("a stop in the last moment", THERE, "            if self.halt.is_set():\n                raise Refused(self.halted_by)\n            out", "            out", ONE, "last_moment"),
    ("nothing while the screen is locked", THERE, "        if self.desk.locked():\n            return", "        if False:\n            return", WHOLE, "every_way_to_stop and locked"),
    ("Esc stops", THERE, "                elif self.desk.esc():\n", "                elif False:\n", WHOLE, "every_way_to_stop and esc"),
    ("Pause counts", THERE, "        if self.rules.paused:\n            return", "        if False:\n            return", WHOLE, "command_line"),
    ("a broken rules file is a pause", THERE, "                self.paused = True\n                return True\n", "                return True\n", ONE, "broken_rules"),
    ("never ticked: what guards the computer", THERE, "    if name in NEVER:\n        raise", "    if False:\n        raise", ONE, "never_ticked"),
    ("Cortex's word is needed without Pointer", THERE, 'if hands.kind == "host" and job.get("gate") != "cortex":', "if False:", ONE, "asked_by_netie"),
    ("so many in an hour", THERE, "if len(times) == times.maxlen:", "if False:", ONE, "in_an_hour"),
    ("an answer needs our seal", THERE, 'if not hmac.compare_digest(seal(key, text), str(got["mac"])):', "if False:", ONE, "our_seal"),
    ("an answer is to this question", THERE, 'if inner["nonce"] != nonce:', "if False:", ONE, "our_seal"),
    ("https only", THERE, 'if parts.scheme == "http" and parts.hostname not in {"127.0.0.1", "localhost", "::1"}:', "if False:", ONE, "where_it_may_call"),
    ("no following to another address", THERE, "    def redirect_request(self, *_a: Any, **_k: Any) -> None:\n        return None", "    pass", ONE, "never_follows"),
    ("a late yes is none", THERE, "self.yes = yes and self.asked.ago() < HERE_S", "self.yes = yes", NOTE, "no_answer"),
    ("the page cannot tick", THERE, "            if yes:\n                self.rules.allow(name)", "            if True:\n                self.rules.allow(name)", WHOLE, "only_made_at_the_laptop"),
    ("the key is only this user's", THERE, "os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600", "os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644", WHOLE, "keeps_its_key"),
]


if __name__ == "__main__":
    crew_mail_rules.RULES[:] = RULES
    sys.exit(crew_mail_rules.main())

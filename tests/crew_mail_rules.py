"""Takes each safety rule of the mail out, one at a time, and shows that a test then fails.

    python -m tests.crew_mail_rules [--only WORD]

Works in a scratch copy, so nothing here is changed. A rule whose test still passes without it is printed as
NOT PROVEN, and the exit code is 1.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEND, READ, PAGE, HANDS = "tests/test_crew_mail_send.py", "tests/test_crew_mail.py", "tests/test_crew_mail_ui.py", "tests/test_crew_hands_off.py"
#: rule, file under CortexOS/crew, what is there, what stands there instead, the test file, the words that choose its tests
RULES: list[tuple[str, str, str, str, str, str]] = [
    ("only a Hand presses", "mail.py", "if type(hand) is not Hand or not hand.id:", "if False:", SEND, "without_a_persons_hand"),
    ("not from inside a helper's job", "mail.py", "if _in_a_job():", "if False:", SEND, "without_a_persons_hand"),
    ("only from this page", "mail_routes.py", "if not own:", "if False:", SEND, "page_did_not_make"),
    ("only for the company it was drawn for", "mail_routes.py", "if drawn_for is None or drawn_for != companies.current():", "if False:", SEND, "send_later"),
    ("the seal is worked out again", "mail.py", "if self.seal(draft, exact) != seal:", "if False:", SEND, "straight_in_the_store or any_change_after"),
    ("the seal holds the recipients", "mail.py", '"to": _json(draft["to_people"]), "cc": _json(draft["cc_people"]), "subject"', '"to": [["x", "priya@northgate.example"]], "cc": [], "subject"', SEND, "straight_in_the_store"),
    ("the key is for one seal", "mail.py", 'if shown["seal"] != seal:', "if False:", SEND, "old_key"),
    ("the key is for one person and company", "mail.py", 'if shown is None or shown["company"] != self.company or shown["person"] != hand.id:', "if shown is None:", SEND, "shown_to_somebody_else"),
    ("a file is checked by its fingerprint", "mail.py", 'if mail_read.digest(data) != f["sha"]:', "if False:", SEND, "file_put_on_or_changed"),
    ("a used key starts nothing new", "mail.py", 'if shown["outbox_id"]:', "if False:", SEND, "can_be_pressed_again"),
    ("one live send for a draft", "mail.py", "            held = self._held(draft[\"id\"])\n            if held is not None:\n                return self.sending(held[\"id\"])\n            exact", "            exact", SEND, "repeated_press"),
    ("only one worker gets it", "mail_store.py", "WHERE id = ? AND state = 'waiting'\", (RUN", "WHERE id = ?\", (RUN", SEND, "many_workers or second_program"),
    ("handed over is written first", "mail.py", 'self.store.set("outbox", row["id"], handed=1)', "pass", SEND, "killed_while"),
    ("a cut send is not known", "mail_store.py", "CASE handed WHEN 0 THEN 'failed' ELSE 'unknown' END, ended_at", "'waiting', ended_at", SEND, "killed_while or killed_before"),
    ("no answer is not a no", "mail_wire.py", "        except (OSError, smtplib.SMTPException, ValueError):\n            raise Unknown() from None", '        except (OSError, smtplib.SMTPException, ValueError):\n            raise WireError("Not sent.") from None', SEND, "no_answer_means"),
    ("nobody when one is refused", "mail_wire.py", "            if refused:", "            if False:", SEND, "one_bad_address"),
    ("a time long past is held", "mail.py", "if late > LATE_S:", "if False:", SEND, "long_past"),
    ("undo only while it waits", "mail.py", "WHERE id = ? AND state = 'waiting'\", (stamp(self.clock()), _whole(outbox_id))", "WHERE id = ?\", (stamp(self.clock()), _whole(outbox_id))", SEND, "send_later"),
    ("a blank stops it", "mail.py", "        if left:\n", "        if False:\n", SEND, "blank_or_no"),
    ("a reply goes to who wrote", "mail.py", 'return ([[last["from_name"], last["from_addr"]]]', 'return (_json(last["reply_to"]) or [[last["from_name"], last["from_addr"]]]', SEND, "asks_to_be_answered"),
    ("a helper writes only to who is on record", "mail.py", "and address.lower() in exact:", ":", SEND, "to_a_stranger"),
    ("public addresses only", "mail_wire.py", "if all(gather_page.is_public(a) for a in found):", "if found:", READ, "inside_the_network"),
    ("a named inside server is still not this machine", "mail_wire.py", "return ip.is_private and not (", "return True or (", READ, "own_server_only"),
    ("the certificate is checked", "mail_wire.py", "made = ssl.create_default_context()", "made = ssl._create_unverified_context()", READ, "certificate_is_checked"),
    ("no password on an open line", "mail_wire.py", 'if "STARTTLS" not in client.capabilities:', "if False:", READ, "over_an_open_line"),
    ("a visit has an end", "mail_wire.py", "self.timer.start()", "pass", READ, "drips"),
    ("a server's words are not repeated", "mail_wire.py", 'raise WireError(f"{server.host} did not accept this address and password.{_hint(server.host)}", "password") from None', "raise WireError(str(sys.exc_info()[1])) from None", READ, "wrong_password"),
    ("tags from a closed list", "mail_read.py", "if gone or tag in _DROP:", "if gone:", READ, "acts_or_calls_out"),
    ("style from a closed list", "mail_read.py", "if name not in _STYLES and not _BOXES.fullmatch(name):", "if False:", READ, "acts_or_calls_out"),
    ("outside pictures wait", "mail_read.py", 'if self.load and src.lower().startswith("https:"):', "if True:", READ, "pictures_and_trackers"),
    ("hidden words are left out", "mail_read.py", "if _unseen(rules, attrs):", "if False:", READ, "nobody_sees"),
    ("words the colour of the paper", "mail_read.py", "< 40:", "< -1:", READ, "nobody_sees"),
    ("figures are looked for", "mail_draft.py", "        else:\n            wrong.append(said)", "        else:\n            pass", READ, "figure_and_date or made_up_figure"),
    ("a person's words stay", "mail.py", 'if old is not None and (old["by_whom"] != "Netie" or', "if old is not None and (", READ, "not_written_over"),
    ("a copied id hides nothing", "mail_store.py", '[mail.mid, mail.sender[1].lower(), mail.at, mail.subject, mail.text[:20_000]]', "[mail.mid]", READ, "copied_id"),
    ("a mail cannot close its own mark", "mail.py", "    text = company._marked(data)", '    text = company._DATA_NOTE + "\\n<record_data>\\n" + json.dumps(data, ensure_ascii=False) + "\\n</record_data>"', READ, "mark_it_as_data"),
    ("the frame runs nothing", "mail_read.py", "sandbox allow-same-origin allow-popups", "sandbox allow-scripts allow-same-origin allow-popups", READ, "pictures_and_trackers"),
    ("a warned mail has no reply ready", "mail.py", "            if not asked:\n                return None", "            if False:\n                return None", READ, "payment_scam"),
    ("a warning takes the draft away", "mail.py", 'got.kind != "reply" or warn:', 'got.kind != "reply":', READ, "takes_a_waiting_draft"),
    ("a warned mail goes alone", "mail_routes.py", "if len(items) > 1 and (why := here().alone(one.get(\"key\"))):", "if (why := \"\"):", SEND, "never_goes_together"),
    ("no helper answers a warned mail", "mail.py", 'if _json(thread["warn"]):\n            raise', "if False:\n            raise", READ, "tools_find_read"),
    ("a check covers what was seen", "mail.py", "AND mine = 0 AND id <= ?", "AND mine = 0 AND 0 < ?", READ, "payment_scam"),
    ("look-alikes", "mail_warn.py", "    twin = looks_like(domain, known.domains)\n", '    twin = ""\n', READ, "who_really_wrote"),
    ("answers that go elsewhere", "mail_warn.py", "        if customer or twin:", "        if False:", READ, "who_really_wrote"),
    ("only our own server is believed", "mail_warn.py", 'if not (site(first) in trusted if not unnamed else "outlook.com" in trusted):', "if False:", READ, "own_server_is_believed or two_big"),
    ("only its topmost word", "mail_warn.py", '        return ""  # only the topmost one it wrote', "        continue", READ, "own_server_is_believed"),
    ("our own name on a stranger's mail", "mail.py", "in me and not mail.auth)", "in me)", READ, "strangers_mail"),
    ("a decision waits for the person", "mail.py", "        if _undecided(draft):", "        if False:", SEND, "person_decided"),
    ("a helper leaves the decision", "mail.py", 'missing = [a for a in asks if body.count(a["mark"]) != 1]', "missing: list[Any] = []", READ, "tool"),
    ("a helper promises nothing", "mail.py", "if said := mail_decide.promises(body):", "if said := []:", READ, "tool"),
    ("the model decides nothing", "mail_draft.py", "        if lost or said_yes:", "        if False:", READ, "says_yes_for_the_person"),
    ("only what is written down answers", "mail_decide.py", "all(mail_draft._has(k, v, settled) for k, v, _ in asked)", "True", READ, "wrote_down"),
    ("no press while a helper moves the mouse", "mail_routes.py", "    if wait > 0:", "    if False:", HANDS, "moves_the_mouse"),
    ("our own window is refused, by its title", "pointer_hands.py", "    plain_ = _flat(text)\n", "    return False\n", HANDS, "own_window"),
    ("and by its address bar", "pointer_hands.py", " in self._ours):", " in {()}):", HANDS, "address_bar"),
    ("the bridge refuses it again", "pointer_bridge.py", r'    if pointer_hands.ours(instruction) or re.search(r"\bnetie\b", instruction, re.I) or _names_us(actions):', "    if False:", HANDS, "names_us"),
    ("a script is not a press", "ui/co-mail.js", "if (!e?.isTrusted) return null;", "", PAGE, "script_cannot_press"),
]  # fmt: skip


def main() -> int:
    ask = argparse.ArgumentParser()
    ask.add_argument("--only", default="")
    only = ask.parse_args().only
    bad = 0
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "copy"
        copy.mkdir()
        for name in ("CortexOS", "tests", "packages", "packs", "bench/mail_warn"):
            if (ROOT / name).is_dir():
                shutil.copytree(ROOT / name, copy / name, ignore=shutil.ignore_patterns("__pycache__", "node_modules", "*.db"))
        shutil.copy(ROOT / "pyproject.toml", copy)
        for rule, file, there, instead, tests, words in RULES:
            if only not in rule:
                continue
            path = copy / "CortexOS" / "crew" / file
            text = path.read_text(encoding="utf-8")
            if text.count(there) != 1:
                print(f"NOT FOUND   {rule}: it is in {file} {text.count(there)} times", flush=True)
                bad += 1
                continue
            changed = text.replace(there, instead)
            path.write_text("import sys\n".join(changed.split("import ssl\n", 1)) if "sys.exc_info" in instead else changed, encoding="utf-8")
            ran = subprocess.run([sys.executable, "-m", "pytest", tests, "-q", "-x", "-k", words, "-p", "no:cacheprovider"], cwd=copy, env={**os.environ, "PYTHONPATH": str(copy)}, capture_output=True, text=True, check=False)
            path.write_text(text, encoding="utf-8")
            last = ran.stdout.strip().splitlines()[-1] if ran.stdout.strip() else ran.stderr[-200:]
            proven = ran.returncode == 1 and "failed" in last
            bad += not proven
            print(f"{'test fails ' if proven else 'NOT PROVEN '} {rule}   ({last.strip('= ')})", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())

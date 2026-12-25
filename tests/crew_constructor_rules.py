"""Takes each guard of the Constructor out, one at a time, and shows that its test fails without it.

    python -m tests.crew_constructor_rules [a word of the name ...]
"""

from __future__ import annotations

from tests import crew_flow_rules

C, J, D, U = (f"tests/test_crew_constructor{x}.py" for x in ("", "_join", "_draw", "_ui"))
M, WD, R, P, JS = "constructor.py", "constructor_words.py", "constructor_routes.py", "constructor_draw.py", "ui/co-constructor.js"
RULES = [
    ("only confirmed counts", M, '"use": state == CONFIRMED and not why}\n\n\ndef _thing', '"use": not why}\n\n\ndef _thing', C, "only_what_dms or old_list"),
    ("an unknown state is not a yes", M, '_STATES.get(str(r.get("status")), UNKNOWN)', '_STATES.get(str(r.get("status")), CONFIRMED)', C, "nobody_knows"),
    ("what was refused is nowhere", M, ' and r.get("status") != "revoked"', "", C, "only_what_dms"),
    ("what does not fit the data", M, 'state == CONFIRMED and not why}\n\n\ndef _thing', 'state == CONFIRMED}\n\n\ndef _thing', C, "not_fitting"),
    ("two of one name", M, 'onto.things[i].update(use=False, why=f\'{len(ids)} confirmed things', 'onto.things[i].update(why=f\'{len(ids)} confirmed things', C, "two_things_of_one_name"),
    ("a link needs both ends", M, 'x.update(use=False, why="One of its two ends cannot be used now.")', "pass", C, "not_fitting"),
    ("another company's answer", M, "if not _same_space(got, space):", "if False:", C, "another_company_is_not"),
    ("each company its own map", M, "at, onto = self.kept.get(space, (0.0, None))", "at, onto = next(iter(self.kept.values()), (0.0, None))", C, "two_companies"),
    ("silence is said", M, "raise BrainError(f'DMS did not answer, so \"{name}\" could not be looked at. Nothing was read.' if self.state == DOWN else self.say, 503)", "pass", C, "dms_down or fell_silent"),
    ("an old map is no ground", M, "if self.state in {DOWN, OFF}:\n            return f", "if self.state in {OFF}:\n            return f", C, "fell_silent"),
    ("a run asks DMS again", M, "return maps.get(space, 0.0, WAIT_S)", "return maps.get(space, WORLD_S, WAIT_S)", C, "taken_away or new_name"),
    ("a card is bound to the id", M, "row, name = self.of(kind).get(str(wanted)), ", "row, name = self.of(kind).get(self.find(kind, called or wanted)), ", C, "takes_the_old_name or two_companies"),
    ("a new name is said", M, "        ctx.notes.append(f'\"{clean(called, NAME)}\"", "        str(f'\"{clean(called, NAME)}\"", C, "new_name"),
    ("DMS names what it rests on", M, "if not isinstance(used, Mapping):", "if False:", C, "rests_on_something_else"),
    ("the thing that was asked for", M, "    if not right:", "    if False:", C, "rests_on_something_else"),
    ("sample data", "business_ask.py", 'if got.get("demo_fallback_used"):', "if False:", C, "rests_on_something_else"),
    ("no link no split, when it runs", M, 'if by is not None and by["id"] not in row["by"]:', "if False:", C, "no_link_no_split"),
    ("no link no split, when it is drawn", M, 'if other not in (row["by"] if kind == "figure" else onto.reach(row["id"])):', "if False:", C, "no_link_no_split"),
    ("nearly the same name is another name", M, 'hits = [i for i, r in pool.items() if want and key(r["name"]) == key(want)]', 'hits = [i for i, r in pool.items() if want and key(want) in key(r["name"])][:1]', C, "unknown_thing_is_refused"),
    ("a new card is judged", WD, "    if why := onto.refuse(kind, w[slot]):\n        return [why]\n", "", C, "unknown_thing_is_refused or cannot_put_another"),
    ("an old card is not judged again", WD, "if mark(step) in had:", "if False:", C, "taken_away_stops"),
    ("refused before a model is asked", "flow_words.py", "    if world.things_first:  # what is named", "    if False:  # what is named", C, "cannot_put_another"),
    ("a guess of a model is said", "flow_words.py", "*constructor_words.not_said(made, t, world.onto()), ", "", C, "cannot_put_another"),
    ("a typing mistake is not another thing", "flow_words.py", 'stay |= {w for n in keep for w in plain_key(n).split()}', 'names += [w for n in keep for w in plain_key(n).split()]', C, "nearly_a_name"),
    ("Netie's own customers", "flow_words.py", "several=not world.things_first)", "several=False)", C, "still_means"),
    ("a name of 5,000 letters", M, "elif len(said) > LONGEST or not said.isprintable():", "elif False:", C, "hostile_name"),
    ("who may only look", R, 'me = _writer()\n            return flow_make.current().new', 'me = person()\n            return flow_make.current().new', C, "behind_the_door"),
    ("another website", R, "dependencies=[Depends(customer_gate), Depends(loop)]", "dependencies=[Depends(loop)]", J, "part_of_the_customer"),
    ("one question for all who wait", M, "        with turn:\n", "        if turn:\n", J, "twenty_at_once"),
    ("lanes past a card", P, "            size[lane] = LANE\n", "            size[lane] = -40\n", D, "thousand_maps"),
    ("two that are linked in one column", P, "        out[clash[1]] = max(out.values()) + 1", "        break", D, "thousand_maps or ring"),
    ("a part of a big map", P, "    if len(names) <= WHOLE:", "    if True:", D, "four_hundred"),
    ("the whole name", R, "return 21 * rows + 23", "return 21 + 23", U, "calm and 400"),
    ("not confirmed is never drawn", R, 'sure = [t for t in things if t["state"] == CONFIRMED]', "sure = things", U, "never_drawn"),
    ("the mark", JS, 'x.use ? [icon("check"), "Confirmed in DMS"] :', '[icon("check"), "Confirmed in DMS"] ||', U, "never_drawn"),
    ("an old map has no mark", JS, "M.old ? `As DMS said it on ${day(M.at)}` : ", "", U, "shown_as_old"),
    ("the reader draws nothing", JS, "const mayWork = (x) => x.use && !M.old && M.can_change;", "const mayWork = (x) => x.use;", U, "only_look or shown_as_old"),
]  # fmt: skip


if __name__ == "__main__":
    raise SystemExit(crew_flow_rules.main(RULES))

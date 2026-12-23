# Company app, round eight: everything is a link, and you check it one by one

The person does not do the work here. Netie and the helpers do. The person looks, opens the details, and says yes or no. So two things have to be true on every page: each thing that is named can be opened, and each result says what it rests on.

Look and words are ours (see COMPANY_APP_4.md and `look.css`). Nothing is copied from another product.

## Part N: links everywhere (`links.py`, `links_routes.py` prefix `/crew/links`, `ui/co-links.js`, `.css`)

- One small chip for every kind of thing: customer, contact, deal, task, project, doc, table and row, letter, event, item and place and order of the warehouse, flow, job, app, film, file, figure, helper, chat, skill, past work, question that waits, and a place in code (repository, file, lines). An icon, its name, and one word or mark of its state now (a task: open, late, done; a deal: its stage; an item: how many). Never an id alone.
- Where it shows: in docs, chat, task and customer details, notes, what a helper wrote, cards on Home, Activity, jobs. Written by a helper or typed by a person: `@` in every box where words are written, a pasted address of this app, or an id the app itself gave (A-3, T-12, #/docs/...). A name alone is linked only when it is exactly one thing of the company; two of one name are never guessed, the person picks.
- Press: opens beside on a wide screen, in full on a phone. Rest on it: a small card with the three things that matter and what can be done. Keyboard the same.
- What links here: on the page of every thing, all that name it, newest first, from the same index. A rename shows everywhere at once. Something that is gone says so and does not break the text.
- Rights: a chip shows only what this person may see. Somebody else's private doc, thread or draft is "something you cannot open", with no name, no state and no count, also in what links here.
- `links.resolve(refs, person)` and `links.found_in(text, person)` on the server, `Co.chip(ref)` and `Co.linked(text)` on the page. Both are for every other part to use. One request for all chips of a page. 300 chips on a page stay quick.
- Text stays text: a chip is stored as a plain mark that any reader can read, and what comes from outside (mail, web, files) never makes a chip that looks like ours: it becomes a link only to things this person can already see, marked as found, and it presses nothing.
- Code: `owner/repo/path#L10-L20` or a GitHub address. When a GitHub connection exists here (`gather_services`), the card shows those lines, read only. Without one it says so and stays an ordinary link.

## Part C: check one by one (`check.py`, `check_routes.py` prefix `/crew/check`, `ui/co-check.js`, `.css`)

- "Check them" on Home opens one calm screen: what waits for this person, one at a time, "3 of 12". Left: what it is, in one sentence, and the result itself as a picture, table, slide, letter or screen, big enough to judge. Right: the details, folded until asked for.
- Details, for everything that a helper, a flow, a job or a figure made: where the numbers come from (the figure, its date, the rows, and the question or SQL as DMS gave it), what was done step by step with what each step read and made, which model or none, who asked, what will happen on a yes, word for word, and what changed since the last time. Each named thing is a chip of part N. What is not known is said, never filled in.
- Yes, No with one line why, Change it in words, Later, and Take back where the thing itself can be taken back. The same routes and the same guards as today: this part adds no way to approve, it only shows and calls. A yes counts for exactly what was shown (its version or seal); if it changed meanwhile, it is shown again.
- Nothing that sends, pays, buys, deletes or touches a laptop or a computer is approved in bulk. Others may be, with the whole list in view.
- Keys: J, K, Y, N, C, D for details, Z. Works on a phone with one thumb.
- At the end: what was said yes and no to, and what happens next.

## Who edits what

Part N owns `links*.py`, `co-links.*`, `tests/test_crew_links*.py`, `tests/crew_links_dev.py`. Part C owns `check*.py`, `co-check.*`, `tests/test_crew_check*.py`, `tests/crew_check_dev.py`. Both may make small changes in the pages that show text or cards, and in the tables of the app (server, signin, care, app.html), each in its own copy; the joiner merges. Part C works without part N (plain links) and uses `Co.chip` when it is there.

## Part M: machines (`plant/` at the root for the plant side; `machines.py`, `machines_routes.py` prefix `/crew/machines`, `ui/co-machines.js`, `.css`)

Ruling of the founder, 2026-12-23: Netie receives, analyses and explains in words of the business. It does not write to a machine. There is no code here that can: no write function code, no OPC UA write or method call, no route, no setting.

- The plant side (`plant/`) is a separate program that stands at the customer: an existing collector (Telegraf, MIT, its own image, not vendored) reads OPC UA and Modbus TCP and writes one long table to PostgreSQL: `ts` (UTC), `site`, `device_id`, `metric`, `value`, `unit`, `quality`, and a devices table with names, line, area, scaling. Hourly summaries beside it. One sheet that a person can fill in (device, register or tag, scaling, unit) makes the collector's settings; a wrong sheet is refused with the line named. A simulator of a small plant (made up) that speaks both protocols, breaks down now and then, and counts every write that anybody tries.
- DMS reads that PostgreSQL as a connected source, read only. Crew never opens a line to a machine and never reads the plant database itself: it asks DMS.
- The page "Machines": the floor with each machine and its state now, in plain words first ("Press 2 stopped 40 minutes ago; order 118 is due tomorrow"), then the readings as calm charts. What it costs or holds up is said only when the figures for that are there. The time of the reading is always shown; an old reading looks old ("no news for 22 minutes") and is never drawn as live.
- Joined to the rest: a machine is a thing that can be linked, asked about in chat, used as the start of a flow ("when a machine stops for 15 minutes, tell the maintenance helper and make a task"), and shown on the warehouse floor when it has a place there.
- Works with no machine at all: the simulator, clearly marked as made up, one press to start looking and one to take away.

### As built (part M)

**Files.** Plant side: `plant/sheet.py` (the sheet: refuses, makes `telegraf.conf` and `machines.sql`), `schema.sql` (the database: marks readings, works out stretches, hours, days, seven views for DMS), `simulator.py`, `stand_in.py` (for tests where Telegraf cannot be had), `check.py`, `prove.sh`, `compose.yml`, `Dockerfile`, `README.md`, `made_up.csv`. Crew: `machines.py`, `machines_sample.py`, `machines_routes.py`, `ui/co-machines.js`, `.css`. Tests: `test_plant_sheet`, `test_plant_database`, `test_plant_whole`, `test_crew_machines`, `test_crew_machines_joined`, `test_crew_machines_ui`.

**What a person can do.** Read in one sentence what stands still, since when, why, and what waits for it. Open a machine: 24 hours as one band, each signal as a line with its limit, the stops with their reasons, the days, and under "How it is read" the register, type, word order and time of each reading. Say what an hour costs, when it is meant to run, where it stands, and which order, task or deal waits. "When it stops": tell a person, make a task, give a job to a helper, start work that is kept under Flows. Ask in chat (`machines_look`, reads only). Look at a made-up plant with one press, and take it away with one.

**How a reading stays honest.** The age is that of the reading's own `ts`, never of the copy or the question. After three intervals (at least a minute) without a usable reading nobody knows how a machine stands: it is drawn hollow, on the page also when the server itself falls silent. A copy, a wrong clock at the collector, a backlog and a dead line are each said once, above the floor. A life sign (`tells: alive`) catches a machine whose program hangs while its connection answers. Readings that are bad, impossible or from the future are kept, marked and not used.

**Never a write.** No route, tool, setting or function goes to a machine. The settings that come out of the sheet hold two inputs and one output, the database. The simulator counts each try to write (every Modbus function but 1 to 4, OPC UA Write, Call and the services that change nodes) and refuses it. DMS reads with a login that may only read seven views; the collector's login may only insert into one table.

**Measured here, 2026-12-23** (2 cores, PostgreSQL 16.15). The whole way with the real DMS (its API as code, `main` at the merge of connected sources) in the middle: simulator, collector, PostgreSQL, DMS live, Crew. States, stops and seconds equal to the database, write tries 0, first look 0.8 s, one machine 0.5 s. 1,000,000 readings in one go of four batches: 35 to 47 s, one more reading after that 80 ms, each view under 0.1 s. 300 random histories (any order, any batches, doubles, gaps, frozen life signs) came out equal to the same history in one straight line. 500 machines on the page: a search redraws in under 0.4 s.

**Not proved.** Telegraf itself did not run here: its servers cannot be reached from this workspace and there is no Docker. The settings follow its documents and its source as read on that day, and `sh plant/prove.sh` proves them with the real program on a computer with Docker (it also takes the database away for 40 seconds and stops the collector). No real PLC, no OPC UA server with certificates, no Modbus over a serial line.

**Limits.** 500 machines on the page. DMS must read the plant **live**: a daily copy is called a copy and no machine shows as running. Telegraf keeps 200,000 readings in memory while the database is away; a restart of the collector in that time loses them. Counters that restart while the line is dead count too few and never too many. A stop is known to within one interval. An automation looks at what is so now: a stop that began and ended while Netie was off sets nothing off. A limit (`warn above`) shows on the page but starts no automation yet. The database port has no encryption of its own: use a VPN, or give PostgreSQL a certificate. A helper and a flow can only be set going by a machine, never by a mail or a form.

### For the joiner (part M)

- `server.py`: `"machines"` at the end of `COMPANY_PAGES`, `"co-machines"` in the list of styles. `app.html`: `<link rel="stylesheet" href="/co-machines.css" />`, `<script src="/co-machines.js"></script>` after `co-flows.js`, and after Warehouse in the rail: `<a href="#/machines" data-page="machines" class="rail__extra" hidden><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 19.500V11l5 3V11l5 3V5h5.500v14.500zM8 16.500h.01M12 16.500h.01M16 16.500h.01" /></svg><span>Machines</span></a>`.
- `company_app.py`: `machines` and `when` in the imports, `| machines.TOOL_NAMES`, `*machines.offered()` in `specs()`, `machines.run_tool` in `_do`, `machines.prepare` and `machines.put` in `open_company`, `_give_to(crew)`, and before the flow router: `whole.include_router(build_machines_router(crew))` and `when.hands(...)` after it.
- `signin.PARTS`: `"/crew/machines"`. `care.DATABASES`: `"machines.db": "what an hour of a machine costs, its hours, and what waits for it"`.
- `machines_look`: `shared.SEEN_BY` with the reads, `policy.INTERNAL_TOOLS`, `netie_loop.ROOM_TOOLS`, `helper_kinds.USES["machines"]`, `helper_chat`, `team_room`, `skill_try`.
- `when.py` and `co-when.js`: a new kind `machine` (`{machine, what: stops|quiet, minutes}`), two new steps `helper` and `flow` (only for that kind), `when.hands(names, tell)`. `flow_words.py`: "machines" as a source, and a sentence that begins with a stop is shown the way. `flow_things.py`: Machines on the map. Step `look_at_machines` comes from `machines.register()`, called by the router. `co-stock.js`, `co-stock.css`: machines that stand in the warehouse.
- Part N (links): `machines.current().card_for_link(id)` gives `{kind, id, name, state, tone, lines, go, made_up}` or None; `machines.current().named(text)` gives the machines a text names, Press 21 before Press 2; the address is `#/machines/<id>`. Everybody who may read the company may read machines.
- Part C (check): nothing waits for a yes here.
- Environment: none is new that must be set. `CREW_MACHINES_SOURCE`: the word DMS uses for the plant's source, only when two sources of a Space have a table called `machines_now`. DB file: `machines.db`, one for each company.
- Deploy: nothing for Crew. `plant/` goes to the customer and is not in the Crew image. `.gitignore` has `plant/out/`.

**What DMS needs** (nothing was changed there):

1. `DMS_SOURCES_PAGE=1`, the plant connected as PostgreSQL, live, login `plant_reader`, the seven tables that begin with `plant.machine`. Crew asks `POST /v1/spaces/{space}/inplace-query` with fixed questions of the form `SELECT * FROM machines_now ORDER BY machine_id LIMIT 501`. No model takes part.
2. Good to have: `connected-sources` should tell the alias of a source, so that Crew can find the plant by itself when two sources have the same table. The reply of `inplace-query` could carry the mode (live or copy); Crew finds that out today from `asked_at` in the rows.
3. Good to have: the comments on the views (`COMMENT ON VIEW plant....`) say what each figure means. DMS reads names and types and not comments, so a question in chat about "downtime last week" rests on the column names.
4. `docs/fde/HARDWARE_SENSORS.md` (branch `docs/fde-2week-playbook`) should point to `plant/README.md` for sections 4, 5 and 8: Telegraf, the tables and the sheet are built now, and "daily or weekly copy" there does not fit machines.

## Part K: the Constructor over the customer's own ontology (`constructor.py`, `constructor_routes.py` prefix `/crew/constructor`, `ui/co-constructor.js`, `.css`)

- A page in Crew. Left: what the company has, from its DMS Space: things, their links and figures, and which are confirmed. Only what DMS says is confirmed counts as confirmed; the rest is shown apart, or not at all when DMS cannot tell them apart. Never the example list of Cortex under the company's name.
- The canvas: put things, figures and steps on it, or say it in words and Netie lays it out clean. It is stored as a flow of Crew (`flow_store`, `flow_plan`, `flow_run`): no second runner. "Try it" runs it dry, with real rows, sending nothing. "Turn it on" goes through the approval of flows as today.
- An unknown thing is refused by name. It never becomes another thing. The same fault in Cortex's own skin (`constructor_skin/app.js`, `engine.js`: an unknown object becomes "inventory") is fixed with a test.
- DMS down or no Space: says so plainly, and flows that need no DMS still work.
- Uses the same way to DMS that Crew has today; needs no extra sign-in and opens nothing new to the outside.

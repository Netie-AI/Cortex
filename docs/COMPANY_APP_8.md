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

## Part K: the Constructor over the customer's own ontology (`constructor.py`, `constructor_routes.py` prefix `/crew/constructor`, `ui/co-constructor.js`, `.css`)

- A page in Crew. Left: what the company has, from its DMS Space: things, their links and figures, and which are confirmed. Only what DMS says is confirmed counts as confirmed; the rest is shown apart, or not at all when DMS cannot tell them apart. Never the example list of Cortex under the company's name.
- The canvas: put things, figures and steps on it, or say it in words and Netie lays it out clean. It is stored as a flow of Crew (`flow_store`, `flow_plan`, `flow_run`): no second runner. "Try it" runs it dry, with real rows, sending nothing. "Turn it on" goes through the approval of flows as today.
- An unknown thing is refused by name. It never becomes another thing. The same fault in Cortex's own skin (`constructor_skin/app.js`, `engine.js`: an unknown object becomes "inventory") is fixed with a test.
- DMS down or no Space: says so plainly, and flows that need no DMS still work.
- Uses the same way to DMS that Crew has today; needs no extra sign-in and opens nothing new to the outside.

As built (part K). `constructor.py` asks DMS, keeps confirmed apart, and holds the two steps `read_thing` and `read_measure`; `constructor_words.py` finds names in a sentence and says what a card may be set to; `constructor_draw.py` places the map;
`constructor_routes.py`; `co-constructor.js`, `.css`. No second engine and no second map: work is a flow of `flow_make`, the bench is the editor of `co-flows.js` (`Co.flows.open`), and the old Things drawing is gone: `#/flows/things` goes to `#/constructor`, which shows both maps in one way of drawing.
- **What a person can do.** See the company's own things with how many there are, their figures with the value of now, and the lines between them. Press one: what it is, how DMS knows, what it hangs together with, and work that fits it. One press or one sentence makes a flow. On the bench more things, figures, Netie's own records and next steps are one press away. Try, run, keep and come back are those of Flows, with the same guards.
- **Where it comes from**, the best first: `GET /v1/ontology/confirmed` (not in DMS yet), `GET /v1/ontology/review` (the confirm page of DMS, with a state for each), `GET /v1/ontology` (names without a state). With only the last one nothing is marked, nothing is drawn, no work rests on it, and the page says why.
- **Confirmed** is only `approved`, that DMS does not set aside, that has a name of its own, and for a link and a figure also with ends that hold. A state that is not known here is not a yes. What was refused is nowhere. Two confirmed things of one name cannot be used until one gets another name.
- **Rows** come through `/v1/chat/ask`, the way Crew asks DMS today, in one fixed sentence. DMS names in `ontology_used` what its answer rests on; an answer that does not name exactly the thing, figure and split that were asked for is thrown away.
- **When DMS changes under a flow.** A card holds the id. A new name follows by itself and is said on the card; another thing that takes the old name is not taken for it. Taken away, no longer confirmed, or not fitting the data: the run stops before a question is asked, with the name and what to do. The rest of the flow can still be changed.
- **DMS silent**: said on top; the last map stays, faded and with its time, without a mark and without work; Netie's own part of the map and its flows go on. A map is believed for 15 seconds on the page and 60 for a drawing, a silence for 15 and 20; a run always asks again.
- **In words**: a name counts whole, in one or in many (order, orders), never by nearness. What is not confirmed or not there is refused by its name before a model is asked, with sentences that work. If a model takes a thing that nobody named, the page says so. On the Flows page and in chat, names of two words and more mean the map ("late orders"); one plain word ("customers") still means Netie's own.
- **The picture**: columns, the one that others have one of to the right where room allows, lanes past cards, no line over a word (measured in the browser at three sizes with 0, 1, 5, 7 and 400 things, and in 1,000 random maps). Up to 32 things are drawn whole. Of more, the 24 that hang together most, a search over all, and "round this one" with up to 23 neighbours. On a phone it is a list that says the same.
- **Cortex's older skin**: an object, a point or an action that the ontology does not know keeps its name, is marked, and is not fetched, also when the place still says `warehouse.inventory`. Left as it is: "generate" there still takes inventory when a prompt names no object, and says "Assumed inventory".
- Limits: 1,000 things, links and figures each; 500 rows a step; a name over 120 letters or with letters that do not print cannot be asked for; a thing kept by hand in DMS (no table) is shown and cannot be read; nothing is dragged and no place is kept; which columns a thing has is known after its first try.
- **Tried against the real DMS app** (branch `claude/dms-ontology-ask`, in its own test setup with a made-up company): the map, a list with its linked thing, figures with and without a split, a new name and a refusal through DMS's own routes. The model there was a script. **Not tried:** a real model in DMS reading our sentences, so how often it answers them is not known; a DMS on PostgreSQL; a real customer's map; a phone in the hand; a screen reader.
- See it: `python -m tests.crew_constructor_dev --port 18871 [--things 400] [--state told|untold|down|off|nothing] [--dms http://127.0.0.1:PORT --space ID]`. Pictures: `python -m tests.crew_constructor_shots OUT told`. Prove it: `python -m tests.crew_constructor_rules` takes 37 guards out one by one and shows that a test fails.

For the joiner (part K). No new table, no new DB file, no new environment variable, no new package.
- `server.py`: `"constructor"` after `"flows"` in `COMPANY_PAGES`; `"co-constructor"` after `"co-flows"` in the list of styles.
- `signin.py`: `"/crew/constructor"` in `PARTS`. The router needs no line in `company_app.py`: `build_flow_router` brings it, because both use one model loop.
- `app.html`: the style `/co-constructor.css` after `/co-flows.css`; the script `/co-constructor.js` after `/co-flows.js` (it uses `Co.flows`); in the rail after Flows, `class="rail__extra" hidden`, `data-page="constructor"`, icon `M4 5h6v4.500H4zM14 9.700h6v4.500h-6zM4 14.500h6V19H4zM10 7.200h2v9.500h-2M12 12h2`.
- `tests/test_crew_company_ui.py`: `"constructor"` after `"flows"` in `PAGES`, and in `LATER`.
- Shared files changed with care: `business_ask.py` (`reply` gives the whole answer, `run` is as before), `flow_words.py`, `flow_make.py`, `flow_routes.py`, `co-flows.js` and `.css` (the Things drawing is out, `Co.flows` has more doors), `tests/crew_netie_fake.py` (`Dms.more`, a hook for other DMS routes).
- For part N: a thing of the map is `constructor.page().things[id]` (name, state, use, why, rows); its address is `#/constructor` until a chip needs one of its own.
- **DMS, to deploy**: `DMS_ONTO_ASK=1`, and DMS's own actor with the steward grant (`DMS_ACTOR_USER_ID`), else `/review` answers 404 or 403 and the page says that it cannot tell. That switch also changes `/v1/chat/ask` for that whole Space: from then on it answers only from what is confirmed. So confirm first, then switch.
- **The small read DMS lacks.** `/review` measures every item on the data each time and is for stewards. Wanted: `GET /v1/ontology/confirmed?space_id=ID`, read only, no steward grant, only `approved` items of exactly that Space, 200 also when empty:
  `{"space_id": "ID", "as_of": "2026-12-23T06:00:00Z",`
  ` "things": [{"id": "item id, the same for as long as it is the same thing", "name": "Order", "says": "one order from one customer", "key": ["order_no"], "rows": 60, "fields": [{"name": "order_no", "type": "number"}], "usable": true, "why": ""}],`
  ` "links": [{"id": "...", "name": "placed by", "from": "id of a thing", "to": "id of the one it has one of", "on": "customer_id", "usable": true, "why": ""}],`
  ` "figures": [{"id": "...", "name": "sales", "says": "...", "counted_on": "id of a thing", "unit": "RM", "formula": "SUM(amount)", "as_of": "", "now": "7,738 RM", "usable": true, "why": ""}]}`
  `usable` false with `why` in plain words is what DMS calls set aside. Crew asks for this route first and uses it on the day it is there; a test holds the shape.
- Another fault seen in DMS and not touched: `GET /v1/ontology` gives found and confirmed things together without a state.

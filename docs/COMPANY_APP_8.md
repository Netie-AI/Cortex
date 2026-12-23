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

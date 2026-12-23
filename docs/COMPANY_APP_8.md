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

As built (part C). `check.py` (the frame: names, the seal, what is refused), `check_kinds.py` (24 kinds of things that wait, each with its look, and the way back), `check_proof.py` (what lies behind: figures, answers of DMS, jobs; `check.db`), `check_routes.py`, `co-check.js`, `.css`.

- **What a person can do.** Home has "Check them". One thing stands on the screen: a table, slides, a letter, before and after, a page that runs in its frame, a film, a flow. Beside it stands what a yes does; folded are where the numbers come from (rows, day, the query as DMS gave it), what was done, who asked, which model, what changed since the last yes, and always what is not known. Yes, No with a line, Change it in words, Later, Take back. `#/check?at=<ref>` opens one thing, `#/check/all` the whole list.
- **One list.** It is Home's own (`Co.home.list()`), whose items carry a `ref` such as `table/<id>/<n>`. New on Home are the suggestions that waited only on their own page: tables, docs, skills, the plan, Netie's instructions, apps, jobs. At most 60 of a kind are listed; all are counted.
- **A yes is for what was shown.** The page sends the thing's own route with `x-crew-shown: yes <ref> <seal>`. `stands_before` reads the thing again before any route runs and refuses with 409 when it is another, was answered, or belongs to another route. It can only refuse. Without that header every route does what it did. Between that look and the write there is a short moment; cards of Netie and runs of flows close it with `seen`, the others by the version or state their own routes check.
- **Several at once** (at most 50, the list in view): cards of Netie, calendar suggestions, changes to tables and docs, tasks, notes and reports. All others say why they stand alone; a change that takes something out does too.
- **Keys:** J K Y N C D E (later) Z, 1 to 4 for choices, Enter for the next. Y must be pressed twice for what goes out. A press in the first 350 ms of a thing does not count.
- **Private.** Not mine, not for my role and never there are one answer. A job in a private thread is not told, and neither is one that could be two jobs. What I said here is seen by me only; the activity list gets the kind and the answer, no words.
- **Measured** (`crew_joined`, this machine, medians): one look 2 to 4 ms in the server; from an empty tab to the first thing 0.7 to 0.9 s with 16 waiting and 1.6 to 1.9 s with 2,016.
- **Tests:** `tests/test_crew_check.py`, `tests/test_crew_check_looks.py`, `tests/test_crew_check_ui.py` (Chromium). `python -m tests.crew_check_rules` takes 27 guards out one by one and shows that a test then fails. See it: `python -m tests.crew_check_dev [--many 2000] [--one] [--none] [--people]`.
- **Limits.** The query of an answer of DMS is there for what was asked since this build, the last 5,000 of them. No way back, and it is said: questions, approvals, searches, computers, lists of Netie, jobs. "Later" is kept in this browser.
- **Not tried:** four of the 24 kinds, which no test makes and nobody looked at: a film, a research report, a note of an automation and a stopped job. The other 20 were each looked at and pressed over the whole app. Also not: a real model, real DMS, real mail, a phone in the hand, Safari and Firefox, a screen reader.

For the joiner (part C). All of it is wired in this branch.
- `server.py`: `"check"` in `COMPANY_PAGES`, `"co-check"` in the styles, and `dependencies=[Depends(check_routes.stands_before(crew))]` on the app. `app.html`: `/co-check.css`, and `/co-check.js` last of the pages. No line in the menu: Home opens it (icon `check1`).
- `company_app.py`: `whole.include_router(build_check_router(crew, figures=figures))` before the docs router. `signin.py`: `"/crew/check"` in `PARTS`.
- `care.py` `DATABASES`: `"outputs/check.db"`, and the guide is made again. No environment variable, nothing for the deploy.
- `business_ask.HEARD` (each answer of DMS is told to `check_proof`), `netie_loop.answer(..., seen)`, `flow_make.answer(..., seen)` and their two routes. `company.js`: `api()` keeps `headers` beside `json`. `shell.js`: `ref` on a card, `Look.ready.heard`. `co-netie.js`: `Co.netie.drawn`. `co-today.js`: `Co.home`.
- With part N: where both changed one line in `co-today.js` and `co-mail.js`, take the line of part N and put `ref: "question/" + q.id`, `"task/" + t.id`, `"deal/" + x.id`, `"draft/" + d.id`, `"mail/" + t.id` behind its `id`. Both were tried together that way.
- A new kind that waits: `ref` in its `Look.needs`, one function in `check_kinds` with its row in `KINDS`, and its way back in `back`.

## Who edits what

Part N owns `links*.py`, `co-links.*`, `tests/test_crew_links*.py`, `tests/crew_links_dev.py`. Part C owns `check*.py`, `co-check.*`, `tests/test_crew_check*.py`, `tests/crew_check_dev.py`. Both may make small changes in the pages that show text or cards, and in the tables of the app (server, signin, care, app.html), each in its own copy; the joiner merges. Part C works without part N (plain links) and uses `Co.chip` when it is there.

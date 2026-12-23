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

**The two names other parts use, and their exact shape** (fixed; the files are `ui/co-links.js`, `links.py`):

- A thing is named by a *ref*, one string `kind/id`: `accounts/A-3`, `people/P-1`, `deals/D-2`, `tasks/T-12`, `projects/J-1`, `notes/N-4`, `docs/<id>`, `tables/<id>`, `rows/<table>.<row>`, `mail/<thread>`, `drafts/<n>`, `events/<id>`, `items/<id>`, `places/<id>`, `orders/<id>`, `flows/<id>`, `jobs/<id>`, `apps/<id>`, `films/<id>`, `files/<made-|own-|set-><id>`, `figures/<id>`, `helpers/<id>`, `chats/<id>`, `skills/<id>`, `past/<id>`, `questions/<id>`, `web/<id>`, `code/<owner>/<repo>/<path>#L10-L20`.
- In text the mark is `[Harbour Cafe](netie:accounts/A-3)`, the same that docs have. The label is only what a plain reader sees; the page always shows the name of now.
- `Co.chip(ref, {label, found})` gives an `<a class="ln">` at once, to put anywhere inline. Name, icon and state come a moment later, all of a page in one request. `label` is shown until then. `found: true` is the quiet look for what came from outside.
- `Co.linked(text, {from})` gives a `<span class="ln-t">` with the same words, in which every mark, id, address of this app and every name that is only one thing is a chip. `from: "outside"` is for words that came from outside (mail, a website, a file): what is found there is a dotted link, never a chip, and marks stay plain letters. Line breaks and spaces stay as they are; give the box `white-space: pre-wrap` where that matters. Both are safe to call with anything: `null` gives nothing.
- `Co.links.back(ref)` gives the block "What links here" for the page of one thing (empty until there is something).
- On the server: `links.resolve(refs, person)` gives `{ref: face}`, `links.found_in(text, person)` gives `[{a, b, ref} | {a, b, many: [refs]}]`; `person` is a `netie_brain.Person`, and `links.nobody()` is "what the whole company may see", for a job.

As built (part N). `links_text.py` (how a thing is written, no store), `links.py` (the one resolver, names in a text, what links here, what `@` offers), `links_about.py` (facts, words, what can be done, lines of code), `links_find.py` (tables, items, orders, flows, apps, films, skills and helpers in the one search), `links_routes.py`, `co-links.js`, `.css`.

- **What a person can do.** Read a name with its state in a line of text. Press: it opens beside from 1280 px, in full below that. Rest on it, or Space: a card with three facts and what can be done (Mark done, Date, Next step, New task, Ask Netie, Download), with the forms and routes that were there. Type `@` in a doc, a chat, a note and the notes of a task, deal or customer. Paste an address of this app into a doc. A task, a deal, a person, a note, an order and a file have a page now: `#/thing/tasks/T-12`, with "What links here".
- **Where.** Docs, Messages, Netie's room and dock, notes and time line of a customer, Home, Activity ("Ben changed *The week with Harbour Cafe*", no inner numbers any more), jobs, calendar notes and suggestions, notes of flows, proposals of the plan, orders, mail and past work as text from outside. "What links here" stands on customers, docs, items, letters, flows, apps, films, skills and old documents, and in the menu of tasks, deals and tables.
- **In a field** the letters are seen, so `@` writes `Harbour Cafe (A-3)`, which people and helpers both understand; other kinds get their mark. A name beside its number is one chip.
- **A name** is linked when the reader can see exactly one thing called that. One word is enough only for a customer, a person, a project or a helper, written with its capital letter, from 4 letters. Two of one name: a dotted word that asks which. What others have in private does not count and does not show.
- **Rights.** One function for each kind reads its rows with the rule of its own store. Not mine, not for my role, and never there are one answer (`HIDDEN`), before anything else is read. A doc is given to each reader with the names of now, and what is kept on the disk has no name of a private thing ("a private file"). Two people who read other words in one link are no conflict when both save.
- **From outside** (mail, old documents, files): only names and addresses of this app, dotted, with a card that only opens. Marks, ids and code stay letters there, and name nothing in "What links here".
- **What links here** comes from `find.db`: a new table `named`, and the name itself as a phrase. An index of an earlier build is read again behind the pages (`PRAGMA user_version`), letters too; until that is done old links are missing there and nothing else is.
- **Measured** (`crew_joined`, this machine, busy): a doc with 300 chips stands 0.8 s after the press, with one question for all of them; 300 tasks, 300 texts and their names answered in under 0.4 s; a line with a chip is as high as one without, at 700 px and wider.
- **Tests:** `tests/test_crew_links_text.py`, `tests/test_crew_links.py` (over the whole app, three people), `tests/test_crew_links_ui.py` (Chromium). `python -m tests.crew_links_rules` takes 41 guards out one by one and shows that a test then fails. See it: `python -m tests.crew_links_dev [--many 300] [--records 5000]`.
- **Limits.** Claims of a research report are buttons that open their source, so names in them are not linked. In a doc, words that a person types are linked only through `@` or a pasted address; a helper's new doc gets its links from its numbers and names. Rows inside a table keep the links they had. Films, apps and flows are found by name, not by what is in them. A person sees a change that somebody else made at the next look of the page (when the window gets the focus, or after 45 s), their own at once, also in the other window. Lines of code need read access to Contents on the kept GitHub key; at most 60 lines, kept in memory for five minutes, not shown to a viewer.
- **Not tried:** real GitHub (a stand-in answered), a real model, a phone in the hand, Safari and Firefox, a screen reader.

For the joiner (part N). All of it is wired in this branch.
- `server.py`: `COMPANY_PAGES` begins with `"links"`, and `"co-links"` is in the list of styles. `app.html`: `/co-links.css` last of the styles, `/co-links.js` right after `/company.js`. No line in the menu.
- `company_app.py`: `build_links_router(crew, figures=..., gathered=...)` before the docs router; `_Views.peek` is new. No new database file, no environment variable, nothing for the deploy.
- `signin.py`: `"/crew/links"` in `PARTS`, and `ASKS` with `("POST", "/crew/links/page")` in `may()`. `shared.py`: no tool, so no line.
- `docs_routes.py`: `links_find.connect(...)` in `Kit`, `for_reader(...)` round every doc that goes out, `/mention` is `links.offered`. `docs_store.py`: `_keep` and `save`. `find_index.py`: `named`, `BUILD`, `first_time`, `shows`, `rows`; `add()` takes `of` and `said`. `docs_find.py`, `mail.py`, `calendar_store.py`: they say what a thing belongs to.
- `company.js`: `api()` tells `Co.links.stale()` after each change, `show()` puts "What links here" under pages of one thing (`LINKED`), a page may have `up(r)`, `form` fields may have `links: true`, `Co.details(ref)` is a line for a menu.
- Two lines in `tests/test_crew_company_ui.py`: the page `thing`, and `url("data:image/svg+xml` for our own icons as a mask.
- A new kind of thing: one row in `links.KINDS`, one function in `links_about._ABOUT`, one pattern in `links_text.KINDS`; `test_the_parts_agree_on_names` holds them together. A new page that shows words: `Co.linked(text)`, and `{ from: "outside" }` when strangers wrote it. A text field where links may stand: `"data-links": true`.

## Part C: check one by one (`check.py`, `check_routes.py` prefix `/crew/check`, `ui/co-check.js`, `.css`)

- "Check them" on Home opens one calm screen: what waits for this person, one at a time, "3 of 12". Left: what it is, in one sentence, and the result itself as a picture, table, slide, letter or screen, big enough to judge. Right: the details, folded until asked for.
- Details, for everything that a helper, a flow, a job or a figure made: where the numbers come from (the figure, its date, the rows, and the question or SQL as DMS gave it), what was done step by step with what each step read and made, which model or none, who asked, what will happen on a yes, word for word, and what changed since the last time. Each named thing is a chip of part N. What is not known is said, never filled in.
- Yes, No with one line why, Change it in words, Later, and Take back where the thing itself can be taken back. The same routes and the same guards as today: this part adds no way to approve, it only shows and calls. A yes counts for exactly what was shown (its version or seal); if it changed meanwhile, it is shown again.
- Nothing that sends, pays, buys, deletes or touches a laptop or a computer is approved in bulk. Others may be, with the whole list in view.
- Keys: J, K, Y, N, C, D for details, Z. Works on a phone with one thumb.
- At the end: what was said yes and no to, and what happens next.

## Who edits what

Part N owns `links*.py`, `co-links.*`, `tests/test_crew_links*.py`, `tests/crew_links_dev.py`. Part C owns `check*.py`, `co-check.*`, `tests/test_crew_check*.py`, `tests/crew_check_dev.py`. Both may make small changes in the pages that show text or cards, and in the tables of the app (server, signin, care, app.html), each in its own copy; the joiner merges. Part C works without part N (plain links) and uses `Co.chip` when it is there.

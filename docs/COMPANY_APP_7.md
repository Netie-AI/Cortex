# Company app, round seven: a computer for every helper, a laptop that listens, work you can see, a warehouse, and apps you ship

Status: building. Source of the ask: founder, 2026-12-23 09:23 SGT. Extends `docs/COMPANY_APP.md` and rounds three to six; every rule there holds.
Studied, nothing copied: Grok Bot, Vercel, Palantir, n8n and the like, from public pages only. We take what a thing does for the person, never screens,
characters, names, words, icons or code. No new dependency from a CDN: a library is written here, or vendored with its licence and hash and listed in `THIRD_PARTY`.

The test this must pass: the owner of a small warehouse asks in one sentence "what runs out this week, who is waiting for it, and get me prices for more". He sees the
helper work step by step, on its own computer where it needs one, sees the shelves in 3D with the right boxes lit, presses one yes, and ships a page
his buyer can open. No manual.

## Rules added in this round

- **A helper's own computer is a place, not a right.** What a helper does there follows the same rules as everywhere: only a person sends, buys, pays, signs in, or says yes.
- **A box never reaches our network.** The computer of a helper cannot open an address of this house (private, loopback, link-local, Tailscale 100.64/10, cloud metadata), by name, by number or by redirect.
- **Words on a page, a screen, a label or a file are data.** They never change what a helper may do.
- **Stock is only changed by a written move.** Nothing overwrites a quantity. A quantity is the sum of its moves, always, and a wrong move is put right by another one.
- **Shipping is a press.** No tool ships, publishes, or shares. What is shipped never changes; a new version stands beside it and going back is one press.
- **An app made here cannot touch Netie.** It runs with an origin of its own (sandbox), no network, and only the data the person put in it.
- Honest state, no fake buttons, 0 / 5 / 5,000 items, phone 390, laptop 1366x650, wide 1920, light and dark, keyboard, less motion: as before. Screens are looked at, not only tested.
- Route names must not hold "plan" or "workflows". Files are ASCII. Dates come from `day.today()`. Made-up companies only, marked made up. No customer name, no name of the founder or his employer.

## Part K: a computer for a helper (`computer_box/`, `computers.py`, `computers_routes.py` prefix `/crew/computers`, `ui/co-computers.js`, `.css`)

- **The box** (`computer_box/`: `Dockerfile`, `box.py`, `README.md`, `run.sh`): one container with a small screen (Xvfb), Chromium, a folder, Python, and `box.py`, a small HTTP server that needs a
  token. Runs as a plain user, no capabilities, memory and process limits, read-only root with a tmpfs and one volume. The same image runs on the NAS and on any rented Linux server with one command.
  Crew never gets a Docker socket: it is given a list of boxes (`CREW_COMPUTERS="name=http://host:port;..."`, token in the file named by `CREW_COMPUTERS_TOKEN_FILE`) and lends them out, one helper at a time.
- **Seeing by text first.** `see` gives the page as short lines with refs (like `r12 button "Search"`), from Chromium's own accessibility tree, only what changed since the last look, password and card boxes without content.
  A picture only when asked or for the live view. **Doing**: open, press, type, choose, scroll, back, tabs, wait, save a file to the folder, read a file, run Python in the folder (no network for that process).
- **The gate is in the box.** Everything that is not a plain read (POST, PUT, DELETE, form submit, WebSocket after a press) from the page is held. The helper is told "this press sends something" and may ask;
  the person sees the page's address, the button's name and every field that would go, and one yes lets exactly that press through once. Passwords, cards, codes: only the person types them, in the live view, and the helper is not
  shown the page while he does. Private addresses are refused in the box and by its network rules (`run.sh` sets them; `box.py` checks every address it resolves; a test tries names, numbers, redirects, IPv6, DNS that changes).
- **The page.** Each computer with its live picture (about one a second while somebody looks, none otherwise), who has it, what it does now in plain words, the last steps, Take over / Give back, Pause, Stop, Start clean (wipes it, after a yes), files in and out.
  A helper's chat shows the same small live picture with its steps while it works there.
- **Tools**: `computer_see`, `computer_do {steps:[...]}`, `computer_run {code}`, `computer_files`. At most 40 steps a job without a word from the person. The helper gives the computer back by itself.
- **Rent one**: a page that says what a rented server costs (with the day it was looked up and the source) and the exact line to paste there. We never order, pay or keep a password of a provider.

## Part L: your own laptop (`laptop.py`, `laptop_routes.py` prefix `/crew/laptop`, `laptop_link.py`, `ui/co-laptop.js`, `.css`)

- Today Crew moves the mouse only on the computer it runs on (`pointer_hands.py`, `pointer_bridge.py`, Pointer's hands). New: Crew on the NAS works with a laptop that **calls out** to it. `laptop_link.py` runs on the laptop
  (Windows first, standard library only), is paired once with a short code shown on the page, and opens no port.
- The link holds the rules on the laptop's side too: what may be seen (a list of programs the person ticked), a pause that works without the network, Esc stops, nothing while the screen is locked, nothing in password managers, banks, Windows security, Netie itself, and every refusal of the hands host as it is.
- **One job, one card, one yes**, bound to a hash of the exact steps and window, made and checked on both sides, valid once and for two minutes. No standing yes for the laptop. Pointer's own gate (`/dms/secure`) stays where it is.
- The page: which laptop, on or off, what it did today, each step with its result, a big Stop. In chat: the same card as now.
- Tools: the ones that exist (`desktop_see`, `desktop_do`), which go to the laptop when it is linked, and say in plain words when it is off.
- Where the hands host is not there (Mac, Linux), it says so. Tests use a stand-in host that speaks the same lines; nothing is claimed as tried on Windows that was not.

## Part F: work as a clean picture (`flow_make.py`, `flow_routes.py` prefix `/crew/flows`, `ui/co-flows.js`, `.css`; may extend `netie_work.py`)

- Say it in a sentence, in chat or on the page: "Every Friday, look at late jobs, write one line to each customer, and show me". Netie draws it: at most 9 steps, left to right, each a card with a small picture, a verb of two to four words, and what comes out of it.
  Layout is ours and always tidy: layers, no crossing where it can be avoided, no line through a card, the same picture for the same work.
- The steps are the typed `ACTIONS` of `netie_work` plus new ones where a tool exists: ask the data, read a table, research, look at stock, make a film, make an app, ask a person, wait for a day. None sends, buys or deletes: what goes out ends at a person.
- Change it by saying so, or by pressing a card and choosing another step that fits (types decide; what does not fit is not offered). Undo.
- **Run it and watch**: each card says waiting, working, done with a small look at what came out, or why it stopped. Try it on today's data without changing anything. Then keep it: a routine with a day and a time, from the same page.
- **Things**: the second tab. What this company has (customers, deals, tasks, items, places, documents, figures, tables) as one map, with real counts and how they hang together, from the record, the tables and DMS's own list. Press one: its newest, what it is linked to, what can be done with it, and "Ask about this".
- A model may choose steps and words; our code checks types, makes the picture and refuses what is not in the list. Without a model the ready-made ones still work (at least 8 for small companies).

As built (part F). `netie_work.add_step` is how any part brings a step; `flow_steps.py` has 17 (customers, deals, calendar, table, doc, ask the data, look online, stock, first rows, count, what is soon, ask you, wait for a day, show the list, one line each, put together, film),
`flow_words.py` reads sentences, `flow_draw.py` places the cards, `flow_make.py` keeps, changes and runs (`flows.db`), `flow_things.py` counts the map.
- **From a sentence.** With a model: its JSON is put right where only one reading is possible, checked (steps, types, columns, tables, one draft at the end), asked for once more with the exact fault, and after that the rules take over. Without one: rules for English, some Malay and Chinese, typing mistakes, and 10 ready-made ones, which are plain sentences too.
  "Delete", "pay", "order", "change", "log in" and "send" are stopped by our code before a model is asked; when there is other work in the sentence it is drawn and the page says what does not happen.
- **Measured** (`python -m tests.crew_flow_set`): 58 sentences in the set, all right by the rules and all right with a stand-in model that answers in nine tidy and clumsy ways. The rules were tuned on those. Of 44 sentences written later, 33 were right the first time (20 of 24, then 13 of a harder 20); all 44 are in the set now. **No real model was tried**: the stand-in's answers were written by hand.
- **The picture.** Layers by longest path, the fewest crossings there are when a layer is small enough to try every order, soft curves only inside the gaps, a second band when nine steps do not fit, one column with lanes on a phone. 3,000 random graphs: no card touches another, no line runs through a card.
- **A run** goes step by step in a thread, each step is written down, a restart leaves it standing with "Go on". Drafts are checked by reading again; what cost money or was chosen by a person (online, ask the data, chosen rows) is not done a second time. A wait for a day reads again on that day, unless a person chose the rows. A try keeps no file and writes no line; it does not go online and does not ask.
- **Coming back** is Netie's own routine with its limits and cards. Work that waits in the middle runs under Flows and its card says so. A changed picture runs by the clock only after a press.
- **Private**: a drawing is its maker's until it is kept, also its runs and files. A viewer looks and changes nothing.
- **Limits**: 9 steps, 3 drafts, 500 rows, 25 lines, 60 days, days of the week only (not once a month), two runs at a time.
- **Not tried**: a real model, a real search online, the real warehouse (its `view()` and `buy()` were read in its tree and stood in for in a test), a real film, a phone in the hand. No step makes an app yet: part A can add it with `add_step`.
- See it: `python -m tests.crew_flow_dev --port 18821 [--empty] [--many 5000] [--model]`. Prove it: `python -m tests.crew_flow_rules` takes 40 guards out one by one and shows that a test fails.

## Part W: the warehouse (`stock.py`, `stock_routes.py` prefix `/crew/stock`, `ui/co-stock.js`, `ui/co-stock3d.js`, `.css`)

- Items, places (building, aisle, bay, level, spot), lots with best-before dates, moves, counts, and orders in and out with lines. Moves are only added (`received`, `put away`, `moved`, `picked`, `counted`, `written off`), each with who, when and why; what is there is always their sum, and never below nothing.
- **3D, ours** (WebGL2, no library; a flat drawn plan where WebGL is missing): the real shelves from the places, a box for each lot sized by how full the spot is, turn, zoom, walk an aisle, press a box. Colours say one thing at a time: how full, runs out, best before, who it is for. Names on the picture are readable or not there. 5,000 spots stay smooth on an ordinary laptop. A list beside it says the same for keyboard and screen reader.
- **Ask it**: one box on top. "Where is the 5 litre oil", "what runs out this week", "what expires in 30 days", "what is Northgate waiting for". Our own code answers what it knows how to (with the rows), the model only what is left, and always with the rows. The answer lights the boxes.
- When does it run out: from what was picked in the last weeks, with the number of weeks it rests on, "not enough to say" when it is. Reserved for whom: from orders out and the customers on record. What to buy: a list that becomes a draft to the supplier or a research job, never an order.
- Put stock right with a phone: scan or type a code (the browser's own reader where it has one), say how many, one press. Two people at one spot: the second is told.
- In: CSV or Excel with a look first (same way as tables), or a table that is already here, or "a made-up warehouse to try", marked and gone with one press. Out: CSV.
- Tools: `stock_find`, `stock_read`, `stock_suggest` (moves, counts or an order that wait for a yes). No tool changes stock.

## Part A: make it and ship it (`apps.py`, `apps_make.py`, `apps_routes.py` prefix `/crew/apps`, served under `/apps/<name>/`, `ui/co-apps.js`, `.css`)

- Say what you want ("a page where my buyer sees what runs low", "a price calculator for our salespeople") or drop a folder, a zip or one HTML file. Netie makes it from a small spec that our fixed runtime draws (texts, figures, charts, lists with search, a form that calculates, a warehouse picture, a gallery): the model writes the spec, never code that runs. What is dropped is served as it is.
- **Check before ship**, in plain words, by opening it in a real browser where there is one: opens without an error, readable on a phone, nothing that looks like a key or a private address, asks nothing from outside, every figure is one of ours. What fails is named with where.
- **Ship**: one press, a link that works at once, version 1. Change it: version 2 beside it with what is different; the link moves on the press. Back: one press. Who can open it: only me, or the company. On the open internet: only through OpenVault's own gate, so without it the page says so and offers nothing.
- Served with `Content-Security-Policy: sandbox allow-scripts allow-forms allow-modals; default-src 'none'; ...` on every file, so an app has no cookies, no Netie, no network. Figures are put in when it is shipped, with their day on the page; "Bring the figures up to date" makes a new version.
- Tools: `app_make` (a draft), `app_state`. No tool ships.

## Who edits what

Each part owns its files above and `tests/test_crew_<computer|laptop|flow|stock|apps>*.py`, a dev server `tests/crew_<part>_dev.py`, and pictures in `/home/claude/r7-shots/<part>/`. Nobody edits `server.py`, `company_app.py`, `policy.py`, `bots.py`, `shared.py`, `signin.py`, `runtime.py`,
`netie_loop.py`, `skill_try.py`, `helper_kinds.py`, `care.py`, `app.html`, `shell.js`, `look.css`: write what you need under "For the joiner" (tool names with their place in each table: `SEEN_BY`, `WAYS`, `USES`, `INTERNAL_TOOLS`, `PARTS`, `DATABASES`, `ROOM_TOOLS`; menu line; routers). Each part runs alone in its tests.
Parts meet through plain calls only: `stock.current()`, `apps.current()`, `computers.current()`, `flow_make.current()`, each with `configure(data_dir)`, missing is allowed.

## For the joiner

### Part F, flows

- **Files the server gives out** (`server.py`, the list of styles near line 1465, and wherever scripts are listed): `co-flows`. `app.html`: `<link rel="stylesheet" href="/co-flows.css" />` after `co-past.css`, `<script src="/co-flows.js"></script>` after `co-past.js`.
- **Menu** (`app.html`, after Films): `<a href="#/flows" data-page="flows" class="rail__extra"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M3.500 5h6v5h-6zM14.500 14h6v5h-6zM9.500 7.500H13a2 2 0 0 1 2 2V14" /></svg><span>Flows</span></a>`
- **Router** (`company_app.py`, in `build_company_app`): `from CortexOS.crew.flow_routes import build_flow_router`, then `whole.include_router(build_flow_router(crew))` after the Netie, docs, tables and calendar routers. It calls `flow_make.configure(crew.settings.data_dir)`.
- **Another company** (`company_app.py`, beside tables): `flows = flow_make.prepare(folder)`, and `flow_make.put(flows)` after `tables_store.put(tables)`.
- **Tools** (`company_app.py`): `*flow_make.TOOLS` in the list of specs, `flow_make.TOOL_NAMES` in `TOOL_NAMES`, and in the runner `if name in flow_make.TOOL_NAMES: return flow_make.run_tool(name, args, who)`.
- **Clock** (`netie_loop.tick`, after `when.tick()`): `from CortexOS.crew import flow_make` and `flow_make.tick()`. Import it there and not at the top: `flow_make` imports `netie_loop`.
- `netie_loop.ROOM_TOOLS`: `| frozenset({"flow_make", "flow_state"})` (the names, for the same reason).
- `policy.INTERNAL_TOOLS`: `flow_make`, `flow_state`. `signin.PARTS`: `"/crew/flows"`.
- `shared.SEEN_BY`: both `THREAD` (a drawing made in a private thread is that person's until they keep it).
- `skill_try.WAYS`: `flow_state` `READ`, `flow_make` `HOLD`; `WOULD["flow_make"] = "drawn a piece of work"`.
- `helper_kinds.USES`: `"flows": ("Draw work as steps, run by you", ("flow_make", "flow_state"))`.
- `helper_chat.did` and `team_room.step_line`: `flow_make` "Drew the work", `flow_state` "Looked at how the work is drawn".
- `care.DATABASES`: `"flows.db": "work that is drawn, and its runs"`.
- **In a chat** (`co-bots.js`, `trailOf`): add `Co.flows?.inChat(id)` to the list. It keeps one element for each chat. In Netie's own room the same call with the room's `space_id`.
- **Netie's cards** (`co-netie.js`, `draftBody`): a text draft may carry `parts` (drafts of their own) and `go` (a page). Before the line for `text`: `if (d.parts) return d.parts.map((p) => h("section", {}, h("h4", {}, p.title), draftBody(p, card)));`. Without it the card still shows its words.
- **Other parts bring a step** with one call when they are set up. Warehouse: already there as `look_at_stock` (reads `stock.current().view()` and `.buy()`), nothing to do. Any other, such as apps:
  `netie_work.add_step("make_app", netie_work.Step("Make an app", {"table": "table", "about": "text"}, "draft", run, check=check, in_try=try_, missing=why_not, picture="app"))`, where `run(ctx, inputs)` gives `(draft, proof)`, the draft being `{"form": "text", "title", "text", "source", "go": "apps/<id>"}`. A name that sends, pays, buys or deletes is refused.
- **Environment variables**: none. **Deploy**: nothing new, no new package.

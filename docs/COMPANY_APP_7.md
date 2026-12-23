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

## Part W: the warehouse (`stock.py`, `stock_routes.py` prefix `/crew/stock`, `ui/co-stock.js`, `ui/co-stock3d.js`, `.css`)

- Items, places (building, aisle, bay, level, spot), lots with best-before dates, moves, counts, and orders in and out with lines. Moves are only added (`received`, `put away`, `moved`, `picked`, `counted`, `written off`), each with who, when and why; what is there is always their sum, and never below nothing.
- **3D, ours** (WebGL2, no library; a flat drawn plan where WebGL is missing): the real shelves from the places, a box for each lot sized by how full the spot is, turn, zoom, walk an aisle, press a box. Colours say one thing at a time: how full, runs out, best before, who it is for. Names on the picture are readable or not there. 5,000 spots stay smooth on an ordinary laptop. A list beside it says the same for keyboard and screen reader.
- **Ask it**: one box on top. "Where is the 5 litre oil", "what runs out this week", "what expires in 30 days", "what is Northgate waiting for". Our own code answers what it knows how to (with the rows), the model only what is left, and always with the rows. The answer lights the boxes.
- When does it run out: from what was picked in the last weeks, with the number of weeks it rests on, "not enough to say" when it is. Reserved for whom: from orders out and the customers on record. What to buy: a list that becomes a draft to the supplier or a research job, never an order.
- Put stock right with a phone: scan or type a code (the browser's own reader where it has one), say how many, one press. Two people at one spot: the second is told.
- In: CSV or Excel with a look first (same way as tables), or a table that is already here, or "a made-up warehouse to try", marked and gone with one press. Out: CSV.
- Tools: `stock_find`, `stock_read`, `stock_suggest` (moves, counts or an order that wait for a yes). No tool changes stock.

As built (part W). Files: `stock.py` (the file, the sums, orders, runs out, what to buy, the three tools, `picture()`), `stock_ask.py`, `stock_files.py` (in and out), `stock_sample.py` (the made-up one), `stock_routes.py`;
pages `co-stock.js`, `co-stock3d.js`, `co-stock.css`. All of it lies in `stock.db` in the company's folder. Nothing new is installed.

- **The sum.** Triggers in the file add every move up and refuse less than nothing, a changed move and a move taken out. On every start the kept sums are checked against the moves; where they differ, the moves are right. Quantities are whole thousandths.
  Each press carries a key and is written once. A count says what the page showed (`seen`): if something else is there, nothing is written and the second person reads who did what. A wrong move is put right once, by a move the other way that names it.
- **Runs out** = what is there / (picked in the last 8 weeks / days on which there was any). Fewer than 3 whole weeks here, or picks in one week only: "not enough to say". Picks put right do not count. The busiest week gives the early date. Every date says how many weeks it rests on.
- **For whom**: the order due first gets first, from the lot whose date ends first; a lot past its date is for nobody. An order is a note here: it sends and buys nothing. A new order to a customer with exactly one same name on record is linked to it (`account`). `deal` is kept when sent, but the page has no field for it.
- **What to buy**: enough for 4 weeks after it comes (7 days when nobody said how long that takes), less what is there and on its way. "Write to them" and "Find prices" only put words into Netie's box; the person sends them.
- **Asking** (`GET /crew/stock/ask?q=`): where, how many, runs out, expires, who waits, what is coming, aisle / building / place, room, not picked, picked, what to buy; English and simple Malay. What was not understood is named. The model comes only after that,
  sees at most 60 items, and may name one of these questions or point at rows; a sentence with a figure that is in none of its rows is thrown away. That check is on figures only: a wrong word without a figure can still get through, so the rows always stand beside it.
- **The picture**: 6 draw calls (one or two more while something is lit), 440,000 triangles for 5,000 spots. The page's own work in a frame is about 2 ms. Measured without a graphics card, on a busy machine: 3 frames a second with 5,000 spots, 4.7 s from the menu to the picture, 0.9 s to lay all out again after a move.
  **Not measured: any real graphics card**, so "smooth on an ordinary laptop" is expected, not proven. Without one the page begins with the flat drawing from 1,500 spots on, with a button for both. Nothing is drawn while nothing moves.
- **The made-up warehouse** is a file of its own (`stock-try.db`) and is only offered while there is no warehouse here. One press takes it away; for a day it can be brought back.
- A file or a table is a count: it writes the difference to what the list says, so the same file twice changes nothing. What is not in the file stays. If something moved since the look, it asks to look again. Limits: 10 MB, 20,000 rows, items and places each.
- Bays: one aisle has shelves on both sides, odd bays left and even bays right; "This warehouse" can say one side. The picture follows the codes, not a measured floor.
- Not tried: a real phone, a camera (it needs https and a browser with `BarcodeDetector`; otherwise there is no scan button and the code is typed), a real model, a screen reader, Safari and Firefox, a real customer's file.
- Not in it: prices and worth of stock, printing labels, serial numbers, two units for one item, moving a box by dragging it.
- See it: `python -m tests.crew_stock_dev --port 18797 [--empty] [--many 5000]`. Prove it: `python -m tests.crew_stock_rules` takes each of 32 guards out and shows that its test fails.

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

### From part W (the warehouse)

- `server.py`: `"co-stock"` in the tuple of styles; `"stock3d", "stock"` in `COMPANY_PAGES` (files `co-stock3d.js` and `co-stock.js`).
- `app.html`: `<link rel="stylesheet" href="/co-stock.css" />` after `co-past.css`; `<script src="/co-stock3d.js"></script>` and then `<script src="/co-stock.js"></script>` after `co-past.js`, in this order. Menu line after Tables:
  `<a href="#/stock" data-page="stock" class="rail__extra" hidden><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 19.500V9l8-4.500L20 9v10.500M7.500 19.500v-8h9v8M7.500 15.500h9" /></svg><span>Warehouse</span></a>`
- `company_app.py`: import `stock`; `| stock.TOOL_NAMES` in `TOOL_NAMES`; `*stock.TOOLS` in `specs()`; in `_do`: `if name in stock.TOOL_NAMES: return stock.run_tool(name, args, who)`;
  in `open_company`: `goods = stock.prepare(folder)` beside the other `prepare` calls and `stock.put(goods)` beside `tables_store.put(tables)`;
  in `build_company_app`: `from CortexOS.crew.stock_routes import build_stock_router` and `whole.include_router(build_stock_router(crew))`, after the tables router.
- `signin.py`: `"/crew/stock"` in `PARTS`.
- `policy.py`: `"stock_find", "stock_read", "stock_suggest"` in `INTERNAL_TOOLS`, beside `table_suggest`: none of them changes stock.
- `helper_kinds.py` `USES`: `"stock": ("The warehouse, as suggestions", ("stock_find", "stock_read", "stock_suggest")),`
- `shared.py` `SEEN_BY`: `stock_find stock_read` in the line of tools that only read (where `table_list table_read` stand), `stock_suggest` in the `COMPANY` line; and `"stock_suggest": "a suggestion for the warehouse"` in the words of what is asked.
- `skill_try.py` `WAYS`: `stock_find stock_read` in `READ`, `stock_suggest` in `HOLD`; `WOULD`: `"stock_suggest": "suggested moves in the warehouse"`.
- `netie_loop.py` `ROOM_TOOLS`: `| stock.TOOL_NAMES`.
- `care.py` `DATABASES`: `"stock.db": "the warehouse"`, `"stock-try.db": "a made-up warehouse to try"`. The guide book is made again after that.
- Environment variables: none. Deploy: nothing beyond the new files; the camera needs https.
- For part A: `stock.picture(colour="runs|best|full|who", light=[ids], names=True)` gives JSON; `co-stock3d.js` alone draws it: `Shelves.picture(element, json)`. The element needs a height. Tested under `default-src 'none'` with only a script allowed.
  Use `names=False` for a page that people outside the company may open. For part F: `stock_ask.answer(stock.current(), "what runs out this week")` gives `say`, `rows`, `light`.

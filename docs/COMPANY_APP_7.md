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

## Part A: make it and ship it (`apps.py`, `apps_make.py`, `apps_routes.py` prefix `/crew/apps`, served under `/apps/<name>/`, `ui/co-apps.js`, `.css`)

- Say what you want ("a page where my buyer sees what runs low", "a price calculator for our salespeople") or drop a folder, a zip or one HTML file. Netie makes it from a small spec that our fixed runtime draws (texts, figures, charts, lists with search, a form that calculates, a warehouse picture, a gallery): the model writes the spec, never code that runs. What is dropped is served as it is.
- **Check before ship**, in plain words, by opening it in a real browser where there is one: opens without an error, readable on a phone, nothing that looks like a key or a private address, asks nothing from outside, every figure is one of ours. What fails is named with where.
- **Ship**: one press, a link that works at once, version 1. Change it: version 2 beside it with what is different; the link moves on the press. Back: one press. Who can open it: only me, or the company. On the open internet: only through OpenVault's own gate, so without it the page says so and offers nothing.
- Served with `Content-Security-Policy: sandbox allow-scripts allow-forms allow-modals; default-src 'none'; ...` on every file, so an app has no cookies, no Netie, no network. Figures are put in when it is shipped, with their day on the page; "Bring the figures up to date" makes a new version.
- Tools: `app_make` (a draft), `app_state`. No tool ships.

As built (part A). `apps.py` keeps pages, drafts, versions and the link, and holds the two tools; `apps_make.py` goes from words to a page and changes it; `apps_spec.py` says what a page may be and what is different; `apps_data.py` reads tables,
figures and the warehouse; `apps_formula.py` the sums; `apps_ready.py` eleven ready pages and the changes that need no model; `apps_look.py` colours, the finished file and the headers; `apps_files.py` what is dropped in; `apps_check.py` the look in a browser; `apps_routes.py`.
`ui/app-run.js` and `.css` are the runtime. They go into each page, so a shipped page keeps the runtime it was shipped with. It is one file of about 70 KB that opens anywhere.
- **What goes out** has a sandbox without `allow-same-origin`, no network, nosniff, no referrer, no-store. A page made here runs only its own script, by its hash. A dropped page lies in a frame of ours, because a page on top can go to another address and take words along; `frame-src` forbids it.
- **Its own files.** A sandbox sends no cookie, so a dropped page asks for its files with a pass in their address (`/apps/<name>/~<pass>/`). It is for one person, one page and one version, lives 12 hours at most, in memory only (after a restart the page is loaded again), and ends with the sign-in and with the right to open the page.
- **Two things a browser does not shut off** were found by measuring: WebRTC goes past the header, and a blocked jump to another site still looks up that site's name. So the look finds a page that does either, and it cannot be shipped or waved through. A script that is written to hide it until later could still get a name or typed words out of its own page. It never gets anything of Netie.
- **Versions.** Files lie under the hash of their bytes and are read against it. The database refuses to change or remove a version, or to point the link at one that is not there. Ship takes exactly the draft that was seen. A name in an address is looked up in the list of the version, never used as a path.
- **Private.** Everybody else gets the answer of a name that never was. So every link ends in four random signs until the page is the company's, no name is given twice, and Activity says nothing of a private page.
- **A model** chooses parts, columns and words. A figure in a text or a sum must have been said by the person (15% also as 0.15, 1.15 and 0.85); names, promises, addresses and phone numbers too. What does not hold goes back once, then it is left out and said. It does not see that a true word is used wrongly, so the page asks the person to read the words.
- **The look** starts a Chromium of this computer through a pipe, without network, up to 25 s (`CREW_BROWSER` names one, `none` turns it off). It reads the finished page back: each figure must be in its data. No browser: those lines say "not looked at" and shipping stays possible. Windows and Mac have no look yet: only Linux was built and tried on.
- **Limits.** 14 parts, 5,000 rows in a list, 500 pages, 2,000 files and 80 MB in a dropped page (60 MB sent), 40 pictures, 40 steps of undo. Made-up figures are marked on the page and never go out.
- See it: `python -m tests.crew_apps_dev --port 18877 [--empty] [--many 500]`. Prove it: `python -m tests.crew_apps_rules` takes each of 53 guards out and shows that its test fails.
- Not tried: a connected model (the answers in the tests are written by hand), Safari and Firefox, a real phone, a proxy in front, the open internet. Not in it: pages in the one search, a page that takes in answers, pictures out of a table.

## Who edits what

Each part owns its files above and `tests/test_crew_<computer|laptop|flow|stock|apps>*.py`, a dev server `tests/crew_<part>_dev.py`, and pictures in `/home/claude/r7-shots/<part>/`. Nobody edits `server.py`, `company_app.py`, `policy.py`, `bots.py`, `shared.py`, `signin.py`, `runtime.py`,
`netie_loop.py`, `skill_try.py`, `helper_kinds.py`, `care.py`, `app.html`, `shell.js`, `look.css`: write what you need under "For the joiner" (tool names with their place in each table: `SEEN_BY`, `WAYS`, `USES`, `INTERNAL_TOOLS`, `PARTS`, `DATABASES`, `ROOM_TOOLS`; menu line; routers). Each part runs alone in its tests.
Parts meet through plain calls only: `stock.current()`, `apps.current()`, `computers.current()`, `flow_make.current()`, each with `configure(data_dir)`, missing is allowed.

## For the joiner

### Part A (apps)

- `company_app.py`: import `apps, apps_routes`; `TOOL_NAMES | apps.TOOL_NAMES`; `*apps.TOOLS` in `specs()`; in `_do`: `if name in apps.TOOL_NAMES: return apps.run_tool(name, args, who)`; in `open_company`: `pages = apps_routes.prepare(folder)` with the others that are made ready, `apps_routes.put(pages)` with the others that are put;
  after the outputs, tables and (if joined) stock routers: `whole.include_router(apps_routes.build_apps_router(crew, view=figures))`. Nothing else is needed for the warehouse: `apps_data` reads `stock.current()` by itself.
- Tools: `SEEN_BY`: `app_make app_state` as `THREAD` (a page made in a private thread is that person's alone). `INTERNAL_TOOLS`: both. `ROOM_TOOLS`: both. `WAYS`: `app_state` as `READ`, `app_make` as `HOLD`; `WOULD["app_make"] = "made a draft of a page"`. `USES`: `"apps": ("Make pages and small tools, as drafts", ("app_make", "app_state"))`.
- `signin.py`: `PARTS` gets `"/crew/apps", "/apps"`. Beside `_FORM`: `_APP_FILE = re.compile(r"/apps/[a-z0-9-]{3,48}/~[A-Za-z0-9_-]{32}/.*")`. In `Gate._refusal`, as its first line after `no` is defined: `if method in SAFE and _APP_FILE.fullmatch(path) and not scope.get("root_path"): return None`.
  And so that a link in a message leads to the page after the sign-in (the cookie is `strict`, so a first click from another site comes without it), before the redirect to `/signin`: `if method == "GET" and re.fullmatch(r"/apps/[a-z0-9-]+/", path): return RedirectResponse(f"/signin?to={path}", 303, {"Cache-Control": "no-store"})`.
- `ui/signin.js`, first line of `into`: `const to = new URLSearchParams(location.search).get("to") || ""; if (/^\/apps\/[a-z0-9-]+\/$/.test(to)) return location.replace(to);`
- `server.py`: `"apps"` in `COMPANY_PAGES`, `"co-apps"` in the list of styles. Not `app-run.js` and `app-run.css`: they are read by `apps_look` and served by nobody.
- `app.html`: `<link rel="stylesheet" href="/co-apps.css" />`, `<script src="/co-apps.js"></script>` after `company.js`, and after Films in the rail:
  `<a href="#/apps" data-page="apps" class="rail__extra" hidden><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M4.5 5h15v14h-15zM4.5 9h15M7.5 7h.01M10 7h.01M8 12.5h5M8 15.5h8" /></svg><span>Apps</span></a>`
- `care.py`, `DATABASES`: `"apps/apps.db": "pages you made and shipped"`. The files beside it, `apps/blobs/`, belong to it: a backup of the data folder takes them along.
- Deploy: `apt install chromium` in the image for the look, or `CREW_BROWSER=/path`. Without it apps work and the look says what it could not see. As root Chromium runs without its own sandbox, so run Crew as a plain user. A proxy must pass `Host` on as it came (Caddy and Tailscale do).
- `tests/test_crew_skills_app.py`, the table of example calls: `"app_state": {}, "app_make": {"ask": "a price list"}`.
- These lines were put into a copy of the repo once and tried with the real server, sign-in and browser: it held, and so did the tests of the tools of rounds five and six.
- After the join `tests/crew_apps_gate.py` finds `_APP_FILE` in `signin.py` and changes nothing any more.

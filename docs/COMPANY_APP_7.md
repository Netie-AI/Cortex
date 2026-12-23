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

As built (part K). In `computer_box/`: `box.py` (server, folder, start), `browser.py` (seeing, doing, holding), `door.py` (the only way out), `gate.py`, `gate_check.py`, `look.py` (page to lines), `pipe.py`, `page.js`, `runner.py`,
`prove.py`, `run.sh`, `seccomp.json`, `Dockerfile`, `README.md`. In Crew: `computers.py` (lending, steps, yes), `computers_tools.py` (the four tools), `computers_routes.py`, `co-computers.js`, `.css`.
- **Three containers for one computer, not one.** Box and programs have no network at all (`--network none`); a small door beside them opens public addresses only and connects to the number it checked. No firewall rule, so Unraid and Ubuntu are the same.
- **No WebSocket client:** Chromium is spoken to over a pipe, so there is no debugging port for a page or a program to find.
- **The gate** stops each request of the whole browser before it leaves and keeps it as it is. The yes is bound to its hash and lets it go once. At every start 11 pages try to get past it; if one does, the browser stays shut.
- A plain read is held when its address or button says logout, delete, confirm, buy and the like, when a form writes words into an address, or when it carries what was typed. A name from the record in an address or in typed words is held too.
  A website that acts on a harmless-looking read is not caught. Live connections (WebSocket) are always shut. Pages that load by POST need a yes and may work badly.
- **Taking over:** only that person gets the picture and the keys. The helper gets nothing. What is typed into password, card and code boxes stays in the box's memory, to cover it wherever a page shows it again. No picture is kept anywhere.
- **Lending:** one row, one computer, and the file refuses a second. Given back 45 s after the helper's turn ended, after ten idle minutes, after Stop, after a restart. Another chat gets it wiped; the same chat finds its sign-ins again. Files stay here 30 days.
- **40 steps**, then "Go on". Steps are kept in plain words without what was typed and without what stands behind the `?` of an address. A private thread's computer shows others only "In use".
- An answer that comes while the helper does not wait goes to it as the person's next message.
- Limits: 6 tabs, 12 held requests, 15 minutes for a yes, 60 MB a file, programs 60 s. Text under 2,400 letters a look. Canvas drawings are not seen as text.
- See it: `python -m tests.crew_computers_dev --port 18831 --act [--boxes 2] [--many 5000] [--none]`.
- Tried here: real containers in Docker 29 with `run.sh` (up, prove, state, down, remove; `NET=` with two computers; `PUBLIC=1` with Crew's own client and the mark; a restart), no network inside, Chromium's own sandbox on, 200 to 430 MB at rest; and two public websites through a test proxy.
  **Not tried:** the `Dockerfile` as it stands (Docker Hub was not reachable; the same steps ran on an image made from this machine, with Chromium 158 and not Debian's), a public page through the real door (this machine has no way out), Unraid, Ubuntu's Docker, a rented server, arm64, a real model.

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

## Who edits what

Each part owns its files above and `tests/test_crew_<computer|laptop|flow|stock|apps>*.py`, a dev server `tests/crew_<part>_dev.py`, and pictures in `/home/claude/r7-shots/<part>/`. Nobody edits `server.py`, `company_app.py`, `policy.py`, `bots.py`, `shared.py`, `signin.py`, `runtime.py`,
`netie_loop.py`, `skill_try.py`, `helper_kinds.py`, `care.py`, `app.html`, `shell.js`, `look.css`: write what you need under "For the joiner" (tool names with their place in each table: `SEEN_BY`, `WAYS`, `USES`, `INTERNAL_TOOLS`, `PARTS`, `DATABASES`, `ROOM_TOOLS`; menu line; routers). Each part runs alone in its tests.
Parts meet through plain calls only: `stock.current()`, `apps.current()`, `computers.current()`, `flow_make.current()`, each with `configure(data_dir)`, missing is allowed.

## For the joiner

### Part K, a computer for a helper

- `company_app.py`: import `computers_tools`; `TOOL_NAMES |= computers_tools.TOOL_NAMES`; in `specs()` add `*computers_tools.specs()` to the list; in `_do` before the last line: `if name in computers_tools.TOOL_NAMES: return computers_tools.run_tool(name, args, who)`;
  in `build_company_app`: `from CortexOS.crew.computers_routes import build_computers_router` and `whole.include_router(build_computers_router(crew, clock=customer_mode()))`. It needs no `prepare`/`put`: one `computers.db` for the server, each job carries its company.
- `policy.INTERNAL_TOOLS`: `"computer_see", "computer_do", "computer_run", "computer_files",  # sends nothing: the box holds it until a person says yes`
- `shared.SEEN_BY`: the four names to the reads (`THREAD`).
- `signin.PARTS`: `"/crew/computers"`. Without it only an owner sees the page. The routes themselves refuse a viewer's presses and keep private threads private.
- `helper_kinds.USES`: `"own_computer": ("A computer of its own, sends only with your yes", ("computer_see", "computer_do", "computer_run", "computer_files")),`. The key `computer` is the person's own computer and stays.
- `skill_try.WAYS`: the four names to `HOLD`; `WOULD`: `"computer_see": "looked at a web page", "computer_do": "worked on its computer", "computer_run": "run a program on its computer", "computer_files": "used the files of its computer"`.
- `netie_loop.ROOM_TOOLS`: `| computers_tools.TOOL_NAMES`.
- `care.DATABASES`: `"computers.db": "the computers of the helpers",`. The folder `computers/` beside it holds the files of finished jobs, for 30 days.
- `server.py`: `co-computers` in the list of styles, `computers` in `COMPANY_PAGES`. `app.html`: `<link rel="stylesheet" href="/co-computers.css" />`, `<script src="/co-computers.js"></script>` after `co-web.js`, and in the menu before `web`:
  `<a href="#/computers" data-page="computers" class="rail__extra" hidden><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5.500h16V16H4zM9 19.500h6M12 16v3.500" /></svg><span>Computers</span></a>`
- `co-bots.js`: `const trailOf = (id) => [Co.computers?.strip(id), Co.trail ? ...` (one word more at the front; `co-computers.js` may load after it).
- `tests/test_crew_computers_app.py` has all of this as `as_joined`; it does nothing once it is joined.
- Settings of Crew: `CREW_COMPUTERS="Computer 1=http://netie-computer-1-door:8700"` (more with `;`) and `CREW_COMPUTERS_TOKEN_FILE=/run/secrets/computers-token`. Without them the tools are not offered and the page says how to add one.

**On the NAS** (nothing listens outside Docker):
1. Copy `computer_box/` there, for example to `/mnt/user/appdata/netie-box/computer_box`.
2. `NET=<the Docker network the Crew container is in> ./run.sh up`, as root. It must be a network with a name, not `bridge`: containers find each other by name only there. `COUNT=2` for two computers.
3. Image: `netie-computer`, built from `debian:trixie-slim` (about 1.2 GB, not measured). Containers for each computer: `netie-computer-1` (`--network none`, 1.8 GB, shm 512 MB), `netie-computer-1-run` (`--network none`, 1 GB, 1 processor),
   `netie-computer-1-door` (in the network of Crew, port 8700 there, 192 MB). No port is published on the NAS. All restart by themselves; volumes `netie-computer-1-wire`, `-run`, `-files`, `-home`.
4. The token is made in `/mnt/user/appdata/netie-computer/token` (mode 400, user 10001). Mount it into Crew read-only as `/run/secrets/computers-token`. If Crew does not run as root it needs a copy that its user can read.
5. `./run.sh prove` must end with "All as it should be." before a helper gets it. Then restart Crew with the two settings.
6. Once a month: `NET=... ./run.sh update`. No tile and no entry on the start page of the NAS: it has no page of its own.

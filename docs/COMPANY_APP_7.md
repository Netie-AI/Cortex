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

As built (part L). `laptop.py` is the store, the yes, the jobs and `LaptopTools` (it stands in the place of the `pointer` tool server); `laptop_routes.py` the routes and the file `Connect-Netie.cmd`; `laptop_link.py` the
program on the laptop, one file, Python 3.10 or newer, nothing else. Tests: `tests/test_crew_laptop*.py`; `python -m tests.crew_laptop_rules` takes 59 rules out one by one and shows that a test then fails. See it: `python -m tests.crew_laptop_dev --port 18841 [--linked] [--many 5000]`.
- **What a person can do.** Download one readable file, double-click it, type a code (9 letters, once, 10 minutes, 5 tries), tick programs in the small window. Then on the page: on and off, Stop, what it did today, take a program away, ask for one more, see what a helper sees, try one step with Notepad, name it, un-pair. Up to 5 laptops; helpers use the one chosen last.
- **How the two talk.** The laptop asks "anything to do?" over https and the question is held open for 25 seconds. No port, no redirect, no plain http but on the same computer. The laptop makes its own key; the server keeps its SHA-256. The key comes with each question and seals the answer (HMAC over the answer and a number of that question), so a stolen `laptop.db` can neither be the laptop nor give it work, and an old or changed answer is thrown away.
- **One card, one yes.** The press on the card writes down whose yes it was, for which laptop, and a hash of the look, the window, the steps and their words. The laptop works out the hash and the words again from the steps, checks the ticks, the look and the two minutes (time asleep counts), draws the steps on its note, waits 2 seconds, and asks "go?". Go is said once, or the job is called off, never both. After a crash on either side nothing goes on by itself.
- **Held on the laptop.** The ticks (the page can take one away, and can only ask for one more), Pause, Stop, Esc, the lock, 20 lists of steps and 300 looks an hour, no note no work, never a password manager, command window, Netie or its page by title or address. A title of a window that is not ticked never leaves the laptop, also not in a note of the hands. A second setting, "Ask here too", makes every list wait for a yes on the laptop; only the laptop can switch it.
- **Who looks and presses.** Pointer on the laptop when it answers at 127.0.0.1:18010, so its own `/dms/secure` stays in the way. Without Pointer the hands host, when `CREW_LAPTOP_HANDS_DIR` names a folder with `host.ps1`, `core.cs` and `uia.cs`: they then travel inside the downloaded file. In that case Crew asks Cortex `/dms/secure` with the same words Pointer would use, and without a clear yes nothing is pressed.
- **What is kept.** 30 days of titles, steps in words and results, for that person alone (an owner of the company does not see them). What a look showed is not kept here; it goes to the helper that asked, so it is in that chat.
- **What a server that was taken over could still do:** look at the windows of ticked programs, and run lists of steps in them as if somebody had said yes, 20 an hour at most, each shown on the laptop for 2 seconds before and while it runs, with Stop and Esc. In a ticked browser that means every page the person is signed in to, but for the refused ones; the small window says so at the tick. With "Ask here too" it cannot press anything without a yes at the laptop. It could also put another program into a file that is downloaded *after* that. It cannot tick a program, lift Pause, start a program that is not ticked, get a picture or a file, reach Windows security, password managers or a command window, or change the program that is already there.
- **Limits.** Windows only (Mac and Linux link, and say that nothing there can look). An editor's or browser's own command panel looks like any text box, as before. The list of banks is the hands host's and can miss one. Pointer has no word for "stop", so Stop in the note presses Esc for you there. With sign-in off a laptop links only on the computer Netie runs on. Somebody with the rights of the same Windows user can read the key.
- **Not tried:** anything on Windows. That means `Connect-Netie.cmd` itself, the small window (there is no tkinter here: it was run against a stand-in and nobody has seen it), the lock and Esc through `user32`, `icacls`, starting with Windows, `pythonw`, and Pointer's real window. What was run: the program in a second process against a real server with a stand-in host, and the real `core.cs` with its pretend desk, both directly and through Pointer's own gate.

SelfTest, 3 minutes, on a Windows laptop with Python 3.10 or newer and Pointer running:
1. Open Netie at its https address, page My laptop. Download `Connect-Netie.cmd`, double-click it. Expect: Windows asks once, then a small window at the lower right and the black one can be closed.
2. Show me a code, type it, tick Notepad and Excel, Done. Expect: the page changes by itself to "On. Nobody is using it".
3. Page: See what a helper sees. Expect: only Notepad and Excel windows by name, the others only as a number.
4. Page: Try it with Notepad, Yes. Expect: the note shows the step for 2 seconds, then a new Notepad has one line. Do it again and press Esc in the 2 seconds. Expect: "Not started" or "Stopped", no Notepad.
5. Note: Pause. Switch the Wi-Fi off and on. Expect: still paused, and the page says so. Go on.
6. Lock the screen (Windows key and L) and look at the page from a phone. Expect: "The screen is locked".
7. Close the lid for a minute, open it. Expect: "Off or asleep" on the page, then on again by itself within half a minute.
8. Note: More, Un-pair. Expect: the page goes back to step 1 at once and `%LOCALAPPDATA%\Netie\laptop\key.json` is gone.
In a command window `py -I %LOCALAPPDATA%\Netie\laptop\laptop_link.py selftest` prints the same things as OK or NO and changes nothing.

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

### Part L, my laptop

All of these lines were put into a scratch copy and `tests/test_crew_laptop_joined.py` passed there (sign-in, chat, card, real link program). That test is skipped until `"laptop"` is in `COMPANY_PAGES`.

1. `server.py`: `"laptop"` in `COMPANY_PAGES`; `"co-laptop"` in the tuple of styles in `create_app`; the router, after `build_bots_router`: `from CortexOS.crew.laptop_routes import build_laptop_router` and `app.include_router(build_laptop_router(crew))`. It also puts `LaptopTools` in the place of `crew.mcp.clients["pointer"]`.
2. `server.py`, `decide` (`POST /confirms/{confirm_id}`), before `crew.runtime.decide_confirm(`. Without it every job on a laptop is refused:
   `if body.approved and not body.takeover and bots.customer_mode(): laptop_routes.before_yes(crew, confirm_id)`
3. `runtime.py`, in `_run_tool`. Linking a laptop is what switches it on; the saved switch of Pointer on this computer stays as it is:
   `armed = bool(client and (client.spec.armed or getattr(client, "armed_here", False) is True))`
4. `bots_routes.py`, `_pointer_status`, after the line about `master_on`: `mine = laptop.current().status(laptop.asker())` and `if mine is not None: return mine`.
5. `signin.py`: `"/crew/laptop"` in `PARTS`, and in `PUBLIC`: `| {("POST", f"/crew/laptop/link/{p}") for p in ("pair", "poll", "tell", "take", "done", "bye")}`. Their proof is the laptop's own key. They answer 401 to anybody without a key, so in `tests/test_crew_signin.py` it becomes `ALLOWED = {(p, m) for m, p in signin.PUBLIC if not p.startswith("/crew/laptop/link/")}`.
6. `care.py`, `DATABASES`: `"laptop.db": "linked laptops",`. There is no other file on the server.
7. `helper_kinds.py`, `USES["computer"]`: the words may become `"My laptop, asks you each time"`. The tools stay. No new tool names, so nothing for `SEEN_BY`, `WAYS`, `INTERNAL_TOOLS`, `ROOM_TOOLS`. `desktop_do` stays in `ALWAYS_ASK_TOOLS`.
8. `app.html`: `<link rel="stylesheet" href="/co-laptop.css" />`, `<script src="/co-laptop.js"></script>` after `co-past.js`, and in the rail beside Skills:
   `<a href="#/laptop" data-page="laptop" class="rail__extra" hidden><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 5.5h12v9H6zM3.5 18.5h17l-1.5-2.5H5z" /></svg><span>My laptop</span></a>`
   The page adds the same icon to `Look.ICONS` as `laptop`. If part K wants one menu line for both, link `#/laptop` from its page.
9. Deploy: `CORTEX_COMPUTER_CONTROL=1` (else helpers cannot use a laptop, and the page says so); https in front of Crew that passes the `Host` header on and does not cut an answer before 30 seconds; `CREW_TRUSTED_PROXY` as for sign-in. `CREW_LAPTOP_HANDS_DIR` is optional: a folder with Pointer's three host files, which the image does not hold today. `CREW_ENGINE_URL` has to reach Cortex when that folder is used.
10. `pointer_hands.py` and `pointer_bridge.py` need no change. One thing was seen: `pointer_hands._NAMED` does not know the title "Netie Crew" (the hands host closes it by itself, and the link knows it).

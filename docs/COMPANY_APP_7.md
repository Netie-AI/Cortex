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
- **Use it myself:** a person borrows a free computer without a helper (`POST /crew/computers/{box}/use`). It is private to that person, given back after 15 minutes without a look, wiped before anybody else gets it, and the
  same person finds the sign-ins again. **Let Netie go on** (`/pass`) hands the very page over in a fresh private thread; what Netie wants to send still waits for a yes.
- **From a phone:** the page is drawn at the width of the phone (`shape`, only in a person's hands; a helper has 1280 x 800 again). A finger that slides moves the page, a tap presses, a long press pulls. Below stands a field for what goes to the page;
  it hides itself when a password box was pressed. Every press says the size it was measured on. A tab that goes to its first website can lose the size it was given, so the box looks at it after each load and sets it again.
- Open: on a machine that was busy with much else, one try in eleven saw Chromium stop drawing after the size changed (the picture then times out; opening the page again helps). It did not come back in 166 tries of the box alone. Tried with Chromium's own phone mode, not on a real iPhone or Android.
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

## Joined and checked

What holds only since the parts are one program. The tests are `tests/test_crew_round_seven_join.py` and the last ones of `tests/test_crew_joined_ui.py`.
- **A private thread** makes pages and drawings for that person alone. To change a page that the company may open, or work that is kept, it asks first and shows every word, like everything else the company sees (`shared.seen_by` looks at what is changed).
  What a drawing did before it was kept stays with its maker: it may hold their private hours. The company has the work from the keeping on.
- **A yes** is taken in one place for all parts (`companies._YES`): not while a helper has its hands on a mouse, and not for ten seconds after. That is for everybody, also when the laptop is somebody else's.
- **A laptop** is only reached by a job in which its owner alone has written. A look has no card, so somebody else's line in the same chat would otherwise have been a look at their screen.
- **A website's words** stay out of the message that tells a helper about a yes: a button is named there only when its name is up to four plain words, and no address is.
- **Taken off its link** means the files too: a pass made at the link ends with it. The maker's look at a draft goes on.
- **Another company opened** (only with `CREW_MANY_COMPANIES`): flows end first, with five seconds for the step they are in. A step or a model that takes longer brings nothing into either company; the run says so and goes on with "Go on".
- **One version back** works: routines with steps that the version before does not know lie in a table of their own (`workflows_newer` in `netie.db`). That version does not see and does not run them, and goes on with the rest. Newer again, they are all there.
- **In a chat** the computer, the drawing and the job share at most half of the height (a little more while the computer asks), and an older drawing is one line. Find or do reads the pages from the menu, so a new page needs no line there.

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

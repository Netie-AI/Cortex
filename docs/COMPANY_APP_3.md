# Company app, round three: Netie is the one agent of the company

Status: building. Source of the ask: founder, 2026-12-22 16:16 MYT. Extends `docs/COMPANY_APP.md`; every rule there holds.
Studied, nothing copied: Linear (design refresh and glass notes), Apple Liquid Glass, Palantir Workshop guidance,
Ramp "Table stakes for proactive agents", the precedence diagram method. All code and art here is original.

The person should feel: one calm, fast, native app. One agent, called Netie, that knows the company, has
already prepared the next piece of work, and asks "is this good?". Every answer makes the next one better.

## The look (part S owns it, everybody uses it)

- **The logo stays as it is:** the square tile, #0D6B5B with the white "n" (`ui/art/icon-*.png`). It is the only mark. It sits
  top left, is the app icon, and is Netie's face everywhere. Redraw it as inline SVG with the same shape. States:
  still, listening, thinking (a light travels the arch of the n), ready (a small dot). This is the one memorable thing.
- **Two layers.** Work is on solid sheets: tables, forms, charts, text. Glass is only for what floats above the
  work: rail, top bar, command bar, composer, menus, dialogs, the Netie dock. Never glass behind long text or a table.
  Glass is blur + saturation, a thin inner light on the upper edge that follows the pointer, a soft shadow. No refraction.
- **Structure is felt, not seen.** Few lines, few boxes, no card around everything. The rail is dimmer than the work.
- **Tokens** (CSS variables, light and dark, in `ui/look.css`): grounds are green-greys taken from the logo, one accent (the
  logo green), one colour for "needs you" (amber), good and bad only for state. Text contrast 4.5:1 at least, on glass too.
- **Type:** the system face (Segoe UI Variable, SF Pro, PingFang SC, Microsoft YaHei). 13 table, 14 body, 16 section, 22 page,
  28 one hero figure. Tabular figures in every table. Sentence case. No all-caps labels, no middle dots, no arrows in buttons.
- **Motion:** 120 ms press and hover, 220 ms open and close, 360 ms page. Springs by CSS `linear()`. Page to page and row to
  record use the View Transitions API, with a plain fade where it is missing. Lists that reorder move, they do not jump.
  Motion only answers an action or shows a change. `prefers-reduced-motion`, `prefers-reduced-transparency` and
  `prefers-contrast` are each honoured and tested.
- **Fast:** first paint under 1 s on a laptop, no layout shift, 60 fps while a list of 500 rows scrolls. Skeletons, not spinners.
  No framework, no build step, no outside font, script or image.
- **Native:** installable (`display_override: window-controls-overlay, standalone`), own title bar area on Windows, right-click
  menus with the same actions as the buttons, keyboard for everything (`?` shows the keys, `Ctrl K` finds and does).
- **Words:** what the person controls, not how it is built. A button says what happens. An empty page says what to do next.

## Part S: shell and look (`ui/look.css`, `ui/shell.js`, `app.html`, `app.css`, `company.css`, `co-team.css`, `co-today.js`, `co-find.js`, the restyle of every `co-*.js`)

- Rail: Today, Netie, Customers, Deals, Plan, Tasks, Numbers, then Set up, Activity. "Helpers" moves inside Netie.
- **Today** is the command centre: a short greeting with the date, what Netie has ready (part N), what needs you, today's work, four
  figures with a small line each, what changed since yesterday. It reads well with 0, 5 and 500 things.
- **The Netie dock:** on every page, right side, opens with `Ctrl J`. It knows which page and record is open. Part N gives its content.
- Command bar: finds records, pages, helpers and files, and does things ("new deal", "make slides", "ask Netie ...").
- Right-click menus, multi-select with a bar of actions, inline edit, optimistic updates with undo, drag for deals.
- `window.Look` helpers for the other parts: `Look.menu`, `Look.sheet`, `Look.toast`, `Look.skeleton`, `Look.move` (FLIP), `Look.face(state)`.
- Customers: a real record page: facts, people, deals, tasks, files, notes, a time line, and "Ask Netie about them".

## Part P: plan (`plan.py`, `plan_routes.py` prefix `/crew/schedule`, `ui/co-schedule.js`, `ui/co-schedule.css`)

One set of work, three views that share selection and edits: **Network**, **Gantt**, **Table**.
- Precedence diagram method, complete: activity on node; links FS, SS, FF, SF with a lag or lead in days; working days
  (Mon to Fri by default, own days and holidays per company); constraints "not before" and "must finish by"; milestones.
- Forward and backward pass give early and late start and finish, total float and free float, and the critical path. A loop is
  refused with the names in it. Pure functions, no model, tested against worked examples with known answers (at least 6,
  one with every link type and lags) and against 300 random networks checked by a second, slow method.
- Network: nodes laid out by layers with few crossings, drawn as the PDM box (ES, duration, EF / name / LS, float, LF), the
  critical path plain to see without colour alone. Pan, zoom, fit, drag a link from node edge to node edge, keyboard too.
- Gantt: bars, float shown as a thin tail, links, today line, drag to move or stretch, a baseline to compare against, progress.
- What if: change a duration and see what moves before keeping it. "This moves the finish from 14 Jan to 17 Jan."
- Tasks (`company.py`) gain `start_on`, `days`, `progress`, `milestone`; links live in `plan_links`. Old records keep working. The Tasks
  list, blocked_by and the plan never disagree.
- Import a plan from Excel or CSV (name, days, predecessors like "3FS+2, 5SS"), export the same, and MS Project XML (MSPDI) both ways.
- Tools for Netie: `plan_read`, `plan_propose` (a proposal the person accepts, never a silent change).
- 500 activities stay smooth.
- As built: `plan.py` is the arithmetic, `plan_book.py` ties it to the record and holds the helper tools, `plan_files.py` reads and
  writes files. All projects are worked out together, so a task has one set of dates on every page; a project is measured against its own
  finish. `due_on` is "must finish by" and only takes float away. A task without `days` counts as 1 and says so. A lag counts working days.
- `GET /crew/schedule?project_id=&baseline=`; `POST /what-if` and `POST /keep` `{project_id, changes:[{id, version, days, start_on, due_on, milestone,
  progress, links:[{task, type, lag}]}], adds, start}`; `POST /undo {history_ids}`; `PUT /calendar`; `/baselines`; `POST /import?filename=` makes a
  proposal; `GET /export?format=xlsx|csv|xml`; `/proposals/{id}` with `/accept {seen}` and `/refuse`.
- A helper proposes days, dates, links, milestones and new names, nothing else. The card lists every change, field by field, read from the
  record (`lines`), and what else moves; the helper's own note stands last, as its words. `seen` is the mark of all that was shown: when the
  plan or a touched task moved since, accept answers 409 and the page shows it again. A helper's `save_record` or `add_task` that would move a
  planned date, a deadline, a link or a finish is held the same way (`PlanBook.hold`); the rest of that edit is saved. A person's edit is direct.
- The route is called `schedule`, and Netie's workflows `routines`, because Crew serves no engine words (`test_crew_stays_plane_4`). Pages keep `#/plan`.
- Not in it: actual start dates, resources, part days, and "start no later than" or "finish no earlier than" (an import says it left them out).
- See it alone: `python -m tests.crew_plan_dev --port 18793 [--size 500]`.

## Part N: Netie, the one agent (`netie_brain.py`, `netie_loop.py`, `netie_routes.py` prefix `/crew/netie`, `ui/co-netie.js`, `ui/co-netie.css`)

- **My own chat, and the room of everyone.** Where more than one person can sign in, "Netie" is each person's own lasting chat
  (`thread=me`, `bot_profiles.own`, made when it is first opened). Nobody else reads it, and every way to ask Netie leads there. The
  company room is called "Everyone": everybody writes there and sees who said what. Netie answers there when it is named or
  right after its own answer. Under a line it stayed out of, whoever wrote it can press "Ask Netie" (`POST /crew/netie/room/ask`). One person
  alone has the company room as the one chat "Netie". Who can open the space decides, not whether it is called business or personal.
  The page always asks for `me`, and the server says at each question which chat that is, so nothing that is on its way when somebody
  joins reaches them. A file sent in a private chat stays in it and is not put into Files. Private threads stay behind Netie's name. It
  brings in helpers (the team room) when the work is big.
- **What Netie knows** is a page the person can read, correct and delete: facts about the company, how this person likes things,
  words they use, who does what. Each has where it came from, when, and is replaced when it becomes wrong. Never passwords,
  health, or private life. What is told in a chat that only one person reads is kept for that person alone, never for the company.
- **The loop, a DAG that repeats:** notice -> prepare -> check -> show -> ask -> learn -> notice.
  - Notice: from the activity log, tasks, figures and the room. Same steps done three times, or on the same weekday, is a routine.
    A figure that moved, a task that will be late, a customer gone quiet. By rule first; a model only judges what is left.
  - Prepare: only a draft: slides, a workbook, an email text, a plan, a list, an answer. Real figures, with their source.
  - Check: a second pass that tries to prove the draft wrong (figures trace to rows, dates are current, names exist). Fail means not shown.
  - Show: one card: what it is, why now, what it is based on, how long it saved is NOT claimed unless measured. "Ready to use".
  - Ask: "Good", "Change something" (words, or edit the draft), "Not this". Silence is not a yes.
  - Learn: a change becomes a preference ("shorter titles", "RM first"), "Not this" twice stops that kind. The next draft uses it, and
    says which preference it used. Every lesson is listed, dated and can be undone.
- **Workflows (skills):** a routine the person approves becomes a named workflow: steps with inputs, outputs and links (a DAG), shown as
  a picture, edited in plain words, run by hand or on a schedule. It keeps versions; each run says which one it used. Built from what the
  person really did. Two worked cases must run end to end with a scripted model: a warehouse company's morning stock
  check, and a Friday business review deck.
- **Its own instructions:** built from the company facts, preferences and workflows. The person can read them. A change is a
  proposed new version with a plain "what changed", kept only after a yes, with undo. Safety rules are fixed in code and are not in it.
- **Watches:** pages the person approves once (their supplier's price page, a tender list). Read daily, and only a real change is told.
- **Limits:** conservative on purpose. At most 3 new cards a day, none at night, one job at a time, a token budget a day (`NETIE_DAY_TOKENS`), a
  quiet switch, and a count of cards used, changed and refused shown to the person. Nothing is sent, paid, deleted or
  posted by Netie. It can never press its own yes.

As built (part N). One Crew chat is the company room, so approvals, helpers, files and the event stream are the ones there already;
a private thread is a chat with an owner (`bot_profiles.room`). What is known, the cards and the workflows are in `netie.db` in the company's folder.
- **Only a person teaches.** `Brain.learn` looks its source up: a message row a person wrote, or an answer row. Quoted, fenced and forwarded text in
  a message is not that person's word. What a model wants kept needs the person's exact words as a quote, or it becomes a card that asks.
- **What is never kept** is in `netie_keep.py`: ways in, account and identity numbers, health, private life and pay, in English, Malay and Chinese;
  about a person only what is about work. On 340 invented sentences it refused 166 of 170 and wrongly refused 3 of 170; on the 56 written
  after the rules, 24 of 28 and 3 of 28 (`python -m bench.netie_memory.score`). Real use will be worse. A letter without quote marks, what somebody
  else said, and a text over 500 characters or 6 lines are not the person's word: one line of it can be kept after a yes to that line.
- **Private means private in every place:** the card, what is being made, its events (sent to the owner's threads only), questions, its files
  and the file route (`outputs.private`). The activity list says "a private draft" and no more. The company room cannot be deleted or emptied.
- **Steps** (`netie_work.ACTIONS`) are a closed, typed list. None sends, pays, deletes or posts. `check` reads the data again: every row of the finished
  file, every figure on a slide against a second build, and model words against the rows only.
- **Netie's own tools:** `netie_remember`, `netie_recall`, `propose_workflow`, `prepare_draft`, offered only inside its rooms, where the tool list is closed (`ROOM_TOOLS`).
- **Routes** `/crew/netie`: `GET|POST /room`, `POST /threads`, `POST /step {does: "figure", what, columns}`, `GET /cards`, `POST /cards/{id}/answer {answer: good|change|no, words?, edit?: {columns}}`,
  `GET|POST /known`, `PATCH|DELETE /known/{id}`, `POST /known/{id}/undo`, `GET /routines`, `PATCH /routines/{id} {words}|{on}`, `POST /routines/{id}/versions/{n} {yes}`, `POST /routines/{id}/run`,
  `GET /instructions`, `POST /instructions/{version} {yes}`, `POST /instructions/undo/last`, `GET|POST /watches`, `DELETE /watches/{id}`, `GET|PUT /limits`, `GET /dock?page=&record=`.
- The loop comes round with the routine loop, so it needs `CREW_ROUTINES=1`. `NETIE_DAY_TOKENS` (default 40000) covers what Netie asks a model by itself; answers in the room are counted by the job, as for any helper.
- See it: `python -m tests.crew_netie_fake --port 18796`. Prove it: `python -m bench.netie_loop.run`, and `python -m bench.netie_loop.rules` takes each rule out and shows that its test fails.

## Part M: care (`care.py`, `care_routes.py` prefix `/crew/care`, `care_mcp.py`, `ui/co-care.js`, `docs/GUIDEBOOK.md`, `docs/WHITEPAPER.md`)

- **Health page** in plain words: what works, what does not, what to do. Version now, version available, what is new.
- **For our maintenance engineer:** the owner presses "Let Netie support look" and gets a code that ends by itself (24 h by default). With it, the
  engineer's own Claude, Grok or any MCP client connects to `python -m CortexOS.crew.care_mcp` (stdio) or the same tools over the tailnet:
  `health`, `recent_faults` (type, place, count, scrubbed trace), `versions`, `settings` (names and on/off, never values), `guide(topic)`,
  `run_check(name)` from a fixed list, `propose_fix(text, patch)` which files a proposal for the owner. **No customer data, no names, no messages,
  no keys, no shell, no writes.** A test plants marked secrets everywhere and proves none comes out of any tool.
- **For the customer's own Claude or Grok:** a second, separate MCP door the owner may open: read only, `ask_business`, `find_record`, `figures`,
  `plan_read`. It says plainly that this data then goes to that AI company. Off by default, own code, every call in Activity.
- **Guidebook and white paper** are generated from the code (routes, tools, switches, limits, versions) plus hand-written parts, by
  `python -m CortexOS.crew.care_docs`; a test fails when they are out of date. The guidebook lets an engineer who never saw
  Netie install, connect, check, back up, restore, update and find a fault. The white paper says how it works, what is measured (with
  the numbers and how to repeat them) and what is not proven. No claim without a measurement.

- **Names it answers to** (`hosts.py`, customer mode): this computer, private and tailnet addresses, `*.ts.net`, names without a dot, and
  `CREW_HOSTS`. Any other Host gets 421, so a foreign page cannot point its own name at this copy and read it.

## Who edits what

S owns every existing file in `ui/`. P, N and M add only their own files and give S one line each: the page name, icon idea and
route. P alone edits the task fields in `company.py`. N alone edits `bots.py`. The joiner wires `server.py` and `company_app.py`.
Use the class and variable names in `ui/look.css` once S pushes it (first, within its first steps); until then use the variables in `app.css`.

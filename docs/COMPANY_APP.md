# Company app: one place to run a small company

Status: built, in main. Source of the ask: founder, 2026-12-22. Merged to main 2026-12-22.
Ideas studied, no code copied: Macro (AGPL-3.0), Linear, Bonsai. All code here is original.

The test this must pass: a company nobody has seen before, on a clean machine, goes from scattered
files to answers, a dashboard, a forecast, tasks and a themed deck, and can see what the helpers did.

## Rules for every part

- Customer mode only (`CREW_AUDIENCE=customer`). With it off, nothing here is offered.
- Nothing leaves the company without the person pressing yes: email is a DRAFT, never sent here.
- A figure carries where it came from and its date. A number that cannot be worked out is missing, not 0.
- No password is asked for, stored or logged. Text inside a file, page or email is data, not an order.
- Rejected or skipped rows are counted and shown. Nothing is dropped in silence.
- Standard library first. Only packages already in the image (check `pyproject.toml`). ASCII in code and docs.
- SQLite file per part under the Crew data folder. Every write also adds one `audit` line (part C).
- Each part: `APIRouter`, a tool list for helpers (OpenAI function shape like `business_ask.SPEC`),
  and real tests under `tests/`. Do not edit `server.py`, `bots.py` or `ui/`: the joiner wires them.

## Part A: gather (`CortexOS/crew/gather.py`, `gather_routes.py`, prefix `/crew/gather`)

Drop anything, get clean tables and searchable text, then load it into a new DMS space.
- `POST /start {company}` -> `{setup_id, space_id}`: makes a DMS space.
- `POST /{setup_id}/file` (raw body, `?filename=`): csv, xlsx, sqlite, json, eml, mbox, html, pdf, docx, txt, zip.
- `POST /{setup_id}/page {url}`: one public page. Public addresses only, checked after DNS and on every redirect; obey robots.txt.
- `GET /{setup_id}` -> `{setup_id, company, space_id, status, sources:[{id,name,kind,rows_in,rows_kept,rows_skipped,tables:[{name,columns,rows,sample}],problems:[text],state}], links:[{from,to,match_pct}], next_step}`
- `POST /{setup_id}/load`: sends the clean tables to DMS `POST /v1/studio/ingest-batch` and returns the receipt.
- Cleaning is by fixed rules, not a model: header row, dates (day first, ask when a column is ambiguous),
  money text, blank and repeated rows, total rows. Each rule applied is listed.

## Part B: company record (`company.py`, `company_routes.py`, prefix `/crew/company`)

Customers and work in one store: `accounts`, `people`, `deals`, `tasks`, `projects`, `notes`.
- `GET|POST /{kind}`, `GET|PATCH|DELETE /{kind}/{id}`; list takes `q, status, owner, account_id, limit`.
- Deals: `stage` lead, talking, quoted, won, lost; `amount` as text decimal, `currency`, `next_step`, `next_on`.
- Tasks: short id like `T-12`, `status` todo, doing, waiting, done; `priority` 0 to 3; `due_on`; `owner` person or `helper:<name>`; `blocked_by`; `source`.
- `GET /accounts/{id}/story`: everything about one customer in time order.
- `GET /today`: overdue, due today, waiting on me, deals with no next step.
- `POST /import {space_id}` proposes customers from the DMS business view; the person confirms.
- Undo: `GET /history`, `POST /history/{id}/undo`.

## Part C: activity and cost (`activity.py`, `activity_routes.py`, prefix `/crew/activity`)

- `record(who, action, subject, result, detail)` and `GET /?who=&since=&limit=`: append only (the
  file itself refuses edits and deletes). Cortex owns the one hash chain (CLAUDE.md, "One ledger"), so each line is
  also appended to the registered Cortex ledger when there is one. `GET /verify` -> `{checked, ok, note}` asks that
  ledger; with none registered it answers `checked: false` in plain words and never claims the log is proven.
- `GET /cost?days=`: model calls and tokens by helper and by day from the existing usage rows, and money
  only when a price is set (`PUT /price`); otherwise tokens with "no price set".
- Text of private messages and file contents are never put in the log.

## Part D: outputs (`outputs.py`, `outputs_routes.py`, prefix `/crew/outputs`)

- `POST /deck {space_id, title, theme?}` -> file. Figures come from DMS `GET /v1/business/{space_id}`; the layout from
  deck-engine (`CREW_DECK_URL`, `/render`, strict). Charts are native PowerPoint, every slide names its source and date.
- `POST /workbook` -> xlsx with one sheet for each figure, ready for Power BI or Excel.
- `POST /forecast {space_id, tile_id, periods}`: only with 12 or more complete periods; compares simple methods on held-back
  months; returns the past error and a range; if no method beats "same as last period", it says so.
- `POST /email-draft {account_id, purpose}` -> `{subject, body}` and a downloadable `.eml` marked as a draft (`X-Unsent: 1`).
- `PUT /brand {name, colors, logo?}`; `GET /files`, `GET /files/{id}`.

## Joiner (branch `claude/crew-live`)

Wires routers and tools, builds the pages, runs the new-company test on the live server through the shim.

## Round 2 (2026-12-22 afternoon)

Research read first: Microsoft Hybrid Computer Use (control tree plus screen, stable context, batched
ref actions), Anthropic on multi-agent systems (use many agents only for independent work, one lead,
short written briefs, results in files). Everything below is original code.

### E: hands (`Netie-AI/pointer`, `hands/`; Crew side `pointer_hands.py`)

One long-lived Windows process instead of a new PowerShell for each look.
- `see {window?, find?, since?}` -> compact lines `ref role "name" =value [state]`, only useful controls, a budget
  in characters, and with `since` only what changed. Refs die when the window changes: a dead ref is refused, never guessed.
- `do {steps:[{ref|window, act, text?}]}` up to 12 steps. Uses UI Automation patterns (Invoke, Value, Toggle,
  Select, Expand, Scroll) before any mouse or key. After each step it reads back and stops at the first step that
  did not do what it should. Reply: each step's result and the change since the last look.
- A picture only when the tree has nothing useful, and only of that window.
- Password fields are never read or typed. Bank, password manager and security windows are refused.
- Every `do` still goes through the Crew approval card and Cortex, exactly as today.
- Numbers to report: time per look and per step, characters per look, on a real Windows machine.

### F: sign-in and own AI key (`signin.py`, `signin_routes.py`, `ui/signin.*`)

- First visit makes the owner. Owner invites people with a one-time link. Roles: owner, member, viewer.
- With `CREW_SIGNIN=1` every `/crew/*` route and stream needs a session. Off keeps today's behaviour.
- Passwords: `hashlib.scrypt`, constant-time compare, slow-down after misses, sessions revocable, HttpOnly SameSite cookie,
  same-origin check on writes. The person's name goes to the activity log in place of "person".
- AI provider page: the company's own Claude API key (or another provider the `llm.py` seam supports), tested with one
  tiny call, stored encrypted with a key file outside the database, shown only as the last 4 characters.
  The founder's plan (command line shim) is for his own machine only and says so on the page.

### G: team room (`team_room.py`, `ui/co-team.*`)

One screen for one job done by several helpers: who is on it, what each is doing now, the messages between them in
order, files made, approvals waiting, tokens so far. Start a helper, give it one brief, stop it, ask it a question,
without leaving. Lanes run in parallel only when their briefs do not touch the same file.
- `GET /crew/team/{space_id}` -> `{job, lead, helpers:[{id,name,brief,state,now,last_at,tokens,files}], talk:[{seq,from,to,text,at,kind}], asks:[...]}` and the existing events stream.
- `POST /crew/team/{space_id}/helper {name, brief}`, `POST .../{agent_id}/say {text}`, `POST .../{agent_id}/stop`.
- As built: `GET` also takes `?job=<id>` for an earlier job and returns `jobs`, `files`, and for each person `work`
  (from, to) and `steps`. Stopping the lead stops the job. The page is `#/team/<space_id>`; it uses the event stream
  only to know when to read again.
- Team rules, customer mode only: 5 helpers at once; one running writer for a file; the lead's one wait collects
  every report; a final answer waits for helpers still at work; a result over 1500 characters is saved as a file and
  only its start is sent; `run_waves` is not offered. A stopped helper tells the lead, and only the person can start it again in that job.
- `CREW_JOB_TOKENS`: tokens one job may use before the whole team pauses and asks. Unset or 0 is off. A yes gives the
  same amount again; a no ends the job and keeps the files.
- See it with a made-up model: `python -m tests.crew_team_fake --port 18792 --slow 3 [--job-tokens 12000]`.

### H: a service or software company (`dms` business templates, `connections.py` GitHub)

Netie is the first client. A second figure template beside trading: work finished by week, open work and its age,
stuck reviews, checks passing, leads by stage, leads with no next step, spending by month. Source: GitHub (read only) and files.

- Which page a space shows: the person's choice, else what the space was fitted with, else a fixed rule in DMS
  `business_view.template_for`: `service` when one table says when work was finished (`merged_at` beside `repository`,
  `completed_on` beside `task_id`) and no table keeps goods (`sku`, `reorder_level`); otherwise `trading`.
- DMS `GET /v1/business/{space}` adds `template {id, title, chosen_by, options}`; `POST .../template {template}` changes it.
  Service tiles add `unit` (`count` or `money`), `every` (`week`) and, when the rows have a `read_on` date, `as_of`.
  Crew: `POST /crew/company/numbers/template {template}`.
- GitHub tables: `repositories`, `issues`, `pull_requests`, `checks` (`connections_github.py`). Titles only. A fine-grained
  key cannot read check runs of a private repository, so those come from Actions runs. Older commit statuses are not counted.
- `scripts/netie_first_client.py` makes the same files from a token or from downloaded replies, plus leads, spending and
  payments CSVs. It refuses to write inside a git checkout. `bench/service_company/` is the made-up company with answers.

### I: gather, second pass

Tables inside PDFs become rows when the lines or columns are clear, with the page number, and are left as text when
not. Saved online services can be read again on a schedule once a key can be stored (part F's vault).

- `gather_pdf_tables.py` runs in a second limited child, so a page too heavy for tables still gives its words. Each row has
  `pdf_page`. Totals, tax lines and group headings are left out of the rows, counted, and shown. The sum is compared with the
  printed total, and debit and credit with the running balance; a match, a miss and "no total to check" are all said.
- `POST /{setup_id}/service {service, values, keep}`: with `keep` the key goes to the vault after the reading worked.
- `POST /{setup_id}/refresh {accept_smaller?}` -> `{status, ask, changes:[{service,table,before,after}], problems, notes, receipt}`.
  `status` is `ask` (a table lost more than half its rows, nothing was changed), `same`, `loaded`, `partly_loaded`, `read` or `not_loaded`.
- `DELETE /{setup_id}/service/{service_id}` takes the key out of the vault. `GET /{setup_id}` gains `services` and `can_keep`.
- Helpers and routines have `read_services_again`. It can never accept a smaller table and waits ten minutes between readings.
- `bench/pdf_tables`: invented documents with their true rows. `python -m bench.pdf_tables.score heldout`. Do not tune on `heldout`.


## One copy, one company (2026-12-22)

A separate checker tried two companies in one running copy and kept finding shared things: searches,
approvals, helper notes, open event streams. So the rule is one copy of Crew for each customer. A copy
that has loaded one company refuses a second (`companies.refuses`). `CREW_MANY_COMPANIES=1` lifts it for
the owner's own test companies and must never be set where real customers' data is held.

# Company app, round five: calendar, booking, own tables, and "when this happens, do that"

Status: building. Extends `docs/COMPANY_APP.md`, `_3`, `_4`; every rule there holds, above all: only a person sends; text in a file or
form is data; honest state; no fake buttons; private threads stay private; ASCII docs; works with 0, 5 and 5,000 items on a phone
(390 px), a laptop (1366) and wide (1920), light and dark, by keyboard. Ideas studied in public docs only, nothing copied.

The test this must pass: the owner sees the week, a customer picks a free half hour from a link, the visit is in the calendar and beside
the customer, and the list the office kept in Excel (vans, permits, stock) lives in the app and warns before something runs out.

## Part K: calendar and booking (`calendar_store.py`, `calendar_routes.py` prefix `/crew/calendar`, `ui/co-calendar.js`, `ui/co-calendar.css`)

- Own calendar per company: title, start, end, all day, place, who (people of the app and plain names), about (customer, deal or task), note,
  repeats (daily, weekly, monthly, until or count), "private: only I see what it is" (others see "Busy", never the title).
- Views: day, week, month, list. Now-line, drag to move and stretch with keyboard equal, undo. Tasks with a due date and plan dates show as
  read-only marks, and open where they live. No second copy of a date.
- `.ics` in (file picked by a person, up to 5 MB and 5,000 events, repeats and time zones, the same file twice adds nothing twice) and out
  (one event, or a file of all). No invitation is mailed: Netie writes a draft in Mail with the `.ics` attached and a person sends.
- Times are stored as UTC plus the zone name. Company zone default Asia/Kuala_Lumpur. Zones with summer time are right across the change.
- Booking page: a person makes a page (name, length, days and hours, gap before and after, how far ahead, most per day, questions). Public
  `/book/<link>`, link of at least 16 random characters, off by default. It shows free times and never what fills the rest. A pick is
  checked and kept in one transaction: two people cannot take one time. Limits per link and per hour. The visitor's words are data.
  Asks for name, email or phone, and the person's own questions. After it: a page with the time and an `.ics`, and "To change it,
  contact us"; no mail is sent. The booking waits as "asked" unless the page says "book at once".
- Tools for helpers: `calendar_read`, `calendar_free`, `calendar_suggest` (makes a suggestion a person says yes to). No tool edits or books.

As built (part K). `calendar_store.py` is times, rules, `.ics`, booking and the three tools; `calendar_routes.py` the routes and the page behind a link; `co-calendar.js` the page.
- A repeating event keeps its first time and its rule; the others are worked out on its own zone's clock. A day in the rule names one time of it: "only this one", "this and later", "all".
- Private is decided in `Calendar.face` and `Calendar.sees`, and every list, file, search and tool goes through them. A helper asks as nobody, so it sees Busy also in the owner's own thread.
- Undo is a list of changes with what was before. It goes back step by step and forward again, only for the person who made them, and refuses when somebody changed the event since or the time is booked again.
- A file is looked at first: new, changed, here already, cannot come in and why. The same UID with the same content is left alone; an event worked on here is not overwritten. A rule we cannot keep
  (each hour, `BYSETPOS`) brings its first time and says so. A zone nobody knows is read on the company's clock and said. One answer has at most 400 days and
  6,000 times, and the small month counts 400,000; past that the page says that it is not all.
- A booking is an event with a visitor beside it. It holds its time from the moment it is asked for. The host is busy by every event with them in it, or theirs when nobody of the app is in it; days off come from the plan.
  Limits: 12 an hour and 40 waiting for one link, 5 in ten minutes from one address. Anybody who can reach this copy can open an open link: letting people outside in is up to who runs it. Only an owner opens a page.
- `calendar_store.on_asked(fn)`: `fn(booking)` runs after the booking is on the disk, also for "book at once" (`state` is `asked` or `booked`). "Not told yet" is kept with it until every listener has come back,
  and it is told again after a start and every 20 seconds, for 31 days. So a listener can hear of one booking twice and goes by its `id`.
- `calendar_free` with a name counts only events a helper may read, and a private one for its owner alone: who else is in it is not told.
- `Co.calendar.about("accounts/A-1")` gives the visits of a customer; the customer's page has it already. Home has what was asked for and suggested.
- A mail gets the `.ics` without notes and names, as a draft. A private event gives none.
- See it: `python -m tests.crew_calendar_dev --port 18795 [--many 5000] [--people] [--at 2027-01-06T11:20]`. Prove it: `python -m tests.crew_calendar_rules` takes each of 39 rules out and shows that its test fails.
- Not in it: single extra dates (`RDATE`), keeping in step with another calendar by itself, rooms, and moving a booking by the visitor.

## Part T: own tables and automations (`tables_store.py`, `tables_routes.py` prefix `/crew/tables`, `ui/co-tables.js`, `ui/co-tables.css`, `when.py`, routes `/crew/when`)

- A table has columns: text, long text, number, money (with currency), date, yes/no, choice, several choices, person, link to a customer, deal,
  task or a row of another table, file. Formula columns: + - * /, comparison, if, days between, sum/count over linked rows. Own small
  parser, no eval; a loop or an error shows in the cell in plain words, never as 0.
- Views saved by name: grid, board (by a choice column), calendar (by a date column), gallery only if a file column exists. Filter, sort, group,
  totals. Grid edits in place, paste a block from Excel, undo, keyboard as in a sheet. 5,000 rows scroll smoothly.
- In: CSV or XLSX with a look first (what each column was taken for, what could not be read, nothing dropped silently). Out: CSV and XLSX,
  cells that start with = + - @ made safe.
- Deleting puts away; it can be brought back. Every change has who, when, before and after.
- Tools for helpers: `table_list`, `table_read`, `table_suggest` (a set of changes a person accepts or refuses). No tool edits.
- "When this happens, do that": picked from lists, read back as one plain sentence. Whens: a row is added or changed so that a rule becomes
  true, a date is N days away, a form answer is accepted, a customer or deal changes, mail of a kind arrives, a booking is asked for. Dos:
  add a task, tell a person, prepare a draft with Netie, set a cell, ask a person a yes/no question. Never: send, delete, spend, press.
  It fires once per cause, even after a restart; it cannot set off itself in a loop (depth 1, and a stop at 50 an hour that says so).
  Turning one on shows first what it would have done over the last 30 days. It uses the runner Netie has (`netie_loop`), not a second one.

As built (part T). Files: `tables_store.py` (the file, history, undo, suggestions, the three tools, and `Sheets`, which works out formulas), `tables_formula.py` (parser and functions), `tables_files.py`
(CSV and Excel in and out), `when.py`, `tables_routes.py` (both prefixes); pages `co-tables.js`, `co-when.js`, `co-tables.css`. All of it lies in `tables.db` in the company's folder. Nothing new is installed.

- **A formula** is written with names, `[Left] <= [Order again at]`, and kept with ids, so a new name breaks nothing. Linked rows: `sum([Movements].[Pieces])` works both for a column of links here and for a table that
  links to this one. Functions: if, days, sum, count, average, min, max, round, today, empty, and, or, not. Numbers are exact decimals; an amount keeps its currency and two currencies are never added. A cell with a
  mistake says it in words and takes along what stands on it. A formula has at most 1,000 letters as it is typed; with ids it may be longer. One that cannot be read says so in its own cells and the table stays open. An empty cell in `+ - * /` makes the answer wait ("Bought is empty"); `sum([A], [B])` leaves empty ones out. `days(later, earlier)`, as in Excel.
- **Counting.** A sum over linked rows is kept and counted again only for the rows that read a changed cell. It is done in turns of 0.04 s, so another table, the list and edits never wait for it. One table may ask for
  80 million small steps at once (`MOST_WORK`: a linked cell is 1, a part of a formula in one row is 30, a linked text is 15). A formula past that is refused when it is kept, and says so in its cells when the table grows past it.
  Measured here: 5,000 rows with 200 links each open in 1 s with one sum and 3 s with 18; after one changed cell 0.3 to 0.4 s; another table waited at most 0.2 s meanwhile.
- **A change** names what the person saw there (`was`). A cell it does not name counts as seen empty. If something else stands there now, that cell is not written and both values come back; the page asks. Other cells of the same row go in. A change sent twice is made once.
  Undo takes back one group; cells somebody changed since stay and are named. A page asks every 4 seconds what looks different, by a tick (`GET /crew/tables/{id}?tick=&epoch=`), also for totals that moved because of another table.
- **A file** is looked at first (`POST /look`, `/bring`). A value that does not fit its column stays as text in a column beside it. Rows for a table that is there go in whole or not at all. Lines above the headings, empty
  lines and lines with totals are named. Files up to 10 MB. Limits: 20,000 rows and 60 columns in a table, 5,000 rows in one change.
- **Automations** are looked at by `when.tick()`, called from `netie_loop.tick` about every 20 seconds. Each cause is one row in `fires`; a task carries the fire's code in its source and a draft in its card, and that is
  looked for before it is done again. A rule on a row goes off when it comes true, also through a formula over another table. What comes true and goes away again between two looks is not seen, and the page says so beside the rule. A date is acted on once for each
  date, and still up to 7 days after it when Netie was off. "Stop at 50" is for each automation: it is turned off, says so on Home, and the rest waits for "Do the next 50" or "Leave them out". Two times "not this" to its email draft stops that draft, as for Netie.
- **Whose rights.** An automation acts in the name of whoever turned it on. When that person is removed or may only read, it stops, does nothing of what waits, and tells every owner. Whoever turns it on again takes it over.
- **Mail in automations.** Who wrote and the subject can only be told to people who may open Mail. A task from a mail says neither, nor which customer it was, because everybody sees tasks; such a text is refused. Somebody who may
  not open Mail sees the sentence of the automation, but not what it did, how often or when. An email draft from a mail is only for the person who turned it on.
- Passwords and keys are covered in names, notes, choices, rules, automation texts and reasons as in cells. A bare password with no word beside it is not known as one, as everywhere in the app.
- What it told or asked is on Home (`GET /crew/when/notes`). The answer to a question can go into a yes or no column of the row, as that person's own change.
- The look back plays the last 30 days again from history. For dates and mail it uses today's dates and kinds, and says so. Bookings are only known from the day the calendar part is joined.
- `calendar_store.on_asked(fn)`: `fn` gets one mapping or object with `id`, `name` and `start` (or `time`).
- Not in it: moving a card in the calendar view by hand, conditional colours, rows of tables in the one search, and an answer of a form as a row of a table.
- See it: `python -m tests.crew_tables_dev --port 18795 [--many 5000]`. Prove it: `python -m tests.crew_tables_rules` takes each guard out and shows that its test fails.

## Who edits what

K owns its four files and `tests/test_crew_calendar*.py`. T owns its six and `tests/test_crew_tables*.py`, `tests/test_crew_when*.py`. Nobody edits
`server.py`, `company_app.py`, `policy.py`, `bots.py`, `shared.py`, `signin.py`, `app.html`, `shell.js`, `netie_loop.py`: write what you need under "For the joiner".
Events T needs from K: `calendar_store.on_asked(fn)`. Each part runs alone in its tests through a small app that mounts only its router.

# Company app, round nine: one app

Founder, 2026-12-24: AirGPT, Space, DropConvert and Crew become one product line in a single app, not many. Refs: his words of that day.

## What was looked at, by running it

| Tool | What it is today | What happens to it |
|---|---|---|
| Crew company app (`/app`) | Sign-in with roles, chat with helpers, mail, calendar, tasks, docs, tables, flows, approvals, vault. 1,300+ tests | **The one app.** Everything else joins it |
| AirGPT | Chat with files and knowledge spaces, for one PC. Its menu is for developers | Its job comes in as **Ask**. The old app stays as the personal edition |
| DropConvert | Any file to text, masked copy | Its job comes in as **Files**. The service stays for sound and video, behind the app |
| Space | PDF and picture tools on Windows | The tools a business needs come in as **Files**. The preview key stays a Windows program |
| DMS | The company's figures, with a page of its own | The engine behind Numbers, hidden in the bundle (part N) |
| deck-engine | Slides, documents, posters | Stays the engine behind Numbers, Netie and Ask (`CREW_DECK_URL`) |
| netie-crew (:8022), netie-control | Operator boards | Not in the customer app |

One menu, one sign-in, one vault, one place for files. A person never sees the name of an engine.

## The one reader (`file_read.py`, `file_scan.py`), built

`file_read.read(name, data)` gives `FileText(name, kind, pages[Page(n, text, label, how, unsure)], tables[gather_clean.Table], problems, children)`
or raises `gather_read.ReadError` with one plain sentence. Same tables and rules as Set up. A page that is a picture is read on this
computer by RapidOCR (Apache-2.0, its models come in the package), English, Malay and Chinese. What it is not sure of is in `unsure`.
Without RapidOCR it says so. Kinds: PDF, Word, Excel, CSV, JSON, SQLite, mail, web page, text, PowerPoint, pictures, zip.

## Part A: Ask (`ask_store.py`, `ask_read.py`, `ask_run.py`, `ask_routes.py` prefix `/crew/ask`, `ui/co-ask.js`, `.css`)

A quick, private question about files, answered with sources that open. A helper does work; Ask answers. It is one short loop and not a
run of a team, so it costs a fraction of the tokens. "Give this to a helper" turns a question into a job.

- Chats belong to one person. Nobody else sees them, an owner neither. Rename, delete with undo, search.
- Files: drop, paste or pick, also from Files. Read with `file_read`, kept for this chat. Each file shows what was read and what was not.
- The model never does sums and never sees a cut file as if it were whole. It gets a list of the files with their columns and
  sizes, and three tools: find words, open a place, calculate over **all** rows (one read-only SELECT). The web only when the switch is on.
- Every fact has a small number. Pressing it opens the page, or the rows, beside the answer.
- **Every row counts.** Rows that repeat another one exactly are kept (`file_read.read(..., keep_repeats=True)`), and the card of the file says how many
  there are. A chat from before this holds its tables without them: its sums say "without 1 that repeat another" until the file is added again.
- **Checked by code, not by the model** (`ask_figures.py`, `ask_words.py`, `ask_calc.py`): each figure must stand in what the tools gave back. One that needs a
  mark gets it where it stands, with the reason: not found; from your question, not in your files (dotted, not a warning); a minus that was dropped, unless
  a word beside it says loss, credit, less, down, in English, Malay or Chinese; another currency; in your files, but not in the file named after it. Headings
  count: "Amount (USD)", "RM '000", "%". "About 2,100" may stand on 2,098.40. Figures in words ("fifty thousand") are checked too.
- A number that the model wrote into a calculation itself, in a label, a CASE or a constant, does not count. Only cells of the files and true results do.
- The check knows figures, not what a sentence claims: a right figure under a wrong name, and a plus that is told as a fall, are not seen.
  `tests/crew_ask_marks.py` holds 166 answers judged by hand, wrong and right ones; `python -m tests.crew_ask_marks` counts how many agree.
- No model connected: the best places in the files are shown as they stand, and it says that no model wrote anything.
- Under an answer: Copy, Word, Excel, To Docs, Make tasks, Mail draft, Give to a helper. Each shows what it will make first. Nothing is sent.
- Edit an earlier question: a second version starts there, and both stay.

Built. `ask_figures.py` is the check, `ask_make.py` what an answer becomes, `ask_picture.py` draws a scanned page. Members and owners only.
`#/ask?file=<id>` begins a chat with a file of Files, also with one's own private file, and never with somebody else's. The words are not in the company's one search.
What a search for the web may not carry out (`ask_private.py`): names of people and companies (columns such as name, staff, customer, supplier and what
`file_private.py` finds in text), emails, phones, ID and order numbers, addresses, and amounts compared as numbers. What stands in the question itself may go.
These are fixed rules and they miss things. Other words, percentages, dates and small counts may go out, and the page says that other words may.

## Part F: Files (`file_tools.py`, `files_routes.py` prefix `/crew/files`, `ui/co-files.js`, `.css`), built

One page for every file, and what people open five other programs for: read a scan, get its table as Excel, make a clean text copy, cover
personal details, join, split, turn and reorder PDF pages, add page numbers or a stamp, pictures to PDF, make a picture smaller. The
original is never changed: the result is a new file beside it. "Ask about it" opens Ask with the file. The list is the one of Docs, Files.
Helpers get the same reader: a PDF, scan or slides given to a helper has a text copy and a CSV of each table beside it, as Excel has.
A covered copy is made of pictures of the pages, is read back before it is given, and is thrown away if a covered detail can still be
read. What points to a person is found by rules (`file_private.py`), so the person looks at the list first. A private file's copies stay
private. Pictures of pages need the `scans` extra; the lock files still have to be made again for it.

## Part B: jobs with files (`bills_*.py`, `origin.py` prefix `/crew/bills`, `ui/co-bills.js`, `.css`), built

Two jobs a factory pays for, on the page Files, with no menu item of their own. No AI model reads or decides anything here: fixed rules
decide, and what the rules are unsure of is shown to a person and stays out of the money until that person says what it is.

- **Match bills.** Orders, deliveries and supplier invoices in, the money that looks wrong out: billed twice, more than came, more than ordered,
  another price, never ordered, wrong sums. `bills_lines.py` finds what each file is and which column is what (English, Malay, Chinese).
  `bills_match.py` holds the lines against each other in exact decimals. Money is counted once, each line in its own currency, and the
  tolerance is on the screen and starts at 0.
- **Proven, or to look at.** Accusing an honest supplier is worse than leaving a finding open. In the total and in a message is only what the papers
  here prove. The rest stands under "To look at" with its amount and the reason: no order named, a delivery paper that is missing, a supplier
  who is not named, a number that reads two ways, a picture that was not clear, a rounded price, tax that nobody wrote. A person can take one in.
- **Read as people write.** Equal rows are two rows: they are counted, and the page says so. (Set up leaves out a row that repeats another one when
  the table has a number of its own for each row. `gather_clean.with_repeats` puts them back here.) An order number is filled down only in merged
  or grouped lists, and a missing one is said. `1.500` beside `2,60` is 1500. Discount, tax and freight in rows of the table are the foot of the invoice.
  Two suppliers may share a number of an order, a delivery or an invoice. One item at two prices is weighed at both. Freight and handling under
  the table are held against the order. A total that also says its worth in other money is read in the money of the lines.
- **Origin file.** `origin.py` is the cost analysis of the sales demo, held equal to it by `tests/fixtures/origin_core.json`, which
  `scripts/origin_fixture.mjs` writes. The rules, the exchange rates and the parts are on the sheet. A person at the factory checks and signs. Netie does not certify.
- Both papers stand side by side under a finding, with the file, the page and the row. A person agrees, or says why it is fine.
- Made from it: one Excel with the answer on its first sheet, and a message for each supplier in English and Chinese. Nothing is sent.
- A check is kept. New files can be added to it, and what is new since then is marked. It reads files that its person may read, and is private when one of them is.
- Two people can work on one check. A change waits its turn and is written in one go, so a program that is stopped leaves the check as it was; a check
  of older rules, or one left half made, is worked out again when it is opened. Reading a file holds nobody up.
- Long checks: findings come 200 at a time and messages when asked for, all of them are in the Excel, and the work runs in a program of its own
  (`bills_work.py`). 220,000 lines: the page went from 259 MB to 0.5 MB, the list of checks from 15 s to under 0.1 s, and the longest
  wait of other people from 13 s to 0.4 s. The check itself takes 80 s, its Excel 100 s, on 4 cores.
- `tests/test_crew_bills_hard.py` holds 148 hard cases with their answers worked out by hand, and invented honest companies that must never be accused.
- Helpers have the tool `match_bills`: it takes the new files, leaves the Excel in Files and the findings in the check. It cannot tick a finding.
- "Try with an example" uses invented files that `scripts/make_bills_example.py` makes.

A photo that is a little tilted is levelled before its table is read. Handwriting is not read well, so a person checks those lines.

## Part N: the numbers in the bundle (`app_parts.py`, `figures_door.py`, `scripts/app/figures.py`), built

A new customer's first button is Set up, and Numbers, slides, workbooks and forecasts all rest on DMS. So DMS is a hidden part of the one
app now, in every way to install it, and nobody sets an address or an id of a space.

- **What it needs, found by trying.** Without Postgres DMS works until its next start and then does not know the company any more, so
  there is a Postgres, of its own and with no port. Every change in DMS asks Cortex first and is refused without an answer, so there is
  a small Cortex ("gate"), from the app's own image. OpenVault is not needed by DMS itself: it asks for a model through the app.
- **The door.** DMS asks a model at one address. That is a door of Crew on 127.0.0.1 which opens to one random word and asks the model
  Crew uses, through `llm.chat`. One AI key serves everything, DMS never sees it, and its cost is counted with the rest.
- **No model, no figures.** DMS lets a model find the way to each figure once and then reads the figure from all rows without a model. So
  a customer without an AI key gets clean files, and no Numbers and no slides. The pages say so in one sentence.
- **When it is silent.** Not connected, not answering, no model, or made anew: each has a sentence of its own on Numbers, Set up and Home,
  with what still works. In the last case Set up loads the files that it kept once more, into a new space.
- **Backup.** `figures.py save` copies DMS's files and tables while they are in use, `care_backup` packs that copy, and a start under a new
  name puts it back into a database of its own. The former one stays.
- The stand-in model writes the SELECT for six of the figures by simple rules, so the whole way can be tried and shown without a key.

Still to do: the Constructor page names DMS to the customer.

## Part R: the models (`llm.py`, `config.py`, `openvault.py`)

DeepSeek works with tools and thinking as its documentation says. Cursor is an agent service for code, not a chat model: it is offered
as a connection the company makes with its **own** key, never a key found on the computer. Cursor's terms do not let one person's plan serve
customers. A stand-in model for tests says that it is one.

### Part R, as built

**DeepSeek.** Crew asks it not to think. Thinking is on by default there, and a request with tools must then carry the `reasoning_content` of
every earlier turn, or it is a 400 ([thinking mode](https://api-docs.deepseek.com/guides/thinking_mode/)). Crew rebuilds earlier turns from the
conversation a person sees, which never holds a model's private reasoning, so sending it back would mean storing it. Reasoning that comes anyway
is dropped at once: not shown, not kept, not logged. Both ways to a model do this. A call that goes to `auto` relies on OpenVault for it
(OpenVault #248).

**When it does not answer**, a person reads one sentence, with the technical line under Details (`model_words.py`): no money left (402), too many
requests with the wait when one was named (429), broken for now (500, 503), key, model, too slow, not reachable, empty, cut off. Busy, broken or
empty is asked once more: the same model, before a word was heard, and only when the wait is 20 seconds or less. No other provider is tried by
Crew. An answer that hits the length limit says so at its end. A tool call whose fields are not valid JSON does not run; the model is told and
writes it again.

**Cursor** is out of the list of models, because `api.cursor.com` starts agents and has no chat address. A setting that still names it gets a
sentence. `CURSOR_API_KEY` is not read from the environment or from Crew's own file any more, and no longer copied into OpenVault. What it is now:
coding jobs (`connections_cursor.py`, owner routes under `/crew/cursor`), off unless `CREW_CURSOR_JOBS=1`. An owner gives the company's own key,
which goes to OpenVault, and names the repositories. A helper may ask for a job; a person sees the task, the repository and that it costs money,
and says yes each time. An approval that is remembered for other tools does not count here. The job comes back with its state, link and branches,
and opens no pull request by itself. **Not tried with a real key.** There is no page for connecting it yet, only the routes.

**Stand-in** (`python -m tests.stand_in_model --port 8199`, settings in its first lines): `stand-in-simulated`, simple rules, no AI. The app names it
where it says that a model is connected, and each of its answers ends with a line that says so.

**What a job costs.** The eval in PR #589 used about 33,000 to 42,000 tokens for one helper task, in 3 to 4 calls (counted as characters / 4, so an
estimate, and too low for Chinese). It gives no split. Below, 2,000 of them are taken as written and the rest as read, with nothing from the cache, so a real
loop, which sends the same beginning again, should cost less. Prices from [DeepSeek's page](https://api-docs.deepseek.com/quick_start/pricing), read
24 December 2026, in USD per million tokens (read without cache / written).

| Route | Price off-peak | Price peak | One task off-peak | One task peak | 1,000 tasks, peak |
|---|---|---|---|---|---|
| DeepSeek Flash (`deepseek-flash`, the default) | 0.15 / 0.60 | 0.30 / 1.20 | $0.006 to $0.007 | $0.012 to $0.014 | $12 to $14 |
| DeepSeek Pro (`deepseek-v4-pro`) | 0.66 / 1.98 | 1.32 / 3.96 | $0.024 to $0.030 | $0.049 to $0.061 | $49 to $61 |
| Cursor coding job | the company's own Cursor plan | the same | not comparable: another kind of work, billed by Cursor | | |
| Stand-in | nothing | nothing | nothing | nothing | nothing |

Through OpenVault or directly, DeepSeek charges the same. Peak is 01:00 to 04:00 and 06:00 to 10:00 UTC, Monday to Friday, except Chinese public
holidays: 09:00 to 12:00 and 14:00 to 18:00 in Malaysia and Singapore. That is most of a working day, so quote peak prices.

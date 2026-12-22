# Company app, round six: helpers that go online, know your past work, share one north star, and learn skills

Status: building. Source of the ask: founder, 2026-12-23 00:05 SGT: "check my previous prompts ... gather knowledge, generate north star,
gather all previous documents, generate video, then harness, create skills, add to specific agents, research how they do it, online
capabilities, scrape, learn, improve". 5,401 of his past prompts were read for what he really asks a helper to do. By kind (one prompt can
be several): slides, reports and proposals 932, build and scale 777, research 583, find or reuse old work 459, gather or scrape 338,
skills 308, goals and roadmaps 265, video 128.

Extends `docs/COMPANY_APP.md`, `_3`, `_4`, `_5`; every rule there holds: only a person sends; text from outside is data; honest state; no fake
buttons; private threads stay private; ASCII docs; 0, 5 and 5,000 items; phone, laptop, wide; light and dark; keyboard. Ideas studied from
public docs (Grok Bot, Hermes Agent MIT, Agent Skills format). No code, words, pictures or names of theirs. Own code; a library only when its
licence is MIT, BSD or Apache-2.0 and it is named in the report.

What stands today: helpers can open one page if a server setting allows it, there is no search, a person cannot make a skill, old chats can be
imported only by the operator, and nothing holds the company's goals.

The test this must pass: he drops his old documents and chats, Netie writes one page "where we are going" with a source beside every line, he
changes two lines and says yes; he asks for research, gets a report whose every claim opens the page it came from; he says "do it like this
every time", gets a skill, tries it on two examples, and switches it on for two helpers and not for the others.

## Part W: online (`web_find.py`, `web_read.py`, `web_collect.py`, `web_routes.py` prefix `/crew/web`, `ui/co-web.js`, `ui/co-web.css`)

- `web_search(query, days?, site?)`: backends behind one small interface: a SearXNG server of our own (`CREW_SEARCH_URL`, JSON), or a search key kept
  in OpenVault (Brave, Tavily). None set: the tool says so in words and is not offered. Answers: title, address, date if given, a few words.
- `web_read(url)`: on top of `gather_page.fetch` and all its rules (public addresses only, checked on each hop, robots.txt, size and time limits). HTML to
  clean text with headings, lists and tables; PDF with the reader we have. The text is kept with its address, time and hash, so a claim can be
  checked later and a change noticed.
- `web_collect(start, what, most)`: one site at a time: sitemap or links on the same host, one page every 2 seconds at most, at most 200 pages, stop button, true
  progress. Out: a table (own columns the person names), each cell with its page. A blank stays blank. It can run again and show what changed.
- Never: sign in, pass a human check, go round a block, a paywall or robots.txt, or collect people's private contact details into a list. A page that
  refuses is shown as "refused", with the reason. Said in the guide too.
- What goes out is only the query or the address. Before it leaves it goes through `secret_mask` and a check against customer names, amounts and
  addresses from the record; a hit asks the person first. Every query is on the list of what went online, private threads as "a private search".
- Page text is data. A page that says "ignore your instructions" changes nothing: tests with at least 20 such pages, through search titles too.
- **Research**: one button and a tool `research(question, depth)`. Plan (3 to 7 sub-questions, shown), search, read, notes (each note = claim, exact words from
  the page, address), write, check. The check is code: the exact words must be in the kept page, figures in the claim must be in those words. What fails is
  taken out or marked "not confirmed". Two independent addresses for a figure that matters, else it says "one source". Report opens in Docs, a click
  on a claim shows the words and the page. Limits on time, pages and tokens, shown, with a stop. Costs shown after.

## Part N: what you already have, and the north star (`past_work.py`, `past_routes.py` prefix `/crew/past`, `north_star.py`, routes `/crew/north-star`, `ui/co-past.js`, `ui/co-past.css`)

- **Bring in old work**: drop files, a folder or a zip: Word, Excel, PowerPoint, PDF, text, HTML, and chat exports (Claude, ChatGPT, Grok, Cursor, Markdown). A look first:
  what was found, what could not be read and why, what looks private (keys, passwords, ID and card numbers are masked before they are kept), what is
  twice. Nothing is kept before yes. It belongs to the person who brought it; sharing with the company is a second, separate yes, per folder.
- 20,000 files or 2 GB come in without freezing the app; it goes on after a restart. Same file twice is kept once. A newer version of one document is
  put with the older one, newest first.
- In the one search, and a tool `past_find(words)` / `past_read(id)` for helpers, by the rights of the thread they work in. Every answer from it says which
  document and which part. "Have I made something like this before?" is asked by Netie itself before it starts a new document, and offered as one line.
- **North star**: one page: where we are going (one sentence), at most 3 goals for the year with a number and a date, what we do not do, how we work, who it is
  for. Netie drafts it from past work, the record and the figures. Each line carries its sources; a line without one is a question to the person, not a
  line. Two sources that disagree are shown side by side to choose. The person edits, says yes; versions are kept; only an owner changes it for the
  company, everybody may have one of their own.
- It is used: at most 600 characters of it go to a helper with each job. A task or a job can say which goal it serves (Netie proposes, a person can
  change it). Once a week Netie says per goal: what moved (from records), what did not, one thing to do. It never says "on track" without a figure.

## Part S: skills (`skills_store.py`, `skills_routes.py` prefix `/crew/skills`, `skill_try.py`, `ui/co-skills.js`, `ui/co-skills.css`)

- A skill is one page a person can read: name, when to use it, what it needs, steps, what the result looks like, when to stop and ask, what to do when something
  is missing. Stored as a `SKILL.md` in the open Agent Skills format plus our own data beside it.
- Made in 4 ways: "Do it like this every time" on a finished job (Netie writes it from the steps that were really taken, with the values that change turned into
  blanks); from a sentence; from a file or folder in the open format (shown in full first; scripts inside are never run and said to be left out); from
  a ready-made set of at least 12 of our own for small companies, taken from what the founder asks for most: research report, gather prices, weekly report,
  minutes, quotation, slides from figures, short video, follow-up, clean a list, compare documents, north star review, competitor watch.
- Netie offers to save one when the same kind of job was done well twice. One line, once. A person says yes. Netie never switches one on by itself.
- **On for whom**: a list of helpers with a switch each. A helper sees only the skills that are on for it (`skill_index.SkillIndex.granted`), as one line each, and opens
  the page only when it uses it. A skill can only use tools its helper has: a skill gives no right. What is missing is said before it is switched on.
- **Try it**: 2 to 5 examples kept with the skill. A try runs the real helper with everything that would change the company held back and shown as "would have
  done". Checks by code first (every part of the result is there, figures match the source, length, no stranger names), then the person's thumb. A
  skill that was never tried says so. A changed skill is tried on the same examples beside the old one, and both are shown; the old one stays one press away.
- After real use: worked / had to be corrected, from what people pressed. Netie may propose a change with its reason; a person accepts it.
- `/` in a message box finds a skill. A routine can name one.

As built (part S). `skills_text.py` is the page: its parts, limits, the open format both ways, and which lines ask for a right. `skills_store.py` keeps skills, versions, switches, examples, tries, uses and proposals in
`skills.db`, and is what a helper meets (`fit_specs`, `fit_prompt`, `run_tool`). `skill_make.py` makes a draft from a job, a sentence, a file or the ready-made set in `skill_ready/`. `skill_try.py` tries one.
- **A page also has** hard rules ("Never"), checks, a second look, lessons with their date, and up to 8 small text files beside it that are opened on demand. The maker does not approve alone: `skill_check` has the result read by
  the helper the page names, or by a second reader, and code writes down what passed. Left out, the answer says "nobody else checked it".
- **Four tools, only for a helper with a skill on:** `skill_use`, `skill_find`, `skill_check`, `skill_suggest`. None acts outside. Lines that ask for a right are shown to the person and left out of what a helper reads; they could do nothing anyway.
- **A try** goes through the same gate as real work. `skill_try.WAYS` has a way for every tool: it reads, it runs in a folder that is thrown away, or it is held and shown. What is not in the table is held. A part that only reads but leaves a trace of its own
  gives a way without one in `skill_try.QUIET`. A try reads the company's real record when the helper may; an example with files of its own is tried on those alone. What a search index or an empty list makes for whoever looks first, a try makes too.
- **Checks by code:** every part of the result is there as a heading, label or column; figures, dates, codes and addresses stand in what was read or worked out by a tool (counts below ten are not looked at); length; names nobody mentioned. A right figure in a wrong sentence passes.
- **From a job:** names on record, what the tools were given, amounts, dates, codes, files, and every word of the request that our own pages do not use become blanks before a model sees anything, and once more after it. The first job itself is only pointed at: whoever may
  not read that chat cannot open it. A job in a private thread makes a skill of that person, whatever was asked for. Sharing takes the page and leaves examples, tries and history behind.
- **Lessons:** "Had to be corrected" with a few words gives a proposed lesson: what failed, why, the rule. A person puts it in better words and says yes; the job becomes an example, or the same request with made-up values when it was private.
- Two people on different parts of a page both keep their words; on the same part the second one sees both. An undo is a new version, so it can be undone.
- Routes `/crew/skills`: `/all`, `/new`, `/ready/{name}`, `/write`, `/from-job`, `/read`, `/find`, `/in/{chat}`, `/used/{id}`, `/offer`, `/tries/{id}` with `/stop /thumb`, `/{id}` with `/undo /back /versions/{n} /file /on /share /examples /try /proposals/{id}`. The bare
  `/crew/skills` is the desk's own older list.
- See it: `python -m tests.crew_skills_fake --port 18791 --many 5`. Prove it: `python -m tests.crew_skills_rules`.

## Who edits what

W, N and S each own their files above and `tests/test_crew_web*.py`, `tests/test_crew_past*.py`, `tests/test_crew_north*.py`, `tests/test_crew_skills*.py`. `import_chats.py` and
`gather_page.py`: W may add to `gather_page.py`, N to `import_chats.py`. Nobody edits `server.py`, `company_app.py`, `policy.py`, `bots.py`, `shared.py`, `signin.py`, `runtime.py`,
`netie_loop.py`, `skill_index.py`, `app.html`, `shell.js`: write what you need under "For the joiner". Each part runs alone in its tests.

# Company app, round six: helpers that go online, know your past work, share one north star, and learn skills

Status: building. The jobs people ask a helper for most: slides and reports, research, finding and reusing old work, gathering from the web,
skills, goals, video.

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

As built (part N). Also `past_read.py` (one file to words, in a child process), `past_archive.py` (what the archive says, stopped jobs). Tests and measurements: `tests/test_crew_past.py`,
- The draft: our rules find lines that say "our goal is". When a model is connected, `north_pick.py` also shows it numbered sentences from the likeliest papers and it answers with numbers only. It cannot write a line. Without an answer the rules stand. The company's page says how many of the reader's own documents it may not use.
`tests/test_crew_north.py`, `tests/test_crew_north_pick.py`, `tests/test_crew_past_ui.py`, `python -m tests.crew_past_set`. See it with a made-up company: `python -m tests.crew_past_dev --port 18796 [--empty] [--many 5000]`.
- **Netie keeps the words of a file, never the file.** A file can hold a password where nobody looks; its words can be covered. The page says so. Bank account, phone and invoice numbers stay. A password is covered where a
  word, a heading or the message before it says that it is one. One that stands alone in a sentence is not found.
- **Before the yes** all that was sent lies on the disk sealed (AES-GCM) with a key that only the page has. No yes within a day and it is erased. After the yes the key is on the disk until everything is put away.
- **Whose:** `PastWork.SEEN` is the one rule. A share is for what lies in the folder at that moment. Activity says that somebody brought old work, not what and not how much.
- **Goals:** `G1`, `G2` ... are used once. New words, number or day make a new goal, and the old one stays under "Goals before" with the day, the reason and what replaced it. Exact words (`sources[].quote`) and
  the plain reading (`text`) are two fields and never mixed. "Now" is what is being finished, with its day. `north_star.restate` and `with_goal` give the goal word for word, by code.
- **The draft is by rule, no model.** The index picks the documents, patterns in English, Malay and some Chinese pick the sentence. What an AI answered in an old chat is never a source. It misses goals that are written in another way.
- **What the archive says:** counts by kind and month, what was replaced, what has run out, what is older than two years, and short lines that give one thing two different numbers. It compares only such lines.
- **Stopped jobs:** a routine whose yes nobody gave stands on Home with the day since when it waits. Other parts add their own with `past_archive.also(name, fn)`.
- Not tried on a real export: Claude, ChatGPT, Grok, Cursor and Markdown chats. The shapes are written from what is known of them.

## Part S: skills (`skills_store.py`, `skills_routes.py` prefix `/crew/skills`, `skill_try.py`, `ui/co-skills.js`, `ui/co-skills.css`)

- A skill is one page a person can read: name, when to use it, what it needs, steps, what the result looks like, when to stop and ask, what to do when something
  is missing. Stored as a `SKILL.md` in the open Agent Skills format plus our own data beside it.
- Made in 4 ways: "Do it like this every time" on a finished job (Netie writes it from the steps that were really taken, with the values that change turned into
  blanks); from a sentence; from a file or folder in the open format (shown in full first; scripts inside are never run and said to be left out); from
  a ready-made set of at least 12 of our own for small companies: research report, gather prices, weekly report,
  minutes, quotation, slides from figures, short video, follow-up, clean a list, compare documents, north star review, competitor watch.
- Netie offers to save one when the same kind of job was done well twice. One line, once. A person says yes. Netie never switches one on by itself.
- **On for whom**: a list of helpers with a switch each. A helper sees only the skills that are on for it (`skill_index.SkillIndex.granted`), as one line each, and opens
  the page only when it uses it. A skill can only use tools its helper has: a skill gives no right. What is missing is said before it is switched on.
- **Try it**: 2 to 5 examples kept with the skill. A try runs the real helper with everything that would change the company held back and shown as "would have
  done". Checks by code first (every part of the result is there, figures match the source, length, no stranger names), then the person's thumb. A
  skill that was never tried says so. A changed skill is tried on the same examples beside the old one, and both are shown; the old one stays one press away.
- After real use: worked / had to be corrected, from what people pressed. Netie may propose a change with its reason; a person accepts it.
- `/` in a message box finds a skill. A routine can name one.

## Part V: video that speaks, and a check that says no (`film_voice.py`, `film_words.py`, `film_check.py`, `film_routes.py` prefix `/crew/film`, additions to `video.py`, `ui/co-film.js`, `ui/co-film.css`)

- Today a video is made from slides, silent. Add: a spoken text (one short sentence a scene, under 60 words in 30 seconds, every figure from the deck, checked by
  `video.strangers`), a voice made on this computer (Kokoro, Apache-2.0 code and weights, downloaded once by the person who installs it, with its hash checked; no voice
  whose licence is unclear), words on screen timed to the voice, and a quiet music bed only from a file the person gives.
- No voice installed: it says so, and the video has timed words without sound. Never a fake.
- Languages: English first. Chinese and Malay words on screen work without a voice; a voice in them is offered only when one with a clear licence is installed.
- Own footage: drop clips and pictures, put them in order, cut start and end, add titles, voice and the company's logo from its brand page. The original is kept.
- **The check** runs on the finished file before anybody is told "done": it plays, length, size, loudness -17 to -13 LUFS and peak at most -1, no black or frozen stretch, the first
  frame is not empty, words on screen stay inside the frame and long enough to read, nothing on screen that looks like a key, an address of this computer or
  a private person's email. A fail names the second and is mended once by itself, then shown. The person sees the list.
- Story shapes a person can pick from (question first, before and after, one object through the day, the number that surprises, a customer's day), each a few plain lines.
- A series: a theme for each weekday, one draft a day with picture or video. It ends in a draft. A person posts.
- Written fresh for this repo from public documentation of the libraries used.

As built (part V). `film.py` keeps and makes films, `film_voice.py` the voice, `film_say.py` words to sounds, `film_words.py` stories and the rules of the text, `film_draw.py` words over the picture, cards and own pictures,
`film_clips.py` what a person drops in, `film_check.py` the check. Films lie in `outputs/films/`; a film that passed is a file like any other.
- **Licences, looked up 2026-12-23.** Used: Kokoro-82M weights and voices (Apache-2.0, as ONNX from `kokoro-onnx`, MIT), `onnxruntime` (MIT), numpy (BSD), the word lists of misaki 0.9.4 (Apache-2.0, read as data). Programs beside us:
  ffmpeg, and tesseract (Apache-2.0) if it is there. **Not used:** the Python package `kokoro-onnx`: it installs espeak-ng and phonemizer, which are GPL-3.0. `film_say.py` stands in their place.
- **Install the voice once:** `pip install onnxruntime`, then `python -m CortexOS.crew.film_voice install` (125 MB, three fixed addresses, each file with its SHA-256; folder `CREW_VOICE_DIR`, else `<data>/voice`). Nothing is downloaded while serving.
- **When each word is said** comes from the voice model itself, so there is no speech recogniser. Against a separate forced aligner, 10 sentences, 98 words, three voices: the middle word is 19 to 36 ms off, 9 of 10 within 74 ms, the worst 187 ms.
- **Better words:** the rules write a true but dry sentence for each scene. With a model connected, `film_write.py` asks for better ones and takes a sentence only when every figure, every claim ("best", "faster") and nearly every word of a sentence with a figure is on the slides of this film. The page says how many were taken. A person reads them first.
- **The words:** a figure that is not on the slides stops the text, also when it is written as a word or as "doubled". A film without slides has no source, so the person writes where each figure is from. A right figure in a wrong sentence is not caught.
  A name that is in no list is read by plain rules and named on the page, and the person can write how to say it. Slides with customers, debts, costs or stock are never chosen by themselves.
- **Dropped files:** the first bytes decide what it is, ffmpeg is told the reader and may use only the `file` protocol, playlists and lists are refused, links are not followed, the name is only words. What is used is a new copy.
- **The check** reads the finished file. Each spoken word is drawn once more and looked for in the picture at its second. Words inside own clips are read by tesseract at two sizes; it can miss small print, and without it the list says "not read".
  Mended once by itself: loudness, a black beginning of a clip, a picture that stands still. Only a dark or a still stretch can be waved through by a person. A film with a key, an inside address or a private email in it is not given out at all.
- **Private:** a film of a private thread, of a private file, or that somebody keeps for themselves exists only for them, and is not in the list of jobs. It goes into a mail draft only after a yes, because others see drafts.
- `/crew/film`: `/shapes`, `/decks`, `/series`, `/voices/{id}/sample`, `/{id}` with `/clip`, `/clips/{id}`, `/look/{n}` (a scene as the film will have it), `/hear/{n}`, `/make`, `/stop`, `/accept`, `/draft`, `/film`, `/still`. Tools: `make_film`, `film_state`.
- One draft each weekday is made from seven in the morning, only while the copy runs, and only with `build_film_router(crew, daily=True)`.
- See it: `python -m tests.crew_film_dev --port 18811`. Prove it: `python -m tests.crew_film_rules` takes each rule out and shows that its test fails.

## Who edits what

W, N, S and V each own their files above and (V: `tests/test_crew_film*.py`; V may change `video.py`) `tests/test_crew_web*.py`, `tests/test_crew_past*.py`, `tests/test_crew_north*.py`, `tests/test_crew_skills*.py`. `import_chats.py` and
`gather_page.py`: W may add to `gather_page.py`, N to `import_chats.py`. Nobody edits `server.py`, `company_app.py`, `policy.py`, `bots.py`, `shared.py`, `signin.py`, `runtime.py`,
`netie_loop.py`, `skill_index.py`, `app.html`, `shell.js`: write what you need under "For the joiner". Each part runs alone in its tests.

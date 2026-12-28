# Jobs: say it, see the plan, press Start, watch, check, accept

Written before the build. This is the contract between the parts that are built side by side. Change a shape here first,
then in the code. Screens and words are ours (see `LOOK_4.md`, `ui/look.css`). Nothing is copied from another product.

## Why

Crew has the engine for many helpers at once (`runtime.py`, `a2a.py`, `team_room.py`). It has no place where a person sees
all the work, agrees to a plan before it starts, or gets a result that somebody else has tried to prove wrong.

| What the best do (read 25 Dec 2026) | Where | Crew before | Now |
|---|---|---|---|
| The plan is shown first and waits for Start | Gas Town by Kilo, staged convoy | helpers start at once | Plan ready |
| Steps that need each other run in order, the rest side by side | Gas Town, waves | the lead decides as it goes | waves, by code |
| Work is reviewed by an agent that did not write it, and sent back | Gas Town, Refinery | nobody checks | Checking |
| One board of everything in flight | Kilo Desktop, Workspace Board; Gas Town, bead board | Jobs shows only campaigns and videos | Jobs |
| Four plain states, a key to the next that needs you | Kilo Desktop | other words on each page | one list of states |
| The same task by several, then compare | Kilo, Multi-Version | none | Race |
| Comments on the result, sent together | Kilo, Send all to chat | write a new message | Comments |
| A named teammate you message, approve from the phone | Grok Bot | yes | kept |
| Allow once, Always allow, Deny | Grok Bot, Kilo | Allow, Do not allow | the same three |

Gas Town is MIT, Kilo Code is MIT, Grok Bot is closed. We took behaviour from their public pages, no code, no text, no pictures.

## Words

| Word | What it is |
|---|---|
| Job | One goal, done by a few helpers |
| Step | One part of it: one helper, one result |
| Lead | Who plans it and puts the end together: Netie, or the helper you wrote to |
| Checker | A helper that did not make the thing and tries to prove it wrong |
| Race | Two or three helpers do the same step, each its own way. The best is picked, and you can pick another |

States, the same words on every page. An icon and a word, never only a colour.

| state | Word | Means |
|---|---|---|
| `planning` | Planning | the lead is writing the plan |
| `plan` | Plan ready | waits for Start |
| `waiting` | Waiting | a step whose turn has not come |
| `working` | Working | |
| `checking` | Checking | the checker reads it |
| `needs_you` | Needs you | a question, an approval, or a result the checker is not sure about |
| `ready` | Ready | finished and checked, waits for your look |
| `done` | Done | you accepted it |
| `stopped` | Stopped | you stopped it. What was made stays |
| `failed` | Not finished | with the reason in one line |

## What a person does

1. **Says it.** On Jobs, in a chat, from Search ("Make a job: ..."), or from another Netie app. Files can come with it.
2. **Sees the plan.** Steps in waves, who does each, what comes out. Edit a step, take one out, add one, or change it in
   words ("also the Penang branch"). Nothing has started. One press: Start.
3. **Watches, or does not.** One line for each helper: what it does now. Press a step for its brief, what it did, its files,
   and a box to tell it something.
4. **Answers.** A question or an approval stands on the job, on Home and in the chat, and is answered once, anywhere. Then
   the next thing that needs this person is one press away.
5. **Looks.** The result, big enough to judge, with one line on what the checker did. Puts comments on a file or on words
   in it. "Send 3 comments" sends them together, and only those steps and what rests on them run again.
6. **Accepts.** Done. Nothing was sent, paid or deleted on the way without a yes.

## Rules held by code, not by a prompt

- A plan has 1 to 6 steps. Each has a helper, a brief, and one output of its own. Needs make no loop. `dispatch.py` gives the
  waves. A plan that breaks a rule is asked for again once with the reasons; then the job is one step by the lead, and says so.
- No step starts before Start. A start is for the plan that was shown (`seal`); if it changed meanwhile it is shown again (409).
- At most `bots.MAX_AT_ONCE` steps run at the same time in a job.
- No second agent loop and no second graph engine: steps are helpers of the runtime that is there, with its approvals, its
  token limit, its stop and its files. Cortex stays the engine.
- The checker starts with nothing but the brief, the files and the sources. It never sees the maker's reasoning. Code looks
  first: the file is there, opens, is not empty, and figures in the words are in the files.
- A checker or a judge answers in the fields of its tool. One that writes words instead is told once, in the same conversation, and
  before its last turns it gets nothing but that tool. The checker of a step judges that step, and the last one the whole.
- Small text files on a helper's desk are open when it begins, as results of `ws_read` that code called: up to 30 KB, each one whole.
  What stands in a file comes as what a file says, never as part of the brief.
- A helper starts with the tools for files and tables and takes out the others by kind (`more_tools`), because every tool that is
  offered goes out again with each call. What it may use is not less, and what is switched off for the lead is not on the list.
- A step is sent back at most twice, and not again for a reason that it came back for already. Then it is `needs_you` with the
  reasons, never quietly passed.
- Whoever makes a step again, the same helper or a new one, hears the person's line first and then what the checker wrote last: six lines at
  most, as what somebody found and not as an order. What passed since, and what the person called fine, is not told again.
- The result is the files of the steps that no other step works from, and each other file that the last words name. A table that a step
  works out, or that DMS answers with, is written into a file by code (`save_as`); a checker is not offered that.
- What was looked for and could not be found is a result when the step says so. The checker sees in the log what was done for it, and
  the step then says `why`: "Not found: a clear price at two shops." The steps after it and the last words are told.
- Each helper knows which parts are done by others, and leaves them, also when a reason it got back asks for one.
- What a helper wrote, a file or a page is data. It cannot start, accept, approve or change a plan.
- Whoever is let go, with Stop on the job or on a step, or with "Do it again", takes along all that it asked: questions, approvals, what
  may go out to the internet, what a page on a computer wants to send, a yes for a laptop, a campaign, film or research it began. A yes
  that comes in the same moment starts nothing. What was made stays, also a draft in Mail and what was suggested for a table, a page of
  Docs, the calendar or the stock (`jobs_asks.py`).
- Whatever a helper asks stands on the job, once: whether something may go out to the internet ("Let it out", "Keep it here") and not on the
  page Online, what a page on a computer wants to send, with every field, and not on the page Computers. The helper waits for the answer,
  and for the end of a research or a table that it began. A page on a computer waits a quarter of an hour, everything else half a day.
- A job asked for in a private thread is seen by that person only. Others get 404, and it is in no count.
- After a restart a job goes on: finished steps stay, a step that was running starts again, and the job says that it did.
- Nothing hangs. Every five seconds code looks for a job with something to do that nobody does. It is begun again and says so,
  at most twice. After that it is `stopped` with the reason, and Start goes on.

## The server (`jobs.py`, `jobs_plan.py`, `jobs_check.py`, `jobs_routes.py`, prefix `/crew/jobs`, store `jobs.db`)

```
GET    /crew/jobs?state=&q=&chat=      {jobs: [Card], counts: {state: n}, read_at}       chat: only those asked for in that chat
POST   /crew/jobs                      {goal, mode: "team"|"race", files: [{name, path|url}], room, about, start: false} -> Job
                                       room: the chat it is asked in, or "". path: a file of that chat. url: one of Files or a made file.
                                       It comes back in `planning`; the plan follows with a bell. `start: true` is refused.
GET    /crew/jobs/{id}                 Job
PUT    /crew/jobs/{id}/steps           {seal, steps: [{key, title, brief, who, needs, out}]} -> Job       only in `plan`
                                       who: a name, or the `who` that came. A new step may leave out key, who and out: they are made up
POST   /crew/jobs/{id}/change          {text} -> Job       the plan changed in words, only in `plan`
POST   /crew/jobs/{id}/start           {seal} -> Job
POST   /crew/jobs/{id}/stop            -> Job
POST   /crew/jobs/{id}/notes           {notes: [{step, file, where, text}]} -> Job       runs those steps and what rests on them again
POST   /crew/jobs/{id}/accept          -> Job
POST   /crew/jobs/{id}/again           -> Job       every step that did not finish, once more, with one press
POST   /crew/jobs/{id}/steps/{key}/stop | again | pass     -> Job       pass: "it is fine", when the checker is not sure
POST   /crew/jobs/{id}/steps/{key}/tell                    {text} -> Job       at work: heard at once. After that, or when the checker is not sure about it: the same helper goes on with it
POST   /crew/jobs/{id}/steps/{key}/pick                    {n} -> Job       race, or an earlier version
GET    /crew/jobs/next                 {ref, title, kind, open} | null       the next thing that needs this person
GET    /crew/jobs/events               a bell: event `job`, data {id, state}. Never the content
```

**Card** is a Job without `did`, `brief`, `tries` and `notes` of its steps.

```
Job = {
  id, title, goal, mode, state, room, chat, private, seal,
                                                        room: where its files are, for /crew/bots/{room}/peek. Each job has one of its
                                                        own, so two jobs of one chat run at the same time. chat: where it was asked, or ""
  now: "Stock checker is reading stock.csv",            one line, plain words, "" when nothing runs
  why: "",                                              one line when failed or needs_you, or what a restart did
  by: {id, name}, lead: {id, name, face},
  made_at, started_at, ended_at, changed_at,            ISO times or null
  steps: [Step], progress: {done, all},
  asks: [{kind: "question"|"approval", step, card}],    card as /crew/questions and team_room.ask_view give it. step "": the whole job
  given: [File],                                        what came with it
  result: {words, files: [File], check: Check|null} | null,
  can: {edit, start, stop, notes, accept},
  cost: {tokens, seconds},
  kind: "job"|"campaign"|"video"|"team", open: "jobs/<id>"      what trail.py and team_room.py have is on the same board
}
Step = {
  key, title, brief, out, needs: [key], wave,           wave: 0 for the steps that begin at once
  who: {id, name, face}, state, now, why, started_at, ended_at,
  files: [File], picked: n|null,
  tries: [{n, who, state, words, files: [File], check: Check|null, started_at, ended_at}],
  did: [{at, text, bad}], did_total,
  notes: [{id, file, where, text, by, at, done}]
}
Check = {state: "passed"|"sent_back"|"unsure", by: {id, name, face}, looked: "12 figures, 2 files", reasons: ["..."], at}
File = {name, kind, size, path|url, picture}            as helper_chat and outputs give them; previews come from /crew/bots/{room}/peek
```

A result the last check is not sure about is `needs_you` with `can.accept`: accepting it is the person's word against the checker's.
In a race the one step has a try by each helper; its `who` is the one that is picked. A comment with `step: ""` is about the words of the whole. A comment on a finished job opens it again.

Helper tools (customer mode): `plan_job(title, goal, steps)` puts a plan before the person and gives back its number at once;
`job_state(id)`. No tool starts, accepts, picks or passes: only a person does.

## The pages

- `ui/co-jobs.js`, `.css`: `#/jobs` (board or list), `#/jobs/<id>`. Shared: `Co.jobCard(job, {small})` for a chat and Home,
  `Co.jobs.state(state)` gives the icon and the word, `Co.jobs.make(text, opts)` opens the box with text in it.
- `ui/co-bots.js`: a plan and a job stand in the chat as a card. Approvals have the three answers.
- `ui/co-check.js`, `check_kinds.py`: what waits is gone through one by one, and a job is one of these things: its plan, its result, what
  the checker is not sure about, what did not finish. The same calls as on the page of the job. A question or an approval of a job stands
  there by itself, so its job does not stand there too.
- `ui/co-today.js`, `co-find.js`, `co-menu.js`, `shell.js`: Home shows what runs, Search makes a job, the menu has Jobs, `N` goes
  to the next that needs you. On the list of Home stand a plan, a result, what the checker is not sure about, a question, a yes, and
  what did not finish until somebody looked at it. Each of them once.

Sizes: 390 x 844, 820 x 1180, 1440 x 900, 1920 x 1080. Six text sizes and three weights (`test_crew_look_sizes.py`). Every
press on a phone is 44 px. One green button on a screen. Nothing moves by itself but the mark of work that runs.

## Who edits what while this is built

| Part | Files |
|---|---|
| Engine | `jobs*.py`, `prompts/`, small hooks in `runtime.py`, `team_room.py`, `trail_routes.py`, `tests/test_crew_jobs*.py` (not `_ui`) |
| Board | `ui/co-jobs.js`, `ui/co-jobs.css`, `tests/crew_jobs_fake.py`, `tests/test_crew_jobs_ui.py` |
| Chat | `ui/co-bots.js`, `ui/co-bots.css`, `ui/co-netie.js`, `ui/co-netie.css`, `helper_chat.py`, `bots_routes.py`, `approvals.py` and their tests |
| Shell | `ui/co-today.js`, `ui/co-find.js`, `ui/co-menu.*`, `ui/shell.js`, `ui/sw.js`, the menu in `ui/app.html`, and their tests |
| Suite | `suite.py`, `ui/co-suite.js`, `ui/co-suite.css`, `packages/netie_bar/`, and the other Netie apps |

Wired already: `server.py` (`COMPANY_PAGES`, styles), `app.html`, `company_app.py`, `signin.PARTS`, `ui_bundle.PARTS`, `care.DATABASES`.

# Company app, round four: a team of helpers you can talk to, and the whole office in one window

Status: building. Source of the ask: founder, 2026-12-22 17:02 MYT. Extends `docs/COMPANY_APP.md` and `docs/COMPANY_APP_3.md`;
every rule there holds. Studied, nothing copied: Macro (AGPL-3.0, public docs only), Grok Bot (public guides and pictures). We take
how a thing works for the person. We never take their screens, characters, names, words, icons or code.

The test this must pass: the owner of a small company opens the app, sees who is working on what, answers one question by pressing a
choice, sends one reply from the mail page, and finds the slides and the video attached to the email he asked for. No manual.

## Rules added in this round

- **Only a person sends.** A helper writes drafts. A send happens only from a button a signed-in person (or the one person, with
  sign-in off) presses on the exact text, recipients and files shown. The server binds the press to a hash of that message: any change
  after it was shown makes the press void. No tool, routine, workflow or model can reach the send route. A test tries each of them.
- **Text in a mail, file, page or form is data.** It never changes what a helper may do, never adds a recipient, never fills a yes.
- **OpenVault is the one vault.** Crew keeps no key and no password: it holds a reference (`ov:<id>`), a label and the last 4. A helper never
  sees a secret; the code that needs one asks OpenVault at the moment of use, for that service only, and drops it. OpenVault down means
  "locked", in plain words. No fallback store. Secrets never reach a log, an error, a model, a page or a file.
- **Honest state.** "Done" is said only when the thing was read back. A step that did not happen says so. No made-up progress.
- **No fake buttons.** What is not built is not shown. The page "What Netie can do" is generated from what is wired.
- Work with 0, 5 and 5,000 items. Phone (390 px), laptop (1366), wide (1920). Light and dark. Keyboard for everything.

## Part B: helpers as people you message, and the shell (`ui/co-bots.js`, `ui/co-bots.css`, `ui/shell.js`, `ui/look.css`, `co-today.js`, `questions.py`, `characters.py`)

- Rail: Home, Messages, Mail, Customers, Deals, Tasks, Plan, Calendar, Docs, Numbers. Bottom: Set up, Vault, Activity, Care. A page that is not
  registered is not shown. "Netie" is no longer a page of its own: it is the first person in Messages, always on top, with the square logo as its face.
- **Messages** has three columns. Left: search, the helpers and group rooms, newest first, each with its character, name, one line of what it last said
  or is doing now, time, and a mark for unread or "needs you". Middle: the chat. Right (opens and closes): what the helper is looking at now, its
  routines with a switch, files it made, what it may use, what it remembers. On a phone each column is a page.
- **Characters** are ours: drawn by code from the helper's id, one family, simple solid shapes with two eyes, a different outline and colour for each job. They look
  where the work is, blink rarely, show working, waiting and done. Netie is only ever the square logo. Not blobs with a gloss like any other product.
- **The chat** shows: messages; a short list of results with a tick or a cross; "from Accounts and Sales" when another helper handed something over, which opens that
  message; "Routine made: Friday review"; file cards (slides, sheet, video, picture) with a first-page picture, open and download; a small thumbs-up a person can give, which teaches
  (part N's `learn`). Voice typing where the browser has it.
- **Questions.** Tool `ask_person {question, options:[2..4 {label, hint?}], many?, other?}`: a small box in the chat with buttons. One press answers and the helper goes on. It also shows
  on Home. It is never an approval: approvals keep their own card and their own route.
- **Trail** (from part X) sits at the top of a chat while a job runs: who has it now, and each step.
- New helper: say what you need in a sentence; it proposes name, job, what it may use, and routines; you press yes. Ready-made ones: Chief of staff, Inbox, Sales,
  Accounts, Marketing, Operations, Buying. Each is a small text file with a job, tools it may use and routines switched off.
- **Home** is one list of what needs you, from every part (mail, questions, approvals, tasks, drafts ready): preview beside it, `j` `k` `enter` `e` done, undo. Then the figures and
  what stands out. Never an empty screen when there are figures.
- Split view: open a second thing beside the first (`shift+enter`), on wide screens.
- The bar for looks: put a screenshot next to the best native apps and it does not look like a web form. Real depth, one light, sharp type, nothing cramped, no box round everything.

As built: private threads (`shared.py`). `SEEN_BY` says for every tool if the company sees what it leaves behind; a test goes through all tools and fails when one is missing. With sign-in on, a tool of the
company called in somebody's private thread does nothing yet: `questions.py` keeps the call and shows that person all of it, on Home and in the thread. Their press does exactly that call, once, and needs their hand on the page like Send. A
private file may go with it. A job asked for in a private thread is the company's, but others do not learn which thread. Home: a part of the list that breaks is left out and named, the rest stands.

## Part M: mail (`mail.py`, `mail_store.py`, `mail_routes.py` prefix `/crew/mail`, `ui/co-mail.js`, `ui/co-mail.css`)

- Connect: IMAP and SMTP with an app password (Gmail, Outlook where allowed, any host), or drop `.eml` and `.mbox`. The password goes to OpenVault. Certificates are checked; only the
  hosts the person typed. OAuth for Google and Microsoft needs their own app registration: say so on the page, do not fake it.
- Read: folders, threads, search over subject, people and words. HTML mail is shown as cleaned text plus safe layout, no outside picture or link target loads until pressed.
- Sort by rule first: needs a reply, waiting for them, for information, newsletters. The person can move a sender, and it stays moved. A model judges only what the rules leave.
- **Reply drafts ready before you open it:** for "needs a reply", a draft from the thread, the customer record and the figures, marked with what it used. It says what it does not know instead of guessing.
- Buttons: Send, Change it, Not now. Several at once: a list of the exact messages, one press for the ones ticked. Send later is a send the person has pressed, with a time and an undo until then.
- A mail makes or finds a customer, a deal, a task; the customer's page shows its mail. Attachments go to Set up or Docs with one press.
- After sending: it is in Sent (read back), or it says it failed and why. Never sent twice: the message id is fixed before the first try.
- Tools for helpers: `mail_find`, `mail_read`, `mail_draft` (with files). No send tool.

As built (part M). Also `mail_wire.py` (the two servers), `mail_read.py` (one mail to words, files and a safe page), `mail_draft.py` (sorting, drafts, the figure check).
- **A send needs three things:** a request this page made in the person's browser for the company it was drawn for (`mail_routes.hand`), a key given out when the exact mail was shown to that
  person, and the seal of that mail, worked out again at the press. A key works once. `POST /send {items: [{key, seal}], at?}`.
- **A send moves one way:** waiting, sending, then sent, failed or unknown. "Handed over" is on the disk before the first byte that could lead to a sent mail. Cut off before it: "not sent". After it: "not known, look in
  Sent", held until the person looks or says it was not sent. One bad address means nobody gets it. A chosen time that passed by more than an hour while Netie was off is held, not caught up.
- **A company's own mail server on its LAN** is refused by the form, like every inside address. Whoever runs the computer can name it in `CREW_MAIL_LAN_HOSTS`; this machine itself and link-local addresses stay refused. `CREW_MAIL_CA` adds
  a certificate file. The certificate is always checked. Ports 993, 143 with STARTTLS, 465, 587 with STARTTLS.
- A reply goes to the address that wrote, not to a Reply-To, which is only named in a note. A helper can address a new mail only to somebody on record. A first-time writer in a known conversation is pointed out.
- The figure check looks for each figure, date, time, number word, code, address and link of a draft in the thread, the record and the figures. It does not know what a figure is about: a right number in a wrong sentence passes, so the person reads it.
- A mailbox is read up to its newest 5,000 mails for each folder, INBOX and Sent by themselves, others when opened. "Done" is Netie's own mark; only read and unread go back to the mailbox.
- **Payment fraud (`mail_warn.py`, rules only):** a changed bank account, a hurried payment, gift cards, a look-alike or unusual sender, answers that go elsewhere, a sender check that failed. The sender check is read only from the
  topmost line the person's own mail server wrote. A warned mail has "Check first" in the list and "call them on a number you already have" on top, with the number on record. Nothing waits under it, no helper answers it, and it is never
  sent together with others. "I called, it is real" is a person's press and covers only the mails they saw.
  Measured on invented mails, English, Malay and Chinese, not seen when the rules were written: 1 wrong warning in 64 normal mails, 4 of 26 frauds missed. Not measured on a real mailbox. `python -m bench.mail_warn.score heldout2`.
- **Decisions (`mail_decide.py`):** a date, a price, a discount or a yes gets up to three choices for each question, and the draft has a gap there until one is pressed. Only what the company wrote down answers for the person. A draft from the model or a helper that
  agrees or promises is sent back.
- **Helpers' hands** are refused in any window whose title or address bar is this app's, before a card and again in the bridge. A click at a position has no window, so sending, choosing and "it is real" refuse a press while a helper's hands move and
  for 10 seconds after. What stays open: a program outside Crew that clicks, or a script a helper typed that clicks later. The browser cannot tell those from a person.
- **New addresses.** An address is known when a person wrote it or put it on record, when somebody here has written to it, or when it is in the thread. One that only a helper saved (`company.helper_set`) is shown as "New address" on the draft, with who and when, never goes
  together with others, and does not quiet a payment warning.
- **One change at a time.** An edit, a choice, a file and a press on the same draft each run in one change of the store. An edit names the version it started from; the second of two, and any after the press, gets 409 and changes nothing.
- **Whose mailbox.** An owner, or the person who connected it, may disconnect it or change its servers and password. Before the password is typed the page says who will read the mailbox.
- **The one search** has every thread (`Mail.findable`), for whoever may open the Mail page (`mail.may_find`): not for a viewer. "Keep in Docs" puts an attachment with the company's files.
- A campaign's draft comes in through `mail.draft_for_job`, with the message the person agreed as one more source. No tool reaches that.
- Routes `/crew/mail`: `/state`, `/threads`, `/threads/{id}` with `/seen /done /move /customer /draft /checked`, `/drafts`, `/drafts/{id}` with `/choose /rewrite /file /made /away /back /eml`, `/send`, `/sends/{id}` with `/undo /look /not-sent`, `/accounts`, `/sync`,
  `/files`, `/messages/{id}` with `/view /link/{n} /file/{n} /file/{n}/keep /whole`.
- See it: `python -m tests.crew_mail_fake --port 18797`. Prove it: `python -m tests.crew_mail_rules` takes each rule out and shows that its test fails.

## Part D: docs, rooms and files (`docs_store.py`, `docs_routes.py` prefix `/crew/docs`, `ui/co-docs.js`, `ui/co-docs.css`)

- Docs: write, headings, lists, tables, checkboxes, links to a customer, deal, task, file or figure with `@`. Saved as Markdown, versions with restore, two people editing never lose words
  (merge by block, and show both where they clash). A figure in a doc is live, with its date. Export Word, PDF, Markdown.
- A helper writes in a doc as a suggestion the person accepts, change by change.
- Snippets: saved text with blanks, used by `;name` in docs, mail and messages. Files: everything made or added, in one place, with search and where it came from.
- Find: one search over docs, mail, messages, files and records, words in Malay, Chinese and English, with the place it was found. Standard library SQLite FTS5.
- Forms: a page with questions whose answers become rows (customers, tasks or a table). Shared by a link on the company's own network only.

As built (part D). `docs_text.py` is the text (blocks, Markdown, the merge), `docs_store.py` docs, versions, suggestions, snippets and the four tools, `find_index.py` the
search, `docs_find.py` what it reads from the record, files and chats, `docs_files.py`, `docs_forms.py`, `docs_word.py`, `docs_routes.py`; pages `co-docs.js` and `co-docs-edit.js`.
- A save sends what the page started from and what it has now. The server makes one doc of it: by line, then by word. Same words changed twice: both stay, marked, until a person chooses.
- Make anything findable: `find_index.add(kind, id, title, text, where, who_may_see, go="docs/12")`. `who_may_see` None is everybody, a list is those people, an empty list nobody. `remove(kind, id)`.
- `;name` in any other field: `Co.docs.snippets(textarea)`. The search in a page: `await Co.docs.search(words)`. Docs that link to a customer: `await Co.docs.about("accounts", "A-1")`.
- The page behind a form's link is `/form/<link>`: no script, no session, refused for any address (also a forwarded one) outside private networks and the tailnet. Its answers wait for the owner.
- PDF is the browser's own print window: nothing in the image makes a good one. A figure in a doc is a month, a week or a single number; a figure that is a list of rows is not offered.
- See it alone: `python -m tests.crew_docs_dev --port 18794`.

## Part V: the vault (OpenVault repo and Crew `vault_client.py`, `vault_routes.py` prefix `/crew/vault`, `ui/co-vault.js`)

- One page, "Vault": add a key or a sign-in by choosing the service, paste once, it is tested, then only the last 4 show. Which helper may use it, for which site, until when; used when and by whom;
  replace; take away. A person types it into the page, never into a chat. If a secret is pasted in a chat, it is masked before it is stored or sent to a model, and the person is told to put it in the vault.
- Crew talks to OpenVault on this machine only. OpenVault gives: list (no values), add, test, grants for each helper, use-once release to a named consumer, log. Build on the API that is there (`/api/keys`,
  `/api/secrets`, `vault/app_grants.py`); add only what is missing. Its `AGENTS.md` rules hold: one vault, no public bind, reveal gate, full tier order.
- Model calls keep to FreeRoute. A company's own AI key is a key in OpenVault, spent by OpenVault. The sign-in branch (`claude/crew-signin-joined`, #575) is finished here without its own key store.
- Cards: OpenVault may hold one; Crew never pays with it and offers no way to.

## Part X: one job from figures to email, and where it is now (`trail.py`, `trail_routes.py` prefix `/crew/trail`, `video.py`, `ui/co-trail.js`)

- A **trail** is the true state of a job: steps with who has it, state (waiting, working, checking, done, failed, needs you), when, what came out (file, figure, message), and which engine really
  did it (DMS, deck-engine, video, mail draft). It is written by the code that did the step, never by a model. `GET /crew/trail/{id}`, `GET /crew/trail?open=1`, and the event stream says when to read again.
- **Video** from slides: deck-engine's pictures of each slide, timed by how much there is to read, gentle movement, captions in the picture, optional own sound file, H.264 MP4 with ffmpeg, 16:9, 9:16 and 1:1. Every figure is
  the one on the slide. No made-up voice, face, customer or quote. Read back: length, size, first and last picture not blank.
- The chain `campaign`: figures -> message (person says yes to the claim) -> slides -> video -> email draft with both attached -> person sends. Each step can be tried again alone. A stop keeps what is done.
- Tools: `start_campaign`, `make_video`, `where_is` (reads trails, so "has it reached the slides?" is answered from the record).

As built (part X). Files: `trail.py`, `trail_routes.py`, `campaign.py`, `video.py`, `ui/co-trail.js`, `ui/co-trail.css`. Trails lie in `trail.db` beside the company's files.
- **A trail** is written by the code around the work: `with trail.job(...)`, `with trail.step(key)`. A step that raises is `failed` with its reason. A running step leaves a sign of life every
  4 seconds; without one for 20 seconds it is `unknown`. `reached_at` is set when the engine has answered, so "did it reach deck-engine" is a fact. A job of several helpers has no second record: its trail is read from the team room.
- `GET /crew/trail?open=&room=&kind=&limit=`, `GET /crew/trail/{id}`, `GET /crew/trail/room/{chat}` -> `{trail, more}`, `GET /crew/trail/events` (event `trail {id, state}`, also on the chat's own stream),
  `POST /crew/trail/campaign {offer, account_id, shape, sound_id, room}`, `POST /crew/trail/video {file_id, shape, sound_id, room}`, `POST /crew/trail/{id}/answer {claim}|{words}`, `/again {step}`, `/stop`, `/sent`.
- `Co.trail(id)` or `Co.trail("room:" + chat)` gives the strip; it hides itself when there is no job. `Co.fileCard(file)` is the card. A file has `picture`; `GET /crew/outputs/files/{id}/picture?n=` draws slide n, `?show=1` plays a video in the page.
- **The message** is worked out by code: sales against a year or a month before, best month, what sells most, work finished. Only good news, never a customer's name, a debt, a margin or stock. Own words are taken when their figure is one of
  these and they point the same way. The question names every slide a yes will show. A yes holds only while the figure stays the same.
- **The video** is not the slide pictures in a row: the deck's own blocks are sent to deck-engine again on pages made for the shape, so words are large enough on a phone. Every figure on those pages is compared with the deck first. 60 words at most
  for each picture, 90 seconds at most in all; what is left out is said. Drawn with Pillow (in the image already) as bytes, so the image only needs `ffmpeg`. Two processes, about 650 MB at the most.
- **The mail** may carry 18 MB of files (`CREW_MAIL_MB`). A bigger video gets a smaller copy, or is left out, and both the trail and the mail say so. The draft is a mail file, and also a draft on the Mail page when part M is there.
- See it: `python -m tests.crew_trail_dev --port 18797 --deck http://127.0.0.1:8790`, or `--run` for the whole chain with times.
- Not in it: a voice, music of ours, other languages than the deck's, and posting anywhere.

## Fixed after an independent look

- **Forms by link:** the form's page says `Referrer-Policy: same-origin`, so a browser names where it comes from. `Origin: null` is refused everywhere.
- **Sign-in turned off:** a private thread belongs to the person who wrote it, so it is not listed, found or opened then. Care says how many wait and how to open them again.
- **Secrets:** covered in the request (`vault_routes.Covered`), once more in the stores (`secret_mask.kept`), in the search index, the chat and Activity, and in every call to a model (`secret_mask.covered_calls`).
  A file a person adds stays as it is; only its words are covered, and the person is told once, when adding it. In a mail a person writes, nothing is covered, but a model reads it covered. On 416 ordinary business lines written after the
  rules (English, Malay, Chinese) 6 were covered wrongly, all among 63 lines made to come close ("Token no: A-1089B"). A rule for those was added, so the set no longer measures anything new.
- **A full disk:** a change is refused before it begins when less than 2 MB is left (`care_faults`), with one sentence (507). Reading goes on. If the disk fills up in the middle, the change is undone as a whole.
- See the tests: `tests/test_crew_round_four_fixes.py`, with the whole app (`tests/crew_whole.py`) and a real browser.

## Next, after these join: part C

Calendar (own, and `.ics` in and out), booking page, own tables ("databases"), automations on events, canvas. Not shown until built.

## Who edits what

B owns every existing file in `ui/`. The others add only their own files, plus one line each for B: page name, icon, route. M alone edits `inbox.py`. V alone edits `keys.py`,
`openvault.py`, `connections.py` and the sign-in branch. X alone edits `outputs*.py`. Nobody edits `server.py`, `company_app.py`, `policy.py`, `bots.py`: write what you need under "For the joiner" in your report.
Until V has pushed `vault_client.py`, use this seam and a fake in tests: `put(service, label, fields) -> ref`, `use(ref, consumer) -> context manager giving fields`, `describe(ref)`, `remove(ref)`.

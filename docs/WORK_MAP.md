# Work map

With a person's agreement, the work map learns the shape of their work over up to
31 days: which apps, which files, which steps, how often. It shows that to them and
proposes jobs a helper could take over, one at a time. It never judges the person.

Code: `CortexOS/crew/work_map.py` (rules and logic), `work_map_routes.py` (HTTP).
Tests: `tests/test_crew/test_work_map.py`.

**Never load an employer's or a client's confidential files, folder lists or window
history without that company's written agreement.** The person's own yes is not enough
for data that belongs to a company. File names alone can be confidential.

## What is recorded

Netie has no recorder. The person runs two things themselves and hands over the result.

| From | Kept | Thrown away before anything is stored |
|---|---|---|
| ActivityWatch window watcher | app, minutes, time, and a file name if the title holds one | the rest of the title |
| ActivityWatch browser add-on | web host (`portal.example`), minutes, time | page title, the full address |
| ActivityWatch away watcher | nothing | used once to see where a sitting ends |
| `scripts/work_map_files.ps1` | path, size, last changed, for folders named in the consent | everything else; files are never opened |

Never recorded: passwords, keystrokes, message text, screenshots, file contents.

Dropped whole, before storage:

- apps, titles, paths and addresses that hold a word on the person's own list. Words of
  up to 3 letters must stand alone, so `hr` does not hide `Chrome`;
- password managers and password words;
- banking and health words. This is wide on purpose: `bank reconciliation.xlsx` is
  dropped too;
- personal chat (WhatsApp, Telegram, WeChat, Messenger, Signal, LINE and others);
- private browser windows, and browser windows that overlap a private or excluded tab;
- anything outside the agreed dates or folders, and anything from a paused period.

Work chat and mail (Outlook, Teams, Slack, WeLink and others) and all browser windows
keep the app and minutes only.

What the person can do: see every stored row, pause, add words (this also removes
matching rows already stored), share, and delete. Delete overwrites the data in the
database and rebuilds the file. It cannot reach backups, the export files the person
made, or old blocks on the disk.

Sharing is off by default. When it is on, others see the map and the jobs. The single
rows stay with the person.

## Run it on Windows in 5 steps

1. Fill in the consent form below together, then create the record:
   `POST /crew/work-map/people` with `name`, `seen_by`, `purpose`, `start`, `end`,
   `folders`, `excluded`, and `agreed: true`.
2. Install ActivityWatch from https://activitywatch.net/ and, if wanted, its browser
   add-on. Work as normal.
3. On or before the last day, open `http://localhost:5600/#/buckets` and choose
   "Export all buckets as JSON". Use all buckets: a window export alone has no away
   times, so breaks would count as work.
4. List the work folders, then read the list before using it:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\work_map_files.ps1 -Folders "C:\Work\Reports","C:\Work\Stock"
   ```

5. Import both, then look at the map and the jobs:

   ```powershell
   $p = "http://127.0.0.1:8020/crew/work-map/people/PERSON_ID"
   Invoke-RestMethod -Method Post "$p/import?kind=activitywatch" -InFile .\aw-buckets-export.json
   Invoke-RestMethod -Method Post "$p/import?kind=files" -InFile "$HOME\Documents\work-map-files.json"
   Invoke-RestMethod "$p/jobs" | ConvertTo-Json -Depth 6
   ```

An import after the last day is refused. Importing once a week is safest; rows that are
already there are not added twice. When done, delete the export files as well.

## How a job is found

1. A break of more than 10 minutes ends a sitting.
2. File names become patterns: `Weekly Report W45 v2.pptx` is `weekly report *.pptx`.
3. A job starts from a file pattern seen on 3 or more days. Files and sites that keep
   coming with it are added when that would be very unlikely by chance, then the step
   right before or after ("then mail it") by the same test.
4. The rhythm (daily, weekly, month end) is a guess from the dates. Thirty days hold one
   month end, so a monthly job is found only if it takes 3 or more days there, and the
   answer says how many month ends were seen.

Known limits:

- A job done once or twice in the period is not proposed. `too_thin` lists such files.
- A job with no file at all (only web forms) is not proposed.
- File names in browser tabs (Google Sheets, Excel on the web) are not read, because a
  private tab does not always say that it is one.
- Chrome on Windows does not mark a private window in the title. Without the browser
  add-on allowed in private windows, such time shows as "Chrome" and minutes, no more.
- A chat app that is not on the lists could leak a file name from its title. Add it to
  the person's list.
- `viewer=other` is the calling page's word. Crew has no sign-in, so keep it on
  127.0.0.1. Anyone who can use the computer account can read the database file.
- Handing over returns a draft helper. It creates nothing. Routines know weekdays only,
  so a month-end job runs Monday to Friday and its instruction says when to stop.

## Consent form

> **Agreement to make a map of my work**
>
> My name: ______________________  Company: ______________________
>
> **What it is for:** ____________________________________________
> (example: to find repeated jobs that an AI helper could do for me)
>
> **From** ____________ **to** ____________ (31 days at most)
>
> **What is kept:** the apps I use and for how long, names of files I work on, names of
> web sites (not the pages), and a list of files in these folders only:
>
> 1. ____________________  2. ____________________  3. ____________________
>
> **What is never kept:** passwords, what I type, messages, pictures of my screen, what is
> inside my files, private browser windows, banking and health.
>
> **Also leave out these apps and words:** _______________________________
>
> **Who else can see it:** ____________________ (write "nobody" if no one)
> They see the map and the job list only if I switch sharing on.
>
> I understand that:
>
> - I can say no. Saying no, or stopping, has no bad effect on my job or pay.
> - I can see everything that is kept, pause it, or have it all deleted, at any time.
> - It is not used to score me, rank me, compare me with others, or judge my work.
> - No job is handed to a helper until I have seen the draft and said yes.
>
> Agreed (signature): __________________  Date: ____________
>
> For company data, the company also agrees in writing:
>
> Name and role: __________________  Signature: __________________  Date: ____________

## Law: check before you start

This is a note, not legal advice. Ask a lawyer or the company's data protection
officer. The pages below were opened on 2026-12-22.

- **Malaysia, Personal Data Protection Act 2010 (Act 709).** The regulator's summary lists
  seven principles, among them consent, notice, limits on disclosure, security, not
  keeping data longer than needed, and the person's right to see and correct it. The Act
  was amended in 2024, so read the current text.
  - https://www.pdp.gov.my/en/akta/pdp-act-2010-en/
  - https://www.pdp.gov.my/ppdpv1/en/principles-of-personal-data-protection/
- **Singapore, Personal Data Protection Act 2012.** The regulator's guidelines have a chapter
  on employment (section 6). In short: an employer may not need consent for what is
  reasonable to manage the employment, but must still tell staff the purpose, and needs
  consent for purposes outside it. This tool always asks for consent.
  - https://www.pdpc.gov.sg/-/media/files/pdpc/pdf-files/advisory-guidelines/ag-on-selected-topics/advisory-guidelines-on-the-pdpa-for-selected-topics-(revised-may-2024).pdf
- **Employment rules.** Check the contract, the staff handbook and the labour rules too.
  - Singapore, Ministry of Manpower: https://www.mom.gov.sg/employment-practices
  - Malaysia, Employment Act 1955: ask the Labour Department (JTKSM). Its site could not be
    opened when this was written, so no link is given.

## Where the import format comes from

ActivityWatch is open source (Mozilla Public License 2.0) and keeps its data on the
person's own computer. Netie reads its export file and ships none of its code.

- Buckets, events and the `currentwindow`, `afkstatus` and `web.tab.current` fields:
  https://docs.activitywatch.net/en/latest/buckets-and-events.html
- How to export: https://docs.activitywatch.net/en/latest/features/exporting-data.html
- The `{"buckets": {id: {..., "events": [...]}}}` shape:
  https://docs.activitywatch.net/en/latest/api/rest.html and
  https://raw.githubusercontent.com/ActivityWatch/aw-server/master/aw_server/api.py
- Licence: https://raw.githubusercontent.com/ActivityWatch/activitywatch/master/LICENSE.txt

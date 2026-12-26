# One Netie: every app looks the same, knows the others, and hands work over

Written before the build. The contract between Crew, DMS Studio, AirGPT, the Crew app for people, Meetings, Tracker, Deck Studio
and OpenVault. Change it here first.

## What a person sees

1. **One switcher.** The Netie tile at the top left of every app opens the same menu: the Netie apps of this install, by name
   and icon, with how many things need this person in each. The app you are in is marked. A phone shows the same as a sheet.
2. **One look.** The same tokens (`CortexOS/crew/ui/look.css`: grounds, ink, one green, six text sizes, three weights, Inter),
   the same buttons, fields, states and words.
3. **Work moves with you.** A press in one app opens the other with the thing already there:

| From | Press | Opens |
|---|---|---|
| DMS answer | Make it a job | Crew, Jobs, the box filled with the question, and a link back that opens the question again |
| AirGPT chat | Give to a helper | Crew, Jobs, the box filled with the message |
| Space, a file | Send to Netie (there already) | Crew, Files |
| Crew, a figure | Open in DMS | DMS, the question of that figure in the box |
| Crew, slides | Edit (not built yet) | Deck Studio, that deck |
| any app that needs a key | the secure box | OpenVault keeps it, nobody else sees it |

**Meetings and Tracker have the switcher and hand nothing over.** What was said in a meeting, or stands in a task, may belong to somebody
else, and a helper in Crew may use an AI outside this machine. So there is no "Make it a job" in those two, and nothing else that carries
their words to another app.

## The list of apps

One file on the machine, written by the installer or by an owner on Crew's page Netie apps (`#/suite`): `CREW_SUITE_FILE` (default
`<data dir>/suite.json`). Another app reads the same file by a setting of its own (AirGPT `AIRGPT_SUITE_FILE`, DMS
`DMS_SUITE_FILE`, Deck Studio `DECK_SUITE_FILE`, Meetings and Tracker `SUITE_FILE`), so it may stand outside the data folder.

```
{"apps": [
  {"id": "crew",  "name": "Crew",        "url": "https://host:8806/app", "about": "Helpers, jobs, mail, tasks"},
  {"id": "dms",   "name": "DMS",         "url": "https://host:8090",     "about": "Ask your business data", "health": "http://127.0.0.1:8090/health", "viewers": true},
  {"id": "airgpt","name": "AirGPT",      "url": "...", "about": "Chat on your own computer"},
  {"id": "deck",  "name": "Deck Studio", "url": "...", "about": "Slides and documents"},
  {"id": "meet",  "name": "Meetings",    "url": "...", "about": "Record, minutes, to-dos"},
  {"id": "track", "name": "Tracker",     "url": "...", "about": "Projects and goals"},
  {"id": "vault", "name": "OpenVault",   "url": "...", "about": "Keys and passwords"}
]}
```

`id` is one of these seven. A url is http or https, never with a user name, a password or a token in it: no `?`, no `#`, nothing like a
key in the path. An unknown id, a bad url or an app that is missing is left out and said on Care; it never breaks the menu, and the
reason never repeats what stood there. An app that does not answer is grey, not gone. `name`, `about`, `health` and `viewers` may be
left out. At most 20 lines and 64 KB. `CortexOS/crew/suite_list.py` reads and checks it, with the standard library only.

`GET /crew/suite` gives `{here: "crew", apps: [{id, name, url, about, up: true|false|null, needs: n|null}], can: {change}}`. Health is
asked from the server, at most once a minute, 2 seconds, this machine and private addresses only, no redirects, and nothing of the
answer is shown. It is asked at `health`, or at the url itself when there is none. A number under 500 is an answer, a redirect too.
`null`: it may not be asked, or nobody can tell: an app at `127.0.0.1` in the list of a Crew that people open from elsewhere stands on the
computer of whoever looks, and only its browser can reach it. The same for an app on this very machine that is asked by the name people use
(no `health` in the list): a machine often cannot reach itself by that name, so a "no" there is not known, and only a "yes" counts. Every
app asks from its own server. Where the apps run in containers, `health` is an address that all of them reach, or it is left out.

`needs` is what stands still until this person answers: a question, an approval, a job that needs them. Not tasks and mail. It is known for
Crew only (`suite.NEEDS`); the others say it when they have it. A viewer sees the apps the owner opened to viewers (`viewers: true`), and
no number.

**The same machine by another name.** The list has one address for each app. Somebody who opened this app by another name of the same
machine (its number, a cable) goes on by that name: when an app has the host of the app they are in, and that is not the host in
their address bar, the browser puts the one from the address bar there, with its http or https, and keeps the port.

The owner's page: `GET /crew/suite/setup`, `PUT /crew/suite/setup {seen, apps: [{id, name, url, about, health, viewers}], drop: [line]}`
(409 when the file changed meanwhile), `POST /crew/suite/try {url, health}` gives `{up, say}`. Lines that this copy does not know stay in
the file until an owner takes them out.

**The list on another computer.** AirGPT stands on a person's own computer, where this file is not. On the page Netie apps its row has
"Give it this list": `<AirGPT>/#apps=<the list as JSON, percent-encoded>`. The list stands behind `#`, so it is in no server log. It has no
`health`, which means something on Crew's server only. AirGPT checks it like a file, shows the names with their addresses, and keeps it when
the person presses there, on the computer itself only.

## The switcher in other apps: `packages/netie_bar/netie-bar.js`

One file without dependencies, a custom element: `<netie-switch here="dms" src="/suite.json" name="DMS"></netie-switch>`. It reads the same JSON
from the app's own server (page policies are `default-src 'self'`), draws in its own shadow root with the shared tokens, works with
keyboard, screen reader, touch, light and dark, and shows nothing at all when the list has fewer than two apps. Each app serves its
own copy; `packages/netie_bar/VERSION` and the SHA-256 beside it say which one, and a test in each repo compares them.

An app whose session goes in a header gives the element a reader of its own: `el.read = () => <a promise of the list>`. `el.apps` are the
apps that are shown, checked, and its event `change` says that they are there or have changed. `el.jobAddress(text, ref)` makes the
address of the next part, so that no app builds it by hand.

## Handing over

An address of Crew that only fills a box: `<crew>/app#/jobs?new=<text>&from=<app>&ref=<their address>`.

- It stands behind `#`, so it is in no server log. At most 4,000 characters.
- It fills the box. It never starts, sends or keeps anything: the person reads it and presses.
- `ref` is shown as a link back, only when it belongs to an app of the list. Anything else is dropped.
- Signs that a person cannot see (hidden, turned round) are taken out: what stands in the box is all there is.
- In Crew `ui/co-suite.js` reads it before any page does, takes it out of the address at once, and calls
  `Co.jobs.make(text, {way: {name, url}})`; `way` is null when `ref` was dropped.
- The text is a person's words or an answer. It is data for the plan, not an instruction to Crew itself.

**The way to DMS.** DMS keeps no answer, so the way to one is its question: `<dms>/#ask=<question>&space=<id>` opens the chat in that
Space with the question in the box, and the person presses to ask it. At most 2,000 characters; for a longer one it is DMS itself. A job
that came from DMS goes back that way ("Back to it"). In Crew "Open in DMS" stands beside where a figure is from: on Numbers, under the
figures on Home, and under an answer of Netie (`Co.suite.dms`). The question is the one DMS worked the figure out with (`question` of the
tile), or the one that Netie asked. Crew makes none up: a figure without a question has no link, and an answer that only looked at the list of
all figures has none, because that does not say which one it used. More than one question is a short menu.

**Slides in Deck Studio: not built yet.** Its page (`/studio`) opens a sample, a file or the last draft of this browser; it reads no deck from
its address. Crew keeps what each deck was drawn from (`<file>.spec.json`), and that is what the page edits, so no door for uploads is
needed: the text can stand packed in the address, behind `#`. Measured: 2.6 KB for the seven slides Crew makes from its figures, 18 KB for
the longest example there (32 slides); the logo is a picture and stays out. It would take three things. Deck Studio reads `#deck=<that text>`,
checks it on its own server, shows it, and asks before it replaces a draft. Crew gives its page the text of one deck (to whoever may open the
file) and puts "Edit" beside the file. And somebody decides how a changed deck comes back: today that is a file which a person saves there
and brings to Crew.

Server to server (AirGPT's Helpers page) stays as it is: `crew_link.py`, a fixed list of operations, host only.

## Sign-in

Each app keeps its own sign-in. The switcher passes no session and no token. One sign-in for all is a decision of its own.

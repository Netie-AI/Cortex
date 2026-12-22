# Start here

Netie is one program that a small company runs for itself. This guide is for the engineer who installs it
and looks after it. You do not need to have seen it before.

| Part | What it does | Usual address | Needed |
|---|---|---|---|
| Crew | The app people open: customers, deals, tasks, figures, helpers, this Care page | `http://127.0.0.1:8021/app` | always |
| An AI model | Answers for the helpers. The company's own key, or a model service on the computer | set in Crew | for helpers |
| DMS | Holds the loaded business data and answers questions about it | `CREW_DMS_URL` | for figures |
| Deck engine | Makes the slides | `CREW_DECK_URL` | for slides |
| Cortex | Checks and records what helpers may do on the desktop | `http://127.0.0.1:8010` | for desktop control |
| Pointer | The Windows program that does the clicks | `http://127.0.0.1:18010` | for desktop control |

Rules to know before you touch anything:

1. One company, one copy of Crew, one data folder. See the topic one-copy.
2. Crew listens on `127.0.0.1`. Do not give it a public address.
3. Everything a company has in Crew is in one folder, `CREW_DATA_DIR`. Back it up before every change.
4. Nothing is sent, paid or deleted for the company unless a person pressed yes.

When something is wrong, go to the topic fault.

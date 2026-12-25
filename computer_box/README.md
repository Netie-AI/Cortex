# A computer for a helper

A small screen, Chromium, Python and a folder, behind a small HTTP server that Crew talks to. A helper works on it, a person
watches and can take over, and nothing is sent, bought or deleted without a yes.

```
./run.sh up       build and start; prints the two settings Crew needs
./run.sh prove    asks each computer from the inside for addresses it must not reach
./run.sh state | update | down | remove
```

Settings stand at the top of `run.sh`. The usual three:

| Where | Line |
|---|---|
| Crew runs in Docker on the same server (Unraid) | `NET=<Crew's Docker network> ./run.sh up` (no port is opened) |
| Same house or VPN | `BIND=house ./run.sh up` or `BIND=100.x.y.z ./run.sh up` |
| A rented server on the internet | `PUBLIC=1 ./run.sh up` (TLS; Crew knows it by the mark of its certificate) |

## Three containers, one image

| Container | Network | Holds | Limit |
|---|---|---|---|
| `NAME-1` | none | Chromium, Xvfb, `box.py` | 1.8 GB, 700 processes |
| `NAME-1-door` | the only one | `door.py` | 192 MB |
| `NAME-1-run` | none | `runner.py`, the helper's Python | 1 GB, 1 processor |

All run as user 10001, without capabilities, with `no-new-privileges` and a read-only root. The box and its door share a folder with
two sockets: requests of the browser go out through one, Crew comes in through the other.

**Why no firewall rules.** On Unraid and Ubuntu, rules written by hand vanish or change when Docker, the array or `ufw` starts again, and
an "internal" Docker network still reaches the server itself. A container with `--network none` reaches nothing on every Docker, and stays so.
So the door is the only wall that has to be right, it is 400 lines, and it stands outside the browser: a broken browser cannot open it.

**The door** (`door.py`) opens ports 80 and 443 of public addresses. It looks a name up, refuses it when one of its answers is private,
and connects to the very number it checked. So names that change their answer, redirects, numbers written in other ways and IPv4 inside
IPv6 gain nothing. `ALSO_SHUT` takes more addresses; `run.sh` adds the server's own.

## The gate

Every request of the whole browser stops in `browser.py` before it leaves, also those a page sends while it goes away.

- A plain read (GET, HEAD, OPTIONS) goes on. It is held when its address says logout, delete, unsubscribe, confirm, buy and the like, when it is a form
  that writes words into the address (a search is let through), when the button says so, or when it takes along what the helper typed.
- Everything else is held as it is. The person sees page, button, address and every field. The yes is bound to a hash of the request and
  lets that one go. A redirect that sends it on needs a yes of its own.
- Messages that only count visitors are dropped, and the page is told that they arrived.
- Live connections (WebSocket, WebRTC, WebTransport) are shut twice, in the page and at the door: nobody could check what goes over one.
- At every start `gate_check.py` tries 11 pages that send in all ways we know. If one gets through, the box keeps its browser shut and says so in `/state`.

**What the gate cannot know.** A website can do something on a plain read with a harmless address and a harmless button, against all custom. Then
nothing tells us. A page can also carry off what it already knows by reading an address of its own. Give a helper no page to work in where
that would hurt. Many pages load their content by POST; those need a yes too, so some work badly.

## Other things to know

- Refs come from the accessibility tree. A thing that is gone, renamed, greyed out or covered is not pressed; the helper is told why.
- Frames of other websites and shadow DOM work. Pages with more than 40,000 parts are shown as text without refs. Drawings on a canvas are not seen as text.
- Password, card and code boxes: only a person fills them. What was typed there is remembered in memory only, to cover it wherever it shows up later. A box
  that looks like none of these and is one is not known as secret.
- `{"do": "fill_secret", "ref", "site", "value"}` types a secret Crew already approved: the element (iframe or shadow root), its frame's
  live https host must equal `site` exactly, checked at fill time, after any redirect. It types only, never submits, and answers
  `{"did": "filled"}` or `{"did": "refused, because ..."}` - never a Refusal, so the value is never on an error path. The value joins the
  covered set at once and is dropped once typed.
- `POST /forget {"site": "..."}` clears that host's cookies and storage from this one profile, and nothing else.
- While a person has the computer, their own presses are sent at once, for 20 seconds after each press.
- A box must not run as root, and starts only with a token file of 32 letters or more.
- Chromium's own sandbox is on when the server allows user namespaces (`"sandbox": true` in `/state`). Some Ubuntu versions forbid them; then the container alone holds it.
- `/files` keeps at most 500 MB, a download 60 MB, a program runs 60 seconds.
- Build it again once a month (`./run.sh update`): the browser gets its repairs from Debian.

## Trying it without Docker

`CREW_BOX_TOKEN_FILE=... python3 box.py --here /some/folder` runs all parts in one process on 127.0.0.1. For trying only: the parts are not kept apart.

## Licences

Nothing is vendored. The image takes Chromium (BSD), Xvfb (MIT), Python (PSF), openpyxl (MIT), pypdf (BSD) and the Noto and Liberation fonts (OFL) from Debian.

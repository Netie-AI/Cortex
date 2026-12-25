# The Netie bar: one switcher in every app

The green tile at the top left opens the Netie apps of this install. The contract is `docs/SUITE.md` in this repo.
Look at it: `python -m http.server 8899 -d packages/netie_bar`, then open `http://127.0.0.1:8899/demo.html`.

1. Copy `netie-bar.js`, `netie-bar.js.sha256` and `VERSION` into the folder your app serves. Never edit the copy: change it here.
2. In the page, at the top left, before the name of the app:

       <script src="/netie-bar.js" defer></script>
       <netie-switch here="dms" src="/suite.json" name="DMS"><img src="/logo.svg" alt="DMS"></netie-switch>

   `here`: crew, dms, airgpt, deck, meet, track or vault. `name`: words beside the tile, may be left out. What is inside the
   element stands there while the list has fewer than two apps, so keep your own mark there. `look="light"` or `look="dark"` when
   your app has a look of its own, else it follows the system. Size: `netie-switch { --netie-switch-size: 24px; }`. On a phone:
   `netie-switch::part(name), netie-switch::part(arrow) { display: none; }` leaves the tile alone, as in Crew.
   A session that goes in a header, not in a cookie: leave `src` out, set `el.read = () => <a promise of the list>`, call `el.refresh()`.
3. Serve the list at `src`, from your own server (another one is refused): the shape is
   `{"apps": [{"id": "crew", "name": "Crew", "url": "https://host:8806/app", "about": "", "up": true, "needs": null}]}`.
   `up`: false is grey, null is not known. `needs`: how many things wait for this person, or null. A Python server copies
   `CortexOS/crew/suite_list.py` too (standard library only): `read(path)` checks the one `suite.json` of the machine, `Health()`
   asks once a minute who answers, `public(apps, up, here="dms")` is the answer. A file by hand leaves `health` out.
4. Add a test that the copy is the one that was taken. The second line of the file is for `suite_list.py`:

       want = (UI / "netie-bar.js.sha256").read_text().split()[0]
       assert hashlib.sha256((UI / "netie-bar.js").read_bytes()).hexdigest() == want

5. Give work to Crew: `location.assign(el.jobAddress(text, ref))`. It opens Crew's box with the text in it and a link back to `ref`;
   the person reads it and presses. `""`: there is no Crew in the list. The event `change` says when the list came or changed.

It works under `default-src 'self'`, by keyboard, touch and screen reader, and in Chinese (`lang="zh"` on the page). It passes on no session.

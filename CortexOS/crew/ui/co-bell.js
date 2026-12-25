"use strict";
/* What the parts of a page listen to comes down one line for each tab (crew/bells.py). A browser keeps six connections to one address,
   over all its tabs, for as long as it speaks plain http: with a stream for each part two tabs used them up, and the next read waited
   without end.

     Co.stream(url)   for a part what `new EventSource(url)` was: addEventListener, onopen, onerror, readyState, close.
                      A stream that the server refused has readyState 2, and .status says with what

   A line that broke is tried again, each time a little later, and a tab that nobody sees has none. After either, each part hears
   "open" with the word "again", and then "resync" once, and reads its state again, as it does when the server could not keep up. */
(() => {
  const PARTS = new Set(), MOST = 12, NAP = 1000, SILENT = 50000, doc = document;
  let line = null, id = "", on = new Map(), heard = 0, wait = 1000, timer = 0, soon = 0, idle = 0, cut = 0, asking = false, again = false, asleep = false, broke = false, hid = 0, nap = 0; const ends = new Map();

  class Part extends EventTarget {
    constructor(url) { super(); Object.assign(this, { url, readyState: 0, status: 0, onopen: null, onerror: null, stale: broke }); PARTS.add(this); tune(); }
    tell(name, data = "") { const e = new MessageEvent(name, { data }); this.dispatchEvent(e); if (name === "open") this.onopen?.(e); else if (name === "error") this.onerror?.(e); }
    /* stale: something may have happened while nobody told it */
    opened() { if (this.readyState) return; this.readyState = 1; const old = this.stale; this.stale = false; this.tell("open", old ? "again" : ""); if (old && this.readyState === 1) this.tell("resync", "{}"); }
    shut(status) { this.readyState = status ? 2 : 0; this.status = status; this.stale = true; if (status) PARTS.delete(this); this.tell("error"); }
    close() { this.readyState = 2; if (PARTS.delete(this)) tune(); }
  }
  const of = (url) => [...PARTS].filter((p) => p.url === url), want = () => [...new Set([...PARTS].map((p) => p.url))].slice(-MOST);
  /* The parts of a page come and go together, so what is wanted is looked at a moment later. */
  function tune() { soon ||= setTimeout(() => { soon = 0; if (!line) open(); else if (id) settle(); }, 20); }

  function open() {
    if (line || timer || !PARTS.size || doc.hidden) return;
    const urls = want(), mine = line = new EventSource("/crew/bells?" + urls.map((u) => "p=" + encodeURIComponent(u)).join("&")); id = ""; on = new Map(urls.map((u) => [u, 0])); heard = Date.now();
    mine.addEventListener("hello", (e) => { if (line !== mine) return; id = e.data; heard = Date.now(); wait = 1000; broke = false; clearTimeout(cut); cut = 0; doc.body.classList.remove("no-line"); tune(); });
    mine.addEventListener("beat", () => { heard = Date.now(); });
    mine.onmessage = (e) => {
      if (line !== mine) return; heard = Date.now(); const [url, name, data] = JSON.parse(e.data); if (data !== undefined) { for (const p of of(url)) p.tell(name, data); return; }
      if (name === 200) { if (on.has(url)) on.set(url, heard); for (const p of of(url)) p.opened(); return; }
      /* This one alone was refused, or it ended. What was refused is not asked for again, what ended is, a little later. */
      const n = heard - (on.get(url) || 0) < 30000 ? (ends.get(url) || 0) + 1 : 0; ends.set(url, n); on.delete(url); for (const p of of(url)) p.shut(name); if (!name) setTimeout(tune, Math.min(1000 * 2 ** n, 30000));
    };
    mine.onerror = () => { if (line === mine) lost(mine.readyState === 2); };
  }
  /* What the line carries becomes what is wanted. What nobody wants any more goes with the next change, or after a while. */
  async function settle(clean) {
    const urls = want(), more = urls.some((u) => !on.has(u)), less = on.size > urls.length || [...on.keys()].some((u) => !urls.includes(u)); for (const u of urls) if (on.get(u)) for (const p of of(u)) p.opened();
    if (!more && !(clean && less)) { if (less) idle ||= setTimeout(() => { idle = 0; if (id) settle(true); }, 4000); return; }
    if (!urls.length) { shut(); return; } if (doc.hidden) return; if (asking) { again = true; return; }
    asking = true; const mine = line, had = on; on = new Map(urls.map((u) => [u, had.get(u) || 0]));
    const ok = await fetch("/crew/bells/" + id, { method: "PUT", headers: { "content-type": "application/json" }, body: JSON.stringify({ p: urls }) }).then((r) => r.ok, () => false);
    asking = false; if (!ok && line === mine) lost(false); if (again) { again = false; tune(); }
  }
  function shut() { line?.close(); line = null; id = ""; }
  /* refused: the server answered, and not with a line. One read tells the app why, such as a session that ended. */
  function lost(refused) {
    shut(); broke = true; clearTimeout(timer); timer = setTimeout(now, wait); wait = Math.min(wait * 2, 30000); cut ||= setTimeout(() => doc.body.classList.add("no-line"), 2500); if (refused) fetch("/crew/bots/status").catch(() => {});
    for (const p of [...PARTS]) p.shut(0);
  }
  function now() { clearTimeout(timer); timer = 0; open(); }
  function sleep() { asleep = true; shut(); for (const p of PARTS) { p.readyState = 0; p.stale = true; } }
  doc.addEventListener("visibilitychange", () => {
    clearTimeout(nap); if (doc.hidden) { hid = Date.now(); nap = setTimeout(sleep, NAP); return; }
    if (!asleep && Date.now() - hid > NAP) sleep();   /* a phone stops the clock of a page that nobody sees */
    asleep = false; if (line) tune(); else now();
  });
  addEventListener("online", () => { if (!line) now(); }); setInterval(() => { if (line && !doc.hidden && Date.now() - heard > SILENT) lost(false); }, 10000);
  Co.stream = (url) => new Part(url);
})();

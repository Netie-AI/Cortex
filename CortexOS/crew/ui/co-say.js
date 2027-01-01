"use strict";
/* What every talk is made of. The helper chats, Netie's room, a private thread and the dock use the same parts, so a message,
   the box you write in and an approval are the same wherever you meet them. Everything goes in as text nodes.

     Co.rich(text, still)           a model's words as nodes. still: words that are coming in now, so nothing in them is looked up yet
     Co.say.write(el, text, still)  the same into el; only the paragraphs that changed are drawn again
     Co.say.Log                     the paper a talk stands on. It holds the place you read, whatever comes in above or below
     Co.say.Box                     the box you write in: a draft for each chat, files, "/", the microphone, and Stop where Send is
     Co.say.Next                    what you wrote while it works, until it is read: change it, move it, take it back
     Co.say.Live                    what is done now, in one line that does not flicker, and the time
     Co.say.steps(did, seconds)     the steps of a finished job as one line, "5 steps, 42 s"
     Co.say.foot(...)               the line under a message: the time and what can be done with it
     Co.approvalCard(a, then)       Allow, Always allow, No. It never looks like a question (Co.questionCard, co-bots.js) */
(() => {
  const { h, btn, api } = Co, enc = encodeURIComponent, doc = document, icon = Look.icon;
  Object.assign(Look.ICONS, { camera: "M4 8h3.500l1.500-2.500h6L16.500 8H20v11H4zM12 10.200a3.200 3.200 0 1 0 0 6.400 3.200 3.200 0 0 0 0-6.400", copy: "M9 9h10.500v10.500H9zM15 9V4.500H4.500V15H9", answer: "M10 7L4.500 12.500 10 18M4.500 12.500H14a5.500 5.500 0 0 1 5.500 5.500v1", play: "M8 5.500l10 6.500-10 6.500z", grip: "M9 6.500h.01M15 6.500h.01M9 12h.01M15 12h.01M9 17.500h.01M15 17.500h.01", halt: "M7.500 7.500h9v9h-9z", eyeoff: "M4 4l16 16M9.500 6.300A9 9 0 0 1 12 6c4 0 7 2.500 8.500 6-.5 1.200-1.200 2.300-2.100 3.200M6.500 8.300A11 11 0 0 0 3.500 12c1.500 3.500 4.500 6 8.500 6 1.300 0 2.500-.3 3.600-.7" });
  const coarse = () => matchMedia("(pointer: coarse)").matches, phone = () => innerWidth <= 760, viewer = () => Co.access?.role === "viewer";
  const tool = (name, label, run, more = {}) => h("button", { type: "button", class: "icon", title: label, "aria-label": label, onclick: run, ...more }, icon(name));
  const put = (el, text) => { if (el.textContent !== text) el.textContent = text; return el; };
  /* How long: seconds while it is short, because then they are what a person counts. */
  const took = (s) => s < 60 ? `${s} s` : s < 3600 ? `${Math.floor(s / 60)} min${s % 60 ? ` ${s % 60} s` : ""}` : `${Math.floor(s / 3600)} h ${Math.floor(s % 3600 / 60)} min`;
  const watch = (s) => `${s >= 3600 ? Math.floor(s / 3600) + ":" + String(Math.floor(s % 3600 / 60)).padStart(2, "0") : Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;

  /* ---- words: paragraphs, headings, lists, tables, quotes and code, built as nodes ---- */
  const LIST = /^(\s*)([-*\u2022]|\d{1,3}[.)])\s+/, ROW = /^\s*\|.*\|\s*$/, RULE = /^\s*\|[\s:|-]+\|\s*$/, HEAD = /^\s*#{1,6}\s+/, FENCE = /^\s*```/, QUOTE = /^\s*>\s?/, isNum = (v) => /^(?:[A-Z]{1,3}\s|RM|S?\$)?\s?-?[\d,]+(\.\d+)?%?$/.test(v) && /\d/.test(v);   /* INV-2257 is a name */
  function pieces(text, still) {
    const say = (t) => Co.linked(t.replace(/`([^`]+)`/g, "$1"), { still }), bold = (s) => (still && s.split("**").length % 2 === 0 ? s.replace(/\*\*([^*]*)$/, "$1") : s).split(/\*\*([^*]+)\*\*/g).map((p, i) => i % 2 ? h("b", {}, say(p)) : say(p));
    /* whole: how many lines are here to their end. While words come in the last one is not, and a row of a table that came and went with each cell would flicker. */
    const lines = String(text || "").replace(/\r/g, "").split("\n"), whole = lines.length - (still ? 1 : 0), out = [], add = (from, to, make) => out.push({ src: lines.slice(from, to).join("\n"), make });
    for (let i = 0; i < lines.length;) {
      const l = lines[i], at = i;
      if (!l.trim()) { i++; continue; }
      if (FENCE.test(l)) { while (++i < lines.length && !FENCE.test(lines[i])); const code = lines.slice(at + 1, i++).join("\n"); add(at, i, () => h("div", { class: "say-code" }, h("pre", { tabindex: "0" }, code), !still && tool("copy", "Copy", () => copy(code)))); continue; }
      if (i + 1 < whole && ROW.test(l) && RULE.test(lines[i + 1])) {
        const cells = (x) => x.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim()), head = cells(l), body = []; i += 2;
        while (i < whole && ROW.test(lines[i])) body.push(cells(lines[i++])); if (still && /^\s*\|/.test(lines[i] || "")) i++;
        const num = head.map((_, k) => body.length > 0 && body.some((r) => r[k]) && body.every((r) => !r[k] || isNum(r[k])));
        add(at, i, () => h("div", { class: "ms-table", tabindex: "0", role: "region", "aria-label": "Table" }, h("table", { class: "grid" }, h("thead", {}, h("tr", {}, head.map((c, k) => h("th", { class: num[k] ? "num" : null }, bold(c))))), h("tbody", {}, body.map((r) => h("tr", {}, head.map((_, k) => h("td", { class: num[k] ? "num" : null }, bold(r[k] || "")))))))));
        continue;
      }
      if (still && /^\s*\|/.test(l)) { i++; continue; }   /* the first lines of a table that is still coming */
      if (QUOTE.test(l)) { while (i < lines.length && QUOTE.test(lines[i])) i++; const inner = lines.slice(at, i).map((x) => x.replace(QUOTE, "")).join("\n"); add(at, i, () => h("blockquote", {}, pieces(inner, still).map((p) => p.make()))); continue; }
      if (HEAD.test(l)) { i++; add(at, i, () => h("h4", {}, bold(l.replace(HEAD, "")))); continue; }
      if (/^\s*([-*_])\1{2,}\s*$/.test(l)) { i++; add(at, i, () => h("hr")); continue; }
      const m = LIST.exec(l);
      if (m) { const base = m[1].length, items = []; while (i < lines.length && LIST.test(lines[i])) { const x = LIST.exec(lines[i]); items.push([Math.min(2, Math.max(0, Math.round((x[1].length - base) / 2))), lines[i++].slice(x[0].length)]); } const first = parseInt(m[2], 10); add(at, i, () => h(/\d/.test(m[2]) ? "ol" : "ul", { start: first > 1 ? first : null }, items.map(([deep, t]) => h("li", { "data-in": deep || null }, bold(t))))); continue; }
      while (i < lines.length && lines[i].trim() && !LIST.test(lines[i]) && !/^\s*\|/.test(lines[i]) && !HEAD.test(lines[i]) && !FENCE.test(lines[i]) && !QUOTE.test(lines[i])) i++;
      if (i === at) i++; const from = at, to = i; add(from, to, () => h("p", {}, lines.slice(from, to).flatMap((x, k) => [k > 0 && h("br"), bold(x)])));
    }
    return out;
  }
  const rich = (text, still = false) => pieces(text, still).map((p) => p.make());
  /* Words that come in bit by bit: what stands stays as it is, and only the last paragraph is made anew. */
  function write(el, text, still = false) {
    const now = pieces(text, still), had = el.pieces || [], kids = [...el.children]; let same = 0; while (same < now.length && same < had.length && had[same] === now[same].src + still) same++;
    for (const k of kids.slice(same)) k.remove(); for (const p of now.slice(same)) el.append(p.make()); el.pieces = now.map((p) => p.src + still); return el;
  }
  Co.rich = rich;

  async function copy(text, words = "Copied") {
    try { await navigator.clipboard.writeText(text); }
    catch { const t = h("textarea", { style: "position:fixed;top:0;opacity:0", readonly: true }, text), had = doc.activeElement; doc.body.append(t); t.select(); const ok = doc.execCommand("copy"); t.remove(); had?.focus?.({ preventScroll: true }); if (!ok) { Co.said("This browser did not allow copying."); return; } }   /* an address without https has no clipboard */
    Co.said(words);
  }

  /* ---- drafts: one for each chat, in this browser, for the person who is signed in ---- */
  const HELD = "!";   /* after a key: words that waited for the connection when the app was closed. They come back in the box */
  const Drafts = (() => {
    const KEY = "netie:drafts", me = () => String(Co.access?.id || ""), store = (v) => { try { if (v) localStorage.setItem(KEY, v); else localStorage.removeItem(KEY); } catch { /* a private window keeps them until it is closed */ } }; let all = null, whose = null, wait = 0;
    const read = () => { if (all && whose === me()) return all; whose = me(); all = {}; try { const v = JSON.parse(localStorage.getItem(KEY) || "null"); if (v?.who === whose) all = v.of || {}; else if (v && Co.access !== undefined) store(""); } catch { /* unreadable, so there are none */ } for (const k of Object.keys(all).filter((x) => x.endsWith(HELD))) { const to = k.slice(0, -1); all[to] = [all[k], all[to]].filter(Boolean).join("\n\n"); delete all[k]; } return all; };
    const keep = () => { clearTimeout(wait); wait = 0; if (Co.access === undefined) return; const of = Object.entries(read()).slice(-40); store(of.length ? JSON.stringify({ who: whose, of: Object.fromEntries(of) }) : ""); };
    addEventListener("pagehide", () => { if (wait) keep(); });
    return { get: (k) => read()[k] || "", set(k, v) { const a = read(); if ((a[k] || "") === v) return; delete a[k]; if (v.trim()) a[k] = v; clearTimeout(wait); wait = setTimeout(keep, 300); } };
  })();

  /* What did not go out because the line was gone goes out by itself, in the order it was written: at once when the browser says it is
     back, else it is tried again, each time a little later. The words are kept in this browser until they are gone,
     so closing the app does not lose them. A talk has key, own (its messages on the way), load(), has(m), give(m) and draw(). */
  const LOST = new Set(); let pause = 2000, soon = 0;
  const hold = (key) => Drafts.set(key + HELD, [...LOST].filter((t) => t.key === key).flatMap((t) => t.own.filter((m) => m.lost).map((m) => m.text)).join("\n\n"));
  async function resend(talk) {
    const all = talk.own.filter((m) => m.lost); if (!all.length) return false; await talk.load();
    for (const m of all) { if (talk.has(m)) { talk.own = talk.own.filter((x) => x !== m); continue; } m.lost = false; await talk.give(m); if (m.lost) break; }   /* the answer may have been lost, not the message: then it is there already */
    talk.draw(); hold(talk.key); return talk.own.some((m) => m.lost);
  }
  async function online() { clearTimeout(soon); soon = -1; for (const t of [...LOST]) if (!(await resend(t).catch(() => true))) LOST.delete(t); soon = LOST.size ? setTimeout(online, pause) : 0; pause = LOST.size ? Math.min(pause * 1.6, 30000) : 2000; }
  const now_ = () => { if (LOST.size && soon !== -1) online(); };
  addEventListener("online", now_);
  function lost(talk, now) { LOST.add(talk); hold(talk.key); if (now) now_(); else soon ||= setTimeout(online, pause); }
  /* m.knew: what stood in the talk before it was sent. The clocks of a phone and a server differ, so they are not asked. */
  const there = (m, rows) => !!m.knew && rows.some((x) => !m.knew.has(x.id) && String(x.text).includes(m.text || "look at this"));
  /* Where a message of yours is: on its way, there, waiting for the line, or refused and why. */
  function way(m, talk) {
    if (m.state !== "failed") return m.state === "sending" ? "Sending" : "Sent"; const press = (text, run) => h("button", { type: "button", class: "plain", onclick: run }, text);
    const back = press("Take it back", () => { talk.own = talk.own.filter((x) => x !== m); hold(talk.key); talk.draw(); talk.write.fill(m.text, { add: true }); if (m.files.length) talk.write.add(m.files); });
    return m.lost ? ["Waits for the connection ", back] : [`Not sent. ${m.why} `, press("Try again", () => talk.give(m)), " ", back];
  }

  /* ---- the paper ---- */
  const GAP = 14, WAITS = '.ask-y:not([data-state]), .ask-q[data-state="open"]';
  class Log {
    /* older(): called when the person comes near the top, and says whether something came. end(): the newest line is in sight */
    constructor({ cls, label, older, end }) {
      Object.assign(this, { older, end, pinned: true, head: null, tail: null, fresh: 0, mark: null, back: null, waits: false, was: 0, high: 0, sized: 0, put_: -1 });
      this.pad = h("i", { class: "say-pad", "aria-hidden": "true" }); this.in = h("div", { class: "say-in" }, this.pad);
      this.box = h("div", { class: "say-log " + cls, role: "log", tabindex: "0", "aria-label": label, onscroll: () => { if (this.box.clientHeight === this.sized) this.moved(Math.abs(this.box.scrollTop - this.put_) < 1); } }, this.in);   /* a paper that got another size was moved by that, and settle() comes next */
      this.down = h("button", { type: "button", class: "btn say-down", hidden: true, onclick: () => this.jump() });
      this.el = h("div", { class: "say-wrap" }, h("p", { class: "say-cut", role: "status" }, "No connection. Trying again."), this.box, this.down); this.eye = new ResizeObserver(() => this.settle()); this.eye.observe(this.in); this.eye.observe(this.box);
    }
    /* Not from scrollHeight: while the paper glides, that counts the way it still has to go. */
    get last() { return Math.max(0, this.in.offsetHeight - this.box.clientHeight); }
    atEnd() { return this.last - this.box.scrollTop < 48; }
    /* Every move of the paper that a person did not make. The box may have grown over it before the browser tells of the move: that is not a person who reads further up. */
    to(y) { this.box.scrollTop = y; this.put_ = this.box.scrollTop; }
    /* Only what is new goes in and only what is gone comes out, so a table keeps its scroll, a card its focus, a picture its place. */
    put(nodes) {
      const box = this.in, keep = new Set(nodes), had = box.contains(doc.activeElement); for (const n of [...box.children]) if (n !== this.pad && !keep.has(n)) n.remove();
      let at = box.firstChild; for (const n of nodes) { if (n === at) at = at.nextSibling; else box.insertBefore(n, at); }
      if (had && !box.contains(doc.activeElement)) this.box.focus({ preventScroll: true }); this.settle();
    }
    /* After a send your own words go to the top and the answer grows under them: nothing moves while words come in. */
    lead(el) { const was = el.getBoundingClientRect().top; Object.assign(this, { head: el, tail: null, pinned: true, back: null, fresh: 0, waits: true, tall: this.box.clientHeight }); this.settle(); this.glide(was - el.getBoundingClientRect().top); }
    swap(old, now) { if (this.head === old) this.head = now; if (this.tail === old) this.tail = now; }
    glide(by) { if (Math.abs(by) < 2 || Look.calm()) return; const most = this.box.clientHeight; this.in.animate([{ transform: `translateY(${Math.max(-most, Math.min(most, by))}px)` }, { transform: "none" }], { duration: 220, easing: "cubic-bezier(.2,.7,.2,1)" }); }
    room() {
      if (this.head && !this.head.isConnected) { this.head = this.tail = null; this.pinned = true; } if (!this.head) { if (this.pad.style.height) this.pad.style.height = ""; return; }
      const foot = this.in.offsetHeight - this.pad.offsetTop - this.pad.offsetHeight + this.in.offsetTop, need = Math.floor(this.box.clientHeight - (this.pad.offsetTop - this.head.offsetTop) - GAP - foot);
      if (need > 0) { this.pad.style.height = need + "px"; return; }
      this.pad.style.height = ""; if (this.box.clientHeight < this.tall - 40) return;   /* a keyboard took the room: the newest line stays in sight, and your words are at the top again when it is gone */
      this.to(this.head.offsetTop - GAP); this.mark = { el: this.head, top: this.head.offsetTop, in: -GAP }; this.head = null; this.pinned = false;   /* longer than the screen: you read it from its first line, at your own pace */
    }
    settle() {
      const tall = this.box.clientHeight, other = tall !== this.sized; this.sized = tall; if (!tall) return; if (other && !this.pinned && this.mark?.el.isConnected) this.to(this.mark.el.offsetTop + this.mark.in);   /* a keyboard, a longer text in the box: the line you read stays at the top */
      const high = this.box.offsetTop; if (high !== this.high) { if (!this.pinned) this.to(this.box.scrollTop + high - this.high); this.high = high; } this.room();   /* a line came in over the paper: the words stay where they are */
      if (this.pinned) { const from = this.tail?.isConnected && !this.head ? this.tail.offsetTop - GAP : Infinity; this.to(Math.min(this.last, from)); if (from < this.last - 48) { this.pinned = false; this.hold(); } }
      else if (this.mark?.el.isConnected) { const by = this.mark.el.offsetTop - this.mark.top; if (by) { this.to(this.box.scrollTop + by); this.mark.top += by; } }
      this.note();
    }
    /* The first line in sight, to come back to it when something above it grows. A day and "Older messages" are no line: they move up when older ones come. */
    hold() { const top = this.box.scrollTop, kids = this.in.children; let a = 0, b = kids.length - 2; if (b < 0) { this.mark = null; return; } while (a < b) { const m = (a + b) >> 1; if (kids[m].offsetTop + kids[m].offsetHeight > top) b = m; else a = m + 1; } while (a < kids.length - 2 && kids[a].matches(".ms-day, .ms-older")) a++; this.mark = { el: kids[a], top: kids[a].offsetTop, in: top - kids[a].offsetTop }; }
    moved(own) {
      if (!own && this.box.scrollTop < this.was - 4) this.waits = false; this.was = this.box.scrollTop;   /* waits: sent something and stayed to read the answer */
      if (!own) { this.put_ = -1; this.pinned = this.atEnd(); } if (this.back && Math.abs(this.box.scrollTop - this.back.at) > 60) this.back = null; if (this.pinned) { this.fresh = 0; this.end?.(); } this.hold(); this.note();
      this.near();
    }
    /* Near the top, what was said before is fetched. older() says whether something came, and then it is asked again: at the top nothing can be scrolled, so nobody else asks. */
    near() { if (this.box.scrollTop >= 900 || !this.older || this.busy) return; this.busy = true; Promise.resolve(this.older()).catch(() => false).then((came) => { this.busy = false; if (came) this.near(); }); }
    follow() { this.pinned = true; this.tail = null; this.settle(); }
    /* To a line of the talk, such as where the unread part begins. */
    show(el) { const top = el.offsetTop - GAP; this.pinned = false; this.head = null; this.to(Math.min(top, this.last)); this.moved(); }
    jump() {
      const was = this.box.scrollTop;
      if (this.back) { const b = this.back; this.back = null; this.pinned = false; this.to(b.el.isConnected ? b.el.offsetTop + b.in : b.from); this.glide(this.box.scrollTop - was); this.moved(); return; }
      this.hold(); const m = this.mark, ask = this.below(); this.pinned = !ask; this.tail = null; this.to(ask ? ask.offsetTop - GAP : this.last); this.glide(this.box.scrollTop - was); this.moved(); if (m && !ask) this.back = { el: m.el, in: was - m.top, from: was, at: this.box.scrollTop }; this.note();
    }
    /* Something that waits for an answer and stands under what is in sight. */
    below() { const foot = this.box.getBoundingClientRect().bottom - 24, el = [...this.in.querySelectorAll(WAITS)].find((e) => e.getBoundingClientRect().top > foot); return el ? el.closest(".say-in > *") : null; }
    note() {
      const ask = this.pinned ? null : this.below(), key = this.box.clientHeight < 96 ? "" : ask ? "ask" : this.back ? "back" : this.pinned ? "" : "new" + this.fresh; if (this.noted === key) return; this.noted = key; this.down.hidden = !key; if (!key) return;
      const up = key === "back", words = ask ? "Needs you" : up ? "Back" : this.fresh ? `${this.fresh} new` : ""; this.down.classList.toggle("btn--ask", !!ask); this.down.classList.toggle("is-bare", !words); this.down.title = ask ? "Go to what waits for you" : up ? "Back to where you read" : "Go to the newest"; this.down.setAttribute("aria-label", words ? `${words}. ${this.down.title}` : this.down.title); this.down.replaceChildren(icon(up ? "upward" : "downward"), words);
    }
    /* A chat that is left keeps its place, and has it again when it comes back. */
    leave() { this.hold(); this.left = this.pinned || !this.mark ? { end: true } : { el: this.mark.el, in: this.box.scrollTop - this.mark.top }; this.head = this.tail = this.back = null; this.fresh = 0; }
    come() { const l = this.left; this.left = null; if (!l || l.end || !l.el.isConnected) { this.follow(); return; } this.pinned = false; this.to(l.el.offsetTop + l.in); this.moved(); }
    stop() { this.eye.disconnect(); }
  }

  /* ---- the steps of a job. What did not work and what changed something is always seen; the rest is a count ---- */
  const stepLine = (r) => h("li", { class: r.ok ? null : "is-bad" }, icon(r.ok ? "check" : "cross"), h("span", {}, h("span", { class: "sr" }, r.ok ? "Done: " : "Not done: "), r.text, r.why && h("small", {}, r.why)));
  const loud = (r) => !r.ok || (r.main && !r.file), list = (rs) => h("ul", { class: "ms-did" }, rs.map(stepLine));
  function steps(did, seconds = 0, { open = false, onopen } = {}) {
    if (!did?.length) return null; const some = did.filter(loud), body = h("div"), b = h("button", { type: "button", class: "ms-steps", onclick: () => { open = !open; onopen?.(open); draw(); } }, h("span", {}, Co.some(did.length, "step") + (seconds ? ", " + took(seconds) : "")), icon("chev"));
    const draw = () => { b.setAttribute("aria-expanded", String(open)); body.replaceChildren(...(open ? [list(did)] : some.length ? [list(some)] : [])); };
    draw(); return h("div", { class: "ms-didbox" }, did.length > some.length || seconds ? b : null, body);
  }
  /* For Home: a job that has just ended, with every step. */
  Co.steps = (did, all) => !did?.length ? null : all ? list(did) : steps(did);

  /* ---- what is done now ---- */
  /* Words that change often stay long enough to be read. The newest wins. */
  function steady(el, stay = 900) { let at = 0, next = "", wait = 0; const now = () => { wait = 0; if (el.textContent !== next) { el.textContent = next; at = performance.now(); } }; return (text) => { next = text; if (wait) return; const left = at ? at + stay - performance.now() : 0; if (left > 0) wait = setTimeout(now, left); else now(); }; }
  const LIVE = new Set(); setInterval(() => { for (const l of LIVE) { if (l.el.isConnected) { l.seen = true; l.tick(); } else if (l.seen) LIVE.delete(l); } }, 1000);
  class Live {
    /* face(state): the face of who works. mates(id): the face of a helper that was brought in */
    constructor({ face, cls = "", mate }) {
      this.face = face; this.mate = mate; this.open = false; this.mates = new Map(); this.said = h("div", { class: "ms-said__t", hidden: true });
      this.text = h("span", { class: "say-now__t" }); this.say = steady(this.text); this.time = h("time", { class: "say-now__s" }); this.count = h("span", { class: "say-now__n" }); this.told = h("span", { class: "sr", role: "status" });
      this.line = h("button", { type: "button", class: "say-now", onclick: () => { if (!this.did.length) return; this.open = !this.open; this.draw(); } }, this.look = h("span", { class: "say-now__f" }, face), h("span", { class: "say-now__w" }, this.text, this.count), this.time);
      this.team = h("ul", { class: "say-team", hidden: true }); this.done = h("div", { class: "say-done" }); this.el = h("div", { class: cls }, this.told, this.line, this.done, this.team, this.said); this.did = []; LIVE.add(this);
    }
    /* text: what is done now. elapsed: seconds, as the server counts them. waits: it waits for the person. words: the answer as it comes */
    set({ text = "Thinking", did = [], elapsed = null, team = [], waits = false, words = "" }) {
      if (elapsed === null) this.from = 0; else { const from = performance.now() - elapsed * 1000; if (!this.from || Math.abs(from - this.from) > 1600) this.from = from; }
      const line = waits ? viewer() ? "Waits for an answer" : "Waits for you" : text; if (this.was !== line) { this.was = line; this.say(line); } this.did = did; this.words = words; this.waits = waits; put(this.told, waits ? "It waits for an answer" : "It works"); this.el.classList.toggle("is-waiting", waits); this.face.set?.(waits ? "waiting" : "working");
      for (const [id, m] of this.mates) if (!team.some((t) => t.id === id)) { m.el.remove(); this.mates.delete(id); }
      for (const t of team) { let m = this.mates.get(t.id); if (!m) { const now = h("span"), face = this.mate(t); this.mates.set(t.id, m = { el: h("li", {}, face, h("b", {}, t.name), now), say: steady(now), face }); } m.say(t.now); m.face.set?.(t.busy === false ? "still" : "working"); this.team.append(m.el); }
      this.team.hidden = !team.length; this.draw(); return this;
    }
    draw() {
      const n = this.did.length, words = !!this.words; this.el.classList.toggle("has-words", words); this.line.hidden = words && !n; put(this.count, n ? Co.some(n, "step") : ""); this.line.setAttribute("aria-expanded", String(this.open)); this.line.disabled = !n; this.line.classList.toggle("has-steps", n > 0);
      const show = this.open ? this.did : this.did.filter(loud), key = JSON.stringify(show); if (this.drew !== key) { this.drew = key; this.done.replaceChildren(...(show.length ? [list(show)] : [])); }
      this.said.hidden = !words; if (words) write(this.said, this.words, true); this.tick();
    }
    tick() { put(this.time, this.from && !this.waits ? watch(Math.max(0, Math.round((performance.now() - this.from) / 1000))) : ""); }
  }

  /* ---- an approval: everything it would do, and three answers. Amber, with a bar; a question is neither ---- */
  /* space: the chat it stands in, so that "Always" can be taken back at once */
  function approvalCard(a, then, { bare, space } = {}) {
    const el = h("section", { class: "ask-y", "aria-label": "Needs your yes" }), many = !a.shows?.length && a.kind === "action" && a.lines.length > 1, off = (v) => el.querySelectorAll("button").forEach((b) => { b.disabled = v; }), why = a.always && "yes" + a.id;
    /* The answer shows at once. When the server says no to it, the card is back as it was, with the reason. */
    const say = (body, words, good) => Co.act(async () => {
      off(true); const was = [...el.childNodes]; el.dataset.state = "said"; el.replaceChildren(h("p", { class: "ask-y__said", role: "status" }, icon(good ? "check" : "cross"), words, h("span", {}, bare ? "" : a.title)));
      try { await api("/confirms/" + enc(a.id), { method: "POST", json: body }); } catch (e) { delete el.dataset.state; el.replaceChildren(...was); off(false); if (e.status === 404) then?.(); throw e; } then?.();
      if (body.always) Co.said("From now on it does this without asking", space ? { text: "Undo", run: async () => { await api(`/bots/${enc(space)}/asks`, { method: "PUT", json: { kind: a.always.kind, first: true } }); Co.said("It asks you first again"); } } : null);
    });
    const shows = a.shows?.length ? h("dl", { class: "ask-y__all" }, a.shows.map((s) => h("div", {}, h("dt", {}, s.label), h("dd", {}, s.text)))) : a.lines.length > 0 && h(many ? "ol" : "div", { class: "ask-y__steps" }, a.lines.map((t) => h(many ? "li" : "p", {}, t)));
    return Co.add(el, [!bare && h("h3", {}, a.title), shows, viewer() ? h("p", { class: "ask-y__why" }, "Waits for an answer") : h("div", { class: "acts" }, btn(a.yes, () => say({ approved: true }, a.kind === "budget" ? "Goes on" : "Allowed", true), { class: "btn--main" }), a.always && btn("Always allow", () => say({ approved: true, always: true }, "Always allowed", true), { "aria-describedby": why }), btn(a.no, () => say({ approved: false }, a.kind === "budget" ? "Stopped" : "Not allowed")), a.own_hands && btn("I will do it myself", () => say({ approved: false, takeover: true }, "Yours to do"), { class: "btn--quiet" })), !viewer() && a.always && h("p", { class: "ask-y__why", id: why }, "Always: " + a.always.words)]);
  }
  Co.approvalCard = approvalCard;

  /* ---- the line under a message ---- */
  /* acts: {icon, text, run, on, cls}. With a mouse they come out when you point at the message; a finger has them behind the dots. */
  const DAYS = new Map(), dayOf = (at) => { const d = Co.iso(at); if (!DAYS.has(d)) DAYS.set(d, Co.niceDay(d, true)); return DAYS.get(d); };   /* a browser takes long to write a date, and a talk has many */
  function foot(at, acts, el) {
    let picked = ""; const inside = () => { const s = getSelection(); return s && !s.isCollapsed && el.contains(s.anchorNode) ? String(s).trim() : ""; }, run = (a) => a.run(picked), items = () => acts().map((a) => ({ text: a.text, icon: a.icon, on: a.on || undefined, run: () => run(a) }));
    const time = h("time", { title: at && dayOf(at) }, Co.clock(at)), f = h("footer", { class: "say-foot", onpointerdown: () => { picked = inside(); } }, time,
      h("span", { class: "say-acts" }, acts().filter((a) => a.icon && !a.far).map((a) => h("button", { type: "button", class: "icon " + (a.cls || ""), title: a.title || a.text, "aria-label": a.text, "aria-pressed": a.on === undefined ? null : String(!!a.on), onclick: () => run(a) }, icon(a.icon)))),
      h("button", { type: "button", class: "icon say-more", title: "More", "aria-label": "What you can do with this", "aria-haspopup": "menu", onclick: (e) => Look.menu(e.currentTarget, items()) }, icon("more")));
    el.menu = () => { picked = inside(); return items(); }; return f;
  }

  /* ---- what you wrote while it works ---- */
  class Next {
    /* base(): the address of the chat it belongs to. busy(): a job runs. back(text): puts words into the box. told(): read the chat again */
    constructor({ base, busy, back, told }) {
      Object.assign(this, { base, busy, back, told, rows: new Map(), items: [], sends: 0, held: false, later: null }); this.list = h("ol", { class: "say-next__l" });
      this.el = h("section", { class: "say-next", "aria-label": "Next", hidden: true }, h("header", {}, h("h3", {}, "Next"), this.now = btn("Send now", () => Co.act(async () => { this.now.disabled = true; try { await api(base() + "/next/go", { method: "POST", json: {} }); await told(); } finally { this.now.disabled = false; } }), { class: "btn--small", hidden: true })), this.list);
    }
    async call(path, opt, undo) { let got = null; this.sends++; try { got = await api(this.base() + "/next" + path, opt); } catch (e) { undo?.(); Co.said(e.message); } finally { this.sends--; } if (!this.sends) this.told(); return got; }
    /* own: a change made here, that the server may not know yet. What it said before it knew does not undo it, and a row in your hand stays in it. */
    draw(items, own) {
      if (!own && (this.sends || this.held)) { this.later = items; return; } this.items = items; this.el.hidden = !items.length; this.now.hidden = !items.length || this.busy() || viewer() || items.every((x) => x.state); const ids = new Set(items.map((x) => x.id));
      for (const [id, r] of this.rows) if (!ids.has(id)) { if (r.field && r.field.value.trim() !== r.x.text) { this.back(r.field.value); Co.said("It has read this already. Your change is in the box."); } r.el.remove(); this.rows.delete(id); }
      let at = this.list.firstChild; for (const x of items) { let r = this.rows.get(x.id); if (!r) this.rows.set(x.id, r = { el: h("li", { class: "say-next__i", "data-k": "nx" + x.id }) }); r.x = x; const key = JSON.stringify([x.text, x.files?.map((f) => f.name), x.by, x.state, items.length > 1]);   /* its number changes when others are moved: that is no reason to take it out of a hand */ if (r.key !== key && !r.field) { r.key = key; this.row(r); } if (r.el === at) at = at.nextSibling; else this.list.insertBefore(r.el, at); }
    }
    row(r) {
      const x = r.x, mine = !x.by && !x.state && !viewer(), many = this.items.length > 1, had = r.el.contains(doc.activeElement) && doc.activeElement.dataset.do;
      const menu = () => { const i = this.items.findIndex((y) => y.id === x.id); return [mine && { text: "Change", icon: "edit", run: () => this.edit(r) }, i > 0 && { text: "Earlier", icon: "upward", key: "Alt Up", run: () => this.step(x.id, -1) }, i < this.items.length - 1 && { text: "Later", icon: "downward", key: "Alt Down", run: () => this.step(x.id, 1) }, { text: "Take it back", icon: "close", run: () => this.drop(r) }]; };
      r.el.replaceChildren(); r.el.onkeydown = (e) => { if (e.altKey && (e.key === "ArrowUp" || e.key === "ArrowDown") && !r.field) { e.preventDefault(); this.step(r.x.id, e.key === "ArrowUp" ? -1 : 1); } }; r.el.oncontextmenu = (e) => { if (r.field || x.state || viewer()) return; e.preventDefault(); Look.menu(e, menu()); };
      Co.add(r.el, [many && !x.state && !viewer() && h("button", { type: "button", class: "icon say-next__g", "data-do": "grip", "aria-label": "Move: " + x.text, title: "Drag, or Alt with an arrow key", onpointerdown: (e) => this.grab(e, r), onkeydown: (e) => { if (e.altKey && (e.key === "ArrowUp" || e.key === "ArrowDown") && !r.field) { e.preventDefault(); e.stopPropagation(); this.step(r.x.id, e.key === "ArrowUp" ? -1 : 1); } } }, icon("grip")),
        h(mine ? "button" : "span", { type: mine ? "button" : null, class: "say-next__t", "data-do": "text", title: mine ? "Change" : null, onclick: mine ? () => this.edit(r) : null }, x.by && h("b", {}, x.by + ": "), x.text, x.files?.length > 0 && h("small", {}, icon("clip"), x.files.map((f) => f.name).join(", "))), x.state && h("small", { class: "say-next__s", role: "status" }, "Sending"),
        !x.state && !viewer() && (mine || Co.access?.role === "owner") && tool("close", "Take it back", () => this.drop(r), { "data-do": "drop" })]);
      if (had) r.el.querySelector(`[data-do="${had}"]`)?.focus({ preventScroll: true });
    }
    edit(r) {
      const was = r.x.text, end = async (keep) => { if (!r.field) return; const text = f.value.trim(), in_ = r.el.contains(doc.activeElement); r.field = null; if (keep && text && text !== was) { r.x = { ...r.x, text }; this.row(r); await this.call("/" + enc(r.x.id), { method: "PATCH", json: { text } }, () => { this.back(text); }); } else this.row(r); if (in_ && (!doc.activeElement || doc.activeElement === doc.body || r.el.contains(doc.activeElement))) r.el.querySelector('[data-do="text"]')?.focus({ preventScroll: true }); };
      const f = r.field = h("textarea", { class: "input", rows: 1, maxlength: 8000, "aria-label": "Change", enterkeyhint: "done", oninput: () => fit(f, 120), onblur: () => end(true), onkeydown: (e) => { e.stopPropagation(); if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); end(true); } else if (e.key === "Escape") { e.preventDefault(); end(false); } } });
      f.value = was; r.el.replaceChildren(f, tool("check", "Keep", () => end(true), { onpointerdown: (e) => e.preventDefault() })); fit(f, 120); f.focus();
    }
    /* The last one of your own, for the arrow up in an empty box. */
    last() { const r = [...this.rows.values()].filter((y) => !y.x.by && !y.x.state).at(-1); if (r) this.edit(r); return !!r; }
    async drop(r) { const { x } = r, all = this.items, at = all.indexOf(x); this.draw(all.filter((y) => y !== x), true); const ok = await this.call("/" + enc(x.id), { method: "DELETE" }); if (!ok) return; Co.said("Taken back", x.files?.length || x.by ? null : { text: "Undo", run: () => this.back(x.text) }); if (at === 0 && !this.items.length) this.told(); }
    order(ids) { const all = this.items, by = new Map(all.map((x) => [x.id, x])); Look.move(this.list, () => this.draw(ids.map((i) => by.get(i)), true), "[data-k]"); this.call("", { method: "PUT", json: { ids } }, () => this.draw(all, true)); }
    step(id, by) { const ids = this.items.filter((x) => !x.state).map((x) => x.id), i = ids.indexOf(id), to = i + by; if (to < 0 || to >= ids.length) return; ids.splice(to, 0, ...ids.splice(i, 1)); this.order(ids); this.rows.get(id).el.querySelector('[data-do="grip"]')?.focus({ preventScroll: true }); }
    grab(e, r) {
      if (e.button) return; const all = [...this.list.children], from = all.indexOf(r.el), tall = r.el.offsetHeight, y = e.clientY, hand = e.currentTarget; let to = from; e.preventDefault(); this.held = true; hand.setPointerCapture(e.pointerId); hand.focus({ preventScroll: true }); this.el.classList.add("is-moving"); r.el.classList.add("is-held");
      const move = (v) => { const by = v.clientY - y; to = Math.max(0, Math.min(all.length - 1, from + Math.round(by / tall))); r.el.style.transform = `translateY(${by}px)`; all.forEach((x, i) => { if (x !== r.el) x.style.transform = i > from && i <= to ? `translateY(${-tall}px)` : i < from && i >= to ? `translateY(${tall}px)` : ""; }); };
      const end = (v) => { hand.removeEventListener("pointermove", move); hand.removeEventListener("pointerup", end); hand.removeEventListener("pointercancel", end); this.held = false; this.el.classList.remove("is-moving"); r.el.classList.remove("is-held"); all.forEach((x) => { x.style.transform = ""; }); if (v.type === "pointerup" && to !== from) { const ids = this.items.map((x) => x.id); ids.splice(to, 0, ...ids.splice(from, 1)); this.order(ids); } else if (this.later) this.draw(this.later); };
      hand.addEventListener("pointermove", move); hand.addEventListener("pointerup", end); hand.addEventListener("pointercancel", end);
    }
  }

  /* ---- the box ---- */
  const MOST = 10 * 1048576, BOXES = new WeakMap(), size = (n) => n < 1048576 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1048576).toFixed(1)} MB`;
  /* What stands around it keeps its place while it is measured. Without that the paper above moved with each letter, and lost its end. */
  const fit = (t, most) => { const p = t.parentElement; if (p) p.style.minHeight = p.offsetHeight + "px"; t.style.height = "auto"; t.style.height = Math.min(t.scrollHeight, most) + "px"; if (p) p.style.minHeight = ""; };
  class Box {
    /* key: whose draft. send({text, files}). works(): a job runs. stop(). can(): lines for "/" and the plus. next: the Next above it. typed(text) */
    constructor(o) {
      Object.assign(this, { o, files: [], about: "", ear: null, sentAt: 0 }); const Hear = globalThis.SpeechRecognition || globalThis.webkitSpeechRecognition, chosen = (e) => { this.add([...e.target.files]); e.target.value = ""; };
      this.pick = h("input", { type: "file", multiple: true, hidden: true, "aria-label": "Files", onchange: chosen }); this.snap = h("input", { type: "file", accept: "image/*", capture: "environment", hidden: true, "aria-label": "Photo", onchange: chosen });
      this.text = h("textarea", { rows: 1, maxlength: 8000, "data-links": true, "data-k": o.k, "aria-label": "Message", placeholder: o.place, enterkeyhint: coarse() ? "enter" : "send", oninput: () => { this.grow(); this.keep(); o.typed?.(this.text.value); }, onkeydown: (e) => this.press(e), onpaste: (e) => { const f = [...e.clipboardData.files]; if (f.length) { e.preventDefault(); this.add(f.map((x) => /^image\.\w+$/.test(x.name) ? new File([x], `Pasted ${Co.clock(new Date()).replace(":", ".")}.${x.name.split(".").at(-1)}`, { type: x.type }) : x)); } } });
      this.top = h("div", { class: "say-with" }); this.mic = Hear && tool("mic", "Speak instead of typing", () => this.listen(Hear), { "aria-pressed": "false" });
      this.plus = tool("plus", "Add a file and more", (e) => this.more(e.currentTarget), { "aria-haspopup": "menu", class: "icon say-plus" });
      this.halt = h("button", { type: "button", class: "btn say-halt", hidden: true, title: "Stop", onclick: () => { if (performance.now() - this.sentAt > 600) o.stop(); } }, icon("halt"), h("span", {}, "Stop"));   /* the finger that sent it is still there */
      this.go = h("button", { type: "submit", class: "icon ms-send", "aria-label": "Send", title: coarse() ? "Send" : "Send (Enter)" }, icon("send"));
      this.el = viewer() ? h("p", { class: "say-only" }, "You can read here. Writing is for members.") : h("form", { class: "say-box " + (o.cls || ""), onsubmit: (e) => { e.preventDefault(); this.send(); } }, this.top, h("div", { class: "say-box__r" }, this.plus, this.pick, this.snap, this.text, this.mic, this.halt, this.go));
      BOXES.set(this.text, this); this.text.value = Drafts.get(o.key); requestAnimationFrame(() => this.grow());
    }
    press(e) {
      if (e.isComposing || e.keyCode === 229) return;   /* the letters of a Chinese word are being chosen */
      if (e.key === "Enter" && (e.ctrlKey || e.metaKey || (!e.shiftKey && !coarse()))) { e.preventDefault(); this.el.requestSubmit(); }
      else if (e.key === "ArrowUp" && !this.text.value && this.o.next?.last()) e.preventDefault();
      else if (e.key === "Escape" && !this.text.value) { if (this.about) this.quote(""); else this.text.blur(); }
    }
    grow() { fit(this.text, Math.min(220, Math.round((globalThis.visualViewport?.height || innerHeight) * .34))); this.draw(); }
    draw() {
      const full = !!this.text.value.trim() || this.files.length > 0, works = !!this.o.works?.();
      this.halt.hidden = !works; this.halt.classList.toggle("is-small", full); this.go.hidden = works && !full; this.go.classList.toggle("is-on", full); this.go.setAttribute("aria-label", works ? "Send, it reads it next" : "Send"); if (this.mic) this.mic.hidden = full && phone() && !this.ear;
    }
    keep() { Drafts.set(this.o.key, this.text.value); for (const t of doc.querySelectorAll(".say-box textarea")) { const b = BOXES.get(t); if (b && b !== this && b.o.key === this.o.key) b.same(); } }
    /* The page and the panel can be the same chat, and then the same half-written words are in both. */
    same() { const words = Drafts.get(this.o.key); if (words === this.text.value) return; this.text.value = words; this.grow(); }
    fill(text, { add = false } = {}) { const had = this.text.value.trimEnd(); this.text.value = add && had ? had + "\n" + text : text; this.keep(); this.grow(); this.text.focus({ preventScroll: true }); this.text.setSelectionRange(this.text.value.length, this.text.value.length); this.text.dispatchEvent(new Event("input", { bubbles: true })); }
    quote(text) { this.about = text; this.with_(); if (text) this.text.focus({ preventScroll: true }); }
    add(files) {
      const big = files.filter((f) => f.size > MOST), empty = files.filter((f) => !f.size && !f.type); if (big.length) Co.said(`${big[0].name} is ${size(big[0].size)}. A file can have 10 MB.`); else if (empty.length) Co.said("A folder cannot be added. Choose the files in it.");
      this.files.push(...files.filter((f) => !big.includes(f) && !empty.includes(f))); this.with_(); if (!coarse()) this.text.focus({ preventScroll: true });
    }
    with_() {
      for (const u of this.urls || []) URL.revokeObjectURL(u); this.urls = []; const pic = (f) => { if (!/^image\/(png|jpeg|gif|webp)$/.test(f.type)) return icon("file"); const u = URL.createObjectURL(f); this.urls.push(u); return h("img", { src: u, alt: "" }); };
      this.top.replaceChildren(...[this.about && h("div", { class: "say-quote" }, h("p", {}, this.about), tool("close", "Leave it out", () => this.quote(""))), ...this.files.map((f, i) => h("button", { type: "button", class: "ms-chip", title: "Leave it out", "aria-label": `${f.name}, leave it out`, onclick: () => { this.files.splice(i, 1); this.with_(); } }, pic(f), h("span", {}, f.name), h("small", {}, size(f.size)), icon("close")))].filter(Boolean)); this.grow();
    }
    can() { return this.o.can?.() || []; }
    more(at) { const can = this.can(); Look.menu(at, [this.o.files !== false && coarse() && { text: "Take a photo", icon: "camera", run: () => this.snap.click() }, this.o.files !== false && { text: coarse() ? "Add photos or files" : "Add files", icon: "clip", run: () => this.pick.click() }, can.length > 0 && this.o.files !== false && "-", ...can.map((c) => ({ text: c.title, icon: c.icon, run: c.run }))]); }
    /* The whole chat takes what is dropped on it. Elsewhere on the page a file that slips is not opened over everything. */
    takes(el) {
      let deep = 0; const has = (e) => [...e.dataTransfer?.types || []].includes("Files"), over = (on) => { if (!on) deep = 0; el.classList.toggle("takes-file", on); };
      el.addEventListener("dragenter", (e) => { if (has(e) && !viewer()) { e.preventDefault(); deep++; over(true); } }); el.addEventListener("dragover", (e) => { if (has(e)) { e.preventDefault(); e.dataTransfer.dropEffect = viewer() ? "none" : "copy"; } });
      el.addEventListener("dragleave", (e) => { if (has(e) && --deep < 1) over(false); }); el.addEventListener("drop", (e) => { if (!has(e)) return; e.preventDefault(); over(false); if (!viewer()) this.add([...e.dataTransfer.files]); });
    }
    /* The browser turns speech into words, and most browsers send the sound to their maker to do it. The person is told once. */
    async listen(Hear) {
      if (this.ear) { this.ear.stop(); return; }
      let told = ""; try { told = localStorage.getItem("netie:mic"); } catch { /* private window */ }
      if (!told) { const yes = await new Promise((ok) => { const s = Look.sheet({ title: "Speak instead of typing?", body: h("p", {}, "Your browser turns the sound into words. Chrome and Edge send the sound to Google or Microsoft to do that. Netie itself does not keep it."), actions: [btn("Cancel", () => s.close()), btn("Use the microphone", () => { ok(true); s.close(); }, { class: "btn--main" })], onclose: () => ok(false) }); }); if (!yes) return; try { localStorage.setItem("netie:mic", "1"); } catch { /* asked again next time */ } }
      const ear = this.ear = new Hear(), had = this.text.value ? this.text.value.trimEnd() + " " : ""; ear.lang = navigator.language || "en-GB"; ear.interimResults = true; ear.continuous = true;
      ear.onresult = (e) => { this.text.value = had + [...e.results].map((r) => r[0].transcript).join(""); this.keep(); this.grow(); }; ear.onerror = (e) => Co.said(e.error === "not-allowed" ? "The browser did not allow the microphone." : "Nothing was heard. Try again."); ear.onend = () => { this.ear = null; this.mic.setAttribute("aria-pressed", "false"); this.draw(); if (!coarse()) this.text.focus(); };
      this.mic.setAttribute("aria-pressed", "true"); ear.start();
    }
    send() {
      const text = this.text.value.trim(), files = this.files; if (!text && !files.length) return; this.ear?.stop(); const said = this.about ? `${this.about.split("\n").map((l) => "> " + l).join("\n")}\n\n${text}` : text;
      this.text.value = ""; this.files = []; this.about = ""; this.keep(); this.sentAt = performance.now(); this.with_(); this.o.typed?.(""); this.o.send({ text: said, files }); this.grow(); if (!coarse()) this.text.focus({ preventScroll: true });
    }
    end() { this.ear?.stop(); for (const u of this.urls || []) URL.revokeObjectURL(u); }
  }

  /* Back in a tab that nobody saw for a while: what came meanwhile gets the line "New". A talk has came and saw(). */
  const back = (talk) => { let away = 0; return () => { if (doc.hidden) { away = Date.now(); return; } if (away && Date.now() - away > 1000) talk.came = true; away = 0; talk.saw(); }; };

  /* A talk that is still coming. */
  const bones = () => h("div", { class: "ms-bones", role: "status", "aria-label": "Loading" }, [58, 82, 44, 70].map((w, i) => h("div", { class: "bone" + (i % 3 ? "" : " is-mine"), style: `width:${w}%` })));

  /* Your own words, or somebody else's: as they were typed, with what they answer set apart. A very long one is folded. */
  function mine(text) {
    const lines = String(text || "").split("\n"); let n = 0; while (n < lines.length && QUOTE.test(lines[n])) n++;
    const about = lines.slice(0, n).map((l) => l.replace(QUOTE, "")).join("\n").trim(), rest = lines.slice(n).join("\n").trim(), long = rest.length > 1200 || rest.split("\n").length > 16, body = h("div", { class: long ? "is-long" : null }, Co.linked(rest));
    return [about && h("blockquote", {}, about), rest && body, long && h("button", { type: "button", class: "plain say-all", onclick: (e) => { body.classList.remove("is-long"); e.currentTarget.remove(); } }, "Show all")];
  }

  Co.say = { rich, write, copy, back, bones, lost, online: now_, there, way, Drafts, Log, Live, Next, Box, steps, foot, mine, took, tool, put, fit, coarse, phone, viewer, can: (t) => BOXES.get(t)?.can() || [] };
})();

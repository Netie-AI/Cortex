"use strict";
/* Netie: its chats, the drafts it has ready, what it knows, its workflows and its instructions. Everybody is alone with it in one
   chat (thread "me"), and the server decides at each question which one that is: the one chat there is while nobody else can sign in,
   and from then on one of their own. Then the room of the company (no thread) is the room of everyone beside it.
   The server sends plain words. Everything goes in as text nodes; nothing here writes markup.
   Pages: #/netie, #/netie/known, #/netie/work, #/netie/rules, #/netie/limits, #/netie/t/<private thread>. */
(() => {
  const { h, svg, btn, link, api } = Co, Look = globalThis.Look || {};
  const YOU = "person", said = (t, a) => Co.said(t, a), enc = encodeURIComponent;
  const name = (w) => w === YOU || !w ? "You" : w;
  const when = (t) => { const d = Co.stamp(t); if (!d) return ""; const days = Co.daysFrom(Co.iso(d)); return days === 0 ? Co.clock(d) : days === -1 ? "Yesterday" : Co.niceDay(Co.iso(d)); };
  const date = (t) => { const d = Co.stamp(t); return d ? Co.niceDay(Co.iso(d)) : ""; };
  const clock = (t) => Co.clock(Co.stamp(t));
  const post = (path, json = {}, method = "POST") => api("/netie" + path, { method, json }), post_ = (path, json) => api(path, { method: "POST", json });
  const cap = (s) => s ? s.charAt(0).toUpperCase() + s.slice(1) : "";
  const tileOf = (state, size, live) => Look.face ? Look.face(state, { size, live }) : h("span", { class: "tile" });
  /* Six greens, blues and earths, dark enough for white letters. One person keeps one colour. */
  const HUES = ["#2f5d8a", "#7a4a86", "#8a4f14", "#4d6b1f", "#9b3b4a", "#3d5a63"];
  const face = (n) => h("span", { class: "nt-face", style: "--hue:" + HUES[[...n].reduce((s, c) => s + c.charCodeAt(0), 0) % HUES.length], "aria-hidden": "true" }, name(n).split(/\s+/).slice(0, 2).map((w) => w[0]).join(""));

  const fill = (el, ...kids) => { el.replaceChildren(); return Co.add(el, kids); };   /* leaves out what is not there */
  const isNum = (v) => /^-?[\d,]+(\.\d+)?$/.test(String(v).trim());
  const nice = (v) => isNum(v) && /^-?\d{4,}(\.\d+)?$/.test(v) ? v.replace(/^(-?\d+)/, (n) => Number(n).toLocaleString("en-GB")) : v;
  function paper(heads, rows, more) {
    const nums = heads.map((_, i) => rows.some((r) => r[i]) && rows.every((r) => !r[i] || isNum(r[i])));
    return h("div", { class: "nt-paper", tabindex: "0", role: "region", "aria-label": more?.label || "Table" }, h("table", { class: "grid" }, h("thead", {}, h("tr", {}, heads.map((c, i) => h("th", { class: nums[i] ? "num" : null, ...(more?.head?.(i) || {}) }, c)))), h("tbody", {}, rows.map((r) => h("tr", {}, r.map((v, i) => h("td", { class: nums[i] ? "num" : null }, nice(v))))))));
  }

  /* ---- the draft itself, as a picture of what is in the file ---- */
  function tableDraft(d, card) {
    let order = d.columns.map((_, i) => i);
    const box = h("div", {}), keep = h("div", { class: "nt-keep", hidden: true }, h("span", {}, "Keep the columns in this order?"), btn("Keep this order", () => card.send("change", { edit: { columns: order.map((i) => d.columns[i].key) } }), { class: "btn--main btn--small" }), btn("Put back", () => { order = d.columns.map((_, i) => i); draw(); }, { class: "btn--quiet btn--small" }));
    const shift = (at, to) => { if (to < 0 || to >= order.length || at === to) return; const [x] = order.splice(at, 1); order.splice(to, 0, x); draw(to); };
    let held = -1;
    function draw(focus) {
      const open = card.c.state === "ready", shown = d.rows.slice(0, card.all ? 40 : 6);
      box.replaceChildren(paper(order.map((i) => cap(d.columns[i].name)), shown.map((r) => order.map((i) => r[i])), { label: d.title, head: (at) => open ? { draggable: "true", tabindex: "0", class: undefined, title: "Drag to move, or Shift with an arrow key", "data-at": at, ondragstart: (e) => { held = at; e.dataTransfer.setData("text/plain", String(at)); }, ondragover: (e) => e.preventDefault(), ondrop: (e) => { e.preventDefault(); shift(held, at); }, onkeydown: (e) => { if (e.shiftKey && (e.key === "ArrowLeft" || e.key === "ArrowRight")) { e.preventDefault(); shift(at, at + (e.key === "ArrowLeft" ? -1 : 1)); } } } : {} }));
      box.querySelectorAll("th").forEach((th, i) => { if (isNum(shown[0]?.[order[i]])) th.classList.add("num"); });
      keep.hidden = order.every((v, i) => v === i); if (focus !== undefined) box.querySelector(`[data-at="${focus}"]`)?.focus();
    }
    draw();
    const rest = d.rows.length - Math.min(6, d.rows.length), inFile = d.in_file ?? d.total, n = (x) => x.toLocaleString("en-GB");
    return [box, d.total > d.rows.length && h("p", { class: "mute small" }, `${n(d.total)} rows in all. The first ${n(d.rows.length)} are here, and ${inFile >= d.total ? "all of them are" : `the first ${n(inFile)} are`} in the file.`), rest > 0 && !card.all && h("button", { type: "button", class: "plain small", onclick: (e) => { card.all = true; e.target.remove(); draw(); } }, `Show ${rest} more ${rest === 1 ? "row" : "rows"}`), keep];
  }
  /* A slide drawn small from its own words and figures: true content, not the exact look of the file. */
  function slide(s, i, n, big) {
    const parts = [s.kicker && h("p", { class: "nt-slide__k" }, s.kicker), h("h4", {}, s.title)];
    if (s.facts) parts.push(h("p", { class: "nt-slide__s" }, s.facts.join("   ")));
    if (s.kpis) parts.push(h("div", { class: "nt-slide__f" }, s.kpis.map((k) => h("div", {}, h("b", {}, k.value), h("span", {}, k.label)))));
    if (s.bars?.values.length > 1) { const top = Math.max(...s.bars.values.map(Math.abs), 1); parts.push(h("div", { class: "nt-slide__b", role: "img", "aria-label": s.bars.title }, s.bars.values.map((v, k) => h("i", { style: `height:${Math.max(3, Math.round(Math.abs(v) / top * 100))}%`, class: k === s.bars.values.length - 1 ? "is-last" : null })))); }
    if (s.points && !(s.kpis && s.bars)) parts.push(h("ul", {}, s.points.slice(0, big ? 5 : 4).map((p) => h("li", {}, h("b", {}, p.title), p.text && p.text !== p.title ? " " + p.text : ""))));
    if (s.table && !s.bars) parts.push(paper(s.table.columns, s.table.rows.slice(0, 5)));
    return h("figure", { class: `nt-slide nt-slide--${s.layout === "cover" ? "cover" : "in"}`, "aria-label": `Slide ${i + 1} of ${n}` }, h("div", { class: "nt-slide__in" }, parts), h("figcaption", {}, i + 1));
  }
  function slidesDraft(d) {
    const n = d.slides.length; let at = Math.min(1, n - 1);
    const stage = h("div", { class: "nt-stage" }), strip = h("div", { class: "nt-strip", role: "group", "aria-label": "Slides" });
    const show = (i) => { at = (i + n) % n; stage.replaceChildren(slide(d.slides[at], at, n, true)); strip.querySelectorAll("button").forEach((b, k) => b.setAttribute("aria-pressed", String(k === at))); };
    strip.append(...d.slides.map((s, i) => h("button", { type: "button", title: s.title, "aria-label": `Slide ${i + 1}: ${s.title}`, onclick: () => show(i) }, slide(s, i, n))));
    show(at); return h("div", { class: "nt-deck", onkeydown: (e) => { if (e.key === "ArrowRight" || e.key === "ArrowLeft") { e.preventDefault(); show(at + (e.key === "ArrowRight" ? 1 : -1)); strip.children[at].focus(); } } }, stage, strip);
  }
  /* The steps of a workflow as a line map: a stop for each step, a line for each thing passed on. */
  function lineMap(p) {
    const box = h("div", { class: "nt-map", role: "group", "aria-label": "Steps" }), wires = svg("svg", { "aria-hidden": "true" }), n = Math.max(...p.nodes.map((x) => x.layer)) + 1;
    const lane = new Map(), byLayer = new Map(); for (const x of p.nodes) { const row = byLayer.get(x.layer) || 0; lane.set(x.id, row); byLayer.set(x.layer, row + 1); }
    const most = Math.max(...byLayer.values()), KIND = (x) => x.gives === "draft" ? "make" : x.does.startsWith("read") ? "read" : "do";
    const stops = new Map(p.nodes.map((x) => [x.id, h("div", { class: "nt-stop nt-stop--" + KIND(x) }, h("i"), h("span", {}, x.text))]));
    box.append(wires, ...stops.values());
    const draw = () => {
      const w = box.clientWidth; if (!w) return; const tall = w < 620 || w / n < 150, at = new Map();
      box.classList.toggle("is-tall", tall);
      if (tall) { let y = 14; for (const x of p.nodes) { const el = stops.get(x.id), l = 9 + lane.get(x.id) * 20; at.set(x.id, [l, y]); el.style.width = `${w - l + 9}px`; el.style.setProperty("--in", (9 + (most - 1 - lane.get(x.id)) * 20) + "px"); y += Math.max(el.offsetHeight, 18) + 26; } }
      else for (const x of p.nodes) { const m = byLayer.get(x.layer); at.set(x.id, [9 + x.layer * (w / n), 14 + (lane.get(x.id) + (most - m) / 2) * 84]); }
      for (const x of p.nodes) { const [l, t] = at.get(x.id), el = stops.get(x.id); el.style.transform = `translate(${l - 9}px, ${t - 9}px)`; el.style.width = tall ? `${w - l + 9}px` : `${w / n - 14}px`; el.style.setProperty("--in", (tall ? 9 + (most - 1 - lane.get(x.id)) * 20 : 0) + "px"); }
      const high = Math.max(...p.nodes.map((x) => at.get(x.id)[1] + stops.get(x.id).offsetHeight)); box.style.height = high + "px";
      wires.setAttribute("viewBox", `0 0 ${w} ${high}`); wires.setAttribute("width", w); wires.setAttribute("height", high);
      wires.replaceChildren(...p.links.map((l) => { const [x1, y1] = at.get(l.from), [x2, y2] = at.get(l.to); return svg("path", { d: tall ? `M${x1} ${y1}C${x1} ${y2 - 18} ${x2} ${y1 + 18} ${x2} ${y2}` : `M${x1} ${y1}H${x2 - 74}C${x2 - 34} ${y1} ${x2 - 40} ${y2} ${x2} ${y2}` }); }));
    };
    new ResizeObserver(draw).observe(box); return box;
  }
  function draftBody(d, card) {
    if (d.form === "table") return tableDraft(d, card);
    if (d.form === "slides") return slidesDraft(d);
    if (d.form === "steps") return [lineMap(d), h("p", { class: "nt-when" }, d.when)];
    if (d.form === "email") return h("div", { class: "nt-letter" }, h("p", {}, h("span", {}, "To"), d.to || "No address on record"), h("p", {}, h("span", {}, "Subject"), h("b", {}, d.subject)), h("div", {}, d.body));
    if (d.parts) return d.parts.map((p) => h("section", {}, h("h4", {}, p.title), draftBody(p, card)));
    if (d.form === "text") return h("div", { class: "nt-letter" }, h("div", {}, d.text));
    if (d.form === "note") return h("blockquote", { class: "nt-quote" }, d.text);
    if (d.form === "page") return h("div", { class: "nt-diff" }, d.gone.map((t) => h("p", { class: "is-gone" }, h("span", { class: "sr" }, "Gone: "), t)), d.added.map((t) => h("p", { class: "is-new" }, h("span", { class: "sr" }, "New: "), t)), d.more > 0 && h("p", { class: "mute small" }, `${d.more} more lines changed.`));
    return null;
  }

  const GOOD = { routine: "Yes, prepare it for me", note: "Yes, keep it", watch: "Seen" }, NO = { note: "No, forget it", routine: "No, I will do it" };
  const HINT = { table: "Reorder level first. Leave out the branch.", slides: "Shorter titles", steps: "At 7:45, only on Mondays", email: "", note: "Write it the right way", text: "Shorter, and say who to call" };
  const WHERE = { workflow: "workflow", routine: "suggestion", note: "question", watch: "page you watch" };

  /* One draft in the talk: why now, the draft, what it is based on, and the three answers. */
  class Card {
    constructor(c, done, small) { this.c = c; this.done = done; this.small = small; this.el = h("article", { class: "nt-card", id: "card-" + c.id, "data-m": "c" + c.id, "aria-label": c.title }); this.draw(); }
    async send(answer, more = {}) {
      this.el.classList.add("is-busy"); this.el.querySelectorAll("button").forEach((b) => { b.disabled = true; });
      const got = await Co.act(() => post(`/cards/${this.c.id}/answer`, { answer, ...more }));
      this.el.classList.remove("is-busy"); if (!got) { this.draw(); return; }
      this.c = got; this.wide = false; this.draw(); if (got.state !== "ready" && answer !== "change" && got.said) said(got.said); this.done?.(got);
    }
    draw() {
      const c = this.c, d = c.draft, open = c.state === "ready";
      this.el.dataset.state = c.state; this.el.dataset.form = d?.form || "";
      const uses = c.used.length > 0 && h("p", { class: "nt-uses" }, "Made the way you like it: ", c.used.map((u, i) => [i > 0 && ", ", h("b", {}, u.text), ` (${name(u.by)}, ${date(u.at)})`]));
      const foot = h("p", { class: "nt-based" }, d?.source ? `From ${d.source}. ` : c.based.length ? `From ${c.based.join(", ")}. ` : "", c.notes.join(" "));
      if (!open && !this.wide) {
        const words = { good: c.kind === "routine" ? "is on" : c.kind === "note" ? "Kept" : "Good", refused: "Not used", passed: "No answer, so nothing was kept or learned", held: "Not shown: " + c.reasons.join(" "), failed: "Could not be prepared: " + c.reasons.join(" ") }[c.state] || c.state;
        fill(this.el, h("p", { class: "nt-over" }, h("b", {}, c.title), " ", h("span", {}, c.kind === "routine" && c.state === "good" ? "is on. " + (c.said || "") : c.ended_by ? `${words}, said ${name(c.ended_by).replace("You", "you")}${c.said && c.state !== "good" && !/^Not used/.test(c.said) ? ". " + c.said : ""}` : words), d?.file && c.state === "good" && link("Open the file", d.file.url, "plain"), d && h("button", { type: "button", class: "plain", onclick: () => { this.wide = true; this.draw(); } }, "Show")));
        return;
      }
      const words = h("textarea", { class: "input", rows: 2, maxlength: 1000, placeholder: HINT[d?.form] || "", "aria-label": "What to change", onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); tell.requestSubmit(); } if (e.key === "Escape") swap(false); } });
      const tell = h("form", { class: "nt-tell", hidden: true, onsubmit: (e) => { e.preventDefault(); if (words.value.trim()) this.send("change", { words: words.value.trim() }); } }, words, h("div", {}, h("button", { type: "submit", class: "btn btn--main" }, "Change it"), btn("Cancel", () => swap(false), { class: "btn--quiet" })));
      const acts = open && !Co.say.viewer() && h("div", { class: "nt-acts" }, btn(GOOD[c.kind] || "Good", () => this.send("good"), { class: "btn--main" }), c.kind !== "watch" && btn("Change something", () => swap(true)), c.kind !== "watch" && btn(NO[c.kind] || "Not this", () => this.send("no"), { class: "btn--quiet" }), d?.file && link("Open the file", d.file.url, "btn btn--quiet far"));
      const swap = (on) => { tell.hidden = !on; acts.hidden = on; if (on) { words.focus({ preventScroll: true }); tell.scrollIntoView({ block: "nearest", behavior: Look.calm?.() ? "auto" : "smooth" }); } };
      fill(this.el,
        h("header", {}, h("h3", {}, c.title), h("p", {}, Co.linked(c.why), c.private && " Only you see this.")),
        c.changed > 0 && c.said && h("p", { class: "nt-now", role: "status" }, c.said + "."), !c.changed && c.said && open && h("p", { class: "nt-now is-ask", role: "status" }, c.said),
        h("div", { class: "nt-draft" }, d && draftBody(d, this)), uses, foot, acts, tell, !open && btn("Hide", () => { this.wide = false; this.draw(); }, { class: "btn--quiet btn--small" }));
    }
  }

  let ownN = 0;
  /* ---- the talk: my own chat, the room, a private thread, or the dock. One class, two sizes. Its parts are those of every chat (co-say.js) ---- */
  class Talk {
    constructor({ thread = "", small = false } = {}) {
      const T = Co.say, key = !thread ? "netie/all" : thread === "me" ? "netie" : "netie/t/" + thread; Object.assign(this, { T, key, thread, small, lines: new Map(), cards: new Map(), view: null, own: [], words: "", mark: "", came: false });
      this.log = new T.Log({ cls: "nt-log", label: this.title, end: () => this.saw() });
      this.next = new T.Next({ base: () => "/bots/" + enc(this.view.space_id), busy: () => this.busy, back: (t) => this.write.fill(t, { add: true }), told: () => this.load().catch(() => {}) });
      this.write = new T.Box({ key, k: small ? "dock-say" : "room-say", cls: "nt-write", place: this.hint, next: this.next, send: (m) => this.send(m), works: () => this.busy && !!(this.view?.run_id || this.own.some((m) => m.asks)), stop: () => this.halt(), can: () => this.can() });
      this.el = h("section", { class: "nt-talk" + (small ? " nt-talk--small" : "") }, this.log.el, h("div", { class: "nt-foot" }, this.next.el, this.write.el)); Look.onMenu(this.log.in, (el) => el.menu?.(), "[data-say]");
    }
    get say() { return this.write.text; }
    /* The room of everyone: people write to each other, and Netie answers when it is asked. */
    get all() { return !this.thread; }
    get title() { return this.all ? "Everyone" : "Only you and Netie"; }
    get hint() { return this.all && !this.small ? `${this.T.phone() ? "To" : "Write to"} everyone, @Netie to ask` : this.small ? "Ask Netie" : "Write to Netie"; }
    /* Several people write here, or did, so each line says whose it is. */
    get many() { const v = this.view; return this.all || !!v && !v.private && v.messages.some((m) => m.kind === "person" && !m.me); }
    get busy() { return !!(this.view?.doing || this.own.some((m) => m.asks && (m.state === "sending" || m.state === "sent"))) && !this.halted; }
    can() { return [Co.jobs && { title: "Make a job", what: "A plan first, then a few helpers at once", icon: "board", run: () => { const t = this.say.value.replace(/^\/\S*\s*/, ""); this.write.fill(""); Co.jobs.make(t, { room: this.view?.space_id || "" }); } }].filter(Boolean); }
    /* One reading at a time. Who asks while one runs gets the next one: it holds what is true from now on, and nobody goes on without a room. */
    load() { return this.busy_ ? this.next_ ??= this.busy_.catch(() => {}).then(() => { this.next_ = null; return this.load(); }) : this.busy_ = this.read().finally(() => { this.busy_ = null; }); }
    async read() {
      try {
        const v = await api("/netie/room" + (this.thread ? "?thread=" + enc(this.thread) : ""), this.view ? { cache: "no-store" } : {}), other = this.view && this.view.space_id !== v.space_id; who(v.several, this);
        if (other) { this.lines.clear(); this.cards.clear(); this.view = null; }   /* somebody else came, so "me" is a chat of my own now, or the last one left */
        const had = this.view, knew = new Set((had?.messages || []).map((m) => m.id)), fresh = v.messages.filter((m) => m.kind !== "note" && !m.me && (had ? !knew.has(m.id) : v.seen && m.seq > v.seen)); this.view = v; if (!v.doing) this.words = ""; this.say.placeholder = this.hint; this.log.box.setAttribute("aria-label", this.title); if (this.off && (other || !had)) this.hear();   /* opened without a line it listened before it knew the room */
        if (fresh.length && !this.mark && (!had || this.came || document.hidden || !(this.log.pinned || this.log.waits))) this.mark = fresh[0].id; this.came = false; if (had && !this.log.pinned) this.log.fresh += fresh.length; this.draw();
        if (!had) { const at = this.mark && this.lines.get("new")?.el; if (at && !this.small) this.log.show(at); else this.log.follow(); } else if (fresh.length && this.log.pinned) { this.log.tail = (this.mark === fresh[0].id && !this.small && this.lines.get("new") || this.lines.get(fresh[0].id))?.el; this.log.settle(); } this.changed?.(v); this.saw();
      } catch (e) { if (!this.view) throw e; }
    }
    saw() { const v = this.view; if (!v || document.hidden || !this.log.box.isConnected || !(this.log.pinned || this.log.atEnd()) || (this.told || 0) >= v.seq || v.seen >= v.seq || this.T.viewer()) return; this.told = v.seq; post_(`/bots/${enc(v.space_id)}/seen`, { seq: v.seq }).catch(() => {}); }
    show(id) { const el = document.getElementById(id)?.closest(".say-in > *"); if (el) this.log.show(el); }
    line(m, before, last) {
      const near = before && before.who === m.who && before.kind === m.kind && Co.stamp(m.at) - Co.stamp(before.at) < 3e5, many = this.many, T = this.T, el = h("div", { "data-say": "" }), can = !T.viewer();
      if (m.kind === "note") return h("p", { class: "ms-mid ms-over" }, m.text);
      const acts = () => [{ icon: "copy", text: "Copy", run: (t) => T.copy(t || m.text) }, can && { icon: "answer", text: "Answer this", run: (t) => this.write.quote(t || (m.text.length > 320 ? m.text.slice(0, 300) + " ..." : m.text)) }, can && m.quiet && m.me && !last && { icon: "netie", text: "Ask Netie", run: () => this.ask(m) }, can && Co.jobs && { icon: "board", text: "Make it a job", far: true, run: (t) => Co.jobs.make(t || m.text, { room: this.view?.space_id || "" }) }, can && m.kind === "netie" && Co.skills?.fromJob && { icon: "skills", text: "Do it like this every time", far: true, run: () => Co.skills.fromJob(this.view.space_id, m.id) }].filter(Boolean);
      const noted = (m.noted || []).map((k) => h("p", { class: "nt-noted" }, this.view.private ? "Netie remembers for you: " : "Netie will remember: ", h("b", {}, k.text), " ", h("button", { type: "button", class: "plain", onclick: () => Co.act(async () => { await post(`/known/${k.id}/undo`); said("Taken out again"); this.load(); }) }, "Undo"))), foot = T.foot(Co.stamp(m.at), acts, el);
      const files = (m.files || []).map((f) => link("Open the file", f, "btn btn--small")), head = many && !m.me && !near && h("p", { class: "nt-m__h" }, h("b", {}, m.kind === "netie" ? "Netie" : name(m.who)));
      el.className = "nt-m" + (m.kind === "netie" ? " nt-m--netie" : m.me ? " nt-m--me" : "") + (near ? " is-near" : "") + (many || m.me ? "" : " is-bare");
      if (m.kind === "netie") return Co.add(el, [many && (near ? h("i") : tileOf("still", 26)), h("div", {}, head, T.steps(m.did, m.seconds), h("div", { class: "ms-said__t" }, T.rich(m.text)), files.length > 0 && h("div", { class: "acts" }, files), Co.suite.dms(m.asked || []), foot, !this.small && Co.skills?.under(this.view?.space_id, m.id))]);
      return Co.add(el, [m.me ? null : near ? h("i") : face(m.who), h("div", {}, head, m.text && h("div", { class: "nt-m__t" }, T.mine(m.text)), m.sent?.length > 0 && h("p", { class: "nt-files" }, m.sent.map((f) => f.id ? h("a", { class: "nt-file", href: "#/docs/file/" + enc(f.id) }, Look.icon("file"), f.name) : f.path ? h("button", { type: "button", class: "nt-file", onclick: () => Co.act(() => Co.chat.openFile(this.view.space_id, f)) }, Look.icon("file"), f.name) : h("span", { class: "nt-file" }, f.name))), can && m.me && (m.waits ? h("p", { class: "nt-m__s" }, "Netie reads it next") : last && m.quiet && h("p", { class: "nt-m__s" }, h("button", { type: "button", class: "plain", onclick: (e) => { e.currentTarget.disabled = true; this.ask(m); } }, "Ask Netie"))), foot, noted)]);
    }
    /* Netie stayed out of a line of mine in the room of everyone. One press asks it, and the line stays where it is. */
    async ask(m) { await Co.act(async () => { const got = await post("/room/ask", { id: m.id }); if (got.problem) said(got.problem); }); this.log.follow(); await this.load().catch(() => {}); }
    /* What a file without words says. */
    get bare() { return this.all ? "Please look at this." : "Netie, please look at this."; }
    /* A message is on screen before the server has it: "Sending", then "Sent", or why not and a way to try again. */
    ours(m) { return this.keep(m.id, m.state + m.why + !!m.lost, () => h("div", { class: "nt-m nt-m--me is-" + (m.lost ? "lost" : m.state) }, h("div", {}, h("div", { class: "nt-m__t" }, this.T.mine(m.text || this.bare)), m.files.length > 0 && h("p", { class: "nt-m__s" }, m.files.map((f) => f.name).join(", ")), h("p", { class: "nt-m__s", role: "status" }, this.T.way(m, this))))); }
    has(m) { const v = this.view; return this.T.there(m, [...v.messages.filter((x) => x.me), ...v.next.filter((x) => !x.by)]); }
    draw() {
      if (!this.view) { this.log.put(this.own.length ? this.own.map((m) => this.ours(m)) : [this.keep("bones", "", this.T.bones)]); return; } const v = this.view, list = [...v.messages.map((m) => ({ at: +Co.stamp(m.at), m })), ...v.cards.map((c) => ({ at: +Co.stamp(c.shown_at), c })), ...(Co.questionCard ? v.questions || [] : []).map((q) => ({ at: +Co.stamp(q.asked_at), q }))].sort((a, b) => a.at - b.at), out = []; let before = null, day = "", last = null; this.write.draw();
      const tail = this.small ? list.slice(-14) : list, whose = this.many, newest = [...v.messages].reverse().find((m) => m.me)?.id;
      for (const x of tail) {
        const d = Co.iso(new Date(x.at)); if (d !== day && !this.small) { day = d; out.push(this.keep("d" + d, d + Co.iso(), () => h("p", { class: "ms-mid ms-day" }, Co.daysFrom(d) === 0 ? "Today" : Co.daysFrom(d) === -1 ? "Yesterday" : Co.niceDay(d, true)))); before = null; }
        if (x.c) { const old = this.cards.get(x.c.id); if (!old) this.cards.set(x.c.id, new Card(x.c, () => this.load(), this.small)); else if (JSON.stringify(old.c) !== JSON.stringify(x.c) && !old.el.contains(document.activeElement)) { old.c = x.c; old.draw(); } out.push(this.wrap(x.c.id)); before = null; }
        else if (x.q) { out.push(this.keep("q" + x.q.id, x.q.state + !!x.q.result + x.q.told, () => h("div", { class: "nt-m nt-m--netie nt-m--card is-bare" }, Co.questionCard(x.q, () => this.load())))); before = null; }
        else { if (this.mark === x.m.id && !this.small) { out.push(this.keep("new", this.mark, () => h("p", { class: "ms-new" }, h("span", {}, "New")))); before = null; } const prior = before, el = this.keep(x.m.id, JSON.stringify([x.m, prior?.id, whose, x.m.id === newest]), () => this.line(x.m, prior, x.m.id === newest)); if (x.m.kind === "netie") last = el; out.push(el); before = x.m; }
      }
      const mine = this.own.filter((m) => !(m.sent && (v.messages.some((x) => x.id === m.sent) || v.next.some((x) => x.id === m.sent)))), talk = mine.filter((m) => !m.next);
      for (const m of this.own) if (m.sent && this.lines.has(m.id) && this.lines.has(m.sent)) { this.log.swap(this.lines.get(m.id).el, this.lines.get(m.sent).el); this.lines.delete(m.id); }
      if (!list.length && !talk.length && !v.asks.length && !v.doing) out.push(this.hello());
      for (const m of talk) out.push(this.ours(m));
      /* What is being done now, the steps behind a press, and the words as they come. */
      if (this.busy || v.doing) out.push(this.now());
      for (const a of v.asks) out.push(this.keep("ask" + a.id, JSON.stringify(a), () => h("div", { class: "nt-m nt-m--card is-bare" }, Co.approvalCard(a, () => this.load().catch(() => {}), { space: v.space_id }))));
      if (last !== this.last) { this.last?.classList.remove("is-last"); last?.classList.add("is-last"); this.last = last; }
      this.log.put(out); this.next.draw([...v.next, ...mine.filter((m) => m.next).map((m) => ({ id: m.id, text: m.text || this.bare, files: m.files.map((f) => ({ name: f.name })), by: "", state: m.state }))]); this.drawn?.();
    }
    now() {
      const v = this.view; this.live ||= new this.T.Live({ cls: "nt-m nt-m--netie nt-doing", face: tileOf("thinking", 22), mate: (t) => Look.who(t, { size: 20, look: "down" }) });
      this.live.set({ text: this.halted ? "Stopping" : v.doing || "Netie is reading it", did: v.doing ? v.steps || [] : [], elapsed: v.doing ? v.elapsed : 0, waits: v.asks.length > 0, words: this.words, team: v.helpers.map((x) => ({ ...x, now: "" })) }); this.live.face.set?.(v.asks.length ? "ready" : "thinking"); return this.live.el;
    }
    keep(id, was, make) { const old = this.lines.get(id); if (old && old.was === was) return old.el; const el = make(); if (old) this.log.swap(old.el, el); this.lines.set(id, { was, el }); return el; }
    wrap(id) { const k = "w" + id; return this.keep(k, k, () => h("div", { class: "nt-m nt-m--netie nt-m--card is-bare" }, this.cards.get(id).el)); }
    /* Nothing was said yet: what Netie can do with what is here now, one press each. With nothing to work on there is nothing to suggest. */
    hello() {
      return this.keep("hello", this.title, () => {
        const personal = Co.edition === "personal", ideas = h("div", { class: "ms-ideas" }), show = (xs) => ideas.replaceChildren(...xs.map((x) => h("button", { type: "button", onclick: () => this.send({ text: x.text, files: [] }) }, Look.icon(x.icon), h("span", {}, h("b", {}, x.text), x.from && h("small", {}, x.from)), Look.icon("send"))));
        if (!this.small && !this.all && !this.T.viewer()) { if (personal) show([["Help me plan today", "date"], ["Add a task for tomorrow", "tasks"], ["Write a note from what I say next", "note"]].map(([text, icon]) => ({ text, icon }))); else { let tries = 0; const ask = async () => { const got = await api(`/bots/${enc(this.view.space_id)}/ideas`).catch(() => ({ ideas: [] })); show(got.ideas); if (got.soon && tries++ < 6 && !this.view.messages.length) setTimeout(ask, 1500 + tries * 700); }; ask(); } }
        return h("div", { class: "ms-hello" }, this.all ? h("span", { class: "ms-all ms-all--big" }, Look.icon("helpers")) : tileOf("still", 44), h("h3", {}, this.all ? "Everyone reads this" : this.small || this.view.own ? "What do you need?" : this.view.private ? "Only you and Netie are here" : personal ? "What is on your mind?" : "What should we start with?"), h("p", { class: "mute" }, this.all ? "Write to the people here. Netie answers when you name it." : this.view.own ? "Only you see this chat. Netie never sends anything by itself." : this.view.private ? "What you write here goes to others only when you say yes to it." : personal ? "Ask, plan or note something down. Netie never sends anything by itself." : "Netie prepares work it has seen you do, and never sends anything by itself."), ideas);
      });
    }
    about(c) { this.where = c?.name ? { kind: c.kind, name: c.name, id: c.id } : null; }
    send({ text, files }) {
      const m = { id: "own" + ++ownN, text, files, where: this.where, state: "", why: "", names: [] }; m.asks = !this.all || /\bnetie\b/i.test(text); m.knew = this.view && new Set([...this.view.messages, ...this.view.next].map((x) => x.id)); this.mark = ""; this.own.push(m); return this.give(m, true);
    }
    async give(m, first) {
      m.lost = this.own.slice(0, this.own.indexOf(m)).some((x) => x.lost); m.next = !m.lost && this.busy && m.asks; this.halted = false; m.state = m.lost ? "failed" : "sending"; m.why = ""; this.draw();
      if (first) { if (this.lines.has(m.id)) this.log.lead(this.lines.get(m.id).el); else this.log.follow(); } if (m.lost) { this.T.lost(this, true); return; }
      try {
        let text = m.text; if (!this.view) await this.load();
        for (const f of m.files.slice(m.names.length)) m.names.push((await api(`/bots/${enc(this.view.space_id)}/files?name=${enc(f.name)}${this.all || this.view.private ? "" : "&alone=true"}`, { method: "POST", body: f })).path);
        if (m.names.length) text = `${text || this.bare}\n\nFiles: ${m.names.join(", ")}`;
        if (m.where) text += `\n\n(About ${m.where.name}${m.where.id ? ", " + m.where.id : ""})`;
        const got = await post("/room", { text, thread: this.thread }); m.state = "sent"; m.sent = got.id; m.asks = got.answering; this.draw();
        if (got.refused.length) said(`Not remembered. ${got.refused[0]} Your message still stands here.`); else if (got.problem) said(got.problem);
        await this.load().catch(() => {}); if (this.halted && this.view?.run_id) await this.halt(); this.own = this.own.filter((x) => x !== m); this.draw();
      } catch (e) { if (m.state === "sent") { this.own = this.own.filter((x) => x !== m); this.draw(); return; } if (e.status === 409 && !m.again) { m.again = true; m.names = []; await this.load().catch(() => {}); return this.give(m); }   /* somebody came while a file was on its way: it goes to the chat that is mine alone */
        m.state = "failed"; m.next = false; m.lost = e.status === 0; m.why = e.message; this.draw(); if (m.lost) this.T.lost(this); }
    }
    async halt() { const id = this.view?.run_id; this.halted = true; this.draw(); if (!id) return; try { await api(`/runs/${enc(id)}/cancel`, { json: {} }); } catch (e) { said(e.message); } await this.load(); this.halted = false; this.draw(); }
    hear() { this.off?.(); const space_ = this.view?.space_id; this.off = live.on(Object.assign(() => this.load().catch(() => {}), { space: space_, words: (space, t) => { if (space !== this.view?.space_id || !this.view.doing) return; this.words += t; this.paint ||= requestAnimationFrame(() => { this.paint = 0; if (this.live?.el.isConnected) this.now(); }); }, spoke: (space) => { if (space === this.view?.space_id) this.words = ""; } }), space_, this.view?.seq); }
    start() { this.hear(); this.beat = setInterval(() => { if (!document.hidden && this.view?.doing) this.load().catch(() => {}); }, 1500); this.look = this.T.back(this); document.addEventListener("visibilitychange", this.look); }
    /* Left, not thrown away: it is there at once the next time, where you were in it. */
    end() { this.off?.(); this.off = null; clearInterval(this.beat); document.removeEventListener("visibilitychange", this.look); this.write.end(); this.log.leave(); this.mark = ""; }
    come() { this.write.same(); this.draw(); if (!this.view) return; this.came = true; this.log.come(); }
  }

  /* One line for each of Netie's chats, shared by the page, the dock and the tile. It is a bell, and it brings the words of an answer as
     they come. My own chat and the room are heard all the time, a private thread while it is open. */
  const live = (() => {
    const ears = new Set(), lines = new Map(), stay = new Set(), rang = new Set(); let wait = 0;
    const ring = (space) => { rang.add(space); if (wait) return; wait = setTimeout(() => { const now = new Set(rang); wait = 0; rang.clear(); for (const f of [...ears]) if (!f.space || now.has(f.space)) f(); }, 250); };
    /* What was said after the chat was read (seq) and before the line stood was heard by nobody. The server says when there is something
       newer, and when the line took a while the chat is read once more, for what is no message. */
    const listen = (space, seq) => { const born = performance.now(), s = Co.stream(`/crew/spaces/${enc(space)}/events` + Co.qs({ since: seq })); s.onopen = (e) => { if (!e.data && performance.now() - born > 200) ring(space); }; for (const e of ["message", "agent", "run", "netie", "confirm", "question", "read", "resync"]) s.addEventListener(e, () => { if (e === "message") for (const f of ears) f.spoke?.(space); ring(space); }); s.addEventListener("delta", (e) => { const t = JSON.parse(e.data).text || ""; for (const f of ears) f.words?.(space, t); }); return s; };
    const open = (space, seq) => { if (space && !lines.has(space)) lines.set(space, listen(space, seq)); };
    const on = (f, space, seq) => { open(space, seq); ears.add(f); return () => { ears.delete(f); if (space && !stay.has(space) && ![...ears].some((x) => x.space === space)) { lines.get(space)?.close(); lines.delete(space); } }; };
    return { ears, on, open(space, seq) { if (space) stay.add(space); open(space, seq); } };
  })();

  /* ---- the pages under Netie ---- */
  const TABS = [["", "Chat"], ["work", "Workflows"], ["known", "What it knows"], ["rules", "Instructions"], ["limits", "Limits"]];
  const tabs = (now) => Co.tabs("Netie", TABS.map(([k, t]) => [k, t, "#/" + (k ? "netie/" + k : "messages/netie/me")]), now);
  const top = (now, ...more) => h("header", { class: "nt-top" }, tabs(now), more);
  /* On a phone the tabs scroll sideways: the one that is open must be in sight. */
  new MutationObserver(() => { const t = document.querySelector(".nt-top .switch"), a = t?.querySelector("[aria-current]"); if (a && t.scrollWidth > t.clientWidth && !t.dataset.set) { t.dataset.set = "1"; t.scrollLeft = a.offsetLeft - t.offsetLeft - 60; } }).observe(document.documentElement, { childList: true, subtree: true });
  const again = () => Co.refresh();
  const change = (fn, words) => Co.act(async () => { const r = await fn(); if (words) said(words); await again(); return r; });
  const send = (box, fn, words) => { const text = box.value.trim(); if (!text) return; const back = Co.sent(box); change(() => fn(text).catch((x) => { back(); throw x; }), words); };

  const KIND = { fact: ["About the company", "Where the warehouse is, when you close, what you sell"], person: ["Who does what", "Ben looks after the stock"], word: ["Words you use", "PO means purchase order"], preference: ["How people like it", "Amounts in RM first"] };
  async function knownPage(el, r) {
    const old = r.q.get("old") === "1", got = await api("/netie/known" + (old ? "?old=true" : "")), all = got.items, now = all.filter((k) => k.state === "live");
    const input = h("input", { class: "input", "data-k": "teach", maxlength: 400, placeholder: "Ben Ooi looks after the stock", "aria-label": "Tell Netie something" });
    const STATE = { replaced: "replaced", removed: "taken out", undone: "undone" };
    const row = (k) => {
      const text = h("span", { class: "nt-k__t" }, k.about && k.kind === "preference" && h("b", {}, name(k.about) + ": "), k.text), past = k.state !== "live", shaped = k.kind === "preference" && k.value !== null && k.value !== k.text;   /* a setting: give it anew on a draft */
      const fix = () => Look.edit ? Look.edit(text, { value: k.text, label: "Correct this", max: 400, save: (v) => change(() => post("/known/" + k.id, { text: v }, "PATCH"), "Corrected") }) : null;
      return h("li", { class: "nt-k" + (past ? " is-past" : ""), "data-m": "k" + k.id }, h("div", {}, text, h("small", {}, [past ? cap(STATE[k.state] || k.state) + (k.ended_by ? ` by ${name(k.ended_by).replace("You", "you")}, ${date(k.ended_at)}` : "") : `${name(k.by)} ${k.from === "an answer to a card" ? "said so on a draft" : k.from}, ${date(k.at)}`, k.scope_name && `for ${k.scope_name}`, k.private && "only you see this", k.was && !past && `before: ${k.was}`].filter(Boolean).map(cap).join(". "))),
        h("div", { class: "nt-k__do" }, past ? btn("Put back", () => change(() => post(`/known/${k.id}/undo`), "Put back"), { class: "btn--small btn--quiet" }) : [!k.private && !shaped && btn("Correct", fix, { class: "btn--small btn--quiet" }), btn("Take out", () => Co.act(async () => { await api("/netie/known/" + k.id, { method: "DELETE" }); said("Taken out", { text: "Undo", run: () => change(() => post(`/known/${k.id}/undo`)) }); await again(); }), { class: "btn--small btn--quiet" })]));
    };
    el.append(top("known"), h("div", { class: "nt-doc" }, Co.head("What Netie knows", "Everything here was said by a person. Correct it or take it out, and the next draft follows."),
      h("form", { class: "quick", onsubmit: (e) => { e.preventDefault(); send(input, (text) => post("/known", { text }), "Netie will remember that"); } }, input, h("button", { type: "submit", class: "btn btn--main" }, "Remember")),
      Object.entries(KIND).map(([k, [head, hint]]) => { const mine = all.filter((x) => x.kind === k); return h("section", { class: "part" }, h("h2", {}, head), mine.length ? h("ul", { class: "nt-list" }, mine.map(row)) : h("p", { class: "mute nt-hint" }, `Nothing yet. For example: ${hint}.`)); }),
      h("p", { class: "nt-end" }, h("button", { type: "button", class: "plain", onclick: () => Co.setFilter({ old: old ? "" : "1" }) }, old ? "Hide what was replaced" : "Show what was replaced"), now.length > 0 && h("span", { class: "mute" }, " Passwords, keys, health and private life are never kept."))));
  }

  async function workPage(el) {
    const got = await api("/netie/routines");
    const flow = (f) => {
      const words = h("input", { class: "input", maxlength: 600, "data-k": "w" + f.id, placeholder: "At 7:45, only on Mondays", "aria-label": "Change " + f.name });
      const p = f.proposal, keep = (yes) => change(() => post(`/routines/${f.id}/versions/${p.version}`, { yes }), yes ? "Changed" : "Left as it was");
      return h("section", { class: "nt-flow" + (f.on ? "" : " is-off"), "data-m": "f" + f.id },
        h("header", {}, h("div", {}, h("h2", {}, f.name), h("p", { class: "mute" }, f.on ? f.picture.when : "Off", f.on && f.next && `. Next on ${date(f.next)}`)), h("div", { class: "acts" }, btn("Prepare it now", () => change(async () => { const c = await post(`/routines/${f.id}/run`); if (c.state !== "ready") throw new Error("Not shown. " + c.reasons.join(" ")); }, "Ready in Chat"), { disabled: !f.on }), btn(f.on ? "Turn off" : "Turn on", () => change(() => post("/routines/" + f.id, { on: !f.on }, "PATCH")), { class: f.on ? "btn--quiet" : "btn--main" }))),
        lineMap(f.picture),
        p && h("div", { class: "nt-offer" }, h("h3", {}, "Your change"), h("ul", {}, p.changed.map((x) => h("li", {}, x))), h("div", { class: "acts" }, btn("Keep the change", () => keep(true), { class: "btn--main" }), btn("Leave it as it was", () => keep(false), { class: "btn--quiet" }))),
        f.preferences.length > 0 && h("p", { class: "nt-uses" }, "Learned from your answers: ", f.preferences.map((k, i) => [i > 0 && ", ", h("b", {}, k.text), ` (${date(k.at)})`])),
        h("form", { class: "quick", onsubmit: (e) => { e.preventDefault(); send(words, (text) => post("/routines/" + f.id, { words: text }, "PATCH")); } }, words, h("button", { type: "submit", class: "btn" }, "Change in words")),
        h("details", { class: "nt-past" }, h("summary", {}, `Version ${f.version} of ${f.versions.length}, ${f.runs.length ? Co.some(f.runs.length, "run") : "not run yet"}`),
          h("ul", { class: "nt-list" }, f.versions.map((v) => h("li", { class: "nt-k" }, h("div", {}, h("span", {}, `Version ${v.version}: ${v.changed.join(". ")}`), h("small", {}, `${name(v.by)}, ${date(v.at)}${v.state === "live" ? ". In use" : v.state === "refused" ? ". Not kept" : ""}`)), h("div", { class: "nt-k__do" }, v.state === "old" && btn("Use this one", () => change(() => post(`/routines/${f.id}/versions/${v.version}`, { yes: true }), "Back to version " + v.version), { class: "btn--small btn--quiet" }))))),
          f.runs.length > 0 && Co.table(["When", "Version", "Started", "Result"], f.runs.slice(0, 8).map((x) => [`${date(x.at)}, ${Co.clock(Co.stamp(x.at))}`, String(x.version), cap(x.why), { ready: "Shown", held: "Not shown, the check failed", failed: "Could not be prepared" }[x.result] || x.result]))));
    };
    el.append(top("work"), h("div", { class: "nt-doc nt-doc--wide" }, Co.head("Workflows", "Work Netie prepares for you, built from what you do. Each one ends in a draft that waits for your answer."),
      got.offers.map((c) => new Card(c, again).el), got.workflows.map(flow),
      !got.workflows.length && !got.offers.length && h("div", { class: "blank" }, h("h2", {}, "Nothing here yet"), h("p", { class: "mute" }, "Do a piece of work the way you always do. When Netie has seen the same steps three times it offers to prepare them. Or describe it in Chat: \"Every Monday I list who owes us, the largest first.\""), link("Write to Netie", "#/" + Co.myNetie(), "btn btn--main"))));
  }

  async function rulesPage(el) {
    const g = await api("/netie/instructions"), p = g.proposal, answer = (yes) => change(() => post("/instructions/" + p.version, { yes }), yes ? "Netie works by this now" : "Left as it was");
    const by = new Map(); for (const l of g.lines) { const [k, ...rest] = l.split(": "); by.set(k, [...(by.get(k) || []), rest.join(": ")]); }
    const mark = (x) => h("p", { class: x.what === "added" ? "is-new" : "is-gone" }, h("span", { class: "sr" }, x.what + ": "), x.line);
    el.append(top("rules"), h("div", { class: "nt-doc nt-doc--two" }, h("div", {}, Co.head("Its instructions", g.number ? `Version ${g.number}, kept by ${name(g.kept_by).replace("You", "you")} on ${date(g.kept_at)}.` : "Netie writes these from what it knows. Nothing counts until you say yes.", g.number > 0 && btn("Undo the last change", () => change(() => post("/instructions/undo/last"), "Put back as it was"), { class: "btn--quiet" })),
      p && h("section", { class: "nt-offer", "aria-label": "Proposed change" }, h("h3", {}, "What would change"), h("div", { class: "nt-diff" }, p.changed.map(mark)), h("div", { class: "acts" }, btn("Yes, work by this", () => answer(true), { class: "btn--main" }), btn("No", () => answer(false), { class: "btn--quiet" }))),
      g.lines.length ? h("div", { class: "nt-text" }, [...by].map(([k, xs]) => [h("h3", {}, k), xs.map((x) => h("p", {}, x))])) : !p && h("p", { class: "mute" }, `Nothing yet. Tell Netie something in ${Co.several ? "Everyone" : "Chat"}, and it writes the first version here.`),
      g.past.length > 0 && h("details", { class: "nt-past" }, h("summary", {}, "Earlier changes"), h("ul", { class: "nt-list" }, g.past.map((x) => h("li", { class: "nt-k" }, h("div", {}, h("div", { class: "nt-diff" }, x.changed.map(mark)), h("small", {}, `${{ live: "In use", old: "Replaced", undone: "Undone", refused: "Not kept" }[x.state]}. ${name(x.answered_by)}, ${date(x.answered_at)}`))))))),
      h("aside", { class: "nt-fixed" }, h("h2", {}, "Fixed rules"), h("p", { class: "mute" }, "These are built in. Nobody can change them here, and nothing Netie reads can."), h("ul", {}, g.fixed.map((x) => h("li", {}, x))))));
  }

  async function limitsPage(el) {
    const [g, w] = await Promise.all([api("/netie/limits"), api("/netie/watches")]), c = g.counts, put = (v, words) => change(() => post("/limits", v, "PUT"), words);
    const url = h("input", { class: "input", type: "url", "data-k": "watch", placeholder: "Paste the address of the page", "aria-label": "Address of the page" });
    const field = (label, hint, input) => h("label", { class: "nt-set" }, h("span", {}, label, h("small", {}, hint)), input);
    const time = (k) => h("input", { class: "input", type: "time", value: g[k], onchange: (e) => e.target.value && put({ [k]: e.target.value }, "Saved") });
    el.append(top("limits"), h("div", { class: "nt-doc" }, Co.head("Limits", g.quiet ? "Netie is quiet. It answers, and prepares nothing by itself." : g.night ? "It is outside working hours, so Netie prepares nothing by itself now." : `Netie showed ${g.cards_today} of at most ${g.cards} drafts today that nobody asked for.`),
      field("Quiet", "Answers when asked, and prepares nothing by itself", h("input", { type: "checkbox", class: "check", checked: g.quiet, onchange: (e) => put({ quiet: e.target.checked }, e.target.checked ? "Netie is quiet now" : "Netie prepares work again") })),
      field("Drafts a day", `At most ${g.cards_most} that nobody asked for`, h("select", { class: "input", onchange: (e) => put({ cards: Number(e.target.value) }, "Saved") }, [...Array(g.cards_most + 1).keys()].map((n) => h("option", { value: n, selected: n === g.cards }, n || "None")))),
      field("Nothing after", "No draft by itself from this time", time("from")), field("Starts again at", "", time("to")),
      h("section", { class: "part" }, h("h2", {}, "The last 30 days"), h("p", { class: "nt-count" }, [["used", c.used], ["changed first", c.changed], ["refused", c.refused], ["no answer", c.no_answer], ["held back by the check", c.not_shown]].map(([t, n]) => h("span", {}, h("b", {}, n), " ", t))), h("p", { class: "mute" }, `Its own work used ${g.tokens_today.toLocaleString("en-GB")} of ${g.tokens_most.toLocaleString("en-GB")} tokens today.`)),
      g.stopped.length > 0 && h("section", { class: "part" }, h("h2", {}, "Stopped after two times no"), h("ul", { class: "nt-list" }, g.stopped.map((s) => h("li", { class: "nt-k" }, h("div", {}, h("span", {}, s.title), h("small", {}, `${name(s.by)}, ${date(s.at)}`)), btn("Start again", () => put({ start_again: s.key }, "Netie may prepare this again"), { class: "btn--small" }))))),
      h("section", { class: "part" }, h("h2", {}, "Pages it reads each day"), h("p", { class: "mute part__note" }, "A supplier's price list or a list of tenders. You hear about it only when something on the page changed."),
        w.watches.length > 0 && h("ul", { class: "nt-list" }, w.watches.map((x) => h("li", { class: "nt-k" }, h("div", {}, h("span", {}, x.title), h("small", {}, x.problem ? "Could not be read: " + x.problem : `${x.url}. Read ${date(x.read_at)}`)), btn("Stop reading", () => change(() => api("/netie/watches/" + x.id, { method: "DELETE" }), "Netie does not read it any more"), { class: "btn--small btn--quiet" })))),
        h("form", { class: "quick", onsubmit: (e) => { e.preventDefault(); send(url, (text) => post("/watches", { url: text }), "Netie reads it each morning"); } }, url, h("button", { type: "submit", class: "btn" }, "Read this page each day")))));
  }

  const PAGES = { known: knownPage, work: workPage, rules: rulesPage, limits: limitsPage };
  /* The room itself is the first chat in Messages. These pages open from it and lead back to it. */
  Co.page("netie", { title: "Netie", icon: "netie", under: "messages", render: (el, r) => (PAGES[r.id] || knownPage)(el, r) });
  Co.netie = { drawn: { slides: slidesDraft, steps: lineMap }, Talk, live, pulse, get chats() { return state?.chats || []; }, api: (path, opt) => api("/netie" + path, opt), post, pages: TABS.slice(1) };

  /* ---- the dock, Today and the tile ---- */
  let dock = null, state = null, asking = null, again_ = null;
  /* Every answer about Netie's chats says whether others can open them too. When the second person came, or the last other one left,
     the chat on the page and the one in the panel are read again, and what was said until now is easy to find. */
  function who(several, by) {
    if (Co.several === several) return; const told = Co.several !== null; Co.several = several; if (dock?.talk !== by) dock?.again(); Co.chat.here?.others(); Co.chat.here?.rooms();
    if (told && several && state?.chats.at(-1)?.last) said("Somebody else is here now. What you wrote before is in Everyone.", { text: "Open", run: () => Co.go("messages/netie") });
  }
  /* What the menu, Home and the list of Chat show of Netie. Who asks while one answer is on its way gets the next one. */
  function pulse() { return asking ? again_ ??= asking.then(() => { again_ = null; return pulse(); }) : asking = look_().finally(() => { asking = null; }); }
  async function look_() {
    if (document.body.classList.contains("no-company") || (Look.inside && Co.route().page !== "messages")) return;
    const now = Look.dock?.now || {};
    try { state = await api("/netie/dock" + Co.qs({ page: now.page, record: now.name ? now.id : "" })); } catch { return; }
    for (const c of state.chats) live.open(c.space_id, c.seq); who(state.several); Co.chat.here?.rooms(); Co.chat.count();
    if (Look.inside) return; Look.ready?.(state.cards.map(ready)); if (Look.mood !== "listening") Look.state?.(state.state); dock?.draw(state);
  }
  const picture = (c) => { const d = c.draft; if (!d) return null; if (d.form === "table") return { kind: "rows", title: d.title, columns: d.columns.slice(0, 4).map((x) => cap(x.name)), rows: d.rows.slice(0, 4).map((r) => r.slice(0, 4).map(nice)), note: `${d.total} rows` }; if (d.form === "slides") { const s = d.slides.find((x) => x.bars) || d.slides[0]; return { kind: "slide", title: s.title, points: (s.bars?.values || []).map((v, i) => ({ label: s.bars.names[i] || "", value: v })), note: `${d.slides.length} slides` }; } return { kind: "text", title: d.title, text: d.body || d.text || (d.nodes || []).map((n) => n.text).join(". ") || [...(d.added || [])].join(". ") }; };
  const ready = (c) => ({ id: c.id, title: c.title, why: c.why, basis: c.draft?.source || c.based.join(", "), learned: c.used.map((u) => u.text).join(", "), picture: picture(c), to: c.private ? Co.myNetie() : "messages/netie", open: () => { Co.go(c.private ? Co.myNetie() : "messages/netie"); setTimeout(() => document.getElementById("card-" + c.id)?.scrollIntoView({ block: "start" }), 500); }, good: () => post(`/cards/${c.id}/answer`, { answer: "good" }), change: (words) => post(`/cards/${c.id}/answer`, { answer: "change", words }), not: () => post(`/cards/${c.id}/answer`, { answer: "no" }) });

  const dockTop = (d, reads = h("small", {}, "\u00a0")) => h("header", { class: "dock__top" }, tileOf("still", 26, true), h("h2", {}, "Netie", reads), h("a", { class: "icon", href: "#/messages/netie/me", "aria-label": "Open the chat", title: "Open the chat" }, Look.icon("open")), h("button", { type: "button", class: "icon", "aria-label": "Close Netie", title: "Close", onclick: d.close }, Look.icon("close")));
  /* It may stand open from the start. Until it is known who works here nobody can say whose chat this is, so it holds its place and takes no words. */
  function dockSoon(root, d) { root.append(dockTop(d), h("div", { class: "nt-talk nt-talk--small" }, h("div", { class: "say-wrap" }, Co.say.bones()))); return { ask: (t) => Co.known.then(() => d.open(t)) }; }
  function dockPart(root, d) {
    const talk = new Talk({ small: true, thread: Co.say.viewer() ? "" : "me" }), reads = h("small"), about = h("p", { class: "dock__about mute" }), ideas = h("div", { class: "nt-ideas" });
    /* Who reads it stands under the name from the first moment, so the name stays where it is. */
    const say = (v) => { reads.textContent = talk.all ? "Everyone reads this" : (v ? v.private : Co.several) ? "Only you see this" : v || Co.several === false ? "Only you and Netie" : "\u00a0"; };
    root.append(dockTop(d, reads), about, talk.el); talk.changed = say; say();
    talk.next.el.before(ideas); talk.write.takes(root); talk.drawn = () => { ideas.hidden = talk.busy; }; let on = false;
    talk.say.addEventListener("focus", () => Look.mood === "still" && Look.state("listening")); talk.say.addEventListener("blur", () => Look.mood === "listening" && Look.state(state?.state || "still"));
    /* Without a line it is tried again for as long as the panel stands open. */
    const first = () => talk.load().then(() => { if (on && !talk.off) talk.start(); }, (e) => { if (e.status === 0) setTimeout(() => { if (on && !talk.view) first(); }, 3000); });
    dock = { talk, again() { if (on) talk.load().catch(() => {}); }, draw(s) { ideas.replaceChildren(...(talk.say.value ? [] : s.suggestions.map((t) => btn(t, () => talk.send({ text: t, files: [] }), { class: "btn--small" })))); } };
    return { field: talk.say, opened: () => { if (!on) { on = true; talk.come(); first(); } pulse(); }, closed: () => { if (on) { on = false; talk.end(); } }, attach: (file) => talk.write.add([file]), context(c) { talk.about(c); about.textContent = c.name ? "About " + c.name : ""; pulse(); }, ask: (t) => talk.write.fill(t) };
  }
  if (Look.dock) {
    Look.dock.mount(dockSoon); Co.known.then(() => Look.dock.mount(dockPart)); live.on(pulse); setTimeout(pulse, 600); setInterval(() => { if (!document.hidden) pulse(); }, 60000);
  }
  /* For the Numbers page: a person looked at a figure. Its id and columns only. */
  Co.sawFigure = (id, columns) => { post("/step", { does: "figure", what: id, columns }).catch(() => {}); };
})();

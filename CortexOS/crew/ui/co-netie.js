"use strict";
/* Netie: the company room, the drafts it has ready, what it knows, its workflows and its instructions.
   The server sends plain words. Everything goes in as text nodes; nothing here writes markup.
   Pages: #/netie, #/netie/known, #/netie/work, #/netie/rules, #/netie/limits, #/netie/t/<private thread>. */
(() => {
  const { h, svg, btn, link, api } = Co, Look = globalThis.Look || {};
  const YOU = "person", said = (t, a) => Co.said(t, a), enc = encodeURIComponent;
  const name = (w) => w === YOU || !w ? "You" : w;
  const when = (t) => { const d = Co.stamp(t); if (!d) return ""; const days = Co.daysFrom(Co.iso(d)); return days === 0 ? Co.clock(d) : days === -1 ? "Yesterday" : Co.niceDay(Co.iso(d)); };
  const date = (t) => { const d = Co.stamp(t); return d ? Co.niceDay(Co.iso(d)) : ""; };
  const clock = (t) => Co.clock(Co.stamp(t));
  const post = (path, json = {}, method = "POST") => api("/netie" + path, { method, json });
  const cap = (s) => s ? s.charAt(0).toUpperCase() + s.slice(1) : "";
  const tileOf = (state, size, live) => Look.face ? Look.face(state, { size, live }) : h("span", { class: "tile" });
  /* Six greens, blues and earths, dark enough for white letters. One person keeps one colour. */
  const HUES = ["#2f5d8a", "#7a4a86", "#8a4f14", "#4d6b1f", "#9b3b4a", "#3d5a63"];
  const face = (n) => h("span", { class: "nt-face", style: "--hue:" + HUES[[...n].reduce((s, c) => s + c.charCodeAt(0), 0) % HUES.length], "aria-hidden": "true" }, name(n).split(/\s+/).slice(0, 2).map((w) => w[0]).join(""));

  const fill = (el, ...kids) => { el.replaceChildren(); return Co.add(el, kids); };   /* leaves out what is not there */
  /* A model's words: paragraphs, lists, bold and small tables, built as nodes. */
  function rich(text, still = false) {
    const say = (t) => Co.linked(t.replace(/`([^`]+)`/g, "$1"), { still }), bold = (s) => s.split(/\*\*([^*]+)\*\*/g).map((p, i) => i % 2 ? h("b", {}, say(p)) : say(p));
    const lines = String(text || "").replace(/\r/g, "").split("\n"), out = [];
    for (let i = 0; i < lines.length;) {
      const l = lines[i];
      if (/^\s*\|.*\|\s*$/.test(l) && /^\s*\|[\s:|-]+\|\s*$/.test(lines[i + 1] || "")) {
        const cells = (x) => x.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim()), head = cells(l), body = []; i += 2;
        while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) body.push(cells(lines[i++]));
        out.push(paper(head, body)); continue;
      }
      const m = /^\s*([-*]|\d+[.)])\s+/.exec(l);
      if (m) { const items = []; while (i < lines.length && /^\s*([-*]|\d+[.)])\s+/.test(lines[i])) items.push(h("li", {}, bold(lines[i++].replace(/^\s*([-*]|\d+[.)])\s+/, "")))); out.push(h(/\d/.test(m[1]) ? "ol" : "ul", {}, items)); continue; }
      if (!l.trim()) { i++; continue; }
      const p = []; while (i < lines.length && lines[i].trim() && !/^\s*([-*]|\d+[.)])\s+|^\s*\|/.test(lines[i])) { if (p.length) p.push(h("br")); p.push(bold(lines[i++].replace(/^#{1,6}\s+/, ""))); }
      if (p.length) out.push(h("p", {}, p)); else out.push(h("p", {}, bold(lines[i++])));
    }
    return out;
  }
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
      const acts = open && h("div", { class: "nt-acts" }, btn(GOOD[c.kind] || "Good", () => this.send("good"), { class: "btn--main" }), c.kind !== "watch" && btn("Change something", () => swap(true)), c.kind !== "watch" && btn(NO[c.kind] || "Not this", () => this.send("no"), { class: "btn--quiet" }), d?.file && link("Open the file", d.file.url, "btn btn--quiet far"));
      const swap = (on) => { tell.hidden = !on; acts.hidden = on; if (on) { words.focus({ preventScroll: true }); tell.scrollIntoView({ block: "nearest", behavior: Look.calm?.() ? "auto" : "smooth" }); } };
      fill(this.el,
        h("header", {}, h("h3", {}, c.title), h("p", {}, Co.linked(c.why), c.private && " Only you see this.")),
        c.changed > 0 && c.said && h("p", { class: "nt-now", role: "status" }, c.said + "."), !c.changed && c.said && open && h("p", { class: "nt-now is-ask", role: "status" }, c.said),
        h("div", { class: "nt-draft" }, d && draftBody(d, this)), uses, foot, acts, tell, !open && btn("Hide", () => { this.wide = false; this.draw(); }, { class: "btn--quiet btn--small" }));
    }
  }

  let ownN = 0;
  /* ---- the talk: the room, a private thread, or the dock. One class, two sizes ---- */
  class Talk {
    constructor({ thread = "", small = false } = {}) {
      Object.assign(this, { thread, small, lines: new Map(), cards: new Map(), pinned: true, view: null, own: [] });
      this.log = h("div", { class: "nt-log", role: "log", tabindex: "0", "aria-label": thread ? "Private thread" : "Company room", onscroll: () => { this.pinned = this.log.scrollHeight - this.log.scrollTop - this.log.clientHeight < 60; this.down.hidden = this.pinned; } });
      this.down = btn("Newest", () => this.follow(true), { class: "nt-down btn--small", hidden: true });
      this.say = h("textarea", { rows: 1, class: "input", "data-links": true, "data-k": small ? "dock-say" : "room-say", maxlength: 8000, "aria-label": "Message", placeholder: thread ? "Only Netie sees this" : small ? "Ask Netie" : "Write, or ask Netie", oninput: () => this.grow(), onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !matchMedia("(pointer: coarse)").matches) { e.preventDefault(); this.form.requestSubmit(); } } });
      this.pick = h("input", { type: "file", multiple: true, hidden: true, onchange: () => { this.files = [...this.pick.files]; this.drawFiles(); } });
      this.chips = h("div", { class: "nt-chips" }); this.files = [];
      this.form = h("form", { class: "dock__write nt-write", onsubmit: (e) => { e.preventDefault(); this.send(); } }, !small && h("button", { type: "button", class: "icon", "aria-label": "Add a file", title: "Add a file", onclick: () => this.pick.click() }, Look.icon ? Look.icon("plus") : "+"), this.pick, this.say, h("button", { type: "submit", class: "icon dock__send", "aria-label": "Send" }, Look.icon ? Look.icon("send") : "Send"));
      this.el = h("section", { class: "nt-talk" + (small ? " nt-talk--small" : "") }, h("div", { class: "nt-logwrap" }, this.log, this.down), h("div", { class: "nt-foot" }, this.chips, this.form));
      this.fit = new ResizeObserver(() => { if (this.pinned) this.follow(); }); this.fit.observe(this.log);
    }
    grow() { this.say.style.height = "auto"; this.say.style.height = Math.min(this.say.scrollHeight + 2, 180) + "px"; }
    drawFiles() { this.chips.replaceChildren(...this.files.map((f, i) => h("button", { type: "button", class: "nt-chip", title: "Leave it out", onclick: () => { this.files.splice(i, 1); this.drawFiles(); } }, f.name))); }
    follow(slow) { this.log.scrollTo({ top: this.log.scrollHeight, behavior: slow && !Look.calm?.() ? "smooth" : "auto" }); }
    async load() {
      if (this.busy) { this.again = true; return; }
      this.busy = true;
      try { this.view = await api("/netie/room" + (this.thread ? "?thread=" + enc(this.thread) : "")); this.draw(); this.changed?.(this.view); }
      catch (e) { if (!this.view) throw e; }
      finally { this.busy = false; if (this.again) { this.again = false; this.load(); } }
    }
    line(m, before) {
      const near = before && before.who === m.who && before.kind === m.kind && Co.stamp(m.at) - Co.stamp(before.at) < 3e5;
      if (m.kind === "note") return h("p", { class: "nt-note" }, m.text);
      const noted = (m.noted || []).map((k) => h("p", { class: "nt-noted" }, "Netie will remember: ", h("b", {}, k.text), " ", h("button", { type: "button", class: "plain", onclick: () => Co.act(async () => { await post(`/known/${k.id}/undo`); said("Taken out again"); this.load(); }) }, "Undo")));
      const files = (m.files || []).map((f) => link("Open the file", f, "btn btn--small"));
      if (m.kind === "netie") return h("div", { class: "nt-m nt-m--netie" + (near ? " is-near" : "") }, near ? h("i") : tileOf("still", 26), h("div", {}, !near && h("p", { class: "nt-m__h" }, h("b", {}, "Netie"), h("time", {}, this.small ? when(m.at) : clock(m.at))), rich(m.text), files.length > 0 && h("div", { class: "acts" }, files), !this.small && Co.skills?.under(this.view?.space_id, m.id)));
      return h("div", { class: "nt-m" + (m.me ? " nt-m--me" : "") + (near ? " is-near" : "") }, m.me ? null : near ? h("i") : face(m.who), h("div", {}, !near && h("p", { class: "nt-m__h" }, !m.me && h("b", {}, name(m.who)), h("time", {}, this.small ? when(m.at) : clock(m.at))), m.text && h("p", { class: "nt-m__t" }, Co.linked(m.text)), m.sent?.length > 0 && h("p", { class: "nt-files" }, m.sent.map((f) => f.id ? h("a", { class: "nt-file", href: "#/docs/file/" + enc(f.id) }, Look.icon("file"), f.name) : h("span", { class: "nt-file" }, f.name))), noted));
    }
    /* A message is on screen before the server has it: "Sending", then "Sent", or why not and a way to try again. */
    ours(m) { return h("div", { class: "nt-m nt-m--me is-" + m.state }, null, h("div", {}, h("p", { class: "nt-m__t" }, m.text || "Netie, please look at this."), m.files.length > 0 && h("p", { class: "nt-m__s" }, m.files.map((f) => f.name).join(", ")), h("p", { class: "nt-m__s", role: "status" }, m.state === "sending" ? "Sending" : m.state === "sent" ? "Sent" : ["Not sent. " + m.why + " ", h("button", { type: "button", class: "plain", onclick: () => this.give(m) }, "Try again"), " ", h("button", { type: "button", class: "plain", onclick: () => { this.own = this.own.filter((x) => x !== m); this.say.value = m.text; this.grow(); this.say.focus(); this.draw(); } }, "Take it back")]))); }
    draw() {
      if (!this.view) return; const v = this.view, list = [...v.messages.map((m) => ({ at: +Co.stamp(m.at), m })), ...v.cards.map((c) => ({ at: +Co.stamp(c.shown_at), c })), ...(Co.questionCard ? v.questions || [] : []).map((q) => ({ at: +Co.stamp(q.asked_at), q }))].sort((a, b) => a.at - b.at), out = []; let before = null, day = "";
      const tail = this.small ? list.slice(-14) : list;
      for (const x of tail) {
        const d = Co.iso(new Date(x.at)); if (d !== day && !this.small) { day = d; out.push(this.keep("d" + d, d, () => h("p", { class: "nt-day" }, Co.daysFrom(d) === 0 ? "Today" : Co.niceDay(d, true)))); before = null; }
        if (x.c) { const old = this.cards.get(x.c.id); if (!old) this.cards.set(x.c.id, new Card(x.c, () => this.load(), this.small)); else if (JSON.stringify(old.c) !== JSON.stringify(x.c) && !old.el.contains(document.activeElement)) { old.c = x.c; old.draw(); } out.push(this.wrap(x.c.id)); before = null; }
        else if (x.q) { out.push(this.keep("q" + x.q.id, x.q.state + !!x.q.result + x.q.told, () => h("div", { class: "nt-m nt-m--netie nt-m--card" }, tileOf("still", 26), Co.questionCard(x.q, () => this.load())))); before = null; }
        else { const prior = before; out.push(this.keep(x.m.id, JSON.stringify([x.m, prior?.id]), () => this.line(x.m, prior))); before = x.m; }
      }
      const back = v.messages.slice(-6).map((m) => m.text), mine = this.own.filter((m) => m.state !== "sent" || !back.some((t) => t.startsWith(m.sent || m.text)));
      if (!list.length && !mine.length) out.push(this.hello());
      for (const m of mine) out.push(this.keep(m.id, m.state + m.why, () => this.ours(m)));
      /* What is done so far, step by step, and what is being done now. */
      const soon = mine.some((m) => m.state !== "failed" && (this.thread || this.small || m.asks)), steps = v.doing ? v.steps || [] : [];
      if (v.doing || soon) out.push(this.keep("doing", JSON.stringify([v.doing, steps, v.helpers.length]), () => h("div", { class: "nt-m nt-m--netie nt-doing", role: "status" }, tileOf("thinking", 26), h("div", {}, Co.steps?.(steps, true), h("p", {}, v.doing || "Netie is reading it", v.doing && v.helpers.length > 0 && [" with ", v.helpers.map((x) => x.name).join(", "), ". ", link("See the team", "#/team/" + enc(v.space_id), "plain")])))));
      const stay = this.pinned, top = this.log.scrollTop, now = [...this.log.children];
      if (now.length !== out.length || out.some((el, i) => el !== now[i])) this.log.replaceChildren(...out);
      if (stay) this.follow(); else this.log.scrollTop = top;
    }
    keep(id, was, make) { const old = this.lines.get(id); if (old && old.was === was) return old.el; const el = make(); this.lines.set(id, { was, el }); return el; }
    wrap(id) { const k = "w" + id; return this.keep(k, k, () => h("div", { class: "nt-m nt-m--netie nt-m--card" }, tileOf("still", 26), this.cards.get(id).el)); }
    hello() {
      return this.keep("hello", this.thread, () => {
        /* Only what this company's own figures can answer. With no figures there is nothing to suggest. */
        const ideas = h("div", { class: "nt-ideas" }); if (!this.small) Co.starters?.().then((xs) => ideas.replaceChildren(...xs.map((t) => btn(t, () => { this.say.value = t; this.say.focus(); this.grow(); }))));
        return h("div", { class: "nt-hello" }, tileOf("still", 56), h("h2", {}, this.thread ? "Only you and Netie are here" : this.small ? "What do you need?" : Co.edition === "personal" ? "What is on your mind?" : this.view.me.alone ? "What should we start with?" : "Everyone in the company writes here"), h("p", { class: "mute" }, this.thread ? "What you write here goes to the rest of the company only when you say yes to it." : Co.edition === "personal" ? "Ask, plan or note something down. Netie never sends anything by itself." : "Netie answers when you ask it something, and prepares work it has seen you do. It never sends anything by itself."), Co.edition === "personal" ? h("div", { class: "nt-ideas" }, ["Help me plan today", "Add a task for tomorrow", "Write a note from what I say next"].map((t) => btn(t, () => { this.say.value = t; this.say.focus(); this.grow(); }))) : ideas);
      });
    }
    about(c) { this.where = c?.name ? { kind: c.kind, name: c.name, id: c.id } : null; }
    send() {
      const text = this.say.value.trim(); if (!text && !this.files.length) return;
      const m = { id: "own" + ++ownN, text, files: this.files, where: this.where, state: "sending", why: "", names: [] }; m.asks = (this.view?.people.length || 0) < 2 || /\bnetie\b/i.test(text);
      this.say.value = ""; this.files = []; this.pick.value = ""; this.drawFiles(); this.grow(); this.pinned = true; this.own.push(m); return this.give(m);
    }
    async give(m) {
      m.state = "sending"; m.why = ""; this.draw();
      try {
        let text = m.text; if (!this.view) await this.load();
        for (const f of m.files.slice(m.names.length)) m.names.push((await api(`/bots/${enc(this.view.space_id)}/files?name=${enc(f.name)}`, { method: "POST", body: f })).path);
        if (m.names.length) text = `${text || "Netie, please look at this."}\n\nFiles: ${m.names.join(", ")}`;
        if (m.where) text += `\n\n(About ${m.where.name}${m.where.id ? ", " + m.where.id : ""})`;
        if (this.small && !this.thread && this.view?.people.length > 1 && !/\bnetie\b/i.test(text)) text = "Netie, " + text;
        m.sent = text; const got = await post("/room", { text, thread: this.thread }); m.state = "sent"; m.asks = got.answering; this.draw();
        if (got.refused.length) said(`Not remembered. ${got.refused[0]} Your message still stands in the ${this.thread ? "thread" : "room"}.`); else if (got.problem) said(got.problem);
        await this.load().catch(() => {}); this.own = this.own.filter((x) => x !== m); this.draw();
      } catch (e) { m.state = "failed"; m.why = e.message; this.draw(); }
    }
    start() { this.off = live.on(() => this.load(), this.thread && this.view?.space_id); this.beat = setInterval(() => { if (!document.hidden && this.view?.doing) this.load(); }, 1500); }
    end() { this.off?.(); clearInterval(this.beat); this.fit.disconnect(); }
  }

  /* One stream for the company room, shared by the page, the dock and the tile. A stream is only a bell. */
  const live = (() => {
    const ears = new Set(); let bell = null, wait = 0;
    const ring = () => { if (wait) return; wait = setTimeout(() => { wait = 0; for (const f of ears) f(); }, 250); };
    const listen = (space) => { const s = new EventSource(`/crew/spaces/${enc(space)}/events`); for (const e of ["message", "agent", "run", "netie", "confirm", "question", "resync"]) s.addEventListener(e, ring); return s; };
    return { ears, open(space) { if (!bell && space) bell = listen(space); }, on(f, own) { const mine = own ? listen(own) : null; ears.add(f); return () => { ears.delete(f); mine?.close(); }; } };
  })();

  /* ---- the pages under Netie ---- */
  const TABS = [["", "Chat"], ["work", "Workflows"], ["known", "What it knows"], ["rules", "Instructions"], ["limits", "Limits"]];
  const tabs = (now) => Co.tabs("Netie", TABS.map(([k, t]) => [k, t, "#/netie" + (k ? "/" + k : "")]), now);
  const top = (now, ...more) => h("header", { class: "nt-top" }, tabs(now), more);
  /* On a phone the tabs scroll sideways: the one that is open must be in sight. */
  new MutationObserver(() => { const t = document.querySelector(".nt-top .switch"), a = t?.querySelector("[aria-current]"); if (a && t.scrollWidth > t.clientWidth && !t.dataset.set) { t.dataset.set = "1"; t.scrollLeft = a.offsetLeft - t.offsetLeft - 60; } }).observe(document.documentElement, { childList: true, subtree: true });
  const again = () => Co.refresh();
  const change = (fn, words) => Co.act(async () => { const r = await fn(); if (words) said(words); await again(); return r; });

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
      h("form", { class: "quick", onsubmit: (e) => { e.preventDefault(); if (input.value.trim()) change(() => post("/known", { text: input.value.trim() }), "Netie will remember that"); } }, input, h("button", { type: "submit", class: "btn btn--main" }, "Remember")),
      Object.entries(KIND).map(([k, [head, hint]]) => { const mine = all.filter((x) => x.kind === k); return h("section", { class: "part" }, h("h2", {}, head), mine.length ? h("ul", { class: "nt-list" }, mine.map(row)) : h("p", { class: "mute nt-hint" }, `Nothing yet. For example: ${hint}.`)); }),
      h("p", { class: "nt-end" }, h("button", { type: "button", class: "plain", onclick: () => Co.setFilter({ old: old ? "" : "1" }) }, old ? "Hide what was replaced" : "Show what was replaced"), now.length > 0 && h("span", { class: "mute" }, " Passwords, keys, health and private life are never kept."))));
  }

  async function workPage(el) {
    const got = await api("/netie/routines");
    const flow = (f) => {
      const words = h("input", { class: "input", maxlength: 600, "data-k": "w" + f.id, placeholder: "At 7:45, only on Mondays", "aria-label": "Change " + f.name });
      const p = f.proposal, keep = (yes) => change(() => post(`/routines/${f.id}/versions/${p.version}`, { yes }), yes ? "Changed" : "Left as it was");
      return h("section", { class: "nt-flow" + (f.on ? "" : " is-off"), "data-m": "f" + f.id },
        h("header", {}, h("div", {}, h("h2", {}, f.name), h("p", { class: "mute" }, f.on ? f.picture.when : "Off", f.on && f.next && `. Next on ${date(f.next)}`)), h("div", { class: "acts" }, btn("Prepare it now", () => change(async () => { const c = await post(`/routines/${f.id}/run`); if (c.state !== "ready") throw new Error("Not shown. " + c.reasons.join(" ")); }, "Ready in the room"), { disabled: !f.on }), btn(f.on ? "Turn off" : "Turn on", () => change(() => post("/routines/" + f.id, { on: !f.on }, "PATCH")), { class: f.on ? "btn--quiet" : "btn--main" }))),
        lineMap(f.picture),
        p && h("div", { class: "nt-offer" }, h("h3", {}, "Your change"), h("ul", {}, p.changed.map((x) => h("li", {}, x))), h("div", { class: "acts" }, btn("Keep the change", () => keep(true), { class: "btn--main" }), btn("Leave it as it was", () => keep(false), { class: "btn--quiet" }))),
        f.preferences.length > 0 && h("p", { class: "nt-uses" }, "Learned from your answers: ", f.preferences.map((k, i) => [i > 0 && ", ", h("b", {}, k.text), ` (${date(k.at)})`])),
        h("form", { class: "quick", onsubmit: (e) => { e.preventDefault(); if (words.value.trim()) Co.act(async () => { await post("/routines/" + f.id, { words: words.value.trim() }, "PATCH"); words.value = ""; await again(); }); } }, words, h("button", { type: "submit", class: "btn" }, "Change in words")),
        h("details", { class: "nt-past" }, h("summary", {}, `Version ${f.version} of ${f.versions.length}, ${f.runs.length ? Co.some(f.runs.length, "run") : "not run yet"}`),
          h("ul", { class: "nt-list" }, f.versions.map((v) => h("li", { class: "nt-k" }, h("div", {}, h("span", {}, `Version ${v.version}: ${v.changed.join(". ")}`), h("small", {}, `${name(v.by)}, ${date(v.at)}${v.state === "live" ? ". In use" : v.state === "refused" ? ". Not kept" : ""}`)), h("div", { class: "nt-k__do" }, v.state === "old" && btn("Use this one", () => change(() => post(`/routines/${f.id}/versions/${v.version}`, { yes: true }), "Back to version " + v.version), { class: "btn--small btn--quiet" }))))),
          f.runs.length > 0 && Co.table(["When", "Version", "Started", "Result"], f.runs.slice(0, 8).map((x) => [`${date(x.at)}, ${Co.clock(Co.stamp(x.at))}`, String(x.version), cap(x.why), { ready: "Shown", held: "Not shown, the check failed", failed: "Could not be prepared" }[x.result] || x.result]))));
    };
    el.append(top("work"), h("div", { class: "nt-doc nt-doc--wide" }, Co.head("Workflows", "Work Netie prepares for you, built from what you do. Each one ends in a draft that waits for your answer."),
      got.offers.map((c) => new Card(c, again).el), got.workflows.map(flow),
      !got.workflows.length && !got.offers.length && h("div", { class: "blank" }, h("h2", {}, "Nothing here yet"), h("p", { class: "mute" }, "Do a piece of work the way you always do. When Netie has seen the same steps three times it offers to prepare them. Or describe it in the room: \"Every Monday I list who owes us, the largest first.\""), link("Write to Netie", "#/messages/netie", "btn btn--main"))));
  }

  async function rulesPage(el) {
    const g = await api("/netie/instructions"), p = g.proposal, answer = (yes) => change(() => post("/instructions/" + p.version, { yes }), yes ? "Netie works by this now" : "Left as it was");
    const by = new Map(); for (const l of g.lines) { const [k, ...rest] = l.split(": "); by.set(k, [...(by.get(k) || []), rest.join(": ")]); }
    const mark = (x) => h("p", { class: x.what === "added" ? "is-new" : "is-gone" }, h("span", { class: "sr" }, x.what + ": "), x.line);
    el.append(top("rules"), h("div", { class: "nt-doc nt-doc--two" }, h("div", {}, Co.head("Its instructions", g.number ? `Version ${g.number}, kept by ${name(g.kept_by).replace("You", "you")} on ${date(g.kept_at)}.` : "Netie writes these from what it knows. Nothing counts until you say yes.", g.number > 0 && btn("Undo the last change", () => change(() => post("/instructions/undo/last"), "Put back as it was"), { class: "btn--quiet" })),
      p && h("section", { class: "nt-offer", "aria-label": "Proposed change" }, h("h3", {}, "What would change"), h("div", { class: "nt-diff" }, p.changed.map(mark)), h("div", { class: "acts" }, btn("Yes, work by this", () => answer(true), { class: "btn--main" }), btn("No", () => answer(false), { class: "btn--quiet" }))),
      g.lines.length ? h("div", { class: "nt-text" }, [...by].map(([k, xs]) => [h("h3", {}, k), xs.map((x) => h("p", {}, x))])) : !p && h("p", { class: "mute" }, "Nothing yet. Tell Netie something in the room, and it writes the first version here."),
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
        h("form", { class: "quick", onsubmit: (e) => { e.preventDefault(); if (url.value) change(() => post("/watches", { url: url.value }), "Netie reads it each morning"); } }, url, h("button", { type: "submit", class: "btn" }, "Read this page each day")))));
  }

  const PAGES = { known: knownPage, work: workPage, rules: rulesPage, limits: limitsPage };
  /* The room itself is the first chat in Messages. These pages open from it and lead back to it. */
  Co.page("netie", { title: "Netie", icon: "netie", under: "messages", render: (el, r) => (PAGES[r.id] || knownPage)(el, r) });
  Co.netie = { drawn: { slides: slidesDraft, steps: lineMap }, Talk, live, api: (path, opt) => api("/netie" + path, opt), post, pages: TABS.slice(1) };

  /* ---- the dock, Today and the tile ---- */
  let dock = null, state = null;
  async function pulse() {
    if (Look.inside || document.body.classList.contains("no-company")) return;
    const now = Look.dock?.now || {};
    try { state = await api("/netie/dock" + Co.qs({ page: now.page, record: now.name ? now.id : "" })); } catch { return; }
    live.open(state.space_id); Look.ready?.(state.cards.map(ready)); if (Look.mood !== "listening") Look.state?.(state.state); dock?.draw(state);
  }
  const picture = (c) => { const d = c.draft; if (!d) return null; if (d.form === "table") return { kind: "rows", title: d.title, columns: d.columns.slice(0, 4).map((x) => cap(x.name)), rows: d.rows.slice(0, 4).map((r) => r.slice(0, 4).map(nice)), note: `${d.total} rows` }; if (d.form === "slides") { const s = d.slides.find((x) => x.bars) || d.slides[0]; return { kind: "slide", title: s.title, points: (s.bars?.values || []).map((v, i) => ({ label: s.bars.names[i] || "", value: v })), note: `${d.slides.length} slides` }; } return { kind: "text", title: d.title, text: d.body || d.text || (d.nodes || []).map((n) => n.text).join(". ") || [...(d.added || [])].join(". ") }; };
  const ready = (c) => ({ id: c.id, title: c.title, why: c.why, basis: c.draft?.source || c.based.join(", "), learned: c.used.map((u) => u.text).join(", "), picture: picture(c), open: () => { Co.go("messages/netie"); setTimeout(() => document.getElementById("card-" + c.id)?.scrollIntoView({ block: "start" }), 500); }, good: () => post(`/cards/${c.id}/answer`, { answer: "good" }), change: (words) => post(`/cards/${c.id}/answer`, { answer: "change", words }), not: () => post(`/cards/${c.id}/answer`, { answer: "no" }) });

  function dockPart(root, d) {
    const talk = new Talk({ small: true }), about = h("p", { class: "dock__about mute" }), ideas = h("div", { class: "nt-ideas" });
    root.append(h("header", { class: "dock__top" }, tileOf("still", 26, true), h("h2", {}, "Netie"), h("a", { class: "icon", href: "#/messages/netie", "aria-label": "Open the whole room", title: "Open the whole room" }, Look.icon("open")), h("button", { type: "button", class: "icon", "aria-label": "Close Netie", title: "Close", onclick: d.close }, Look.icon("close"))), about, talk.el);
    talk.form.before(ideas); let on = false;
    talk.say.addEventListener("focus", () => Look.mood === "still" && Look.state("listening")); talk.say.addEventListener("blur", () => Look.mood === "listening" && Look.state(state?.state || "still"));
    dock = { draw(s) { ideas.replaceChildren(...(talk.say.value ? [] : s.suggestions.map((t) => btn(t, () => { talk.say.value = t; talk.send(); }, { class: "btn--small" })))); } };
    return { field: talk.say, opened: () => { if (!on) { on = true; talk.load().then(() => talk.start(), () => {}); } pulse(); }, closed: () => { if (on) { on = false; talk.off?.(); clearInterval(talk.beat); } }, attach(file) { talk.files = [file]; talk.drawFiles(); }, context(c) { talk.about(c); about.textContent = c.name ? "About " + c.name : ""; pulse(); }, ask(t) { talk.say.value = t; talk.say.focus(); talk.grow(); } };
  }
  if (Look.dock) {
    Look.dock.mount(dockPart); live.on(pulse); setTimeout(pulse, 600); setInterval(() => { if (!document.hidden) pulse(); }, 60000);
  }
  /* For the Numbers page: a person looked at a figure. Its id and columns only. */
  Co.sawFigure = (id, columns) => { post("/step", { does: "figure", what: id, columns }).catch(() => {}); };
})();

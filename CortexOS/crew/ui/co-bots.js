"use strict";
/* Chat: the helpers and Netie as people you write to. The list says who needs you, the talk is the page, and what stands
   behind a name (its files, routines, what it may do) comes from co-beside.js. The parts of a talk are in co-say.js, because
   the dock is made of them too. The server gives a chat in plain words (helper_chat.py). Everything goes in as text nodes.
   Pages: #/messages, #/messages/netie, #/messages/netie/t/<private thread>, #/messages/<helper>, each also with /about.

   Shared with the other pages:
     Co.write(id, text)            opens a chat with the text ready in the box. id "" is Netie
     Co.questionCard(q, then)      a question with its choices as buttons; then(row) runs after the answer
     Co.firstPage(helper, file)    the first page of a file, drawn small from its own words and rows
     Co.chatFile(helper, file)     a file as a card: its first page, open and download
     Co.starters()                 questions this company's own figures can answer. An empty list when there are none
     Co.newHelper(need)            who to add, from one sentence */
(() => {
  const { h, btn, link, api } = Co, T = Co.say, { tool, put, phone, coarse, viewer } = T, enc = encodeURIComponent, $ = (id) => document.getElementById(id), icon = Look.icon;
  const when = (t) => { const d = Co.stamp(t); if (!d) return ""; const n = Co.daysFrom(Co.iso(d)); return n === 0 ? Co.clock(d) : n === -1 ? "Yesterday" : n > -7 && n < 0 ? d.toLocaleDateString("en-GB", { weekday: "short" }) : Co.niceDay(Co.iso(d)); };
  const post = (path, json, method = "POST") => api(path, { method, json });
  const narrow = () => innerWidth <= 1000;   /* a phone, and a tablet held upright: each column is a page of its own. The same width is in co-bots.css */
  const first = (job) => String(job || "").split(/(?<=[.\u3002])\s*/)[0];

  /* ---- what to ask Netie first: only what this company's own figures can answer ---- */
  let asks = null, asksAt = 0;
  Co.starters = async () => {
    if (asks && Date.now() - asksAt < 300000) return asks;
    const v = await api("/company/numbers").catch(() => null), low = (t) => t.charAt(0).toLowerCase() + t.slice(1), out = [];
    for (const t of v?.tiles || []) {
      if (t.status !== "ok" || !t.rows?.length || !t.title) continue;
      const name = low(t.title.replace(/, last .*$/i, "")), n = t.rows.length;
      out.push(t.kind === "series" ? `How did ${name.replace(/ by (month|week)$/, "")} move over the last ${/ by week$/.test(name) ? "weeks" : "months"}?` : t.kind === "rank" ? `What is behind "${name}"?` : t.kind === "totals" ? `What is in "${name}", and what should I do first?` : `Go through "${name}" with me${n > 3 ? `, the ${n} rows of it` : ""}`);
    }
    asks = [...new Set(out)].slice(0, 4); asksAt = Date.now(); return asks;
  };

  /* ---- a file: its first page small, its name, open and download ---- */
  const KIND = { pptx: "Slides", xlsx: "Workbook", xlsm: "Workbook", csv: "Table", tsv: "Table", md: "Text", txt: "Text", pdf: "PDF", docx: "Document", eml: "Email draft", mp4: "Video", webm: "Video", png: "Picture", jpg: "Picture", jpeg: "Picture", webp: "Picture", gif: "Picture", json: "Data" };
  const ending = (n) => (/\.([a-z0-9]{1,5})$/i.exec(n || "") || [0, ""])[1].toLowerCase(), kindOf = (f) => KIND[ending(f.name)] || "File";
  const at = (bot, f, what) => f.url ? `/bots/${enc(bot)}/${what}?file=${enc(f.url.split("/").pop())}` : `/bots/${enc(bot)}/${what}?path=${enc(f.path)}`;
  const from = (bot, f) => f.url || `/crew/bots/${enc(bot)}/file?path=${enc(f.path)}`, PEEKS = new Map();
  function drawn(d, bot, f, big) {
    if (d.kind === "image") return h("img", { src: "/crew" + at(bot, f, "show"), alt: "", loading: "lazy" });
    if (d.kind === "video") return h("video", { src: "/crew" + at(bot, f, "show"), preload: "metadata", muted: true, controls: big || null, "aria-label": f.name });
    if (d.kind === "slides") {
      const [title, ...rest] = d.lines, top = Math.max(...d.bars.map(Math.abs), 1);
      return h("div", { class: "leafy leafy--slide" }, h("b", {}, title || f.name), rest.slice(0, d.bars.length ? 2 : 5).map((t) => h("p", {}, t)), d.bars.length > 1 && h("div", { class: "leafy__bars" }, d.bars.map((v, i) => h("i", { class: i === d.bars.length - 1 ? "is-last" : null, style: `height:${Math.max(4, Math.abs(v) / top * 100)}%` }))));
    }
    if (d.kind === "table") return h("div", { class: "leafy leafy--table" }, h("table", {}, h("thead", {}, h("tr", {}, d.columns.map((c) => h("th", {}, Co.sentence(c))))), h("tbody", {}, d.rows.map((r) => h("tr", {}, r.map((c) => h("td", { class: /^-?[\d,.]+$/.test(c) ? "num" : null }, c)))))));
    if (d.kind === "letter") return h("div", { class: "leafy" }, h("b", {}, d.subject || "No subject"), d.to && h("p", { class: "leafy__to" }, "To " + d.to), d.lines.map((t) => h("p", {}, t)));
    if (d.kind === "text") return h("div", { class: "leafy" }, d.lines.map((t) => h(/^#/.test(t) ? "b" : "p", {}, t.replace(/^(#+|[-*])\s*/, ""))));
    return h("div", { class: "leafy leafy--none" }, icon("file"), h("span", {}, kindOf(f)));
  }
  function firstPage(bot, f, big) {
    const el = h("div", { class: "peek" + (big ? " peek--big" : "") }), key = [bot, f.url || f.path, f.at || ""].join("/");
    const put = (d) => { el.dataset.kind = d.kind; el.replaceChildren(drawn(d, bot, f, big)); };
    if (PEEKS.has(key)) put(PEEKS.get(key)); else api(at(bot, f, "peek")).then((d) => { PEEKS.set(key, d); put(d); }, () => put({ kind: "other" }));
    return el;
  }
  Co.firstPage = firstPage;
  const about = (f) => [kindOf(f), f.size ? (f.size < 1024 ? f.size + " bytes" : f.size < 1048576 ? Math.round(f.size / 1024) + " KB" : (f.size / 1048576).toFixed(1) + " MB") : ""].filter(Boolean).join(", ");
  function fileCard(bot, f) {
    return h("figure", { class: "fcard" }, h("button", { type: "button", class: "fcard__page", "aria-label": "Open " + f.name, onclick: () => Co.act(() => openFile(bot, f)) }, firstPage(bot, f)),
      h("figcaption", {}, h("span", {}, h("b", { title: f.name }, f.name), h("small", {}, about(f))), h("a", { class: "icon", href: from(bot, f), download: "", title: "Download", "aria-label": "Download " + f.name }, icon("down"))));
  }
  Co.chatFile = fileCard;
  const chip = (bot, f) => h("button", { type: "button", class: "ms-chip", onclick: () => Co.act(() => openFile(bot, f)) }, icon("file"), f.name);
  async function openFile(bot, f) {
    let body = firstPage(bot, f, true);
    if (f.path) { const d = await api(at(bot, f, "preview")); if (d.kind === "table") body = Co.table(d.columns, d.rows, (_c, v) => v, (c) => { const i = d.columns.indexOf(c); return d.rows.length > 0 && d.rows.every((r) => !r[i] || /^-?[\d,.]+%?$/.test(r[i])); }); else if (d.kind === "text") body = h("div", { class: "ms-read" }, /\.md$/i.test(f.name) ? Co.rich(d.text) : h("pre", {}, d.text)); if (d.truncated) body = [body, h("p", { class: "mute small" }, "This shows the first part. Download it for all of it.")]; }
    const s = Look.sheet({ title: f.name, wide: true, body, actions: [btn("Close", () => s.close()), h("a", { class: "btn btn--main", href: from(bot, f), download: "" }, "Download")] });
  }

  /* ---- a question: one press answers, once ---- */
  function questionCard(q, then, { bare } = {}) {
    const el = h("section", { class: "ask-q" + (bare ? " ask-q--bare" : ""), "aria-label": "Question" }), picks = new Set();
    const chosen = (r) => [...r.options.filter((o) => r.picks.includes(o.id)).map((o) => o.label), r.words].filter(Boolean).join(", ");
    function closed(r) {
      el.dataset.state = r.state; const by = r.answered_by && r.answered_by !== "person" ? r.answered_by : "You";
      if (r.kind === "share") { const put = r.picks.includes("1"), ok = !put || r.result?.ok; el.replaceChildren(h("p", { class: "ask-q__was" }, r.question), h("p", { class: "ask-q__said" }, icon(ok ? "check" : "cross"), h("span", {}, !put ? `${by} kept it here` : ok ? `${by} put it there` : r.result ? "It was not put there. " + r.result.text : "It is not known if it was put there. Look before you ask again."))); return; }
      el.replaceChildren(h("p", { class: "ask-q__was" }, r.question), h("p", { class: "ask-q__said" }, icon(r.state === "skipped" ? "cross" : "check"), h("span", {}, r.state === "skipped" ? `${by} skipped this` : [`${by} chose `, h("b", {}, chosen(r))])), ...(r.told ? [] : [h("p", { class: "ask-q__untold", role: "status" }, "The answer is kept, but it has not reached the helper yet. ", h("button", { type: "button", class: "plain", onclick: () => Co.act(async () => done(await post(`/questions/${r.id}/tell`, {}))) }, "Tell it now"))]));
    }
    const done = (r) => { closed(r); if (r.problem) Co.said(r.problem); then?.(r); };
    async function answer(body) {
      el.classList.add("is-busy"); el.querySelectorAll("button, input").forEach((b) => { b.disabled = true; });
      try { done(await post(`/questions/${q.id}/answer`, body)); }
      catch (e) { Co.said(e.message); if (e.status === 409) then?.(null); else open_(); }
      finally { el.classList.remove("is-busy"); }
    }
    function open_() {
      el.dataset.state = "open"; picks.clear();
      const own = q.other && h("input", { class: "input", maxlength: 1000, placeholder: "Or write your own answer", "aria-label": "Your own answer", onkeydown: (e) => { e.stopPropagation(); if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); give(); } } });
      const give = () => { const other = own ? own.value.trim() : ""; if (picks.size || other) answer({ picks: [...picks], other }); };
      const choice = (o, i) => { const b = h("button", { type: "button", class: "choice", "aria-pressed": q.many ? "false" : null, onclick: () => { if (!q.many) { answer({ picks: [o.id] }); return; } if (picks.has(o.id)) picks.delete(o.id); else picks.add(o.id); b.setAttribute("aria-pressed", String(picks.has(o.id))); } }, h("span", { class: "choice__n", "aria-hidden": "true" }, q.many ? icon("check") : i + 1), h("span", {}, h("b", {}, o.label), o.hint && h("small", {}, o.hint))); return b; };
      /* All of what would go out, in full: a long text scrolls, nothing is cut. */
      const all = q.shows?.length > 0 && h("dl", { class: "ask-q__all", tabindex: "0", "aria-label": "What everybody will see" }, q.shows.map((s) => h("div", {}, h("dt", {}, s.label), h("dd", {}, s.url ? h("a", { href: s.url, target: s.url.startsWith("#") ? null : "_blank", rel: "noopener" }, s.text) : s.text))));
      el.replaceChildren(...[!bare && h("h3", {}, Co.linked(q.question)), all, h("div", { class: "choices", role: "group", "aria-label": q.question }, q.options.map(choice)), h("div", { class: "ask-q__foot" }, own, (q.many || own) && btn("Send answer", give, { class: q.many ? "btn--main" : "" }), q.kind !== "share" && btn("Skip this", () => answer({ skip: true }), { class: "btn--quiet" }))].filter(Boolean));
    }
    if (q.state === "open") open_(); else closed(q);
    el.press = (n) => { const b = el.querySelectorAll(".choice")[n]; if (b && !b.disabled) { b.click(); return true; } return false; };
    return el;
  }
  Co.questionCard = questionCard;


  /* ---- the list: who needs you, then who works, then what you pinned, then everybody by time ---- */
  const plain = (t) => String(t || "").replace(/^\s*\|.*$/gm, "").replace(/^>.*$/gm, "").replace(/\*\*|`|^#+\s/gm, "").replace(/\s+/g, " ").trim();
  const DOES = { needs_you: "waiting", working: "working" }, stateOf = (b) => DOES[b.state] || (b.questions || b.needs_you ? "waiting" : b.busy ? "working" : "still");
  /* A viewer changes nothing on the server, so what a viewer has read is kept in the browser. */
  const mineSeen = { get: (id) => { try { return Number(localStorage.getItem("seen#" + id)) || 0; } catch { return 0; } }, set: (id, n) => { try { localStorage.setItem("seen#" + id, String(n)); } catch { /* a private window */ } } };
  let bots = [], netie = null, open = null, root = null, list = null;
  const isNew = (b) => b.id !== open?.id && (viewer() ? b.unread && b.last_seq > mineSeen.get(b.id) : !!b.unread), RANK = (b) => b.state === "needs_you" ? 0 : b.state === "working" ? 1 : b.pinned ? 2 : 3;
  /* A room with several helpers: the lead in front, one of the others looking out from behind it. */
  const crowd = (b, state, size = 38, look = "right") => h("span", { class: "crowd", style: `width:${size}px;height:${size}px` }, Look.who(b.team[0], { size: Math.round(size * .66), look: "left" }), Look.who(b, { size: Math.round(size * .82), state, look }));
  const faceFor = (b, size, look) => b.team?.length ? crowd(b, stateOf(b), size, look) : Look.who(b, { size, state: stateOf(b), look });
  Co.helperFace = faceFor;
  const keyOf = (to) => { const m = /^(.*?)(\/about)?$/.exec(to || ""); return { key: m[1], about: !!m[2] }; };

  class List {
    constructor() {
      this.find = h("input", { class: "input", type: "search", placeholder: "Search", "aria-label": "Find a chat", autocomplete: "off", oninput: () => this.draw(), onkeydown: (e) => { if (e.key === "ArrowDown") { e.preventDefault(); this.box.querySelector("a")?.focus(); } } });
      this.box = h("nav", { class: "ms-list", "aria-label": "Chats" }); this.rows = new Map(); this.order = [];
      this.el = h("aside", { class: "ms-who" }, h("header", {}, h("h1", {}, "Chat"), (() => { const b = tool("find", "Search", () => Co.find()); b.classList.add("only-phone", "ms-findany"); return b; })(), !viewer() && tool("plus", "New helper", () => Co.newHelper())), this.search = h("div", { class: "ms-find", hidden: true }, icon("find"), this.find), this.box, !viewer() && h("footer", {}, h("button", { type: "button", class: "plain", onclick: () => Co.act(() => mapHome()) }, "Find work to hand over")));
      this.box.addEventListener("keydown", (e) => { if (e.altKey || (e.key !== "ArrowDown" && e.key !== "ArrowUp")) return; const all = [...this.box.querySelectorAll("a")], i = all.indexOf(document.activeElement), to = all[i + (e.key === "ArrowDown" ? 1 : -1)]; e.preventDefault(); e.stopPropagation(); (to || (i === 0 && !this.search.hidden ? this.find : null))?.focus(); });
      /* While you point at the list it stays in the order you see. It is sorted when you leave it. */
      this.box.addEventListener("pointerenter", (e) => { this.held = e.pointerType === "mouse"; }); this.box.addEventListener("pointerleave", () => { if (this.held) { this.held = false; this.draw(); } });
      this.box.addEventListener("pointerover", (e) => { const id = e.target.closest?.("a[data-id]")?.dataset.id; if (id && id !== this.near) { this.near = id; clearTimeout(this.soon); this.soon = setTimeout(() => ahead(id), e.pointerType === "mouse" ? 90 : 0); } });
      const bot = (a) => bots.find((b) => b.id === a.dataset.id);
      Look.onMenu(this.box, (a) => bot(a) && this.menu(bot(a)), "a[data-id]"); if (!viewer()) Look.swipe(this.box, "a[data-id]", { right: (a) => this.pin(bot(a)), left: (a) => this.hide(bot(a)), hold: (a) => Look.menu(a, this.menu(bot(a))) });
    }
    menu(b) {
      if (viewer()) return []; const nw = isNew(b) || b.id === open?.id;
      return [{ text: b.pinned ? "Unpin" : "Pin", icon: "pin", run: () => this.pin(b) }, b.last_seq > 0 && { text: nw && b.id !== open?.id ? "Mark as read" : "Mark as unread", icon: "check", off: b.id === open?.id, run: () => this.mark_(b, !isNew(b)) }, { text: b.hidden ? "Show again" : "Hide", icon: b.hidden ? "undo" : "eyeoff", run: () => this.hide(b) }, "-", { text: "Behind its name", icon: "list", run: () => Co.go(`messages/${enc(b.id)}/about`) }, { text: "Name and job", icon: "edit", run: () => beside().then((x) => x.edit(b)) }].filter(Boolean);
    }
    async put(b, change, send) { const was = {}; for (const k of Object.keys(change)) was[k] = b[k]; Object.assign(b, change); this.held = false; this.draw(); count(); try { await send(); } catch (e) { Object.assign(b, was); this.draw(); count(); Co.said(e.message); } }
    pin(b) { return this.put(b, { pinned: !b.pinned }, () => post(`/bots/${enc(b.id)}/mark`, { pinned: b.pinned }, "PUT")); }
    mark_(b, unread) { return this.put(b, { unread }, () => post(`/bots/${enc(b.id)}/seen`, { seq: unread ? Math.max(0, b.last_seq - 1) : b.last_seq })); }
    async hide(b) { const on = !b.hidden; await this.put(b, { hidden: on }, () => post(`/bots/${enc(b.id)}/mark`, { hidden: on }, "PUT")); if (on && b.hidden) Co.said(`${b.name} is hidden`, { text: "Undo", run: () => this.hide(b) }); }
    /* What stands in the second line: its state and what it is about, or the last words. */
    says(b) {
      const quiet = b.id !== open?.id && T.Drafts.get(b.id).trim(); if (["needs_you", "working", "failed"].includes(b.state)) return [Co.jobs.state(b.state), b.line];
      if (quiet) return [h("em", { class: "ms-draft" }, "Draft"), plain(quiet)]; if (b.state === "stopped") return [Co.jobs.state("stopped"), ""];
      const words = plain(b.last_message); return words ? [b.last_by && h("i", {}, b.last_by + ":"), words] : [null, first(b.job) || "New"];
    }
    row(key, r) {
      const was = JSON.stringify([r.href, r.name, r.sees, r.time, r.cls, r.face_]), old = this.rows.get(key); if (old?.was === was) return old.el;
      const [mark, words] = r.says(), kids = [r.face(), h("b", {}, r.name), h("time", {}, r.pinned && icon("pin"), r.time), h("span", { class: "ms-row__l" }, mark, words && " ", words), r.tag];
      const el = old?.el || h("a", { "data-k": "ms" + key, "data-m": "ms" + key, "data-id": key === "netie" ? null : key }); el.className = "ms-row" + (r.cls ? " " + r.cls : ""); el.setAttribute("href", r.href); el.replaceChildren(); Co.add(el, kids); this.rows.set(key, { was, el }); return el;
    }
    /* Kept in one place for as long as the pointer is on it. A chat that is new comes in where it belongs. */
    sorted(shown) {
      const at = (b) => b.state === "working" ? b.since || "" : b.last_at || "", best = [...shown].sort((a, b) => RANK(a) - RANK(b) || String(at(b)).localeCompare(String(at(a)))); if (!this.held) { this.order = best.map((b) => b.id); return best; }
      const now = new Map(this.order.map((id, i) => [id, i])); best.forEach((b, i) => { if (!now.has(b.id)) now.set(b.id, i - .5); }); return [...shown].sort((a, b) => now.get(a.id) - now.get(b.id));
    }
    draw() {
      const q = this.find.value.trim().toLowerCase(), out = []; this.search.hidden = bots.length < 8 && !q; const all = bots.filter((b) => !q || `${b.name} ${b.job} ${b.last_message}`.toLowerCase().includes(q)), away = all.filter((b) => b.hidden && b.state !== "needs_you" && !q && b.id !== open?.id), shown = this.sorted(all.filter((b) => !away.includes(b) || this.whole));
      if (Co.netie && (!q || "netie".includes(q))) { const n = netie, st = n?.asks ? "needs_you" : n?.doing ? "working" : ""; out.push(this.row("netie", { href: "#/messages/netie", face: () => Look.face("still", { size: 36, live: true }), name: "Netie", sees: [st, n?.doing, n?.last, n?.cards], says: () => st ? [Co.jobs.state(st), st === "working" ? n.doing : n.asks] : n?.cards ? [Co.jobs.state("ready"), `${Co.some(n.cards, "draft")} for you`] : [null, n?.last || (Co.edition === "personal" ? "Your assistant" : "Everybody and Netie")], time: n?.at ? when(n.at) : "", cls: "ms-row--netie" })); }
      for (const b of shown) { const nw = isNew(b), kit = Co.jobs.kit; out.push(this.row(b.id, { href: "#/messages/" + enc(b.id), face: () => faceFor(b, 38), face_: [b.face, b.team?.length, stateOf(b)], name: b.name, sees: [b.state, b.line, b.last_message, b.last_by, b.job, nw, T.Drafts.get(b.id), b.pinned, open?.id === b.id], says: () => this.says(b), time: b.state === "working" && b.since ? kit.since(b.since) : b.last_seq ? when(b.last_at) : "", pinned: b.pinned, tag: nw && h("i", { class: "ms-dot" }, h("span", { class: "sr" }, "New message")), cls: [nw && "is-new", b.hidden && "is-away"].filter(Boolean).join(" ") })); }
      if (!shown.length && (!q || !out.length)) out.push(h("p", { class: "ms-none mute" }, q ? `Nobody called "${this.find.value.trim()}".` : bots.length ? "Everybody is hidden" : "No helpers yet"));
      if (away.length) out.push(this.off ||= h("button", { type: "button", class: "ms-off", onclick: () => { this.whole = !this.whole; this.draw(); } })); if (away.length) { put(this.off, this.whole ? "Hide them again" : `${away.length} hidden`); this.off.setAttribute("aria-expanded", String(!!this.whole)); }
      const now = [...this.box.children]; if (now.length !== out.length || out.some((el, i) => el !== now[i])) { const had = document.activeElement?.dataset?.k; Look.move(this.box, () => this.box.replaceChildren(...out), "[data-m]"); if (had?.startsWith("ms")) this.box.querySelector(`[data-k="${CSS.escape(had)}"]`)?.focus({ preventScroll: true }); }
      this.mark();
    }
    mark() { const key = open?.key || ""; for (const a of this.box.querySelectorAll("a")) a.getAttribute("href") === "#/messages/" + (key.startsWith("netie") ? "netie" : enc(key)) ? a.setAttribute("aria-current", "true") : a.removeAttribute("aria-current"); }
  }

  /* ---- a job in the talk: the plan with Start and Change, then the running job, then what came out, all in one place ---- */
  class JobLine {
    constructor(job) {
      const card = Co.jobCard(job); this.more = h("div", { class: "ms-job__more" }); this.el = h("div", { class: "ms-job" }, card, this.more); this.put(job);
      const c = card.card, plain_ = c.put.bind(c); c.put = (j) => { const got = plain_(j); this.put(j); return got; };   /* the card asks for itself what is new; this hears it too */
    }
    /* A start is for the plan that is shown. When it changed meanwhile, the new one stands here first. */
    async start(j) { const card = this.el.firstChild.card; try { card.put(await post(`/jobs/${enc(j.id)}/start`, { seal: j.seal })); } catch (e) { if (e.status !== 409) throw e; await card.load(); Co.said(Co.jobs.kit.CHANGED); } }
    put(j) {
      const plan = j.state === "plan", over = ["ready", "done", "needs_you"].includes(j.state) && j.result, sees = JSON.stringify([j.state, j.seal, plan && j.steps, over && j.result]); if (this.sees === sees) return; if (this.field && plan) return; this.sees = sees; this.field = null;
      const files = over ? j.result.files || [] : [], words = over ? String(j.result.words || "").trim() : "";
      this.more.replaceChildren(); Co.add(this.more, [plan && h("ol", { class: "ms-plan" }, j.steps.map((s) => h("li", {}, Co.jobs.kit.face(s.who, 22), h("span", {}, h("b", {}, s.title), h("small", {}, [s.who?.name || "Netie", s.out].filter(Boolean).join(", ")))))), plan && !viewer() && h("div", { class: "acts" }, btn("Start", (e) => { const b = e.currentTarget; b.disabled = true; Co.act(() => this.start(j)).finally(() => { b.disabled = false; }); }, { class: "btn--main" }), btn("Change", () => this.change(j))), words && h("div", { class: "ms-said__t" }, Co.rich(words)), files.length > 0 && h("div", { class: "ms-files" }, files.map((f) => fileCard(j.room, { ...f, at: j.ended_at })))]);
    }
    /* In words. The new plan comes in the same place, and nothing starts by it. */
    change(j) {
      const last = this.more.lastElementChild, text = this.field = h("textarea", { class: "input", rows: 2, maxlength: 2000, placeholder: "Also the Penang branch", "aria-label": "What should be different?", oninput: () => T.fit(text, 160), onkeydown: (e) => { e.stopPropagation(); if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !coarse()) { e.preventDefault(); form.requestSubmit(); } else if (e.key === "Escape") shut(); } }), shut = () => { form.replaceWith(last); this.field = null; last.lastChild.focus({ preventScroll: true }); };
      const form = h("form", { class: "ms-change", onsubmit: (e) => { e.preventDefault(); const t = text.value.trim(); if (!t) return; Co.act(async () => { go.disabled = true; try { const got = await post(`/jobs/${enc(j.id)}/change`, { text: t }); this.field = null; this.el.firstChild.card.put(got); } finally { go.disabled = false; } }); } }, text, h("div", { class: "acts" }, go_(), btn("Cancel", shut, { class: "btn--quiet btn--small" }))), go = form.querySelector("[type=submit]"); last.replaceWith(form); text.focus();
    }
  }
  const go_ = () => h("button", { type: "submit", class: "btn btn--small" }, "Change the plan");

  let own = 0;
  /* Where the work of a chat is seen live: its computer, a drawing, a campaign (co-computers, co-flows, co-trail). Each reads for
     itself and hides when it has nothing. What the helpers do now stands in the talk, so the trail of a team's job stays away. */
  const trailOf = (id) => [Co.computers?.strip(id), Co.flows?.inChat(id), Co.trail ? Co.trail("room:" + id) : Look.slot("chat-trail")?.(id)].filter(Boolean);
  const dayLine = (d) => h("p", { class: "ms-mid ms-day" }, Co.daysFrom(d) === 0 ? "Today" : Co.daysFrom(d) === -1 ? "Yesterday" : Co.niceDay(d, true));

  /* The name over a chat is the way to what stands behind it. */
  const nameBtn = (chat, face, title, state, line) => h("button", { type: "button", class: "ms-name", "aria-expanded": String(!!side), "aria-controls": "ms-side", title: "What stands behind this name", onclick: () => showSide() }, face, h("span", {}, h("h2", { "data-record": chat.id }, title, icon("chev")), h("span", { class: "ms-name__s" }, state && Co.jobs.state(state), line)));

  /* ---- one chat with a helper ---- */
  const PAGE = 60, CHATS = new Map();
  class Chat {
    constructor(id) {
      Object.assign(this, { id, key: id, lines: new Map(), all: [], more: false, from: 0, view: null, live: "", own: [], jobs: new Map(), noJobs: false, line: "" }); this.name = this.bot?.name || "this helper";
      this.log = new T.Log({ cls: "ms-log", label: "Chat", older: () => this.older(), end: () => this.saw() });
      this.next = new T.Next({ base: () => "/bots/" + enc(id), busy: () => this.busy, back: (t) => this.write.fill(t, { add: true }), told: () => this.load().catch(() => {}) });
      this.write = new T.Box({ key: id, k: "ms-say", cls: "ms-write", place: "Write to " + this.name, next: this.next, send: (m) => this.say(m), works: () => this.busy, stop: () => this.halt(), can: () => this.can(), typed: (t) => this.face?.gaze?.(t ? "down" : "right") });
      this.trail = h("div", { class: "ms-trail" }); this.el = h("section", { class: "ms-chat", "aria-label": "Chat with " + this.name }, this.top = h("header", { class: "ms-top" }), this.trail, this.log.el, h("div", { class: "ms-foot" }, this.next.el, this.write.el)); this.write.takes(this.el); this.drawTop();
      Look.onMenu(this.log.in, (el) => el.menu?.(), "[data-say]");
    }
    get bot() { return bots.find((b) => b.id === this.id); }
    /* Also between the press on Send and the first word from the server. */
    get busy() { return !!(this.view?.busy || this.own.some((m) => m.state === "sending" || m.busy)) && !this.halted; }
    can() {
      const cmd = (this.cmds || []).map((c) => ({ title: c.title, what: c.hint, icon: c.slash === "memory" ? "list" : "note", run: () => c.say ? this.write.fill(`/${c.slash} `) : this.say({ text: "/" + c.slash, files: [] }) }));
      return [Co.jobs && { title: "Make a job", what: "A plan first, then a few helpers at once", icon: "board", run: () => { const t = this.write.text.value.replace(/^\/\S*\s*/, ""); this.write.fill(""); Co.jobs.make(t, { room: this.id }); } }, { title: "New routine", what: "The same work, by itself at a time", icon: "clock", run: () => { this.write.fill(this.write.text.value.replace(/^\/\S*$/, "")); beside().then((x) => x.routine(this)); } }, ...cmd].filter(Boolean);
    }
    /* Shown at once: in the talk, or under it as Next while a job runs. It stays, with a way to try again, when it does not go. */
    async say(m) {
      if (!this.own.includes(m)) { m.id = "own" + ++own; m.next = this.busy; m.at = Date.now(); this.own.push(m); } this.line = ""; this.halted = false; m.state = "sending"; m.why = ""; this.draw();
      if (!m.next) this.log.lead(this.lines.get(m.id).el); else this.log.follow();
      try {
        let text = m.text; const names = m.names ||= []; for (const f of m.files.slice(names.length)) { const r = await api(`/bots/${enc(this.id)}/files?name=${enc(f.name)}`, { method: "POST", body: f }); names.push(r.path); if (r.note) Co.said(`${f.name}: ${r.note}`); }
        if (names.length) text = `${text || "Please look at this."}\n\nFiles added: ${names.join(", ")}`;
        const r = await post(`/spaces/${enc(this.id)}/messages`, { text }); m.state = "sent"; m.sent = r.id || ""; m.busy = !r.error && !!r.run_id; if (r.error) Co.said("Your message is in the chat, but no AI model is connected, so nobody can answer yet."); if (this.halted && r.run_id) await this.halt(r.run_id);
        await this.load(); this.own = this.own.filter((x) => x !== m); this.draw(); refreshBots().catch(() => {});
      } catch (e) { if (m.state === "sent") { this.own = this.own.filter((x) => x !== m); this.draw(); return; } m.state = "failed"; m.lost = e.status === 0; m.why = e.status === 0 ? "No connection." : e.message; m.next = false; this.draw(); }
    }
    /* The line is back. What did not go out goes again, after a look whether it did arrive. */
    async again_() { const lost = this.own.filter((m) => m.lost); if (!lost.length) return; await this.load(); for (const m of lost) { const there = [...this.all, ...(this.view.next || [])].some((i) => i.text === m.text && Co.stamp(i.at) > m.at - 60000); if (there) this.own = this.own.filter((x) => x !== m); else { m.lost = false; await this.say(m); } } this.draw(); }
    async halt(run) {
      const id = typeof run === "string" ? run : this.view?.run_id; this.halted = true; this.draw(); if (!id) return;
      try { await post(`/runs/${enc(id)}/cancel`, {}); } catch (e) { this.halted = false; Co.said(e.message); } await this.load().catch(() => {}); this.halted = false; this.draw(); refreshBots().catch(() => {});
    }
    drawTop() {
      const b = this.bot || { id: this.id, name: this.name, team: [] }, v = this.view, wants = v ? v.asks.length > 0 || v.items.some((i) => i.kind === "question" && i.state === "open") : b.state === "needs_you", st = wants ? "needs_you" : this.busy || (!v && b.busy) ? "working" : "";
      const was = JSON.stringify([b.name, st, b.job, b.face, b.team?.length, !!side]); if (this.was === was) return; this.was = was; this.name = b.name; this.face = b.team?.length ? crowd(b, DOES[st] || "still", 34) : Look.who(b, { size: 34, state: DOES[st] || "still" });
      this.top.replaceChildren(h("a", { class: "icon ms-back", href: "#/messages", "aria-label": "Back to the chats" }, icon("back")), nameBtn(this, this.face, b.name, st, st ? "" : first(b.job)));
    }
    async load() {
      if (this.loading) { this.again = true; return this.loading; }
      this.loading = (async () => { do { this.again = false; this.take(await api(`/bots/${enc(this.id)}/chat?n=${PAGE}${this.view ? "" : "&unread=true"}`)); } while (this.again); })();
      if (!this.view || Date.now() - (this.jobsAt || 0) > 1500) this.findJobs(); try { await this.loading; } finally { this.loading = null; }
    }
    /* The newest page. What was read further up stays, when the two meet. */
    take(v) {
      const had = this.view, knew = new Set(this.all.map((i) => i.id)), at = this.all.findIndex((i) => i.seq && i.seq >= v.from); if (had && at > 0) this.all = [...this.all.slice(0, at), ...v.items]; else { this.all = v.items; this.more = v.cut; this.from = v.from; }
      this.view = v; if (!v.busy) this.live = ""; if (viewer()) v.seen = Math.max(v.seen, mineSeen.get(this.id));
      const fresh = v.items.filter((i) => i.kind === "said" && i.real && (had ? !knew.has(i.id) : v.seen && i.seq > v.seen)); if (fresh.length && !this.line && (!had || document.hidden || !(this.log.pinned || this.log.waits))) this.line = "said" + fresh[0].id;
      if (had && fresh.length && !this.log.pinned) this.log.fresh += fresh.length; this.draw(); if (had && fresh.length && this.log.pinned) { this.log.tail = this.lines.get("said" + fresh[0].id)?.el; this.log.settle(); } this.saw();
    }
    async older() {
      if (!this.more || !this.view) return; const v = await api(`/bots/${enc(this.id)}/chat?n=${PAGE}&before=${this.from}`), knew = new Set(this.all.map((i) => i.kind + i.id)); this.all = [...v.items.filter((i) => !knew.has(i.kind + i.id)), ...this.all]; this.more = v.cut && v.from < this.from; this.from = v.from; this.draw();
    }
    /* Read, as soon as its last line is on the screen and somebody can see it. */
    saw() {
      const v = this.view; if (!v || this !== open || document.hidden || !this.log.box.isConnected || !(this.log.pinned || this.log.atEnd()) || (this.told_ || 0) >= v.seq) return; this.told_ = v.seq; const b = this.bot; if (b) b.unread = false;
      if (viewer()) mineSeen.set(this.id, v.seq); else post(`/bots/${enc(this.id)}/seen`, { seq: v.seq }).catch(() => {}); count();
    }
    async findJobs() {
      if (this.noJobs || !Co.jobCard) return; this.jobsAt = Date.now(); let got; try { got = ((await api("/jobs?chat=" + enc(this.id))).jobs || []).filter((j) => j.kind === "job"); } catch (e) { if (e.status === 404) this.noJobs = true; return; }
      let change = false; for (const j of got) { const old = this.jobs.get(j.id); if (!old) { this.jobs.set(j.id, { at: +Co.stamp(j.made_at), line: null, job: j }); change = true; } else if (!old.line) old.job = j; } for (const id of this.jobs.keys()) if (!got.some((j) => j.id === id)) { this.jobs.delete(id); change = true; }
      if (change && this.view) this.draw();
    }
    keep(id, was, make) { const old = this.lines.get(id); if (old && old.was === was) return old.el; const el = make(); if (old) this.log.swap(old.el, el); this.lines.set(id, { was, el }); return el; }
    draw() {
      const v = this.view, out = []; this.drawTop(); this.write.draw(); if (!v) { this.log.put(this.own.length ? this.own.map((m) => this.keep(m.id, m.state + m.why, () => this.ours(m))) : [this.keep("bones", "", () => h("div", { class: "ms-bones", role: "status", "aria-label": "Loading" }, [58, 82, 44, 70].map((w, i) => h("div", { class: "bone" + (i % 3 ? "" : " is-mine"), style: `width:${w}%` }))))]); return; }
      if (this.el.isConnected) { if (!this.trail.firstChild) this.trail.append(...trailOf(this.id)); else Co.flows?.inChat(this.id); }
      const items = this.all, live = v.items.find((i) => i.kind === "live"), jobs = [...this.jobs.values()].sort((a, b) => a.at - b.at), floor = this.more && items.length ? +Co.stamp(items.find((i) => i.at)?.at) : 0; let day = "", at = 0, last = null;
      const mine = this.own.filter((m) => !(m.sent && (items.some((i) => i.id === m.sent) || v.next.some((i) => i.id === m.sent)))), talk = mine.filter((m) => !m.next), job = (x) => { x.line ||= new JobLine(x.job); return x.line.el; };
      const days = (t) => { const d = t && Co.iso(Co.stamp(t)); if (d && d !== day) { day = d; out.push(this.keep("day" + d, d + Co.iso(), () => dayLine(d))); } };
      if (this.more) out.push(this.keep("more", "", () => h("p", { class: "ms-mid ms-older", role: "status" }, "Older messages")));
      const empty = !talk.length && !v.asks.length && !v.busy && !jobs.length && !v.next.length && items.every((i) => i.kind === "routine"); if (empty) out.push(this.hello()); else for (const x of items) {
        if (x === live) continue; const t = x.at ? +Co.stamp(x.at) : 0; while (t && jobs[at] && jobs[at].at <= t) { const j = jobs[at++]; if (j.at >= floor) { days(j.job.made_at); out.push(job(j)); } }
        days(x.at); if (this.line === x.kind + x.id) out.push(this.keep("new", this.line, () => h("p", { class: "ms-new" }, h("span", {}, "New")))); const el = this.keep(x.kind + x.id, JSON.stringify(x), () => this[x.kind](x)); if (x.kind === "said" && x.text) last = el; out.push(el);
      }
      for (const j of jobs.slice(at)) if (j.at >= floor && !empty) { days(j.job.made_at); out.push(job(j)); }
      /* The words of a sent message give their place to the ones of the server, so nothing jumps. */
      for (const m of this.own) if (m.sent && this.lines.has(m.id)) { const here = this.lines.get("you" + m.sent)?.el; if (here) { this.log.swap(this.lines.get(m.id).el, here); this.lines.delete(m.id); } }
      for (const m of talk) { days(m.at); out.push(this.keep(m.id, m.state + m.why, () => this.ours(m))); }
      if (this.busy || live) out.push(this.now(live));
      for (const a of v.asks) out.push(this.keep("ask" + a.id, JSON.stringify(a), () => h("div", { class: "ms-card" }, Co.approvalCard(viewer() ? { ...a, own_hands: false } : a, () => { this.load().catch(() => {}); refreshBots().catch(() => {}); }, { space: this.id }))));
      const end = items.at(-1); for (const x of items) if (x.kind === "note" || x.kind === "stop") this.lines.get(x.kind + x.id)?.el.classList.toggle("is-last", x === end && !this.busy && !talk.length);
      if (last !== this.last_) { this.last_?.classList.remove("is-last"); last?.classList.add("is-last"); this.last_ = last; }
      this.log.put(out); this.next.draw([...v.next, ...mine.filter((m) => m.next).map((m) => ({ id: m.id, text: m.text || "Please look at this.", files: m.files.map((f) => ({ name: f.name })), by: "", state: m.state }))]);
    }
    /* what each line is */
    ours(m) { const t = m.text || "Please look at this."; return h("div", { class: "ms-you is-" + m.state }, h("div", { class: "ms-you__b" }, T.mine(t)), m.files.length > 0 && h("div", { class: "ms-you__f" }, m.files.map((f) => h("span", { class: "ms-chip" }, icon("file"), h("span", {}, f.name)))), h("p", { class: "ms-you__s", role: "status" }, m.state !== "failed" ? (m.state === "sending" ? "Sending" : "Sent") : ["Not sent. " + m.why + " ", h("button", { type: "button", class: "plain", onclick: () => this.say(m) }, "Try again"), " ", h("button", { type: "button", class: "plain", onclick: () => { this.own = this.own.filter((x) => x !== m); this.draw(); this.write.fill(m.text, { add: true }); if (m.files.length) this.write.add(m.files); } }, "Take it back")])); }
    you(x) {
      const el = h("div", { class: "ms-you" + (x.by ? " is-theirs" : ""), "data-say": "" }); return Co.add(el, [(x.by || x.to) && h("small", {}, x.by ? x.by.name + (x.to ? ` to ${x.to}` : "") : "To " + x.to), h("div", { class: "ms-you__b" }, T.mine(x.text)), x.files.length > 0 && h("div", { class: "ms-you__f" }, x.files.map((f) => chip(this.id, f))), T.foot(Co.stamp(x.at), () => [{ icon: "copy", text: "Copy", run: (t) => T.copy(t || x.text) }, !viewer() && { icon: "answer", text: "Answer this", run: (t) => this.write.quote(short(t || x.text)) }, !viewer() && { icon: "edit", text: "Write it again", far: true, run: () => this.write.fill(x.text) }, !viewer() && Co.jobs && { icon: "board", text: "Make it a job", far: true, run: () => Co.jobs.make(x.text, { room: this.id }) }].filter(Boolean), el)]);
    }
    said(x) {
      const el = h("div", { class: "ms-said", "data-say": "" }), good = () => Co.act(async () => { const on = !x.good, b = el.querySelector(".ms-good"), show = (v) => { x.good = v; b?.setAttribute("aria-pressed", String(v)); }; show(on); try { await post(`/bots/${enc(this.id)}/good`, { message_id: x.id, on }); Co.said(on ? "Noted. It will do it like this again" : "Taken back"); side?.load(); } catch (e) { show(!on); throw e; } });
      const acts = () => [{ icon: "copy", text: "Copy", run: (t) => T.copy(t || x.text) }, !viewer() && { icon: "answer", text: "Answer this", run: (t) => this.write.quote(short(t || x.text)) }, x.real && !viewer() && { icon: "thumb", text: "Good answer", on: !!x.good, cls: "ms-good", title: "Good. It will do it like this again", run: good }, !viewer() && Co.jobs && { icon: "board", text: "Make it a job", far: true, run: (t) => Co.jobs.make(t || this.asked(x) || x.text, { room: this.id }) }, x.real && !viewer() && Co.skills?.fromJob && { icon: "skills", text: "Do it like this every time", far: true, run: () => Co.skills.fromJob(this.id, x.id) }].filter(Boolean);
      return Co.add(el, [T.steps(x.results, x.seconds), x.text && h("div", { class: "ms-said__t" }, Co.rich(x.text)), x.files?.length > 0 && h("div", { class: "ms-files" }, x.files.map((f) => fileCard(this.id, { ...f, at: x.at }))), x.text && T.foot(Co.stamp(x.at), acts, el), x.real && Co.skills?.under(this.id, x.id)]);
    }
    /* What was asked before an answer: that is what a job would do again. */
    asked(x) { const i = this.all.indexOf(this.all.find((y) => y.kind === "said" && y.id === x.id)); return this.all.slice(0, i).filter((y) => y.kind === "you").at(-1)?.text || ""; }
    handed(x) {
      const body = h("div", { class: "ms-handed__t", hidden: true }), names = x.parts.flatMap((p, i) => [i > 0 && (i === x.parts.length - 1 ? " and " : ", "), h("button", { type: "button", class: "ms-from", "aria-expanded": "false", onclick: (e) => show(p, e.currentTarget) }, Look.who(p.who, { size: 22, state: p.ok ? "done" : "still" }), h("b", {}, p.who.name))]), el = h("div", { class: "ms-handed" }, h("p", { class: "ms-mid" }, h("span", {}, "From"), names), body);
      const show = (p, b) => { const same = !body.hidden && body.dataset.id === p.id; for (const o of el.querySelectorAll(".ms-from")) o.setAttribute("aria-expanded", String(o === b && !same)); body.hidden = same; body.dataset.id = p.id; body.replaceChildren(h("p", { class: "mute small" }, `${p.who.name}, ${Co.clock(Co.stamp(p.at))}`), ...Co.rich(p.text), ...(p.files.length ? [h("div", { class: "ms-you__f" }, p.files.map((f) => chip(this.id, f)))] : [])); };
      return el;
    }
    routine(x) { return h("p", { class: "ms-mid" }, icon("clock"), h("span", {}, "Routine made:"), h("button", { type: "button", class: "ms-from", onclick: () => showSide("routines") }, h("b", {}, x.name)), !x.on && h("span", {}, "(off)")); }
    stop() { return h("div", { class: "ms-mid ms-over" }, h("p", {}, Co.jobs.state("stopped")), !viewer() && btn("Go on", () => this.say({ text: "Go on.", files: [] }), { class: "btn--small" })); }
    note(x) { return h("div", { class: "ms-mid ms-over" + (x.failed ? " is-bad" : "") }, h("p", {}, x.failed && Co.jobs.state("failed"), h("span", {}, x.text)), x.retry && !viewer() && btn("Try again", (e) => { const b = e.currentTarget; b.disabled = true; Co.act(async () => { try { const r = await post(`/bots/${enc(this.id)}/next/go`, {}); await this.load(); if (!r.run_id) Co.said("There is nothing to try again."); } finally { b.disabled = false; } }); }, { class: "btn--small" })); }
    question(x) { return h("div", { class: "ms-card" }, questionCard(x, () => { this.load().catch(() => {}); refreshBots().catch(() => {}); })); }
    /* What happens now, with the time and with who helps. The words of the answer come in under it. */
    now(x) {
      const v = this.view; this.live_ ||= new T.Live({ cls: "ms-said ms-live", face: Look.who(this.bot || { id: this.id }, { size: 26, look: "down" }), mate: (t) => Look.who(t, { size: 20, look: "down" }) }); this.live_.el.key = "live";
      this.live_.set({ text: this.halted ? "Stopping" : v.busy ? v.now || "Thinking" : "Reading it", did: x?.results || [], elapsed: v.busy ? v.elapsed : 0, waits: v.asks.length > 0, words: this.live, team: (v.team || []).filter((t) => t.busy).map((t) => ({ ...t, now: t.now })) }); return this.live_.el;
    }
    /* Nothing was said yet: what it can really do now, one press each (chat_ideas.py). */
    hello() {
      const b = this.bot || {}; return this.keep("hello", (b.job || "") + b.name, () => {
        const ideas = h("div", { class: "ms-ideas" }), file = !viewer() && btn("Add a file", () => this.write.pick.click(), { class: "btn--small" }), put_ = (xs) => { ideas.replaceChildren(...xs.map((x) => h("button", { type: "button", onclick: () => this.say({ text: x.text, files: [] }) }, icon(x.icon), h("span", {}, h("b", {}, x.text), h("small", {}, x.from)), icon("send")))); if (file) file.hidden = xs.length > 2; };
        let tries = 0; const ask = async () => { const got = await api(`/bots/${enc(this.id)}/ideas`).catch(() => ({ ideas: [], soon: false })); put_(got.ideas); if (got.soon && tries++ < 6 && !this.all.some((i) => i.kind === "you")) setTimeout(ask, 1500 + tries * 700); }; if (!viewer()) ask();
        return h("div", { class: "ms-hello" }, Look.who(b, { size: 56, look: "down" }), h("h3", {}, b.name || "New helper"), b.job && h("p", { class: "mute" }, b.job), ideas, file); });
    }
    start() {
      let wait = 1000, timer = 0; const ring = () => { if (timer) return; timer = setTimeout(() => { timer = 0; this.load().catch(() => {}); refreshBots().catch(() => {}); if (side?.id === this.id) side.load().catch(() => {}); }, 160); };
      const listen = () => {
        let cut = false; const s = this.bell = new EventSource(`/crew/spaces/${enc(this.id)}/events`); s.onopen = () => { wait = 1000; this.el.classList.remove("is-cut"); if (this.wasCut) { this.wasCut = false; this.again_().catch(() => {}); } };
        for (const e of ["message", "agent", "run", "confirm", "question", "read", "resync"]) s.addEventListener(e, () => { if (e === "message") this.live = ""; ring(); Co.trailRing?.(); });
        s.addEventListener("delta", (e) => { this.live += JSON.parse(e.data).text || ""; this.paint ||= requestAnimationFrame(() => { this.paint = 0; if (this.view?.busy && this.live_?.el.isConnected) { this.live_.set({ text: this.view.now || "Thinking", did: this.live_.did, elapsed: this.view.elapsed, words: this.live, team: [] }); } }); });
        s.onerror = () => { if (this.bell !== s || cut) return; cut = true; s.close(); this.wasCut = true; this.el.classList.add("is-cut"); setTimeout(() => { if (this.bell === s) { this.load().catch(() => {}); listen(); } }, wait); wait = Math.min(wait * 2, 15000); };
      };
      listen(); this.beat = setInterval(() => { if (!document.hidden && this.view?.busy) this.load().catch(() => {}); }, 3000); this.look = () => { if (!document.hidden) this.saw(); }; document.addEventListener("visibilitychange", this.look);
      if (!this.cmds) api(`/bots/${enc(this.id)}/can`).then((c) => { this.cmds = c; }, () => {});
    }
    /* Left, not thrown away: the next time it is there at once, and where you were in it. */
    end() { const b = this.bell; this.bell = null; b?.close(); clearInterval(this.beat); document.removeEventListener("visibilitychange", this.look); this.write.end(); this.log.leave(); this.line = ""; this.trail.replaceChildren(); }
  }
  /* What is quoted: what was marked, or the beginning. */
  const short = (t) => { const s = String(t).split("\n").filter((l) => !/^\s*\|/.test(l)).join("\n").replace(/\*\*|^#+\s/gm, "").trim(); return s.length > 320 ? s.slice(0, 300).replace(/\s+\S*$/, "") + " ..." : s; };
  /* A chat you point at is read before you press. */
  function ahead(id) { if (id === open?.id || !bots.some((b) => b.id === id)) return; const c = chatOf(id); if (!c.view && !c.loading) c.load().catch(() => {}); }
  function chatOf(id) { let c = CHATS.get(id); if (c) CHATS.delete(id); else c = new Chat(id); CHATS.set(id, c); if (CHATS.size > 12) for (const [k, old] of CHATS) { if (old !== open && old !== c && !old.own.length) { old.log.stop(); CHATS.delete(k); break; } } return c; }

  /* Netie's chat is the company room, or a private thread. Its talk and its drafts come from co-netie.js. */
  class Room {
    constructor(thread) {
      this.thread = thread; this.key = "netie" + (thread ? "/t/" + thread : ""); this.name = "Netie"; this.id = "netie"; this.trail = h("div", { class: "ms-trail" });
      this.talk = new Co.netie.Talk({ thread }); this.write = this.talk.write; this.talk.changed = (v) => { this.view = v; this.drawTop(); netieState(v); if (v.space_id && !this.trail.firstChild) this.trail.append(...trailOf(v.space_id)); else { Co.trailRing?.(); if (v.space_id) Co.flows?.inChat(v.space_id); } if (side?.id === "netie") side.load().catch(() => {}); };
      this.el = h("section", { class: "ms-chat ms-chat--netie", "aria-label": "Chat with Netie" }, this.top = h("header", { class: "ms-top" }), this.trail, this.talk.el); this.write.takes(this.el); this.drawTop();
    }
    drawTop() {
      const v = this.view, people = v && !v.me.alone ? [...new Set([v.me.name, ...v.people])].filter((n) => n !== "person") : [], st = v?.asks?.length ? "needs_you" : v?.doing ? "working" : "", line = st ? "" : this.thread ? "Only you see this" : people.length > 1 && Co.edition !== "personal" ? (people.length > 4 ? `${people.slice(0, 3).join(", ")} and ${people.length - 3} more` : people.join(", ")) : "Asks before anything leaves " + (Co.edition === "personal" ? "your computer" : "the company");
      const was = JSON.stringify([st, line, !!side]); if (this.was === was) return; this.was = was; this.face ||= Look.face("still", { size: 32, live: true });
      this.top.replaceChildren(h("a", { class: "icon ms-back", href: "#/messages", "aria-label": "Back to the chats" }, icon("back")), nameBtn(this, this.face, this.thread ? "Netie, private" : "Netie", st, line));
    }
    async load() { await this.talk.load(); }
    start() { Co.netie.live.open(this.thread ? "" : this.talk.view?.space_id); this.talk.start(); }
    end() { this.talk.end(); }
  }

  /* ---- behind the name (co-beside.js). A column on a wide screen, a page that slides over the chat on a phone ---- */
  let side = null, wants = null, went = false;
  const beside = async () => { if (!Co.beside) await Co.load?.("beside"); return Co.beside; };
  const remember = (v) => { try { localStorage.setItem("netie:side", v); } catch { /* private window */ } };
  const roomy = () => { let was = ""; try { was = localStorage.getItem("netie:side"); } catch { /* private window */ } return innerWidth >= 1280 && was !== "0" && (innerWidth >= 1500 || was === "1"); };
  /* No word: open or close. A part's name: open at that part. On a phone it has an address of its own, so Back closes it. */
  function showSide(want) {
    if (!open || !root) return; const on = typeof want === "string" ? true : want === undefined ? !side : want; if (typeof want === "string") wants = want; const here = keyOf(Co.route().id);
    if (narrow() && on !== here.about) { if (on) { went = true; Co.go(`messages/${open.key}/about`); } else if (history.state?.about) history.back(); else Co.go("messages/" + open.key); return; } if (!narrow() && typeof want !== "string") remember(on ? "1" : "0"); setSide(on);
  }
  async function setSide(on, quick) {
    const chat = open; if (on && side?.id === chat.id && side.chat === chat) { side.want(wants); wants = null; Co.act(() => side.load()); return; } if (side) { const old = side.el; side = null; if (old.contains(document.activeElement)) setTimeout(() => chat.top.querySelector(".ms-name")?.focus({ preventScroll: true })); if (quick || !narrow() || Look.calm()) old.remove(); else old.animate([{ transform: "none" }, { transform: "translateX(100%)" }], { duration: 180, easing: "cubic-bezier(.4,0,.8,.4)" }).finished.finally(() => old.remove()); }
    root.classList.toggle("has-side", on); if (on) { const kit = await beside(); if (open !== chat || side) return; side = new kit.Side(chat, { close: () => showSide(false) }); side.want(wants); wants = null; root.append(side.el); if (narrow() && !quick && !Look.calm()) side.el.animate([{ transform: "translateX(100%)" }, { transform: "none" }], { duration: 220, easing: "cubic-bezier(.2,.7,.2,1)" }); if (narrow()) side.el.focus({ preventScroll: true }); Co.act(() => side.load()); } chat.was = ""; chat.drawTop();
  }
  Co.newHelper = (need = "") => Co.act(async () => (await beside()).hire(need));

  /* ---- the page ---- */
  async function refreshBots() { bots = (await api("/bots")).map((b) => ({ team: [], ...b })); S.bots = bots; news(); open?.drawTop?.(); return bots; }
  function news() { if (open) { const b = bots.find((x) => x.id === open.id); if (b && b.unread && open.told_ >= b.last_seq) b.unread = false; } list?.draw(); count(); }
  function count() { const n = bots.filter((b) => b.state === "needs_you" || (isNew(b) && !b.hidden)).length, b = $("railMessages"), ask = bots.some((x) => x.state === "needs_you"); if (!b) return; b.textContent = n; b.hidden = !n; b.classList.toggle("is-ask", ask); b.setAttribute("aria-label", n + (ask ? " need you" : " new")); }
  async function netieState(room) { if (!Co.netie) return; if (room?.private) return; try { const [d, r] = await Promise.all([Co.netie.api("/dock"), room || Co.netie.api("/room")]), m = r.messages.at(-1); netie = { doing: r.doing || d.doing, asks: r.asks?.[0]?.title || "", cards: d.cards.length + d.more, last: m ? (m.kind === "person" ? (m.me ? "You: " : m.who.split(" ")[0] + ": ") : "") + plain(m.text) : "", at: m?.at }; } catch { netie = null; } list?.draw(); }
  function pick(key) { if (key === "netie" || key.startsWith("netie/")) return Co.netie ? key : ""; if (key) return bots.some((b) => b.id === key) ? key : null; return narrow() ? "" : Co.netie ? "netie" : bots[0]?.id || ""; }
  const middle = (el) => { root.querySelector(".ms-chat")?.remove(); root.querySelector(".ms-who").after(el); };
  const drop = () => { if (side) { side.el.remove(); side = null; } root.classList.remove("has-side"); };
  const lone = (el) => { open?.end(); open = null; drop(); middle(h("section", { class: "ms-chat ms-chat--none" }, h("a", { class: "icon ms-back", href: "#/messages", "aria-label": "Back to the chats" }, icon("back")), h("div", { class: "ms-hello" }, el))); list.draw(); };
  async function show(r) {
    const want = keyOf(r.id); let key = pick(want.key); if (key === null) { await refreshBots(); key = pick(want.key); } const was = root.dataset.at; root.dataset.at = key === "" ? "list" : "chat"; document.body.dataset.chat = key === "" ? "" : "1";
    if (key === null) return lone([h("h3", {}, "Not found"), h("p", { class: "mute" }, "This helper was removed, or the link is old."), btn("New helper", () => Co.newHelper(), { class: "btn--main" })]);
    if (!key) return lone([h("h3", {}, "Who do you need?"), h("p", { class: "mute" }, "A helper does one job, with its own chat and files."), !viewer() && btn("New helper", () => Co.newHelper(), { class: "btn--main" })]);
    if (want.about && went) history.replaceState({ about: 1 }, ""); went = false;   /* came from the chat, so closing it goes back there */ if (open?.key === key) { if (narrow() || want.about) setSide(want.about); return open.load(); }
    open?.end(); const stays = !!side && !narrow(); if (side) { side.el.remove(); side = null; } const chat = key.startsWith("netie") ? new Room(key.startsWith("netie/t/") ? key.slice(8) : "") : chatOf(key), there = !!chat.view; open = chat; middle(chat.el);
    /* The frame is there at once, and what was read before. Then what is new comes in. */
    if (narrow() && was === "list" && !Look.calm()) chat.el.animate([{ transform: "translateX(28px)", opacity: 0 }, { transform: "none", opacity: 1 }], { duration: 180, easing: "cubic-bezier(.2,.7,.2,1)" }); if (chat.draw) { chat.draw(); chat.log.come(); } list.draw(); count(); const with_ = want.about || (!narrow() && (stays || roomy())); root.classList.toggle("has-side", with_ && !narrow()); if (with_) setSide(true, true);
    const t = chat.write?.text; if (t && !coarse() && !Look.inside) t.focus({ preventScroll: true });
    try { await chat.load(); } catch (e) { if (open !== chat || there) return; lone([h("h3", {}, "This chat could not be loaded"), h("p", { class: "mute" }, e.message), btn("Try again", () => Co.act(() => show(r)), { class: "btn--main" })]); return; }
    if (open !== chat) return; chat.start(); if (chat.log && !there) { const at = chat.line && chat.lines.get("new")?.el; if (at) chat.log.show(at); else chat.log.follow(); } chat.saw?.();
  }

  /* An iPhone and an iPad lay the keyboard over the page. There the chat takes the part that is left, so the box stands on the keyboard. */
  function keys() {
    const v = globalThis.visualViewport; if (!root || !v) return; const on = coarse() && innerHeight - v.height > 120 && root.contains(document.activeElement); if (!on) { root.classList.remove("has-keys"); return; }
    if (!root.classList.contains("has-keys")) { const at = root.getBoundingClientRect(); root.style.setProperty("--keys-left", at.left + "px"); root.style.setProperty("--keys-wide", at.width + "px"); root.classList.add("has-keys"); }
    root.style.setProperty("--keys-top", Math.round(v.offsetTop) + "px"); root.style.setProperty("--keys-high", Math.round(v.height) + "px");
  }
  globalThis.visualViewport?.addEventListener("resize", keys); globalThis.visualViewport?.addEventListener("scroll", keys); addEventListener("focusout", () => setTimeout(keys, 60));

  Co.page("messages", { title: "Chat", icon: "messages",
    async render(el, r) {
      open?.end(); open = null; side = null; list = new List(); root = h("div", { class: "ms", "data-at": keyOf(r.id).key ? "chat" : "list" }, list.el, h("section", { class: "ms-chat" })); document.body.dataset.chat = keyOf(r.id).key ? "1" : ""; const news_ = refreshBots(); if (!bots.length) await news_; else news_.catch(() => {}); list.draw(); el.append(root); netieState();
      /* A chat reads its place from the page, so it is opened when the page is on the screen. */
      const go = () => root?.isConnected ? show(r) : requestAnimationFrame(go); setTimeout(() => Co.act(go));
    },
    update: (r) => show(r),
    keys(e) { if (e.key === "Escape" && side && innerWidth < 1280) { showSide(false); return true; } const q = open?.el.querySelector(".ask-q[data-state=open]"); if (q && /^[1-4]$/.test(e.key)) return q.press(+e.key - 1); if (e.key === "/") { if (list.search.hidden) Co.find(); else list.find.focus(); return true; } return false; } });
  addEventListener("hashchange", () => { if (Co.route().page !== "messages") { open?.end(); open = side = list = root = null; document.body.dataset.chat = ""; } });
  Look.key("/", "Find a chat", null, "Chat"); Look.key("1 to 4", "Press a choice of the open question", null, "Chat"); Look.key("Up", "Change what you wrote last, while it waits", null, "Chat");
  Look.news((b) => { bots = b.map((x) => ({ team: [], ...x })); if (list) { news(); netieState(); } else count(); });
  Co.write = (id, text) => { const key = id || (Co.netie ? "netie" : bots[0]?.id || ""); if (key === "netie") { Look.dock.open(text); return; } if (!key) { Co.newHelper(text); return; } T.Drafts.set(key, text); if (open?.key === key) { open.write.fill(text); return; } const c = CHATS.get(key); if (c) c.write.text.value = text; Co.go("messages/" + key); };
  Co.chat = { faceFor, crowd, fileCard, openFile, first, refresh: refreshBots, all: () => bots, get open() { return open; } };
})();

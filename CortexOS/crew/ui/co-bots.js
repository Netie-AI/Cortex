"use strict";
/* Messages: the helpers and Netie as people you write to. Three columns: who, the chat, and what stands beside it.
   Pages: #/messages, #/messages/netie, #/messages/netie/t/<private thread>, #/messages/<helper>.
   The server gives a chat in plain words (helper_chat.py). Everything goes in as text nodes; nothing here writes markup.

   Shared with the other pages:
     Co.write(id, text)            opens a chat with the text ready in the box. id "" is Netie
     Co.questionCard(q, then)      a question with its choices as buttons; then(row) runs after the answer
     Co.approvalCard(a, then)      an approval, in full. It never looks like a question
     Co.firstPage(helper, file)    the first page of a file, drawn small from its own words and rows
     Co.starters()                 questions this company's own figures can answer. An empty list when there are none */
(() => {
  const { h, btn, link, api } = Co, enc = encodeURIComponent, $ = (id) => document.getElementById(id);
  const icon = Look.icon, coarse = () => matchMedia("(pointer: coarse)").matches, phone = () => innerWidth <= 760;
  const when = (t) => { const d = Co.stamp(t); if (!d) return ""; const n = Co.daysFrom(Co.iso(d)); return n === 0 ? Co.clock(d) : n === -1 ? "Yesterday" : n > -7 && n < 0 ? d.toLocaleDateString("en-GB", { weekday: "short" }) : Co.niceDay(Co.iso(d)); };
  const post = (path, json, method = "POST") => api(path, { method, json });
  const tool = (name, label, run, more = {}) => h("button", { type: "button", class: "icon", title: label, "aria-label": label, onclick: run, ...more }, icon(name));
  const smooth = () => Look.calm() ? "auto" : "smooth";

  /* ---- words: paragraphs, lists, bold and small tables, built as nodes ---- */
  /* still: words that are coming in at this moment. They are drawn again and again, so nothing in them is looked up yet. */
  function rich(text, still = false) {
    const say = (t) => Co.linked(t.replace(/`([^`]+)`/g, "$1"), { still }), bold = (s) => s.split(/\*\*([^*]+)\*\*/g).map((p, i) => i % 2 ? h("b", {}, say(p)) : say(p));
    const lines = String(text || "").replace(/\r/g, "").split("\n"), out = [], isNum = (v) => /^[A-Z$]{0,4}\s?-?[\d,]+(\.\d+)?%?$/.test(v) && /\d/.test(v);
    for (let i = 0; i < lines.length;) {
      const l = lines[i];
      if (/^\s*\|.*\|\s*$/.test(l) && /^\s*\|[\s:|-]+\|\s*$/.test(lines[i + 1] || "")) {
        const cells = (x) => x.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim()), head = cells(l), body = []; i += 2;
        while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) body.push(cells(lines[i++]));
        const num = head.map((_, k) => body.length > 0 && body.every((r) => !r[k] || isNum(r[k])));
        out.push(h("div", { class: "ms-table", tabindex: "0", role: "region", "aria-label": "Table" }, h("table", { class: "grid" }, h("thead", {}, h("tr", {}, head.map((c, k) => h("th", { class: num[k] ? "num" : null }, c)))), h("tbody", {}, body.map((r) => h("tr", {}, head.map((_, k) => h("td", { class: num[k] ? "num" : null }, bold(r[k] || ""))))))))); continue;
      }
      const m = /^\s*([-*]|\d+[.)])\s+/.exec(l);
      if (m) { const items = []; while (i < lines.length && /^\s*([-*]|\d+[.)])\s+/.test(lines[i])) items.push(h("li", {}, bold(lines[i++].replace(/^\s*([-*]|\d+[.)])\s+/, "")))); out.push(h(/\d/.test(m[1]) ? "ol" : "ul", {}, items)); continue; }
      if (!l.trim()) { i++; continue; }
      const p = []; while (i < lines.length && lines[i].trim() && !/^\s*([-*]|\d+[.)])\s+|^\s*\|/.test(lines[i])) { if (p.length) p.push(h("br")); p.push(bold(lines[i++].replace(/^#{1,6}\s+/, ""))); }
      out.push(h("p", {}, p.length ? p : bold(lines[i++])));
    }
    return out;
  }

  /* ---- what to ask first: only what this company's own figures can answer ---- */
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
  Co.firstPage = firstPage; Co.rich = rich;
  const about = (f) => [kindOf(f), f.size ? (f.size < 1024 ? f.size + " bytes" : f.size < 1048576 ? Math.round(f.size / 1024) + " KB" : (f.size / 1048576).toFixed(1) + " MB") : ""].filter(Boolean).join(", ");
  function fileCard(bot, f) {
    return h("figure", { class: "fcard" }, h("button", { type: "button", class: "fcard__page", "aria-label": "Open " + f.name, onclick: () => Co.act(() => openFile(bot, f)) }, firstPage(bot, f)),
      h("figcaption", {}, h("span", {}, h("b", { title: f.name }, f.name), h("small", {}, about(f))), h("a", { class: "icon", href: from(bot, f), download: "", title: "Download", "aria-label": "Download " + f.name }, icon("down"))));
  }
  Co.chatFile = fileCard;
  const chip = (bot, f) => h("button", { type: "button", class: "ms-chip", onclick: () => Co.act(() => openFile(bot, f)) }, icon("file"), f.name);
  async function openFile(bot, f) {
    let body = firstPage(bot, f, true);
    if (f.path) { const d = await api(at(bot, f, "preview")); if (d.kind === "table") body = Co.table(d.columns, d.rows, (_c, v) => v, (c) => { const i = d.columns.indexOf(c); return d.rows.length > 0 && d.rows.every((r) => !r[i] || /^-?[\d,.]+%?$/.test(r[i])); }); else if (d.kind === "text") body = h("div", { class: "ms-read" }, /\.md$/i.test(f.name) ? rich(d.text) : h("pre", {}, d.text)); if (d.truncated) body = [body, h("p", { class: "mute small" }, "This shows the first part. Download it for all of it.")]; }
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

  /* ---- an approval: every step in full. Its own card, its own colour, its own route ---- */
  function approvalCard(a, then, { bare } = {}) {
    const el = h("section", { class: "ask-y", "aria-label": "Needs your yes" }), steps = a.kind === "action" && a.lines.length > 1, off = (v) => el.querySelectorAll("button").forEach((b) => { b.disabled = v; });
    const say = (body) => Co.act(async () => { off(true); try { await post("/confirms/" + enc(a.id), body); then?.(); } finally { off(false); } });
    return Co.add(el, [!bare && h("h3", {}, a.title), h(steps ? "ol" : "div", { class: "ask-y__steps" }, a.lines.map((t) => h(steps ? "li" : "p", {}, t))), h("div", { class: "acts" }, btn(a.yes, () => say({ approved: true }), { class: "btn--main" }), btn(a.no, () => say({ approved: false })), a.own_hands && btn("I will do it myself", () => say({ approved: false, takeover: true }), { class: "btn--quiet" }))]);
  }
  Co.approvalCard = approvalCard;

  /* ---- steps with a tick or a cross. While a job runs all of them show, newest last ---- */
  const stepLine = (r) => h("li", { class: r.ok ? null : "is-bad" }, icon(r.ok ? "check" : "cross"), h("span", {}, h("span", { class: "sr" }, r.ok ? "Done: " : "Not done: "), r.text, r.why && h("small", {}, r.why)));
  function results(rs, all) {
    if (!rs?.length) return null; if (all) return h("ul", { class: "ms-did" }, rs.map(stepLine));
    const main = rs.filter((r) => r.main), rest = rs.length - main.length, ul = h("ul", { class: "ms-did" }, main.map(stepLine)); if (!rest) return ul;
    const b = h("button", { type: "button", class: "ms-steps", "aria-expanded": "false", onclick: () => { ul.replaceChildren(...rs.map(stepLine)); ul.hidden = false; b.remove(); } }, `${main.length ? "and " : ""}${Co.some(rest, "step")} on the way`, icon("chev")); ul.hidden = !main.length;
    return h("div", { class: "ms-didbox" }, ul, b);
  }
  Co.steps = results;

  /* ---- the list: Netie first, then everybody by the time of the last word ---- */
  const seen = { get: (id) => { try { return localStorage.getItem("seen:" + id) || ""; } catch { return ""; } }, set: (id, v) => { try { if (v) localStorage.setItem("seen:" + id, v); } catch { /* private window */ } } };
  const plain = (t) => String(t || "").replace(/^\s*\|.*$/gm, "").replace(/\*\*|`|^#+\s/gm, "").replace(/\s+/g, " ").trim();
  const stateOf = (b) => b.questions || b.needs_you ? "waiting" : b.busy ? "working" : "still";
  let bots = [], netie = null, open = null, root = null, list = null;
  const isNew = (b) => !b.busy && b.id !== open?.id && b.last_at && b.last_message && b.last_at > seen.get(b.id);
  /* A room with several helpers: the lead in front, one of the others looking out from behind it. */
  const crowd = (b, state, size = 38, look = "right") => h("span", { class: "crowd", style: `width:${size}px;height:${size}px` }, Look.who(b.team[0], { size: Math.round(size * .66), look: "left" }), Look.who(b, { size: Math.round(size * .82), state, look }));
  const faceFor = (b, size, look) => b.team?.length ? crowd(b, stateOf(b), size, look) : Look.who(b, { size, state: stateOf(b), look });
  Co.helperFace = faceFor;

  class List {
    constructor() {
      this.find = h("input", { class: "input", type: "search", placeholder: "Search", "aria-label": "Find a chat", autocomplete: "off", oninput: () => this.draw(), onkeydown: (e) => { if (e.key === "ArrowDown") { e.preventDefault(); this.box.querySelector("a")?.focus(); } } });
      this.box = h("nav", { class: "ms-list", "aria-label": "Chats" }); this.rows = new Map();
      this.el = h("aside", { class: "ms-who" }, h("header", {}, h("h1", {}, "Chat"), (() => { const b = tool("find", "Find or do something", () => Co.find()); b.classList.add("only-phone", "ms-findany"); return b; })(), tool("plus", "New helper", () => newHelper())), h("div", { class: "ms-find" }, icon("find"), this.find), this.box, h("footer", {}, h("button", { type: "button", class: "plain", onclick: () => Co.act(() => mapHome()) }, "Find work to hand over")));
      this.box.addEventListener("keydown", (e) => { if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return; const all = [...this.box.querySelectorAll("a")], i = all.indexOf(document.activeElement), to = all[i + (e.key === "ArrowDown" ? 1 : -1)]; e.preventDefault(); e.stopPropagation(); (to || (i === 0 ? this.find : null))?.focus(); });
    }
    row(key, r) {
      const { href, face, name, last, time, tag, cls } = r, was = JSON.stringify([href, name, last, time, tag, cls]), old = this.rows.get(key); if (old?.was === was) return old.el;
      const el = h("a", { class: "ms-row" + (cls ? " " + cls : ""), href, "data-k": "ms" + key, "data-m": "ms" + key }, face(), h("b", {}, name), h("time", {}, time), h("span", { class: "ms-row__l" }, last), tag && h("em", { class: "ms-tag ms-tag--" + tag[0] }, tag[0] === "new" ? h("span", { class: "sr" }, tag[1]) : tag[1]));
      this.rows.set(key, { was, el }); return el;
    }
    draw() {
      const q = this.find.value.trim().toLowerCase(), shown = bots.filter((b) => !q || `${b.name} ${b.job} ${b.last_message}`.toLowerCase().includes(q)), out = [];
      if (Co.netie && (!q || "netie".includes(q))) out.push(this.row("netie", { href: "#/messages/netie", face: () => Look.face("still", { size: 36, live: true }), name: "Netie", last: netie?.doing || netie?.last || (Co.edition === "personal" ? "Your assistant" : "The company room"), time: netie?.at ? when(netie.at) : "", tag: netie?.cards ? ["ready", netie.cards + " ready"] : null, cls: "ms-row--netie" + (netie?.doing ? " is-busy" : "") }));
      for (const b of shown) out.push(this.row(b.id, { href: "#/messages/" + enc(b.id), face: () => faceFor(b, 38), name: b.name, last: b.busy ? b.now || "Working" : plain(b.last_message) || "Has not done anything yet", time: b.busy ? "Now" : when(b.last_at), tag: b.questions ? ["ask", "Asks you"] : b.needs_you ? ["ask", "Needs a yes"] : isNew(b) ? ["new", "New message"] : null, cls: [b.busy && "is-busy", isNew(b) && "is-new"].filter(Boolean).join(" ") }));
      if (!shown.length && (!q || !out.length)) out.push(h("p", { class: "ms-none mute" }, q ? `Nobody called "${this.find.value.trim()}".` : "No helpers yet. Press the plus and say what you need."));
      const now = [...this.box.children]; if (now.length !== out.length || out.some((el, i) => el !== now[i])) { const had = document.activeElement?.dataset?.k; Look.move(this.box, () => this.box.replaceChildren(...out), "[data-m]"); if (had?.startsWith("ms")) this.box.querySelector(`[data-k="${CSS.escape(had)}"]`)?.focus({ preventScroll: true }); }
      this.mark();
    }
    mark() { const key = open?.key || ""; for (const a of this.box.querySelectorAll("a")) a.getAttribute("href") === "#/messages/" + (key.startsWith("netie") ? "netie" : enc(key)) ? a.setAttribute("aria-current", "true") : a.removeAttribute("aria-current"); }
  }

  /* ---- the box you write in. A message is on screen before the server has it, marked as sending ---- */
  const DRAFTS = new Map(), keep = (k, v) => v ? DRAFTS.set(k, v) : DRAFTS.delete(k);
  class Writer {
    constructor(chat) {
      this.chat = chat; this.files = []; const Hear = globalThis.SpeechRecognition || globalThis.webkitSpeechRecognition;
      this.pick = h("input", { type: "file", multiple: true, hidden: true, onchange: () => { this.add([...this.pick.files]); this.pick.value = ""; } });
      this.text = h("textarea", { rows: 1, maxlength: 8000, "data-links": true, "data-k": "ms-say", "aria-label": "Message", placeholder: "Write to " + chat.name, oninput: () => { this.grow(); keep(chat.key, this.text.value); chat.face?.gaze?.(this.text.value ? "down" : "right"); }, onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !coarse()) { e.preventDefault(); this.el.requestSubmit(); } if (e.key === "Escape" && !this.text.value) this.text.blur(); }, onpaste: (e) => { const f = [...e.clipboardData.files]; if (f.length) { e.preventDefault(); this.add(f); } } });
      this.chips = h("div", { class: "ms-chips" }); this.mic = Hear && tool("mic", "Speak instead of typing", () => this.listen(Hear), { "aria-pressed": "false" });
      this.el = h("form", { class: "ms-write", onsubmit: (e) => { e.preventDefault(); this.send(); } }, this.chips, h("div", { class: "ms-write__r" }, tool("plus", "Add a file", () => this.pick.click()), this.pick, this.text, this.mic, this.go = h("button", { type: "submit", class: "icon ms-send", "aria-label": "Send", title: "Send (Enter)" }, icon("send"))));
      this.text.value = DRAFTS.get(chat.key) || ""; requestAnimationFrame(() => this.grow());
    }
    grow() { const t = this.text; t.style.height = "auto"; t.style.height = Math.min(t.scrollHeight, 200) + "px"; this.go.classList.toggle("is-on", !!t.value.trim() || this.files.length > 0); }
    fill(text) { this.text.value = text; this.grow(); this.text.focus(); }
    add(files) { this.files.push(...files); this.draw(); this.text.focus(); }
    draw() { this.chips.replaceChildren(...this.files.map((f, i) => h("button", { type: "button", class: "ms-chip", title: "Leave it out", onclick: () => { this.files.splice(i, 1); this.draw(); } }, f.name, icon("close")))); this.grow(); }
    /* The browser turns speech into words, and most browsers send the sound to their maker to do it. The person is told once. */
    async listen(Hear) {
      if (this.ear) { this.ear.stop(); return; }
      let told = ""; try { told = localStorage.getItem("netie:mic"); } catch { /* private window */ }
      if (!told) { const yes = await new Promise((ok) => { const s = Look.sheet({ title: "Speak instead of typing?", body: h("p", {}, "Your browser turns the sound into words. Chrome and Edge send the sound to Google or Microsoft to do that. Netie itself does not keep it."), actions: [btn("Cancel", () => s.close()), btn("Use the microphone", () => { ok(true); s.close(); }, { class: "btn--main" })], onclose: () => ok(false) }); }); if (!yes) return; try { localStorage.setItem("netie:mic", "1"); } catch { /* asked again next time */ } }
      const ear = this.ear = new Hear(), had = this.text.value ? this.text.value.trimEnd() + " " : ""; ear.lang = navigator.language || "en-GB"; ear.interimResults = true; ear.continuous = true;
      ear.onresult = (e) => { this.text.value = had + [...e.results].map((r) => r[0].transcript).join(""); this.grow(); }; ear.onerror = (e) => Co.said(e.error === "not-allowed" ? "The browser did not allow the microphone." : "Nothing was heard. Try again."); ear.onend = () => { this.ear = null; this.mic.setAttribute("aria-pressed", "false"); this.text.focus(); };
      this.mic.setAttribute("aria-pressed", "true"); ear.start();
    }
    send() {
      const text = this.text.value.trim(), files = this.files; if (!text && !files.length) return; this.ear?.stop();
      this.text.value = ""; this.files = []; keep(this.chat.key, ""); this.draw(); this.chat.face?.gaze?.("right"); this.chat.pinned = true; this.chat.say({ id: "own" + ++own, text, files }); if (!coarse()) this.text.focus();
    }
  }
  let own = 0;

  /* Where the job of a chat is now (co-trail.js). It reads for itself, and hides when there is no job. */
  const trailOf = (id) => [Co.secureBox?.strip(id), Co.computers?.strip(id), Co.flows?.inChat(id), Co.trail ? Co.trail("room:" + id) : Look.slot("chat-trail")?.(id)].filter(Boolean);

  /* ---- one chat with a helper ---- */
  class Chat {
    constructor(id) {
      Object.assign(this, { id, key: id, lines: new Map(), pinned: true, view: null, live: "", own: [] }); this.name = this.bot?.name || "this helper";
      this.log = h("div", { class: "ms-log", role: "log", tabindex: "0", "aria-label": "Chat", onscroll: () => { this.pinned = this.log.scrollHeight - this.log.scrollTop - this.log.clientHeight < 80; this.down.hidden = this.pinned; } }, this.in = h("div", { class: "ms-log__in" }));
      this.down = btn("Newest", () => this.follow(true), { class: "ms-down btn--small", hidden: true });
      this.trail = h("div", { class: "ms-trail" }); this.write = new Writer(this);
      this.fit = new ResizeObserver(() => { if (this.pinned) this.follow(); }); this.fit.observe(this.in); this.fit.observe(this.log);
      this.el = h("section", { class: "ms-chat", "aria-label": "Chat with " + this.name }, this.top = h("header", { class: "ms-top" }), this.trail, h("div", { class: "ms-logwrap" }, this.log, this.down), h("div", { class: "ms-foot" }, this.write.el)); this.drawTop();
    }
    get bot() { return bots.find((b) => b.id === this.id); }
    follow(slow) { this.log.scrollTo({ top: this.log.scrollHeight, behavior: slow ? smooth() : "auto" }); }
    /* Shown at once. It says "sending" until the server has it, and stays with a way to try again if it never does. */
    async say(m) {
      if (!this.own.includes(m)) this.own.push(m); m.state = "sending"; m.why = ""; this.draw();
      try {
        let text = m.text; const names = m.names ||= []; for (const f of m.files.slice(names.length)) { const r = await api(`/bots/${enc(this.id)}/files?name=${enc(f.name)}`, { method: "POST", body: f }); names.push(r.path); if (r.note) Co.said(`${f.name}: ${r.note}`); }
        if (names.length) text = `${text || "Please look at this."}\n\nFiles added: ${names.join(", ")}`;
        const r = await post(`/spaces/${enc(this.id)}/messages`, { text }); m.state = "sent"; m.busy = !r.error && !!r.run_id; if (r.error) Co.said("Your message is in the chat, but no AI model is connected, so nobody can answer yet."); this.draw();
        await this.load().catch(() => {}); this.own = this.own.filter((x) => x !== m); this.draw(); refreshBots().catch(() => {});
      } catch (e) { m.state = "failed"; m.why = e.message; this.draw(); }
    }
    drawTop() {
      const b = this.bot || { id: this.id, name: this.name, team: [] }, v = this.view, busy = v ? v.busy : b.busy, ask = v ? v.asks.length + v.items.filter((i) => i.kind === "question" && i.state === "open").length : 0, st = ask ? "waiting" : busy ? "working" : "still";
      const line = busy ? v?.now || b.now || "Working" : ask ? "Waits for your answer" : (b.job || "").split(/(?<=\.)\s/)[0], was = JSON.stringify([b.name, st, line, b.team?.length, !!panel]); if (this.was === was) return; this.was = was;
      this.face = b.team?.length ? crowd(b, st, 34) : Look.who(b, { size: 34, state: st });
      this.top.replaceChildren(...[h("a", { class: "icon ms-back", href: "#/messages", "aria-label": "Back to the chats" }, icon("back")), this.face, h("div", {}, h("h2", { "data-record": this.id }, b.name), h("p", { class: busy ? "is-busy" : null }, line)),
        b.team?.length > 0 && link(`Team of ${b.team.length + 1}`, "#/team/" + enc(this.id), "btn btn--quiet btn--small ms-top__team"), busy && btn("Stop", () => Co.act(async () => { if (this.view?.run_id) await post(`/runs/${this.view.run_id}/cancel`, {}); Co.said("Stopped. What was made is kept."); }), { class: "btn--small" }), panelBtn()].filter(Boolean));
    }
    async load() {
      if (this.loading) { this.again = true; return this.loading; }
      this.loading = (async () => { do { this.again = false; const v = await api(`/bots/${enc(this.id)}/chat`); this.view = v; if (!v.busy) this.live = ""; this.draw(); } while (this.again); if (this === open) seen.set(this.id, this.bot?.last_at); })();
      try { await this.loading; } finally { this.loading = null; }
    }
    line(id, was, make) { const old = this.lines.get(id); if (old && old.was === was) return old.el; const el = make(); this.lines.set(id, { was, el }); return el; }
    draw() {
      const v = this.view || { items: [], asks: [] }, out = []; let day = ""; this.drawTop(); if (this.view) { if (!this.trail.firstChild) this.trail.append(...trailOf(this.id)); else Co.flows?.inChat(this.id); }
      if (v.cut) out.push(this.line("cut", "", () => h("p", { class: "ms-mid" }, "Older messages are kept, and not shown here.")));
      /* A message the server has sent back already is not shown twice. */
      const had = v.items.filter((i) => i.kind === "you").slice(-6).map((i) => i.text), mine = this.own.filter((m) => m.state !== "sent" || !had.includes(m.text || "Please look at this."));
      const live = v.items.find((i) => i.kind === "live");
      const fresh = this.view && !mine.length && !v.asks.length && v.items.every((i) => i.kind === "routine");   /* nothing was said yet */
      if (fresh) out.push(this.hello()); else for (const x of v.items) {
        if (x === live) continue; const d = x.at && Co.iso(Co.stamp(x.at)); if (d && d !== day) { day = d; out.push(this.line("day" + d, d, () => h("p", { class: "ms-mid ms-day" }, Co.daysFrom(d) === 0 ? "Today" : Co.daysFrom(d) === -1 ? "Yesterday" : Co.niceDay(d, true)))); }
        out.push(this.line(x.kind + x.id, JSON.stringify(x), () => this[x.kind](x)));
      }
      for (const m of mine) out.push(this.line(m.id, m.state + m.why, () => this.ours(m)));
      if (live || mine.some((m) => m.state !== "failed")) out.push(this.now(live || { results: [] }, mine));
      for (const a of v.asks) out.push(this.line("ask" + a.id, a.id, () => h("div", { class: "ms-card" }, approvalCard(a, () => this.load()))));
      const stay = this.pinned, top = this.log.scrollTop, now = [...this.in.children];
      if (now.length !== out.length || out.some((el, i) => el !== now[i])) this.in.replaceChildren(...out);
      if (stay) this.follow(); else this.log.scrollTop = top;
    }
    /* what each line is */
    ours(m) { return h("div", { class: "ms-you is-" + m.state }, h("div", { class: "ms-you__b" }, m.text || "Please look at this."), m.files.length > 0 && h("div", { class: "ms-you__f" }, m.files.map((f) => h("span", { class: "ms-chip" }, icon("file"), f.name))), h("p", { class: "ms-you__s", role: "status" }, m.state === "sending" ? "Sending" : m.state === "sent" ? "Sent" : ["Not sent. " + m.why + " ", h("button", { type: "button", class: "plain", onclick: () => this.say(m) }, "Try again"), " ", h("button", { type: "button", class: "plain", onclick: () => { this.own = this.own.filter((x) => x !== m); this.draw(); this.write.fill(m.text); } }, "Take it back")])); }
    you(x) { return h("div", { class: "ms-you" }, x.to && h("small", {}, "To " + x.to), h("div", { class: "ms-you__b" }, Co.linked(x.text)), x.files.length > 0 && h("div", { class: "ms-you__f" }, x.files.map((f) => chip(this.id, f))), h("time", {}, Co.clock(Co.stamp(x.at)))); }
    said(x) {
      const thumb = x.real && h("button", { type: "button", class: "ms-good", "aria-pressed": String(x.good), title: x.good ? "You marked this as good. Press to take it back" : "Good. It will do it like this again", "aria-label": "Good answer", onclick: () => Co.act(async () => { const on = thumb.getAttribute("aria-pressed") !== "true"; thumb.setAttribute("aria-pressed", String(on)); try { await post(`/bots/${enc(this.id)}/good`, { message_id: x.id, on }); Co.said(on ? "Noted. It will do it like this again" : "Taken back"); panel?.load(); } catch (err) { thumb.setAttribute("aria-pressed", String(!on)); throw err; } }) }, icon("thumb"));
      return h("div", { class: "ms-said" }, results(x.results), x.text && h("div", { class: "ms-said__t" }, rich(x.text)), x.files?.length > 0 && h("div", { class: "ms-files" }, x.files.map((f) => fileCard(this.id, { ...f, at: x.at }))), x.text && h("footer", {}, h("time", {}, Co.clock(Co.stamp(x.at))), thumb), x.real && Co.skills?.under(this.id, x.id));
    }
    handed(x) {
      const body = h("div", { class: "ms-handed__t", hidden: true }), names = x.parts.flatMap((p, i) => [i > 0 && (i === x.parts.length - 1 ? " and " : ", "), h("button", { type: "button", class: "ms-from", onclick: () => show(p) }, Look.who(p.who, { size: 22, state: p.ok ? "done" : "still" }), h("b", {}, p.who.name))]);
      const show = (p) => { const same = !body.hidden && body.dataset.id === p.id; body.hidden = same; body.dataset.id = p.id; body.replaceChildren(h("p", { class: "mute small" }, `${p.who.name}, ${Co.clock(Co.stamp(p.at))}`), ...rich(p.text), ...(p.files.length ? [h("div", { class: "ms-you__f" }, p.files.map((f) => chip(this.id, f)))] : []), link("See how they worked together", "#/team/" + enc(this.id), "small")); };
      return h("div", { class: "ms-handed" }, h("p", { class: "ms-mid" }, h("span", {}, "From"), names), body);
    }
    routine(x) { return h("p", { class: "ms-mid" }, icon("clock"), h("span", {}, "Routine made:"), h("button", { type: "button", class: "ms-from", onclick: () => showPanel("routines") }, h("b", {}, x.name)), !x.on && h("span", {}, "(switched off)")); }
    note(x) { return h("div", { class: "ms-note" }, h("p", {}, x.text), x.retry && btn("Try again", () => { const last = this.view.items.filter((i) => i.kind === "you").at(-1); if (last) this.say({ id: "own" + ++own, text: last.text, files: [] }); }, { class: "btn--small" })); }
    question(x) { return h("div", { class: "ms-card" }, questionCard(x, () => { this.load(); refreshBots(); })); }
    /* What happens now: every step that is finished, then the one being done. */
    now(x, mine) {
      const el = this.nowEl ||= h("div", { class: "ms-said ms-live", role: "status" }), ask = this.view?.asks.length > 0, sending = !this.view?.busy && mine.some((m) => m.state === "sending"), key = JSON.stringify([x.results, this.live, this.view?.now, ask, sending]); if (this.nowWas === key) return el; this.nowWas = key;
      this.nowFace ||= Look.who(this.bot || { id: this.id }, { size: 26, look: "down" }); this.nowFace.set(ask ? "waiting" : sending ? "still" : "working");
      el.replaceChildren(...[results(x.results, true), this.live ? h("div", { class: "ms-said__t" }, rich(this.live, true)) : h("p", { class: "ms-live__l" }, this.nowFace, h("span", {}, ask ? "Waiting for your yes" : sending ? `${this.name} is about to read it` : this.view?.now || "Thinking"))].filter(Boolean)); return el;
    }
    hello() {
      const b = this.bot || {}, kind = KINDS.find((k) => b.job && b.job.endsWith(k.job)) || KINDS.find((k) => k.name === b.name);
      return this.line("hello", b.job || "", () => { const ideas = h("div", { class: "ms-ideas" }); const put = (xs) => ideas.replaceChildren(...xs.map((t) => h("button", { type: "button", onclick: () => this.write.fill(t) }, t, icon("chev")))); if (kind) put(kind.starters); else Co.starters().then((xs) => put(xs.slice(0, 3)));
        return h("div", { class: "ms-hello" }, h("div", { class: "shelf" }, Look.who(b, { size: 104, look: "down" })), h("h3", {}, `What should ${b.name || "it"} do first?`), h("p", { class: "mute" }, b.job || "Write below, or add a file to work on."), ideas); });
    }
    start() {
      let wait = 1000, timer = 0; const ring = () => { if (timer) return; timer = setTimeout(() => { timer = 0; this.load().catch(() => {}); refreshBots().catch(() => {}); if (panel?.id === this.id) panel.load().catch(() => {}); }, 160); };
      const listen = () => {
        const s = this.bell = new EventSource(`/crew/spaces/${enc(this.id)}/events`); s.onopen = () => { wait = 1000; this.el.classList.remove("is-cut"); };
        for (const e of ["message", "agent", "run", "confirm", "question", "resync"]) s.addEventListener(e, () => { if (e === "message") this.live = ""; ring(); Co.trailRing?.(); });
        s.addEventListener("delta", (e) => { this.live += JSON.parse(e.data).text || ""; this.paint ||= requestAnimationFrame(() => { this.paint = 0; if (this.view?.busy) this.draw(); }); });
        s.onerror = () => { if (this.bell !== s) return; s.close(); this.el.classList.add("is-cut"); setTimeout(() => { if (this.bell === s) { this.load().catch(() => {}); listen(); } }, wait); wait = Math.min(wait * 2, 15000); };
      };
      listen(); this.beat = setInterval(() => { if (!document.hidden && this.view?.busy) this.load().catch(() => {}); }, 3000);
    }
    end() { const b = this.bell; this.bell = null; b?.close(); clearInterval(this.beat); this.fit.disconnect(); this.write.ear?.stop(); }
  }

  /* Netie's chat is the company room, or a private thread. Its talk and its drafts come from co-netie.js. */
  class Room {
    constructor(thread) {
      this.thread = thread; this.key = "netie" + (thread ? "/t/" + thread : ""); this.name = "Netie"; this.id = "netie";
      this.talk = new Co.netie.Talk({ thread }); this.talk.changed = (v) => { this.view = v; this.drawTop(); if (v.space_id && !this.trail.firstChild) this.trail.append(...trailOf(v.space_id)); else { Co.trailRing?.(); if (v.space_id) Co.flows?.inChat(v.space_id); } if (panel?.id === "netie") panel.load().catch(() => {}); };
      this.el = h("section", { class: "ms-chat ms-chat--netie", "aria-label": "Chat with Netie" }, this.top = h("header", { class: "ms-top" }), this.trail = h("div", { class: "ms-trail" }), this.talk.el); this.drawTop();
    }
    drawTop() {
      const v = this.view, people = v && !v.me.alone ? [...new Set([v.me.name, ...v.people])].filter((n) => n !== "person") : [], line = v?.doing || (this.thread ? "Only you see this. It goes to the rest of the company only when you say yes" : people.length && Co.edition !== "personal" ? "The company room: " + (people.length > 4 ? `${people.slice(0, 3).join(", ")} and ${people.length - 3} more` : people.join(", ")) : Co.edition === "personal" ? "Asks before anything leaves your computer" : "Knows your company, and asks before anything leaves it");
      this.face ||= Look.face("still", { size: 32, live: true });
      this.top.replaceChildren(h("a", { class: "icon ms-back", href: "#/messages", "aria-label": "Back to the chats" }, icon("back")), this.face, h("div", {}, h("h2", {}, this.thread ? "Netie, private" : "Netie"), h("p", { class: v?.doing ? "is-busy" : null }, line)), panelBtn());
    }
    async load() { await this.talk.load(); }
    start() { Co.netie.live.open(this.thread ? "" : this.talk.view?.space_id); this.talk.start(); requestAnimationFrame(() => this.talk.follow()); }
    end() { this.talk.end(); }
  }

  /* ---- beside the chat ---- */
  let panel = null, wants = null;
  const panelBtn = () => tool("panel", panel ? "Hide what stands beside the chat" : "Show what stands beside the chat", () => showPanel(), { class: "icon ms-panelbtn", "aria-expanded": String(!!panel), "aria-controls": "ms-side" });
  const DAY = { mon: "Monday", tue: "Tuesday", wed: "Wednesday", thu: "Thursday", fri: "Friday", sat: "Saturday", sun: "Sunday" };
  const days = (d) => { if (!d.length || d.length === 7) return "Every day"; if (d.join() === "mon,tue,wed,thu,fri") return "Weekdays"; const n = d.map((x) => DAY[x] + "s"); return n.length === 1 ? n[0] : n.slice(0, -1).join(", ") + " and " + n.at(-1); };
  const LAST = { started: "running now", done: "worked last time", failed: "did not finish last time", missed: "missed last time", busy: "was busy last time", interrupted: "broke off last time", cancelled: "was stopped last time" };
  const part = (name, title, ...kids) => h("section", { class: "ms-part", "data-part": name }, title && h("h3", {}, title), kids);
  const flip = (label, on, run) => h("input", { type: "checkbox", class: "flip", role: "switch", checked: on, "aria-label": label, onchange: (e) => { const t = e.target, want = t.checked; Co.act(async () => { try { await run(want); } catch (err) { t.checked = !want; throw err; } }); } });
  const setRow = (label, more, ctl, run, title) => h("li", {}, run ? h("button", { type: "button", class: "ms-set__t", title, onclick: run }, h("b", {}, label), more && h("small", {}, more)) : h("span", { class: "ms-set__t", title }, more ? h("b", {}, label) : label, more && h("small", {}, more)), ctl);
  class Panel {
    constructor(chat) { this.chat = chat; this.id = chat.id; this.box = h("div", { class: "ms-side__in" }); this.el = h("aside", { class: "ms-side", id: "ms-side", "aria-label": "Beside the chat" }, h("div", { class: "ms-side__x" }, tool("close", "Close", () => showPanel(false))), this.box); }
    put(...kids) { const top = this.el.scrollTop; this.box.replaceChildren(...kids.filter(Boolean)); this.el.scrollTop = top; if (!wants) return; const el = this.box.querySelector(`[data-part="${wants}"]`); wants = null; el?.scrollIntoView({ block: "start", behavior: smooth() }); }
    async load() {
      if (this.id === "netie") return this.netie(); const a = await api(`/bots/${enc(this.id)}/about`), b = this.chat.bot || { id: this.id, name: this.chat.name }; if (panel !== this) return; const was = JSON.stringify([a, b.name, b.questions, b.needs_you, this.all]); if (this.was === was) return; this.was = was;
      const seenFile = (a.now?.path && a.files.find((f) => f.path === a.now.path)) || a.files[0], st = b.questions || b.needs_you ? "waiting" : a.now ? "working" : "still";
      this.put(part("now", "", h("div", { class: "stage" }, seenFile && h("button", { type: "button", class: "stage__page", "aria-label": "Open " + seenFile.name, onclick: () => Co.act(() => openFile(this.id, seenFile)) }, firstPage(this.id, seenFile)), h("div", { class: "shelf" }, Look.who(b, { size: 72, state: st, look: seenFile ? "right" : "down" }))), h("p", { class: "stage__say", role: "status" }, h("b", {}, a.now ? a.now.text : st === "waiting" ? "Waits for you" : "Has nothing to do now"), seenFile && h("span", {}, a.now?.path ? "Has it open now" : `Last file: ${seenFile.name}`))),
        part("routines", "Routines", a.routines.length > 0 && !a.routines_on && h("p", { class: "ms-hint" }, "This server does not start routines by itself yet. You can run one by hand."), h("ul", { class: "ms-set" }, a.routines.map((r) => setRow(r.name, `${days(r.days)} at ${r.at}${r.enabled && LAST[r.last_status] ? ", " + LAST[r.last_status] : ""}`, flip("Routine " + r.name, r.enabled, async (on) => { await post(`/bots/${enc(this.id)}/routines/${r.id}`, { enabled: on }, "PATCH"); Co.said(`${r.name} is ${on ? "on" : "off"}`); }), () => this.routine(r), r.instruction))), btn("New routine", () => this.newRoutine(), { class: "btn--small btn--quiet ms-add" })),
        a.files.length > 0 && part("files", "Files", h("div", { class: "ms-grid" }, a.files.slice(0, this.all ? 60 : 4).map((f) => fileCard(this.id, f))), a.files.length > 4 && !this.all && btn(`All ${a.files.length} files`, () => { this.all = true; Co.act(() => this.load()); }, { class: "btn--small btn--quiet ms-add" })),
        part("uses", "May use", h("ul", { class: "ms-set" }, a.uses.map((u) => setRow(u.label, "", flip(u.label, u.on, async (on) => { u.on = on; try { await post(`/bots/${enc(this.id)}/uses`, { uses: a.uses.filter((x) => x.on).map((x) => x.id) }, "PUT"); } catch (e) { u.on = !on; throw e; } Co.said(on ? "Switched on" : "Switched off. It is refused from now on"); })))), h("p", { class: "ms-hint" }, "Its own files are always open to it. It never sends, pays or deletes by itself.")),
        Co.skills && part("skills", "Skills", Co.skills.side(this.id)),
        part("remembers", "Remembers", a.remembers.length ? h("ul", { class: "ms-mem" }, a.remembers.map((m) => h("li", {}, h("span", {}, m.text), tool("close", "Take this out", () => Co.act(async () => { await api(`/bots/${enc(this.id)}/remembers/${enc(m.name)}`, { method: "DELETE" }); Co.said("Taken out"); await this.load(); this.chat.load(); }))))) : h("p", { class: "ms-hint" }, "Nothing yet. A thumbs-up under a good answer is kept here.")),
        h("div", { class: "ms-end" }, btn("Name and job", () => editHelper(b), { class: "btn--small" }), link("Team room", "#/team/" + enc(this.id), "btn btn--small btn--quiet")));
    }
    async netie() {
      const v = this.chat.view, [flows, known] = await Promise.all([Co.netie.api("/routines").catch(() => null), Co.netie.api("/known").catch(() => null)]); if (panel !== this || !v) return; const was = JSON.stringify([v.cards.map((c) => [c.id, c.state]), flows, known, v.threads, v.model_ok]); if (this.was === was) return; this.was = was;
      const wait = v.cards.filter((c) => c.state === "ready"), go = (c) => { if (phone()) showPanel(false); this.chat.talk.pinned = false; $("card-" + c.id)?.scrollIntoView({ block: "start", behavior: smooth() }); }, live = known?.items.filter((k) => k.state === "live") || [];
      this.put(!v.model_ok && h("p", { class: "ms-hint" }, "No AI model is connected, so Netie cannot answer yet. The drafts it makes by rule still work."),
        part("ready", "Ready for you", wait.length ? h("ul", { class: "ms-set" }, wait.map((c) => setRow(c.title, c.asked_for ? "You asked for it" : "Netie noticed", icon("chev"), () => go(c)))) : h("p", { class: "ms-hint" }, "Nothing waits for an answer.")),
        flows && part("routines", "Workflows", flows.workflows.length ? h("ul", { class: "ms-set" }, flows.workflows.map((f) => setRow(f.name, f.on ? f.picture.when : "Off", flip("Workflow " + f.name, f.on, async (on) => { await Co.netie.post("/workflows/" + f.id, { on }, "PATCH"); Co.said(`${f.name} is ${on ? "on" : "off"}`); }), () => Co.go("netie/work")))) : h("p", { class: "ms-hint" }, "When Netie has seen the same steps three times, it offers to prepare them.")),
        known && part("remembers", "Knows", live.length ? h("ul", { class: "ms-mem" }, live.slice(-6).reverse().map((k) => h("li", {}, h("span", {}, k.text)))) : h("p", { class: "ms-hint" }, "Nothing yet. Tell it how your company works, and it keeps that here.")),
        part("pages", "", h("ul", { class: "ms-links" }, Co.netie.pages.map(([k, t]) => h("li", {}, h("a", { href: "#/netie/" + k }, t, icon("chev")))))),
        part("private", "Only you and Netie", h("ul", { class: "ms-links" }, this.chat.thread && h("li", {}, h("a", { href: "#/messages/netie" }, (Co.edition === "personal" ? "Back to the main chat" : "Back to the company room"), icon("chev"))), v.threads.slice(-5).reverse().map((t) => h("li", {}, h("a", { href: "#/messages/netie/t/" + t.id, "aria-current": t.id === this.chat.thread ? "true" : null }, "Private thread, " + Co.niceDay(Co.iso(Co.stamp(t.created_at))), icon("chev"))))), btn("New private thread", () => Co.act(async () => { const t = await Co.netie.post("/threads"); Co.go("messages/netie/t/" + t.id); }), { class: "btn--small btn--quiet ms-add" })));
    }
    routine(r) {
      const path = `/bots/${enc(this.id)}/routines/${r.id}`, s = Look.sheet({ title: r.name, body: [h("p", {}, r.instruction), h("p", { class: "mute" }, `${days(r.days)} at ${r.at}, ${r.tz}. ${r.enabled ? r.next_run ? `Next on ${Co.niceDay(Co.iso(Co.stamp(r.next_run)), true)}.` : "" : "Switched off."}`)],
        actions: [btn("Delete", (e) => { const b = e.currentTarget; if (!b.dataset.sure) { b.dataset.sure = "1"; b.textContent = "Delete for good?"; return; } Co.act(async () => { await api(path, { method: "DELETE" }); s.close(); Co.said("Routine deleted"); await this.load(); }); }, { class: "btn--bad far" }), btn("Close", () => s.close()), btn("Run it now", () => Co.act(async () => { await post(path + "/run", {}); s.close(); await this.chat.load(); }), { class: "btn--main" })] });
    }
    newRoutine() {
      return Co.form({ title: "New routine", intro: "It starts by itself at this time. Anything risky still waits for your yes.", ok: "Make routine", fields: [{ name: "name", label: "Name", required: true, max: 60 }, { name: "instruction", label: "What to do", type: "area", required: true, max: 2000 }, { name: "at", label: "Time", type: "time", value: "08:30", required: true, half: true }, { name: "days", label: "Days", options: [["", "Every day"], ["mon,tue,wed,thu,fri", "Weekdays"], ...Object.entries(DAY)], half: true }],
        submit: async (f) => { await post(`/bots/${enc(this.id)}/routines`, { ...f, days: f.days ? f.days.split(",") : [], tz: Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Singapore" }); Co.said("Routine made"); wants = "routines"; await this.load(); this.chat.load(); } });
    }
  }
  const remember = (v) => { try { localStorage.setItem("netie:side", v); } catch { /* private window */ } };
  /* No word: open or close. A part's name: open at that part. On its own it opens where there is room for it. */
  function showPanel(want) {
    if (!open || !root) return; const on = typeof want === "string" ? true : want === undefined ? !panel : want; if (typeof want === "string") wants = want; else remember(on ? "1" : "0");
    if (on && panel?.id === open.id) { panel.was = ""; Co.act(() => panel.load()); return; } if (panel) { panel.el.remove(); panel = null; } root.classList.toggle("has-side", on);
    if (on) { panel = new Panel(open); root.append(panel.el); Co.act(() => panel.load()); } open.was = ""; open.drawTop();
  }
  const roomy = () => { let was = ""; try { was = localStorage.getItem("netie:side"); } catch { /* private window */ } return innerWidth >= 1280 && was !== "0" && (innerWidth >= 1500 || was === "1"); };

  /* ---- a new helper: one sentence, then what it would be, then yes ---- */
  let KINDS = [];
  const USES = [["records", "Customers, deals and tasks"], ["figures", "Your company figures"], ["loaded", "The files you loaded in Set up"], ["papers", "Make slides, workbooks and email drafts"], ["plan", "The plan, as proposals"], ["team", "Bring in more helpers for a big job"]];
  function newHelper(need = "") {
    const text = h("textarea", { class: "input", rows: 3, maxlength: 600, placeholder: "Someone who chases unpaid invoices every Monday at 9", "aria-label": "What do you need help with?", value: need }), body = h("div", { class: "hire" }), s = Look.sheet({ title: "New helper", wide: true, body });
    const free = (name) => { let n = 2, out = name; while (bots.some((b) => b.name.toLowerCase() === out.toLowerCase())) out = `${name} ${n++}`; return out; };
    const cuts = Object.keys(Look.CUT), again = () => { body.replaceChildren(h("form", { onsubmit: (e) => { e.preventDefault(); if (text.value.trim()) Co.act(async () => propose(await post("/bots/propose", { need: text.value.trim() }))); } }, h("p", {}, "Say what you need in a sentence."), text, h("div", { class: "box__do" }, btn("Cancel", () => s.close()), h("button", { type: "submit", class: "btn btn--main" }, "Show me who that would be"))), h("h3", {}, "Or take one that is ready"), h("ul", { class: "hire__k" }, KINDS.map((k, i) => h("li", {}, h("button", { type: "button", onclick: () => propose({ kind: k.id, name: free(k.name), job: k.job, uses: k.uses, routines: k.routines, why: "" }) }, Look.who({ face: { outline: cuts[(i * 5) % 12], colour: Look.PAINT[(i * 3) % 10], mark: "" } }, { size: 44, look: "down" }), h("b", {}, k.name), h("small", {}, k.job.split(/(?<=\.)\s/)[0])))))); text.focus(); };
    function propose(p) {
      const name = h("input", { class: "input", value: p.name, maxlength: 60 }), job = h("textarea", { class: "input", rows: 7, maxlength: 2000, value: p.job }), on = new Set(p.uses), runs = p.routines.map((r) => ({ ...r, enabled: !!r.yours })), tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Singapore";
      const make = async (b) => { b.disabled = true; const got = await Co.act(() => post("/bots", { name: name.value, job: job.value, kind: p.kind || null, uses: [...on], routines: runs.map((r) => ({ name: r.name, instruction: r.instruction, at: r.at, days: r.days, enabled: r.enabled, tz })) })); b.disabled = false; if (!got) return; s.close(); await refreshBots(); Co.go("messages/" + got.id); Co.said(`${got.name} is here`); };
      body.replaceChildren(...[p.why && h("p", { class: "mute" }, p.why), h("div", { class: "hire__two" }, h("div", {}, h("label", {}, "Name", name), h("label", {}, "Its job", job)), h("div", {}, h("h3", {}, "May use"), h("ul", { class: "ms-set" }, USES.map(([k, t]) => setRow(t, "", flip(t, on.has(k), (v) => { if (v) on.add(k); else on.delete(k); })))), runs.length > 0 && h("h3", {}, "Routines"), h("ul", { class: "ms-set" }, runs.map((r) => setRow(r.name, `${days(r.days)} at ${r.at}`, flip("Routine " + r.name, r.enabled, (v) => { r.enabled = v; }), null, r.instruction))))),
        h("div", { class: "box__do" }, btn("Back", again, { class: "btn--quiet far" }), btn("Cancel", () => s.close()), btn("Yes, add this helper", (e) => make(e.currentTarget), { class: "btn--main" }))].filter(Boolean)); name.focus(); name.select();
    }
    again();
  }
  Co.newHelper = newHelper;
  const editHelper = (b) => Co.form({ title: b.name, ok: "Save", values: { name: b.name, job: b.job }, fields: [{ name: "name", label: "Name", required: true, max: 60 }, { name: "job", label: "Its job", type: "area", max: 2000 }], submit: async (f) => { if (Object.keys(f).length) await post("/bots/" + enc(b.id), f, "PATCH"); Co.said("Saved"); await refreshBots(); },
    remove: { text: "Remove helper", run: async () => { await api("/bots/" + enc(b.id), { method: "DELETE" }); Co.said(`${b.name} was removed. Its chat and files are kept`); await refreshBots(); }, after: () => Co.go("messages") } });

  /* ---- the page ---- */
  async function refreshBots() { bots = (await api("/bots")).map((b) => ({ team: [], ...b })); S.bots = bots; list?.draw(); open?.drawTop?.(); count(); return bots; }
  function count() { const n = bots.filter((b) => b.questions || b.needs_you || isNew(b)).length, b = $("railMessages"), ask = bots.some((x) => x.questions || x.needs_you); if (!b) return; b.textContent = n; b.hidden = !n; b.classList.toggle("is-ask", ask); b.setAttribute("aria-label", n + (ask ? " need you" : " new")); }
  async function netieState() { if (!Co.netie) return; try { const [d, r] = await Promise.all([Co.netie.api("/dock"), Co.netie.api("/room")]), m = r.messages.at(-1); netie = { doing: d.doing, cards: d.cards.length + d.more, last: m ? (m.kind === "person" && !m.me ? m.who.split(" ")[0] + ": " : "") + plain(m.text) : "", at: m?.at }; } catch { netie = null; } list?.draw(); }
  function pick(r) { if (r.id === "netie" || r.id.startsWith("netie/")) return Co.netie ? r.id : ""; if (r.id) return bots.some((b) => b.id === r.id) ? r.id : null; return phone() ? "" : Co.netie ? "netie" : bots[0]?.id || ""; }
  const middle = (el) => { root.querySelector(".ms-chat")?.remove(); root.querySelector(".ms-who").after(el); };
  const lone = (key, el) => { open?.end(); open = null; if (panel) { panel.el.remove(); panel = null; } root.classList.remove("has-side"); middle(el); list.mark(); };
  async function show(r) {
    let key = pick(r); if (key === null) { await refreshBots(); key = pick(r); } root.dataset.at = key === "" ? "list" : "chat"; document.body.dataset.chat = key === "" ? "" : "1";
    if (key === null) return lone(key, h("section", { class: "ms-chat ms-chat--none" }, h("div", { class: "ms-hello" }, h("h3", {}, "This helper is not here any more"), h("p", { class: "mute" }, "It was removed, or the address is old."), btn("New helper", () => newHelper(), { class: "btn--main" }))));
    if (!key) return lone(key, h("section", { class: "ms-chat ms-chat--none" }, h("div", { class: "ms-hello" }, h("h3", {}, "Who do you need?"), h("p", { class: "mute" }, "A helper has one job, its own chat and its own files. Say what you need, and see who that would be."), btn("New helper", () => newHelper(), { class: "btn--main" }))));
    if (open?.key === key) return open.load();
    open?.end(); const side = !!panel && !phone(); if (panel) { panel.el.remove(); panel = null; }
    const chat = open = key.startsWith("netie") ? new Room(key.startsWith("netie/t/") ? key.slice(8) : "") : new Chat(key); middle(chat.el); list.mark(); if (!side && !roomy()) root.classList.remove("has-side");
    try { await chat.load(); } catch (e) { if (open !== chat) return; lone("", h("section", { class: "ms-chat ms-chat--none" }, h("div", { class: "ms-hello" }, h("h3", {}, "This chat could not be loaded"), h("p", { class: "mute" }, e.message), btn("Try again", () => Co.act(() => show(r)), { class: "btn--main" })))); return; }
    if (open !== chat) return; chat.start(); if (side || roomy()) { panel = new Panel(open); root.append(panel.el); root.classList.add("has-side"); panel.load().catch(() => {}); chat.was = ""; chat.drawTop(); }
    if (chat.follow) requestAnimationFrame(() => chat.follow()); list.draw(); count(); const t = chat.write?.text; if (t && !coarse() && !Look.inside) t.focus({ preventScroll: true });
  }
  Co.page("messages", { title: "Chat", icon: "messages",
    async render(el, r) {
      open?.end(); open = null; panel = null; list = new List(); root = h("div", { class: "ms" }, list.el, h("section", { class: "ms-chat" }));
      [KINDS] = await Promise.all([KINDS.length ? KINDS : api("/bots/kinds").catch(() => []), refreshBots()]); el.append(root); list.draw(); netieState(); await show(r);
    },
    update: (r) => show(r),
    keys(e) { if (e.key === "Escape" && panel && phone()) { showPanel(false); return true; } const q = open?.el.querySelector(".ask-q[data-state=open]"); if (q && /^[1-4]$/.test(e.key)) return q.press(+e.key - 1); if (e.key === "/") { list.find.focus(); return true; } return false; } });
  addEventListener("hashchange", () => { if (Co.route().page !== "messages") { open?.end(); open = panel = list = root = null; document.body.dataset.chat = ""; } });
  Look.key("/", "Find a chat", null, "Chat"); Look.key("1 to 4", "Press a choice of the open question", null, "Chat");
  Look.news((b) => { bots = b.map((x) => ({ team: [], ...x })); list?.draw(); if (list) netieState(); count(); });
  Co.write = (id, text) => { const key = id || (Co.netie ? "netie" : bots[0]?.id || ""); if (key === "netie") { Look.dock.open(text); return; } if (!key) { newHelper(text); return; } DRAFTS.set(key, text); if (open?.key === key) { open.write.fill(text); return; } Co.go("messages/" + key); };
})();

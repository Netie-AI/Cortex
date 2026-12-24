"use strict";
/* Ask: a private question about files, answered with sources that open.
   Everything that came from a file, a model or a web page goes in as a text node (Co.h). The page draws no figure of its own: which ones were
   not found, and which source numbers lead somewhere, comes from the server (ask_run.py, ask_figures.py).

   For other parts: "#/ask?file=own-<id>" begins a chat with a file of Files, "#/ask?q=words" with a question that is not sent yet. */
(() => {
  const { h, btn, api, qs, some } = Co, icon = (n) => Look.icon(n), enc = encodeURIComponent;
  Object.assign(Look.ICONS, { alert: "M12 4.5l8.5 15h-17zM12 10v4M12 16.8h.01", ask: "M6 4h8l4 4v5M14 4v4h4M6 4v16h5M9 12h4M15.5 14a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5M17.3 18.3l2.2 2.2", clip: "M19 11.5l-7.600 7.600a4.600 4.600 0 0 1-6.500-6.500l8.200-8.200a3.100 3.100 0 0 1 4.400 4.400l-8 8a1.600 1.600 0 0 1-2.300-2.300l7.300-7.300", copy: "M9 9h10v11H9zM15 9V4.500H5V15h4", prev: "M14 6.500L8.500 12l5.500 5.500", next: "M10 6.500l5.500 5.500-5.500 5.500", globe: "M12 4.500a7.500 7.500 0 1 0 0 15 7.500 7.500 0 0 0 0-15M4.500 12h15M12 4.500c2.400 2.200 3.400 4.700 3.400 7.500s-1 5.300-3.400 7.500c-2.400-2.200-3.400-4.700-3.400-7.500s1-5.300 3.400-7.500" });
  const narrow = () => innerWidth <= 1000, tool = (name, label, run, more = {}) => h("button", { type: "button", class: "icon", title: label, "aria-label": label, onclick: run, ...more }, icon(name));
  const fill = (el, ...kids) => { el.replaceChildren(); return Co.add(el, kids); };
  const when = (v) => { const d = Co.stamp(v); if (!d) return ""; const n = Co.daysFrom(Co.iso(d)); return n === 0 ? Co.clock(d) : n === -1 ? "Yesterday" : Co.niceDay(Co.iso(d)); };
  const size = (n) => n < 1000 ? n + " B" : n < 1e6 ? Math.round(n / 1000) + " KB" : (n / 1e6).toFixed(1) + " MB";
  const IDEAS = ["Compare these three supplier quotes: price, delivery and payment terms", "Who has not paid yet, and how much is it in total?", "What does this Chinese invoice say? List every line in English"];
  /* Why a figure is marked (ask_figures.py): what a screen reader says after it, the note on the mark, and the line under the answer. */
  const CHECK = " Check it before you use it.", WHY = {
    missing: ["not found in your files", "Not found in your files." + CHECK],
    question: ["from your question, not in your files", "From your question, not in your files.", "From your question, not in your files: "],
    sign: ["with the opposite sign in your files", "Your files have it with the opposite sign, so this may be a loss and not a gain, or the other way round." + CHECK, "In your files with the opposite sign, plus for minus: "],
    money: ["in another currency in your files", "Your files have it in another currency." + CHECK, "In your files in another currency: "],
    source: ["not in the file named here", "It is in your files, but not in the file named here." + CHECK, "In your files, but not in the file named beside it: "],
  }, REASONS = Object.keys(WHY), whyOf = (b) => WHY[b.why] ? b.why : "missing";
  const KEEP = { a: "\ue000", z: "\ue001" };   /* put round a figure with a mark, and the first with one more letter for the reason; they are no letters of any language */

  let S = null;   /* the page that is open now */
  const DRAFTS = new Map();

  /* ---- words with their marks ---- */
  const place = (s) => s.name + (s.label && s.label !== s.name ? ", " + s.label : "");
  const plain = (t) => t.replace(/[\ue000-\ue009]|\[\d{1,3}\]/g, "").trim();
  function words(note, open) {
    const list = Array.from(note.text), at = (note.body.unbacked || []).slice().sort((x, y) => y.start - x.start), sources = note.body.sources || [];
    for (const b of at) { list.splice(b.end, 0, KEEP.z); list.splice(b.start, 0, KEEP.a + String.fromCharCode(0xe002 + REASONS.indexOf(whyOf(b)))); }
    const say = (t) => t.split(/(\ue000[^\ue001]*\ue001|\[\d{1,3}\])/).map((p) => {
      if (p.startsWith(KEEP.a)) { const said = p.slice(2, -1), why = REASONS[p.charCodeAt(1) - 0xe002] || "missing"; return h("mark", { class: "ak-no" + (why === "question" ? " is-asked" : ""), tabindex: "0", role: "note", "aria-label": said + ", " + WHY[why][0], "data-tip": WHY[why][1] }, said); }
      const m = /^\[(\d+)\]$/.exec(p), s = m && sources.find((x) => x.n === +m[1]);
      return s ? h("button", { type: "button", class: "ak-src", "data-n": s.n, "aria-label": `Source ${s.n}: ${place(s)}`, title: place(s), onclick: (e) => open(s, e.currentTarget) }, s.n) : p.replace(/`([^`]+)`/g, "$1").replace(/(RM|S\$|US\$|MYR|SGD|USD|EUR|CNY) (?=\d)/g, "$1\u00a0");
    });
    return Co.rich(list.join("").replace(/[ \t]+(\[\d{1,3}\])/g, "\u2060$1"), false, say, plain);
  }

  /* ---- the list of chats ---- */
  class List {
    constructor() {
      this.find = h("input", { class: "input", type: "search", placeholder: "Find a chat", "aria-label": "Find a chat", autocomplete: "off", "data-k": "ask-find", oninput: Co.later(() => this.read(), 200) });
      this.rows = h("nav", { class: "ms-list", "aria-label": "Your chats" });
      this.el = h("aside", { class: "ms-who ak-who", "aria-label": "Chats" }, h("header", {}, h("h1", {}, "Ask"), tool("plus", "New chat", () => go("new"))), h("div", { class: "ms-find" }, icon("find"), this.find), this.rows,
        h("div", { class: "ak-new" }, btn("New question", () => go("new"), { class: "btn--main" })));
      this.all = [];
    }
    async read() { const got = await api("/ask/chats" + qs({ q: this.find.value.trim() })); this.all = got.chats; this.draw(); }
    draw() {
      const q = this.find.value.trim();
      fill(this.rows, this.all.map((c) => h("a", { class: "ms-row ak-row" + (c.busy ? " is-busy" : ""), href: "#/ask/" + c.id, "data-row": c.id, "data-id": c.id, "aria-current": S?.id === c.id ? "true" : null }, h("b", { title: c.title }, c.title), h("time", { datetime: c.at }, when(c.at)), h("span", { class: "ms-row__l" }, c.busy ? "Answering" : c.names.length ? c.names.join(", ") + (c.files > c.names.length ? ` and ${c.files - c.names.length} more` : "") : c.last || "Nothing asked yet"))),
        !this.all.length && h("p", { class: "ms-none mute" }, q ? "Nothing found. Try another word." : "Your questions will stand here. Only you see them."));
    }
  }
  const menuOf = (c) => [{ text: "Rename", icon: "edit", run: () => rename(c) }, "-", { text: "Delete", icon: "bin", bad: true, run: () => drop(c) }];
  const rename = (c) => Co.form({ title: "Rename this chat", ok: "Save", values: { title: c.title }, fields: [{ name: "title", label: "Name", required: true, max: 200 }], submit: async (f) => { if (f.title) await api("/ask/chats/" + c.id, { method: "PATCH", json: { title: f.title } }); } });
  const drop = (c) => Co.act(async () => {
    await api("/ask/chats/" + c.id, { method: "DELETE" }); if (S?.id === c.id) go(narrow() ? "" : "new"); await S?.list.read();
    Co.said("Chat deleted", { text: "Undo", run: async () => { await api(`/ask/chats/${c.id}/back`, { json: {} }); Co.said("Put back as it was"); go(c.id); await S?.list.read(); } });
  });
  const go = (id) => Co.go("ask" + (id ? "/" + id : ""));

  /* ---- files ---- */
  function state(f) {
    if (f.state === "reading") return "Reading";
    if (f.state === "failed") return f.say || "Not read";
    const n = (x) => x.toLocaleString("en-GB"), out = [];
    if (f.rows) out.push(`${n(f.rows)} ${f.rows === 1 ? "row" : "rows"}`);
    if (f.repeated) out.push(`${n(f.repeated)} repeated`);
    if (f.pages > (f.kind === "picture" ? 1 : 0)) out.push(`${f.pages} ${f.kind === "slides" ? "slide" : "page"}${f.pages === 1 ? "" : "s"}`);
    if (f.scans) out.push("read from a picture" + (f.unsure ? `, ${f.unsure} ${f.unsure === 1 ? "piece" : "pieces"} to check` : ""));
    if (f.holds) out.push(`${f.holds} ${f.holds === 1 ? "file" : "files"} inside`);
    if (!f.scans && f.problems?.length) out.push(`${f.problems.length} ${f.problems.length === 1 ? "note" : "notes"}`);
    return out.join(", ") || "Read";
  }
  function chip(f) {
    const bad = f.state === "failed", warn = f.unsure > 0;
    return h("li", { class: "ak-file" + (bad ? " is-bad" : warn ? " is-warn" : "") + (f.state === "reading" || f.adding ? " is-busy" : ""), "data-id": f.id },
      h("button", { type: "button", class: "ak-file__b", title: `${f.name}\n${f.adding ? "Adding" : state(f)}`, disabled: !!f.adding, onclick: (e) => openFile(f, e.currentTarget) }, icon("file"), h("span", {}, h("b", {}, f.name), h("small", {}, f.adding ? "Adding" : state(f)))),
      !f.adding && h("button", { type: "button", class: "ak-file__x", "aria-label": "Take out " + f.name, title: "Take out", onclick: () => takeOut(f) }, icon("close")));
  }
  const takeOut = (f) => Co.act(async () => { await api("/ask/files/" + f.id, { method: "DELETE" }); await load(); Co.said(f.name + " taken out", { text: "Undo", run: async () => { await api(`/ask/files/${f.id}/back`, { json: {} }); await load(); } }); });
  function drawFiles() {
    if (!S.files) return; const all = [...S.chat.files, ...S.adding];
    S.files.hidden = !all.length; fill(S.files, all.map(chip));
  }
  async function ensure() {
    if (S.id) return S.id; const s = S, made = await api("/ask/chats", { json: {} }); if (s !== S) return made.id;
    S.id = made.id; S.chat = { ...made, web: S.chat.web }; if (S.chat.web) await api("/ask/chats/" + made.id, { method: "PATCH", json: { web: true } });
    history.replaceState(null, "", "#/ask/" + made.id); return made.id;
  }
  async function add(files) {
    const s = S; files = [...files]; if (!files.length) return;
    const most = S.state.limits.file, big = files.filter((f) => f.size > most); if (big.length) Co.said(`${big[0].name} is too big. The limit is ${Math.floor(most / 1048576)} MB for one file.`);
    const mine = files.filter((f) => f.size <= most).map((f, i) => ({ id: "new" + Date.now() + i, name: f.name && f.name !== "image.png" ? f.name : `Pasted picture ${Co.clock(new Date()).replace(":", ".")}.png`, adding: true, file: f }));
    if (!mine.length) return; S.adding.push(...mine); drawFiles(); if (!S.chat.notes.length) drawLog();
    try { await ensure(); } catch (e) { S.adding = []; drawFiles(); Co.said(e.message); return; }
    for (const m of mine) {
      if (s !== S) return;
      try { const got = await api(`/ask/chats/${S.id}/files` + qs({ name: m.name }), { method: "POST", body: m.file, headers: { "content-type": "application/octet-stream" } }); if (s !== S) return; if (!S.chat.files.some((f) => f.id === got.id)) S.chat.files.push(got); }
      catch (e) { if (s !== S) return; Co.said(e.message); }
      S.adding = S.adding.filter((x) => x !== m); drawFiles();
    }
    S.list.read().catch(() => {}); watch();
  }
  async function fromFiles() {
    const rows = h("ul", { class: "ak-pick" }), find = h("input", { class: "input", type: "search", placeholder: "Find a file", "aria-label": "Find a file" }); let all = null;
    const draw = () => { const q = find.value.trim().toLowerCase(), got = (all || []).filter((f) => /^(own|made)-/.test(f.id) && f.name.toLowerCase().includes(q)); fill(rows, got.slice(0, 60).map((f) => h("li", {}, h("button", { type: "button", onclick: () => { box.close(); Co.act(async () => { const s = S; await ensure(); await api(`/ask/chats/${S.id}/own`, { json: { file: f.id } }); if (s === S) await load(); S.list.read().catch(() => {}); }); } }, icon("file"), h("span", {}, h("b", {}, f.name), h("small", {}, `${size(f.size || 0)}, ${when(f.at)}`))))), all && !got.length && h("li", { class: "mute" }, q ? "No file has this in its name." : "There are no files in Files yet.")); };
    const box = Look.sheet({ title: "Add from Files", body: [find, rows], actions: [btn("Cancel", () => box.close())] }); find.oninput = draw; find.focus();
    try { all = Co.rows(await api("/docs/files"), "files"); draw(); } catch (e) { fill(rows, h("li", { class: "err" }, e.message)); }
  }

  /* ---- the thread ---- */
  function question(n) {
    const i = n.versions.indexOf(n.id), many = n.versions.length, flip = (by) => Co.act(async () => { S.chat = await api(`/ask/chats/${S.id}/show`, { json: { note: n.versions[i + by] } }); drawLog(true); });
    const box = h("div", { class: "ms-you ak-q", "data-id": n.id }), bubble = h("div", { class: "ms-you__b" }, n.text);
    const foot = h("div", { class: "ak-q__f" }, many > 1 && h("span", { class: "ak-v", role: "group", "aria-label": "Versions of this question" }, tool("prev", "The version before", () => flip(-1), { disabled: i === 0 }), h("span", {}, `${i + 1} of ${many}`), tool("next", "The next version", () => flip(1), { disabled: i === many - 1 })), tool("edit", "Change this question", () => edit()));
    function edit() {
      if (S.chat.now) { Co.said("Wait for the answer, or press Stop first."); return; }
      const t = h("textarea", { class: "input", rows: 2, "aria-label": "Change this question", maxlength: S.state.limits.question, value: n.text, oninput: () => tall(t), onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); done(); } else if (e.key === "Escape") { e.stopPropagation(); fill(box, bubble, foot); } } });
      const done = () => { if (t.value.trim()) ask(t.value, n.id); };
      box.classList.add("is-edit"); fill(box, h("div", { class: "ak-edit" }, t, h("div", { class: "ak-edit__f" }, h("small", { class: "mute" }, "The first version stays."), btn("Cancel", () => { box.classList.remove("is-edit"); fill(box, bubble, foot); }, { class: "btn--small btn--quiet" }), btn("Ask again", done, { class: "btn--main btn--small" })))); t.focus(); t.setSelectionRange(t.value.length, t.value.length); tall(t);
    }
    return Co.add(box, [bubble, foot]);
  }
  const again = (n) => btn("Try again", () => { const q = S.chat.notes.find((x) => x.id === n.parent); ask(q.text, q.id); }, { class: "btn--small" });
  function answer(n) {
    const el = h("article", { class: "ms-said ak-a", "data-id": n.id, "aria-label": "Answer" }), b = n.body;
    if (n.state === "running") { S.live = el; live(); return el; }
    if (n.state !== "done") return Co.add(el, [h("div", { class: "ms-note ak-note" }, h("p", {}, b.why || "This was not finished."), again(n))]);
    const open = (s, from) => openSource(n, s, from), missing = (b.missing || []).length > 0 && h("ul", { class: "ak-left" }, h("li", {}, h("b", {}, "Not in this answer: "), b.missing.join(" ")));
    if (b.by === "search") return Co.add(el, [h("p", { class: "ak-why" }, icon("find"), b.why), b.sources.map((s) => passage(s, open)), missing, h("footer", {}, h("span", {}, "Found by search, not written by a model"), again(n))]);
    const of = (why) => [...new Set((b.unbacked || []).filter((x) => whyOf(x) === why).map((x) => x.said))], lost = of("missing"), odd = ["sign", "money", "source"].filter((w) => of(w).length), asked = of("question");
    return Co.add(el, [h("div", { class: "ms-said__t" }, words(n, open)),
      lost.length + odd.length > 0 && h("div", { class: "ak-warn" }, icon("alert"), h("div", {}, lost.length > 0 && h("p", {}, `${lost.length === 1 ? "One figure was" : lost.length + " figures were"} not found in your files: `, h("b", {}, lost.join(", ")), ". Check before you use " + (lost.length === 1 ? "it." : "them.")),
        odd.map((w) => h("p", {}, WHY[w][2], h("b", {}, of(w).join(", ")), ".")))),
      asked.length > 0 && h("p", { class: "ak-asked" }, icon("ask"), h("span", {}, WHY.question[2], h("b", {}, asked.join(", ")), ".")),
      b.bare && !lost.length && h("p", { class: "ak-warn" }, icon("alert"), h("span", {}, "This answer names no source. Check it in your files before you use it.")),
      b.waits?.length > 0 && h("p", { class: "ak-warn" }, icon("globe"), h("span", {}, "A web search waits for your yes, because it holds something of your company. ", h("a", { href: "#/web" }, "Look at it on Online"))), missing,
      b.sources.length > 0 && h("ol", { class: "ak-sources", "aria-label": "Sources" }, b.sources.map((s) => h("li", {}, h("button", { type: "button", onclick: (e) => open(s, e.currentTarget) }, h("i", {}, s.n), h("span", {}, h("b", {}, s.name), s.kind !== "web" && s.label && " " + s.label))))),
      h("footer", { class: "ak-do" }, DO.map(([kind, text, name]) => h("button", { type: "button", class: "btn btn--small btn--quiet", onclick: () => kind === "copy" ? copy(n) : Co.act(() => MAKE[kind](n)) }, icon(name), text))),
      h("p", { class: "ak-by" }, [b.model && `Written by ${b.model}`, b.web && "with the web", `figures checked by code`, b.seconds && `${Math.max(1, Math.round(b.seconds))} s`].filter(Boolean).join(", "))]);
  }
  function passage(s, open) {
    return h("section", { class: "ak-pass" }, h("header", {}, h("i", {}, s.n), h("b", {}, s.name), h("span", { class: "mute" }, s.label), h("button", { type: "button", class: "btn btn--small btn--quiet", "aria-label": "Open " + place(s), onclick: (e) => open(s, e.currentTarget) }, "Open")),
      s.cells ? sheet(s.columns, s.cells.map((c, i) => ({ n: s.rows[i] + 1, cells: c }))) : h("p", { class: "ak-text" }, s.text));
  }
  const isNum = (v) => /^-?[\d,]+(\.\d+)?$/.test(v), nice = (v) => /^-?\d{4,}(\.\d+)?$/.test(v) ? v.replace(/^(-?)(\d+)/, (_, m, n) => m + n.replace(/\B(?=(\d{3})+$)/g, ",")) : v;
  function sheet(columns, rows, numbers) {
    const num = columns.map((_, i) => numbers ? numbers.includes(i) : rows.some((r) => r.cells[i]) && rows.every((r) => !r.cells[i] || isNum(String(r.cells[i])))); let last = 0;
    return h("div", { class: "ms-table ak-table", tabindex: "0", role: "region", "aria-label": "Rows" }, h("table", { class: "grid" }, h("thead", {}, h("tr", {}, h("th", { class: "ak-row__n" }, h("span", { class: "sr" }, "Row")), columns.map((c, i) => h("th", { class: num[i] ? "num" : null }, c)))),
      h("tbody", {}, rows.flatMap((r) => { const gap = last > 0 && r.n > last + 1; last = r.n; return [gap && h("tr", { class: "ak-gap", "aria-hidden": "true" }, h("td", { colspan: columns.length + 1 }, "...")), h("tr", { class: r.hit ? "is-hit" : null, "aria-label": r.hit ? "Row the answer stands on" : null }, h("td", { class: "ak-row__n" }, r.n), columns.map((_, i) => h("td", { class: num[i] ? "num" : null }, num[i] ? nice(String(r.cells[i] ?? "")) : r.cells[i] ?? "")))]; }))));
  }
  function live() {
    if (!S.live?.isConnected && S.live?.childElementCount) return; const now = S.chat.now, steps = now?.steps || [];
    S.tile ||= Look.face("thinking", { size: 26 });
    const say = steps.at(-1) || "Reading the question", key = steps.length + say; if (S.live.dataset.key === key) return; S.live.dataset.key = key;
    fill(S.live, h("div", { class: "ak-live" }, S.tile, h("div", { role: "status" }, h("p", {}, say), steps.length > 1 && h("ul", { "aria-hidden": "true" }, steps.slice(-4, -1).map((t) => h("li", {}, t))))));
  }
  const dropBox = () => h("button", { type: "button", class: "ak-drop", onclick: (e) => addMenu(e.currentTarget) }, icon("down"), h("span", {}, h("b", {}, "Drop files here, or press to choose"), h("small", {}, "PDF, Word, Excel, CSV, mail, slides, a photo or a scan. English, Malay and Chinese.")));
  function hello() {
    const has = S.chat.files.length + S.adding.length > 0;
    return h("div", { class: "ms-hello ak-hello" }, h("h3", {}, has ? "What would you like to know?" : "Ask about your files"), h("p", { class: "mute" }, has ? "Ask in your own words. Sums run over every row, and each fact shows the place it comes from." : "Add quotes, invoices, a price list or a photo of a delivery order, then ask. Each fact shows the place it comes from, and only you see this chat."),
      !has && dropBox(), h("p", { class: "ak-such" }, "Such as"), h("div", { class: "ms-ideas" }, IDEAS.map((t) => h("button", { type: "button", onclick: () => { S.write.value = t; tall(S.write); mood(); S.write.focus(); } }, h("span", {}, t), icon("move")))));
  }
  function drawLog(keep) {
    const top = S.log.scrollTop; S.live = null;
    fill(S.inner, S.chat.notes.length ? S.chat.notes.map((n) => n.kind === "question" ? question(n) : answer(n)) : hello());
    S.log.scrollTop = top; if (!keep) { toLast(); requestAnimationFrame(() => S?.log && toLast()); }
  }
  /* The last question stands at the top and its answer under it, so that reading begins at the beginning. */
  const toLast = () => { const q = [...S.inner.querySelectorAll(".ak-q")].at(-1); S.log.scrollTop = q ? q.offsetTop - 14 : 0; };
  function drawTop() { S.name.textContent = S.id ? S.chat.title : "New chat"; S.more.hidden = !S.id; document.title = (S.id ? S.chat.title : "Ask") + " - Netie"; }

  /* ---- asking ---- */
  const tall = (t) => { t.style.height = "auto"; t.style.height = Math.min(t.scrollHeight, 200) + "px"; };
  function mood() { const busy = !!S.chat.now, has = S.write.value.trim().length > 0; S.send.hidden = busy; S.stop.hidden = !busy; S.send.classList.toggle("is-on", has); }
  const ask = (text, instead = "") => Co.act(async () => {
    const s = S; if (S.chat.now) { Co.said("The last question is still being answered. Press Stop first, or wait."); return; }
    await ensure(); if (s !== S) return; const got = await api(`/ask/chats/${S.id}/ask`, { json: { text, ...(instead ? { instead } : {}) } }); if (s !== S) return;
    S.chat = got; if (!instead) { S.write.value = ""; DRAFTS.delete(S.id); DRAFTS.delete("new"); tall(S.write); } drawTop(); drawFiles(); drawLog(); mood(); S.list.read().catch(() => {}); watch();
  });
  const halt = () => Co.act(async () => { const s = S, got = await api(`/ask/chats/${S.id}/stop`, { json: {} }); if (s !== S) return; S.chat = got; drawLog(); mood(); S.list.read().catch(() => {}); S.write.focus(); });
  /* Looks again while something is going on: a file that is read, an answer that is written. */
  function watch() {
    if (!S?.id || S.looking) return; const s = S; if (!S.chat.now && !S.chat.files.some((f) => f.state === "reading")) return;
    S.looking = setTimeout(async () => {
      s.looking = 0; if (s !== S) return;
      try {
        const id = s.id, got = await api(`/ask/chats/${id}/now`); if (s !== S || id !== s.id) return;
        const was = JSON.stringify(s.chat.files), going = !!s.chat.now; s.chat.files = got.files; s.chat.now = got.now; if (was !== JSON.stringify(got.files)) { drawFiles(); if (!going) s.list.read().catch(() => {}); }
        if (going && !got.now) { const near = s.log.scrollHeight - s.log.scrollTop - s.log.clientHeight < 160; s.chat = await api("/ask/chats/" + id); if (s !== S) return; drawTop(); drawLog(!near); mood(); s.list.read().catch(() => {}); }
        else if (got.now) live();
      } catch (e) { if (e.status === 404) return; }
      watch();
    }, document.hidden ? 3000 : 650);
  }
  async function load() { const s = S, got = await api("/ask/chats/" + S.id); if (s !== S) return; S.chat = got; drawTop(); drawFiles(); drawLog(true); mood(); watch(); }
  const addMenu = (at) => Look.menu(at, [{ text: "From this computer", icon: "down", run: () => S.picker.click() }, { text: "From Files", icon: "docs", run: fromFiles }]);

  /* ---- the place behind a number, beside the answer ---- */
  function pane(title, sub, body, from) {
    S.from = from || S.from; S.side.hidden = false; S.root.classList.add("has-side");
    fill(S.side, h("header", { class: "ak-side__t" }, h("div", {}, h("h2", { tabindex: "-1" }, title), sub && h("p", { class: "mute" }, sub)), tool("close", "Close", shut)), h("div", { class: "ak-side__b" }, body));
    S.side.querySelector("h2").focus({ preventScroll: true });
  }
  function shut() { if (S.side.hidden) return false; S.side.hidden = true; S.root.classList.remove("has-side"); S.inner.querySelectorAll(".is-open").forEach((x) => x.classList.remove("is-open")); if (S.from?.isConnected) S.from.focus({ preventScroll: true }); return true; }
  const lit = (text, figures, unsure = []) => {   /* the figures of the answer, and what was read from a picture with doubt */
    const spans = [], low = text; for (const m of low.matchAll(/(?<![\w.-])\d[\d,]*(?:\.\d+)?(?![\w-])/g)) if (figures.has(m[0].replace(/,/g, "").replace(/\.0+$/, ""))) spans.push([m.index, m.index + m[0].length, "ak-hit", null]);
    for (const u of unsure) { let i = low.indexOf(u); while (i >= 0 && u) { spans.push([i, i + u.length, "ak-doubt", "Read from the picture with doubt. Compare it with the paper."]); i = low.indexOf(u, i + u.length); } }
    spans.sort((a, b) => a[0] - b[0] || b[1] - a[1]); const out = []; let at = 0; for (const [a, z, cls, tip] of spans) { if (a < at) continue; out.push(text.slice(at, a), h("mark", { class: cls, title: tip }, text.slice(a, z))); at = z; } return [...out, text.slice(at)];
  };
  const figuresOf = (n) => new Set((n?.text.match(/\d[\d,]*(?:\.\d+)?/g) || []).map((x) => x.replace(/,/g, "").replace(/\.0+$/, "")).filter((x) => x.length > 2));
  const openSource = (n, s, from) => Co.act(async () => {
    S.inner.querySelectorAll(".is-open").forEach((x) => x.classList.remove("is-open")); from.classList.add("is-open");
    draw(await api(`/ask/answers/${n.id}/sources/${s.n}`), from, n);
  });
  function draw(d, from, n) {
    if (d.kind === "web") return pane(d.name, d.date ? "From the web, " + d.date : "From the web", [h("p", { class: "ak-text" }, d.text || "No words came with this result."), h("p", {}, h("a", { href: /^https?:\/\//i.test(d.url) ? d.url : null, target: "_blank", rel: "noopener noreferrer nofollow", referrerpolicy: "no-referrer" }, "Open the page"), h("small", { class: "ak-url" }, d.url))], from);
    if (d.kind === "calc") return pane("Worked out by code", d.label.charAt(0).toUpperCase() + d.label.slice(1), [sheet(d.columns, d.rows.map((c, i) => ({ n: i + 1, cells: c }))), d.more || d.count > d.rows.length ? h("p", { class: "mute" }, "There are more rows than are shown here.") : null, h("p", { class: "mute" }, d.over.length ? "Every row of the table was counted, and no figure here was written by a model." : "A sum of figures from your files. Code worked it out, no model."), h("details", {}, h("summary", {}, "How it was worked out"), h("pre", {}, d.sql))], from);
    if (d.kind === "rows") {
      const turn = async (row) => draw({ ...(await api(`/ask/files/${d.file}/place` + qs({ table: d.table, row, many: 60 }))), read: true }, null, n), first = d.rows[0]?.n || 1, last = d.rows.at(-1)?.n || 0;
      return pane(d.name, d.at || `${d.label}, ${d.total.toLocaleString("en-GB")} rows`, [d.problems.length > 0 && h("ul", { class: "ak-left" }, d.problems.map((p) => h("li", {}, p))), sheet(d.columns, d.rows, d.numbers),
        h("nav", { class: "ak-turn", "aria-label": "Rows" }, d.read ? [btn("Rows before", () => Co.act(() => turn(Math.max(1, first - 60))), { class: "btn--small", disabled: first <= 1 }), h("span", {}, `${first.toLocaleString("en-GB")} to ${last.toLocaleString("en-GB")} of ${d.total.toLocaleString("en-GB")}`), btn("Rows after", () => Co.act(() => turn(last + 1)), { class: "btn--small", disabled: last >= d.total })] : btn("Read the whole table", () => Co.act(() => turn(1)), { class: "btn--small" }))], from);
    }
    const paper = ["pdf", "picture"].includes(d.type), show = h("figure", { class: "ak-paper", hidden: !d.scan }), text = h("div", { class: "ak-text" }, lit(d.text, figuresOf(n), d.unsure));
    const see = () => { if (!show.childElementCount) fill(show, h("img", { src: `/crew/ask/files/${d.file}/picture?page=${d.n}`, alt: `${d.name}, ${d.label || "the picture"}`, onerror: (e) => fill(show, h("p", { class: "mute" }, "This page could not be drawn.")) })); }; if (d.scan) see();
    const turn = async (page) => draw(await api(`/ask/files/${d.file}/place` + qs({ page })), null, n);
    return pane(d.name, d.label || (d.type === "picture" ? "The picture" : "The text"), [d.scan && h("p", { class: "ak-warn" }, icon("alert"), h("span", {}, d.unsure.length ? `Read from a picture. ${d.unsure.length === 1 ? "One piece is" : d.unsure.length + " pieces are"} not certain and marked in the words below.` : "Read from a picture. Compare the figures with the paper.")), show, d.scan && h("h3", {}, "What was read"), text,
      h("nav", { class: "ak-turn", "aria-label": "Pages" }, d.pages > 1 && [btn("Page before", () => Co.act(() => turn(d.page - 1)), { class: "btn--small", disabled: d.page < 1 }), h("span", {}, `${d.page + 1} of ${d.pages}`), btn("Next page", () => Co.act(() => turn(d.page + 1)), { class: "btn--small", disabled: d.page >= d.pages - 1 })], paper && !d.scan && btn("Show the paper", (e) => { see(); show.hidden = !show.hidden; e.currentTarget.textContent = show.hidden ? "Show the paper" : "Hide the paper"; }, { class: "btn--small" }))], from);
  }
  const openFile = (f, from) => Co.act(async () => {
    if (f.state !== "ready") return pane(f.name, size(f.size), h("p", { class: f.state === "failed" ? "ak-warn" : "mute" }, f.state === "failed" ? [icon("alert"), h("span", {}, f.say || "This file could not be read.")] : "This file is still being read. A scan takes a few seconds for each page."), from);
    const d = (await api("/ask/files/" + f.id)).inside_it, to = (q) => Co.act(async () => draw({ ...(await api(`/ask/files/${f.id}/place` + qs(q))), read: true }, null, null));
    if (d.pages.length === 1 && !d.tables.length) return to({ page: 0 });
    pane(f.name, `${size(f.size)}, ${state(f)}`, [f.repeated > 0 && h("p", { class: "ak-asked" }, icon("ask"), h("span", {}, `${some(f.repeated, "repeated row")}: the same as another row in every cell. All rows are counted. Take the extra ones out of the file if they are there by mistake.`)),
      d.problems.length > 0 && h("ul", { class: "ak-left" }, d.problems.map((p) => h("li", {}, p))),
      d.tables.length > 0 && [h("h3", {}, d.tables.length === 1 ? "Table" : "Tables"), h("ul", { class: "ak-in" }, d.tables.map((t) => h("li", {}, h("button", { type: "button", onclick: () => to({ table: t.at }) }, h("b", {}, t.name), h("small", {}, some(t.rows, "row") + (Object.keys(t.left).length ? ", left out: " + Object.entries(t.left).map(([k, v]) => `${v} ${k}${v === 1 ? "" : "s"}`).join(", ") : "")), h("small", {}, t.columns.join(", "))))))],
      d.pages.length > 0 && [h("h3", {}, d.pages.length === 1 ? "Text" : d.type === "slides" ? "Slides" : d.type === "pdf" ? "Pages" : "Text"), h("ul", { class: "ak-in" }, d.pages.map((p) => h("li", {}, h("button", { type: "button", onclick: () => to({ page: p.at }) }, h("b", {}, p.label || "The text"), p.scan && h("small", {}, "read from a picture" + (p.unsure ? `, ${p.unsure} to check` : "")), h("small", {}, p.start || "No words")))))],
      h("p", {}, h("a", { class: "btn btn--small", href: `/crew/ask/files/${f.id}/original`, download: "" }, icon("down"), "Download the file"))], from);
  });

  /* ---- what an answer can become: shown first, made by a press, and only once ---- */
  const DO = [["copy", "Copy", "copy"], ["word", "Word", "file"], ["excel", "Excel", "numbers"], ["doc", "To Docs", "docs"], ["tasks", "Make tasks", "tasks"], ["mail", "Mail draft", "mail"], ["helper", "Give to a helper", "helpers"]];
  const copy = (n) => Co.act(async () => { await navigator.clipboard.writeText(n.text.replace(/\s*\[\d{1,3}\]/g, "")); Co.said("Copied, without the source numbers"); });
  const get = (made) => { const a = h("a", { href: "/crew/ask/made/" + made.id, download: "" }); document.body.append(a); a.click(); a.remove(); };
  async function maker(n, kind, { title, ok, body, given = () => ({}), done }) {
    const p = await api(`/ask/answers/${n.id}/make/${kind}`), err = h("p", { class: "err", role: "alert" }), shown = body(p);
    const run = async () => { yes.disabled = true; err.textContent = ""; try { const made = await api(`/ask/answers/${n.id}/make/${kind}`, { json: given() }); box.close(); done(made); } catch (e) { err.textContent = e.message; yes.disabled = false; } };
    const yes = btn(p.made ? "Open what was made" : ok, run, { class: "btn--main", disabled: p.can === false });
    const box = Look.sheet({ title, wide: true, body: [h("p", { class: "ak-who-sees" }, p.who), p.check && h("p", { class: "ak-warn" }, icon("alert"), h("span", {}, p.check)), p.can === false ? h("p", {}, p.why) : shown, err], actions: [btn("Cancel", () => box.close()), yes] });
  }
  const paper = (t) => h("div", { class: "ak-sheet" }, Co.rich(t.replace(/\\\[/g, "["), false, (x) => x)), named = (p) => h("p", { class: "ak-name" }, icon("file"), h("b", {}, p.name));
  const MAKE = {
    word: (n) => maker(n, "word", { title: "Word file", ok: "Make and download", body: (p) => [named(p), paper(p.text)], done: get }),
    excel: (n) => maker(n, "excel", { title: "Excel file", ok: "Make and download", body: (p) => [named(p), h("p", { class: "mute" }, "Sheets: " + (p.sheets || []).join(", ")), p.rows?.length ? sheet(p.columns, p.rows.map((c, i) => ({ n: i + 1, cells: c }))) : null, p.total > 8 && h("p", { class: "mute" }, `The first 8 of ${p.total} rows.`)], done: get }),
    doc: (n) => maker(n, "doc", { title: "Doc", ok: "Put it in Docs", body: (p) => [h("h3", {}, p.title), paper(p.text)], done: (m) => Co.said(m.again ? "It is in Docs already" : "Put in Docs", { text: "Open", run: () => Co.go("docs/" + m.doc) }) }),
    tasks: (n) => { let rows = []; return maker(n, "tasks", { title: "Make tasks", ok: "Make these tasks", body: (p) => { rows = p.tasks.map((t) => ({ t, on: h("input", { type: "checkbox", class: "check", checked: !t.made, disabled: !!t.made, "aria-label": "Make this task" }), name: h("input", { class: "input", value: t.title, maxlength: 300, disabled: !!t.made, "aria-label": "Task" }) })); return h("ul", { class: "ak-tasks" }, rows.map((r) => h("li", {}, r.on, r.name, r.t.made && h("small", { class: "mute" }, "Made already, " + r.t.made)))); }, given: () => ({ tasks: rows.filter((r) => r.on.checked && !r.t.made).map((r) => ({ was: r.t.title, title: r.name.value })) }), done: (m) => { const k = m.tasks.filter((t) => !t.again).length; Co.said(k ? `${some(k, "task")} made` : "They were made already", { text: "Open Tasks", run: () => Co.go("tasks") }); } }); },
    mail: (n) => { let subject, text; return maker(n, "mail", { title: "Mail draft", ok: "Make the draft", body: (p) => { subject = h("input", { class: "input", value: p.subject, maxlength: 200, id: "akSub" }); text = h("textarea", { class: "input", rows: 11, id: "akText", value: p.text }); return [h("div", { class: "field" }, h("label", { for: "akSub" }, "Subject"), subject), h("div", { class: "field" }, h("label", { for: "akText" }, "Words"), text)]; }, given: () => ({ subject: subject.value, text: text.value }), done: (m) => m.draft ? Co.said(m.again ? "This draft was made already" : "Draft made. Nothing was sent.", { text: "Open", run: () => Co.go("mail/draft-" + m.draft) }) : get(m) }); },
    helper: (n) => { let who, text; return maker(n, "helper", { title: "Give to a helper", ok: "Give it", body: (p) => { who = h("select", { class: "input", id: "akWho" }, p.helpers.map((x) => h("option", { value: x.id }, x.name + (x.made ? " (has it already)" : "")))); text = h("textarea", { class: "input", rows: 9, id: "akJob", value: p.text }); return [h("div", { class: "field" }, h("label", { for: "akWho" }, "Helper"), who), h("div", { class: "field" }, h("label", { for: "akJob" }, "What it should do"), text), p.files.length > 0 && h("p", { class: "mute" }, "Files that go along: " + p.files.join(", "))]; }, given: () => ({ helper: who.value, text: text.value }), done: (m) => Co.said(m.again ? m.name + " has it already" : m.name + " is on it", { text: "Open", run: () => Co.go("messages/" + m.helper) }) }); },
  };

  /* ---- the page ---- */
  function chatEl() {
    S.name = h("h2", {}, "New chat"); S.more = tool("more", "Actions for this chat", (e) => Look.menu(e.currentTarget, menuOf(S.chat), { title: S.chat.title }), { class: "icon more", "aria-haspopup": "menu" });
    const m = S.state.model, w = S.state.web;
    S.files = h("ul", { class: "ak-files", "aria-label": "Files of this chat", hidden: true });
    S.inner = h("div", { class: "ms-log__in ak-log" }); S.log = h("div", { class: "ms-log", tabindex: "0", "aria-label": "Questions and answers" }, S.inner);
    S.write = h("textarea", { rows: 1, placeholder: "Ask about your files", "aria-label": "Your question", maxlength: S.state.limits.question, oninput: () => { DRAFTS.set(S.id || "new", S.write.value); tall(S.write); mood(); }, onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); S.form.requestSubmit(); } } });
    S.picker = h("input", { type: "file", multiple: true, hidden: true, onchange: (e) => { add(e.target.files); e.target.value = ""; } });
    S.send = h("button", { type: "submit", class: "icon ms-send", "aria-label": "Ask", title: "Ask" }, icon("send")); S.stop = h("button", { type: "button", class: "btn ak-stop", hidden: true, onclick: halt }, icon("stop"), "Stop");
    S.web = h("input", { type: "checkbox", class: "flip", id: "akWeb", disabled: !w.ready, "aria-describedby": "akWebSay", onchange: () => { S.chat.web = S.web.checked; tell(); if (S.id) Co.act(() => api("/ask/chats/" + S.id, { method: "PATCH", json: { web: S.web.checked } })); } });
    S.webSay = h("span", { id: "akWebSay" }); const tell = () => { S.webSay.textContent = !w.ready ? "No search is set up here" : S.web.checked ? "May look things up online. Names of people and companies, emails, phones, ID and order numbers, addresses and amounts that it finds in your files stay here, unless your question has them. Other words may go out" : "Off: only your files"; }; S.tell = tell;
    S.form = h("form", { class: "ms-write", onsubmit: (e) => { e.preventDefault(); const t = S.write.value.trim(); if (t && !S.chat.now) ask(t); } }, h("div", { class: "ms-write__r" }, tool("clip", "Add files", (e) => addMenu(e.currentTarget), { "aria-haspopup": "menu" }), S.picker, S.write, S.stop, S.send));
    const el = h("section", { class: "ms-chat ak-chat", "aria-label": "Chat" },
      h("header", { class: "ms-top" }, h("button", { type: "button", class: "icon ms-back", "aria-label": "Back to your chats", onclick: () => go("") }, icon("back")), h("div", {}, S.name, h("p", { title: m.ready ? "The places it looks at in your files are sent to this model" : null }, m.ready ? `${m.name} answers, code does the sums` : "No model connected. Ask shows the places in your files")), S.more),
      S.files, h("div", { class: "ms-logwrap" }, S.log), h("div", { class: "ms-foot ak-foot" }, S.form, h("div", { class: "ak-web" }, h("label", { for: "akWeb" }, S.web, h("b", {}, "Web")), S.webSay)));
    let over = 0; const carries = (e) => [...(e.dataTransfer?.types || [])].includes("Files"), off = () => { over = 0; el.classList.remove("is-over"); };
    el.addEventListener("dragenter", (e) => { if (carries(e)) { e.preventDefault(); over++; el.classList.add("is-over"); } }); el.addEventListener("dragover", (e) => { if (carries(e)) { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; } });
    el.addEventListener("dragleave", () => { if (--over <= 0) off(); }); el.addEventListener("drop", (e) => { if (!carries(e)) return; e.preventDefault(); off(); add(e.dataTransfer.files); });
    el.addEventListener("paste", (e) => { const files = [...(e.clipboardData?.files || [])]; if (files.length) { e.preventDefault(); add(files); } });
    return el;
  }
  const BLANK = () => ({ title: "", web: false, files: [], notes: [], now: null });
  async function to(r) {
    let id = r.id === "new" ? "" : r.id; const s = S, file = r.q.get("file"), q = r.q.get("q");
    if (file) { const got = await api("/ask/chats", { json: { file } }); if (s !== S) return; id = got.id; history.replaceState(null, "", "#/ask/" + id); }
    clearTimeout(S.looking); S.looking = 0; S.adding = []; S.side.hidden = true; S.root.classList.remove("has-side"); S.from = null; S.id = id; S.chat = BLANK();
    const at = r.id || file || q ? "chat" : "list"; S.root.dataset.at = at; document.body.dataset.chat = at === "chat" ? "1" : "";
    if (id) { try { S.chat = await api("/ask/chats/" + id); } catch (e) { if (e.status !== 404) throw e; if (s === S) { S.id = ""; fill(S.inner, h("div", { class: "ms-hello" }, h("h3", {}, "This chat is not here"), h("p", { class: "mute" }, e.message), btn("New question", () => go("new"), { class: "btn--main" }))); drawTop(); drawFiles(); S.list.draw(); } return; } if (s !== S) return; }
    S.write.value = q || DRAFTS.get(id || "new") || ""; tall(S.write); S.web.checked = S.chat.web && S.state.web.ready; S.tell(); drawTop(); drawFiles(); drawLog(); mood(); S.list.draw(); watch(); if (!narrow() && at === "chat") S.write.focus({ preventScroll: true });
  }
  Co.page("ask", { title: "Ask", icon: "ask",
    async render(el, r) {
      let state_; try { state_ = await api("/ask/state"); } catch (e) { if (e.status !== 403) throw e; el.classList.add("ak-shut"); el.append(Co.empty("Ask is for members and owners", "You can read the company's pages here. Ask the owner if you need to ask about files too.", Co.link("Go to Home", "#/today", "btn"))); return; }
      S = { state: state_, id: "", chat: BLANK(), adding: [], list: new List() }; S.side = h("aside", { class: "ak-side", "aria-label": "Source", hidden: true }); S.root = h("div", { class: "ms ak" }, S.list.el, chatEl(), S.side); el.append(S.root);
      Look.onMenu(S.list.rows, (a) => menuOf(S.list.all.find((c) => c.id === a.dataset.id)), ".ak-row"); await Promise.all([S.list.read(), to(r)]);
    },
    async update(r, fresh) { if (!S) return; const id = r.id === "new" ? "" : r.id; if (fresh && id === S.id && !r.q.get("file")) { await Promise.all([S.list.read(), id ? load() : null]); return; } await to(r); },
    keys(e) { if (!S) return false; if (e.key === "Escape") return shut(); if (e.key === "/") { S.list.find.focus(); return true; } return false; } });
  addEventListener("hashchange", () => { if (Co.route().page !== "ask" && S) { clearTimeout(S.looking); S = null; document.body.dataset.chat = ""; } });
  addEventListener("keydown", (e) => { if (e.key === "Escape" && S && !document.querySelector("dialog[open], .menu") && S.side.contains(e.target) && shut()) e.preventDefault(); });
  Look.key("/", "Find a chat", null, "Ask"); Look.key("Esc", "Close the source", null, "Ask");
})();

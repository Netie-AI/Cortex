"use strict";
/* What every page needs of the helpers: how each looks, what is new, a question they ask and the files they make. The page of
   Chat itself is in co-chat.js, the parts of a talk in co-say.js. The server gives all of it in plain words (helper_chat.py).
   Everything goes in as text nodes.

     Co.write(id, text)            opens a chat with the text ready in the box. id "" is Netie
     Co.questionCard(q, then)      a question with its choices as buttons; then(row) runs after the answer
     Co.firstPage(helper, file)    the first page of a file, drawn small from its own words and rows
     Co.chatFile(helper, file)     a file as a card: its first page, open and download
     Co.helperFace(helper, size)   the face, with what it does now
     Co.starters()                 questions this company's own figures can answer. An empty list when there are none
     Co.newHelper(need)            who to add, from one sentence */
(() => {
  const { h, btn, api } = Co, T = Co.say, { viewer } = T, enc = encodeURIComponent, $ = (id) => document.getElementById(id), icon = Look.icon;
  const when = (t) => { const d = Co.stamp(t); if (!d) return ""; const n = Co.daysFrom(Co.iso(d)); return n === 0 ? Co.clock(d) : n === -1 ? "Yesterday" : n > -7 && n < 0 ? d.toLocaleDateString("en-GB", { weekday: "short" }) : Co.niceDay(Co.iso(d)); };
  const post = (path, json, method = "POST") => api(path, { method, json });
  const first = (job) => /^[^.\u3002]*[.\u3002]?/.exec(String(job || ""))[0];   /* no look back in it: on an older iPhone that one sign stops the whole app */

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
      if (viewer()) { el.replaceChildren(...[!bare && h("h3", {}, Co.linked(q.question)), all, h("ul", { class: "ask-y__steps" }, q.options.map((o) => h("li", {}, o.label))), h("p", { class: "ask-y__why" }, "Waits for an answer")].filter(Boolean)); return; }
      el.replaceChildren(...[!bare && h("h3", {}, Co.linked(q.question)), all, h("div", { class: "choices", role: "group", "aria-label": q.question }, q.options.map(choice)), h("div", { class: "ask-q__foot" }, own, (q.many || own) && btn("Send answer", give, { class: q.many ? "btn--main" : "" }), q.kind !== "share" && btn("Skip this", () => answer({ skip: true }), { class: "btn--quiet" }))].filter(Boolean));
    }
    if (q.state === "open") open_(); else closed(q);
    el.press = (n) => { const b = el.querySelectorAll(".choice")[n]; if (b && !b.disabled) { b.click(); return true; } return false; };
    return el;
  }
  Co.questionCard = questionCard;

  /* ---- the helpers: who there is, how each looks and what is new. Home, the menu and Chat read them here. The page of Chat
     is in co-chat.js: it comes when Chat is opened, or while nothing else happens, so the first load of the app stays small ---- */
  const DOES = { needs_you: "waiting", working: "working" }, stateOf = (b) => DOES[b.state] || (b.questions || b.needs_you ? "waiting" : b.busy ? "working" : "still");
  /* A viewer changes nothing on the server, so what a viewer has read is kept in the browser. */
  const mineSeen = { get: (id) => { try { return Number(localStorage.getItem("seen#" + id)) || 0; } catch { return 0; } }, set: (id, n) => { try { localStorage.setItem("seen#" + id, String(n)); } catch { /* a private window */ } } };
  /* A room with several helpers: the lead in front, one of the others looking out from behind it. */
  const crowd = (b, state, size = 38, look = "right") => h("span", { class: "crowd", style: `width:${size}px;height:${size}px` }, Look.who(b.team[0], { size: Math.round(size * .66), look: "left" }), Look.who(b, { size: Math.round(size * .82), state, look }));
  const faceFor = (b, size, look) => b.team?.length ? crowd(b, stateOf(b), size, look) : Look.who(b, { size, state: stateOf(b), look });
  Co.helperFace = faceFor;
  /* What a bell says is new is asked for by itself, and never answered from what the app read while it started (co-pack.js). */
  const NOW = { cache: "no-store" };
  let bots = [], here = null;   /* here: the page of Chat while it is on the screen: {id, news(), write(id, text)} */
  const isNew = (b) => b.id !== here?.id && (viewer() ? b.unread && b.last_seq > mineSeen.get(b.id) : !!b.unread);
  function put_(got) { bots = got.map((b) => ({ team: [], ...b })); here?.news(); count(); return bots; }
  async function refresh(now) { const got = put_(await api("/bots", now ? NOW : {})); S.bots = bots; return got; }
  /* Where several work, a line of a colleague in the room of everyone is new too, and so is what Netie said in my own chat while I was away. */
  const rooms = () => Co.several && !viewer() ? (Co.netie?.chats || []).filter((c) => c.asks || (c.new && here?.open?.thread !== c.thread)) : [];
  function count() { const asks = (b) => b.state === "needs_you" && !viewer(), more = rooms(), n = bots.filter((b) => asks(b) || (isNew(b) && !b.hidden)).length + more.length, b = $("railMessages"), ask = bots.some(asks) || more.some((c) => c.asks); if (!b) return; b.textContent = n; b.hidden = !n; b.classList.toggle("is-ask", ask); b.setAttribute("aria-label", n + (ask ? " need you" : " new")); }
  Look.news(put_);
  const page = async () => { if (!Co.beside) await Co.load?.("chat"); return Co.beside; };
  Co.newHelper = (need = "") => Co.act(async () => (await page()).hire(need));
  Co.write = (id, text) => { const key = id || (Co.netie ? "netie" : bots[0]?.id || ""); if (key === "netie") { Look.dock.open(text); return; } if (!key) { Co.newHelper(text); return; } T.Drafts.set(key, text); if (!here?.write(key, text)) Co.go("messages/" + key); };
  Co.chat = { NOW, first, when, post, stateOf, DOES, crowd, faceFor, fileCard, openFile, chip, isNew, mineSeen, refresh, count, page, all: () => bots, get here() { return here; }, set here(v) { here = v; }, get open() { return here?.open || null; } };
  addEventListener("load", () => setTimeout(() => (globalThis.requestIdleCallback || setTimeout)(() => Co.load?.("chat").catch(() => {})), 1800), { once: true });
})();

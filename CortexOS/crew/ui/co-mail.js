"use strict";
/* Mail: the list, the thread, the customer beside it, and under the thread a reply that is ready.
   Nothing is sent by this file but in one place, press(), and that runs only from a real press of a person on what is
   on screen: the server gave a key and a seal with exactly that text, and refuses anything else.
   Every word of a mail goes in as a text node. A designed mail is shown in a frame that runs nothing (see mail_read.py). */
(() => {
  const { h, btn, api, qs, some } = Co, icon = (n) => Look.icon(n), enc = encodeURIComponent, dots = () => { const x = icon("more"); x.classList.add("ml-dots"); return x; };
  const TABS = [["reply", "Answer"], ["waiting", "Waiting"], ["info", "To know"], ["news", "News"]];
  const NAMES = { reply: "To answer", waiting: "Waiting for them", info: "To know", news: "Newsletters", all: "All mail", done: "Done", drafts: "Drafts and sending" };
  const NONE = { reply: ["Nothing to answer", "New questions show here with a reply ready."], waiting: ["You wait for nobody", "When you wrote last, the mail waits here until they answer."], info: ["Nothing new to know", ""], news: ["No newsletters", ""], all: ["No mail yet", ""], done: ["Nothing is done yet", "Press e on a mail to put it here."], drafts: ["No drafts", "What you begin to write, and what waits to be sent, is here."] };
  const phone = () => innerWidth <= 760;
  const STEP = 60;
  let S = null;   /* everything about the page that is open now */
  const fresh = () => ({ state: null, rows: [], total: 0, own: null, view: "reply", folder: 0, q: "", id: "", t: null, side: null, edit: null, busy: false, asked: 0, polls: new Map(), at: 0 });

  /* ---- words ---- */
  const time = (v) => { const d = Co.stamp(v); if (!d) return ""; return Co.iso(d) === Co.iso() ? Co.clock(d) : d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: d.getFullYear() === new Date().getFullYear() ? undefined : "2-digit" }); };
  const long = (v) => { const d = Co.stamp(v); return d ? `${Co.iso(d) === Co.iso() ? "Today" : d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: d.getFullYear() === new Date().getFullYear() ? undefined : "numeric" })}, ${Co.clock(d)}` : ""; };
  const size = (n) => n < 1000 ? n + " B" : n < 1e6 ? Math.round(n / 1000) + " KB" : (n / 1e6).toFixed(1) + " MB";
  const person = ([name, address]) => name || address || "Nobody";
  const people = (xs) => xs.map(person).join(", ");
  const written = ([name, address]) => name ? `${name} <${address}>` : address;
  const kind = (f) => (/\.([a-z0-9]{1,4})$/i.exec(f.name) || [0, "file"])[1].toLowerCase();
  const pic = ([name, address]) => { const w = String(name || address || "?").replace(/[^\p{L}\p{N} ]/gu, "").trim().split(/\s+/); return h("span", { class: "ml-pic", "aria-hidden": "true" }, /[\u3400-\u9fff]/.test(w[0]) ? w[0].slice(-1) : ((w[0] || "?")[0] + (w[1] ? w[1][0] : "")).toUpperCase()); };

  /* ---- reading from the server ---- */
  const asked = () => ({ q: S.q, folder: S.folder || "", kind: !S.folder && !S.q && TABS.some(([k]) => k === S.view) ? S.view : "", done: S.folder || S.q || S.view === "all" ? "" : S.view === "done" });
  async function rows(from = 0, n = STEP) { return api("/mail/threads" + qs({ ...asked(), limit: n, offset: from })); }
  async function readList(keep) {
    const me = ++S.asked, s = S, was = keep && JSON.stringify([S.rows, S.total, S.own]);
    if (S.view === "drafts" && !S.q && !S.folder) { const own = await api("/mail/drafts"); if (s !== S || me !== S.asked) return; S.own = own; S.rows = []; S.total = own.drafts.length + own.sends.length; }
    else { const want = keep ? Math.max(STEP, S.rows.length) : STEP; let got = await rows(0, Math.min(want, 200)); while (got.items.length < want && got.items.length < got.total && got.items.length % 200 === 0) { const more = await rows(got.items.length, 200); if (!more.items.length) break; got = { total: more.total, items: [...got.items, ...more.items] }; } if (s !== S || me !== S.asked) return; S.own = null; S.rows = got.items; S.total = got.total; }
    if (!keep || was !== JSON.stringify([S.rows, S.total, S.own])) drawList();
  }
  async function more() { if (S.busy || S.rows.length >= S.total) return; S.busy = true; const s = S, me = S.asked; try { const got = await rows(S.rows.length); if (s === S && me === S.asked) { const have = new Set(S.rows.map((r) => r.id)); const add = got.items.filter((r) => !have.has(r.id)); S.rows.push(...add); S.total = got.total; const ul = el.list.querySelector("ul"); if (ul && S.rows.length < S.total) ul.append(...add.map(row)); else drawList(); } } finally { s.busy = false; } }
  async function readState() { const s = S, was = S.state?.version, got = await api("/mail/state"); if (s !== S) return false; S.state = got; return got.version !== was; }

  /* ---- the list ---- */
  const el = {};
  const isOwn = (id) => String(id).startsWith("draft-");
  const go = (id) => { const next = "#/mail" + (id ? "/" + enc(id) : ""); if (location.hash.split("?")[0] === next) return open(String(id)); if (phone()) location.hash = next + (location.hash.includes("?") ? "?" + location.hash.split("?")[1] : ""); else { history.replaceState(null, "", next + where()); open(String(id)); } };
  const where = () => qs({ in: S.view === "reply" ? "" : S.view, folder: S.folder || "", q: S.q });
  function pick(view, folder = 0) { S.view = view; S.folder = folder; S.q = ""; el.find.value = ""; picks.clear(); history.replaceState(null, "", "#/mail" + (S.id && !phone() ? "/" + enc(S.id) : "") + where()); drawHead(); el.list.scrollTop = 0; return Co.act(async () => { if (folder) { await readList(); api("/mail/sync", { json: { account_id: S.state.folders.find((f) => f.id === folder)?.account_id, folder_id: folder } }).then(() => S?.folder === folder && readList(true), () => {}); } else await readList(); if (!phone()) first(); }); }
  const first = () => { if (!S.rows.some((r) => String(r.id) === S.id) && S.rows[0]) go(S.rows[0].id); };

  const ticks = (r) => r.draft && !r.warn && !r.open;   /* what may go together with others: a reply with nothing left to decide or to check */
  function row(r) {
    const on = String(r.id) === S.id, tag = r.sending === "waiting" ? ["Sending later", "ask"] : r.sending === "unknown" ? ["Look in Sent", "ask"] : r.sending === "failed" ? ["Not sent", "bad"] : r.warn ? ["Check first", "bad"] : r.open ? ["Your choice", "ask"] : r.draft ? [r.draft_made === "model" || r.draft_made === "helper" ? "Reply ready" : r.draft_by === "Netie" ? "Reply begun" : "Your draft", "main"] : null;
    return h("li", { "data-m": "m" + r.id, "data-id": r.id, class: "ml-row" + (r.unread ? " is-new" : "") + (on ? " is-on" : "") },
      ticks(r) ? h("input", { type: "checkbox", class: "check", checked: picks.on.has(String(r.id)), "aria-label": "Select " + r.subject, onclick: (e) => picks.flip(String(r.id), e.shiftKey) }) : h("i"),
      h("a", { href: "#/mail/" + r.id, "data-row": r.id, "data-k": "m" + r.id, "aria-current": on ? "true" : null, onclick: (e) => { if (e.ctrlKey || e.metaKey || e.shiftKey) return; e.preventDefault(); go(r.id); } },
        h("b", {}, r.who, r.count > 1 && h("small", {}, r.count)), h("time", { datetime: r.last_at }, time(r.last_at)),
        h("span", { class: "ml-row__s" }, r.subject), h("span", { class: "ml-row__p" }, r.preview || "No words"),
        (tag || r.files > 0 || r.customer) && h("span", { class: "ml-row__f" }, tag && h("em", { class: "is-" + tag[1] }, tag[0]), r.customer && h("small", {}, r.customer), r.files > 0 && h("small", { class: "ml-clip" }, clip(), r.files))));
  }
  const clip = () => Co.svg("svg", { viewBox: "0 0 24 24", class: "ico", "aria-hidden": "true" }, Co.svg("path", { d: "M19 11.5l-7.6 7.6a4.6 4.6 0 0 1-6.5-6.5l8.2-8.2a3.1 3.1 0 0 1 4.4 4.4l-8 8a1.6 1.6 0 0 1-2.3-2.3l7.3-7.3" }));
  function ownRow(r, send) { const id = "draft-" + (send ? send.draft : r.id), to = send && send.thread && send.state !== "sent" ? String(send.thread) : id; return h("li", { "data-m": "o" + id, class: "ml-row" + (S.id === to ? " is-on" : "") }, h("i"), h("a", { href: "#/mail/" + to, "data-row": id, "data-k": "o" + id, onclick: (e) => { e.preventDefault(); go(to); } }, h("b", {}, people((send || r).to) || "Nobody yet"), h("time", {}, time(send ? send.due : r.at)), h("span", { class: "ml-row__s" }, (send || r).subject || "No subject"), h("span", { class: "ml-row__p" + (send?.state === "unknown" ? " ask-ink" : "") }, send ? send.state === "waiting" ? "Leaves " + long(send.due) : send.say : r.preview || "No words yet"))); }
  function drawList() {
    if (!el.list) return; const top = el.list.scrollTop, had = el.list.contains(document.activeElement) ? document.activeElement.dataset.k : "";
    const all = S.own ? [...S.own.sends.map((s) => ownRow(null, s)), ...S.own.drafts.filter((d) => !S.own.sends.some((s) => s.draft === d.id)).map((d) => ownRow(d))] : S.rows.map(row);
    const [head, text] = S.q ? [`Nothing matches "${S.q}"`, "Every word has to be in the mail. Try fewer."] : NONE[S.folder ? "all" : S.view], folder = S.state?.folders.find((f) => f.id === S.folder), left = S.state?.folders.find((f) => f.id === S.folder || (S.view === "all" && f.role === "inbox"))?.left;
    el.list.replaceChildren(...(all.length ? [h("ul", { "aria-label": S.q ? "Found" : folder?.name || NAMES[S.view] }, all)] : [h("div", { class: "ml-none" }, h("b", {}, head), text && h("p", {}, text), S.state?.reading && h("p", { role: "status" }, "Reading your mailbox."))]), ...(left > 0 && S.rows.length >= S.total && !S.q ? [h("p", { class: "ml-none" }, `The newest 5,000 are here. ${left.toLocaleString("en-GB")} older ones stay in your mailbox.`)] : []));
    el.list.scrollTop = top; if (had) el.list.querySelector(`[data-k="${CSS.escape(had)}"]`)?.focus({ preventScroll: true }); picks.draw();
  }
  const picks = Look.picks({ rows: () => (S?.rows || []).filter(ticks).map((r) => String(r.id)), paint: (on) => { el.list?.classList.toggle("is-picking", on.size > 0); el.list?.querySelectorAll("li[data-id]").forEach((li) => { const c = li.querySelector(".check"); if (c) c.checked = on.has(li.dataset.id); }); },
    bar: (ids) => [btn(`Read and send ${ids.length}`, () => Co.act(() => review(ids)), { class: "btn--main btn--small" }), btn("Done", () => Co.act(async () => { await Promise.all(ids.map((id) => api(`/mail/threads/${id}/done`, { json: { yes: true } }))); picks.clear(); Co.said(some(ids.length, "mail") + " done", { text: "Undo", run: async () => { await Promise.all(ids.map((id) => api(`/mail/threads/${id}/done`, { json: { yes: false } }))); await again(); } }); await again(); }), { class: "btn--quiet btn--small" })] });

  function drawHead() {
    const c = S.state?.counts || {}, folder = S.state?.folders.find((f) => f.id === S.folder), odd = folder || !TABS.some(([k]) => k === S.view);
    el.tabs.replaceChildren(...TABS.map(([k, t]) => h("button", { type: "button", "aria-pressed": String(!folder && S.view === k && !S.q), "data-k": "tab" + k, onclick: () => pick(k) }, t, c[k] > 0 && h("small", {}, c[k] > 999 ? "999+" : c[k]))),
      h("button", { type: "button", class: "ml-tabs__more", "aria-pressed": String(!!odd && !S.q), "aria-haspopup": "menu", "aria-label": "Other lists", onclick: (e) => Look.menu(e.currentTarget, lists(), { title: "Show" }) }, dots(), !odd && c.later > 0 && h("i", { class: "ml-dot" })));
    el.odd.hidden = !odd || !!S.q; if (odd) el.odd.replaceChildren(h("b", {}, folder ? folder.role === "sent" ? "Sent" : folder.name : NAMES[S.view]), h("button", { type: "button", class: "icon", "aria-label": "Back to Answer", title: "Back to Answer", onclick: () => pick("reply") }, icon("close")));
    const bad = (S.state?.accounts || []).find((a) => a.problem);
    el.wrong.hidden = !bad; if (bad) el.wrong.replaceChildren(h("p", {}, h("b", {}, bad.address), " " + bad.problem), btn("Try again", () => sync(), { class: "btn--small" }));
  }
  const lists = () => [...["all", "done", "drafts"].map((k) => ({ text: NAMES[k] + (k === "drafts" && S.state.counts.later ? ` (${S.state.counts.later})` : ""), icon: { all: "mail", done: "check", drafts: "edit" }[k], on: !S.folder && S.view === k, run: () => pick(k) })), S.state.folders.length > 0 && "-", ...S.state.folders.filter((f) => f.role !== "inbox").slice(0, 40).map((f) => ({ text: f.role === "sent" ? "Sent" : f.name, icon: "list", on: S.folder === f.id, run: () => pick("all", f.id) }))];
  const sync = () => Co.act(async () => { Co.said("Reading your mailbox"); const r = await api("/mail/sync", { json: {} }); Co.said(r.problems[0] || (r.new ? some(r.new, "new mail") : "Nothing new")); await again(); });
  const boxMenu = () => [{ text: "Read new mail now", icon: "undo", off: !hasBox(), run: sync }, { text: "Add mail files", icon: "file", run: () => el.pick.click() }, { text: hasBox() ? "Connect another mailbox" : "Connect a mailbox", icon: "plus", run: () => connect() }, ...(S.state.accounts || []).filter((a) => a.kind === "imap").flatMap((a) => ["-", { text: "Change the password of " + a.address, icon: "edit", run: () => connect(a) }, { text: "Disconnect " + a.address, icon: "bin", bad: true, run: () => leave(a) }])];
  const hasBox = () => (S.state?.accounts || []).some((a) => a.kind === "imap");

  /* ---- the thread ---- */
  async function open(id) {
    const s = S; if (S.edit && S.id !== id) await S.edit.flush().catch(() => {}); if (S.id !== id) unused(); S.id = id; S.edit = null; el.root.classList.toggle("is-own", isOwn(id)); document.body.dataset.mail = id ? "open" : ""; el.root.dataset.at = id ? "one" : "list";
    el.list.querySelectorAll(".is-on").forEach((x) => { x.classList.remove("is-on"); x.querySelector("a")?.removeAttribute("aria-current"); }); const li = el.list.querySelector(`li[data-id="${CSS.escape(id)}"]`); li?.classList.add("is-on"); li?.querySelector("a")?.setAttribute("aria-current", "true"); li?.scrollIntoView({ block: "nearest" });
    if (!id) { S.t = null; drawNone(); return; }
    const wait = setTimeout(() => { if (S === s && S.id === id) { el.one.replaceChildren(h("div", { class: "ml-in" }, Look.skeleton(4))); el.side.replaceChildren(); } }, 160);
    try { const t = isOwn(id) ? { own: true, draft: await api("/mail/drafts/" + enc(id.slice(6))) } : await api("/mail/threads/" + enc(id)); if (S !== s || S.id !== id) return; S.t = t; clearTimeout(wait); drawThread(true); }
    catch (e) { clearTimeout(wait); if (S !== s || S.id !== id) return; S.t = null; el.side.replaceChildren(); el.one.replaceChildren(h("div", { class: "ml-in" }, Co.empty(e.status === 404 ? "This mail is not here any more" : "This mail could not be opened", e.message, btn("Back to the list", () => phone() ? Co.go("mail") : go(""), {})))); return; }
    if (!S.t.own && S.t.messages.some((m) => !m.seen)) setTimeout(() => { if (S === s && S.id === id && !document.hidden) api(`/mail/threads/${enc(id)}/seen`, { json: {} }).then(() => { const r = S.rows.find((x) => String(x.id) === id); if (r) { r.unread = 0; el.list.querySelector(`li[data-id="${CSS.escape(id)}"]`)?.classList.remove("is-new"); } }, () => {}); }, 900);
  }
  /* A new mail nobody wrote anything in is not kept. */
  function unused() { const d = S?.t?.own && S.t.draft; if (d && d.key && !d.by.startsWith("helper:") && !d.to.length && !d.subject && !d.body.trim() && !d.files.length) api(`/mail/drafts/${d.id}/away`, { method: "POST" }).then(() => S?.view === "drafts" && readList(true), () => {}); }
  function drawNone() { el.side.replaceChildren(); el.one.replaceChildren(h("div", { class: "ml-in ml-empty" }, icon("mail"), h("p", {}, S.state?.counts.ready ? `${some(S.state.counts.ready, "reply", "replies")} ready to read and send.` : "Choose a mail to read it."))); }

  /* Frames keep their size to what is in them. Nothing in a frame runs: this side looks at it from outside. */
  function frame(m, pictures) {
    const f = h("iframe", { class: "ml-frame", title: "The mail as they designed it", sandbox: "allow-same-origin allow-popups allow-popups-to-escape-sandbox", referrerpolicy: "no-referrer", src: `/crew/mail/messages/${m.id}/view${pictures ? "?pictures=true" : ""}` });
    f.addEventListener("load", () => { const d = f.contentDocument, b = d?.querySelector(".n-body"); if (!b) return; const fit = () => { f.style.height = Math.min(20000, Math.ceil(d.documentElement.getBoundingClientRect().height)) + "px"; }; fit(); f.classList.add("is-in"); new ResizeObserver(fit).observe(b); const n = d.querySelectorAll(".n-pic").length; if (n && !pictures) f.after(h("p", { class: "ml-pics" }, `${some(n, "picture")} not loaded, so they cannot see that you opened it.`, h("button", { type: "button", class: "plain", onclick: (e) => { e.currentTarget.parentElement.remove(); f.replaceWith(frame(m, true)); } }, "Show pictures"))); });
    return f;
  }
  /* An address in plain words becomes a button that shows it before anything is opened. */
  function linked(text) {
    return text.split(/(https?:\/\/[^\s<>"')\]]+)/g).map((x, i) => i % 2 ? h("button", { type: "button", class: "plain", onclick: () => { const u = (() => { try { return new URL(x); } catch { return null; } })(); if (!u) return; const s = Look.sheet({ title: "Open this address?", body: [h("p", {}, "It was written in a mail. Nothing has been opened yet."), h("p", { class: "ml-url" }, h("b", {}, u.hostname), x)], actions: [btn("Not now", () => s.close()), h("a", { class: "btn btn--main", href: u.href, target: "_blank", rel: "noopener noreferrer nofollow", onclick: () => s.close() }, "Open " + u.hostname)] }); } }, x) : x);
  }
  function body(m) {
    if (m.html) return frame(m, false);
    const same = m.new.trim() === m.text.trim() || !m.new.trim();
    return [h("div", { class: "ml-text" }, linked(same ? m.text : m.new)), !same && h("details", { class: "ml-older" }, h("summary", {}, "Earlier messages"), h("div", { class: "ml-text" }, m.text))];
  }
  function files(m) {
    const real = m.files.filter((f) => !f.inline); if (!real.length) return null; const at = (f) => `/crew/mail/messages/${m.id}/file/${enc(f.n)}`;
    const keep = (f, place) => Co.act(async () => { const r = await api(`/mail/messages/${m.id}/file/${enc(f.n)}/keep`, { json: { place } }); Co.said(r.say, place === "setup" ? { text: "Open Set up", run: () => Co.go("setup") } : null); });
    const menu = (f) => [{ text: "Download", icon: "setup", run: () => { const a = h("a", { href: at(f), download: "" }); document.body.append(a); a.click(); a.remove(); } }, S.state.setup && { text: "Add to Set up", icon: "numbers", run: () => keep(f, "setup") }, S.state.docs && { text: "Keep in Docs", icon: "file", run: () => keep(f, "docs") }];
    return h("ul", { class: "ml-files", "aria-label": "Files" }, real.map((f) => h("li", {}, h("a", { href: at(f), download: "", title: f.name }, /^image\/(png|jpeg|gif|webp)$/.test(f.type) && f.size < 4e6 ? h("img", { src: at(f) + "?show=true", alt: "", loading: "lazy" }) : h("i", {}, kind(f)), h("span", {}, h("b", {}, f.name), h("small", {}, size(f.size)))), h("button", { type: "button", class: "icon", "aria-label": "Actions for " + f.name, "aria-haspopup": "menu", onclick: (e) => Look.menu(e.currentTarget, menu(f), { title: f.name }) }, dots()))));
  }
  function message(m, isOpen) {
    const who = m.mine ? "You" : person(m.from), to = m.to.length ? "to " + (m.to.some(([, a]) => mine().has(a.toLowerCase())) ? ["you", ...m.to.filter(([, a]) => !mine().has(a.toLowerCase())).map(person)].slice(0, 4).join(", ") : people(m.to.slice(0, 4))) + (m.to.length > 4 ? ` and ${m.to.length - 4} more` : "") + (m.cc.length ? ", copy to " + people(m.cc.slice(0, 3)) : "") : "";
    const inner = h("div", { class: "ml-msg__b" }), fill = () => { if (!inner.childElementCount) Co.add(inner, [body(m), m.problems.map((p) => h("p", { class: "ml-note" }, p, !m.whole && /very big/.test(p) && btn("Get the whole mail", (e) => { e.target.disabled = true; Co.act(async () => { await api(`/mail/messages/${m.id}/whole`, { json: {} }); await reopen(); }).finally(() => { e.target.disabled = false; }); }, { class: "btn--small" }))), files(m)]); };
    const box = h("details", { class: "ml-msg", open: isOpen, ontoggle: () => box.open && fill() }, h("summary", {}, pic(m.from), h("span", { class: "ml-msg__w" }, h("b", {}, who), !m.mine && m.from[0] && h("small", { class: "ml-msg__a" }, m.from[1]), h("small", { class: "ml-msg__to" }, to), h("small", { class: "ml-msg__p" }, (m.new || m.text).slice(0, 160))), h("time", { datetime: m.at }, long(m.at))), inner);
    if (isOpen) fill(); return box;
  }
  const mine = () => new Set((S.state?.accounts || []).map((a) => a.address.toLowerCase()));

  function drawThread(top) {
    const t = S.t, at = el.one.scrollTop; if (!t) return; el.one.replaceChildren(); if (t.own) { drawOwn(); return; }
    const back = h("button", { type: "button", class: "icon ml-back", "aria-label": "Back to the list", onclick: () => Co.go("mail" + where()) }, icon("back"));
    const why = h("button", { type: "button", class: "ml-why", "aria-haspopup": "menu", title: "Change where this sender's mail goes", onclick: (e) => Look.menu(e.currentTarget, moves(), { title: "Mail from " + person(t.sender) }) }, h("b", {}, NAMES[t.kind]), t.why);
    const head = h("header", { class: "ml-top" }, back, h("div", {}, h("h2", { "data-record": S.id }, t.subject), why),
      h("button", { type: "button", class: "icon", title: t.done ? "Put back (e)" : "Done (e)", "aria-label": t.done ? "Put back in the list" : "Done", "aria-pressed": String(t.done), onclick: () => done(!t.done) }, icon(t.done ? "undo" : "check")),
      h("button", { type: "button", class: "icon", "aria-label": "More for this mail", "aria-haspopup": "menu", onclick: (e) => Look.menu(e.currentTarget, menu(), { title: t.subject }) }, dots()),
      h("button", { type: "button", class: "icon ml-sidebtn", "aria-label": "Show the customer", onclick: () => el.root.classList.toggle("is-side") }, icon("person")));
    const n = t.messages.length, lastIn = t.messages.findLastIndex((m) => !m.mine);
    el.card = h("div", { class: "ml-reply" }); el.jump = h("button", { type: "button", class: "ml-jump glass", hidden: true, onclick: () => el.card.scrollIntoView({ behavior: Look.calm() ? "auto" : "smooth", block: "start" }) }, Look.face("ready", { size: 20 }), t.draft?.asks?.some((a) => a.chosen === null) ? "Your choice" : "Reply ready");
    el.one.append(head, h("div", { class: "ml-in" }, warning(t), t.messages.map((m, i) => message(m, i === n - 1 || i === lastIn || !m.seen)), el.card), el.jump);
    drawReply(); drawSide(); if (!top) el.one.scrollTop = at;
    seen?.disconnect(); seen = new IntersectionObserver((xs) => { el.jump.hidden = xs.at(-1).isIntersecting || !S.t?.draft || xs.at(-1).boundingClientRect.top < 0; }, { root: el.one, rootMargin: "0px 0px -70px 0px" }); seen.observe(el.card);
  }
  let seen = null;
  /* Money first: why to stop, and the one thing to do. The number is the one on record, never one from the mail. */
  function warning(t) {
    if (!t.warn.length) return null; const sure = () => { const s = Look.sheet({ title: "Did you speak to them?", body: h("p", {}, "Only say yes when you called a number you had before this mail came, and they told you it is right."), actions: [btn("Not yet", () => s.close()), btn("Yes, I called and it is real", () => { s.close(); Co.act(async () => { await api(`/mail/threads/${enc(S.id)}/checked`, { json: { seen: Math.max(...t.messages.map((m) => m.id)) } }); Co.said("The warning is gone for this mail"); await reopen(); await again(); }); }, { class: "btn--main" })] }); };
    return h("div", { class: "ml-warn", role: "alert" }, h("h3", {}, t.warn.some((w) => ["bank", "urgent", "cards"].includes(w.kind)) ? "This looks like payment fraud" : "Check who this is"), t.warn.map((w) => h("p", {}, w.text)), h("p", {}, h("b", {}, t.call), t.phone && [" On record: ", h("a", { href: "tel:" + t.phone.replace(/[^\d+]/g, "") }, t.phone), "."]), btn("I called, it is real", sure, { class: "btn--small" }));
  }
  const moves = () => [["reply", "Always to answer"], ["info", "Always to know"], ["news", "Always to newsletters"]].map(([k, text]) => ({ text, on: S.t.kind === k && /moved/.test(S.t.why), run: () => Co.act(async () => { const r = await api(`/mail/threads/${enc(S.id)}/move`, { json: { kind: k } }); Co.said(`Mail from ${r.address} goes to "${NAMES[k]}" from now on`); await reopen(); await again(); }) }));
  const ask = () => Look.dock.open(`About the mail "${S.t.subject}" from ${person(S.t.sender)}: `);
  const menu = () => { const t = S.t, a = t.customer_id; return [{ text: "Write a reply", icon: "edit", key: "R", run: reply }, { text: "Ask Netie about this", icon: "netie", run: ask }, "-", { text: "New task from this", icon: "tasks", run: newTask }, { text: "New deal from this", icon: "deals", run: newDeal }, a ? { text: "Open " + t.customer, icon: "customers", run: () => Co.go("customers/" + enc(a)) } : { text: "Add as a customer", icon: "customers", run: () => tie() }, "-", ...moves()]; };
  const newTask = () => Co.act(() => Co.taskForm(null, { title: S.t.subject.replace(/^(re|fwd?):\s*/i, ""), account_id: S.t.customer_id || undefined, source: "mail" }));
  const newDeal = () => Co.act(async () => { if (!S.t.customer_id) await tie(); await Co.dealForm(null, { title: S.t.subject.replace(/^(re|fwd?):\s*/i, ""), account_id: S.t.customer_id || undefined }); });
  const tie = (account_id, name) => Co.act(async () => { const r = await api(`/mail/threads/${enc(S.id)}/customer`, { json: account_id ? { account_id } : { name } }); await Co.accounts(true); Co.said(account_id ? "Tied to " + r.name : r.name + " is a customer now", { text: "Open", run: () => Co.go("customers/" + enc(r.id)) }); await reopen(); await again(); });
  async function done(yes = true) {
    const id = S.id, i = S.rows.findIndex((r) => String(r.id) === id), next = S.rows[i + 1] || S.rows[i - 1]; if (!S.t || S.t.own) return;
    await Co.act(async () => { await api(`/mail/threads/${enc(id)}/done`, { json: { yes } }); Co.said(yes ? "Done" : "Back in the list", { text: "Undo", run: async () => { await api(`/mail/threads/${enc(id)}/done`, { json: { yes: !yes } }); await again(); go(id); } }); S.t.done = yes; if (yes && !S.q && !S.folder && S.view !== "all") { if (phone()) Co.go("mail" + where()); else if (next) await open_(next.id); } else drawThread(); await again(); });
  }
  const open_ = (id) => { history.replaceState(null, "", "#/mail/" + enc(id) + where()); return open(String(id)); };
  const reopen = async () => { if (!S.id || S.edit) return; const s = S, id = S.id, t = isOwn(id) ? { own: true, draft: await api("/mail/drafts/" + enc(id.slice(6))) } : await api("/mail/threads/" + enc(id)); if (s === S && S.id === id && !S.edit) { S.t = t; drawThread(); } };
  async function again() { const s = S; await readState(); if (s !== S) return; drawHead(); await readList(true); }

  /* ---- the reply that is ready ---- */
  /* What the person has to decide. Each choice is a sentence that goes into its gap; nothing is chosen beforehand. */
  const choices = (d) => d.asks?.length > 0 && h("div", { class: "ml-asks" }, d.asks.map((a) => h("section", { "aria-label": a.question }, h("p", {}, a.question), h("div", { role: "group" }, a.options.map((o, i) => h("button", { type: "button", "aria-pressed": String(a.chosen === i), title: o.text, onclick: (e) => e.isTrusted && Co.act(async () => { S.t.draft = await api(`/mail/drafts/${d.id}/choose`, { json: { version: d.version, ask: a.id, option: i } }); drawReply(); again(); }) }, a.chosen === i && icon("check"), o.label))))));
  const blanky = (d) => { const parts = []; let rest = d.body; const find = () => d.blanks.map((b) => [rest.indexOf(b), b]).filter(([i]) => i >= 0).sort((a, b) => a[0] - b[0])[0]; for (let x = find(); x; x = find()) { parts.push(rest.slice(0, x[0])); const b = x[1]; parts.push(h("button", { type: "button", class: "ml-blank", title: "Fill this in", onclick: () => d.asks?.some((a) => a.mark === b) ? el.card.querySelector(".ml-asks button")?.focus() : write(b) }, d.asks?.some((a) => a.mark === b) ? "Your answer" : b.slice(1, -1))); rest = rest.slice(x[0] + b.length); } parts.push(rest); return parts; };
  function drawReply() {
    const t = S.t, d = t.draft, s = t.send; if (!el.card) return; const now = s && (["waiting", "sending", "unknown"].includes(s.state) || (s.state === "sent" && !d && (!s.in_sent || Date.now() - Co.stamp(s.ended_at) < 6e5)) || (["failed", "held"].includes(s.state) && d));
    el.card.replaceChildren(...[now && sending(s), d && !(s && ["waiting", "sending", "unknown"].includes(s.state)) ? card(d) : null, !d && (!now || s.state === "sent") && !t.own && h("div", { class: "ml-start" }, btn([icon("edit"), "Write a reply"], reply), S.state.model && t.kind !== "news" && !t.warn?.length && btn("Let Netie write one", () => prepare(), { class: "btn--quiet" }))].filter(Boolean));
  }
  const prepare = (box) => Co.act(async () => { el.card.classList.add("is-busy"); try { S.t.draft = await api(`/mail/threads/${enc(S.id)}/draft`, { json: {} }); if (S.t.send && !["waiting", "sending", "unknown"].includes(S.t.send.state)) S.t.send = null; drawReply(); again(); } finally { el.card.classList.remove("is-busy"); } });
  async function reply() { if (S.t?.draft) return write(); await prepare(); if (S.t?.draft) write(); }
  const from = (d) => d.used.length > 0 && h("p", { class: "ml-used" }, "Written from ", d.used.map((u, i) => [i > 0 && (i === d.used.length - 1 ? " and " : ", "), u.link ? h("a", { href: u.link }, u.label) : u.label]), ".");
  const attached = (d, off) => d.files.length > 0 && h("ul", { class: "ml-files" }, d.files.map((f) => h("li", {}, h("span", { class: "ml-file" }, h("i", {}, kind(f)), h("span", {}, h("b", {}, f.name), h("small", {}, size(f.size)))), off && h("button", { type: "button", class: "icon", "aria-label": "Take off " + f.name, onclick: () => off(f) }, icon("close")))));
  const gaps = (d) => d.unknown.length > 0 && h("div", { class: "ml-unknown" }, h("b", {}, "Not known: "), d.unknown.length === 1 ? d.unknown[0] : h("ul", {}, d.unknown.map((u) => h("li", {}, u))));
  function card(d) {
    const byNetie = d.by === "Netie" || String(d.by).startsWith("helper:"), name = d.asks?.some((a) => a.chosen === null) ? d.asks.length === 1 ? "One thing to decide, then it is ready" : "Decide these, then it is ready" : byNetie ? d.made_by === "rules" ? "A start for your reply" : (d.by === "Netie" ? "Netie" : d.by.slice(7)) + (S.t.own ? " wrote this for you" : " has a reply ready") : S.t.own ? "Your mail" : "Your reply";
    const send = btn(["Send", icon("send")], (e) => press(e, [d], send), { class: "btn--main", disabled: !!d.stop || !d.key, "data-k": "send", title: d.stop || "Send this (Ctrl Enter)" }), later = h("button", { type: "button", class: "btn btn--main ml-later", "aria-label": "Send later", title: "Send later", "aria-haspopup": "menu", disabled: !!d.stop || !d.key, onclick: (e) => laterMenu(e.currentTarget, (at, ev) => press(ev || e, [d], send, at)) }, icon("clock"));
    return h("article", { class: "ml-card", "aria-label": name },
      h("header", {}, byNetie ? Look.face("ready", { size: 22 }) : pic(d.from[1] ? d.from : ["You", ""]), h("h3", {}, name), d.made_by === "rules" && S.state.model && !S.t.warn?.length && btn("Write it with AI", () => prepare(), { class: "btn--quiet btn--small" })),
      choices(d), gaps(d), d.notes.map((n) => h("p", { class: "ml-note" }, n)),
      h("dl", { class: "ml-heads" }, h("div", {}, h("dt", {}, "To"), h("dd", {}, d.to.length ? d.to.map((p, i) => [i > 0 && ", ", h("span", { title: p[1] }, p[0] ? [p[0], " ", h("small", {}, p[1])] : p[1])]) : h("em", {}, "Nobody yet"))), d.cc.length > 0 && h("div", {}, h("dt", {}, "Copy"), h("dd", {}, d.cc.map((p, i) => [i > 0 && ", ", p[0] ? [p[0], " ", h("small", {}, p[1])] : p[1]]))), (S.t.own || d.subject !== "Re: " + S.t.subject && d.subject !== S.t.subject) && h("div", {}, h("dt", {}, "Subject"), h("dd", {}, d.subject || h("em", {}, "No subject")))),
      h("div", { class: "ml-text ml-body", ondblclick: () => write() }, blanky(d)), d.quote && h("details", { class: "ml-older" }, h("summary", {}, "Their mail goes under it"), h("div", { class: "ml-text" }, d.quote)), attached(d),
      h("footer", {}, d.can_send ? h("span", { class: "ml-send" }, send, later) : [btn("Copy the text", async () => { try { await navigator.clipboard.writeText(d.body); Co.said("Copied"); } catch { Co.said("Select the text and copy it"); } }, { class: "btn--main" }), h("a", { class: "btn", href: `/crew/mail/drafts/${d.id}/eml`, download: "" }, "Download")], btn("Change it", () => write(), { "data-k": "change" }), btn(S.t.own ? "Throw away" : "Not now", () => away(d), { class: "btn--quiet" }), (d.stop || d.warn) && h("p", { class: "ml-stop" }, d.stop || d.warn)), from(d));
  }
  const away = (d) => Co.act(async () => { await api(`/mail/drafts/${d.id}/away`, { method: "POST" }); Co.said(S.t.own ? "Thrown away" : "Put away. The mail stays in the list.", { text: "Undo", run: async () => { await api(`/mail/drafts/${d.id}/back`, { method: "POST" }); await again(); go(S.id || "draft-" + d.id); await reopen(); } }); if (S.t.own) { S.id = ""; await again(); if (phone()) Co.go("mail" + where()); else { history.replaceState(null, "", "#/mail" + where()); open(""); } } else { S.t.draft = null; drawReply(); await again(); } });
  function laterMenu(at, run) {
    const day = (n, hour) => { const d = new Date(); d.setDate(d.getDate() + n); d.setHours(hour, 0, 0, 0); return d; }, now = new Date(), monday = ((8 - now.getDay()) % 7) || 7;
    const opts = [now.getHours() < 16 && [day(0, 18), "This evening"], [day(1, 8), "Tomorrow morning"], monday > 1 && [day(monday, 8), "Monday morning"]].filter(Boolean);
    Look.menu(at, [...opts.map(([d, t]) => ({ text: t, icon: "clock", key: Co.clock(d), run: () => run(d) })), "-", { text: "Choose a time", icon: "date", run: () => { const i = h("input", { type: "datetime-local", class: "input", "aria-label": "When", value: `${Co.iso(day(1, 8))}T08:00`, min: `${Co.iso()}T00:00` }), s = Look.sheet({ title: "Send later", body: [h("p", { class: "mute" }, "It is sent at this time if Netie is on. You can take it back until then."), i], actions: [btn("Cancel", () => s.close()), btn("Send then", (e) => { const d = new Date(i.value); if (isNaN(d) || d < new Date()) { Co.said("Choose a time that is still to come"); return; } s.close(); run(d, e); }, { class: "btn--main" })] }); i.focus(); } }], { title: "Send later" });
  }

  /* The one place that sends. e is the press itself; a script cannot make one that is trusted. */
  async function press(e, drafts, button, at) {
    if (!e?.isTrusted) return null; if (button) button.disabled = true;
    try { const r = await api("/mail/send", { json: { items: drafts.map((d) => ({ key: d.key, seal: d.seal })), at: at ? at.toISOString() : "" } }); const ok = r.items.filter((x) => x.ok).map((x) => x.send); ok.forEach((s) => follow(s)); const no = r.items.filter((x) => !x.ok);
      if (drafts.length === 1 && ok[0]) { S.t.send = ok[0]; S.t.draft = null; S.edit = null; if (S.t.own) drawThread(); else drawReply(); }
      if (at && ok.length) Co.said(`${ok.length === 1 ? "It leaves" : ok.length + " leave"} ${long(at.toISOString())}`, { text: "Undo", run: () => takeBack(ok) }); else if (ok.length) Co.said(ok.length === 1 ? "Sending" : `Sending ${ok.length}`, { text: "Undo", run: () => takeBack(ok) });
      if (no.length) Co.said(`${some(no.length, "mail")} not sent. ${no[0].why}`); again(); return r; }
    catch (x) { Co.said(x.status === 0 ? "Not known if it was asked for: no connection. It is under Drafts and sending when it was." : x.message); if (x.status === 409) await reopen(); return null; }
    finally { if (button) button.disabled = false; }
  }
  const takeBack = async (sends) => { for (const s of sends) await api(`/mail/sends/${s.id}/undo`, { json: {} }); Co.said(sends.length === 1 ? "Taken back. Nothing was sent." : "Taken back"); await again(); await reopen(); };
  /* Follows one send to its end and says what is true. */
  function follow(s) {
    if (S.polls.has(s.id)) return; const mine_ = S, look = async () => { if (S !== mine_) return; let now; try { now = await api("/mail/sends/" + s.id); } catch { S.polls.set(s.id, setTimeout(look, 4000)); return; } const here = S.t?.send?.id === s.id; if (here && JSON.stringify(now) !== JSON.stringify(S.t.send)) { S.t.send = now; if (S.t.own) drawThread(); else drawReply(); }
      if (now.state === "waiting" && Co.stamp(now.due) - Date.now() > 60000) { S.polls.delete(s.id); return; }
      if (["waiting", "sending"].includes(now.state) || (now.state === "sent" && !now.in_sent && !now.note)) { S.polls.set(s.id, setTimeout(look, 700)); return; } S.polls.delete(s.id); if (now.state === "sent") Co.said(now.say); else if (now.state !== "undone") Co.said(now.say); await again(); if (S.t && !S.t.own && String(S.t.id) === String(now.thread) && now.state !== "undone") await reopen(); else if (here && S.t?.own && now.state === "failed") await reopen(); };
    S.polls.set(s.id, setTimeout(look, 500));
  }
  function sending(s) {
    const until = Co.stamp(s.due), soon = until && until - Date.now() < 60000, sure = () => { const x = Look.sheet({ title: "Not in Sent, and not with them?", body: h("p", {}, "Then the text is yours again. Read it and press Send once more. If the first one did arrive after all, they get it twice."), actions: [btn("Leave it", () => x.close()), btn("It was not sent", () => { x.close(); Co.act(async () => { await api(`/mail/sends/${s.id}/not-sent`, { json: {} }); await reopen(); await again(); }); }, { class: "btn--main" })] }); };
    const undo = btn("Undo", () => Co.act(() => takeBack([s])), { class: "btn--small" });
    if (["waiting", "sending"].includes(s.state)) follow(s);
    const [mark, words, acts] = { waiting: ["clock", soon ? "Sending in a moment" : "Leaves " + long(s.due), [undo]], sending: ["send", "Being sent", []], sent: ["check", s.say, []], failed: ["close", s.say, []], held: ["clock", s.say, []], undone: ["undo", s.say, []], unknown: ["find", s.say, [btn("Look in Sent", (e) => { e.target.disabled = true; Co.act(async () => { S.t.send = await api(`/mail/sends/${s.id}/look`, { json: {} }); drawReply(); again(); }); }, { class: "btn--small btn--main" }), btn("It was not sent", sure, { class: "btn--small" })]] }[s.state];
    return h("div", { class: "ml-sent is-" + s.state, role: "status" }, icon(mark), h("p", {}, words), acts);
  }

  /* ---- writing ---- */
  let addresses = null;
  async function book() { if (addresses) return addresses; const [a, p] = await Promise.all([Co.accounts().catch(() => []), Co.list("people").catch(() => [])]), out = new Map(); for (const x of p) if (x.email) out.set(x.email.toLowerCase(), `${x.name} <${x.email}>`); for (const x of a) if (x.email && !out.has(x.email.toLowerCase())) out.set(x.email.toLowerCase(), `${x.name} <${x.email}>`); addresses = [...out.values()]; setTimeout(() => { addresses = null; }, 60000); return addresses; }
  const split = (v) => v.split(/[;,](?=(?:[^"]*"[^"]*")*[^"]*$)/).map((x) => x.trim()).filter(Boolean);
  function write(blank) {
    const t = S.t, d = t.draft; if (!d || !d.key) return; const id = "ml" + d.id; let dirty = false, timer = 0, going = null;
    const input = (name, label, value, more = {}) => { const i = h("input", { class: "ml-in1", "aria-label": label, value, list: more.book ? id + "book" : null, autocomplete: "off", spellcheck: "false", oninput: mark, ...more.at }); i.name = name; return i; };
    const to = input("to", "To", d.to.map(written).join(", "), { book: 1 }), cc = input("cc", "Copy", d.cc.map(written).join(", "), { book: 1 }), subject = input("subject", "Subject", d.subject, { at: { maxlength: 300 } });
    const text = h("textarea", { class: "ml-area", "aria-label": "Your mail", spellcheck: "true", oninput: () => { grow(); mark(); } }), grow = () => { const y = el.one.scrollTop; text.style.height = "auto"; text.style.height = text.scrollHeight + 2 + "px"; el.one.scrollTop = y; };
    text.value = d.body; const said = h("span", { class: "ml-saved mute", role: "status" }), stop = h("p", { class: "ml-stop" }), list = h("datalist", { id: id + "book" }), filesAt = h("div"); book().then((xs) => list.replaceChildren(...xs.slice(0, 500).map((x) => h("option", { value: x }))));
    const send = btn(["Send", icon("send")], (e) => sendNow(e), { class: "btn--main", title: "Send this (Ctrl Enter)" });
    const late = h("button", { type: "button", class: "btn btn--main ml-later", "aria-label": "Send later", title: "Send later", "aria-haspopup": "menu", onclick: (e) => laterMenu(e.currentTarget, (at, ev) => sendNow(ev || e, at)) }, icon("clock"));
    const put = () => { const x = S.t.draft; stop.textContent = x.stop || x.warn; send.disabled = late.disabled = !!x.stop; filesAt.replaceChildren(...[attached(x, (f) => Co.act(async () => { await flush(); await save({ files: x.files.filter((y) => y !== f) }); }))].filter(Boolean)); quote.hidden = !x.quote; };
    function mark() { dirty = true; said.textContent = ""; clearTimeout(timer); timer = setTimeout(() => [...split(to.value), ...split(cc.value)].every((x) => /^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$|<[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+>$/.test(x)) && flush().catch((x) => { said.textContent = x.message; }), 600); }
    async function save(change) { const x = S.t.draft; S.t.draft = await api("/mail/drafts/" + x.id, { method: "PATCH", json: { version: x.version, ...change } }); put(); }
    /* What is on screen is saved first; the key that comes back is for exactly that. */
    async function flush() { clearTimeout(timer); while (going) await going; if (!dirty) return; dirty = false; const sent = { to: split(to.value), cc: split(cc.value), subject: subject.value, body: text.value }; going = save(sent).then(() => { said.textContent = "Saved"; }, (x) => { dirty = true; throw x; }).finally(() => { going = null; }); await going; }
    async function sendNow(e, at) {
      if (!e?.isTrusted) return; send.disabled = true;
      try { await flush(); } catch (x) { Co.said("Not sent. " + x.message); send.disabled = false; return; } const x = S.t.draft;
      if (x.body.trim() !== text.value.replace(/\r\n?/g, "\n").trim() || x.subject !== subject.value.trim() || JSON.stringify(x.to.map((p) => p[1])) !== JSON.stringify(split(to.value).map((v) => (/<([^<>]+)>\s*$/.exec(v) || [0, v])[1].trim()))) { S.edit = null; drawReply(); Co.said("Some letters were changed when this was saved. Read it once more, then press Send."); return; }
      if (x.stop) { put(); return; } await press(e, [x], send, at);
    }
    const drop = async (fs) => { for (const f of fs) await Co.act(async () => { await flush(); const x = S.t.draft; said.textContent = `Adding ${f.name}`; S.t.draft = await api(`/mail/drafts/${x.id}/file${qs({ filename: f.name, version: x.version })}`, { method: "POST", body: f, headers: { "content-type": f.type || "application/octet-stream" } }); said.textContent = ""; put(); }); };
    const pickFile = h("input", { type: "file", multiple: true, hidden: true, onchange: (e) => { drop([...e.target.files]); e.target.value = ""; } });
    const made = async (e) => { const at = e.currentTarget, fs = Co.rows(await api("/outputs/files").catch(() => []), "files").slice(0, 30); Look.menu(at, [{ text: "From this computer", icon: "setup", run: () => pickFile.click() }, fs.length > 0 && "-", ...fs.map((f) => ({ text: f.name, icon: "file", run: () => Co.act(async () => { await flush(); const x = S.t.draft; S.t.draft = await api(`/mail/drafts/${x.id}/made`, { json: { file_id: f.id, version: x.version } }); put(); }) }))], { title: "Add a file" }); };
    const words = h("input", { class: "ml-in1", "aria-label": "Tell Netie what to change", placeholder: "Tell Netie what to change, such as: shorter, or add that parking is free", maxlength: 1000, onkeydown: (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); e.stopPropagation(); tell(); } } });
    const tell = () => { const w = words.value.trim(); if (!w) return; Co.act(async () => { box.classList.add("is-busy"); try { await flush(); const x = S.t.draft; S.t.draft = await api(`/mail/drafts/${x.id}/rewrite`, { json: { version: x.version, words: w } }); text.value = S.t.draft.body; words.value = ""; said.textContent = "Changed. Read it before you send it."; grow(); put(); } finally { box.classList.remove("is-busy"); } }); };
    const quote = h("details", { class: "ml-older" }, h("summary", {}, "Their mail goes under it"), h("div", { class: "ml-text" }, d.quote), btn("Leave it out", () => Co.act(async () => { await flush(); await save({ quote: "" }); }), { class: "btn--small" }));
    const shut = () => Co.act(async () => { await flush(); S.edit = null; if (S.t.own) drawThread(); else drawReply(); el.card.querySelector("[data-k=change]")?.focus({ preventScroll: true }); });
    const line = (label, i) => h("label", { class: "ml-line" }, h("span", {}, label), i);
    const box = h("article", { class: "ml-card ml-card--edit", "aria-label": "Your mail", onkeydown: (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); sendNow(e); } else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); shut(); } }, ondragover: (e) => { e.preventDefault(); }, ondrop: (e) => { e.preventDefault(); drop([...e.dataTransfer.files]); } },
      gaps(d), line("To", to), line("Copy", cc), line("Subject", subject), list, text, quote, filesAt, S.state.model && !t.own && h("div", { class: "ml-tell" }, Look.face("still", { size: 20 }), words, h("button", { type: "button", class: "icon", "aria-label": "Change it", onclick: tell }, icon("send"))),
      h("footer", {}, h("span", { class: "ml-send" }, send, late), h("button", { type: "button", class: "icon", "aria-label": "Add a file", title: "Add a file", "aria-haspopup": "menu", onclick: made }, clip()), pickFile, btn("Close", shut, { class: "btn--quiet" }), said, stop));
    S.edit = { flush }; el.card.replaceChildren(box); put(); grow(); box.scrollIntoView({ block: "nearest" });
    if (blank) { const i = text.value.indexOf(blank); text.focus(); text.setSelectionRange(i, i + blank.length); } else if (!d.to.length) to.focus(); else { text.focus({ preventScroll: true }); const i = d.blanks.map((b) => text.value.indexOf(b)).find((x) => x >= 0); if (i >= 0) text.setSelectionRange(i, i + d.blanks[0].length); else text.setSelectionRange(0, 0); }
  }
  const compose = () => Co.act(async () => { const d = await api("/mail/drafts", { json: {} }); if (phone()) { S.fresh = "draft-" + d.id; Co.go("mail/draft-" + d.id); return; } history.replaceState(null, "", "#/mail/draft-" + d.id + where()); await open("draft-" + d.id); write(); again(); });
  function drawOwn() {
    const d = S.t.draft, back = h("button", { type: "button", class: "icon ml-back", "aria-label": "Back to the list", onclick: () => Co.go("mail" + where()) }, icon("back")); el.card = h("div", { class: "ml-reply" }); el.jump = h("i");
    el.one.append(h("header", { class: "ml-top" }, back, h("div", {}, h("h2", {}, d.subject || "New mail"), h("p", { class: "ml-why" }, d.by.startsWith("helper:") ? `${d.by.slice(7)} wrote this for you` : "A mail you started"))), h("div", { class: "ml-in ml-in--own" }, el.card)); el.side.replaceChildren(); el.root.classList.remove("is-side"); drawReply(); if (S.fresh === S.id) { S.fresh = ""; write(); }
  }

  /* ---- several at once: the exact mails, one press for the ones ticked ---- */
  async function review(ids) {
    const drafts = (await Promise.all(ids.map((id) => api("/mail/threads/" + enc(id)).then((t) => t.draft && { ...t.draft, about: t.subject }, () => null)))).filter((d) => d && d.key && !(d.asks || []).some((a) => a.chosen === null)); if (!drafts.length) { Co.said("None of these has a reply to send"); return; }
    const ticks = drafts.map((d) => h("input", { type: "checkbox", class: "check", checked: !d.stop && !d.warn, disabled: !!d.stop, "aria-label": "Send to " + people(d.to), onchange: () => count() })), sendAll = btn("Send", (e) => { const chosen = drafts.filter((_, i) => ticks[i].checked); s.close(); press(e, chosen).then(() => picks.clear()); }, { class: "btn--main" });
    const count = () => { const n = ticks.filter((t) => t.checked).length; sendAll.textContent = n ? "Send " + (n === 1 ? "1 mail" : n + " mails") : "Nothing ticked"; sendAll.disabled = !n; };
    const s = Look.sheet({ title: "Read these before they go", wide: true, body: [h("p", { class: "mute" }, "This is exactly what is sent. Untick what should wait."), h("ol", { class: "ml-review" }, drafts.map((d, i) => h("li", {}, ticks[i], h("div", {}, h("b", {}, d.to.map(written).join(", ") || "Nobody yet"), d.cc.length > 0 && h("small", {}, "Copy to " + d.cc.map(written).join(", ")), h("p", {}, d.subject), (d.stop || d.warn) && h("p", { class: "ml-stop" }, d.stop || d.warn), h("div", { class: "ml-text" }, d.body), d.quote && h("details", { class: "ml-older" }, h("summary", {}, "Their mail goes under it"), h("div", { class: "ml-text" }, d.quote)), attached(d)))))], actions: [btn("Close", () => s.close()), sendAll] }); count();
  }

  /* ---- who it is, beside the mail ---- */
  async function drawSide() {
    const t = S.t, s = S, id = S.id; const x = h("button", { type: "button", class: "icon ml-side__x", "aria-label": "Close", onclick: () => el.root.classList.remove("is-side") }, icon("close"));
    if (!t.customer_id) {
      const name = person(t.sender); el.side.replaceChildren(x, h("div", { class: "ml-side__in" }, pic(t.sender), h("h3", {}, name), t.sender[0] && h("p", { class: "mute ml-addr" }, t.sender[1]), t.kind !== "news" && [h("p", { class: "mute" }, "Not in your customers yet."), h("div", { class: "acts" }, btn("Add as a customer", () => tie(), { class: "btn--small" }), btn("It is one I have", async (e) => { const at = e.currentTarget, xs = await Co.accounts(); Look.menu(at, xs.length ? xs.slice(0, 60).map((a) => ({ text: a.name, run: () => tie(a.id) })) : [{ text: "No customers yet", off: true }], { title: "Which customer" }); }, { class: "btn--small btn--quiet" }))], h("div", { class: "ml-part" }, others("")))); if (t.sender[1]) rest(t.sender[1], "");
      return;
    }
    let got; try { got = await api(`/company/accounts/${enc(t.customer_id)}/story`); } catch { return; } if (S !== s || S.id !== id || S.t?.customer_id !== t.customer_id) return;
    const a = got.account, deals = got.deals.filter((d) => !["won", "lost"].includes(d.stage)), work = got.tasks.filter((k) => k.status !== "done"), note = got.notes.at(-1);
    Look.context({ kind: "accounts", id: a.id, name: a.name });
    el.side.replaceChildren(x, h("div", { class: "ml-side__in" }, h("h3", {}, h("a", { href: "#/customers/" + enc(a.id) }, a.name)), h("p", { class: "mute" }, [Co.word(Co.RELATION, a.status), a.phone].filter(Boolean).join(", ")), a.about && h("p", { class: "ml-about" }, a.about),
      h("section", { class: "ml-part" }, h("h4", {}, "Open deals"), deals.length ? h("ul", {}, deals.slice(0, 5).map((d) => h("li", {}, h("button", { type: "button", onclick: () => Co.act(() => Co.dealForm(d)) }, h("span", {}, h("b", {}, Co.title(d)), h("small", {}, [Co.word(Co.STAGES, d.stage), d.next_step, d.next_on && Co.niceDay(d.next_on)].filter(Boolean).join(", "))), d.amount && h("em", {}, Co.money(d.amount, d.currency)))))) : h("p", { class: "mute" }, "None"), btn("New deal", newDeal, { class: "btn--small btn--quiet" })),
      h("section", { class: "ml-part" }, h("h4", {}, "To do"), work.length ? h("ul", {}, work.slice(0, 5).map((k) => h("li", { class: "ml-do" }, Co.dot(k, () => Co.act(async () => { await Co.save("tasks", k, { status: "done" }, Co.shortId(k) + " done"); drawSide(); })), h("button", { type: "button", onclick: () => Co.act(() => Co.taskForm(k)) }, h("span", {}, h("b", {}, Co.title(k)), k.due_on && h("small", { class: Co.due(k.due_on).late ? "late" : "" }, Co.due(k.due_on).text)))))) : h("p", { class: "mute" }, "Nothing"), btn("New task", newTask, { class: "btn--small btn--quiet" })),
      note && h("section", { class: "ml-part" }, h("h4", {}, "Last note"), h("p", {}, note.text.slice(0, 260))), h("section", { class: "ml-part" }, others("Other mail with them")))); rest("", a.id);
  }
  const others = (head) => h("div", { class: "ml-others", hidden: true, "data-head": head || "Other mail from them" });
  async function rest(address, customer) { const s = S, id = S.id; try { const got = await api("/mail/threads" + qs(customer ? { customer, limit: 7 } : { q: address, limit: 7 })), xs = got.items.filter((r) => String(r.id) !== id).slice(0, 6), box = el.side.querySelector(".ml-others"); if (S !== s || S.id !== id || !box || !xs.length) return; box.hidden = false; box.replaceChildren(h("h4", {}, box.dataset.head), h("ul", {}, xs.map((r) => h("li", {}, h("button", { type: "button", onclick: () => go(r.id) }, h("span", {}, h("b", {}, r.subject), h("small", {}, time(r.last_at)))))))); } catch { /* the rest of the column stands */ } }

  /* ---- connecting ---- */
  const HOSTS = [
    { id: "gmail", name: "Gmail or Google Workspace", re: /@(gmail|googlemail)\./i, imap: ["imap.gmail.com", 993], smtp: ["smtp.gmail.com", 465], how: ["Turn on 2-Step Verification in your Google Account.", "Open myaccount.google.com/apppasswords and make one called Netie.", "Paste the 16 letters below."] },
    { id: "microsoft", name: "Outlook or Microsoft 365", re: /@(outlook|hotmail|live|msn)\./i, imap: ["outlook.office365.com", 993], smtp: ["smtp.office365.com", 587], how: ["Microsoft has switched app passwords off for most mailboxes.", "If yours still has them, make one under Security, Advanced security options.", "If it is refused, add your mail as files instead."] },
    { id: "icloud", name: "iCloud", re: /@(icloud|me|mac)\.com/i, imap: ["imap.mail.me.com", 993], smtp: ["smtp.mail.me.com", 587], how: ["Open account.apple.com, Sign-In and Security, App-Specific Passwords.", "Make one called Netie and paste it below."] },
    { id: "yahoo", name: "Yahoo", re: /@(yahoo|ymail)\./i, imap: ["imap.mail.yahoo.com", 993], smtp: ["smtp.mail.yahoo.com", 465], how: ["Open Yahoo Account security and choose Generate app password.", "Paste it below."] },
    { id: "other", name: "Another mail server", re: /^$/, imap: ["", 993], smtp: ["", 465], how: ["Ask whoever runs your mail for the two server names.", "They are often imap.yourcompany.com and smtp.yourcompany.com."] },
  ];
  function form(account) {
    const err = h("p", { class: "err", role: "alert" }), how = h("ol", { class: "ml-how" }), f = (name, label, more = {}) => { const i = h("input", { id: "mlc" + name, name, class: "input", required: more.need !== false, autocomplete: more.auto || "off", spellcheck: "false", type: more.type || "text", value: more.value ?? "", placeholder: more.eg, inputmode: more.mode }); return [i, h("div", { class: "field" + (more.cls || "") }, h("label", { for: "mlc" + name }, label), i)]; };
    const [address, a1] = f("address", "Your email address", { type: "email", value: account?.address, eg: "you@company.com" }), [name, a2] = f("name", "Your name, as they see it", { value: account?.name, need: false, auto: "name" }), [password, a3] = f("password", "App password", { type: "password", auto: "off" }), [ih, a4] = f("imap_host", "Reading", { value: account?.imap_host, eg: "imap.company.com" }), [ip, a5] = f("imap_port", "Port", { value: account?.imap_port || 993, mode: "numeric", cls: " ml-port" }), [sh, a6] = f("smtp_host", "Sending", { value: account?.smtp_host, eg: "smtp.company.com" }), [sp, a7] = f("smtp_port", "Port", { value: account?.smtp_port || 465, mode: "numeric", cls: " ml-port" });
    if (account) address.readOnly = true;
    const pickOne = h("div", { class: "pick ml-host", role: "radiogroup", "aria-label": "Where your mail is" }, HOSTS.map((x) => h("label", {}, h("input", { type: "radio", name: "host", value: x.id, onchange: () => choose(x) }), h("span", {}, x.name)))), servers = h("div", { class: "ml-servers" }, a4, a5, a6, a7);
    const choose = (x) => { pickOne.querySelector(`[value=${x.id}]`).checked = true; if (!account || x.id !== "other") { [ih.value, ip.value] = x.imap; [sh.value, sp.value] = x.smtp; } how.replaceChildren(...x.how.map((t) => h("li", {}, t))); };
    address.addEventListener("blur", () => { const x = HOSTS.find((y) => y.re.test(address.value)); if (x) choose(x); }); choose(account ? HOSTS.find((x) => x.imap[0] === account.imap_host) || HOSTS[4] : HOSTS[0]);
    const ok = h("button", { type: "submit", class: "btn btn--main" }, "Connect"), el_ = h("form", { class: "ml-connect", autocomplete: "off", onsubmit: async (e) => { e.preventDefault(); ok.disabled = true; ok.textContent = "Trying both servers"; err.textContent = ""; try { const made = await api("/mail/accounts", { json: { address: address.value.trim(), name: name.value.trim(), password: password.value, imap_host: ih.value.trim(), imap_port: Number(ip.value), smtp_host: sh.value.trim(), smtp_port: Number(sp.value) } }); password.value = ""; el_.dispatchEvent(new CustomEvent("made", { detail: made })); } catch (x) { err.textContent = x.message; } finally { ok.disabled = false; ok.textContent = "Connect"; } } },
      !account && pickOne, a1, h("div", { class: "ml-help" }, how), a3, a2, h("details", { class: "ml-adv", open: !!account }, h("summary", {}, "Servers"), servers), err, h("div", { class: "ml-connect__do" }, ok, h("p", { class: "mute small" }, "Netie tries both servers first. The password goes to your vault, not into this app.")));
    pickOne.addEventListener("change", (e) => { if (e.target.value === "other") el_.querySelector("details").open = true; }); return el_;
  }
  function connect(account) { const f = form(account), s = Look.sheet({ title: account ? "New password for " + account.address : "Connect a mailbox", body: f }); f.addEventListener("made", async (e) => { s.close(); Co.said(e.detail.address + " is connected. Reading it now."); await again(); if (el.root?.classList.contains("is-bare")) Co.refresh(); }); s.el.querySelector(account ? "[name=password]" : "[name=address]").focus(); }
  function leave(a) { const all = h("input", { type: "checkbox", class: "check" }), s = Look.sheet({ title: "Disconnect " + a.address + "?", body: [h("p", {}, "The password is taken out of the vault, and nothing new is read. Your mailbox itself is not changed."), h("label", { class: "ml-tick" }, all, "Also take the mails read so far off this computer")], actions: [btn("Cancel", () => s.close()), btn("Disconnect", () => { s.close(); Co.act(async () => { const r = await api(`/mail/accounts/${a.id}${all.checked ? "?mails=true" : ""}`, { method: "DELETE" }); Co.said(r.vault_cleared ? "Disconnected" : "Disconnected, but the vault did not answer. Take the password out on the Vault page."); await Co.refresh(); }); }, { class: "btn--bad" })] }); }
  const addFiles = (fs) => Co.act(async () => { let last = null; for (const f of fs) { Co.said("Reading " + f.name); last = await api("/mail/files" + qs({ filename: f.name }), { method: "POST", body: f, headers: { "content-type": "application/octet-stream" } }); Co.said(`${f.name}: ${some(last.mails, "mail")}, ${last.new} new${last.not_read ? `, ${last.not_read} could not be read` : ""}`); } if (last) { await readState(); S.view = "all"; if (last.thread) history.replaceState(null, "", "#/mail/" + last.thread + "?in=all"); else history.replaceState(null, "", "#/mail?in=all"); await Co.refresh(); } });
  const dropper = (node) => { node.addEventListener("dragover", (e) => { if ([...(e.dataTransfer?.items || [])].some((i) => i.kind === "file")) { e.preventDefault(); node.classList.add("is-over"); } }); node.addEventListener("dragleave", (e) => { if (!node.contains(e.relatedTarget)) node.classList.remove("is-over"); }); node.addEventListener("drop", (e) => { node.classList.remove("is-over"); if (e.defaultPrevented) return; const fs = [...(e.dataTransfer?.files || [])]; if (fs.length) { e.preventDefault(); addFiles(fs); } }); return node; };
  function welcome() {
    const f = form(); f.addEventListener("made", (e) => { Co.said(e.detail.address + " is connected. Reading it now."); Co.refresh(); });
    return h("div", { class: "ml-hello" }, h("header", {}, icon("mail"), h("h1", {}, "Bring your mail here"), h("p", {}, "Netie reads it, puts what needs an answer first, and has a reply ready. It is sent only when you press Send.")),
      h("div", { class: "ml-hello__two" }, S.state.vault ? f : h("div", { class: "note note--ask" }, h("p", {}, "Connecting needs the vault, where the password is kept. This copy has none yet. Mail files work now.")),
        h("aside", {}, h("h2", {}, "Or add mail files"), h("p", { class: "mute" }, "Drop .eml or .mbox files anywhere on this page. Nothing is contacted."), btn("Choose files", () => el.pick.click()), h("h2", {}, "No password at all?"), h("p", { class: "mute" }, "Signing in with a Google or Microsoft button needs a registration of this app with them. That is not done yet, so there is no such button here."))));
  }

  /* ---- the page ---- */
  function build(inner) {
    el.pick = h("input", { type: "file", multiple: true, accept: ".eml,.mbox,message/rfc822", hidden: true, onchange: (e) => { addFiles([...e.target.files]); e.target.value = ""; } });
    if (!S.state.accounts.length) { el.list = el.one = el.side = el.card = null; el.root = dropper(h("div", { class: "ml is-bare" }, el.pick, welcome())); inner.append(el.root); return false; }
    el.find = h("input", { type: "search", class: "input", placeholder: "Search mail", "aria-label": "Search mail", value: S.q, "data-k": "mq", oninput: Co.later((v) => { if (!S) return; S.q = v; history.replaceState(null, "", "#/mail" + (S.id && !phone() ? "/" + enc(S.id) : "") + where()); drawHead(); Co.act(() => readList()); }, 180), onkeydown: (e) => { if (e.key === "Escape") { e.preventDefault(); el.find.value = ""; S.q = ""; drawHead(); readList(); el.find.blur(); } else if (e.key === "ArrowDown" || e.key === "Enter") { e.preventDefault(); el.list.querySelector("[data-row]")?.focus(); if (e.key === "Enter" && S.rows[0]) go(S.rows[0].id); } } });
    el.tabs = h("div", { class: "ml-tabs", role: "group", "aria-label": "Lists" }); el.odd = h("div", { class: "ml-odd", hidden: true }); el.wrong = h("div", { class: "ml-wrong", role: "status", hidden: true }); el.list = h("div", { class: "ml-list", onscroll: () => { if (el.list.scrollTop + el.list.clientHeight > el.list.scrollHeight - 900) more(); } });
    el.one = h("section", { class: "ml-one", "aria-label": "Mail", tabindex: "-1" }); el.side = h("aside", { class: "ml-side", "aria-label": "Customer" });
    const box = h("section", { class: "ml-box", "aria-label": "Your mail" }, h("header", {}, h("h1", {}, "Mail"), h("button", { type: "button", class: "icon", "aria-label": "New mail", title: "New mail (c)", onclick: compose }, icon("edit")), h("button", { type: "button", class: "icon", "aria-label": "Mailboxes", title: "Mailboxes", "aria-haspopup": "menu", onclick: (e) => Look.menu(e.currentTarget, boxMenu(), { title: "Mailboxes" }) }, dots())), h("label", { class: "ml-find" }, icon("find"), el.find), el.tabs, el.odd, el.wrong, el.list);
    el.root = dropper(h("div", { class: "ml", "data-at": "list" }, el.pick, box, el.one, el.side)); inner.append(el.root);
    Look.onMenu(el.list, (li) => { const r = S.rows.find((x) => String(x.id) === li.dataset.id); return r && [{ text: "Open", icon: "open", key: "Enter", run: () => go(r.id) }, ticks(r) && { text: picks.on.has(String(r.id)) ? "Take out of the selection" : "Select", icon: "check", key: "X", run: () => picks.flip(String(r.id)) }, { text: r.done ? "Put back in the list" : "Done", icon: "check", key: "E", run: () => Co.act(async () => { await api(`/mail/threads/${r.id}/done`, { json: { yes: !r.done } }); await again(); }) }]; }, "li[data-id]");
    return true;
  }
  let clock = 0;
  async function tick() { if (!S || document.hidden || Co.route().page !== "mail") return; const s = S; try { if (await readState()) { if (s !== S) return; if (!el.list) { if (S.state.accounts.length) Co.refresh(); return; } drawHead(); await readList(true); if (S.id && !S.edit && S.t && !S.t.own && !document.querySelector("dialog[open]")) { const t = await api("/mail/threads/" + enc(S.id)); if (s === S && String(t.id) === S.id && !S.edit) { const plain = (x) => JSON.stringify({ ...x, draft: x.draft && { ...x.draft, key: "" } }); if (plain(t) !== plain(S.t)) { S.t = t; drawThread(); } } } } } catch { /* the bar says offline */ } }
  function end() { clearInterval(clock); S?.polls.forEach((x) => clearTimeout(x)); S?.edit?.flush().catch(() => {}); unused(); picks.end(); seen?.disconnect(); S = null; document.body.dataset.mail = ""; }
  addEventListener("hashchange", () => { if (S && Co.route().page !== "mail") end(); });
  addEventListener("beforeunload", (e) => { if (S?.edit && el.card?.querySelector(".ml-saved")?.textContent === "") S.edit.flush().catch(() => {}); });

  async function show(r) { const v = r.q.get("in") || "reply"; S.view = NAMES[v] ? v : "reply"; S.folder = Number(r.q.get("folder")) || 0; S.q = r.q.get("q") || ""; if (el.find && document.activeElement !== el.find) el.find.value = S.q; if (el.list) drawHead(); }
  Co.page("mail", { title: "Mail", icon: "mail",
    async render(inner, r) {
      end(); const s = S = fresh(); S.state = await api("/mail/state"); if (S !== s) return; if (!build(inner)) return; await show(r); clock = setInterval(tick, 6000);
      drawHead(); await readList(); if (S !== s) return;
      if (S.view === "reply" && !S.q && !S.folder && !S.rows.length && !r.q.get("in") && !S.state.counts.reply && S.state.counts.info + S.state.counts.waiting + S.state.counts.news > 0) { S.view = "all"; drawHead(); await readList(); }
      if (r.id) await open(r.id); else if (!phone() && S.rows[0]) await open_(S.rows[0].id); else drawNone();
    },
    async update(r) { if (!S) return Co.refresh(); const was = where(); await show(r); if (where() !== was) await readList(); if (r.id !== S.id) await open(r.id); },
    keys(e) {
      if (!S || !el.list) return false; const k = e.key.toLowerCase(), i = S.rows.findIndex((r) => String(r.id) === S.id), to = (n) => { const x = S.rows[Math.max(0, Math.min(S.rows.length - 1, n))]; if (x && String(x.id) !== S.id) { go(x.id); if (n > S.rows.length - 8) more(); } return true; };
      if (e.shiftKey && k !== "x") return false;
      if (k === "j" || (k === "arrowdown" && !el.one.contains(document.activeElement))) return to(i + 1); if (k === "k" || (k === "arrowup" && !el.one.contains(document.activeElement))) return to(i < 0 ? 0 : i - 1);
      if (k === "e" && S.t && !S.t.own) { done(!S.t.done); return true; } if (k === "r" && S.t) { reply(); return true; } if (k === "c") { compose(); return true; } if (k === "/") { el.find.focus(); return true; }
      if (k === "x" && S.rows[i] && ticks(S.rows[i])) { picks.flip(S.id, e.shiftKey); return true; }
      if (k === "enter" && S.t && !/^(BUTTON|A|SUMMARY)$/.test(document.activeElement?.tagName) || k === "enter" && document.activeElement?.dataset.row === S.id) { const b = el.card?.querySelector("[data-k=send]:not(:disabled)") || el.card?.querySelector(".ml-asks section:not(:has([aria-pressed=true])) button") || el.card?.querySelector("[data-k=change]"); if (b) { el.card.scrollIntoView({ block: "nearest" }); b.focus(); } return true; }
      if (k === "escape") { if (el.root.classList.contains("is-side")) { el.root.classList.remove("is-side"); return true; } if (picks.on.size) { picks.clear(); return true; } } return false;
    } });
  for (const [k, t] of [["J", "Next mail"], ["K", "The mail before"], ["Enter", "Go to the reply"], ["E", "Done, or put back"], ["R", "Change the reply"], ["C", "New mail"], ["X", "Select, to send several"], ["/", "Search"], ["Ctrl Enter", "Send, while you write"]]) Look.key(k, t, null, "Mail");
  Look.command((q) => /^(new |write )?(e-?)?mail/i.test(q) ? [{ name: "Write a new mail", icon: "mail", go: async () => { if (Co.route().page !== "mail") { Co.go("mail"); await new Promise((r) => setTimeout(r, 600)); } if (S?.state?.accounts.length) compose(); } }] : q.length > 2 ? [{ name: `Search mail for "${q}"`, icon: "mail", go: () => Co.go("mail?in=all&q=" + enc(q)) }] : []);

  /* ---- for other pages ---- */
  /* Co.customerMail(id) gives a section for the customer's own page, or nothing when there is no mail with them. */
  Co.customerMail = (id) => { const at = h("section", { class: "part", hidden: true }); api("/mail/threads" + qs({ customer: id, limit: 6 })).then((r) => { if (!r.items.length) return; at.hidden = false; at.append(h("h2", {}, "Mail ", h("small", {}, r.total)), h("ul", { class: "rows" }, r.items.map((t) => h("li", {}, h("a", { class: "line", href: "#/mail/" + t.id + "?in=all", style: "color:inherit;text-decoration:none" }, h("span", {}, h("b", {}, t.subject), h("small", {}, t.preview)), (t.warn || t.draft) && h("small", { class: t.warn ? "late" : "ml-tag" }, t.warn ? "Check first" : t.open ? "Your choice" : "Reply ready"), h("small", { class: "num mute" }, time(t.last_at))))))); }, () => {}); return at; };
  /* What waits here, for the one list on Home. Reading it there sends nothing. */
  Look.needs?.("mail", async () => { const r = await api("/mail/threads" + qs({ kind: "reply", done: "false", limit: 30 })).catch(() => ({ items: [] })); return r.items.map((t) => ({ id: "mail" + t.id, order: t.draft && !t.open ? 2 : 1, who: pic([t.who, ""]), title: t.who, line: t.warn ? "Check first: " + t.subject : t.subject, at: t.last_at, open: "mail/" + t.id, view(box) { api("/mail/threads/" + t.id).then((x) => { const m = x.messages.findLast((y) => !y.mine) || x.messages.at(-1); box.append(h("h2", {}, x.subject), h("p", { class: "mute" }, `${person(m.from)}, ${long(m.at)}`), h("div", { class: "ml-text" }, (m.new || m.text).slice(0, 1500)), x.warn.length > 0 && h("div", { class: "ml-warn" }, x.warn.map((w) => h("p", {}, w.text)), h("p", {}, h("b", {}, x.call))), x.draft && h("div", { class: "ml-card ml-card--peek" }, h("header", {}, Look.face("ready", { size: 20 }), h("h3", {}, x.draft.asks.some((a) => a.chosen === null) ? "It needs your choice" : "Reply ready")), h("div", { class: "ml-text" }, x.draft.body)), Co.link(x.draft ? "Read and send on the Mail page" : "Open the mail", "#/mail/" + t.id, "btn btn--main")); }, () => {}); }, async done() { await api(`/mail/threads/${t.id}/done`, { json: { yes: true } }); return () => api(`/mail/threads/${t.id}/done`, { json: { yes: false } }); } })); });
})();

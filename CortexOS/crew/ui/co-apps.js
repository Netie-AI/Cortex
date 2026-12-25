"use strict";
/* Apps: pages the company makes and ships. The shelf shows each one as it looks. A page opens as a workbench: the thing
   itself on the left, as wide or as narrow as the screen it is meant for, and beside it what a person does with it: say what
   should be different, see what the look found, ship it, go back. Nothing here ships by itself. */
(() => {
  const { h, btn, api } = Co;
  const enc = encodeURIComponent, KIND = { text: "Text", figures: "Key figures", chart: "Chart", list: "List", calc: "Calculator", gallery: "Pictures", warehouse: "Warehouse", steps: "Steps", contact: "Contact" };
  Object.assign(Look.ICONS, { apps: "M4.5 5h15v14h-15zM4.5 9h15M7.500 7h.01M10 7h.01M8 12.500h5M8 15.500h8", phone: "M8 3.500h8a1 1 0 0 1 1 1v15a1 1 0 0 1-1 1H8a1 1 0 0 1-1-1v-15a1 1 0 0 1 1-1zM11 17.800h2", wide: "M3.500 5h17v11h-17zM9 19.500h6M12 16v3.500", undo2: "M9 7L5 11l4 4M5.500 11H15a4 4 0 0 1 0 8h-3", redo2: "M15 7l4 4-4 4M18.500 11H9a4 4 0 0 0 0 8h3", linked: "M10 14a4 4 0 0 0 5.700 0l3-3A4 4 0 0 0 13 5.300l-1 1M14 10a4 4 0 0 0-5.700 0l-3 3A4 4 0 0 0 11 18.700l1-1", up2: "M12 18V6.500M7.500 11L12 6.500l4.500 4.500", down2: "M12 6v11.500M7.500 13l4.500 4.500 4.500-4.500", out: "M13 5h6v6M19 5l-8 8M16 13.500V19H5V8h5.500" });
  const address = (a) => location.origin + a.address, when = (t) => { const d = Co.stamp(t); if (!d) return ""; const n = Co.iso(d) === Co.iso(); return n ? `today, ${Co.clock(d)}` : `${Co.niceDay(Co.iso(d))}, ${Co.clock(d)}`; };
  async function copy(a) { const text = address(a); try { await navigator.clipboard.writeText(text); Co.said("Link copied"); } catch { const s = Look.sheet({ title: "The link", body: [h("input", { class: "input", value: text, readonly: true, onfocus: (e) => e.target.select() })], actions: [btn("Close", () => s.close())] }); } }
  const forWhom = (a, many) => !many ? "" : a.audience === "company" ? "for the company" : "only for you";

  /* a page without a picture yet: its parts as they would lie on it */
  const sketch = (kinds) => h("span", { class: "ap-sketch", "aria-hidden": "true" }, h("i", { class: "is-head" }), kinds.map((k) => h("i", { class: "is-" + k })));
  const START = { low: ["figures", "list"], quote: ["calc"], prices: ["list"], month: ["figures", "chart", "chart"], status: ["figures", "list"], dates: ["figures", "list"], how: ["steps"], contact: ["contact"], pictures: ["gallery"], pack: ["calc"], warehouse: ["warehouse"] };

  /* ================= bringing files in ================= */
  async function walk(items) {
    const out = [], roots = [...items].map((i) => i.webkitGetAsEntry?.()).filter(Boolean);
    const read = (e, path) => new Promise((done, no) => e.isFile ? e.file((f) => { out.push([path + f.name, f]); done(); }, no) : (() => { const r = e.createReader(), more = () => r.readEntries(async (xs) => { if (!xs.length) return done(); for (const x of xs) { if (out.length > 4000) return done(); await read(x, path + e.name + "/"); } more(); }, no); more(); })());
    for (const e of roots) await read(e, ""); return out;
  }
  async function send(files, to = "", at = -1) {
    const skip = /(^|\/)(node_modules|\.git)\//; const keep = files.filter(([p]) => !skip.test(p)); if (!keep.length) throw new Error("There was nothing in it.");
    const total = keep.reduce((n, [, f]) => n + f.size, 0); if (total > 60 * 1048576) throw new Error("That is more than 60 MB. Make the pictures smaller, or drop only the finished page.");
    const head = new TextEncoder().encode(JSON.stringify(keep.map(([path, f]) => ({ path, size: f.size })))), len = new Uint8Array(4); new DataView(len.buffer).setUint32(0, head.length);
    return api("/apps/drop" + Co.qs({ app: to, at: to ? at : "" }), { method: "POST", headers: { "content-type": "application/octet-stream" }, body: new Blob([len, head, ...keep.map(([, f]) => f)]) });
  }
  function dropper(done, to, at) {
    const file = h("input", { type: "file", accept: ".zip,.html,.htm", hidden: true, onchange: () => take([...file.files].map((f) => [f.name, f])) }), dir = h("input", { type: "file", webkitdirectory: true, hidden: true, onchange: () => take([...dir.files].map((f) => [f.webkitRelativePath || f.name, f])) });
    const said = h("p", { class: "mute small" }, "A folder with an index.html in it, a zip, or one HTML file. It is shown as it is."), err = h("p", { class: "err", role: "alert" });
    async function take(files) { if (!files.length) return; err.textContent = ""; box.classList.add("is-busy"); try { done(await send(files, to, at())); } catch (e) { err.textContent = e.message; } finally { box.classList.remove("is-busy"); file.value = dir.value = ""; } }
    const box = h("div", { class: "drop ap-drop", ondragover: (e) => { e.preventDefault(); box.classList.add("is-over"); }, ondragleave: () => box.classList.remove("is-over"), ondrop: async (e) => { e.preventDefault(); e.stopPropagation(); box.classList.remove("is-over"); take(await walk(e.dataTransfer.items)); } }, h("p", {}, h("b", {}, to ? "Drop the new one here" : "Drop your page here")), said, err, h("div", { class: "acts" }, btn("Choose a folder", () => dir.click()), btn("Choose a zip or a file", () => file.click())), file, dir);
    return box;
  }

  /* ================= the shelf ================= */
  let words = "", use = [];
  function card(a, many) {
    const state = a.live ? [`Version ${a.live} is live`, a.changed && "changed since"].filter(Boolean).join(", ") : "Draft, not online";
    return h("li", { class: "ap-card", "data-k": a.id }, h("a", { href: "#/apps/" + a.id, "data-row": "" }, h("span", { class: "ap-card__pic" }, a.picture ? h("img", { src: `/crew/apps/${a.id}/shot/${a.picture}/wide`, alt: "", loading: "lazy" }) : sketch(a.kind === "made" ? ["figures", "list"] : ["text"])), h("b", {}, a.title), h("small", {}, h("i", { class: "ap-dot", "data-on": a.live ? "1" : "0" }), state, many && a.live && h("span", {}, ", " + forWhom(a, many)))),
      a.live && h("button", { type: "button", class: "icon", title: "Copy the link", "aria-label": `Copy the link of ${a.title}`, onclick: () => copy(a) }, Look.icon("linked")));
  }
  async function shelf(el) {
    const r = Co.route(), q = r.q.get("q") || "", got = await api("/apps" + Co.qs({ q })), many = got.many, first = !got.total && !q;
    const acts = got.can_change ? [h("button", { type: "button", class: "btn", onclick: () => { const s = Look.sheet({ title: "Ship a page you have", body: [dropper((a) => { s.close(); Co.said(a.done); Co.go("apps/" + a.id); }, "", () => -1)], actions: [btn("Cancel", () => s.close())] }); } }, "Ship a page you have")] : [];
    Co.add(el, [Co.head("Apps", "Pages and small tools for your people, made from one sentence", ...acts)]);
    if (got.can_change) el.append(ask(got, first));
    if (!got.can_change && !got.total && !q) { el.append(Co.empty("No apps yet", "When somebody ships a page for the company, it stands here.")); return; }
    const list = h("ul", { class: "ap-shelf", role: "list" }, got.items.map((a) => card(a, many)));
    if (got.total > 8 || q) el.append(h("div", { class: "filters ap-find" }, h("input", { type: "search", class: "grow", placeholder: "Find a page", "aria-label": "Find a page", "data-k": "find", value: q, oninput: Co.later((v) => Co.setFilter({ q: v })) }), h("span", { class: "count mute", role: "status" }, Co.some(got.total, "page"))));
    if (got.items.length) el.append(list); else if (q) el.append(h("p", { class: "mute" }, "No page has these words in its name."));
    if (got.total > got.items.length) { const more = btn("Show more", () => Co.act(async () => { const next = await api("/apps" + Co.qs({ q, offset: list.children.length })); list.append(...next.items.map((a) => card(a, many))); if (!next.items.length || list.children.length >= next.total) more.remove(); })); el.append(h("p", { class: "ap-more" }, more)); }
  }
  function ask(got, first) {
    const box = h("textarea", { class: "ap-ask__t", rows: 2, maxlength: 2000, "data-k": "ask", "aria-label": "What should the page do?", placeholder: "Say what you need, such as: a page where my buyer sees what runs low", value: words, oninput: () => { words = box.value; fit(); go.disabled = !words.trim(); } }), err = h("p", { class: "err", role: "alert" });
    const fit = () => { box.style.height = "auto"; box.style.height = Math.min(220, box.scrollHeight) + "px"; };
    const chips = h("div", { class: "ap-use" }), go = btn("Make it", () => make({ ask: words, use }), { class: "btn--main", disabled: !words.trim() });
    const drawUse = () => chips.replaceChildren(...use.map((u) => h("button", { type: "button", class: "ap-chip", title: "Take it out", onclick: () => { use = use.filter((x) => x !== u); drawUse(); } }, u.name, Look.icon("close"))), h("button", { type: "button", class: "btn btn--quiet btn--small", onclick: pickUse }, Look.icon("tables"), use.length ? "Add more" : "Choose tables or figures"));
    async function pickUse() {
      const items = (await Co.act(() => api("/apps/sources")))?.items; if (!items) return; const on = new Set(use.map((u) => u.key));
      const s = Look.sheet({ title: "What it may use", body: [items.length ? h("ul", { class: "ap-src", role: "list" }, items.map((i) => h("li", {}, h("label", {}, h("input", { type: "checkbox", class: "check", checked: on.has(i.key), onchange: (e) => e.target.checked ? on.add(i.key) : on.delete(i.key) }), h("span", {}, h("b", {}, i.name), h("small", {}, `${i.place}, ${Co.some(i.rows, "row")}: ${i.columns.slice(0, 6).join(", ")}${i.columns.length > 6 ? ", ..." : ""}`)))))) : h("p", { class: "mute" }, "There are no tables and no figures yet. Make a table first, or write the prices and names into your sentence.")], actions: [btn("Let Netie choose", () => { use = []; drawUse(); s.close(); }, { class: "far" }), btn("Use these", () => { use = items.filter((i) => on.has(i.key)); drawUse(); s.close(); }, { class: "btn--main" })] });
    }
    async function make(body) {
      const say = go.textContent; go.disabled = true; err.textContent = ""; wrap.classList.add("is-busy"); go.textContent = "Making it";
      try { const a = await api("/apps", { json: { ...body, use: (body.use || []).map((u) => u.key) } }); words = ""; use = []; Co.said(a.done); Co.go("apps/" + a.id); } catch (e) { err.textContent = e.message; } finally { wrap.classList.remove("is-busy"); go.textContent = say; go.disabled = !words.trim(); }
    }
    box.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); if (words.trim()) make({ ask: words, use }); } });
    const starts = h("ul", { class: "ap-starts", role: "list" }, got.starts.map((s) => h("li", {}, h("button", { type: "button", title: s.needs || null, onclick: () => make({ start: s.id }) }, sketch(START[s.id] || ["text"]), h("span", {}, h("b", {}, s.name), h("small", {}, s.about))))));
    const wrap = h("section", { class: "ap-ask" + (first ? " is-first" : "") }, h("div", { class: "ap-ask__b" }, box, h("div", { class: "ap-ask__d" }, chips, go)), err, !got.model && h("p", { class: "mute small ap-ask__n" }, "No AI model is connected, so Netie takes the ready page that fits your words best."));
    const more = h("details", { class: "ap-ready", open: first || null }, h("summary", {}, first ? "Or start from one that is ready" : "Start from one that is ready"), starts);
    drawUse(); setTimeout(fit); return h("div", {}, wrap, more);
  }

  /* ================= one page ================= */
  let E = null;
  async function open(el, id) {
    const a = await api("/apps/" + enc(id)), same = E?.a.id === id; E = { a, el, view: same ? E.view : innerWidth < 760 ? "phone" : "wide", show: same && E.show !== "draft" && a.versions.some((v) => v.n === E.show) ? E.show : a.draft ? "draft" : a.live, waved: new Set(), who: same ? E.who : null, frame: null };
    const title = a.draft && a.can_change ? h("button", { type: "button", class: "plain name", title: "Change the name", onclick: (e) => Look.edit(e.currentTarget, { value: E.a.title, save: (v) => a.kind === "made" ? move({ do: "set", title: v }) : post("title", { title: v }) }) }, a.title) : a.title;
    E.lead = h("p", { class: "lead ap-lead" }); E.stage = h("div", { class: "ap-stage" }); E.side = h("div", { class: "ap-side" });
    const more = a.can_change && h("button", { type: "button", class: "icon", "aria-label": "More", "aria-haspopup": "menu", onclick: (e) => Look.menu(e.currentTarget, menu()) }, Look.icon("more"));
    Co.add(el, [h("header", { class: "head" }, h("div", {}, h("h1", { "data-record": id }, title), E.lead), h("div", { class: "acts" }, more)), h("div", { class: "ap-desk" }, E.stage, E.side)]);
    draw(); if (a.draft && !a.draft.check && a.can_change) look();
  }
  const menu = () => [{ text: "Save it as a file", icon: "file", run: () => { const l = h("a", { href: `/crew/apps/${E.a.id}/save/${E.show}`, download: "" }); document.body.append(l); l.click(); l.remove(); } }, E.a.audience === "company" && { text: "Change the name of the link", icon: "linked", run: relink }, E.a.live && { text: "Take it off its link", icon: "close", run: () => post("close", {}) }, "-", { text: "Put the page away", icon: "bin", bad: true, run: away }].filter(Boolean);
  async function away() { const { id, title } = E.a; await Co.act(async () => { await api("/apps/" + id, { method: "DELETE" }); Co.go("apps"); Co.said(`${title} is put away`, { text: "Undo", run: async () => { await api(`/apps/${id}/bring-back`, { json: {} }); Co.go("apps/" + id); } }); }); }
  function relink() { Co.form({ title: "The name of the link", intro: "Small letters, figures and dashes. The link people have already goes on working.", ok: "Use this name", fields: [{ name: "name", label: location.host + "/apps/", value: E.a.link, max: 48, required: true }], submit: async (_c, now) => { take(await api(`/apps/${E.a.id}/link`, { json: { name: now.name } })); return undefined; } }); }

  function take(a) { const me = E; if (!me || me.a.id !== a.id) return; const was = me.a; me.a = a; if (a.done) Co.said(a.done); if (a.draft?.hash !== was.draft?.hash) { me.show = "draft"; me.waved.clear(); } draw(was.draft?.hash !== a.draft?.hash); if (a.draft && !a.draft.check && a.can_change) look(); }
  async function post(way, body) { const id = E.a.id; try { take(await api(`/apps/${id}/${way}`, { json: { seen: E.a.draft?.n, ...body } })); return true; } catch (e) { await failed(e); return false; } }
  const move = async (m) => { try { take(await api(`/apps/${E.a.id}/edit`, { json: { seen: E.a.draft.n, move: m } })); return true; } catch (e) { await failed(e); return false; } };
  async function failed(e) { Co.said(e.message); if (e.status === 409 || e.status === 422) { const me = E; try { const a = await api("/apps/" + me.a.id); if (E === me) take({ ...a, done: "" }); } catch { /* the words above say enough */ } } }
  let looking = "";
  async function look(again = false) {
    const me = E, digest = me.a.draft.hash; if (looking === digest) return; looking = digest; drawSide();
    try { const a = await api(`/apps/${me.a.id}/check`, { json: { again } }); if (E === me) { looking = ""; if (a.draft?.hash === me.a.draft.hash) { me.a = a; drawSide(); } } } catch (e) { if (E === me) { me.fault = e.message; } } finally { if (looking === digest) looking = ""; if (E === me) drawSide(); }
  }

  function draw(fresh = true) { drawLead(); if (fresh || !E.frame) drawStage(); else E.note.textContent = showing(); drawSide(); }
  function drawLead() {
    const a = E.a; E.lead.replaceChildren(...(a.live ? [h("i", { class: "ap-dot", "data-on": "1" }), h("span", {}, `Version ${a.live} is live at `), h("a", { href: a.address, target: "_blank", rel: "noopener" }, location.host + a.address.replace(/\/$/, "")), h("button", { type: "button", class: "btn btn--small", onclick: () => copy(a) }, Look.icon("linked"), "Copy the link")] : [h("i", { class: "ap-dot", "data-on": "0" }), h("span", {}, a.versions.length ? "Not online. Its versions are kept." : "A draft. Nobody can open it yet.")]));
  }

  /* ---- the thing itself ---- */
  const showing = () => { const a = E.a; return E.show !== "draft" ? (E.show === a.live ? `Version ${E.show}, live now` : `Version ${E.show}, an older one`) : !a.live ? "The draft" : a.draft?.is_live ? "The draft, the same as what is live" : "The draft. The link still shows version " + a.live; };
  function drawStage() {
    const a = E.a, made = a.kind === "made", tag = E.show === "draft" ? a.draft.hash.slice(0, 12) : "v" + E.show, src = a.can_change ? `/crew/apps/${a.id}/look/${E.show}/?${tag}` : a.address;
    const frame = h("iframe", { src, title: `${a.title}, as it will look`, sandbox: "allow-scripts allow-forms allow-modals", referrerpolicy: "no-referrer", loading: "eager" }), holder = h("div", { class: "ap-screen", "data-v": E.view }, frame); E.frame = frame;
    const pick = (v, icon, text) => h("a", { href: "#", role: "button", "aria-current": E.view === v ? "true" : null, onclick: (e) => { e.preventDefault(); E.view = v; drawStage(); } }, h("span", {}, Look.icon(icon), text));
    const d = a.draft, bar = h("div", { class: "ap-bar" }, h("div", { class: "switch", role: "group", "aria-label": "The screen it is shown on" }, pick("wide", "wide", "Wide"), pick("phone", "phone", "Phone")), E.note = h("span", { class: "ap-bar__n" }, showing()),
      E.show !== "draft" && a.can_change ? btn("Back to the draft", () => { E.show = "draft"; draw(); }, { class: "btn--small" }) : made && a.can_change && h("div", { class: "ap-bar__u" }, h("button", { type: "button", class: "icon", title: "Undo", "aria-label": "Undo", disabled: !d.can_undo || null, onclick: () => post("undo", {}) }, Look.icon("undo2")), h("button", { type: "button", class: "icon", title: "Do it again", "aria-label": "Do it again", disabled: !d.can_redo || null, onclick: () => post("redo", {}) }, Look.icon("redo2"))));
    E.stage.replaceChildren(bar, holder); const fit = () => { if (!holder.isConnected) return; const w = holder.clientWidth, real = E.view === "phone" ? 390 : Math.max(1180, w), k = E.view === "phone" ? 1 : Math.min(1, w / real); holder.style.setProperty("--w", real + "px"); holder.style.setProperty("--k", k); }; new ResizeObserver(fit).observe(holder); fit();
  }

  /* ---- what a person does with it ---- */
  const MARK = { true: "check", false: "close", null: "help" };
  const line = (x) => h("li", { "data-ok": String(x.ok) }, h("span", { class: "ap-mark", "aria-hidden": "true" }, x.ok === null ? "?" : Look.icon(x.ok ? "check" : "close")), h("div", {}, h("b", {}, x.title), h("p", {}, x.said), x.where.length > 0 && h("p", { class: "ap-where" }, x.where.join(", ")), x.may && E.a.can_change && h("label", {}, h("input", { type: "checkbox", class: "check", checked: E.waved.has(x.key), onchange: (e) => { e.target.checked ? E.waved.add(x.key) : E.waved.delete(x.key); drawSide(); } }), "I looked at it. Ship it like this")));
  function drawSide() {
    const a = E.a, d = a.draft, typed = E.side.querySelector("[data-k=change]"), text = typed?.value || "", had = typed && document.activeElement === typed;
    if (!a.can_change) { E.side.replaceChildren(h("section", { class: "ap-box" }, h("h2", {}, "Open it"), h("p", { class: "mute" }, `Made by ${a.by}. ${a.live ? `Version ${a.live}, since ${when(a.live_at)}.` : ""}`), h("div", { class: "acts" }, h("a", { class: "btn btn--main", href: a.address, target: "_blank", rel: "noopener" }, "Open the page"), btn("Copy the link", () => copy(a))))); return; }
    E.side.replaceChildren(...[E.show !== "draft" ? older() : ship(), E.show === "draft" && (a.kind === "made" ? change() : h("section", { class: "ap-box" }, h("h2", {}, "A newer one"), h("p", { class: "mute" }, "You made this page somewhere else. Change it there, then drop it here."), dropper(take, a.id, () => E.a.draft.n))), a.kind === "made" && E.show === "draft" && parts(), versions(), h("section", { class: "ap-box ap-net" }, h("h2", {}, "On the internet"), h("p", { class: "mute" }, a.internet))].filter(Boolean));
    const now = E.side.querySelector("[data-k=change]"); if (now && text) { now.value = text; now.dispatchEvent(new Event("input")); } if (had) now?.focus();
  }
  function ship() {
    const a = E.a, d = a.draft, c = d.check, busy = looking === d.hash, bad = c ? c.lines.filter((x) => x.ok === false && !(x.may && E.waved.has(x.key))) : [], none = c ? c.lines.filter((x) => x.ok === null) : [], next = (a.top || 0) + 1, same = d.is_live;
    const to = E.who || (a.live || a.audience === "company" ? a.audience : "company"), who = a.many && h("div", { class: "ap-who", role: "radiogroup", "aria-label": "Who can open it" }, [["company", "The company", "Everybody who can sign in here"], ["me", "Only me", "To anybody else it does not exist"]].map(([k, t, s]) => h("label", {}, h("input", { type: "radio", name: "who", checked: to === k, disabled: k === "me" && a.audience === "company" && !a.can_close || null, onchange: () => { E.who = k; if (a.live) post("audience", { audience: k }); } }), h("span", {}, h("b", {}, t), h("small", {}, s)))));
    const go = btn(busy ? "Looking at it first" : `Ship version ${next}`, async () => { go.disabled = true; go.textContent = "Shipping"; if (await post("ship", { hash: d.hash, audience: a.many ? to : null, accept: [...E.waved] })) { const n = E.a.live; Co.said(`Version ${n} is live`, { text: "Copy the link", run: () => copy(E.a) }); } else drawSide(); }, { class: "btn--main ap-go", disabled: busy || bad.length > 0 });
    const open_ = bad.length > 0 || none.length > 0, sum = !c ? (busy ? "Opening it, wide and on a phone" : E.fault || "Not looked at yet") : bad.length ? `${Co.some(bad.length, "thing")} to put right first` : none.length ? `Fine, and ${Co.some(none.length, "thing")} nobody could look at` : `All ${c.lines.length} checks are fine`;
    return h("section", { class: "ap-box ap-ship", "data-bad": bad.length ? "1" : null }, h("h2", {}, same ? `Version ${a.live} is live` : a.live ? "Ship what you changed" : "Ship it"), !same && a.live && d.different.length > 0 && h("div", { class: "ap-diff" }, h("p", {}, `Different from version ${a.live}:`), h("ul", {}, d.different.map((x) => h("li", {}, x)))),
      d.left?.length > 0 && h("details", { class: "ap-left", open: !same || null }, h("summary", {}, `${Co.some(d.left.length, "thing")} left out`), h("ul", {}, d.left.map((x) => h("li", {}, x)))), h("details", { class: "ap-check", open: open_ || null }, h("summary", { class: busy ? "is-busy" : null, "data-ok": !c ? null : bad.length ? "false" : "true" }, sum), c && h("ul", { role: "list" }, c.lines.map(line)), c && h("button", { type: "button", class: "plain small", onclick: () => look(true) }, `Look again. Last looked ${when(c.at)}`)),
      who, same ? h("p", { class: "mute ap-same" }, "The draft is the same as what is live. Change something and it becomes the next version.") : go, d.wrote === "model" && !same && h("p", { class: "mute small" }, "Netie chose the words. Read them before you ship."));
  }
  function change() {
    const a = E.a, made = a.kind === "made", go = btn("Change it", () => run(), { class: "btn--main", disabled: true }), box = h("textarea", { class: "input", rows: 2, maxlength: 2000, "data-k": "change", "aria-label": "What should be different?", placeholder: "Make the chart a list. Add our opening hours: Mon-Fri 9-6", oninput: () => { go.disabled = !box.value.trim(); box.style.height = "auto"; box.style.height = Math.min(200, box.scrollHeight + 2) + "px"; }, onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); if (box.value.trim()) run(); } } });
    async function run() { go.disabled = true; go.textContent = "Changing it"; const id = E.a.id, ask = box.value; try { const got = await api("/apps/" + id, { method: "PATCH", json: { seen: E.a.draft.n, ask } }); if (box.value === ask) box.value = ""; take(got); } catch (e) { err.textContent = e.message; go.textContent = "Change it"; go.disabled = false; if (e.status === 409) await failed(e); } }
    const err = h("p", { class: "err", role: "alert" }), pic = h("input", { type: "file", accept: "image/jpeg,image/png,image/webp", multiple: true, hidden: true, onchange: () => pictures([...pic.files]) });
    return h("section", { class: "ap-box" }, h("h2", {}, "Say what should be different"), box, err, h("div", { class: "acts" }, go, made && btn("Bring the figures up to date", () => post("fresh", {})), btn("Add pictures", () => pic.click()), pic), a.draft.words && h("p", { class: "mute small ap-last" }, `Last: ${a.draft.words}`));
  }
  async function pictures(files) {
    if (!files.length) return; const id = E.a.id, bad = []; let n = 0;
    for (const f of files) { Co.said(`Bringing in ${++n} of ${files.length}`); try { await api(`/apps/${id}/pictures/add` + Co.qs({ filename: f.name }), { method: "POST", headers: { "content-type": "application/octet-stream" }, body: f }); } catch (e) { bad.push(`${f.name}: ${e.message}`); } }
    if (bad.length < files.length) await post("place", {}); if (bad.length) Co.said(bad.join(" "));
  }

  /* what stands on it, in order */
  function parts() {
    const ps = E.a.draft.spec.parts, name = (p) => p.title || KIND[p.kind];
    return h("section", { class: "ap-box" }, h("h2", {}, "What is on it"), h("ol", { class: "ap-parts" }, h("li", { class: "ap-parts__h" }, h("button", { type: "button", class: "ap-part", onclick: editHead }, h("b", {}, "Title and look"), h("small", {}, `${E.a.draft.spec.look}`))), ps.map((p, i) => h("li", { "data-k": p.id }, h("button", { type: "button", class: "ap-part", onclick: () => edit(p) }, h("b", {}, name(p)), p.title && h("small", {}, KIND[p.kind])), h("button", { type: "button", class: "icon", "aria-label": `Move ${name(p)} up`, title: "Up", disabled: i === 0 || null, onclick: () => move({ do: "move", id: p.id, after: i > 1 ? ps[i - 2].id : "" }) }, Look.icon("up2")), h("button", { type: "button", class: "icon", "aria-label": `Move ${name(p)} down`, title: "Down", disabled: i === ps.length - 1 || null, onclick: () => move({ do: "move", id: p.id, after: ps[i + 1].id }) }, Look.icon("down2")), h("button", { type: "button", class: "icon", "aria-label": `Take ${name(p)} out`, title: "Take it out", disabled: ps.length === 1 || null, onclick: () => move({ do: "remove", id: p.id }) }, Look.icon("bin"))))));
  }
  const LOOKS = [["clear", "Clear"], ["paper", "Paper"], ["bold", "Bold"]];
  function editHead() { const s = E.a.draft.spec; Co.form({ title: "Title and look", values: s, fields: [{ name: "title", label: "Title", max: 80, required: true }, { name: "lead", label: "The sentence under it", type: "area", max: 260 }, { name: "look", label: "Look", options: LOOKS }], submit: async (c) => { if (Object.keys(c).length) take(await api(`/apps/${E.a.id}/edit`, { json: { seen: E.a.draft.n, move: { do: "set", ...c } } })); } }); }
  async function edit(p) {
    const src = p.from ? ((await Co.act(() => api("/apps/sources")))?.items || []).find((s) => s.key === p.from) : null, cols = src?.columns || [], pairs = cols.map((c) => [c, c]), fields = [{ name: "title", label: "Heading", max: 90 }, { name: "note", label: "A line under it", max: 280 }], values = { title: p.title, note: p.note }, out = {};
    const read = { text: (v) => ({ paras: v.paras.split(/\n\s*\n/).filter(Boolean), points: v.points.split("\n").filter(Boolean) }), steps: (v) => ({ items: v.items.split(/\n\s*\n/).filter(Boolean).map((x) => { const [title, ...rest] = x.split("\n"); return { title, text: rest.join(" ") }; }) }), contact: (v) => ({ items: v.items.split("\n").filter(Boolean).map((x) => { const m = /^(phone|email|where|open|note)\s*:\s*(.+)$/i.exec(x); return { kind: { phone: "phone", email: "mail", where: "place", open: "hours", note: "note" }[(m?.[1] || "note").toLowerCase()], value: m ? m[2] : x }; }) }), list: (v) => ({ columns: v.columns.split(",").map((x) => x.trim()).filter(Boolean), sort: v.sort ? { column: v.sort, down: v.down === "1" } : null }), chart: (v) => ({ shape: v.shape }), gallery: (v) => ({ pictures: p.pictures.map((x, i) => ({ ...x, words: v["w" + i] })) }) };
    if (p.kind === "text") { fields.push({ name: "paras", label: "Text", hint: "An empty line begins a new paragraph", type: "area", max: 8000 }, { name: "points", label: "Points", hint: "One on each line", type: "area", max: 4000 }); values.paras = p.paras.join("\n\n"); values.points = p.points.join("\n"); }
    if (p.kind === "steps") { fields.push({ name: "items", label: "Steps", hint: "The first line is the step, what follows explains it. An empty line begins the next one", type: "area", max: 8000 }); values.items = p.items.map((i) => [i.title, i.text].filter(Boolean).join("\n")).join("\n\n"); }
    if (p.kind === "contact") { fields.push({ name: "items", label: "Lines", hint: "One on each line, beginning with Phone, Email, Where, Open or Note", type: "area", max: 3000 }); values.items = p.items.map((i) => `${{ phone: "Phone", mail: "Email", place: "Where", hours: "Open", note: "Note" }[i.kind]}: ${i.value}`).join("\n"); }
    if (p.kind === "list" && cols.length) { fields.push({ name: "columns", label: "Columns, in their order", hint: "There are: " + cols.join(", "), type: "area", max: 700 }, { name: "sort", label: "Sorted by", options: [["", "As in the table"], ...pairs], half: true }, { name: "down", label: "Which first", options: [["0", "Smallest first"], ["1", "Largest first"]], half: true }); values.columns = p.columns.join(", "); values.sort = p.sort?.column || ""; values.down = p.sort?.down ? "1" : "0"; }
    if (p.kind === "chart") { fields.push({ name: "shape", label: "Drawn with", options: [["column", "Standing bars"], ["bar", "Lying bars"], ["line", "A line"]] }); values.shape = p.shape; }
    if (p.kind === "gallery") p.pictures.forEach((x, i) => { fields.push({ name: "w" + i, label: `Words under picture ${i + 1}`, max: 140 }); values["w" + i] = x.words; });
    const el = Co.form({ title: p.title || KIND[p.kind], values, fields, submit: async (c, now) => { if (!Object.keys(c).length) return; Object.assign(out, p, { title: now.title, note: now.note }, read[p.kind]?.(now) || {}); take(await api(`/apps/${E.a.id}/edit`, { json: { seen: E.a.draft.n, move: { do: "put", id: p.id, part: out } } })); } });
    el.querySelectorAll("textarea").forEach((t) => { t.rows = Math.min(12, Math.max(3, t.value.split("\n").length + 1)); }); if (p.kind === "calc") el.querySelector(".fields").append(h("p", { class: "mute small" }, "To change a field or a sum, say it in words in the box on the page."));
  }

  function versions() {
    const a = E.a; if (!a.versions.length) return null;
    return h("section", { class: "ap-box" }, h("h2", {}, "Versions"), h("ol", { class: "ap-vers", role: "list" }, a.versions.map((v) => h("li", { "aria-current": E.show === v.n ? "true" : null }, h("button", { type: "button", class: "ap-ver", title: `Look at version ${v.n}`, onclick: () => { E.show = v.n; draw(); } }, v.picture ? h("img", { src: `/crew/apps/${a.id}/shot/${v.picture}/wide`, alt: "", loading: "lazy" }) : sketch(["text"]), h("span", {}, h("b", {}, `Version ${v.n}`, v.live && h("i", { class: "mark" }, "Live")), h("small", {}, `${Co.who(v.by)}, ${when(v.at)}`), h("small", {}, v.different.length ? v.different.join(". ") : v.n === 1 ? "The first one" : ""))), !v.live && btn(a.live && v.n < a.live ? "Back to this" : "Make it live", () => post("back", { n: v.n }), { class: "btn--small" })))));
  }
  const older = () => { const a = E.a, v = a.versions.find((x) => x.n === E.show); return h("section", { class: "ap-box" }, h("h2", {}, `Version ${v.n}`), h("p", { class: "mute" }, `Shipped by ${Co.who(v.by)}, ${when(v.at)}. A version never changes.`), v.live ? h("p", {}, "This is what the link shows now.") : h("div", { class: "acts" }, btn(a.live && v.n < a.live ? `Go back to version ${v.n}` : `Make version ${v.n} live`, () => post("back", { n: v.n }), { class: "btn--main" }))); };

  Look.command(async (q) => {
    const m = /^(?:new |make (?:an? )?)?(?:app|page|web ?page|tool)\b[:\s]*(.*)$/i.exec(q), make = m ? [{ name: m[1] ? "Make an app: " + m[1] : "Make an app", icon: "apps", go: () => { words = m[1] || ""; Co.go("apps"); } }] : [];
    if (q.length < 2) return make; try { const got = await api("/apps" + Co.qs({ q, limit: 4 })); return [...make, ...got.items.map((a) => ({ name: a.title, more: a.live ? "Live" : "Draft", kind: "App", go: () => Co.go("apps/" + a.id) }))]; } catch { return make; }
  });
  Co.page("apps", { title: "Apps", icon: "apps", render: async (el, r) => { if (r.id) await open(el, r.id); else { E = null; await shelf(el); } } });
})();

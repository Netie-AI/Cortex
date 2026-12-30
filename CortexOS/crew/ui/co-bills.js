"use strict";
/* Match bills: supplier bills against orders and deliveries. Its own page, behind the Money right.

   #/bills                the saved checks, and starting one
   #/bills/<id>/files     what each file is, and which column is what, to put right
   #/bills/<id>           what is wrong, the money first, and what to pay each supplier
   #/bills/<id>/messages  a message for each supplier, to read and take along

   Everything is worked out by the server. This page shows it and sends back what a person says. */
(() => {
  const { h, btn, link, api, some } = Co, icon = Look.icon, enc = encodeURIComponent;
  Object.assign(Look.ICONS, { bills: "M6 3.500h12v17l-3-2-3 2-3-2-3 2zM9 8h6M9 11.500h6M9 15h3" });
  const cash = (m, c) => { if (m === "" || m === null || m === undefined) return ""; const [a, b = ""] = String(m).replace("-", "").split("."); return `${String(m).startsWith("-") ? "-" : ""}${c ? (Co.SIGN[c] || c) + "\u00a0" : ""}${a.replace(/\B(?=(\d{3})+(?!\d))/g, ",")}.${b.padEnd(2, "0").slice(0, 2)}`; };
  const price = (v) => { const [a, b = ""] = String(v).split("."); return b.length > 2 ? `${cash(a).slice(0, -3)}.${b}` : cash(v); };   /* at least cents, and every place a price has */
  const cell = (k, v) => k === "Date" ? Co.niceDay(v) || v : /^-?\d+(\.\d+)?$/.test(v) ? k === "Unit price" ? price(v) : ["Amount", "Total"].includes(k) ? cash(v) : ["Quantity", "Came", "Sent back"].includes(k) ? v.replace(/\B(?<!\.\d*)(?=(\d{3})+(?!\d))/g, ",") : v : v;
  const both = (list) => list.map((t, i) => [i > 0 && h("i", {}, i === list.length - 1 ? " and " : ", "), h("b", {}, cash(t.money, t.currency))]);
  const fixed = (v) => typeof v === "number" ? cash(v.toFixed(2)) : "", say = (at) => { const d = Co.stamp(at); return d ? (Co.iso(d) === Co.iso() ? "today" : Co.niceDay(Co.iso(d))) : ""; };
  const real = (file) => /^(own|made|set)-/.test(file);   /* the made-up example holds its files itself */
  const shot = (e) => `/crew/docs/files/${enc(e.file)}/page/${e.page || 1}`, drawn = (e) => /\.pdf$/i.test(e.name) && /^(own|made)-/.test(e.file);
  const named = (name, file) => real(file) ? link(name, "#/docs/file/" + enc(file)) : h("span", {}, name);

  /* ---- waiting: one line until it is done ---- */
  async function busy(words, fn) {
    const el = h("div", { class: "fi-busy", role: "status" }, h("p", {}, h("i", { "aria-hidden": "true" }), words)); document.body.append(el);
    try { return await fn(); } finally { el.remove(); }
  }

  /* ---- the list: saved checks, and starting one ---- */
  let home = null;
  const load = async () => { home = await api("/bills"); };
  const start = (ids) => Co.act(async () => { const c = await busy(ids.length > 3 ? `Reading ${ids.length} files. A long file takes a little while` : "Reading the files", () => api("/bills", { json: { files: ids } })); D = c; Co.go(`bills/${c.id}/files`); });
  const example = () => Co.act(async () => { const c = await busy("Opening the made-up example", () => api("/bills/example", { json: {} })); D = c; Co.go(`bills/${c.id}/files`); });
  /* Which files go in: the ones that look right by their name are ticked already, and every one added here. */
  async function choose(ticked, then, words) {
    await load();
    let all = home.files, q = ""; const on = new Set(ticked.filter((id) => all.some((f) => f.id === id))), first = new Set(on);
    const ul = h("ul", { class: "bi-choose" }), said = h("div", { role: "status" });
    const go = btn("Start", async () => { const ids = [...on]; sheet.close(); await then(ids); }, { class: "btn--main" });
    const tell = () => { go.disabled = !on.size; go.textContent = on.size ? `${words} ${some(on.size, "file")}` : "Choose files"; };
    const fill = () => ul.replaceChildren(...(all.length ? all.filter((f) => f.name.toLowerCase().includes(q)).sort((a, b) => first.has(b.id) - first.has(a.id)).slice(0, 200).map((f) => h("li", {}, h("label", {}, h("input", { type: "checkbox", class: "check", checked: on.has(f.id), onchange: (e) => { if (e.target.checked) on.add(f.id); else on.delete(f.id); tell(); } }), h("span", {}, f.name), h("small", {}, say(f.at))))) : [h("li", { class: "mute" }, "No file yet. Add the orders, the deliveries and the supplier invoices.")]));
    const pick = h("input", { type: "file", id: "biPick", class: "sr", multiple: true, accept: ".xlsx,.xlsm,.csv,.pdf,.docx,.txt,.jpg,.jpeg,.png", onchange: async (e) => {
      const files = [...e.target.files], bad = []; e.target.value = ""; let done = 0;
      for (const f of files) {
        said.replaceChildren(h("p", { class: "mute" }, `Adding ${++done} of ${files.length}: ${f.name}`));
        try { const got = await api("/docs/files?filename=" + enc(f.name), { method: "POST", body: f, headers: { "content-type": "application/octet-stream" } }); on.add(got.id); first.add(got.id); }
        catch (err) { bad.push(`${f.name}: ${err.message}`); }
      }
      try { await load(); all = home.files; } catch (err) { bad.push(err.message); }
      said.replaceChildren(...bad.map((t) => h("p", { class: "bi-bad" }, t))); fill(); tell();
    } });
    fill(); tell();
    const sheet = Look.sheet({ title: "Match bills", body: [h("p", { class: "mute" }, "Take the orders, the deliveries and the supplier invoices. Excel, CSV or PDF, in English, Malay or Chinese. Files added here are kept with the company's files."), pick, h("div", { class: "bi-add" }, btn([icon("plus"), "Add files from this device"], () => pick.click(), { class: "btn--small" })), said, h("input", { type: "search", class: "input", placeholder: "Name of the file", "aria-label": "Name of the file", oninput: (e) => { q = e.target.value.toLowerCase(); fill(); } }), ul], actions: [btn("Cancel", () => sheet.close()), go] });
  }
  const pickThen = () => Co.act(() => choose(home.files.filter((f) => f.looks).map((f) => f.id), start, "Start with"));
  const state = (c) => c.totals.length ? [both(c.totals), c.totals.length > 1 ? " look wrong" : " looks wrong"] : c.look ? "Nothing is proven to be wrong" : "Nothing wrong was found";
  const waits = (c) => [c.open > 0 && `${c.open.toLocaleString("en-GB")} without an answer`, c.look > 0 && `${c.look.toLocaleString("en-GB")} to look at`].filter(Boolean).join(", ");
  let more = false;
  function drawList(el) {
    const can = home.can_change, saved = home.checks;
    el.append(Co.head("Match bills", "Holds your orders, deliveries and supplier invoices against each other, and shows what is wrong and what to pay.", can && btn("Choose files", pickThen, { class: "btn--main" }), can && btn("Try the made-up example", example)));
    if (!saved.length) { el.append(Co.empty("No check yet", can ? "Choose the files of one month, or try the made-up example first." : "Somebody who may change things can start one.")); return; }
    el.append(h("ul", { class: "bi-saved", "aria-label": "Saved checks" }, saved.slice(0, more ? 200 : 20).map((c) => h("li", {}, h("a", { href: "#/bills/" + c.id, "data-row": c.id, "data-k": "bi" + c.id }, icon("bills"), h("span", { class: "bi-saved__n" }, h("b", {}, c.title), h("small", {}, c.example && h("em", {}, "Made up"), `${some(c.files.length, "file")}, ${say(c.changed_at)}`)), h("span", { class: "bi-saved__s" }, state(c), waits(c) && h("small", {}, waits(c))))))), saved.length > 20 && !more && btn(`Show all ${saved.length}`, () => { more = true; Co.redraw(); }, { class: "btn--small btn--quiet" }));
  }

  /* ---- one check ---- */
  let D = null, F = null, M = null, open = "", kind = "", cap = 60, words = {};   /* F: findings of a long check that came one after the other, M: its messages */ const on = new Set(), linesOf = new Map(), wide = new Set();
  const put = (d) => { D = d; F = M = null; linesOf.clear(); if (all()) for (const id of on) if (!(d.findings || []).some((f) => f.id === id)) on.delete(id); Co.redraw(); };
  const all = () => (D.findings || []).length >= (D.all || 0);   /* the page holds every finding, or the first of many */
  const rows = () => all() ? D.findings.filter((f) => !kind || (kind === "new" ? f.new : f.kind === kind)) : F?.kind === kind ? F.rows : kind ? null : (F = { kind, rows: D.findings, all: D.all }).rows;
  const asks = new Set(), once = async (key, fn) => { if (asks.has(key)) return; asks.add(key); try { await Co.act(fn); } finally { asks.delete(key); } };   /* a page that is drawn again does not ask again */
  const further = (from) => once(`f${D.id}${kind}${from}`, async () => { const id = D.id, k = kind, r = await api(`/bills/${id}/findings` + Co.qs({ start: from, kind: k })); if (D.id !== id || kind !== k) return; F = { kind: k, rows: from ? [...F.rows, ...r.findings] : r.findings, all: r.all }; Co.redraw(); });
  const send = (what, json, line) => Co.act(async () => { const r = line ? await busy(line, () => api(`/bills/${D.id}/${what}`, { json })) : await api(`/bills/${D.id}/${what}`, { json }); put(r); return r; });
  const field = (label, input, hint) => h("label", { class: "bi-field" }, h("span", {}, label), input, hint && h("small", {}, hint));
  const menu = () => [!D.example && { text: "Add files", icon: "plus", run: addFiles }, { text: "Rename", icon: "docs", run: () => Co.form({ title: "Name of this check", fields: [{ name: "title", label: "Name", value: D.title, required: true, max: 120 }], submit: async (f) => { put(await api(`/bills/${D.id}/set`, { json: f })); document.getElementById("coBox").close(); return false; } }) }, { text: "Limit and currency", icon: "bills", run: limits }, "-", { text: D.example ? "Delete the example" : "Delete this check", icon: "bin", bad: true, run: () => Co.act(async () => { const id = D.id; await api("/bills/" + id, { method: "DELETE" }); Co.go("bills"); Co.said("Deleted", { text: "Undo", run: async () => { await api(`/bills/${id}/back`, { json: {} }); Co.go("bills/" + id); } }); }) }].filter(Boolean);
  const limits = () => Co.form({ title: "Limit and currency", intro: "Differences up to the limit are left out. 0 shows every sen.", fields: [{ name: "tolerance", label: "Leave out differences up to", value: D.settings.tolerance, mode: "decimal", max: 12, half: true }, { name: "home", label: "Currency where none is written", value: D.settings.home, max: 3, half: true }], submit: async (_c, f) => { put(await api(`/bills/${D.id}/set`, { json: f })); document.getElementById("coBox").close(); return false; } });
  const addFiles = () => Co.act(() => choose(D.newer.map((f) => f.id), (ids) => more_(ids), "Add"));
  const more_ = (ids) => Co.act(async () => { const r = await busy("Reading the new files", () => api(`/bills/${D.id}/files`, { json: { files: ids } })); put(r); Co.said(r.added ? `${some(r.added, "file")} added.${r.news ? ` ${some(r.news, "finding")} ${r.news === 1 ? "is" : "are"} new.` : " Nothing new was found."}` : "These files were in it already."); });
  const excel = () => Co.act(async () => { const r = await busy("Making the Excel file", () => api(`/bills/${D.id}/excel`, { json: {} })); const a = h("a", { href: r.file.url, download: "" }); document.body.append(a); a.click(); a.remove(); Co.said(`${r.file.name} is with the company's files`, { text: "Open it", run: () => Co.go("docs/file/" + enc(r.file.id)) }); });

  function top(el, step) {
    const n = D.open + D.look, asks = D.docs.filter((d) => d.kind === "unsure" || d.unsure?.length || d.unsure_lines).length;
    el.append(h("header", { class: "head" }, h("div", {}, h("h1", { "data-record": D.id }, D.title), h("p", { class: "lead" }, `${some(D.files.length, "file")}, checked ${say(D.changed_at)}. `, D.example ? "Made up. No real company, price or invoice." : "")),
      h("div", { class: "acts" }, D.can_change && step !== "files" && btn([icon("down"), "Excel"], excel, { class: "btn--main" }), D.can_change && h("button", { type: "button", class: "btn", "aria-haspopup": "menu", onclick: (e) => Look.menu(e.currentTarget, menu()) }, "More", icon("more")))));
    if (D.can_change && D.newer.length) el.append(h("p", { class: "bi-newer", role: "status" }, h("span", {}, `${some(D.newer.length, "newer file")} ${D.newer.length === 1 ? "looks" : "look"} like ${D.newer.length === 1 ? "it belongs" : "they belong"} here.`), btn("Choose and add", addFiles, { class: "btn--small" })));
    const at = "#/bills/" + D.id, tab = (k, text, count, to) => [k, [text, count > 0 && h("small", {}, count.toLocaleString("en-GB"))], to];
    el.append(Co.tabs("Steps", [tab("files", "Files", asks, at + "/files"), tab("", "What is wrong", n, at), tab("messages", "Messages", D.letters, at + "/messages")], step));
  }

  /* ---- step 1: what each file is ---- */
  const FACTS = [["number", "Number"], ["supplier", "Supplier"], ["po", "Order"], ["date", "Date"], ["total", "Total"], ["currency", "Currency"]], PAPER = ["order", "delivery", "invoice", "credit"];
  const fix = (doc, json) => send("fix", { doc: doc.id, ...json }, "Working it out again");
  function drawFiles(el) {
    const can = D.can_change, next = btn("Show what is wrong", () => Co.go("bills/" + D.id), { class: "btn--main" });
    el.append(h("div", { class: "bi-step" }, h("p", {}, can ? "This is what was read. Put right what is not, then go on." : "This is what was read."), next));
    el.append(h("ul", { class: "bi-docs" }, D.docs.map((d) => { const known = home?.kinds || {}, unsure = d.kind === "unsure", paper = PAPER.includes(d.kind), id = "bi" + d.id.replace(/\W/g, ""), shown = wide.has(d.id);
      return h("li", { class: unsure ? "is-unsure" : null, "data-doc": d.id }, h("div", { class: "bi-doc" }, h("div", { class: "bi-doc__n" }, h("h2", {}, named(d.name, d.file)), h("p", {}, d.place && Co.sentence(d.place) + ". ", d.why)), can ? h("label", {}, h("span", { class: "sr" }, "What " + d.name + " is"), h("select", { "data-k": id, onchange: (e) => fix(d, { kind: e.target.value }) }, Object.entries(known).map(([k, t]) => h("option", { value: k, selected: k === d.kind }, t)))) : h("b", {}, known[d.kind])),
        paper && !d.list && h("dl", { class: "bi-facts" }, FACTS.filter(([k]) => d[k] || ["number", "supplier"].includes(k) && d.pages.length).map(([k, t]) => h("div", { class: d.unsure?.includes(k) ? "is-unsure" : null }, h("dt", {}, t), h("dd", {}, k === "date" ? Co.niceDay(d[k]) : k === "total" ? cash(d[k]) : d[k] || "not found"))), can && btn("Change", () => headForm(d), { class: "btn--small btn--quiet" })),
        d.problems.length > 0 && h("ul", { class: "bi-notes" }, d.problems.map((p) => h("li", {}, p))), d.rounded && h("ul", { class: "bi-notes" }, h("li", {}, d.rounded)),
        (d.labels.length > 0 || d.count > 0) && h("details", { open: shown, ontoggle: (e) => { if (e.target.open === wide.has(d.id)) return; if (e.target.open) { wide.add(d.id); showLines(d, e.target.querySelector(".bi-lines")); } else wide.delete(d.id); } }, h("summary", { "data-k": id + "s" }, `${some(d.count, "line")} read${d.labels.length ? ", and what each column is" : ""}`, d.unsure_lines > 0 && h("mark", {}, `${d.unsure_lines} not clear`)), d.labels.length > 0 && columns(d, can), h("div", { class: "bi-lines" }, shown && later(d)))); })));
    el.append(h("div", { class: "bi-step" }, h("span", {}), D.docs.length > 3 ? btn(next.textContent, () => Co.go("bills/" + D.id), { class: "btn--main" }) : null));
  }
  const later = (d) => { const el = h("div", {}); showLines(d, el); return el; };
  function headForm(d) {
    Co.form({ title: d.name, intro: "What stands at the head of this paper.", values: Object.fromEntries(FACTS.map(([k]) => [k, d[k] || ""])), fields: FACTS.map(([k, t]) => ({ name: k, label: k === "number" ? { order: "Order number", delivery: "Delivery number", invoice: "Invoice number", credit: "Number of the credit note" }[d.kind] : t, type: k === "date" ? "date" : "text", mode: k === "total" ? "decimal" : null, half: k !== "supplier", max: 120 })).filter((f) => !(d.kind === "order" && f.name === "po")), submit: async (f) => { if (!Object.keys(f).length) return; const r = await api(`/bills/${D.id}/fix`, { json: { doc: d.id, ...f } }); document.getElementById("coBox").close(); put(r); return false; } });
  }
  function columns(d, can) {
    const names = home?.fields || {}, of = Object.fromEntries(Object.entries(d.columns).map(([f, i]) => [i, f]));
    return h("div", { class: "bi-cols" }, d.labels.map((label, i) => label === "Page" ? null : h("label", {}, h("span", { title: label }, label), h("select", { disabled: !can, "data-k": `c${d.id}${i}`, onchange: (e) => { const to = e.target.value, was = of[i], now = {}; if (was) now[was] = -1; if (to) now[to] = i; fix(d, { columns: { ...d.columns, ...now } }); } }, h("option", { value: "" }, "Not used"), Object.entries(names).map(([k, t]) => h("option", { value: k, selected: of[i] === k }, t))), h("small", {}, d.sample.map((r) => r[i]).filter(Boolean).slice(0, 2).join(", ")))));
  }
  async function showLines(d, el, from = 0) {
    const key = d.id + "|" + from; try { if (!linesOf.has(key)) { if (!from) el.replaceChildren(h("p", { class: "mute" }, "Reading the lines")); linesOf.set(key, await api(`/bills/${D.id}/lines` + Co.qs({ doc: d.id, start: from }))); } } catch (e) { el.replaceChildren(h("p", { class: "mute" }, e.message)); return; }
    const got = linesOf.get(key), heads = [...new Set(got.rows.flatMap((r) => r.cells.map(([k]) => k)))], can = D.can_change && PAPER.includes(d.kind), num = new Set(["Quantity", "Came", "Sent back", "Unit price", "Amount"]);
    const table = h("div", { class: "scroll", tabindex: "0", role: "region", "aria-label": "Lines of " + d.name }, h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Place"), heads.map((k) => h("th", { class: num.has(k) ? "num" : null }, k)), can && h("th", {}, h("span", { class: "sr" }, "Change")))), h("tbody", {}, got.rows.map((r) => { const cells = Object.fromEntries(r.cells); return h("tr", {}, h("td", {}, r.where || "row " + r.row), heads.map((k) => h("td", { class: [num.has(k) && "num", r.check.includes(k) && "is-unsure"].filter(Boolean).join(" ") || null, title: r.check.includes(k) ? "The picture was not clear here" : null }, cell(k, cells[k] || ""))), can && h("td", {}, btn("Change", () => cellForm(d, r, cells), { class: "btn--small btn--quiet", "aria-label": `Change ${cells["Item code"] || cells.Description || "this line"}, ${r.where}` }))); }))));
    const to = from + got.rows.length, foot = h("div", {}, to < got.total && btn(`Show ${Math.min(100, got.total - to)} more of ${(got.total - to).toLocaleString("en-GB")}`, () => { foot.remove(); const next = h("div", {}); el.append(next); showLines(d, next, to); }, { class: "btn--small" }));
    if (!got.rows.length) el.replaceChildren(h("p", { class: "mute" }, "No line was read.")); else el.replaceChildren(table, foot);
  }
  function cellForm(d, r, cells) {
    const all = [["item", "Item code"], ["what", "Description"], [d.kind === "delivery" ? "got" : "qty", d.kind === "delivery" ? "Came" : "Quantity"], ["unit", "Unit"], ["price", "Unit price"], ["amount", "Amount"], ["po", "Order"]].filter(([k]) => d.kind !== "delivery" || !["price", "amount"].includes(k));
    Co.form({ title: "Put this line right", intro: `${d.name}, ${r.where || "row " + r.row}. The file itself stays as it is.`, values: Object.fromEntries(all.map(([k, t]) => [k, cells[t] || ""])), fields: all.map(([k, t]) => ({ name: k, label: t, half: k !== "what", max: 200, mode: ["qty", "got", "price", "amount"].includes(k) ? "decimal" : null })), submit: async (f) => { if (!Object.keys(f).length) return; const got = await api(`/bills/${D.id}/fix`, { json: { doc: d.id, cells: { [r.row]: f } } }); document.getElementById("coBox").close(); put(got); return false; } });
  }

  /* ---- step 2: what is wrong ---- */
  function drawFound(el) {
    const can = D.can_change, counts = D.counts, total = D.by.reduce((n, [, k]) => n + k, 0);
    el.append(h("section", { class: "bi-sum" }, h("p", { class: "bi-sum__m" }, D.totals.length ? [both(D.totals), D.totals.length > 1 ? " look wrong" : " looks wrong"] : D.look ? "Nothing is proven to be wrong" : D.not_checked.length ? "Not everything could be checked" : "Nothing wrong was found"),
      D.look > 0 && h("p", {}, `${some(D.look, "more finding")} ${D.look === 1 ? "is" : "are"} to look at. ${D.look === 1 ? "It is" : "They are"} not proven, so ${D.look === 1 ? "it is" : "they are"} not in ${D.totals.length ? "this sum" : "a sum"} and in no message.`),
      h("p", {}, `${counts.matched.toLocaleString("en-GB")} of ${some(counts.invoice_lines, "invoice line")} found on an order. ${some(counts.invoices, "invoice")}, ${some(counts.orders, "order")}, ${some(counts.deliveries, "delivery line")}.`, D.again && ` ${D.news ? some(D.news, "finding") + (D.news === 1 ? " is" : " are") + " new since the last files." : "Nothing is new since the last files."}`), D.not_checked.map((t) => h("p", { class: "is-ask" }, t)), Number(D.settings.tolerance) > 0 && h("p", {}, `Differences up to ${D.settings.tolerance} are left out${D.small.length ? ": " + D.small.map((s) => `${s.count} of together ${cash(s.money, s.currency)}`).join(", ") : ""}.`)));
    toPay(el);
    if (!total) { if (!D.not_checked.length) el.append(Co.empty("Orders, deliveries and invoices agree", "Add the next files when they come.", can && !D.example && btn("Add files", addFiles))); known(el); return; }
    if (kind && kind !== "new" && !D.by.some(([k]) => k === kind)) kind = "";
    const chip = (k, t, n) => h("button", { type: "button", "aria-pressed": String(kind === k), "data-k": "bik" + k, onclick: () => { kind = k; cap = 60; open = ""; Co.redraw(); } }, t, h("small", {}, n.toLocaleString("en-GB")));
    el.append(h("div", { class: "fi-kinds bi-kinds", role: "group", "aria-label": "Kind" }, chip("", "All", total), D.again && D.news > 0 && chip("new", "New", D.news), D.by.map(([k, n]) => chip(k, (home?.titles || {})[k] || k, n))));
    const list = rows(); if (!list) { el.append(h("p", { class: "mute", role: "status" }, "Reading the findings")); further(0); return; }
    const shown = list.slice(0, cap), wrong = shown.filter((f) => !f.group), look = shown.filter((f) => f.group), many = all() ? list.length : F.all;
    if (wrong.length) el.append(h("ul", { class: "bi-found", "aria-label": "What is wrong" }, wrong.map((f) => one(f, can))));
    if (look.length) el.append(h("section", { class: "bi-look", "aria-labelledby": "biLook" }, h("h2", { id: "biLook" }, "To look at"), h("p", {}, "The papers here do not prove these. Their amounts are not in the sum above and in no message" + (can ? ", until you take one in." : ".")), h("ul", { class: "bi-found", "aria-label": "To look at" }, look.map((f) => one(f, can)))));
    if (many > shown.length) el.append(h("div", { class: "bi-further" }, btn(`Show ${Math.min(60, many - shown.length)} more of ${(many - shown.length).toLocaleString("en-GB")}`, () => { cap += 60; if (cap > list.length && list.length < many) further(list.length); else Co.redraw(); }, { class: "fi-further" }), !all() && h("p", { class: "mute" }, "All of them are in the Excel.")));
    known(el);
    if (on.size) el.append(h("div", { class: "picked glass bi-picked", role: "toolbar", "aria-label": "Chosen findings" }, h("b", {}, `${on.size} chosen`), btn("Agreed", () => tick([...on], "agreed", ""), { class: "btn--main btn--small" }), btn("Fine as it is", () => fine([...on]), { class: "btn--quiet btn--small" }), h("button", { type: "button", class: "icon", "aria-label": "Choose none", onclick: () => { on.clear(); Co.redraw(); } }, icon("close"))));
    if (can && D.open === 0 && D.totals.length) el.append(h("p", { class: "bi-done" }, "Everything that is wrong has an answer. ", link("Go to the messages", `#/bills/${D.id}/messages`)));
  }
  /* Their invoices, less credit notes and what is in dispute. No figure is shown where one of those is not known. */
  const few = (list) => list.length > 12 ? `${list.slice(0, 12).join(", ")} and ${list.length - 12} more` : list.join(", ");
  function toPay(el) {
    if (!D.to_pay?.length) return;
    el.append(h("section", { class: "bi-pay", "aria-labelledby": "biPay" }, h("h2", { id: "biPay" }, "To pay, by supplier"), h("ul", {}, D.to_pay.map((r) => h("li", { "data-supplier": r.supplier }, h("div", { class: "bi-pay__n" }, h("b", {}, r.supplier || "Supplier not known"),
      h("small", {}, `Invoiced ${cash(r.billed, r.currency)}`, Number(r.credits) !== 0 && `, credit notes ${cash(r.credits, r.currency)}`, Number(r.disputed) !== 0 && `, in dispute ${cash(r.disputed, r.currency)}`),
      r.hold?.length > 0 && h("small", { "data-hold": "" }, h("b", {}, "Do not pay as they are: "), few(r.hold)), r.hold?.length > 0 && r.fine.length > 0 && h("small", { "data-fine": "" }, "Nothing found wrong on: ", few(r.fine)), r.notes.map((n) => h("small", { class: "is-ask" }, n))),
      r.pay === "" ? h("span", { class: "bi-pay__s is-ask" }, r.why) : h("span", { class: "bi-pay__s" }, h("b", {}, cash(r.pay, r.currency)))))), h("p", { class: "mute" }, D.pay_note)));
  }
  /* What is good to know and is no finding: papers that stand here twice, and rows that look the same. */
  function known(el) {
    const part = (list, n, title) => n > 0 && h("details", { class: "fi-did" }, h("summary", {}, title), h("ul", {}, list.map((t) => h("li", {}, t)), n > list.length && h("li", {}, `and ${(n - list.length).toLocaleString("en-GB")} more`)));
    el.append(h("div", { class: "bi-known" }, part(D.repeats, D.repeats_all, `${some(D.repeats_all, "row")} the same as another, all counted`), part(D.once, D.once_all, `${some(D.once_all, "paper")} in two files, counted once`)));
  }
  const tick = async (ids, state_, reason) => { const r = await send("tick", { ids, state: state_, reason }); if (r) { on.clear(); Co.redraw(); } };
  const fine = (ids) => Co.form({ title: ids.length > 1 ? `These ${ids.length} are fine` : "This is fine", intro: "It is taken out of the total. Your reason is kept beside it and in the Excel.", ok: "Save", fields: [{ name: "reason", label: "Why", required: true, max: 300, placeholder: "The price was agreed by phone on 3 November" }], submit: async (f) => { const r = await api(`/bills/${D.id}/tick`, { json: { ids, state: "ignore", reason: f.reason } }); on.clear(); document.getElementById("coBox").close(); put(r); return false; } });
  function one(f, can) {
    const is = open === f.id, t = f.tick, title = (home?.titles || {})[f.kind] || f.kind, id = "bi" + f.id;
    return h("li", { class: [f.group === 0 && "is-risk", t.state && "is-" + t.state, is && "is-open", on.has(f.id) && "is-on"].filter(Boolean).join(" ") || null, "data-m": f.id },
      h("div", { class: "bi-row" }, can && (f.risk || f.look) && h("label", { class: "fi-tick" }, h("input", { type: "checkbox", class: "check", checked: on.has(f.id), "aria-label": "Choose: " + f.say, "data-k": "t" + f.id, onchange: (e) => { if (e.target.checked) on.add(f.id); else on.delete(f.id); Co.redraw(); } })),
        h("button", { type: "button", class: "bi-open", "aria-expanded": String(is), "aria-controls": is ? id : null, "data-row": f.id, "data-k": f.id, onclick: () => { open = is ? "" : f.id; Co.redraw(); } }, h("span", { class: "bi-money" }, f.money && (Number(f.money) || f.risk) ? cash(f.money, f.currency) : "", f.money && f.group > 0 && Number(f.money) > 0 && h("small", {}, "not in the total")), h("span", { class: "bi-say" }, h("b", {}, title, f.new && h("em", {}, "New"), f.check && h("em", { class: "is-ask" }, "Picture not clear"), t.state === "agreed" && h("em", { class: "is-good" }, "Agreed"), t.state === "ignore" && h("em", {}, "Fine")), h("span", {}, f.say), f.why && h("span", { class: "bi-why" }, f.why), f.supplier && h("small", {}, f.supplier)), icon("chev"))),
      is && detail(f, can, id));
  }
  function detail(f, can, id) {
    const sides = [["invoice", "On the invoice"], ["order", "On the order"], ["delivery", "What came"]].filter(([k]) => f.sides[k].length), t = f.tick, seen = new Set();
    return h("div", { class: "bi-more", id }, f.notes.length > 0 && h("ul", { class: "bi-notes" }, f.notes.map((n) => h("li", {}, n))), t.was && h("p", { class: "is-ask" }, `This was answered before, when it was ${cash(t.money, f.currency)}. The amount changed, so look at it again.`), t.reason && t.state && h("p", {}, `${t.who || "Somebody"}: ${t.reason}`),
      f.may.length > 0 && h("div", { class: "bi-may" }, h("b", {}, can ? "Is it one of these?" : "It may be one of these"), f.may.map((m) => can ? btn([icon("check"), m.say], () => send("same", { line: f.line, key: m.key }, "Working it out again"), { class: "btn--small" }) : h("p", {}, m.say))),
      h("div", { class: "bi-sides", "data-n": sides.length }, sides.map(([k, title]) => h("section", {}, h("h3", {}, title), f.sides[k].slice(0, 8).map((e) => paper(e, f, seen)), f.sides[k].length > 8 && h("p", { class: "mute" }, `and ${f.sides[k].length - 8 + (f.more || 0)} more, all in the Excel`)))),
      h("p", { class: "bi-do" }, (home?.do || {})[f.kind]), can && (f.risk || f.look) && h("div", { class: "acts" }, t.state ? btn("Take the answer back", () => tick([f.id], "", ""), { class: "btn--small" }) : [btn(f.look ? "It is wrong, take it in" : "Agreed, to be put right", () => tick([f.id], "agreed", ""), { class: "btn--main btn--small" }), btn("Fine as it is", () => fine([f.id]), { class: "btn--small" })]));
  }
  /* What differs between the two sides stands out: the quantity, the price or the sum that the finding is about. */
  const ABOUT = { over_delivered: ["Quantity", "Came"], over_ordered: ["Quantity"], price: ["Unit price"], sum: ["Amount", "Total"], twice: ["Number", "Total"], differs: ["Currency", "Unit"], not_ordered: ["Amount"], not_billed: ["Came"] };
  function paper(e, f, seen) {
    const key = e.file + "|" + e.page, pic = drawn(e) && !seen.has(key); seen.add(key);
    return h("article", { class: "bi-paper" }, h("header", {}, named(e.name, e.file), h("small", {}, [e.where, e.how === "scan" && "read from a picture"].filter(Boolean).join(", "))),
      h("dl", {}, e.cells.filter(([k]) => !["Supplier", "Invoice", "Order", "Delivery"].includes(k) || e.line === "" || k === "Delivery").map(([k, v]) => h("div", { class: [(ABOUT[f.kind] || []).includes(k) && !(f.kind === "over_delivered" && e.kind === "order") && "is-it", e.check.includes(k) && "is-unsure"].filter(Boolean).join(" ") || null }, h("dt", {}, k), h("dd", {}, cell(k, v))))), pic && h("a", { class: "bi-pic", href: shot(e), target: "_blank", rel: "noopener", title: "Open the page by itself" }, h("img", { src: shot(e), alt: `Page ${e.page || 1} of ${e.name}`, loading: "lazy", onerror: (x) => x.target.closest("a").remove() })));
  }

  /* ---- step 3: messages ---- */
  const letters = (from) => once(`m${D.id}${from}`, async () => { const id = D.id, r = await api(`/bills/${id}/messages` + Co.qs({ start: from })); if (D.id !== id) return; M = { rows: from ? [...M.rows, ...r.messages] : r.messages, all: r.all }; Co.redraw(); });
  function drawMessages(el) {
    if (!D.messages && !M) { el.append(h("p", { class: "mute", role: "status" }, "Writing the messages")); letters(0); return; }
    const list = D.messages || M.rows, many = D.messages ? list.length : M.all;
    if (!list.length) { el.append(Co.empty("No message is needed", "There is one for each supplier with something that is proven wrong, or that you took in, and that nobody called fine.")); return; }
    el.append(h("p", { class: "bi-lead" }, "One message for each supplier, in Chinese when their invoice is Chinese. Nothing is sent from here. Read it, change what you like, then take it along."));
    el.append(h("ul", { class: "bi-mails" }, list.map((m) => { const k = D.id + m.supplier, now = words[k] ||= { subject: m.subject, text: m.text, of: m.text }; if (now.of !== m.text) words[k] = { subject: m.subject, text: m.text, of: m.text }; const w = words[k];
      const text = h("textarea", { class: "input", rows: Math.min(18, w.text.split("\n").length + 3), maxlength: 50000, lang: m.language, "aria-label": "Message to " + (m.supplier || "the supplier"), oninput: (e) => { w.text = e.target.value; } }, w.text), subject = h("input", { class: "input", value: w.subject, maxlength: 200, lang: m.language, "aria-label": "Subject", oninput: (e) => { w.subject = e.target.value; } });
      return h("li", {}, h("header", {}, h("h2", {}, m.supplier || "Supplier not known"), h("p", {}, `${some(m.count, "point")}, `, both(m.money))), m.more > 0 && h("p", { class: "is-ask" }, `The first ${m.count - m.more} points stand here. The other ${m.more.toLocaleString("en-GB")} are in the Excel. It holds your other suppliers too, so copy out only the rows of this one.`), m.check > 0 && h("p", { class: "is-ask" }, `${m.check === 1 ? "One point rests" : m.check + " points rest"} on a picture that was not clear. Look at the paper before you send this.`), subject, text,
        h("div", { class: "acts" }, btn("Copy", () => Co.act(async () => { await navigator.clipboard.writeText(w.text); Co.said("Copied"); }), { class: "btn--small" }), D.can_change && btn(D.can_mail ? "Put it in the mail drafts" : "Open in my mail program", () => Co.act(() => mail(m, w)), { class: "btn--small" }))); })));
    if (many > list.length) el.append(btn(`Show ${Math.min(20, many - list.length)} more of ${many - list.length}`, () => letters(list.length), { class: "fi-further" }));
  }
  async function mail(m, w, yes) {
    let r; try { r = await api(`/bills/${D.id}/mail`, { json: { supplier: m.supplier, subject: w.subject, text: w.text, yes } }); } catch (e) { if (e.status === 409 && !yes) { Co.said(e.message.replace(" Press again if that is fine.", ""), { text: "That is fine", run: () => mail(m, w, true) }); return; } throw e; }
    if (r.draft) { Co.said("The draft is in Mail. Nothing was sent.", { text: "Open Mail", run: () => Co.go("mail?in=drafts") }); return; }
    const url = URL.createObjectURL(new Blob([r.mail], { type: "message/rfc822" })), a = h("a", { href: url, download: r.name }); document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 4000); Co.said("Open the file. It is a draft in your own mail program. Nothing was sent.");
  }

  /* ---- the page ---- */
  function draw(el, step) { top(el, step); if (step === "files") drawFiles(el); else if (step === "messages") drawMessages(el); else drawFound(el); }
  Co.page("bills", { title: "Match bills", icon: "bills", up: () => "bills", draw: (el, r) => { const [id, step = ""] = r.id ? r.id.split("/") : [""]; if (!id) drawList(el); else draw(el, step); }, async render(el, r, again) {
    const [id, step = ""] = r.id ? r.id.split("/") : [""];
    if (!id) { await load(); Look.context({ kind: "bills", id: "bills", name: "Match bills" }); drawList(el); return; }
    if (!home) await load(); if (step && !["files", "messages"].includes(step)) throw new Co.Fail("There is nothing at this address.", 404);
    if (again || D?.id !== id) { if (D?.id !== id) { F = M = null; open = ""; kind = ""; cap = 60; on.clear(); linesOf.clear(); wide.clear(); words = {}; } D = await api("/bills/" + enc(id)); F = M = null; }
    Look.context({ kind: "bills", id: "bills-" + id, name: D.title }); draw(el, step);
  } });
  Look.command((q) => /^(?:match|check|compare)?\s*(?:supplier\s+)?(?:bills?|invoices?)$/i.test(q) ? [{ name: "Match bills", icon: "bills", go: () => Co.go("bills") }] : []);
})();

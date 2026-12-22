"use strict";
/* Company pages: what every page shares. Text from the server only ever goes in as a text node
   (see h), never as markup. Each page lives in its own co-<name>.js and registers itself here. */
const Co = (() => {
  const $ = (id) => document.getElementById(id);
  const pages = {};

  /* ---- building the page ---- */
  function h(tag, props, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else if (k === "class") el.className = v;
      else if (k === "value" || k === "checked" || k === "disabled" || k === "selected") el[k] = v;
      else el.setAttribute(k, v === true ? "" : String(v));
    }
    add(el, kids);
    return el;
  }
  function add(el, kids) {
    for (const kid of kids.flat(Infinity)) if (kid !== undefined && kid !== null && kid !== false && kid !== "") el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
    return el;
  }
  function svg(tag, props, ...kids) {
    const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [k, v] of Object.entries(props || {})) if (v !== undefined && v !== null) el.setAttribute(k, String(v));
    return add(el, kids);
  }
  const btn = (text, onclick, more = {}) => h("button", { type: "button", ...more, class: "btn " + (more.class || ""), onclick }, text);
  const link = (text, href, cls = "") => h("a", { href, class: cls || null }, text);

  /* ---- talking to the server ---- */
  class Fail extends Error { constructor(text, status) { super(text); this.status = status; } }
  const OFFLINE = "Netie Crew did not answer. Check that it is running and that you are connected, then try again.";
  let offline = false;
  function setOffline(now) { if (offline === now) return; offline = now; document.body.classList.toggle("is-offline", now); drawOffline(); }
  async function api(path, opt = {}) {
    let res; const { json, ...rest } = opt;
    try { res = await fetch("/crew" + path, json === undefined ? { ...rest, headers: { ...rest.headers, ...NetieCompany.head() } } : { method: "POST", ...rest, headers: { "content-type": "application/json", ...NetieCompany.head() }, body: JSON.stringify(json) }); NetieCompany.seen(res, path, rest.method); }
    catch { setOffline(true); throw new Fail(OFFLINE, 0); }
    setOffline(false);
    if (!res.ok) {
      let why = "";
      try { const d = (await res.json()).detail; why = typeof d === "string" ? d : Array.isArray(d) ? d.map((x) => x.msg).filter(Boolean).join(". ") : [d?.message, ...rows(d?.reasons)].filter(Boolean).join(" "); } catch { /* no reason given */ }
      if (res.status === 409) throw new Fail(why || "Someone changed this first.", 409);
      throw new Fail(why || (res.status === 404 ? "That is not here any more, or this part is not switched on." : "That did not work (code " + res.status + "). Try again."), res.status);
    }
    const type = res.headers.get("content-type") || "";
    return res.status === 204 ? null : type.includes("json") ? res.json() : res;
  }
  const qs = (o) => { const s = new URLSearchParams(Object.entries(o).filter(([, v]) => v !== undefined && v !== null && v !== "")).toString(); return s ? "?" + s : ""; };
  /* A list may come as a plain array or inside an object. */
  const rows = (r, ...names) => Array.isArray(r) ? r : [...names, "items", "rows", "results"].map((n) => r?.[n]).find(Array.isArray) || [];
  /* The server gives at most 200 rows at a time, so a full list is read page by page. */
  async function list(kind, params = {}) {
    const out = []; let total = 0;
    do { const r = await api(`/company/${kind}${qs({ limit: 200, ...params, offset: out.length })}`), got = rows(r, kind); out.push(...got); total = got.length ? Number(r?.total) || 0 : 0; } while (!params.limit && out.length < total && out.length < 5000);
    return out;
  }

  /* ---- words ---- */
  const iso = (d = new Date()) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const day = (s) => { const m = /^(\d{4})-(\d\d)-(\d\d)/.exec(s || ""); return m ? new Date(+m[1], m[2] - 1, +m[3]) : null; };
  const plusDays = (n, from = new Date()) => { const d = new Date(from); d.setDate(d.getDate() + n); return iso(d); };
  const niceDay = (s, long) => { const d = day(s); return d ? d.toLocaleDateString("en-GB", { weekday: long ? "long" : undefined, day: "numeric", month: long ? "long" : "short", year: d.getFullYear() === new Date().getFullYear() ? undefined : "numeric" }) : ""; };
  const daysFrom = (s) => { const d = day(s); return d ? Math.round((d - day(iso())) / 864e5) : null; };
  function due(s) {
    const n = daysFrom(s); if (n === null) return { text: "", late: false };
    if (n < 0) return { text: n === -1 ? "1 day late" : `${-n} days late`, late: true };
    if (n === 0) return { text: "Today", late: false }; if (n === 1) return { text: "Tomorrow", late: false };
    return { text: n < 7 ? day(s).toLocaleDateString("en-GB", { weekday: "long" }) : niceDay(s), late: false };
  }
  /* A stamp from the server: a full time, a plain date or seconds. */
  const stamp = (v) => { if (typeof v === "number") return new Date(v < 1e12 ? v * 1000 : v); if (/^\d{4}-\d\d-\d\d$/.test(v || "")) return day(v); const d = new Date(v); return isNaN(d) ? null : d; };
  const at = (r) => stamp(r?.at ?? r?.ts ?? r?.when ?? r?.created_at ?? r?.time);
  const clock = (d) => d ? d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" }) : "";
  const some = (n, one, many = one + "s") => `${n.toLocaleString("en-GB")} ${n === 1 ? one : many}`;
  const sentence = (s) => { const t = String(s || "").replace(/[._]+/g, " ").trim(); return t.charAt(0).toUpperCase() + t.slice(1); };
  const isHelper = (who) => /^helper:/.test(who || "");
  const who = (w) => isHelper(w) ? w.slice(7) : w === "me" || w === "person" ? "You" : w || "";

  /* ---- money: exact, and never added across currencies ---- */
  const SIGN = { MYR: "RM", SGD: "S$", USD: "US$", EUR: "EUR", GBP: "GBP" };
  const SCALE = 10000n;
  function units(text) { const m = /^\s*(-?)(\d[\d,]*)(?:\.(\d{1,4}))?\s*$/.exec(String(text ?? "")); return m ? (m[1] ? -1n : 1n) * (BigInt(m[2].replace(/,/g, "")) * SCALE + BigInt((m[3] || "").padEnd(4, "0"))) : null; }
  function money(value, currency) {
    const u = typeof value === "bigint" ? value : units(value); if (u === null) return "";
    const a = u < 0n ? -u : u, cents = (a + 50n) / 100n, whole = (cents / 100n).toLocaleString("en-GB"), c = String(cents % 100n).padStart(2, "0");
    return `${u < 0n ? "-" : ""}${currency ? (SIGN[currency] || currency) + "\u00a0" : ""}${whole}${c === "00" ? "" : "." + c}`;
  }
  function totals(deals) {
    const by = new Map(); let blank = 0;
    for (const d of deals) { const u = units(d.amount); if (u === null) { blank++; continue; } const c = d.currency || ""; by.set(c, (by.get(c) || 0n) + u); }
    return { parts: [...by].sort((a, b) => a[0].localeCompare(b[0])).map(([c, u]) => money(u, c)), blank };
  }

  /* ---- what is what ---- */
  const STAGES = [["lead", "New"], ["talking", "Talking"], ["quoted", "Quoted"], ["won", "Won"], ["lost", "Lost"]];
  const STATUS = [["todo", "To do"], ["doing", "Doing"], ["waiting", "Waiting"], ["done", "Done"]];
  const RELATION = [["customer", "Customer"], ["prospect", "Not a customer yet"], ["past", "Past customer"]];
  const PRIORITY = [["0", "Normal"], ["1", "Soon"], ["2", "Important"], ["3", "Urgent"]];
  const word = (pairs, v) => (pairs.find(([k]) => k === String(v)) || [0, sentence(v)])[1];
  const shortId = (t) => t.short_id || t.ref || t.key || (/^[A-Z]+-\d+$/.test(String(t.id)) ? t.id : "");
  const title = (r) => r.title || r.name || r.subject || "No name";
  let known = null, knownAt = 0;
  async function accounts(fresh) { if (fresh || !known || Date.now() - knownAt > 30000) { known = await list("accounts"); knownAt = Date.now(); } return known; }
  const nameOf = (id) => (known || []).find((a) => String(a.id) === String(id))?.name || "";
  async function helpers() { try { return await api("/bots"); } catch { return []; } }

  /* What one change did, from the fields it touched. */
  const NAMES = { accounts: "customer", people: "person", deals: "deal", tasks: "task", projects: "project", notes: "note" };
  const FIELDS = { next_on: "next date", next_step: "next step", due_on: "due date", account_id: "customer", blocked_by: "what it waits for", owner: "who does it", about: "notes", detail: "notes", status: "place", text: "text" };
  function changeText(x) {
    const thing = NAMES[x.kind] || "record", name = x.title ? ` "${x.title}"` : "";
    if (x.action === "create" || x.action === "import") return `New ${thing}${name}`;
    if (x.action === "delete") return `Deleted ${thing}${name}`;
    const c = x.changes || [], move = c.find((y) => y.field === "stage" || y.field === "status"), pairs = x.kind === "deals" ? STAGES : x.kind === "tasks" ? STATUS : RELATION;
    if (x.action === "undo") return `Undid a change to ${thing}${name}`;
    if (move && move.after) return `Moved ${thing}${name} to ${word(pairs, move.after)}`;
    return `Changed ${thing}${name}${c.length ? ": " + c.slice(0, 3).map((y) => FIELDS[y.field] || y.field.replace(/_/g, " ")).join(", ") : ""}`;
  }

  /* ---- changing things, with undo ---- */
  let saidTimer;
  function said(text, action) {
    const box = $("said"); box.replaceChildren(h("span", {}, text));
    if (action) box.append(h("button", { type: "button", onclick: async () => { box.hidden = true; await act(action.run); } }, action.text));
    box.hidden = false; clearTimeout(saidTimer); saidTimer = setTimeout(() => { box.hidden = true; }, action ? 10000 : 5000);
  }
  async function undo(change) { await api(`/company/history/${encodeURIComponent(change)}/undo`, { json: {} }); known = null; said("Put back as it was"); await refresh(); }
  async function changeId(kind, res, id) {
    if (res?.undo_history_id) return res.undo_history_id;
    try { const r = rows(await api("/company/history" + qs({ kind, record_id: id, limit: 1 })))[0]; return r?.can_undo ? r.id : null; } catch { return null; }
  }
  /* done: the words to show after. The record's own version goes with a change, so a stale one is refused. */
  async function save(kind, rec, fields, done) {
    const path = `/company/${kind}` + (rec ? "/" + encodeURIComponent(rec.id) : "");
    const gone = fields === null, body = gone ? undefined : rec && rec.version !== undefined ? { ...fields, version: rec.version } : fields;
    const res = await api(path + (gone ? qs({ version: rec.version }) : ""), gone ? { method: "DELETE" } : { method: rec ? "PATCH" : "POST", json: body });
    if (kind === "accounts") known = null;
    const change = await changeId(kind, res, rec ? rec.id : res?.id);
    said(done, change !== null && change !== undefined ? { text: "Undo", run: () => undo(change) } : null);
    return res;
  }
  /* Runs an action from a button. A stale edit says so and shows the latest. */
  async function act(fn) {
    try { return await fn(); }
    catch (e) {
      if (e.status === 409) { said("Not saved. " + e.message + " This is the latest."); await refresh(); }
      else said(e.status === 0 ? "Not saved. " + e.message : e.message);
      return undefined;
    }
  }

  /* ---- forms ---- */
  let formN = 0;
  function field(f, value) {
    const id = "f" + ++formN; let input;
    const v = value ?? f.value ?? "";
    if (f.options) {
      input = h("select", { id, name: f.name, required: f.required }, f.options.map(([k, t]) => h("option", { value: k, selected: String(k) === String(v) }, t)));
      if (v !== "" && !f.options.some(([k]) => String(k) === String(v))) input.append(h("option", { value: v, selected: true }, who(String(v))));
    } else input = h(f.type === "area" ? "textarea" : "input", { id, name: f.name, type: f.type === "area" ? null : f.type || "text", required: f.required, maxlength: f.max || (f.type === "date" ? null : 300), inputmode: f.mode, placeholder: f.placeholder, value: v });
    return h("div", { class: "field" + (f.half ? " field--half" : "") }, h("label", { for: id }, f.label), f.hint && h("small", { class: "mute" }, f.hint), input);
  }
  /* spec: {title, intro, fields, values, ok, submit, remove} ; submit gets only what the person changed when editing. */
  function form(spec) {
    const box = $("coBox"), err = h("p", { class: "err", role: "alert" }), okBtn = h("button", { class: "btn btn--main", type: "submit" }, spec.ok || "Save");
    const read = () => Object.fromEntries(spec.fields.map((f) => [f.name, String(el.elements[f.name].value).trim()]));
    const fail = (e) => { if (e.status === 409) err.replaceChildren("Someone changed this while you had it open, so nothing of yours was saved. Copy anything you want to keep, then ", h("button", { type: "button", class: "plain", onclick: () => { box.close(); refresh(); } }, "show the latest"), "."); else err.textContent = (e.status === 0 ? "Not saved. " : "") + e.message; };
    const el = h("form", { method: "dialog", onsubmit: async (e) => {
      e.preventDefault(); okBtn.disabled = true; err.textContent = "";
      try { const now = read(), changed = spec.values ? Object.fromEntries(Object.entries(now).filter(([k, v]) => v !== first[k])) : now; const stay = await spec.submit(changed, now); if (stay !== false) { box.close(); await refresh(); } } catch (x) { fail(x); } finally { okBtn.disabled = false; }
    } }, h("h2", {}, spec.title), spec.intro && h("p", { class: "mute" }, spec.intro), h("div", { class: "fields" }, spec.fields.map((f) => field(f, spec.values?.[f.name]))), err,
      h("div", { class: "box__do" }, spec.remove && btn(spec.remove.text || "Delete", async () => { try { await spec.remove.run(); box.close(); await (spec.remove.after || refresh)(); } catch (x) { fail(x); } }, { class: "btn--bad far" }), btn("Cancel", () => box.close()), okBtn));
    const first = read(); box.replaceChildren(el); box.showModal(); const start = el.querySelector("input,textarea,select"); start?.focus(); if (start?.select && !spec.values) start.select();
    return el;
  }
  const orNull = (o) => Object.fromEntries(Object.entries(o).map(([k, v]) => [k, v === "" ? null : v]));

  /* ---- the forms more than one page opens ---- */
  async function ownerOptions(more) {
    const people = [...new Set(more.filter((x) => x && !isHelper(x) && x !== "me"))].sort();
    return [["", "Nobody yet"], ["me", "You"], ...people.map((p) => [p, p]), ...(await helpers()).map((b) => ["helper:" + b.name, b.name + " (helper)"])];
  }
  const accountOptions = async () => [["", "No customer"], ...(await accounts()).map((a) => [a.id, a.name])];
  async function taskForm(task, preset = {}) {
    const [who_, acc] = await Promise.all([ownerOptions([task?.owner, ...(lastOwners || [])]), accountOptions()]);
    return form({
      title: task ? `${shortId(task)} ${title(task)}` : "New task", ok: task ? "Save" : "Add task", values: task ? { ...task, priority: String(task.priority ?? 0), blocked_by: [].concat(task.blocked_by || []).join(", ") } : null,
      fields: [{ name: "title", label: "What needs doing", required: true, value: preset.title }, { name: "status", label: "Where it is", options: STATUS, value: preset.status || "todo", half: true }, { name: "priority", label: "How pressing", options: PRIORITY, value: preset.priority || "0", half: true },
        { name: "due_on", label: "Due", type: "date", value: preset.due_on, half: true }, { name: "owner", label: "Who does it", options: who_, value: preset.owner ?? "me", half: true }, { name: "account_id", label: "Customer", options: acc, value: preset.account_id },
        { name: "blocked_by", label: "Waiting for another task", hint: "Its short number, such as T-12", max: 80 }, { name: "detail", label: "Notes", type: "area", max: 4000 }],
      submit: async (f) => { const v = orNull(f); if ("priority" in v) v.priority = Number(v.priority); if ("blocked_by" in v) v.blocked_by = v.blocked_by ? v.blocked_by.split(/[,\s]+/).filter(Boolean) : []; if (task && !Object.keys(v).length) return; if (!task) { if (!v.blocked_by.length) delete v.blocked_by; for (const k of Object.keys(v)) if (v[k] === null) delete v[k]; if (preset.source) v.source = preset.source; } await save("tasks", task, v, task ? "Task saved" : "Task added"); },
      remove: task && { run: () => save("tasks", task, null, "Task deleted") },
    });
  }
  const CURRENCIES = ["MYR", "SGD", "USD", "EUR", "GBP", "IDR", "THB", "CNY", "HKD", "AUD", "JPY"].map((c) => [c, SIGN[c] && SIGN[c] !== c ? `${SIGN[c]} (${c})` : c]);
  let lastCurrency = "MYR", lastOwners = [];
  async function dealForm(deal, preset = {}) {
    const [who_, acc] = await Promise.all([ownerOptions([deal?.owner, ...lastOwners]), accountOptions()]);
    return form({
      title: deal ? title(deal) : "New deal", ok: deal ? "Save" : "Add deal", values: deal ? { ...deal, title: title(deal) } : null,
      fields: [{ name: "title", label: "What it is", required: true, placeholder: "50 office chairs" }, { name: "account_id", label: "Customer", options: acc, value: preset.account_id }, { name: "amount", label: "Worth", mode: "decimal", half: true, max: 20 }, { name: "currency", label: "Currency", options: CURRENCIES, value: lastCurrency, half: true },
        { name: "next_step", label: "Next step", placeholder: "Call to agree the date" }, { name: "next_on", label: "When", type: "date", half: true }, { name: "stage", label: "Stage", options: STAGES, value: preset.stage || "lead", half: true }, { name: "owner", label: "Who looks after it", options: who_, value: "me" }, { name: "about", label: "Notes", type: "area", max: 4000 }],
      submit: async (f, now) => { if (f.amount && !f.currency) f.currency = now.currency; if (f.amount) { if (units(f.amount) === null) throw new Fail("Write the amount in digits, such as 1250.50", 422); f.amount = f.amount.replace(/,/g, ""); } if (f.currency) lastCurrency = f.currency; const v = orNull(f); if (deal && !Object.keys(v).length) return; if (!deal) for (const k of Object.keys(v)) if (v[k] === null) delete v[k]; await save("deals", deal, v, deal ? "Deal saved" : "Deal added"); },
      remove: deal && { run: () => save("deals", deal, null, "Deal deleted") },
    });
  }
  function accountForm(acc) {
    return form({
      title: acc ? "Edit " + acc.name : "New customer", ok: acc ? "Save" : "Add customer", values: acc || null,
      fields: [{ name: "name", label: "Name", required: true, max: 200 }, { name: "phone", label: "Phone", type: "tel", half: true }, { name: "email", label: "Email", type: "email", half: true }, { name: "status", label: "Relationship", options: RELATION, value: "customer", half: true }, { name: "website", label: "Website", half: true }, { name: "address", label: "Address", type: "area", max: 500 }, { name: "about", label: "Notes", type: "area", max: 4000 }],
      submit: async (f) => { const v = orNull(f); if (acc && !Object.keys(v).length) return; if (!acc) for (const k of Object.keys(v)) if (v[k] === null) delete v[k]; const r = await save("accounts", acc, v, acc ? "Customer saved" : "Customer added"); if (!acc && r?.id !== undefined) go("customers/" + encodeURIComponent(r.id)); },
      remove: acc && { run: () => save("accounts", acc, null, "Customer deleted"), after: () => go("customers") },
    });
  }

  /* ---- shared pieces ---- */
  const empty = (head, text, ...actions) => h("div", { class: "blank" }, h("h2", {}, head), text && h("p", { class: "mute" }, text), actions.length > 0 && h("div", { class: "acts" }, actions));
  const head = (text, lead, ...actions) => h("header", { class: "head" }, h("div", {}, h("h1", {}, text), lead && h("p", { class: "lead" }, lead)), actions.length > 0 && h("div", { class: "acts" }, actions));
  /* The day book: when or which in the margin, what beside the rule. */
  const book = (label, entries) => h("ol", { class: "book", "aria-label": label }, entries);
  const entry = (margin, main, side, cls = "") => h("li", { class: "entry " + cls }, h("div", { class: "entry__m" }, margin), h("div", { class: "entry__b" }, main), side && h("div", { class: "entry__s" }, side));
  const section = (text, note, ...kids) => h("section", { class: "part" }, h("h2", {}, text), note && h("p", { class: "mute part__note" }, note), kids);
  function table(columns, data, show = (c, v) => String(v ?? ""), isNum = () => false) {
    return h("div", { class: "scroll", tabindex: "0", role: "region", "aria-label": "Table" }, h("table", {}, h("thead", {}, h("tr", {}, columns.map((c) => h("th", { class: isNum(c) ? "num" : null }, sentence(c))))), h("tbody", {}, data.map((r) => h("tr", {}, columns.map((c, i) => h("td", { class: isNum(c) ? "num" : null }, show(c, Array.isArray(r) ? r[i] : r[c]))))))));
  }
  const tabs = (label, items, now) => h("div", { class: "switch", role: "group", "aria-label": label }, items.map(([k, t, href]) => h("a", { href, "aria-current": k === now ? "true" : null }, t)));

  /* A board: drag a card, or use its Move box, or Shift with an arrow key. */
  function board({ label, cols, items, col, top, card, move }) {
    let at = new URLSearchParams(location.hash.split("?")[1] || "").get("col"); if (!cols.some(([k]) => k === at)) at = (cols.find(([k]) => items.some((i) => col(i) === k)) || cols[0])[0];
    const root = h("div", { class: "board", "aria-label": label, role: "group" });
    const choose = (k) => { root.dataset.col = k; root.querySelectorAll(".board__pick button").forEach((b) => b.setAttribute("aria-pressed", String(b.value === k))); root.querySelectorAll(".lane").forEach((l) => l.classList.toggle("is-on", l.dataset.lane === k)); };
    const shift = (item, by) => { const i = cols.findIndex(([k]) => k === col(item)) + by; if (cols[i]) move(item, cols[i][0]); };
    root.append(h("div", { class: "board__pick" }, cols.map(([k, t]) => h("button", { type: "button", value: k, onclick: () => { choose(k); setQuery({ col: k }); } }, t, " ", h("b", {}, items.filter((i) => col(i) === k).length)))),
      h("div", { class: "board__lanes", style: `--lanes:${cols.length}` }, cols.map(([k, t]) => {
        const mine = items.filter((i) => col(i) === k), cap = 30;
        const lane = h("section", { class: "lane", "data-lane": k, "aria-label": t, ondragover: (e) => { e.preventDefault(); lane.classList.add("is-over"); }, ondragleave: (e) => { if (!lane.contains(e.relatedTarget)) lane.classList.remove("is-over"); }, ondrop: (e) => { e.preventDefault(); e.stopPropagation(); lane.classList.remove("is-over"); const it = items.find((i) => String(i.id) === e.dataTransfer.getData("text/plain")); if (it && col(it) !== k) move(it, k); } },
          h("header", { class: "lane__top" }, h("h2", {}, t, " ", h("span", { class: "mute" }, mine.length)), top && top(k, mine)),
          mine.slice(0, cap).map((it) => { const c = card(it); c.classList.add("card"); c.draggable = true; c.addEventListener("dragstart", (e) => { e.dataTransfer.setData("text/plain", String(it.id)); e.dataTransfer.effectAllowed = "move"; c.classList.add("is-held"); }); c.addEventListener("dragend", () => c.classList.remove("is-held"));
            c.addEventListener("keydown", (e) => { if (e.shiftKey && (e.key === "ArrowLeft" || e.key === "ArrowRight") && e.target.tagName !== "SELECT") { e.preventDefault(); shift(it, e.key === "ArrowLeft" ? -1 : 1); } });
            c.append(h("label", { class: "card__move" }, h("span", {}, "Move to"), h("select", { "data-k": "mv" + it.id, onchange: (e) => move(it, e.target.value) }, cols.map(([v, n]) => h("option", { value: v, selected: v === k }, n))))); return c; }),
          mine.length > cap && h("p", { class: "mute" }, `${mine.length - cap} more. Use search to find them.`), !mine.length && h("p", { class: "lane__none" }, "Nothing here"));
        return lane;
      })));
    choose(at); return root;
  }

  /* ---- getting around: #/page/id?filters ---- */
  function route() {
    const [path, q] = location.hash.replace(/^#\/?/, "").split("?"), [page, ...rest] = path.split("/");
    if (path && page !== "helpers" && !pages[page]) return { page: "helpers", id: page, q: new URLSearchParams() };   /* an older #<chat id> */
    return { page: page || "today", id: rest.length ? decodeURIComponent(rest.join("/")) : "", q: new URLSearchParams(q || "") };
  }
  const go = (to) => { const next = "#/" + to; if (location.hash === next) return refresh(); location.hash = next; };
  function setQuery(change) {
    const r = route(); for (const [k, v] of Object.entries(change)) if (v === "" || v === null || v === undefined) r.q.delete(k); else r.q.set(k, v);
    const q = r.q.toString(); history.replaceState(null, "", `#/${r.page}${r.id ? "/" + encodeURIComponent(r.id) : ""}${q ? "?" + q : ""}`);
  }
  const setFilter = (change) => { setQuery(change); return refresh(); };
  let turn = 0, shown = "";
  async function show(fresh) {
    const r = route(), me = ++turn, box = $("page"), here = r.page + "/" + r.id;
    document.body.dataset.page = r.page; document.body.classList.remove("more-open"); $("railMore").setAttribute("aria-expanded", "false");
    document.querySelectorAll("#rail a").forEach((a) => a.dataset.page === (pages[r.page]?.under || r.page) ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
    const isHelpers = r.page === "helpers"; box.hidden = isHelpers;
    if (isHelpers) { shown = here; document.title = "Helpers - Netie Crew"; window.showHelpers?.(); return; }
    document.title = pages[r.page].title + " - Netie Crew";
    const same = here === shown, wait = same ? 0 : setTimeout(() => { if (me === turn) box.replaceChildren(h("p", { class: "loading", role: "status" }, "Loading")); }, 180);
    const inner = h("div", { class: "page__in page--" + r.page }), top = box.scrollTop;
    if (same) box.classList.add("is-stale");
    try { await pages[r.page].render(inner, r, fresh); }
    catch (e) {
      if (me !== turn) return;
      if (same && e.status === 0 && box.childElementCount) { clearTimeout(wait); box.classList.remove("is-stale"); return; }   /* keep what is on screen; the bar says offline */
      if (!e.status && e.status !== 0) console.error(e);
      inner.replaceChildren(empty(e.status === 0 ? "No connection" : e.status === 404 ? "Nothing at this address" : "This page could not be loaded", e.message, btn("Try again", () => show(), { class: "btn--main" }), e.status === 404 && r.id ? link("Back to " + pages[r.page].title, "#/" + r.page, "btn") : null));
    }
    clearTimeout(wait); if (me !== turn) return;
    /* Keep the place: the same control stays focused, with anything typed while this loaded. */
    const was = same && box.contains(document.activeElement) ? document.activeElement : null, twin = was?.dataset.k && inner.querySelector(`[data-k="${CSS.escape(was.dataset.k)}"]`);
    if (twin && /^(INPUT|TEXTAREA)$/.test(twin.tagName) && twin.dataset.k !== "quick") twin.value = was.value;
    box.classList.remove("is-stale"); box.replaceChildren(inner); if (same) { box.scrollTop = top; if (twin) { twin.focus({ preventScroll: true }); if (twin.type === "search") { const n = twin.value.length; twin.setSelectionRange(n, n); } } } else { box.scrollTop = 0; if (shown) box.focus({ preventScroll: true }); }
    shown = here;
  }
  const refresh = () => { count(); return show(true); };
  const page = (name, def) => { pages[name] = def; };
  function drawOffline() {
    let bar = $("coOffline"); if (!offline) return bar?.remove();
    if (!bar) { bar = h("div", { id: "coOffline", class: "co-offline", role: "status" }, h("span", {}, "No connection. What you see may be old, and changes will not be saved."), btn("Try again", () => retry())); document.body.append(bar); }
  }
  async function retry() { try { await api("/bots/status"); await refresh(); } catch { /* the bar stays */ } }
  setInterval(() => { if (offline && !document.hidden) retry(); }, 10000);
  addEventListener("online", retry); addEventListener("offline", () => setOffline(true));

  /* The numbers are worked out one by one on the server. This line follows that and calls back once at the end. */
  const buildText = (b) => b.total ? `${b.done || 0} of ${b.total} done` : "Starting";
  function buildLine(first, done) {
    const el = h("p", { class: "live", role: "status" }, "Working out your numbers. ", buildText(first));
    const look = async () => { if (!el.isConnected) return; try { const b = (await api("/company/numbers")).building || {}; if (!b.running) return done(); el.textContent = "Working out your numbers. " + buildText(b); } catch { /* the bar says offline; look again */ } setTimeout(look, 3000); };
    setTimeout(look, 3000); return el;
  }

  /* ---- first message to a helper, from any page ---- */
  async function askHelper(text) {
    if (!S.bots.length) { go("helpers"); botForm(); said("Add a helper first, then ask your question."); return; }
    const id = S.cur || S.bots[0].id; location.hash = "#/helpers/" + encodeURIComponent(id);
    setTimeout(() => { $("text").value = text; grow(); $("text").focus(); }, 60);
  }

  /* ---- keys ---- */
  const typing = (t) => t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName));
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "k") { e.preventDefault(); Co.find(); return; }
    if (e.key === "Escape" && document.body.classList.contains("more-open")) more(false);
    if (e.ctrlKey || e.metaKey || e.altKey || typing(e.target) || document.querySelector("dialog[open]") || document.body.classList.contains("no-company")) return;
    const r = route(); if (pages[r.page]?.keys?.(e)) { e.preventDefault(); return; }
    if (e.key.toLowerCase() === "n" && r.page !== "helpers" && r.page !== "setup") { e.preventDefault(); act(() => taskForm(null)); }
  });
  function more(open) { document.body.classList.toggle("more-open", open); $("railMore").setAttribute("aria-expanded", String(open)); }
  async function count() { try { const n = (await today()).length; $("railToday").textContent = n > 99 ? "99+" : n; $("railToday").hidden = !n; $("railToday").setAttribute("aria-label", n + " need you"); } catch { /* the page itself says what is wrong */ } }
  let today = async () => [];

  async function start() {
    document.body.dataset.page = route().page;
    $("railMore").onclick = () => more(!document.body.classList.contains("more-open"));
    $("railFind").onclick = () => Co.find();
    if (/Mac|iPhone|iPad/.test(navigator.platform)) $("findKey").textContent = "Cmd K";
    addEventListener("hashchange", () => show());
    /* A server without the company parts shows the helpers screen just as before. */
    try { await api("/company/today"); } catch (e) { if (e.status === 404) { document.body.classList.add("no-company"); $("sideName").textContent = "Netie Crew"; document.body.dataset.page = "helpers"; window.showHelpers?.(); return; } }
    if (!location.hash) history.replaceState(null, "", "#/today");
    await show(); count(); setInterval(() => { if (!document.hidden) count(); }, 60000);
  }
  /* Waits for a pause in typing. */
  const later = (fn, ms = 250) => { let t; return (e) => { clearTimeout(t); const v = e.target.value.trim(); t = setTimeout(() => fn(v), ms); }; };
  return { h, add, svg, btn, link, api, later, qs, rows, list, iso, day, plusDays, niceDay, daysFrom, due, stamp, at, clock, some, sentence, isHelper, who, units, money, totals, STAGES, STATUS, PRIORITY, RELATION, SIGN, word, shortId, title, accounts, nameOf, helpers, said, save, act, undo, form, orNull, changeText, ownerOptions, taskForm, dealForm, accountForm, empty, head, book, entry, section, table, tabs, board, route, go, setQuery, setFilter, refresh, page, pages, askHelper, buildLine, more, start, count, Fail,
    set today(fn) { today = fn; }, set owners(v) { lastOwners = v; }, find: () => {} };
})();
addEventListener("DOMContentLoaded", () => Co.start());

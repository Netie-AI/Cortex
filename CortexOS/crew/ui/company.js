"use strict";
/* Company pages: what every page shares. Text from the server only ever goes in as a text node
   (see h), never as markup. Each page lives in its own co-<name>.js and registers itself here. */
const Co = (() => {
  const $ = (id) => document.getElementById(id);
  const pages = Object.create(null);   /* no name is a page before somebody says so: a plain object has a "constructor" */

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
  class Fail extends Error { constructor(text, status, why = "") { super(text); this.status = status; this.why = why; } }   /* why: the server's one word for it, when a page says it in its own way */
  const OFFLINE = "Netie did not answer. Check that it is running and that you are connected, then try again.";
  let offline = false; const QUIET = /^\/links\/|\/(save|left|now|seen|used)$/;
  function setOffline(now) { if (offline === now) return; offline = now; document.body.classList.toggle("is-offline", now); drawOffline(); }
  /* An answer knows where it was asked. What comes of it, a page or a dialog, opens only there: who has gone on to another page meanwhile is told
     that it is ready, and opens it with a press. asking is the place whose answer is at work now: from the answer to the end of what follows from it
     without waiting for anything else, so a press, a timer or another answer never takes it for its own. What a person presses is never late. */
  let asking = null, turns = 0; const place = () => { const r = route(); return r.page + "/" + r.id; }, late = () => !window.event && asking !== null && asking !== place();
  const modal = window.HTMLDialogElement?.prototype.showModal;
  if (modal) HTMLDialogElement.prototype.showModal = function () {
    if (!late()) return modal.call(this); const name = this.getAttribute("aria-label") || this.querySelector("h2")?.textContent, had = this.firstElementChild;
    said(name ? `Ready: ${name}` : "That is ready", { text: "Open", run: () => { if (this.firstElementChild === had && !this.open) modal.call(this); } });
  };
  async function carry(run) {
    const at = (window.event ? null : asking) ?? place();
    try { return await run(); } finally { asking = at; const me = ++turns; let n = 200; const on = () => { if (me === turns) { if (n--) queueMicrotask(on); else asking = null; } }; on(); }
  }
  const api = (path, opt) => carry(() => ask(path, opt));
  /* A page that is drawn again between the press and the letting go takes the button away from under the finger, and the press with it. So it waits for the
     letting go. A finger says a moment later that it was a press. No page waits longer than a second and a half. */
  let press = 0, held = []; const free = () => { press = 0; for (const f of held.splice(0)) f(); }, down = () => { press = Date.now(); }, up = (ms) => { const at = press; if (at) setTimeout(() => { if (press === at) free(); }, ms); };
  const letGo = () => { if (press && Date.now() - press > 1500) press = 0; return !press ? Promise.resolve() : new Promise((ok) => { held.push(ok); setTimeout(() => { if (Date.now() - press > 1400) free(); ok(); }, 1500); }); }, on_ = (what, fn) => addEventListener(what, fn, { capture: true, passive: true });
  on_("pointerdown", down); on_("pointerup", (e) => up(e.pointerType === "mouse" ? 0 : 90)); on_("pointercancel", () => up(0)); on_("click", () => up(0));
  on_("keydown", (e) => { if (e.key === " " && !e.repeat && e.target.closest?.("button, summary, [role=button]")) down(); }); on_("keyup", (e) => { if (e.key === " ") up(0); });
  async function ask(path, opt = {}) {
    let res; const { json, ...rest } = opt;
    try { res = await fetch("/crew" + path, json === undefined ? { ...rest, headers: { ...rest.headers, ...NetieCompany.head() } } : { method: "POST", ...rest, headers: { ...rest.headers, "content-type": "application/json", ...NetieCompany.head() }, body: JSON.stringify(json) }); NetieCompany.seen(res, path, rest.method); }
    catch { setOffline(true); throw new Fail(OFFLINE, 0); }
    setOffline(false);
    if (!res.ok) {
      let why = "";
      try { const d = (await res.json()).detail; why = typeof d === "string" ? d : Array.isArray(d) ? d.map((x) => x.msg).filter(Boolean).join(". ") : [d?.message, ...rows(d?.reasons).filter((r) => !String(d?.message || "").includes(r))].filter(Boolean).join(" "); } catch { /* no reason given */ }
      if (res.status === 409) throw new Fail(why || "Someone changed this first.", 409);
      throw new Fail(why || (res.status === 404 ? "That is not here any more, or this part is not switched on." : "That did not work (code " + res.status + "). Try again."), res.status, res.headers.get("x-crew-why") || "");
    }
    const type = res.headers.get("content-type") || "";
    if (rest.method && rest.method !== "GET" || json !== undefined) if (!QUIET.test(path)) Co.links?.stale();   /* something may have changed: names and states that are on screen are asked again */
    return res.status === 204 ? null : type.includes("json") ? res.json() : res;
  }
  /* What is closed for this person, or not in this copy, has nothing to show. Any other fault is one: it is said where the part would stand. */
  const ifOpen = (path, none) => api(path).catch((e) => { if (e.status === 403 || e.status === 404) return none; throw e; });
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
  /* Also for the name of a column, which is one word with what is short in small letters: price_rm is Price RM. */
  const SHORT = /\b(rm|url|id|sku|gst|sst|vat|usd|sgd|myr|eur|gbp|cny|eta)\b/g, sentence = (s) => { const one = !/\s/.test(String(s || "").trim()), t = String(s || "").replace(/[._]+/g, " ").trim(), said = one ? t.replace(SHORT, (w) => w.toUpperCase()) : t; return said.charAt(0).toUpperCase() + said.slice(1); };
  const isHelper = (who) => /^helper:/.test(who || "");
  /* "person" is whoever worked here before sign-in was on. Alone that is you; to a colleague it would be somebody else. */
  const who = (w) => isHelper(w) ? w.slice(7) : w === "me" || (w === "person" && !Co.several) ? "You" : w === "person" ? "Somebody before sign-in" : w || "";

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
  const FIELDS = { next_on: "next date", next_step: "next step", due_on: "due date", account_id: "customer", blocked_by: "blocked by", owner: "who does it", about: "notes", detail: "notes", status: "place", text: "text" };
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
  let lastUndo = null;   /* Ctrl Z takes back what the last toast offered to take back */
  addEventListener("keydown", (e) => { if (e.defaultPrevented || !(e.ctrlKey || e.metaKey) || e.shiftKey || e.key.toLowerCase() !== "z" || !lastUndo || e.target.closest?.("input, textarea, [contenteditable]") || document.querySelector("dialog[open]")) return; e.preventDefault(); const run = lastUndo; lastUndo = null; $("said").hidden = true; act(run); });
  function said(text, action) {
    const box = $("said"); box.hidden = true; void box.offsetWidth; box.replaceChildren(h("span", {}, text));
    if (action) box.append(h("button", { type: "button", onclick: async () => { box.hidden = true; await act(action.run); } }, action.text));
    lastUndo = action?.text === "Undo" ? action.run : null;
    box.hidden = false; clearTimeout(saidTimer); saidTimer = setTimeout(() => { box.hidden = true; }, action ? 10000 : 5000);
  }
  async function undo(change) { await api(`/company/history/${encodeURIComponent(change)}/undo`, { json: {} }); known = null; said("Put back as it was"); await refresh(); }
  async function changeId(kind, res, id) {
    if (res?.undo_history_id) return res.undo_history_id;
    try { const r = rows(await api("/company/history" + qs({ kind, record_id: id, limit: 1 })))[0]; return r?.can_undo ? r.id : null; } catch { return null; }
  }
  /* done: the words to show after. The record's own version goes with a change, so a stale one is refused. */
  async function write(kind, rec, fields) {
    const path = `/company/${kind}` + (rec ? "/" + encodeURIComponent(rec.id) : "");
    const gone = fields === null, body = gone ? undefined : rec && rec.version !== undefined ? { ...fields, version: rec.version } : fields;
    const res = await api(path + (gone ? qs({ version: rec.version }) : ""), gone ? { method: "DELETE" } : { method: rec ? "PATCH" : "POST", json: body });
    if (kind === "accounts") known = null;
    return [res, await changeId(kind, res, rec ? rec.id : res?.id)];
  }
  async function save(kind, rec, fields, done) {
    const [res, change] = await write(kind, rec, fields);
    said(done, change !== null && change !== undefined ? { text: "Undo", run: () => undo(change) } : null);
    return res;
  }
  /* Shows the change at once, then saves it. If it is refused the old row comes back and the reason is shown. */
  async function quick(kind, rec, fields, done) {
    const was = { ...rec }; Object.assign(rec, fields); redraw();
    try { await save(kind, was, fields, done); } catch (e) { Object.assign(rec, was); redraw(); if (!Look.calm()) document.querySelector(`#page [data-id="${CSS.escape(String(rec.id))}"]`)?.animate([{ transform: "translateX(-10px)" }, { transform: "translateX(8px)" }, { transform: "none" }], { duration: 240 }); throw e; }
    await refresh();
  }
  /* The same change to many rows, with one undo for all of them. fields null deletes. */
  async function saveAll(kind, recs, fields, done) {
    const back = [], left = []; if (fields) { const was = recs.map((r) => ({ ...r })); recs.forEach((r) => Object.assign(r, fields)); redraw(); recs = was; }
    for (const r of recs) { try { const c = (await write(kind, r, fields))[1]; if (c !== null && c !== undefined) back.push(c); } catch (e) { if (e.status === 0) { said("Not all were saved. " + e.message); await refresh(); return; } left.push(r); } }
    const n = recs.length - left.length, more = left.length ? ` ${left.length === 1 ? shortId(left[0]) + " was" : left.length + " were"} changed by someone else and left alone.` : "";
    said((n ? done(n) : "Nothing was changed") + (more ? "." + more : ""), back.length ? { text: "Undo", run: async () => { for (const c of back.reverse()) await api(`/company/history/${encodeURIComponent(c)}/undo`, { json: {} }); known = null; said("Put back as it was"); await refresh(); } } : null);
    await refresh();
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
    } else input = h(f.type === "area" ? "textarea" : "input", { id, name: f.name, type: f.type === "area" ? null : f.type || "text", "data-links": f.links, required: f.required, maxlength: f.max || (f.type === "date" ? null : 300), inputmode: f.mode, placeholder: f.placeholder, value: v });
    return h("div", { class: "field" + (f.half ? " field--half" : "") }, h("label", { for: id }, f.label), f.hint && h("small", { class: "mute" }, f.hint), input);
  }
  /* spec: {title, intro, fields, values, ok, submit, remove, once} ; submit gets only what the person changed when editing. once: somebody waits for the answer, so a form that was shut does not come back. */
  /* The steps of a task as a list to tick. They are kept as lines: "[x] done" and "[ ] still to do". */
  function stepsField(f, value) {
    const list = String(value || "").split("\n").filter((l) => l.trim()).map((l) => { const m = /^\[( |x)\] ?(.*)$/.exec(l); return m ? { done: m[1] === "x", text: m[2] } : { done: false, text: l.trim() }; });
    const kept = h("input", { type: "hidden", name: f.name }), ul = h("ul", { class: "dy-steps" }), add = h("input", { class: "input", maxlength: "200", placeholder: "Add a step, then press Enter", "aria-label": "Add a step", enterkeyhint: "done" });
    const keep = () => { kept.value = list.map((x) => `[${x.done ? "x" : " "}] ${x.text}`).join("\n"); };
    const draw = () => { keep(); ul.replaceChildren(...list.map((x, i) => h("li", {}, h("label", {}, h("input", { type: "checkbox", class: "check", checked: x.done, onchange: (e) => { x.done = e.target.checked; keep(); } }), h("span", {}, x.text)), h("button", { type: "button", class: "icon", "aria-label": "Take out: " + x.text, onclick: () => { list.splice(i, 1); draw(); } }, Look.icon("close"))))); };
    const take = () => { const v = add.value.replace(/\s+/g, " ").trim(); if (!v) return; list.push({ done: false, text: v }); add.value = ""; draw(); };
    add.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); take(); } }); add.addEventListener("blur", take);
    draw(); kept.value = value || ""; return h("div", { class: "field" }, h("span", {}, f.label), kept, ul, add);
  }
  function form(spec) {
    const box = $("coBox"), err = h("p", { class: "err", role: "alert" }), okBtn = h("button", { class: "btn btn--main", type: "submit" }, spec.ok || "Save"); let over = false, typed = false;
    const read = () => Object.fromEntries(spec.fields.map((f) => [f.name, String(el.elements[f.name].value).trim()]));
    const fail = (e) => { if (e.status === 409) err.replaceChildren("Someone changed this while you had it open, so nothing of yours was saved. Copy anything you want to keep, then ", h("button", { type: "button", class: "plain", onclick: () => { over = true; box.close(); refresh(); } }, "show the latest"), "."); else err.textContent = (e.status === 0 ? "Not saved. " : "") + e.message; };
    const el = h("form", { method: "dialog", onsubmit: async (e) => {
      e.preventDefault(); okBtn.disabled = true; err.textContent = ""; over = true;
      try { const now = read(), changed = spec.values ? Object.fromEntries(Object.entries(now).filter(([k, v]) => v !== first[k])) : now; const stay = await spec.submit(changed, now); if (stay !== false) { box.close(); await refresh(); } else if (box.open) over = false; } catch (x) { over = false; fail(x); } finally { okBtn.disabled = false; }
    }, oninput: () => { typed = true; } }, h("h2", {}, spec.title), spec.intro && h("p", { class: "mute" }, spec.intro), h("div", { class: "fields" }, spec.fields.filter((f) => !f.more).map((f) => field(f, spec.values?.[f.name]))), spec.fields.some((f) => f.more) && h("details", { class: "more-fields", open: !!spec.open }, h("summary", {}, "More"), h("div", { class: "fields" }, spec.fields.filter((f) => f.more).map((f) => f.type === "steps" ? stepsField(f, spec.values?.[f.name]) : field(f, spec.values?.[f.name])))), err,
      h("div", { class: "box__do" }, spec.remove && btn(spec.remove.text || "Delete", async () => { try { await spec.remove.run(); over = true; box.close(); await (spec.remove.after || refresh)(); } catch (x) { fail(x); } }, { class: "btn--bad far" }), btn("Cancel", () => box.close()), okBtn));
    /* Shut without being sent, with words in it: Esc, Cancel, or the way back on a phone. It is all still there for whoever did not mean it. */
    const shut = () => { if (!over && typed && !spec.once && box.firstElementChild === el && JSON.stringify(read()) !== JSON.stringify(first)) said("Not saved", { text: "Go on writing", run: () => { box.replaceChildren(el); show(); } }); }, show = () => { box.showModal(); box.addEventListener("close", shut, { once: true }); };
    const first = read(); box.replaceChildren(el); show(); const start = el.querySelector("input,textarea,select"); start?.focus({ preventScroll: true }); if (start?.select && !spec.values) start.select(); box.scrollTop = 0;
    return el;
  }
  const orNull = (o) => Object.fromEntries(Object.entries(o).map(([k, v]) => [k, v === "" ? null : v]));

  /* ---- the forms more than one page opens ---- */
  /* Each person once: you, everybody with an account, names already given work, helpers, and a name that is typed. */
  const OTHER = "__other", self = () => Co.access?.name || "me";
  async function ownerOptions(more) {
    const known = Co.access ? (await api("/signin/names").catch(() => null))?.names || [] : [], taken = new Set([self(), "me", ...(Co.access ? ["person"] : [])].map((x) => x.toLowerCase()));
    const people = [...known, ...more].filter((x) => x && !isHelper(x) && !taken.has(x.toLowerCase()) && taken.add(x.toLowerCase())).sort((a, b) => a.localeCompare(b));
    return [["", "Nobody yet"], [self(), "You"], ...people.map((p) => [p, p]), ...(await helpers()).map((b) => ["helper:" + b.name, b.name + " (helper)"]), [OTHER, "Somebody else, type a name"]];
  }
  /* The box for a typed name, there only while "Somebody else" is picked. */
  const ownerName = { name: "owner_name", label: "Their name", max: 120, hint: "For somebody without an account" };
  function otherName(el) {
    const pick = el.elements.owner, box = el.elements.owner_name, show = () => { const on = pick.value === OTHER; box.closest(".field").style.display = on ? "" : "none"; box.required = on; if (on) requestAnimationFrame(() => box.closest(".field").scrollIntoView({ block: "center" })); };
    pick.addEventListener("change", () => { show(); if (pick.value === OTHER) box.focus(); }); show();
  }
  const withName = (v, now) => { if ("owner_name" in v || v.owner === OTHER) { if (now.owner === OTHER) v.owner = now.owner_name; delete v.owner_name; } return v; };
  /* For a menu: a name, or the little box that asks for one. */
  const givenTo = (v, n, then) => v === OTHER ? form({ title: "Who does it", ok: "Give it to them", fields: [{ ...ownerName, name: "name", required: true }], submit: async (f, now) => { await then(now.name, now.name); } }) : then(v || null, n);
  const accountOptions = async () => [["", "No customer"], ...(await accounts()).map((a) => [a.id, a.name])];
  /* A new task asks for its name and its day. Everything else is one press away, under More. */
  async function taskForm(task, preset = {}) {
    const [who_, acc] = await Promise.all([ownerOptions([task?.owner, ...(lastOwners || [])]), accountOptions()]);
    let when = null;
    const el = form({
      title: task ? `${shortId(task)} ${title(task)}` : "New task", ok: task ? "Save" : "Add task", values: task ? { ...task, priority: String(task.priority ?? 0), blocked_by: [].concat(task.blocked_by || []).join(", ") } : null,
      fields: [{ name: "title", label: "What needs doing", required: true, value: preset.title }, { name: "due_on", label: "Day", type: "date", value: preset.due_on },
        { name: "due_time", label: "Remind me at", type: "time", value: preset.due_time, half: true, more: true }, { name: "status", label: "Where it is", options: STATUS, value: preset.status || "todo", half: true, more: true }, { name: "priority", label: "How pressing", options: PRIORITY, value: preset.priority || "0", half: true, more: true },
        { name: "owner", label: "Who does it", options: who_, value: [undefined, null, "me"].includes(preset.owner) ? self() : preset.owner, half: true, more: true }, { ...ownerName, more: true }, ...(Co.edition === "personal" ? [] : [{ name: "account_id", label: "Customer", options: acc, value: preset.account_id, more: true }]),
        { name: "steps", label: "Steps", type: "steps", more: true }, { name: "blocked_by", label: "Waiting for another task", hint: "Its short number, such as T-12", max: 80, more: true }, { name: "detail", label: "Notes", type: "area", max: 4000, links: true, more: true }],
      open: !!task,
      submit: async (f) => {
        const v = withName(orNull(f), Object.fromEntries(new FormData(el))); if (when) { const r = when.read(); if (r.due_on && !el.elements.due_on.value) { v.title = r.title; v.due_on = r.due_on; if (r.due_time) v.due_time = r.due_time; } }
        if (v.due_time && !v.due_on && !task) v.due_on = iso();
        if ("priority" in v) v.priority = Number(v.priority); if ("blocked_by" in v) v.blocked_by = v.blocked_by ? v.blocked_by.split(/[,\s]+/).filter(Boolean) : []; if (task && !Object.keys(v).length) return;
        if (!task) { if (!v.blocked_by?.length) delete v.blocked_by; for (const k of Object.keys(v)) if (v[k] === null) delete v[k]; if (preset.source) v.source = preset.source; }
        Co.askToTell?.(v); await save("tasks", task, v, task ? "Task saved" : "Task added");
      },
      remove: task && { run: () => save("tasks", task, null, "Task deleted") },
    });
    otherName(el);
    if (!task && Co.dated) { when = Co.dated(el.elements.title); el.elements.title.closest(".field").append(when.chip); when.draw(); }
    if (preset.found?.length) el.elements.title.closest(".field").append(h("div", { class: "found", role: "group", "aria-label": "Found in the file" }, preset.found.map((x) => h("button", { type: "button", class: "found-chip", onclick: (e) => { x.put(el.elements); e.currentTarget.remove(); } }, x.label))));
    return el;
  }
  const CURRENCIES = ["MYR", "SGD", "USD", "EUR", "GBP", "IDR", "THB", "CNY", "HKD", "AUD", "JPY"].map((c) => [c, SIGN[c] && SIGN[c] !== c ? `${SIGN[c]} (${c})` : c]);
  let lastCurrency = "MYR", lastOwners = [];
  async function dealForm(deal, preset = {}) {
    const [who_, acc] = await Promise.all([ownerOptions([deal?.owner, ...lastOwners]), accountOptions()]);
    const el = form({
      title: deal ? title(deal) : "New deal", ok: deal ? "Save" : "Add deal", values: deal ? { ...deal, title: title(deal) } : null,
      fields: [{ name: "title", label: "What it is", required: true, placeholder: "50 office chairs", value: preset.title }, { name: "account_id", label: "Customer", options: acc, value: preset.account_id }, { name: "amount", label: "Worth", mode: "decimal", half: true, max: 20 }, { name: "currency", label: "Currency", options: CURRENCIES, value: lastCurrency, half: true },
        { name: "next_step", label: "Next step", placeholder: "Call to agree the date" }, { name: "next_on", label: "When", type: "date", half: true }, { name: "stage", label: "Stage", options: STAGES, value: preset.stage || "lead", half: true }, { name: "owner", label: "Who looks after it", options: who_, value: self() }, ownerName, { name: "about", label: "Notes", type: "area", max: 4000, links: true }],
      submit: async (f, now) => { if (f.amount && !f.currency) f.currency = now.currency; if (f.amount) { if (units(f.amount) === null) throw new Fail("Write the amount in digits, such as 1250.50", 422); f.amount = f.amount.replace(/,/g, ""); } if (f.currency) lastCurrency = f.currency; const v = withName(orNull(f), now); if (deal && !Object.keys(v).length) return; if (!deal) for (const k of Object.keys(v)) if (v[k] === null) delete v[k]; await save("deals", deal, v, deal ? "Deal saved" : "Deal added"); },
      remove: deal && { run: () => save("deals", deal, null, "Deal deleted") },
    });
    otherName(el);
    return el;
  }
  function accountForm(acc, preset = {}) {
    return form({
      title: acc ? "Edit " + acc.name : "New customer", ok: acc ? "Save" : "Add customer", values: acc || null,
      fields: [{ name: "name", label: "Name", required: true, max: 200, value: preset.name }, { name: "phone", label: "Phone", type: "tel", half: true }, { name: "email", label: "Email", type: "email", half: true }, { name: "status", label: "Relationship", options: RELATION, value: "customer", half: true }, { name: "website", label: "Website", half: true }, { name: "address", label: "Address", type: "area", max: 500 }, { name: "about", label: "Notes", type: "area", max: 4000, links: true }],
      submit: async (f) => { const v = orNull(f); if (acc && !Object.keys(v).length) return; if (!acc) for (const k of Object.keys(v)) if (v[k] === null) delete v[k]; const r = await save("accounts", acc, v, acc ? "Customer saved" : "Customer added"); if (!acc && r?.id !== undefined) go("customers/" + encodeURIComponent(r.id)); },
      remove: acc && { run: () => save("accounts", acc, null, "Customer deleted"), after: () => go("customers") },
    });
  }

  /* ---- shared pieces ---- */
  const empty = (head, text, ...actions) => h("div", { class: "blank" }, pages[route().page]?.icon && Look.icon(pages[route().page].icon), h("h2", {}, head), text && h("p", { class: "mute" }, text), actions.length > 0 && h("div", { class: "acts" }, actions));
  const head = (text, lead, ...actions) => h("header", { class: "head" }, h("div", {}, h("h1", {}, text), lead && h("p", { class: "lead" }, lead)), actions.length > 0 && h("div", { class: "acts" }, actions));
  /* The day book: when or which in the margin, what beside the rule. */
  const book = (label, entries) => h("ol", { class: "book", "aria-label": label }, entries);
  const entry = (margin, main, side, cls = "") => h("li", { class: "entry " + cls }, h("div", { class: "entry__m" }, margin), h("div", { class: "entry__b" }, main), side && h("div", { class: "entry__s" }, side));
  const section = (text, note, ...kids) => h("section", { class: "part" }, h("h2", {}, [].concat(text).map((t) => typeof t === "number" ? h("small", {}, t.toLocaleString("en-GB")) : t)), note && h("p", { class: "mute part__note" }, note), kids);
  function table(columns, data, show = (c, v) => String(v ?? ""), isNum = () => false) {
    return h("div", { class: "scroll", tabindex: "0", role: "region", "aria-label": "Table" }, h("table", {}, h("thead", {}, h("tr", {}, columns.map((c) => h("th", { class: isNum(c) ? "num" : null }, sentence(c))))), h("tbody", {}, data.map((r) => h("tr", {}, columns.map((c, i) => h("td", { class: isNum(c) ? "num" : null }, show(c, Array.isArray(r) ? r[i] : r[c]))))))));
  }
  const tabs = (label, items, now) => h("div", { class: "switch", role: "group", "aria-label": label }, items.map(([k, t, href]) => h("a", { href, "aria-current": k === now ? "true" : null }, t)));

  /* Where a task is, as a small round button: empty, half, waiting, ticked. */
  let fresh = null;
  const glyph = (s) => svg("svg", { viewBox: "0 0 18 18", "aria-hidden": "true" }, s === "done" ? svg("circle", { class: "fill", cx: 9, cy: 9, r: 8 }) : svg("circle", { class: "ring", cx: 9, cy: 9, r: 7 }), s === "doing" ? svg("path", { class: "fill", d: "M9 5a4 4 0 0 1 0 8z" }) : null, s === "waiting" ? svg("path", { class: "ring", d: "M7.4 6.6v4.8M10.6 6.6v4.8" }) : null, s === "done" ? svg("path", { class: "tick", d: "M5.5 9.3l2.4 2.4 4.6-5" }) : null);
  const mini = (s) => { const g = glyph(s); g.setAttribute("class", "dotmark"); return g; };
  function dot(t, onclick) {
    const s = t.status || "todo", isNew = fresh === t.id && s === "done", next = s === "done" ? "To do" : "Done";
    return h("button", { type: "button", class: "dotbtn" + (isNew ? " is-new" : ""), "data-s": s, "aria-label": `${word(STATUS, s)}. Mark ${next.toLowerCase()}: ${title(t)}`, title: "Mark " + next.toLowerCase(), onclick },
      glyph(s));
  }
  const setStatus = async (t, status) => {
    fresh = t.id;
    if (status === "done" && !matchMedia("(prefers-reduced-motion: reduce)").matches) {   /* the circle fills and the name is struck, then the row leaves */
      const rows = document.querySelectorAll(`#page [data-id="${CSS.escape(t.id)}"]`); if (rows.length) { for (const r of rows) r.classList.add("is-ticking"); await new Promise((ok) => setTimeout(ok, 220)); }
    }
    return act(() => quick("tasks", t, { status }, status === "done" ? `\u201c${title(t)}\u201d done` : `${shortId(t)} moved to ${word(STATUS, status)}`));
  };
  const askAbout = (what) => Look.dock.open(`About ${what}: `);
  const NEXT = () => [["Today", iso()], ["Tomorrow", plusDays(1)], ["Next Monday", plusDays(((8 - new Date().getDay()) % 7) || 7)], ["No date", null]];
  /* The same actions as the buttons, for a right click or the menu key. */
  const details = (ref) => ({ text: "Details, and what links here", icon: "list", run: () => Co.links.open("thing/" + ref) });
  const taskMenu = (t) => [{ text: "Open", icon: "open", key: "Enter", run: () => act(() => taskForm(t)) }, details("tasks/" + t.id), { text: "Ask Netie about this", icon: "netie", run: () => askAbout(`task ${shortId(t)}, ${title(t)}`) }, "-", ...STATUS.map(([k, n], i) => ({ text: n, icon: mini(k), key: String(i + 1), on: t.status === k, run: () => t.status !== k && setStatus(t, k) })), "-",
    ...NEXT().map(([n, d]) => ({ text: n === "No date" ? n : "Due " + n.toLowerCase().replace("monday", "Monday"), icon: "date", off: (t.due_on || null) === d, run: () => act(() => quick("tasks", t, { due_on: d }, d ? `${shortId(t)} is due ${due(d).text.toLowerCase().replace(/^[a-z]+day$/, (w) => w[0].toUpperCase() + w.slice(1))}` : `${shortId(t)} has no date now`)) })), "-", { text: "Delete", icon: "bin", bad: true, run: () => act(async () => { await save("tasks", t, null, "Task deleted"); await refresh(); }) }];
  const dealMenu = (d) => [{ text: "Open", icon: "open", key: "Enter", run: () => act(() => dealForm(d)) }, details("deals/" + d.id), { text: "Set next step", icon: "date", run: () => act(() => Co.nextStep(d)) }, d.account_id && { text: "Open the customer", icon: "customers", run: () => go("customers/" + encodeURIComponent(d.account_id)) }, { text: "Ask Netie about this", icon: "netie", run: () => askAbout("the deal " + title(d)) }, "-", ...STAGES.map(([k, n]) => ({ text: n, on: d.stage === k, run: () => d.stage !== k && moveDeal(d, k) })), "-", { text: "Delete", icon: "bin", bad: true, run: () => act(async () => { await save("deals", d, null, "Deal deleted"); await refresh(); }) }];
  const moveDeal = (d, stage) => act(() => quick("deals", d, { stage }, `${title(d)} moved to ${word(STAGES, stage)}`));
  const moreBtn = (label, items) => h("button", { type: "button", class: "icon more", "aria-label": "Actions for " + label, "aria-haspopup": "menu", onclick: (e) => { e.stopPropagation(); Look.menu(e.currentTarget, items(), { title: label }); } }, Look.icon("more"));

  /* A board: drag a card with the mouse, use its menu, or press Shift with an arrow key. */
  const shownMore = new Map();
  function board({ label, cols, items, col, top, card, move, menu }) {
    let at = new URLSearchParams(location.hash.split("?")[1] || "").get("col"); if (!cols.some(([k]) => k === at)) at = (cols.find(([k]) => items.some((i) => col(i) === k)) || cols[0])[0];
    const root = h("div", { class: "board", "aria-label": label, role: "group" }), byId = new Map(items.map((i) => [String(i.id), i]));
    const choose = (k) => { root.dataset.col = k; root.querySelectorAll(".board__pick button").forEach((b) => b.setAttribute("aria-pressed", String(b.value === k))); root.querySelectorAll(".lane").forEach((l) => l.classList.toggle("is-on", l.dataset.lane === k)); };
    const shift = (item, by) => { const i = cols.findIndex(([k]) => k === col(item)) + by; if (cols[i]) move(item, cols[i][0]); };
    function lift(e, c, it) {
      if (e.button || e.pointerType === "touch" || e.target.closest(".more")) return;
      const page_ = $("page"), x = e.clientX, y = e.clientY, y0 = page_.scrollTop, from = col(it); let on = false, lane = null, px = x, py = y, turn_ = 0, tilt = 0, was_ = x;
      const place = () => { c.style.transform = `translate(${px - x}px, ${py - y + page_.scrollTop - y0}px) rotate(${tilt.toFixed(2)}deg) scale(1.02)`; c.dataset.tilt = tilt.toFixed(2); const l = document.elementFromPoint(px, py)?.closest?.(".lane") || null; if (l !== lane) { lane?.classList.remove("is-over"); lane = l; if (lane && lane.dataset.lane !== from) lane.classList.add("is-over"); } };
      const crawl = () => { if (!on) return; const by = py > innerHeight - 60 ? 9 : py < 90 ? -9 : 0; if (by) page_.scrollTop += by; const pull = Look.calm() ? 0 : Math.max(-4, Math.min(4, (px - was_) * .5)); was_ = px; tilt += (pull - tilt) * .16; place(); turn_ = requestAnimationFrame(crawl); };
      const go_ = (ev) => { px = ev.clientX; py = ev.clientY; if (on) return; { if (Math.hypot(px - x, py - y) < 5) return; on = true; c.classList.add("is-held"); root.classList.add("is-dragging"); crawl(); } };
      const end = (drop) => {
        removeEventListener("pointermove", go_); removeEventListener("pointerup", up); removeEventListener("pointercancel", off); removeEventListener("keydown", esc_, true); cancelAnimationFrame(turn_); if (!on) return; on = false;
        const block = (ev) => { ev.preventDefault(); ev.stopPropagation(); }; addEventListener("click", block, { capture: true, once: true }); setTimeout(() => removeEventListener("click", block, true), 0);
        root.classList.remove("is-dragging"); lane?.classList.remove("is-over"); const to = lane?.dataset.lane;
        if (drop && to && to !== from) { move(it, to); return; }   /* the card is left where the hand is, so it glides from there */
        const was = c.style.transform; c.style.transform = ""; c.classList.remove("is-held"); if (!Look.calm()) c.animate([{ transform: was }, { transform: "none" }], { duration: 220, easing: "cubic-bezier(.2,.7,.2,1)" });
      };
      const up = () => end(true), off = () => end(false), esc_ = (ev) => { if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); end(false); } };
      addEventListener("pointermove", go_); addEventListener("pointerup", up); addEventListener("pointercancel", off); addEventListener("keydown", esc_, true);
    }
    root.append(h("div", { class: "board__pick" }, cols.map(([k, t]) => h("button", { type: "button", value: k, onclick: () => { choose(k); setQuery({ col: k }); } }, t, " ", h("b", {}, items.filter((i) => col(i) === k).length)))),
      h("div", { class: "board__lanes", style: `--lanes:${cols.length}` }, cols.map(([k, t]) => {
        const mine = items.filter((i) => col(i) === k), cap = shownMore.get(label + k) || 30;
        return h("section", { class: "lane", "data-lane": k, "aria-label": t },
          h("header", { class: "lane__top" }, h("h2", {}, t, " ", h("span", { class: "mute" }, mine.length)), top && top(k, mine)),
          mine.slice(0, cap).map((it) => { const c = card(it); c.classList.add("card"); c.dataset.m = "card" + it.id; c.dataset.id = it.id; c.addEventListener("pointerdown", (e) => lift(e, c, it));
            c.addEventListener("keydown", (e) => { if (e.shiftKey && (e.key === "ArrowLeft" || e.key === "ArrowRight")) { e.preventDefault(); shift(it, e.key === "ArrowLeft" ? -1 : 1); } });
            c.append(moreBtn(title(it), () => menu(it))); return c; }),
          mine.length > cap && btn(`Show ${Math.min(30, mine.length - cap)} more`, () => { shownMore.set(label + k, cap + 30); redraw(); }, { class: "btn--small btn--quiet lane__more" }), !mine.length && h("p", { class: "lane__none" }, "Nothing here"));
      })));
    Look.onMenu(root, (c) => menu(byId.get(c.dataset.id)), ".card");
    choose(at); return root;
  }

  /* Where more than one person works, everybody has a chat of their own with Netie, beside the room of everyone. Who only reads has that room. */
  const myNetie = () => "messages/netie" + (Co.several && Co.access?.role !== "viewer" ? "/me" : "");

  /* ---- getting around: #/page/id?filters ---- */
  function route() {
    const [path, q] = location.hash.replace(/^#\/?/, "").split("?"), [page, ...rest] = path.split("/");
    const q_ = new URLSearchParams(q || ""); let id = rest.length ? decodeURIComponent(rest.join("/")) : "";
    if (pages.messages && !document.body.classList.contains("no-company")) {   /* older addresses still open the same chat */
      if (page === "helpers") return { page: "messages", id, q: q_ };
      const chat = page === "netie" && (!id || /^(me$|t\/)/.test(id)); if (chat) id = "netie" + (id ? "/" + id : "");
      if (myNetie() === "messages/netie") id = id.replace(/^netie\/me(?=\/|$)/, "netie");
      if (chat) return { page: "messages", id, q: q_ };
      if (path && !pages[page]) return { page: "messages", id: page, q: q_ };
    }
    if (path && page !== "helpers" && !pages[page]) return { page: "helpers", id: page, q: new URLSearchParams() };   /* an older #<chat id> */
    return { page: page || "today", id, q: q_ };
  }
  const go = (to) => { const next = "#/" + to; if (location.hash === next) return refresh(); if (late()) return said("That is ready", { text: "Open", run: () => go(to) }); location.hash = next; if (asking !== null) asking = place(); };
  function setQuery(change) {
    const r = route(); for (const [k, v] of Object.entries(change)) if (v === "" || v === null || v === undefined) r.q.delete(k); else r.q.set(k, v);
    const q = r.q.toString(); history.replaceState(null, "", `#/${r.page}${r.id ? "/" + encodeURIComponent(r.id) : ""}${q ? "?" + q : ""}`);
  }
  const setFilter = (change) => { setQuery(change); return refresh(); };
  /* What comes late never takes back who has gone to another page meanwhile. ``address`` writes where one is, and says whether one is
     still there. ``from`` is asked when something slow begins: it opens what came of it, or tells who left that it is ready. */
  const address = (to) => { const there = route().page === to.split(/[/?]/)[0]; if (there) history.replaceState(null, "", "#/" + to); return there; };
  const from = () => { const at = () => { const r = route(); return r.page + "/" + r.id; }, was = at(); return (to, words) => at() === was ? go(to) : said(words, { text: "Open", run: () => go(to) }); };
  /* Pages of one thing that end with "What links here". */
  const hex = (kind) => (id) => /^[0-9a-f]{12}$/.test(id) ? kind + "/" + id : "", LINKED = { docs: hex("docs"), flows: hex("flows"), apps: hex("apps"), meetings: hex("meetings"), skills: (id) => /^[\w-]+$/.test(id) && id !== "new" ? "skills/" + id : "", films: (id) => /^[0-9a-f]{32}$/.test(id) ? "films/" + id : "", past: (id) => id.startsWith("doc/") ? "past/" + id.slice(4) : "" };
  /* Words half written stay. What is sent leaves its box at once, so the next can be written while it is saved; the answer puts it
     back when it was not saved, unless somebody has begun another. And a page that is drawn again hands on what stands in its boxes. */
  const WORDS = 'textarea[data-k], input[data-k]:not([type="search"], [type="checkbox"], [type="radio"], [type="date"], [type="number"], [type="range"], [type="file"], [type="password"])', wrote = new WeakSet();
  const put = (box, words) => { box.value = words; box.dispatchEvent(new Event("input")); };
  function sent(box) {
    const words = box.value, key = box.dataset.k; put(box, ""); noted(box);
    return () => { const now = box.isConnected || !key ? box : document.querySelector(`[data-k="${CSS.escape(key)}"]`); if (now && !now.value) { put(now, words); wrote.add(now); noted(now); } };
  }
  /* keeps(key): a box whose words stand there again when somebody looked something up on another page, or had put the app away. What was sent is forgotten. */
  const keeps = (key) => ({ "data-stay": key, value: Co.say?.Drafts.get("box/" + key) || "" }), noted = (box) => { if (box.dataset?.stay) Co.say?.Drafts.set("box/" + box.dataset.stay, box.value); };
  document.addEventListener("input", (e) => { if (e.target.matches?.(WORDS)) wrote.add(e.target); noted(e.target); });
  function handOn(from, to) {
    for (const old of from.querySelectorAll(WORDS)) {
      const now = old.value && wrote.has(old) && to.querySelector(`[data-k="${CSS.escape(old.dataset.k)}"]`);
      if (now && now.matches(WORDS) && !now.value) { put(now, old.value); wrote.add(now); }
    }
  }
  let turn = 0, shown = "", last = { page: "", id: "" }, newest = null;
  /* Puts a finished page on screen. The same page keeps its place and focus and its rows glide; another page goes in, out or across.
     A page change waits for the next frame, so a page can be drawn again before the first one is in. The newest always wins. */
  function swap(inner, r, same) {
    newest = { inner, r }; const box = $("page"), top = box.scrollTop, was = same && box.contains(document.activeElement) ? document.activeElement : null, twin = was?.dataset.k && inner.querySelector(`[data-k="${CSS.escape(was.dataset.k)}"]`);
    if (same) handOn(box, inner); if (twin && /^(INPUT|TEXTAREA)$/.test(twin.tagName)) twin.value = was.value;
    if (same) {
      const lost = box.firstElementChild?.dataset.lost; Look.move(box, () => { box.replaceChildren(inner); box.scrollTop = top; }, "[data-m]"); if (lost) bar(r, inner);
      if (twin) { twin.focus({ preventScroll: true }); if (/^(search|text)$/.test(twin.type) && twin.tagName === "INPUT") { const n = twin.value.length; twin.setSelectionRange(n, n); } }
      return Promise.resolve();
    }
    const kin = last.page === r.page, id = r.id || last.id, way = !kin ? "" : r.id && !last.id ? "in" : !r.id && last.id ? "out" : "", hero = (root) => { const e = way && root.querySelector(`[data-record="${CSS.escape(id)}"]`); if (!e) return []; const wide = e.closest("li") || inner_(root); e.style.viewTransitionName = "record"; if (wide) wide.style.viewTransitionName = "grow"; return [e, wide].filter(Boolean); }, inner_ = (root) => root.classList.contains("page__in") ? root : root.querySelector(".page__in"), clear = (els) => els.forEach((e) => { e.style.viewTransitionName = ""; });
    const old = hero(box), first = !shown, order = [...document.querySelectorAll("#rail a[data-page]")].map((a) => a.dataset.page), from = order.indexOf(last.page), to = order.indexOf(r.page), side = way || (from < 0 || to < 0 || from === to ? "" : to > from ? "next" : "prev");
    return Look.go(() => { const { inner, r } = newest; clear(old); const now = hero(inner); box.hidden = false; document.body.dataset.page = r.page; if (box.firstElementChild !== inner) { box.replaceChildren(inner); box.scrollTop = 0; } mark(r); bar(r, inner); setTimeout(() => clear(now), 650); if (!first) box.focus({ preventScroll: true }); }, side);
  }
  /* The marker is one element: it slides from the page that was open to the one that is. */
  function slide() {
    const m = $("railMark"), a = document.querySelector("#rail a[aria-current]"); if (!a?.offsetWidth) { m.hidden = true; return; }
    if (m.hidden) { m.classList.add("is-set"); m.hidden = false; } m.style.width = a.offsetWidth + "px"; m.style.height = a.offsetHeight + "px"; m.style.transform = `translate(${a.offsetLeft}px, ${a.offsetTop}px)`; if (m.classList.contains("is-set")) { void m.offsetWidth; m.classList.remove("is-set"); }
  }
  function mark(r) {
    const at = r.page === "docs" && r.id === "files" && document.querySelector('#rail a[data-go="docs/files"]:not(.rail__off)');
    const key = pages[r.page]?.up?.(r).split("/")[0] || pages[r.page]?.under || r.page, own = at || document.querySelector(`#rail a[data-page="${CSS.escape(key)}"]`);
    const to = own && !own.classList.contains("rail__off") ? own : document.querySelector("#rail a.rail__all");   /* a tool that has no line of its own is in More */
    document.querySelectorAll("#rail a").forEach((a) => a === to ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")); slide();
  }
  function bar(r, inner) {
    const deep = !!r.id && !["setup", "helpers", "messages"].includes(r.page) && !(r.page === "docs" && ["files", "snippets", "forms"].includes(r.id)), name = inner?.querySelector(deep ? "[data-record]" : "h1[data-record]")?.textContent || (r.page === "docs" && Co.menu?.nameOf(r.id === "files" ? "docs/files" : "docs")) || pages[r.page]?.title || "Helpers";
    $("barName").textContent = name; $("barBack").hidden = !deep; document.body.classList.toggle("has-title", !deep && !["today", "calendar"].includes(r.page) && !inner?.querySelector("h1[data-record]")); const up = pages[r.page]?.up?.(r) || pages[r.page]?.under || r.page; $("barBack").href = "#/" + up; $("barBack").setAttribute("aria-label", "Back to " + (pages[up.split("/")[0]]?.title || "the list")); $("bar").classList.remove("is-over");
  }
  /* The page itself on the screen: not its bones, and not the note that it could not be opened. */
  const drawn = (name) => $("page").querySelector(`.page--${name}:not([data-lost])`);
  async function show(fresh_, went) {
    if (asking !== null) asking = place();   /* the page that is open is drawn: what it asks for belongs to it, whoever wanted it drawn */
    const r = route(), me = ++turn, box = $("page"), here = r.page + "/" + r.id, same = here === shown && !(went && here !== last.page + "/" + last.id);   /* the page before was drawn while the address was this one already */
    if (!same) Look.arrive(r.page, r.id, pages[r.page]?.title || "Helpers");
    const isHelpers = r.page === "helpers";
    if (isHelpers) { if (!same) await Look.go(() => { document.body.dataset.page = "helpers"; box.hidden = true; mark(r); bar(r); }); shown = here; last = r; document.title = "Helpers - Netie"; window.showHelpers?.(); return; }
    document.title = pages[r.page].title + " - Netie"; if (!same) mark(r);
    /* A page that lives on (Messages) is told where to go; its columns, streams and half-written words stay as they are. */
    if (last.page === r.page && pages[r.page].update && drawn(r.page)) { shown = here; last = r; if (fresh_) await letGo(); await act(() => pages[r.page].update(r, fresh_)); return; }
    const wait = same ? 0 : setTimeout(() => { if (me === turn) { box.hidden = false; document.body.dataset.page = r.page; bar(r); box.replaceChildren(h("div", { class: "loading" }, Look.skeleton())); } }, 200);
    const inner = h("div", { class: "page__in page--" + r.page });
    try { await pages[r.page].render(inner, r, fresh_); }
    catch (e) {
      if (me !== turn) return;
      if (same && e.status === 0 && box.childElementCount) { clearTimeout(wait); return; }   /* keep what is on screen; the bar says offline */
      if (!e.status && e.status !== 0) console.error(e);
      inner.dataset.lost = "1"; inner.replaceChildren(empty(e.status === 0 ? "No connection" : e.status === 404 ? "Nothing at this address" : e.status === 403 ? "Not open here" : "This page could not be loaded", e.message, btn("Try again", () => show(), { class: "btn--main" }), e.status === 404 && r.id ? link("Back to " + pages[r.page].title, "#/" + r.page, "btn") : null));
    }
    clearTimeout(wait); if (me !== turn || !inner.childElementCount) return;   /* a page that drew nothing gave way: the address is another one already, and the word of it is on its way */
    if (same && press) { await letGo(); if (me !== turn) return; }
    const about = LINKED[r.page]?.(r.id); if (about && inner.querySelector("[data-record]")) inner.append(Co.links.back(about));
    const done = swap(inner, r, same), now = route(); shown = now.page === r.page ? now.page + "/" + now.id : here; last = r; await done; fresh = null;   /* Set up writes its own id into the address while it draws */
  }
  /* Draws the page again from what it already holds, for a change that is still being saved. */
  function redraw() { if (press && !window.event) { letGo().then(redraw); return; } const r = route(), def = pages[r.page]; if (!def?.draw || shown !== r.page + "/" + r.id) return; const inner = h("div", { class: "page__in page--" + r.page }); def.draw(inner, r); swap(inner, r, true); }
  /* Before it is known who is here and what kind of workspace this is, no page is drawn: it would be drawn for somebody else, and one that
     lives on would stay like that. The start draws it. */
  let started = false;
  const refresh = () => { if (!started) return Promise.resolve(); count(); return show(true); };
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
    if (Co.write) return Co.write("", text);
    if (!S.bots.length) { go("helpers"); setTimeout(() => botForm(), 400); said("Add a helper first, then ask your question."); return; }
    const id = S.cur || S.bots[0].id; location.hash = "#/helpers/" + encodeURIComponent(id);
    setTimeout(() => { $("text").value = text; grow(); $("text").focus(); }, 420);
  }

  /* ---- keys ---- */
  const typing = (t) => t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) && t.type !== "checkbox");
  const JUMP = [["h", "today", "Home"], ["m", "messages", "Chat"], ["n", "", "Netie"], ["c", "customers", "Customers"], ["d", "deals", "Deals"], ["p", "plan", "Plan"], ["k", "tasks", "Tasks"], ["u", "numbers", "Numbers"], ["s", "setup", "Set up"], ["a", "activity", "Activity"], ["o", "tools", "More"]];
  const CTRL = /Mac|iPhone|iPad/.test(globalThis.navigator?.platform || "") ? "Cmd" : "Ctrl";
  Look.key(CTRL + " K", "Search"); Look.key(CTRL + " J", "Open or close Netie"); Look.key("?", "Show the keys"); Look.key("N", "New task"); Look.key("Up Down", "Walk through a list"); Look.key("Shift F10", "Open the menu of a row"); Look.key("Esc", "Close what is open"); Look.key("Shift Enter", "Open it beside this page");
  for (const [k, , t] of JUMP) Look.key("G " + k.toUpperCase(), "Go to " + t, null, "Pages");
  for (const [k, t] of [["X", "Select a task"], ["Shift X", "Select all up to here"], ["1 to 4", "To do, doing, waiting, done"], ["E", "Change the name"], ["Enter", "Open it"]]) Look.key(k, t, null, "Tasks");
  Look.key("Shift Left", "Move a card one place back", null, "Boards"); Look.key("Shift Right", "Move a card one place on", null, "Boards");
  let gAt = 0;
  document.addEventListener("keydown", (e) => {
    const k = e.key.toLowerCase(), cmd = (e.ctrlKey || e.metaKey) && !e.altKey;
    if (cmd && k === "k") { e.preventDefault(); Co.find(); return; }
    if (document.body.classList.contains("no-company")) return;
    if (cmd && k === "j") { e.preventDefault(); if (!document.querySelector("dialog[open]")) Look.dock.toggle(); return; }
    if (e.key === "Escape" && Look.dock.isOpen && !document.querySelector("dialog[open]") && $("dock").contains(e.target)) { Look.dock.close(); return; }
    if (e.key === "Escape" && $("beside") && !typing(e.target) && !document.querySelector("dialog[open], .menu")) { $("beside").close(); return; }
    if (e.ctrlKey || e.metaKey || e.altKey || typing(e.target) || document.querySelector("dialog[open]")) return;
    if (e.key === "Enter" && e.shiftKey) { const to = e.target.closest?.("[data-beside]")?.dataset.beside || e.target.closest?.("a[href^='#/']")?.getAttribute("href").slice(2); if (to && Look.beside(to)) e.preventDefault(); return; }
    if (gAt && e.timeStamp - gAt < 1100) { gAt = 0; const to = JUMP.find(([x]) => x === k); if (to) { e.preventDefault(); go(to[1] || myNetie()); return; } }
    if (k === "g" && !e.shiftKey) { gAt = e.timeStamp; return; }
    /* the page's own key first, then the one that works everywhere: N is a new event in the calendar, and the next that needs you elsewhere */
    const r = route(), said = (where) => { const x = Look.KEYS.find((y) => y.run && y.keys.length === 1 && y.keys.toLowerCase() === k && y.where === where); if (x) { e.preventDefault(); x.run(); } return !!x; };
    if (pages[r.page] && said(pages[r.page].title)) return;
    if (e.key === "?") { e.preventDefault(); Look.showKeys(); return; }
    if (drawn(r.page) && pages[r.page]?.keys?.(e)) { e.preventDefault(); return; }
    if (said("Everywhere")) return;
    if (e.key === "Escape" && Look.dock.isOpen) { Look.dock.close(); return; }
    if ((e.key === "ArrowDown" || e.key === "ArrowUp") && !e.shiftKey && r.page !== "helpers") { const all = [...document.querySelectorAll("#page [data-row]")].filter((x) => x.offsetParent), i = all.indexOf(document.activeElement.closest?.("[data-row]")); if (all.length && (i >= 0 || document.activeElement === document.body || document.activeElement === $("page"))) { all[i < 0 ? 0 : Math.max(0, Math.min(all.length - 1, i + (e.key === "ArrowDown" ? 1 : -1)))].focus(); e.preventDefault(); return; } }
  });
  /* What waits is counted on the page where it is done. */
  const PLACE = { task: "tasks", deal: "deals", mail: "mail", draft: "mail" };
  function badge(el, n) {
    if (!el) return; const text = n > 99 ? "99+" : String(n), was = el.hidden ? "" : el.textContent; el.textContent = text; el.hidden = !n; el.setAttribute("aria-label", n + " need you");
    if (n && was && was !== text && !Look.calm()) el.animate([{ transform: "scale(1.35)" }, { transform: "none" }], { duration: 180, easing: "cubic-bezier(.2,.7,.2,1)" });
  }
  async function count() {
    try {
      const xs = await today(), by = {}; for (const x of xs) { const p = PLACE[String(x.ref || "").split("/")[0]]; if (p) by[p] = (by[p] || 0) + 1; }
      badge($("railToday"), xs.total ?? xs.length); let folded = 0;
      for (const a of document.querySelectorAll("#rail a[data-page]")) { const p = a.dataset.page; if (!Object.values(PLACE).includes(p)) continue; let b = a.querySelector(".rail__n"); if (!b) a.append(b = h("b", { class: "rail__n" })); badge(b, by[p] || 0); if (a.classList.contains("rail__off")) folded += by[p] || 0; }
      badge($("railTools"), folded);
    } catch { /* the page itself says what is wrong */ }
  }
  let today = async () => [];

  /* Kept when the page knows who is signed in and who else works here. What would say or do something else for others waits for it. */
  let knows = null; const known_ = new Promise((ok) => { knows = ok; });
  async function start() {
    document.body.dataset.page = route().page;
    for (const p of ["netie", "plan", "care"]) if (!pages[p]) page(p, Look.standIn(p));
    /* What is not in this copy is not in the rail. */
    document.querySelectorAll("#rail a[data-page]").forEach((a) => { a.hidden = !pages[a.dataset.page]; });
    Look.start(); slide(); addEventListener("resize", slide);
    $("page").addEventListener("scroll", () => $("bar").classList.toggle("is-over", $("page").scrollTop > 34), { passive: true });
    $("railFind").onclick = $("barFind").onclick = () => Co.find();
    $("findKey").textContent = CTRL + " K";
    addEventListener("hashchange", () => started && show(false, true));
    /* A server without the company parts shows the helpers screen just as before. */
    const asked = [Co.menu?.load(), Co.lookAccess?.()];   /* asked together with the next line: one wait on a slow line, not three */
    try { await api("/company/today"); } catch (e) { if (e.status === 404) { document.body.classList.add("no-company"); $("sideName").textContent = "Netie"; document.body.dataset.page = "helpers"; started = true; window.showHelpers?.(); return; } }
    await Promise.all(asked); knows();
    if (!location.hash) history.replaceState(null, "", "#/" + (Co.menu?.home() || "today")); started = true;
    await show(); if (Look.inside) return; count(); setInterval(() => { if (!document.hidden) count(); }, 60000);
  }
  /* Waits for a pause in typing. */
  const later = (fn, ms = 250) => { let t; return (e) => { clearTimeout(t); const v = e.target.value.trim(); t = setTimeout(() => fn(v), ms); }; };
  /* A list that follows what is typed. ask(words) reads it, show(answer) draws it, take() picks from it. Only the answer for the words that
     stand there now counts, and Enter that was pressed before it came waits for it: else it would pick from the list of the letters before.
     Who types on after Enter, or gets no answer, presses it again. */
  function follow(input, ask, show, take) {
    let me = 0, seen = null, wants = false; const now = () => input.value.trim();
    const look = async () => { const q = now(), n = ++me, got = await ask(q).catch(() => null); if (n !== me) return; const press = wants; wants = false; if (!got || document.activeElement !== input) return; show(got); seen = q; if (press && q === now()) take(); };
    input.addEventListener("focus", look); input.addEventListener("input", () => { wants = false; }); input.addEventListener("input", later(look, 160));
    return { look, enter() { if (seen === now()) take(); else wants = true; }, end() { me++; seen = null; wants = false; } };
  }
  /* A list under what is typed that a late answer draws again: whoever had gone down to a line still stands on it, or on the first when it is gone. */
  const stays = (was, at, now, key) => { const k = at > 0 && was[at] ? key(was[at]) : ""; return !k ? 0 : now[at] && key(now[at]) === k ? at : Math.max(0, now.findIndex((x) => key(x) === k)); };
  return { myNetie, known: known_, details, h, add, svg, btn, link, api, ifOpen, later, follow, stays, qs, rows, list, iso, day, plusDays, niceDay, daysFrom, due, stamp, at, clock, some, sentence, isHelper, who, units, money, totals, STAGES, STATUS, PRIORITY, RELATION, SIGN, word, shortId, title, accounts, nameOf, helpers, said, save, saveAll, quick, redraw, setStatus, dot, taskMenu, dealMenu, moveDeal, moreBtn, askAbout, NEXT, act, undo, form, orNull, changeText, ownerOptions, givenTo, taskForm, dealForm, accountForm, empty, head, book, entry, section, table, tabs, board, route, go, address, from, late, carry, letGo, sent, keeps, setQuery, setFilter, refresh, page, pages, askHelper, buildLine, start, count, badge, mark: () => mark(route()), Fail,
    set today(fn) { today = fn; }, set owners(v) { lastOwners = v; }, find: () => {} };
})();
addEventListener("DOMContentLoaded", () => Co.start());

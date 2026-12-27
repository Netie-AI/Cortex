"use strict";
/* Tasks: a list and a board. N adds, arrows walk, X selects, E renames, 1 to 4 sets where a task is, Enter opens it. */
(() => {
  const { h, btn } = Co;
  let all = [], now = [], picks = null, filtering = false, today = null;
  /* One reader for "Buy milk on Friday", "Friday 3pm", "besok", "Jumaat", "\u661f\u671f\u4e94": the words that are left, the day and the time.
     In Latin letters only the end counts, so "Read the Friday notes" stays whole. */
  const DAYS = { sunday: 0, monday: 1, tuesday: 2, wednesday: 3, thursday: 4, friday: 5, saturday: 6, ahad: 0, isnin: 1, selasa: 2, rabu: 3, khamis: 4, jumaat: 5, sabtu: 6 };
  const DAY = new RegExp(`(?:^|\\s+)(?:(?:on|next|this|by|hari|pada)\\s+)?(today|tonight|hari ini|tomorrow|tmr|besok|esok|lusa|${Object.keys(DAYS).join("|")})$`, "i");
  const CLOCK = /(?:^|\s+)(?:(?:at|pukul|jam)\s+)?(?:(1[0-2]|0?[1-9])(?:[:.]([0-5]\d))?\s*(am|pm)|([01]?\d|2[0-3]):([0-5]\d))$/i;
  const CJK_DAY = /(\u4eca\u5929|\u660e\u5929|\u540e\u5929|\u5f8c\u5929|(?:\u4e0b\u4e2a?|\u4e0b\u500b)?(?:\u661f\u671f|\u5468|\u9031|\u793c\u62dc|\u79ae\u62dc)([\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u65e5\u5929]))/, CJK_CLOCK = /(\u4e0a\u5348|\u65e9\u4e0a|\u4e0b\u5348|\u665a\u4e0a)?\s*(\d{1,2})[\u70b9\u9ede](\u534a|\d{1,2}\u5206?)?/;
  function readWhen(text, now = new Date()) {
    let rest = String(text || "").trim(), day = null, time = null, m;
    const add = (n) => { const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() + n); return Co.iso(d); };
    const until = (w) => ((w - now.getDay() + 7) % 7) || 7, two = (n) => String(n).padStart(2, "0");
    for (let i = 0; i < 2; i++) {
      if (!time && (m = CLOCK.exec(rest))) { const h24 = m[4] !== undefined ? +m[4] : (+m[1] % 12) + (m[3].toLowerCase() === "pm" ? 12 : 0); time = `${two(h24)}:${two(+(m[4] !== undefined ? m[5] : m[2] || 0))}`; rest = rest.slice(0, m.index).trim(); }
      if (!day && (m = DAY.exec(rest))) { const w = m[1].toLowerCase(); day = add(w in DAYS ? until(DAYS[w]) : /today|tonight|ini/.test(w) ? 0 : w === "lusa" ? 2 : 1); rest = rest.slice(0, m.index).trim(); }
    }
    if (!time && (m = CJK_CLOCK.exec(rest)) && +m[2] < 24) { const h24 = /\u4e0b\u5348|\u665a\u4e0a/.test(m[1] || "") && +m[2] < 12 ? +m[2] + 12 : +m[2]; time = `${two(h24)}:${m[3] === "\u534a" ? "30" : two(parseInt(m[3] || "0", 10))}`; rest = rest.replace(m[0], "").trim(); }
    if (!day && (m = CJK_DAY.exec(rest))) { const w = m[2] && "\u65e5\u4e00\u4e8c\u4e09\u56db\u4e94\u516d".indexOf(m[2] === "\u5929" ? "\u65e5" : m[2]); day = add(m[2] ? until(w) : m[1] === "\u4eca\u5929" ? 0 : m[1] === "\u660e\u5929" ? 1 : 2); rest = rest.replace(m[0], "").trim(); }
    if (time && !day) day = add(0);
    if (!day) return { title: String(text || "").trim() };
    return { title: rest || String(text).trim(), due_on: day, ...(time && { due_time: time }) };
  }
  /* Under a field that names a task: what was read, to be taken off before saving. */
  function dated(input) {
    const chip = h("button", { type: "button", class: "when-chip", hidden: true, title: "Take the day off" }); let off = "";
    const key = (r) => r.due_on ? r.due_on + (r.due_time || "") : "", read = () => { const r = readWhen(input.value); return key(r) && key(r) !== off ? r : { title: input.value.trim() }; };
    const draw = () => { const r = read(); if (!input.value) off = ""; chip.hidden = !r.due_on; if (r.due_on) chip.replaceChildren(`Due ${Co.niceDay(r.due_on, true)}${r.due_time ? ", " + r.due_time : ""}`, Look.icon("close")); };
    chip.onclick = () => { off = key(readWhen(input.value)); draw(); input.focus(); }; input.addEventListener("input", draw);
    return { chip, read, draw };
  }
  Co.readWhen = readWhen; Co.readDue = readWhen; Co.dated = dated;
  const mark = (t) => { const p = Number(t.priority) || 0; return p > 0 && h("span", { class: "mark mark--" + p }, Co.word(Co.PRIORITY, p)); };
  const blocked = (t) => [].concat(t.blocked_by || []).filter(Boolean);
  const ownerName = (o) => o ? Co.who(o) + (Co.isHelper(o) ? " (helper)" : "") : "Nobody yet";
  const find = (id) => now.find((t) => String(t.id) === String(id));
  const save = (t, fields, done) => Co.act(() => Co.quick("tasks", t, fields, done));

  /* ---- who does it: a menu, for one task or many ---- */
  async function giveMenu(at, then, was) {
    const opts = await Co.ownerOptions(all.map((t) => t.owner));
    Look.menu(at, opts.map(([v, n]) => ({ text: n, on: was === undefined ? undefined : (was || "") === v, run: () => Co.givenTo(v, n, then) })), { title: "Who does it" });
  }
  const dueMenu = (at, then, other) => Look.menu(at, [...Co.NEXT().map(([n, d]) => ({ text: n, icon: d ? "date" : "close", run: () => then(d) })), "-", { text: "Pick a date", icon: "edit", run: other }], { title: "Due" });

  function card(t) { const d = Co.due(t.due_on); return h("article", {}, h("button", { type: "button", class: "plain name", "data-k": "t" + t.id, "data-row": t.id, onclick: () => Co.act(() => Co.taskForm(t)) }, Co.title(t)), h("p", { class: "card__who" }, h("span", { class: "sid" }, Co.shortId(t)), [Co.nameOf(t.account_id), ownerName(t.owner), blocked(t).length && "Blocked by " + blocked(t).join(", ")].filter(Boolean).join(", ")), h("p", { class: "card__next" }, mark(t), d.text && t.status !== "done" && h("span", { class: d.late ? "late" : "" }, d.text))); }

  const rename = (t) => { const b = document.querySelector(`#page [data-k="t${CSS.escape(t.id)}"]`); if (b) Look.edit(b, { value: Co.title(t), label: "Name of " + Co.shortId(t), save: (v) => save(t, { title: v }, "Name changed") }); };
  const pickDate = (t) => { const c = document.querySelector(`#page [data-k="u${CSS.escape(t.id)}"]`); if (c) Look.edit(c, { value: t.due_on || "", type: "date", label: "Due date of " + Co.shortId(t), save: (v) => save(t, { due_on: v || null }, v ? `${Co.shortId(t)} is due ${Co.niceDay(v)}` : `${Co.shortId(t)} has no date now`) }); };
  const setDue = (t, d) => (t.due_on || null) !== d && save(t, { due_on: d }, d ? `${Co.shortId(t)} is due ${Co.niceDay(d)}` : `${Co.shortId(t)} has no date now`);
  const menu = (t) => { const m = Co.taskMenu(t); m.splice(1, 0, { text: "Break into steps", icon: "list", run: () => Co.breakSteps(t) }, { text: "Change the name", icon: "edit", key: "E", run: () => rename(t) }, { text: picks.on.has(t.id) ? "Take out of the selection" : "Select", icon: "check", key: "X", run: () => picks.flip(t.id) }); return m; };

  /* ---- one row. A click on a value changes that value in place ---- */
  function line(t) {
    const d = Co.due(t.due_on), done = t.status === "done", wait = blocked(t);
    return h("li", { class: "r r--pick" + (done ? " is-done" : ""), "data-m": "t" + t.id, "data-id": t.id },
      h("input", { type: "checkbox", class: "check", "aria-label": "Select " + Co.title(t), onclick: (e) => { picks.flip(t.id, e.shiftKey); } }),
      Co.dot(t, () => Co.setStatus(t, done ? "todo" : "done")),
      h("div", { class: "r__t" }, h("span", { class: "sid" }, Co.shortId(t)), h("button", { type: "button", class: "plain name", "data-k": "t" + t.id, "data-row": t.id, title: Co.title(t), onclick: (e) => { if (!e.currentTarget.dataset.editing) Co.act(() => Co.taskForm(t)); } }, Co.title(t)), mark(t), Co.stepsSaid(t) && h("span", { class: "r__m" }, Co.stepsSaid(t)), wait.length > 0 && h("span", { class: "r__m" }, "Blocked by ", wait.flatMap((w, i) => [i ? ", " : "", Co.chip("tasks/" + w, { label: w })])), h("button", { type: "button", class: "icon r__edit", "data-k": "e" + t.id, "aria-label": "Change the name of " + Co.title(t), title: "Change the name (E)", onclick: () => rename(t) }, Look.icon("edit"))),
      t.account_id ? h("a", { class: "r__cell r__acc", href: "#/customers/" + encodeURIComponent(t.account_id), style: "text-decoration:none", title: Co.nameOf(t.account_id) }, Co.nameOf(t.account_id)) : h("span", { class: "r__acc" }),
      h("button", { type: "button", class: "r__cell r__owner", "data-k": "o" + t.id, title: "Change who does it", "aria-label": `Who does it: ${ownerName(t.owner)}. Change`, onclick: (e) => giveMenu(e.currentTarget, (v, n) => v !== (t.owner || null) && save(t, { owner: v }, v ? `${Co.shortId(t)} given to ${n}` : `Nobody has ${Co.shortId(t)} now`), t.owner) }, ownerName(t.owner)),
      h("button", { type: "button", class: "r__cell" + (d.late && !done ? " late" : ""), "data-k": "u" + t.id, title: "Change the date", "aria-label": `Due: ${d.text || "no date"}. Change`, onclick: (e) => { if (!e.currentTarget.dataset.editing) dueMenu(e.currentTarget, (v) => setDue(t, v), () => pickDate(t)); } }, d.text || "No date"),
      Co.moreBtn(Co.title(t), () => menu(t)));
  }

  /* ---- many at once ---- */
  const N = (n) => Co.some(n, "task");
  function bar(ids) {
    const ts = () => ids.map(find).filter(Boolean), many = (fields, done) => { const list = ts(); picks.clear(); return Co.act(() => Co.saveAll("tasks", list, fields, done)); };
    const pickMany = () => Co.form({ title: "Due date for " + N(ids.length), ok: "Set the date", fields: [{ name: "due_on", label: "Due", type: "date", required: true, value: Co.iso() }], submit: async (f) => { document.getElementById("coBox").close(); await many({ due_on: f.due_on }, (n) => `${N(n)} due ${Co.niceDay(f.due_on)}`); return false; } });
    return [btn("Move to", (e) => Look.menu(e.currentTarget, Co.STATUS.map(([v, n]) => ({ text: n, run: () => many({ status: v }, (k) => `${N(k)} moved to ${n}`) })), { title: "Move to" }), { class: "btn--quiet" }), btn("Due", (e) => dueMenu(e.currentTarget, (d) => many({ due_on: d }, (n) => d ? `${N(n)} due ${Co.niceDay(d)}` : `${N(n)} without a date now`), pickMany), { class: "btn--quiet" }),
      btn("Give to", (e) => giveMenu(e.currentTarget, (v, name) => many({ owner: v }, (n) => v ? `${N(n)} given to ${name}` : `${N(n)} without an owner now`)), { class: "btn--quiet" }), btn("Delete", () => many(null, (n) => `${N(n)} deleted`), { class: "btn--quiet btn--bad" })];
  }

  function draw(el, r) {
    const f = Object.fromEntries(["q", "status", "owner", "due", "view"].map((k) => [k, r.q.get(k) || ""])), isBoard = f.view === "board", q = f.q.toLowerCase();
    const owners = [...new Set(all.map((t) => t.owner).filter(Boolean))].sort((a, b) => a === "me" ? -1 : b === "me" ? 1 : Co.isHelper(a) - Co.isHelper(b) || a.localeCompare(b)); Co.owners = owners;
    const tasks = all.filter((t) => { const n = Co.daysFrom(t.due_on); return (!q || `${Co.shortId(t)} ${Co.title(t)} ${Co.nameOf(t.account_id)}`.toLowerCase().includes(q)) && (isBoard || (f.status === "all" || (f.status ? t.status === f.status : t.status !== "done"))) && (!f.owner || t.owner === f.owner) && (!f.due || (n !== null && t.status !== "done" && (f.due === "late" ? n < 0 : f.due === "today" ? n === 0 : n >= 0 && n <= 7))); });
    tasks.sort((a, b) => (a.status === "done") - (b.status === "done") || (a.due_on || "9999").localeCompare(b.due_on || "9999") || (Number(b.priority) || 0) - (Number(a.priority) || 0)); now = tasks;
    const at = (v) => { const p = new URLSearchParams(r.q); p.delete("col"); if (v) p.set("view", v); else p.delete("view"); const s = p.toString(); return "#/tasks" + (s ? "?" + s : ""); };
    Co.add(el, [Co.head("Tasks", "", Co.tabs("How to show tasks", [["today", "Today", at("today")], ["", "List", at("")], ["board", "Board", at("board")]], f.view), h("button", { type: "button", class: "btn only-phone tk__filter", "data-k": "tfilter", "aria-pressed": String(filtering || !!(f.q || f.status || f.owner || f.due)), onclick: () => { filtering = !filtering; Co.redraw(); } }, "Filter"), btn("New task", () => Co.act(() => Co.taskForm(null)), { class: "writes btn--new" }))]); el.classList.toggle("is-filtering", filtering || !!(f.q || f.status || f.owner || f.due));
    const add = h("input", { id: "quick", "data-k": "quick", ...Co.keeps("task"), placeholder: "Add a task", "aria-label": "Add a task", maxlength: "300", autocomplete: "off" }), when = dated(add); if (add.value) when.draw();
    el.append(h("form", { class: "quick writes", onsubmit: (e) => { e.preventDefault(); const text = add.value.trim(); if (!text) return; const t = when.read(), back = Co.sent(add); Co.act(async () => { Co.askToTell(t); try { await Co.save("tasks", null, { ...t, status: "todo", owner: "me" }, t.due_on ? "Task added, due " + Co.due(t.due_on).text.toLowerCase().replace(/^[a-z]+day$/, (w) => w[0].toUpperCase() + w.slice(1)) : "Task added"); } catch (x) { back(); throw x; } await Co.refresh(); }); } }, add, h("button", { type: "submit", class: "btn btn--main" }, "Add"), when.chip));
    if (f.view === "today" && today) { now = all; Co.dayView(el, all, today, r); return; }
    if (!all.length) { el.append(Co.empty("No tasks yet", Co.edition === "personal" ? "Add what needs doing." : "For you, a colleague or a helper.", btn("Add a task", () => Co.act(() => Co.taskForm(null)), { class: "writes btn--main" }))); return; }
    const set = (o) => { Co.setQuery(o); Co.redraw(); };
    const choose = (name, label, opts) => h("label", {}, h("span", { class: "sr" }, label), h("select", { "data-k": "f" + name, onchange: (e) => set({ [name]: e.target.value }) }, opts.map(([v, t]) => h("option", { value: v, selected: v === f[name] }, t))));
    el.append(h("div", { class: "filters" }, h("label", { class: "grow" }, h("span", { class: "sr" }, "Search tasks"), h("input", { type: "search", "data-k": "tq", placeholder: "Search tasks", value: f.q, oninput: Co.later((v) => set({ q: v }), 120) })),
      !isBoard && choose("status", "Where it is", [["", "Not done"], ...Co.STATUS, ["all", "Everything"]]), choose("owner", "Who does it", [["", "Everyone"], ...owners.map((o) => [o, ownerName(o)])]), choose("due", "When it is due", [["", "Any date"], ["late", "Late"], ["today", "Due today"], ["week", "Next 7 days"]]), h("span", { class: "mute count" }, N(tasks.length))));
    if (isBoard) { el.append(Co.board({ label: "Tasks by status", cols: Co.STATUS, items: tasks, col: (t) => t.status || "todo", card, move: Co.setStatus, menu: Co.taskMenu })); return; }
    if (!tasks.length) { el.append(Co.empty("No match", "No task fits these filters.", btn("Clear filters", () => set({ q: "", status: "", owner: "", due: "" })))); return; }
    const bucket = (t) => { const n = Co.daysFrom(t.due_on); return t.status === "done" ? "Done" : n === null ? "No date" : n < 0 ? "Late" : n === 0 ? "Today" : n <= 7 ? "Next 7 days" : "Later"; }; let head = "";
    const list = h("ul", { class: "rows", "aria-label": "Tasks" }, tasks.flatMap((t) => { const b = bucket(t), was = head; head = b; return b === was ? [line(t)] : [h("li", { class: "r__g", role: "presentation" }, b, h("span", {}, tasks.filter((x) => bucket(x) === b).length)), line(t)]; })); Look.onMenu(list, (row) => menu(find(row.dataset.id)), ".r"); Look.swipe(list, ".r", { right: (li) => { const t = find(li.dataset.id); if (t) Co.setStatus(t, t.status === "done" ? "todo" : "done"); }, left: (li) => { const t = find(li.dataset.id); if (t) dueMenu(li, (v) => setDue(t, v), () => pickDate(t)); }, hold: (li) => { const t = find(li.dataset.id); if (t) Look.menu(li, menu(t), { title: Co.title(t) }); } }); el.append(h("div", { class: "tk" }, h("div", {}, list), load(set))); paint(picks.on, list);
  }
  /* Who has what, and how the next days fill up. Every number is a count of the open tasks. */
  function load(set) {
    const open = all.filter((t) => t.status !== "done"), by = new Map(); for (const t of open) by.set(t.owner || "", [...(by.get(t.owner || "") || []), t]); const most = Math.max(...[...by.values()].map((x) => x.length), 1);
    const week = Array.from({ length: 7 }, (_, i) => { const d = Co.plusDays(i); return { d, n: open.filter((t) => t.due_on === d).length }; }), top = Math.max(...week.map((x) => x.n), 1), bot = (o) => S.bots.find((b) => "helper:" + b.name === o);
    const face = (o) => bot(o) ? Look.who(bot(o), { size: 30 }) : h("span", { class: "tk__p", "aria-hidden": "true" }, o ? Co.who(o).split(" ").slice(0, 2).map((w) => w[0]).join("") : "?");
    return h("aside", { class: "tk__s" }, h("section", { class: "part" }, h("h2", {}, "Who has what"), h("ul", {}, [...by].sort((a, b) => b[1].length - a[1].length).slice(0, 10).map(([o, ts]) => { const late = ts.filter((t) => Co.daysFrom(t.due_on) < 0 && t.due_on).length; return h("li", {}, h("button", { type: "button", title: "Show only these", onclick: () => o && set({ owner: o }) }, face(o), h("span", {}, h("b", {}, o ? Co.who(o) : "Nobody yet"), h("i", { style: `width:${ts.length / most * 100}%` })), h("small", {}, ts.length, late > 0 && h("em", {}, `${late} late`)))); }))),
      h("section", { class: "part" }, h("h2", {}, "The next 7 days"), h("ol", { class: "tk__w" }, week.map((x) => h("li", { "aria-label": `${Co.niceDay(x.d, true)}: ${Co.some(x.n, "task")}` }, h("span", {}, x.n || ""), h("i", { style: `height:${x.n / top * 64}px` }), h("small", {}, Co.day(x.d).toLocaleDateString("en-GB", { weekday: "short" })))))));
  }
  function paint(on, root = document.querySelector("#page .rows")) { if (!root) return; root.classList.toggle("is-picking", on.size > 0); for (const li of root.children) { const is = on.has(li.dataset.id) || on.has(Number(li.dataset.id)); li.classList.toggle("is-on", is); const c = li.querySelector(".check"); if (c) c.checked = is; } }
  picks = Look.picks({ rows: () => Co.route().page === "tasks" ? now.map((t) => t.id) : [], bar, paint });
  addEventListener("hashchange", () => { if (Co.route().page !== "tasks" || Co.route().q.get("view") === "board") picks.clear(); });

  Co.page("tasks", { title: "Tasks", icon: "tasks", draw, async render(el, r) { [all, , today] = await Promise.all([Co.list("tasks"), Co.accounts(), r.q.get("view") === "today" ? Co.api("/day?day=" + Co.iso()) : null]); draw(el, r); }, keys(e) {
    const k = e.key.toLowerCase(); if (k === "n") { document.getElementById("quick")?.focus(); return true; }
    if (e.key === "Escape" && picks.on.size) { picks.clear(); return true; }
    const id = document.activeElement?.closest?.("[data-id]")?.dataset.id, t = id && find(id); if (!t) return false;
    if (/^[1-4]$/.test(e.key)) { const s = Co.STATUS[e.key - 1][0]; if (t.status !== s) Co.setStatus(t, s); return true; }
    if (k === "x") { picks.flip(t.id, e.shiftKey); return true; }
    if (k === "e") { rename(t); return true; }
    return false;
  } });
})();

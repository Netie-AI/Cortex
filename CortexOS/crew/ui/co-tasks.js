"use strict";
/* Tasks: a list and a board. N adds, arrows walk, 1 to 4 sets where a task is, Enter opens it. */
(() => {
  const { h, btn, entry } = Co;
  let now = [];
  const move = (t, status) => Co.act(async () => { await Co.save("tasks", t, { status }, `${Co.shortId(t)} moved to ${Co.word(Co.STATUS, status)}`); await Co.refresh(); });
  const WEEK = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"];
  /* "Call Mei tomorrow" becomes "Call Mei", due tomorrow. Only a last word counts. */
  function readDue(text) {
    const m = /^(.*\S)\s+(today|tomorrow|sunday|monday|tuesday|wednesday|thursday|friday|saturday)$/i.exec(text); if (!m) return { title: text };
    const w = m[2].toLowerCase(), i = WEEK.indexOf(w), n = w === "today" ? 0 : w === "tomorrow" ? 1 : ((i - new Date().getDay() + 7) % 7) || 7;
    return { title: m[1], due_on: Co.plusDays(n) };
  }
  Co.readDue = readDue;
  const mark = (t) => { const p = Number(t.priority) || 0; return p > 0 && h("span", { class: "mark mark--" + p }, Co.word(Co.PRIORITY, p)); };
  const blocked = (t) => [].concat(t.blocked_by || []).filter(Boolean);
  const about = (t) => [Co.nameOf(t.account_id), t.owner ? Co.who(t.owner) + (Co.isHelper(t.owner) ? " (helper)" : "") : "Nobody yet", blocked(t).length && "waits for " + blocked(t).join(", ")].filter(Boolean).join(", ");
  function card(t) { const d = Co.due(t.due_on); return h("article", {}, h("button", { type: "button", class: "plain name", "data-k": "t" + t.id, "data-row": t.id, onclick: () => Co.act(() => Co.taskForm(t)) }, Co.title(t)), h("p", { class: "card__who" }, h("span", { class: "sid" }, Co.shortId(t)), about(t)), h("p", { class: "card__next" }, mark(t), d.text && t.status !== "done" && h("span", { class: d.late ? "late" : "" }, d.text))); }
  function line(t) {
    const d = Co.due(t.due_on), done = t.status === "done";
    return entry(h("span", { class: "sid" }, Co.shortId(t)), [h("button", { type: "button", class: "plain name", "data-k": "t" + t.id, "data-row": t.id, onclick: () => Co.act(() => Co.taskForm(t)) }, Co.title(t)), h("small", {}, about(t))],
      [mark(t), h("span", { class: "when " + (d.late && !done ? "late" : "") }, done ? "" : d.text), h("label", {}, h("span", { class: "sr" }, "Where it is: " + Co.title(t)), h("select", { "data-k": "s" + t.id, onchange: (e) => move(t, e.target.value) }, Co.STATUS.map(([v, n]) => h("option", { value: v, selected: v === t.status }, n))))], done ? "is-done" : "");
  }
  Co.page("tasks", { title: "Tasks", async render(el, r) {
    const f = Object.fromEntries(["q", "status", "owner", "due", "view"].map((k) => [k, r.q.get(k) || ""])), isBoard = f.view === "board";
    const [all] = await Promise.all([Co.list("tasks"), Co.accounts()]), q = f.q.toLowerCase();
    const owners = [...new Set(all.map((t) => t.owner).filter(Boolean))].sort((a, b) => a === "me" ? -1 : b === "me" ? 1 : Co.isHelper(a) - Co.isHelper(b) || a.localeCompare(b)); Co.owners = owners;
    const tasks = all.filter((t) => { const n = Co.daysFrom(t.due_on); return (!q || `${Co.shortId(t)} ${Co.title(t)} ${Co.nameOf(t.account_id)}`.toLowerCase().includes(q)) && (isBoard || (f.status === "all" || (f.status ? t.status === f.status : t.status !== "done"))) && (!f.owner || t.owner === f.owner) && (!f.due || (n !== null && t.status !== "done" && (f.due === "late" ? n < 0 : f.due === "today" ? n === 0 : n >= 0 && n <= 7))); });
    tasks.sort((a, b) => (a.status === "done") - (b.status === "done") || (a.due_on || "9999").localeCompare(b.due_on || "9999") || (Number(b.priority) || 0) - (Number(a.priority) || 0)); now = tasks;
    const at = (v) => { const p = new URLSearchParams(r.q); p.delete("col"); if (v) p.set("view", v); else p.delete("view"); const s = p.toString(); return "#/tasks" + (s ? "?" + s : ""); };
    Co.add(el, [Co.head("Tasks", "", Co.tabs("How to show tasks", [["", "List", at("")], ["board", "Board", at("board")]], f.view), btn("New task", () => Co.act(() => Co.taskForm(null))))]);
    const add = h("input", { id: "quick", "data-k": "quick", placeholder: "Such as: Call Mei tomorrow", "aria-label": "Add a task", maxlength: "300", autocomplete: "off" });
    el.append(h("form", { class: "quick", onsubmit: (e) => { e.preventDefault(); const text = add.value.trim(); if (!text) return; Co.act(async () => { const t = readDue(text); await Co.save("tasks", null, { ...t, status: "todo", owner: "me" }, t.due_on ? "Task added, due " + Co.due(t.due_on).text.toLowerCase().replace(/^[a-z]+day$/, (w) => w[0].toUpperCase() + w.slice(1)) : "Task added"); add.value = ""; await Co.refresh(); }); } }, add, h("button", { type: "submit", class: "btn btn--main" }, "Add")));
    if (!all.length) { el.append(Co.empty("No tasks yet", "Type one above and press Enter. A task can be yours, a colleague's or a helper's.")); return; }
    const choose = (name, label, opts) => h("label", {}, h("span", { class: "sr" }, label), h("select", { "data-k": "f" + name, onchange: (e) => Co.setFilter({ [name]: e.target.value }) }, opts.map(([v, t]) => h("option", { value: v, selected: v === f[name] }, t))));
    el.append(h("div", { class: "filters" }, h("label", { class: "grow" }, h("span", { class: "sr" }, "Search tasks"), h("input", { type: "search", "data-k": "tq", placeholder: "Search tasks", value: f.q, oninput: Co.later((v) => Co.setFilter({ q: v })) })), !isBoard && choose("status", "Where it is", [["", "Not done"], ...Co.STATUS, ["all", "Everything"]]), choose("owner", "Who does it", [["", "Everyone"], ...owners.map((o) => [o, Co.who(o)])]), choose("due", "When", [["", "Any date"], ["late", "Late"], ["today", "Due today"], ["week", "Next 7 days"]])));
    if (!tasks.length) el.append(Co.empty("No task matches", "Change or clear what you are looking for.", btn("Clear", () => { Co.setQuery({ q: "", status: "", owner: "", due: "" }); Co.refresh(); })));
    else el.append(isBoard ? Co.board({ label: "Tasks by where they are", cols: Co.STATUS, items: tasks, col: (t) => t.status, card, move }) : Co.book("Tasks", tasks.map(line)));
    el.append(h("p", { class: "mute hint only-wide" }, h("kbd", {}, "N"), " add a task ", h("kbd", {}, "Up"), " ", h("kbd", {}, "Down"), " walk ", h("kbd", {}, "1"), " to ", h("kbd", {}, "4"), " to do, doing, waiting, done ", h("kbd", {}, "Enter"), " open"));
  }, keys(e) {
    if (e.key.toLowerCase() === "n") { document.getElementById("quick")?.focus(); return true; }
    const all = [...document.querySelectorAll("#page [data-row]")].filter((x) => x.offsetParent), i = all.indexOf(document.activeElement);
    if ((e.key === "ArrowDown" || e.key === "ArrowUp") && !e.shiftKey && all.length) { all[i < 0 ? 0 : Math.max(0, Math.min(all.length - 1, i + (e.key === "ArrowDown" ? 1 : -1)))].focus(); return true; }
    if (/^[1-4]$/.test(e.key) && i >= 0) { const t = now.find((x) => String(x.id) === all[i].dataset.row), s = Co.STATUS[e.key - 1][0]; if (t && t.status !== s) move(t, s); return true; }
    return false;
  } });
})();

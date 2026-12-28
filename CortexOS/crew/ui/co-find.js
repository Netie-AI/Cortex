"use strict";
/* Ctrl K or Cmd K, and the glass on a phone: the one place for everything. Pages, people, customers, files, chats and jobs, and
   doing things: "New job: <what you typed>" comes first when nothing fits better, then "New task" and "Ask Netie: <words>".
   What was used last comes first. What this browser knows is drawn at the key; the records of the server follow. */
(() => {
  const { h } = Co, box = document.getElementById("finder"), enc = encodeURIComponent; let run = 0, all = [], at = 0, timer, busy = false, wants = false;   /* Enter pressed before the answer is here waits for it */
  /* What was used last. A thing with an address is kept in this browser; one that opens a form, only until the page is closed. */
  const KEEP = "netie:found", ADDRESS = /^[\w./?=&%-]+$/;
  const kept = () => { try { return JSON.parse(localStorage.getItem(KEEP) || "[]").filter((x) => x && typeof x.key === "string" && typeof x.to === "string" && ADDRESS.test(x.to)); } catch { return []; } };
  const recent = kept().map((x) => ({ key: x.key, name: String(x.name || ""), more: x.more ? String(x.more) : "", kind: x.kind ? String(x.kind) : "", icon: typeof x.icon === "string" ? x.icon : "list", to: x.to, go: () => Co.go(x.to) }));
  const keyOf = (r) => r.key || (r.id ? (r.kind || "") + ":" + r.id : r.to ? "to:" + r.to : "do:" + r.name);
  /* From before others worked here, "Netie" was the address of the room that everyone reads now. */
  const lately = () => recent.filter((x) => !Co.several || x.to !== "messages/netie" || x.name === "Everyone").map((x) => ({ ...x, group: "Used lately" }));
  const open = (r) => {
    const key = keyOf(r), i = recent.findIndex((x) => x.key === key); if (i >= 0) recent.splice(i, 1);
    if (!r.netie && !/^New job/.test(r.name)) { recent.unshift({ ...r, key }); recent.length = Math.min(recent.length, 5); }
    try { localStorage.setItem(KEEP, JSON.stringify(recent.filter((x) => x.to && ADDRESS.test(x.to)).map((x) => ({ key: x.key, name: x.name, more: x.more, kind: x.kind, to: x.to, icon: typeof x.icon === "string" ? x.icon : undefined })))); } catch { /* a private window */ }
    r.go();
  };
  const PAGES = [["today", "Home", "H"], ["messages", "Messages", "M"], ["netie", "Netie", "N"], ["mail", "Mail"], ["calendar", "Calendar"], ["docs", "Docs"], ["tables", "Tables"], ["past", "Past work"], ["films", "Films"], ["north-star", "North star"], ["web", "Online"], ["skills", "Skills"], ["jobs", "Jobs", "J"], ["trail", "Campaigns"], ["vault", "Vault"], ["customers", "Customers", "C"], ["deals", "Deals", "D"], ["plan", "Plan", "P"], ["tasks", "Tasks", "K"], ["numbers", "Numbers", "U"], ["setup", "Set up", "S"], ["activity", "Activity", "A"], ["care", "Care"], ["data", "Your data"]];
  /* Every page in the menu is found by its name, also one that was added after this list was written. */
  const menu = () => [...document.querySelectorAll("#rail a[data-page]")].map((a) => [a.dataset.page, a.querySelector("span")?.textContent.trim() || a.dataset.page]).filter(([p]) => !PAGES.some(([x]) => x === p));
  const WORDS = { data: "your data export privacy delete download gdpr pdpa backup", stock: "stock inventory shelves gudang", apps: "pages tools ship", flows: "workflow steps", computers: "browser", laptop: "my computer pointer" };
  /* Netie is my own chat with it. Where more people work there is the room of everyone beside it. */
  const pages = () => PAGES.flatMap((x) => x[0] !== "netie" ? [x] : [Co.myNetie() !== "messages/netie" || !Co.several ? [Co.myNetie(), x[1], x[2]] : null, Co.several && ["messages/netie", "Everyone"]].filter(Boolean));
  const places = () => [...pages(), ...menu(), ["tools", "More", "O"]].filter(([p]) => Co.pages[p.split("/")[0]] && !document.querySelector(`#rail a[data-page="${p.split("/")[0]}"]`)?.hidden).map(([p, name, k]) => { const own = document.querySelector(`#rail a[data-page="${p}"] span`)?.textContent.trim(); return { group: "Go to", name: own || name, more: Co.menu?.about(p), icon: name === "Everyone" ? "helpers" : p.startsWith("messages/netie") ? "netie" : p === "tools" ? "list" : p, words: `${WORDS[p] || ""} ${name}`, key: k && "G " + k, to: p, go: () => Co.go(p) }; });

  /* What can be done. "rest" is what was typed after the command, and goes into the form. */
  const DO = [["New job", "trail", "new job|job|make a job|make job", (rest) => Co.makeJob ? Co.makeJob(rest) : Co.go("jobs" + (rest ? "?new=" + enc(rest) : ""))], ["New task", "tasks", "new task|task|add task|todo", (rest) => Co.act(() => { const t = Co.readDue(rest); return Co.taskForm(null, { title: t.title || undefined, due_on: t.due_on, due_time: t.due_time }); }), "N"], ["New note", "docs", "new note|note|write a note", (rest) => Co.act(async () => { const d = await Co.api("/docs", { json: { title: rest } }); Co.go("docs/" + d.id); })], ["Record", "meetings", "record|record a meeting|recording", () => Co.go("meetings?record=1")], ["New deal", "deals", "new deal|deal|add deal", (rest) => Co.act(() => Co.dealForm(null, { title: rest || undefined }))], ["New customer", "customers", "new customer|customer|add customer", (rest) => Co.accountForm(null, { name: rest || undefined })],
    ["Make slides", "file", "make slides|slides|deck|powerpoint|presentation", () => Co.act(() => Co.make("deck"))], ["Make a workbook", "file", "make a workbook|workbook|excel|spreadsheet", () => Co.act(() => Co.make("workbook"))], ["Bring in customers from your files", "setup", "bring in customers|import customers", () => Co.act(Co.bringIn)], ["Show the keys", "keys", "keys|shortcuts|keyboard|help", () => Look.showKeys(), "?"]];
  function actions(q) {
    const low = q.toLowerCase();
    return DO.filter(([name]) => (Co.edition !== "personal" || !/deal|customer/i.test(name)) && !(Co.access?.role === "viewer") && !(Co.access && !Co.access.money && /deal/i.test(name))).map(([name, icon, words, go, key]) => {
      if (!q) return { group: "Do", name, icon, key, go: () => go("") };
      const said = words.split("|").sort((a, b) => b.length - a.length).find((w) => low === w || low.startsWith(w + " ")), rest = said ? q.slice(said.length).trim() : "", takes = /^New/.test(name);
      if (said && (!rest || takes)) return { group: "Do", name: rest ? `${name}: ${rest}` : name, icon, key: rest ? "" : key, first: true, go: () => go(rest) };
      return score(name, low) > 0 || (low.length > 1 && words.split("|").some((w) => w.startsWith(low))) ? { group: "Do", name, icon, key, go: () => go("") } : null;
    }).filter(Boolean);
  }
  /* 3 the start of the name, 2 the start of a word, 1 anywhere, 0 not at all. */
  const score = (name, low) => { const n = String(name || "").toLowerCase(); return n.startsWith(low) ? 3 : n.includes(" " + low) ? 2 : n.includes(low) ? 1 : 0; };
  /* What was typed, as a job: the box on Jobs is filled with it, and nothing starts before the plan is seen. */
  const newJob = (q) => ({ group: "New", name: "New job: " + q, icon: "trail", go: () => Co.makeJob ? Co.makeJob(q) : Co.go("jobs?new=" + enc(q)) });
  const ask = (q) => ({ group: "Netie", name: q ? `Ask Netie: ${q.replace(/^ask( netie)?\s*/i, "") || "..."}` : "Ask Netie", netie: true, key: q ? "" : "Ctrl J", go: () => q ? Look.dock.open(q.replace(/^ask( netie)?\s*/i, "")) : Look.dock.open() });

  function lit(name, low) { const i = low ? name.toLowerCase().indexOf(low) : -1; return i < 0 ? [name] : [name.slice(0, i), h("mark", {}, name.slice(i, i + low.length)), name.slice(i + low.length)]; }
  function draw(list, out, input, note, low = "") {
    at = Co.stays(all, at, list, keyOf); all = list; let group = "";
    out.replaceChildren(...all.flatMap((x, i) => { const row = h("div", { class: "finder__o", role: "option", id: "fo" + i, "aria-selected": String(i === at), onclick: () => choose(i), onpointermove: () => { if (at !== i) { at = i; paint(out, input); } } }, x.netie ? Look.face(Look.mood, { size: 18 }) : Look.icon(x.icon), h("span", {}, lit(x.name, low), x.more && h("small", {}, x.more)), x.key ? h("kbd", {}, x.key) : x.kind && h("em", {}, x.kind)); const top = x.group !== group && h("p", { class: "finder__g", role: "presentation" }, group = x.group); return top ? [top, row] : [row]; }), ...(note ? [h("p", { class: "finder__note", role: "status" }, note)] : []));
    paint(out, input, true);
  }
  function paint(out, input, top) { [...out.querySelectorAll("[role=option]")].forEach((li, i) => { li.setAttribute("aria-selected", String(i === at)); if (i === at && !(top && !at)) li.scrollIntoView({ block: "nearest" }); }); if (all.length) input.setAttribute("aria-activedescendant", "fo" + at); else input.removeAttribute("aria-activedescendant"); }
  function choose(i) { const x = all[i]; if (!x) return; box.close(); x.id || x.to ? open(x) : x.go(); }
  /* What this browser knows is drawn at once; the records of the server come after a short pause in typing. */
  function search(q, out, input) {
    const me = ++run, low = q.toLowerCase(), end_ = () => { busy = false; if (wants) { wants = false; choose(at); } }; at = 0; clearTimeout(timer);
    if (!q) { busy = false; return draw([...lately(), ask(""), ...actions(""), ...places()], out, input); }
    const used = lately().filter((x) => score(x.name, low)), seen = new Set(used.map((x) => x.key));
    const acts = actions(q), first = acts.filter((x) => x.first), pages = places().filter((x) => !seen.has("to:" + x.to) && (score(x.name, low) || (low.length > 2 && score(x.words, low) > 1))), near = [...first, ...used, ...pages, ...acts.filter((x) => !x.first)], extra = Look.COMMANDS.flatMap((fn) => { try { return (fn(q) || []).map((x) => ({ group: "Do", ...x })); } catch { return []; } }), own = extra.filter((x) => !x.last), late = extra.filter((x) => x.last);   /* "last": a wider search comes under what was found, so Enter opens the record */
    const wantsNetie = /^ask\b/i.test(q) || /\?$/.test(q), end = [...late, ask(q)], job = newJob(q), task = !first.length && actions("").find((x) => x.name === "New task"), shown = acts.find((x) => x.name === "New task");
    /* "New task: <words>" stands under New job, unless a command was typed (it is then the first line itself). */
    const job2 = [job, ...(task ? [{ ...task, group: "New", name: "New task: " + q, key: "", go: DO[1][3].bind(null, q) }] : [])];
    /* "New job" is first when nothing fits better: no command was typed, and no name starts with the words. */
    const build = (found) => { const fits = first.length > 0 || [...used, ...pages, ...found].some((x) => score(x.name, low) === 3); const rest = near.filter((x) => !task || x !== shown); return wantsNetie ? [end.at(-1), ...late, ...rest, ...own, ...found, ...job2] : fits ? [...rest, ...own, ...found, ...job2, ...end] : [...job2, ...rest, ...own, ...found, ...end]; };
    draw(build([]), out, input, "Searching your records", low); if (first.length || wantsNetie) end_();
    timer = setTimeout(() => records(q, me, low, build, out, input, near, own, end_), 120);
  }
  async function records(q, me, low, build, out, input, near, own, end_) {
    let lost = false; const none = (e) => { if (e.status === 0) throw e; if (![403, 404].includes(e.status)) lost = true; return []; }, get = (k) => Co.list(k, { q, limit: 6 }).catch(none), seen = new Set(recent.map((x) => x.key));
    try {
      const [acc, people, deals, tasks, helpers, files, jobs] = await Promise.all([get("accounts"), get("people"), get("deals"), get("tasks"), Co.helpers(), Co.api("/outputs/files").then((x) => Co.rows(x, "files")).catch(none), Co.api("/jobs" + Co.qs({ q })).then((x) => Co.rows(x, "jobs")).catch(none), Co.accounts().catch(() => [])]); if (me !== run) return;
      const found = [...acc.map((a) => ({ id: a.id, name: a.name, more: a.phone, kind: "Customer", icon: "customers", to: "customers/" + enc(a.id), go: () => Co.go("customers/" + enc(a.id)) })), ...people.map((p) => ({ id: p.id, name: p.name, more: Co.nameOf(p.account_id), kind: "Person", icon: "person", to: "customers/" + enc(p.account_id), go: () => Co.go("customers/" + enc(p.account_id)) })), ...deals.map((d) => ({ id: d.id, name: Co.title(d), more: [Co.nameOf(d.account_id), Co.money(d.amount, d.currency)].filter(Boolean).join(", "), kind: "Deal", icon: "deals", go: () => Co.act(async () => Co.dealForm(await Co.api("/company/deals/" + enc(d.id)))) })), ...tasks.map((t) => ({ id: t.id, name: Co.title(t), more: [Co.shortId(t), Co.word(Co.STATUS, t.status)].filter(Boolean).join(", "), kind: "Task", icon: "tasks", go: () => Co.act(async () => Co.taskForm(await Co.api("/company/tasks/" + enc(t.id)))) })),
        ...jobs.filter((j) => j && j.id && (j.title || j.goal)).slice(0, 6).map((j) => ({ id: j.id, name: j.title || j.goal, more: j.now || "", kind: "Job", icon: "trail", to: "jobs/" + enc(j.id), go: () => Co.go("jobs/" + enc(j.id)) })),
        ...helpers.filter((b) => score(b.name, low)).map((b) => ({ id: b.id, name: b.name, kind: "Chat", icon: Look.who(b, { size: 20 }), to: "messages/" + enc(b.id), go: () => Co.go("messages/" + enc(b.id)) })), ...files.filter((f) => score(f.name, low)).slice(0, 5).map((f) => ({ id: f.id, name: f.name, kind: "File", icon: "file", go: () => { const a = h("a", { href: "/crew/outputs/files/" + enc(f.id), download: "" }); document.body.append(a); a.click(); a.remove(); } }))].filter((x) => !seen.has(keyOf(x))).map((x) => ({ ...x, group: "Your records" })).sort((a, b) => score(b.name, low) - score(a.name, low));
      draw(build(found), out, input, lost ? "Some of your records could not be read just now." : near.length || own.length || found.length ? "" : `Nothing is called "${q}" yet.`, low); end_();
    } catch (e) { if (me === run) { draw(build([]), out, input, e.message, low); busy = false; wants = false; } }
  }
  Co.find = () => {
    if (box.open) return box.close(); if (document.querySelector("dialog[open]") || document.body.classList.contains("no-company")) return;
    const out = h("div", { role: "listbox", id: "finderList", class: "finder__list", "aria-label": "Results" }), input = h("input", { type: "text", role: "combobox", "aria-expanded": "true", "aria-controls": "finderList", "aria-label": "Search", placeholder: Co.edition === "personal" ? "Search or type a task" : "Search customers, or type a task", autocomplete: "off", spellcheck: "false", oninput: () => { busy = true; wants = false; search(input.value.trim(), out, input); },
      onkeydown: (e) => { if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); if (all.length) { at = (at + (e.key === "ArrowDown" ? 1 : -1) + all.length) % all.length; paint(out, input); } } else if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); if (busy) wants = true; else choose(at); } } });
    box.replaceChildren(h("div", { class: "finder__top" }, Look.icon("find"), input, h("button", { type: "button", class: "icon", "aria-label": "Close", onclick: () => box.close() }, Look.icon("close"))), out); const f = document.getElementById("railFind").getBoundingClientRect(), s = box.style, phone = innerWidth <= 760; s.setProperty("--fw", f.width + "px"); s.setProperty("--fy", Math.max(6, f.top - 6) + "px"); s.setProperty("--fl", (phone ? 8 : f.left) + "px"); search("", out, input); box.showModal(); input.focus();
  };
  box.addEventListener("click", (e) => { if (e.target === box) { const r = box.getBoundingClientRect(); if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) box.close(); } });
})();

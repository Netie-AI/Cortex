"use strict";
/* Today, inside Tasks: what is late, due and blocked, at most three picked for the day, the steps of a task, and a short look back. */
(() => {
  const { h, btn, api } = Co;
  const parse = (text) => String(text || "").split("\n").filter((l) => l.trim()).map((l) => { const m = /^\[( |x)\] ?(.*)$/.exec(l); return m ? { done: m[1] === "x", text: m[2] } : { done: false, text: l.trim() }; });
  const said = (t) => { const s = parse(t.steps); return s.length ? `${s.filter((x) => x.done).length} of ${s.length} steps` : ""; };

  /* ---- breaking a task into steps ---- */
  function steps(task) {
    const box = document.getElementById("coBox"), err = h("p", { class: "err", role: "alert" }), body = h("div", {});
    let t = task, list = parse(t.steps);
    const keep = async () => {
      try {
        const done = list.filter((x) => x.done).length;
        const res = await api("/company/tasks/" + encodeURIComponent(t.id), { method: "PATCH", json: { steps: list.map((x) => `[${x.done ? "x" : " "}] ${x.text}`).join("\n"), progress: list.length ? Math.round(done * 100 / list.length) : 0, version: t.version } });
        t = { ...t, ...res }; Object.assign(task, res); err.textContent = "";
      } catch (e) { err.textContent = e.message; if (e.status === 409) { t = await api("/company/tasks/" + encodeURIComponent(t.id)); list = parse(t.steps); } }
      draw();
    };
    const add = h("input", { class: "input", maxlength: "200", placeholder: "Add a step, then press Enter", "aria-label": "Add a step", enterkeyhint: "done" });
    function draw() {
      const done = list.filter((x) => x.done).length;
      body.replaceChildren(...[list.length > 0 && h("p", { class: "dy-bar" }, h("progress", { max: list.length, value: done, "aria-label": "Steps done" }), h("small", {}, `${done} of ${list.length}`)),
        h("ul", { class: "dy-steps" }, list.map((s, i) => h("li", {}, h("label", {}, h("input", { type: "checkbox", class: "check", checked: s.done, onchange: (e) => { s.done = e.target.checked; keep(); } }), h("span", {}, s.text)), h("button", { type: "button", class: "icon", "aria-label": "Take out: " + s.text, onclick: () => { list.splice(i, 1); keep(); } }, Look.icon("close")))))].filter(Boolean));
    }
    box.replaceChildren(h("form", { method: "dialog", onsubmit: (e) => { e.preventDefault(); const v = add.value.replace(/\s+/g, " ").trim(); if (!v) return; list.push({ done: false, text: v }); add.value = ""; keep(); add.focus(); } },
      h("h2", {}, "Steps: " + Co.title(t)), body, add, err, h("div", { class: "box__do" }, btn("Close", () => box.close(), { class: "btn--main" }))));
    box.addEventListener("close", () => Co.refresh(), { once: true });
    draw(); box.showModal(); add.focus();
  }

  /* ---- the day ---- */
  const localDay = (s) => { const d = Co.stamp(s); return d ? Co.iso(d) : ""; };
  function view(el, all, d, r) {
    const mine = (t) => d.mine.includes(String(t.owner || "").toLowerCase()), byId = new Map(all.map((t) => [t.id, t]));
    const open = all.filter((t) => t.status !== "done" && mine(t)), three = d.three.map((id) => byId.get(id)).filter(Boolean);
    const waits = (t) => [].concat(t.blocked_by || []).filter((id) => byId.get(id) && byId.get(id).status !== "done");
    const late = open.filter((t) => t.due_on && Co.daysFrom(t.due_on) < 0), due = open.filter((t) => Co.daysFrom(t.due_on) === 0), blocked = open.filter((t) => t.status === "waiting" || waits(t).length);
    const keepThree = (ids) => Co.act(async () => { await api("/day", { method: "PUT", json: { day: d.day, three: ids } }); await Co.refresh(); });
    const pick = (t) => keepThree([...three.map((x) => x.id), t.id]);
    const row = (t, extra) => h("li", { class: "dy-row" + (t.status === "done" ? " is-done" : ""), "data-id": t.id, "data-m": "d" + t.id },
      Co.dot(t, () => Co.setStatus(t, t.status === "done" ? "todo" : "done")),
      h("div", { class: "dy-t" }, h("button", { type: "button", class: "plain name", "data-row": t.id, "data-k": "d" + t.id, onclick: () => Co.act(() => Co.taskForm(t)) }, Co.title(t)),
        h("small", {}, [Co.shortId(t), Co.due(t.due_on).text, said(t)].filter(Boolean).join(", "), waits(t).length > 0 && [", blocked by ", waits(t).map((w) => Co.chip("tasks/" + w, { label: w }))])),
      extra, Co.moreBtn(Co.title(t), () => { const m = Co.taskMenu(t); m.splice(1, 0, { text: "Break into steps", icon: "list", run: () => steps(t) }); return m; }));
    const picker = (t) => !three.includes(t) && three.length < 3 && btn("Pick for today", () => pick(t), { class: "btn--small btn--quiet" });
    const part = (head, list, none) => Co.section([head, list.length], null, list.length ? h("ul", { class: "dy-list" }, list.map((t) => row(t, picker(t)))) : h("p", { class: "mute" }, none));
    const choose = (e) => { const rank = (t) => late.includes(t) ? 0 : due.includes(t) ? 1 : 2, rest = open.filter((t) => !three.includes(t)).sort((a, b) => rank(a) - rank(b)).slice(0, 40); Look.menu(e.currentTarget, rest.length ? rest.map((t) => ({ text: Co.title(t), run: () => pick(t) })) : [{ text: "No open task to pick. Add one above.", off: true }], { title: "Pick for today" }); };
    el.append(Co.section("Today's three", "At most three things that would make today a good day.",
      three.length > 0 && h("ul", { class: "dy-list dy-three" }, three.map((t) => row(t, btn("Take out", () => keepThree(three.filter((x) => x !== t).map((x) => x.id)), { class: "btn--small btn--quiet" })))),
      three.length < 3 && btn(three.length ? "Pick another" : "Pick the first", choose)),
      part("Late", late, "Nothing is late."), part("Due today", due, "Nothing is due today."), part("Blocked", blocked, "Nothing is waiting on something else."));
    const done = all.filter((t) => t.status === "done" && mine(t) && localDay(t.updated_at) === d.day), rest = [...new Set([...three.filter((t) => t.status !== "done"), ...late, ...due])].filter((t) => !(Co.daysFrom(t.due_on) > 0));   /* what already waits for a later day is left there */
    if (!r.q.get("review")) { el.append(btn("Look back at today", () => { Co.setQuery({ review: "1" }); Co.redraw(); }, { class: "dy-look" })); return; }
    const tomorrow = () => Co.act(() => Co.saveAll("tasks", rest, { due_on: Co.plusDays(1) }, (n) => `${Co.some(n, "task")} moved to tomorrow`));
    el.append(h("section", { class: "part dy-review", "aria-label": "Evening review" }, h("h2", {}, "Looking back at today"),
      h("p", {}, done.length ? `${Co.some(done.length, "thing")} done today.` : "Nothing is ticked off yet today."), done.length > 0 && h("ul", { class: "dy-done" }, done.map((t) => h("li", {}, Co.title(t)))),
      rest.length ? [h("p", {}, `${Co.some(rest.length, "task")} still open: ${rest.map((t) => Co.title(t)).join("; ")}.`), btn("Move the rest to tomorrow", tomorrow, { class: "btn--main" })] : h("p", { class: "mute" }, "Nothing is left over. Good evening.")));
  }
  Co.dayView = view; Co.breakSteps = steps; Co.stepsSaid = said;

  /* ---- at its time a task is told. In the app always; by the device's own notice too when the app is open behind other things ---- */
  const two = (n) => String(n).padStart(2, "0"), clockNow = () => `${two(new Date().getHours())}:${two(new Date().getMinutes())}`;
  const keyOf = (t) => `netie:told:${t.id}:${t.due_on} ${t.due_time}`;
  const told = (k, set) => { try { if (set) localStorage.setItem(k, "1"); return !!localStorage.getItem(k); } catch { return false; /* a private window */ } };
  let shown = null;
  async function remind() {
    let all; try { all = await Co.api("/company/tasks"); } catch { return; }
    const list = Array.isArray(all) ? all : all.items || all.tasks || [], today = Co.iso(), now = clockNow();
    const due = (t) => t.due_time && t.status !== "done" && t.due_on && (t.due_on < today || (t.due_on === today && t.due_time <= now));
    if (shown && !list.some((t) => due(t) && keyOf(t) === shown.key)) { shown.el.remove(); shown = null; }
    const t = !shown && list.find((x) => due(x) && !told(keyOf(x)) && ["me", "person", "", null, undefined, Co.me?.name].includes(x.owner)); if (!t) return;
    const key = keyOf(t), end = () => { told(key, true); shown?.el.remove(); shown = null; };
    const move = (fields, done) => Co.act(async () => { end(); await Co.quick("tasks", t, fields, done); remind(); });
    const later = () => { const d = new Date(Date.now() + 36e5); return move({ due_on: Co.iso(d), due_time: `${two(d.getHours())}:${two(d.getMinutes())}` }, "You will be told in an hour"); };
    const el = h("section", { class: "remind", role: "alertdialog", "aria-label": "Reminder: " + Co.title(t) }, h("p", {}, h("b", {}, Co.title(t)), h("small", {}, `${t.due_on === today ? "Today" : Co.niceDay(t.due_on)}, ${t.due_time}`)),
      h("div", {}, btn("Done", () => { end(); Co.setStatus(t, "done"); }, { class: "btn--main" }), btn("In an hour", later), btn("Tomorrow", () => move({ due_on: Co.plusDays(1) }, "You will be told tomorrow"))));
    shown = { el, key }; document.body.append(el);
    if (document.hidden && globalThis.Notification?.permission === "granted") navigator.serviceWorker?.ready.then((r) => r.showNotification(Co.title(t), { body: "It is time", tag: key })).catch(() => {});
  }
  /* The device is asked only when the person first sets a time. */
  Co.askToTell = (fields) => {
    if (!fields?.due_time) return;
    const phone = /iPhone|iPad|iPod/.test(navigator.userAgent) && !matchMedia("(display-mode: standalone)").matches;
    if (phone) setTimeout(() => Co.said("On an iPhone, add Netie to the Home Screen first, to be told when it is shut"), 1200);
    else if (globalThis.Notification?.permission === "default") Notification.requestPermission().catch(() => {});
  };
  Co.remind = remind; setInterval(remind, 20000); document.addEventListener("visibilitychange", () => remind()); addEventListener("hashchange", () => remind()); setTimeout(remind, 1500);
})();

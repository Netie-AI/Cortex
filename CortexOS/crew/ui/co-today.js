"use strict";
/* Today: what needs you, what is ready, the day's work, four figures and what changed since yesterday. */
(() => {
  const { h, btn, link, api, rows, section } = Co;
  const pick = (t, ...names) => names.map((n) => t?.[n]).find(Array.isArray) || [];
  const read = () => api("/company/today" + Co.qs({ me: "me", tz: Intl.DateTimeFormat().resolvedOptions().timeZone }));
  /* The server sends the first rows of a long list and the true count beside them. ``total`` is that count. */
  const counted = (t, key, ...names) => { const xs = pick(t, ...names), n = t?.counts?.[key]; xs.total = Number.isInteger(n) ? Math.max(n, xs.length) : xs.length; return xs; };
  const parts = (t) => ({ late: counted(t, "overdue", "overdue"), today: counted(t, "due_today", "due_today"), waiting: counted(t, "waiting_on_me", "waiting_on_me", "waiting"), stuck: counted(t, "deals_no_next_step", "deals_no_next_step", "no_next_step", "deals_without_next_step", "deals") });

  /* The full approval, every step of it, stays in the helper's own chat. Here is only that one waits. */
  async function approvals() {
    const waiting = (await Co.helpers()).filter((b) => b.needs_you);
    const lists = await Promise.all(waiting.map(async (b) => { try { return rows(await api("/confirms?space_id=" + encodeURIComponent(b.id))).filter((c) => !c.status || c.status === "pending").map((c) => ({ ...c, bot: b })); } catch { return [{ bot: b }]; } }));
    return lists.flat();
  }
  const ASK = { pointer_act: "wants to use your computer", desktop_do: "wants to use your computer", web_fetch: "wants to open a web page" };
  const asks = (c) => ASK[String(c.tool || "").split(".").pop()] || "is waiting for your yes";
  Co.today = async () => { const t = await read(), p = parts(t), ids = [...new Set([...p.late, ...p.today, ...p.waiting, ...p.stuck].map((x) => x.id))], asked = await approvals(), out = [...ids, ...asked]; out.total = Math.max(ids.length, t.count || 0) + asked.length; return out; };

  /* ---- rows ---- */
  const dueCell = (d) => d.text && h("span", { class: "r__cell" + (d.late ? " late" : "") }, d.text);
  Co.taskLine = (t) => h("li", { class: "r" + (t.status === "done" ? " is-done" : ""), "data-m": "t" + t.id, "data-id": t.id }, Co.dot(t, () => Co.setStatus(t, t.status === "done" ? "todo" : "done")),
    h("div", {}, h("button", { type: "button", class: "plain name", "data-k": "t" + t.id, "data-row": t.id, onclick: () => Co.act(() => Co.taskForm(t)) }, Co.title(t)), h("span", { class: "r__m" }, [Co.shortId(t), !Co.route().id && Co.nameOf(t.account_id), t.owner && t.owner !== "me" && Co.who(t.owner) + (Co.isHelper(t.owner) ? " (helper)" : "")].filter(Boolean).join(", "))), dueCell(t.status === "done" ? { text: "Done" } : Co.due(t.due_on)));
  const nextStep = (d) => Co.form({ title: "Next step: " + Co.title(d), ok: "Save next step", fields: [{ name: "next_step", label: "What happens next", required: true, placeholder: "Send the revised quote" }, { name: "next_on", label: "When", type: "date", value: Co.plusDays(1) }], submit: (f) => Co.save("deals", d, Co.orNull(f), "Next step saved") });
  Co.nextStep = nextStep;
  const dealLine = (d, due) => h("li", { class: "r", "data-m": "d" + d.id, "data-id": d.id, "data-deal": "1" }, Look.icon("deals"),
    h("div", {}, h("button", { type: "button", class: "plain name", "data-k": "d" + d.id, "data-row": d.id, onclick: () => Co.act(() => Co.dealForm(d)) }, due && d.next_step ? d.next_step : Co.title(d)), h("span", { class: "r__m" }, [due && d.next_step ? Co.title(d) : "", Co.nameOf(d.account_id), Co.money(d.amount, d.currency), !due && Co.word(Co.STAGES, d.stage)].filter(Boolean).join(", "))),
    due ? dueCell(due) : btn("Set next step", () => Co.act(() => nextStep(d)), { class: "btn--small", "aria-label": "Set next step: " + Co.title(d) }));

  /* A long list shows its first rows and opens in place. */
  const opened = new Set(), CAP = 6;
  function list(name, note, xs, line) {
    const all = opened.has(name), n = (x) => x.toLocaleString("en-GB"), cut = xs.total > xs.length, el = section([name, xs.total], note, h("ul", { class: "rows", "aria-label": name }, (all ? xs : xs.slice(0, CAP)).map(line)), all && cut && h("p", { class: "mute small" }, `These are the first ${n(xs.length)} of ${n(xs.total)}. `, link("See them all", xs === data?.p.stuck ? "#/deals" : "#/tasks")), xs.length > CAP && btn(all ? "Show fewer" : cut ? `Show the first ${n(xs.length)} of ${n(xs.total)}` : `Show all ${n(xs.length)}`, () => { all ? opened.delete(name) : opened.add(name); Co.redraw(); }, { class: "btn--small btn--quiet", "data-k": "all" + name }));
    el.dataset.part = name; return el;
  }

  /* ---- the first line: the day in one sentence, each part of it leads to its list ---- */
  function brief(d) {
    const p = d.p, hour = new Date().getHours(), jump = (name, text, cls) => h("a", { href: "#/today", class: cls, onclick: (e) => { e.preventDefault(); const el = document.querySelector(`[data-part="${name}"]`); if (!el) return; el.scrollIntoView({ behavior: Look.calm() ? "auto" : "smooth", block: "nearest" }); el.classList.remove("is-lit"); void el.offsetWidth; el.classList.add("is-lit"); el.querySelector("[data-row],a,button")?.focus({ preventScroll: true }); } }, text);
    const say = [d.waiting.length && [jump("Needs your yes", Co.some(d.waiting.length, "request"), "ask-ink"), d.waiting.length === 1 ? " needs your yes" : " need your yes"], p.late.total && [jump("Late", Co.some(p.late.total, "thing"), "late"), p.late.total === 1 ? " is late" : " are late"], p.today.total && [jump("Today", String(p.today.total)), p.today.total === 1 ? " is due today" : " are due today"], p.waiting.total && [jump("Waiting on you", String(p.waiting.total)), p.waiting.total === 1 ? " waits on you" : " wait on you"], p.stuck.total && [jump("Deals with no next step", Co.some(p.stuck.total, "deal")), p.stuck.total === 1 ? " has no next step" : " have no next step"]].filter(Boolean);
    const line = say.flatMap((x, i) => [i === 0 ? "" : i === say.length - 1 ? " and " : ", ", x]);
    return h("header", { class: "brief" }, h("h1", {}, h("span", {}, `Good ${hour < 12 ? "morning" : hour < 18 ? "afternoon" : "evening"}. It is ${new Date().toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" })}. `), say.length ? [line, "."] : d.isNew ? "Let us set up your company." : d.hero ? "Netie has something ready for you." : d.points?.length ? `${Co.some(d.points.length, "thing")} stand${d.points.length === 1 ? "s" : ""} out.` : "Nothing is waiting for you."),
      h("div", { class: "acts" }, btn("New deal", () => Co.act(() => Co.dealForm(null))), btn("New task", () => Co.act(() => Co.taskForm(null)), { class: d.hero || d.isNew ? "" : "btn--main" })));
  }

  /* ---- four figures. They come a moment later than the page and keep their place ---- */
  /* The last 12 months or weeks as one thin line, for the figures that have them. */
  function spark(xs) {
    if (!xs || xs.length < 3) return null; const lo = Math.min(...xs), hi = Math.max(...xs), at = xs.map((v, i) => [2 + i * 98 / (xs.length - 1), 28 - (v - lo) / (hi - lo || 1) * 24]);
    return Co.svg("svg", { class: "spark", viewBox: "0 0 104 32", "aria-hidden": "true" }, Co.svg("path", { d: "M" + at.map((p) => p.map((n) => n.toFixed(1)).join(" ")).join("L") }), Co.svg("circle", { cx: at.at(-1)[0].toFixed(1), cy: at.at(-1)[1].toFixed(1), r: 2.6 }));
  }
  let figs = null, figsAt = 0;
  function figures() {
    const box = h("div", { class: "figs", "aria-label": "Figures", role: "group" });
    const put = () => box.replaceChildren(...(figs.length ? figs.map((f) => h("a", { class: "fig", href: "#/numbers?figure=" + encodeURIComponent(f.tile.id), "data-k": "fig" + f.title }, h("h2", { title: f.title }, f.title), h("div", { class: "fig__s" }, Look.tally(h("p", { class: "fig__v" }), f.title, f.value), spark(f.line)), h("p", { class: "fig__n" }, f.note || f.when))) : [h("p", { class: "figs__none mute" }, "Sales, money owed and orders show here once your files are in. ", link("Set up", "#/setup"))]));
    if (figs) put(); else box.replaceChildren(...[0, 1, 2, 3].map(() => h("div", { class: "fig" }, h("div", { class: "bone" }), h("div", { class: "bone" }))));
    if (!figs || Date.now() - figsAt > 60000) api("/company/numbers").then((v) => Co.topFigures(v), () => []).then((f) => { figs = f; figsAt = Date.now(); put(); });
    return box;
  }

  /* ---- since yesterday: changes people made and work helpers did, newest first ---- */
  function since(d) {
    if (!d.log && !d.past) return h("p", { class: "mute" }, "What changed could not be read just now.");
    const from = Co.day(Co.plusDays(-1)), own = /^(create|update|delete|undo|import)$/;
    const all = [...(d.past || []).filter((x) => Co.at(x) >= from && !x.undone_by && x.action !== "undo").map((x) => ({ at: Co.at(x), who: x.who, text: Co.changeText(x) })), ...(d.log || []).filter((x) => Co.isHelper(x.who) && !own.test(x.action)).map((x) => ({ at: Co.at(x), who: x.who, text: Co.didText(x), bad: /^Not done/.test(Co.didText(x)) }))].sort((a, b) => b.at - a.at);
    if (!all.length) return h("p", { class: "mute" }, "Nothing has changed since yesterday.");
    return [h("ul", { class: "since" }, all.slice(0, 8).map((x) => h("li", { class: x.bad ? "is-bad" : null }, x.text, h("small", {}, `${Co.who(x.who) || "Someone"}, ${Co.iso(x.at) === Co.iso() ? "" : "yesterday "}${Co.clock(x.at)}`)))), h("a", { href: "#/activity?days=1", class: "btn btn--small" }, all.length > 8 && (d.log || []).length < 200 && (d.past || []).length < 200 ? `See all ${all.length} changes` : "See all activity")];
  }

  let data = null;
  function draw(el) {
    const d = data, p = d.p;
    const top = d.isNew ? null : Look.hero(); d.hero = !!top; el.append(brief(d));
    if (d.isNew) { el.append(h("div", { class: "blank" }, Look.face("still", { size: 72 }), h("h2", {}, "Start with the files you already have"), h("p", { class: "mute" }, "Drop in your customer list, invoices or price list. Netie cleans them, shows you what it kept, and then you can ask questions about them."), h("div", { class: "acts" }, link("Set up", "#/setup", "btn btn--main"), btn("Add a customer by hand", () => Co.act(() => Co.accountForm(null)))))); return; }
    Co.add(el, [top, figures()]);
    const main = h("div"), side = h("aside", {}, section("Since yesterday", "", since(d))), ready = Look.slot("today-ready")?.();
    if (ready) main.append(ready);
    if (d.waiting.length) { const s = section("Needs your yes", "", d.waiting.map((c) => h("div", { class: "ready", "data-m": "c" + (c.id || c.bot.id) }, Look.face("ready", { size: 30 }), h("div", {}, h("b", {}, `${c.bot.name} ${asks(c)}`), h("small", {}, [c.args?.url, Co.at(c) && "asked at " + Co.clock(Co.at(c))].filter(Boolean).join(", "))), link("Look and answer", "#/helpers/" + encodeURIComponent(c.bot.id), "btn btn--ask")))); s.dataset.part = "Needs your yes"; main.append(s); }
    const line = (t) => t.kind === "deals" ? dealLine(t, Co.due(t.next_on)) : Co.taskLine(t);
    if (p.late.length) main.append(list("Late", "", p.late, line));
    if (p.today.length) main.append(list("Today", "", p.today, line));
    if (p.waiting.length) main.append(list("Waiting on you", "Someone cannot carry on until you do your part.", p.waiting, line));
    if (p.stuck.length) main.append(list("Deals with no next step", "Decide what happens next, so these do not go cold.", p.stuck, (x) => dealLine(x)));
    const stand = !d.n && Co.standOut?.(d.points || []); if (stand) main.append(stand);
    if (!d.n && !ready && !stand) main.append(h("div", { class: "blank" }, Look.face("still", { size: 40 }), h("h2", {}, "You are up to date"), h("p", { class: "mute" }, "Late work, today's work and anything a helper needs from you will show here."), link("Plan the week", "#/tasks", "btn")));
    const byId = new Map([...p.late, ...p.today, ...p.waiting, ...p.stuck].map((x) => [String(x.id), x]));
    Look.onMenu(main, (row) => { const x = byId.get(row.dataset.id); return x && (row.dataset.deal ? Co.dealMenu(x) : Co.taskMenu(x)); }, ".r");
    el.append(h("div", { class: "desk" }, main, side));
  }

  Co.page("today", { title: "Today", icon: "today", draw, async render(el) {
    const from = Co.day(Co.plusDays(-1)).toISOString();
    const [raw, waiting, log, past, acc] = await Promise.all([read(), approvals(), api("/activity" + Co.qs({ since: from, limit: 200 })).then((r) => rows(r, "entries", "activity"), () => null), api("/company/history?limit=200").then((r) => rows(r, "history"), () => null), Co.accounts().catch(() => [])]);
    const p = parts(raw), n = p.late.length + p.today.length + p.waiting.length + p.stuck.length + waiting.length; let points = [];
    /* A company with figures but no customers yet is not new. */
    if (!n) { const v = await api("/company/numbers").catch(() => null); if (v) { figs = Co.topFigures(v); figsAt = Date.now(); points = (v.insights?.points || []).slice(0, 3); } }
    data = { p, n, waiting, log, past, points, isNew: !n && !acc.length && !figs?.length }; draw(el);
  } });
})();

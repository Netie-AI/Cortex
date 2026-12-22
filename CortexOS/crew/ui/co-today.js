"use strict";
/* Today: what needs you, approvals waiting, and what helpers did since yesterday. */
(() => {
  const { h, btn, link, api, rows, book, entry, section } = Co;
  const pick = (t, ...names) => names.map((n) => t?.[n]).find(Array.isArray) || [];
  const read = () => api("/company/today" + Co.qs({ me: "me", tz: Intl.DateTimeFormat().resolvedOptions().timeZone }));
  const parts = (t) => ({ late: pick(t, "overdue"), today: pick(t, "due_today"), waiting: pick(t, "waiting_on_me", "waiting"), stuck: pick(t, "deals_no_next_step", "no_next_step", "deals_without_next_step", "deals") });

  /* The full approval, every step of it, stays in the helper's own chat. Here is only that one waits. */
  async function approvals() {
    const waiting = (await Co.helpers()).filter((b) => b.needs_you);
    const lists = await Promise.all(waiting.map(async (b) => { try { return rows(await api("/confirms?space_id=" + encodeURIComponent(b.id))).filter((c) => !c.status || c.status === "pending").map((c) => ({ ...c, bot: b })); } catch { return [{ bot: b }]; } }));
    return lists.flat();
  }
  const ASK = { pointer_act: "wants to use your computer", desktop_do: "wants to use your computer", web_fetch: "wants to open a web page" };
  const asks = (c) => ASK[String(c.tool || "").split(".").pop()] || "is waiting for your yes";

  Co.taskEntry = (t, side) => {
    const d = Co.due(t.due_on), about = [Co.nameOf(t.account_id), t.owner && Co.who(t.owner) + (Co.isHelper(t.owner) ? " (helper)" : "")].filter(Boolean).join(", ");
    return entry(h("span", { class: d.late && t.status !== "done" ? "late" : "" }, t.status === "done" ? "Done" : d.text || "No date"), [h("button", { type: "button", class: "plain name", "data-k": "t" + t.id, onclick: () => Co.act(() => Co.taskForm(t)) }, Co.title(t)), h("small", {}, h("span", { class: "sid" }, Co.shortId(t)), about)],
      side ?? (t.status !== "done" && btn("Done", () => Co.act(async () => { await Co.save("tasks", t, { status: "done" }, `${Co.shortId(t)} done`); await Co.refresh(); }), { "aria-label": "Mark done: " + Co.title(t) })));
  };
  Co.today = async () => { const p = parts(await read()); return [...new Set([...p.late, ...p.today, ...p.waiting, ...p.stuck].map((x) => x.id)), ...(await approvals())]; };

  Co.page("today", { title: "Today", async render(el) {
    const since = Co.day(Co.plusDays(-1)).toISOString();
    const [raw, waiting, log, acc] = await Promise.all([read(), approvals(), api("/activity" + Co.qs({ since, limit: 200 })).then((r) => rows(r, "entries", "activity"), () => null), Co.accounts().catch(() => [])]);
    const p = parts(raw), n = p.late.length + p.today.length + p.waiting.length + p.stuck.length + waiting.length, did = log && log.filter((x) => Co.isHelper(x.who));
    const say = [p.late.length && `${Co.some(p.late.length, "thing is", "things are")} late`, p.today.length && `${p.today.length} due today`, waiting.length && `${Co.some(waiting.length, "helper request needs", "helper requests need")} your yes`, p.waiting.length && `${p.waiting.length} waiting on you`, p.stuck.length && `${Co.some(p.stuck.length, "deal has", "deals have")} no next step`].filter(Boolean);
    const lead = say.length ? (say.length > 1 ? say.slice(0, -1).join(", ") + " and " + say.at(-1) : say[0]) + "." : "Nothing is waiting for you.";
    Co.add(el, [Co.head(new Date().toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" }), lead, btn("New deal", () => Co.act(() => Co.dealForm(null))), btn("New task", () => Co.act(() => Co.taskForm(null)), { class: "btn--main" }))]);
    if (!n && !acc.length) { el.append(Co.empty("Start with the files you already have", "Drop in your customer list, invoices or price list. Netie Crew cleans them, shows you what it kept, and then you can ask questions about them.", link("Set up", "#/setup", "btn btn--main"), btn("Add a customer by hand", () => Co.act(() => Co.accountForm(null))))); return; }
    if (waiting.length) el.append(section("Waiting for your yes", "", book("Waiting for your yes", waiting.map((c) => entry(Co.clock(Co.at(c)) || "Now", [h("b", {}, c.bot.name), " ", asks(c)], link("Look and answer", "#/helpers/" + encodeURIComponent(c.bot.id), "btn btn--ask"), "entry--ask")))));
    const late = p.late.concat(p.today); if (late.length) el.append(section("Late and due today", "", book("Late and due today", late.map((t) => t.kind === "deals" ? dealEntry(t, Co.due(t.next_on)) : Co.taskEntry(t)))));
    if (p.waiting.length) el.append(section("Waiting on you", "Someone cannot carry on until you do your part.", book("Waiting on you", p.waiting.map((t) => Co.taskEntry(t)))));
    if (p.stuck.length) el.append(section("Deals with no next step", "Decide what happens next, so these do not go cold.", book("Deals with no next step", p.stuck.map((d) => dealEntry(d)))));
    if (!n) el.append(Co.empty("You are up to date", "Late work, today's work and anything a helper needs from you will show here."));
    const by = new Map(); for (const x of did || []) by.set(x.who, [...(by.get(x.who) || []), x]);
    el.append(section("What helpers did since yesterday", "", !did ? h("p", { class: "mute" }, "The activity log could not be read just now.") : !by.size ? h("p", { class: "mute" }, "No helper has done anything since yesterday.") : book("What helpers did", [...by].map(([w, xs]) => entry(Co.clock(Co.at(xs.reduce((a, b) => Co.at(a) > Co.at(b) ? a : b))), [h("b", {}, Co.who(w)), h("ul", { class: "did" }, xs.slice(0, 4).map((x) => h("li", {}, Co.didText(x)))), xs.length > 4 && link(`and ${xs.length - 4} more`, "#/activity?who=" + encodeURIComponent(w))], null)))));
  } });
  const dealEntry = (d, due) => entry(due ? h("span", { class: due.late ? "late" : "" }, due.text) : Co.word(Co.STAGES, d.stage), [h("button", { type: "button", class: "plain name", "data-k": "d" + d.id, onclick: () => Co.act(() => Co.dealForm(d)) }, due && d.next_step ? d.next_step : Co.title(d)), h("small", {}, ["Deal" + (due && d.next_step ? ": " + Co.title(d) : ""), Co.nameOf(d.account_id), Co.money(d.amount, d.currency)].filter(Boolean).join(", "))], btn("Set next step", () => Co.act(() => nextStep(d)), { "aria-label": "Set next step: " + Co.title(d) }));
  const nextStep = (d) => Co.form({ title: "Next step: " + Co.title(d), ok: "Save next step", fields: [{ name: "next_step", label: "What happens next", required: true, placeholder: "Send the revised quote" }, { name: "next_on", label: "When", type: "date", value: Co.plusDays(1) }], submit: (f) => Co.save("deals", d, Co.orNull(f), "Next step saved") });
  Co.nextStep = nextStep;
})();

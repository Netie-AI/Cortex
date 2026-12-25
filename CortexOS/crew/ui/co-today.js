"use strict";
/* Home. On top the counter: everybody who works here, standing in a row, with what each does now. Under it one list of
   what waits for the person, from every part of the app, with a preview beside it. Then the figures and what stands out.
   J and K walk, Enter opens, E is done with it, Z takes the last one back.
   Another part adds its own things to the list with Look.needs(name, fn), see shell.js. */
(() => {
  const { h, btn, link, api, rows, section } = Co, enc = encodeURIComponent, icon = Look.icon;
  const pick = (t, ...names) => names.map((n) => t?.[n]).find(Array.isArray) || [];
  const read = () => api("/company/today" + Co.qs({ me: "me", tz: Intl.DateTimeFormat().resolvedOptions().timeZone }));
  /* The server sends the first rows of a long list and the true count beside them. ``total`` is that count. */
  const counted = (t, key, ...names) => { const xs = pick(t, ...names), n = t?.counts?.[key]; xs.total = Number.isInteger(n) ? Math.max(n, xs.length) : xs.length; return xs; };
  const parts = (t) => ({ late: counted(t, "overdue", "overdue"), today: counted(t, "due_today", "due_today"), waiting: counted(t, "waiting_on_me", "waiting_on_me", "waiting"), stuck: counted(t, "deals_no_next_step", "deals_no_next_step", "no_next_step", "deals_without_next_step", "deals") });
  const wide = () => innerWidth > 1080;

  /* ---- rows other pages use too ---- */
  const dueCell = (d) => d.text && h("span", { class: "r__cell" + (d.late ? " late" : "") }, d.text);
  Co.taskLine = (t) => h("li", { class: "r" + (t.status === "done" ? " is-done" : ""), "data-m": "t" + t.id, "data-id": t.id }, Co.dot(t, () => Co.setStatus(t, t.status === "done" ? "todo" : "done")),
    h("div", {}, h("button", { type: "button", class: "plain name", "data-k": "t" + t.id, "data-row": t.id, onclick: () => Co.act(() => Co.taskForm(t)) }, Co.title(t)), h("span", { class: "r__m" }, [Co.shortId(t), !Co.route().id && Co.nameOf(t.account_id), t.owner && t.owner !== "me" && Co.who(t.owner) + (Co.isHelper(t.owner) ? " (helper)" : "")].filter(Boolean).join(", "))), dueCell(t.status === "done" ? { text: "Done" } : Co.due(t.due_on)));
  const nextStep = (d) => Co.form({ title: "Next step: " + Co.title(d), ok: "Save next step", fields: [{ name: "next_step", label: "What happens next", required: true, placeholder: "Send the revised quote" }, { name: "next_on", label: "When", type: "date", value: Co.plusDays(1) }], submit: (f) => Co.save("deals", d, Co.orNull(f), "Next step saved") });
  Co.nextStep = nextStep;

  /* ---- what waits, from every part ---- */
  let bots = [];
  /* What stands behind the thing on the left, so the person need not look for it: what the helper did last, or what happened with that customer. */
  async function behind(el, b) {
    const v = await api(`/bots/${enc(b.id)}/chat`).catch(() => null), last = v?.items.filter((i) => i.kind === "said" && i.text).at(-1); if (!last || !el.isConnected) return;
    el.append(h("div", { class: "pre__more" }, h("h3", {}, `What ${b.name} did so far`), Co.steps(last.results, true), last.files.length > 0 && h("div", { class: "ms-files" }, last.files.slice(0, 2).map((f) => Co.chatFile(b.id, { ...f, at: last.at })))));
  }
  async function history(el, id) {
    const v = id && await api(`/company/accounts/${enc(id)}/story`).catch(() => null), past = (v?.events || []).slice(-5).reverse(); if (!past.length || !el.isConnected) return;
    el.append(h("div", { class: "pre__more" }, h("h3", {}, `Lately with ${v.account.name}`), h("ul", { class: "since" }, past.map((x) => { const note = x.kind === "notes" && v.notes.find((n) => n.id === x.id); return h("li", {}, note ? Co.linked(note.text) : x.kind === "accounts" && x.action !== "update" ? "Customer added" : Co.changed(x), h("small", {}, `${Co.who(x.who) || "Someone"}, ${Co.niceDay(Co.iso(Co.at(x)))}`)); }))));
  }
  const roundIcon = (name) => h("span", { class: "q__i" }, icon(name)), facts = (xs) => h("dl", { class: "facts" }, xs.filter(([, v]) => v).map(([k, v]) => h("div", {}, h("dt", {}, k), h("dd", {}, v))));
  const head = (title, line) => [h("h2", {}, title), line && h("p", { class: "pre__l" }, line)].filter(Boolean);
  Look.needs("questions", async () => (await api("/questions").catch(() => [])).map((q) => {
    const b = bots.find((x) => x.id === q.space_id) || { id: q.space_id, name: q.who, team: [] }, go = q.go || "messages/" + enc(q.space_id), netie = go.startsWith("netie"), share = q.kind === "share", face = (size, more) => netie ? Look.face("ready", { size }) : Look.who(b, { size, state: "waiting", ...more });
    return { id: "q" + q.id, ref: "question/" + q.id, order: 1, who: () => face(32), title: share ? (q.shows.find((s) => /^(Title|Name|Subject)$/.test(s.label)) || q.shows[0])?.text.split("\n")[0] || q.question : q.question, line: share ? `${b.name} asks before the company sees it` : `${b.name} asks`, at: q.asked_at, open: go,
      view: (el) => { const card = Co.questionCard(q, () => again(true), { bare: true }); el.append(h("div", { class: "pre__who" }, h("div", { class: "shelf" }, face(netie ? 46 : 64, { look: "down" })), h("p", {}, h("b", {}, b.name), " asks you to choose. It goes on as soon as you press.")), ...head(Co.linked(q.question)), card); el.press = card.press; if (!netie) behind(el, b); } };
  }));
  Look.needs("approvals", async () => (await Promise.all(bots.filter((b) => b.needs_you).map((b) => api(`/bots/${enc(b.id)}/chat`).then((v) => v.asks.map((a) => ({ a, b })), () => [])))).flat().map(({ a, b }) => ({
    id: "a" + a.id, ref: "approval/" + a.id, order: 1, who: () => Look.who(b, { size: 32, state: "waiting" }), title: a.title, line: `${b.name} needs your yes`, at: a.at, open: "messages/" + enc(b.id),
    view: (el) => { el.append(...head(a.title, `${b.name} waits. Nothing happens until you allow it.`), Co.approvalCard(a, () => again(true), { bare: true })); behind(el, b); } })));
  Look.needs("work", async () => {
    const t = await read(), p = parts(t), seen = new Set(), out = [], put = (xs, order) => { for (const x of xs) { if (seen.has(x.id)) continue; seen.add(x.id); out.push(x.kind === "deals" || "stage" in x ? deal(x, order) : task(x, order)); } };
    put(p.late, 3); put(p.today, 4); put(p.waiting, 4); put(p.stuck, 5);
    /* A long list comes with its first rows only. What is not here is counted, and the list says so. */
    out.beyond = Math.max(0, (t.count || 0) - seen.size);
    out.cuts = [[3, p.late, "late", "tasks"], [4, p.today, "due today", "tasks"], [4, p.waiting, "that wait for you", "tasks"], [5, p.stuck, "deals with no next step", "deals"]].filter(([, xs]) => xs.total > xs.length).map(([order, xs, what, to]) => ({ order, to, text: `The first ${xs.length.toLocaleString("en-GB")} of ${xs.total.toLocaleString("en-GB")} ${what}. ` }));
    return out;
  });
  function task(t, order) {
    const d = Co.due(t.due_on), who = Co.nameOf(t.account_id);
    return { id: "t" + t.id, ref: "task/" + t.id, order, late: d.late, who: () => roundIcon("tasks"), title: Co.title(t), line: [who, t.owner && t.owner !== "me" ? Co.who(t.owner) : "", t.status === "waiting" ? "waits for you" : ""].filter(Boolean).join(", ") || Co.shortId(t), tag: d.text, open: t.account_id ? "customers/" + enc(t.account_id) : "tasks", menu: () => Co.taskMenu(t),
      done: async () => { await Co.save("tasks", t, { status: "done" }, `${Co.shortId(t)} done`); const v = await api("/company/tasks/" + enc(t.id)); return () => Co.save("tasks", v, { status: t.status }, "Put back"); },
      view: (el) => { el.append(...head(Co.title(t)), facts([["Due", h("span", { class: d.late ? "late" : null }, d.text ? `${d.text}${t.due_on && !/^\d/.test(Co.niceDay(t.due_on)) ? "" : d.late || d.text === "Today" || d.text === "Tomorrow" ? ", " + Co.niceDay(t.due_on) : ""}` : "No date")], ["Customer", t.account_id && Co.chip("accounts/" + t.account_id, { label: who })], ["Who", t.owner ? Co.who(t.owner) : "Nobody yet"], ["Number", Co.shortId(t)], ["Notes", t.detail && Co.linked(t.detail)]]),
        h("div", { class: "acts" }, btn("Mark done", () => finish(), { class: "writes btn--main" }), btn("Tomorrow", () => Co.act(async () => { await Co.save("tasks", t, { due_on: Co.plusDays(1) }, `${Co.shortId(t)} is due tomorrow`); again(true); }), { class: "writes" }), btn("Next Monday", () => Co.act(async () => { const m = Co.NEXT()[2][1]; await Co.save("tasks", t, { due_on: m }, `${Co.shortId(t)} is due ${Co.niceDay(m)}`); again(true); }), { class: "writes" }), btn("Edit", () => Co.act(() => Co.taskForm(t)), { class: "writes btn--quiet" }), btn("Ask Netie", () => Co.askAbout(`task ${Co.shortId(t)}, ${Co.title(t)}`), { class: "btn--quiet" }))); history(el, t.account_id); } };
  }
  function deal(x, order) {
    const d = Co.due(x.next_on), who = Co.nameOf(x.account_id), worth = Co.money(x.amount, x.currency);
    return { id: "d" + x.id, ref: "deal/" + x.id, order, late: d.late, who: () => roundIcon("deals"), title: x.next_step || `Decide the next step for ${Co.title(x)}`, line: [x.next_step && Co.title(x), who, worth].filter(Boolean).join(", "), tag: x.next_step ? d.text : "", open: x.account_id ? "customers/" + enc(x.account_id) : "deals", menu: () => Co.dealMenu(x),
      view: (el) => { el.append(...head(x.next_step || "What happens next?", x.next_step ? "" : "This deal has no next step, so nobody will come back to it."), facts([["Deal", Co.chip("deals/" + x.id, { label: Co.title(x) })], ["Customer", x.account_id && Co.chip("accounts/" + x.account_id, { label: who })], ["Worth", worth || "No amount yet"], ["Stage", Co.word(Co.STAGES, x.stage)], ["When", d.text && h("span", { class: d.late ? "late" : null }, d.text)], ["Notes", x.about && Co.linked(x.about)]]),
        h("div", { class: "acts" }, btn(x.next_step ? "Set the next step" : "Set a next step", () => Co.act(() => nextStep(x)), { class: "writes btn--main" }), btn("Open the deal", () => Co.act(() => Co.dealForm(x))), btn("Ask Netie", () => Co.askAbout("the deal " + Co.title(x)), { class: "btn--quiet" }))); history(el, x.account_id); } };
  }

  /* Put away for today: kept in this browser, gone tomorrow. What waits still waits, and says so. */
  const away = { get() { try { const x = JSON.parse(localStorage.getItem("netie:away") || "{}"); return x.day === Co.iso() ? x.ids : []; } catch { return []; } }, set(ids) { try { localStorage.setItem("netie:away", JSON.stringify({ day: Co.iso(), ids })); } catch { /* private window */ } } };
  /* Home stands on parts that others write. One that breaks is left out and named; everything else stays. */
  const PARTS = { suggested: "What helpers suggest", questions: "Questions from the helpers", approvals: "What needs your yes", work: "Tasks and deals", mail: "Mail", ready: "What Netie has ready" };
  const broke = (name, e) => console.warn("Home left out " + name, e);
  const part = (name, make) => { try { return make(); } catch (e) { broke(name, e); return h("p", { class: "mute small home__lost", role: "status" }, `${name} could not be shown just now.`); } };
  /* who may be a function that draws it, or the element itself. */
  const faceOf = (x) => { const el = typeof x.who === "function" ? x.who() : x.who; if (!(el instanceof Node)) throw new TypeError("who gives no element"); return el; };
  const sound = (x, lost, name) => { try { if (!x.id || !x.open || typeof x.view !== "function") throw new TypeError("a piece is missing"); faceOf(x); return true; } catch (e) { broke(name, e); lost.set(name, (lost.get(name) || 0) + 1); return false; } };
  async function gather() {
    try { bots = (await api("/bots")).map((b) => ({ team: [], ...b })); } catch { bots = []; } await Co.accounts().catch(() => []);
    const lost = new Map(), got = await Promise.all([...Look.NEEDS].filter(([name]) => !(Co.edition === "personal" && name === "mail")).map(async ([name, fn]) => { try { const xs = (await fn()) || [], good = xs.filter((x) => sound(x, lost, name)); good.beyond = xs.beyond; good.cuts = xs.cuts; return good; } catch (e) { if (e.status === 0) throw e; if (e.status === 403) return []; /* closed for this person */ broke(name, e); lost.set(name, 0); return []; } })), all = got.flat();
    return () => settle(all, got, new Map(lost));
  }
  /* Without a wait in it: what Netie has ready can come in while the rest is still being read. */
  function settle(found, got, lost) {
    let mine = []; try { mine = Look.ready.items().filter((x) => sound(x, lost, "ready")); } catch (e) { broke("ready", e); lost.set("ready", 0); }
    const hid = new Set(away.get()), all = [...found, ...mine]; all.sort((a, b) => a.order - b.order || (a.at || "").localeCompare(b.at || "")); return { all: all.filter((x) => !hid.has(x.id)), hidden: all.filter((x) => hid.has(x.id)).length, beyond: got.reduce((n, xs) => n + (xs.beyond || 0), 0), cuts: got.flatMap((xs) => xs.cuts || []), lost: [...lost].map(([name, n]) => `${PARTS[name] || name}: ${n ? Co.some(n, "thing") : "this part"} could not be shown just now.`) };
  }
  /* The same list, for the page that goes through it one by one (co-check.js). */
  Co.home = { away, helper: (name) => bots.find((b) => b.name === name), list: async () => { const g = (await gather())(); g.all.beyond = g.beyond; g.all.lost = g.lost; return g.all; } };
  Co.today = async () => { const g = (await gather())(); g.all.total = g.all.length + g.beyond; return g.all; };

  /* With no AI, a question to Netie or a helper gets no answer: Home says so and who can change it. */
  let noAI = false;
  const noAILine = () => h("p", { class: "home__noai", role: "status" }, h("b", {}, "No AI is connected, so Netie cannot answer yet."), !Co.access || Co.access.role === "owner" ? link("Connect one on the Vault page", "#/vault", "btn") : " Ask an owner to connect one.");

  /* ---- the counter: who works here, and on what ---- */
  function counter() {
    const people = [...(Co.netie ? [null] : []), ...bots], el = h("ul", { class: "counter", "aria-label": "Who works here" });
    const stand = (b) => { const st = !b ? "" : b.questions || b.needs_you ? "waiting" : b.busy ? "working" : "still", say = noAI && !(b && (b.questions || b.needs_you || b.busy)) ? "No AI yet" : !b ? { thinking: "Working", ready: "Has something ready", listening: "Listening" }[Look.mood] || "Ready" : b.questions ? "Asks you something" : b.needs_you ? "Needs your yes" : b.busy ? b.now || "Working" : b.last_at ? "Done " + since(b.last_at) : "New here";
      return h("li", {}, h("a", { href: "#/messages/" + (b ? enc(b.id) : "netie"), class: st ? "is-" + st : null, "data-beside": "messages/" + (b ? b.id : "netie") }, h("span", { class: "counter__w" }, b ? (b.team.length ? Co.helperFace(b, 62) : Look.who(b, { size: 62, state: st, look: "down" })) : Look.face("still", { size: 46, live: true })), h("b", {}, b ? b.name : "Netie"), h("small", {}, say))); };
    el.append(...people.map(stand), h("li", { class: "counter__new writes" }, h("button", { type: "button", onclick: () => Co.newHelper?.() }, h("span", { class: "counter__w" }, icon("plus")), h("b", {}, "New helper"), h("small", {}, bots.length ? "" : "Say what you need")))); return el;
  }
  const since = (t) => { const d = Co.stamp(t), m = (Date.now() - d) / 6e4, n = Co.daysFrom(Co.iso(d)); return m < 60 ? "just now" : n === 0 ? "at " + Co.clock(d) : n === -1 ? "yesterday" : Co.niceDay(Co.iso(d)); };

  /* ---- figures. They come a moment later than the page and keep their place ---- */
  function spark(xs) {
    if (!xs || xs.length < 3) return null; const lo = Math.min(...xs), hi = Math.max(...xs), pts = xs.map((v, i) => [2 + i * 116 / (xs.length - 1), 34 - (v - lo) / (hi - lo || 1) * 28]), line = "M" + pts.map((p) => p.map((n) => n.toFixed(1)).join(" ")).join("L");
    return Co.svg("svg", { class: "spark", viewBox: "0 0 122 38", "aria-hidden": "true" }, Co.svg("path", { class: "spark__u", d: `${line}L118 38L2 38Z` }), Co.svg("path", { d: line }), Co.svg("circle", { cx: pts.at(-1)[0].toFixed(1), cy: pts.at(-1)[1].toFixed(1), r: 3 }));
  }
  let figs = null, figsAt = 0, points = [];
  function figures() {
    const box = h("div", { class: "figs", "aria-label": "Figures", role: "group" });
    const put = () => box.replaceChildren(...(figs.length ? figs.map((f) => h("a", { class: "fig", href: "#/numbers?figure=" + enc(f.tile.id), "data-k": "fig" + f.title, "data-beside": "numbers?figure=" + enc(f.tile.id) }, h("h2", { title: f.title }, f.title), h("div", { class: "fig__s" }, Look.tally(h("p", { class: "fig__v" }), f.title, f.value), spark(f.line)), h("p", { class: "fig__n" }, f.note || f.when))) : [h("p", { class: "figs__none mute" }, "Your figures show here once your files are in. ", link("Set up", "#/setup"), Co.edition === "business" && " or ", Co.edition === "business" && link("see a made-up factory", "#/demo"))]));
    if (figs) put(); else box.replaceChildren(...[0, 1, 2, 3].map(() => h("div", { class: "fig" }, h("div", { class: "bone" }), h("div", { class: "bone" }))));
    if (!figs || Date.now() - figsAt > 60000) numbers().then(() => { put(); const s = document.querySelector("#page .home__stand"); if (s) s.replaceChildren(...[Co.standOut?.(points)].filter(Boolean)); });
    return box;
  }
  async function numbers() { const v = await api("/company/numbers").catch(() => null); figs = v ? Co.topFigures(v) : []; points = (v?.insights?.points || []).slice(0, 3); figsAt = Date.now(); }

  /* What the billing check last found: one line with a link, and nothing at all before a check has run. */
  function unbilled() {
    const box = h("p", { class: "home__bill", hidden: true });
    api("/billing/short").then((v) => { if (!Number(v.money)) return; box.append(h("a", { href: "#/billing" }, h("b", {}, Co.money(v.money, "MYR")), ` of work done in ${v.month_name} has not been billed${v.made_up ? " (made-up company)" : ""}`)); box.hidden = false; }, () => {});
    return box;
  }

  /* ---- since yesterday: changes people made and work helpers did, newest first ---- */
  function changes(d) {
    if (!d.log && !d.past) return h("p", { class: "mute" }, "What changed could not be read just now.");
    const start = Co.day(Co.plusDays(-1)), own = /^(create|update|delete|undo|import)$/;
    const all = [...(d.past || []).filter((x) => Co.at(x) >= start && !x.undone_by && x.action !== "undo").map((x) => ({ at: Co.at(x), who: x.who, text: Co.changeText(x), link: Co.changed(x) })), ...(d.log || []).filter((x) => Co.isHelper(x.who) && !own.test(x.action)).map((x) => ({ at: Co.at(x), who: x.who, text: Co.didText(x), link: Co.did(x), bad: /^Not done/.test(Co.didText(x)) }))].sort((a, b) => b.at - a.at);
    if (!all.length) return h("p", { class: "mute" }, "Nothing has changed since yesterday.");
    return [h("ul", { class: "since" }, all.slice(0, 6).map((x) => h("li", { class: x.bad ? "is-bad" : null }, x.link || x.text, h("small", {}, `${Co.who(x.who) || "Someone"}, ${Co.iso(x.at) === Co.iso() ? "" : "yesterday "}${Co.clock(x.at)}`)))), link(all.length > 6 && (d.log || []).length < 200 && (d.past || []).length < 200 ? `See all ${all.length} changes` : "See all activity", "#/activity?days=1", "plain small")];
  }

  /* ---- the one list, with its preview ---- */
  const NAMES = { 1: "Waiting for your answer", 2: "Ready for you", 3: "Late", 4: "Today", 5: "Needs a next step" };
  let data = null, at = "", back = null;
  function queue() {
    const items = data.items; if (!items.some((x) => x.id === at)) at = items[0]?.id || "";
    const list = h("ol", { class: "q", "aria-label": "What needs you" }), pre = h("section", { class: "pre", "aria-label": "The one you picked", "aria-live": "polite" }); let group = 0;
    const rest = () => list.append(...data.cuts.filter((c) => c.order === group).map((c) => h("li", { class: "q__g q__cut" }, c.text, link("See them all", "#/" + c.to))));
    for (const x of items) {
      if (x.order !== group) { rest(); group = x.order; list.append(h("li", { class: "q__g", role: "presentation" }, NAMES[group] || "Later")); }
      list.append(h("li", { "data-m": "q" + x.id, "data-id": x.id }, h("button", { type: "button", class: "q__b", "data-k": "q" + x.id, "data-row": x.id, "data-beside": x.open, "aria-current": x.id === at ? "true" : null, onclick: () => choose(x.id, true) }, faceOf(x), h("b", {}, x.title), h("small", {}, x.line), (x.tag || x.at) && h("time", { class: x.late ? "late" : null }, x.tag || since(x.at).replace(/^at /, "")))));
    }
    rest();
    Look.onMenu(list, (li) => { const x = items.find((y) => y.id === li.dataset.id); return x && [{ text: "Open", icon: "open", key: "Enter", run: () => Co.go(x.open) }, { text: "Open beside this page", icon: "split", key: "Shift Enter", off: innerWidth < 1280, run: () => Look.beside(x.open) }, { text: x.done ? "Done" : "Put away for today", icon: "check", key: "E", run: () => { at = x.id; finish(); } }, ...(x.menu ? ["-", ...x.menu().slice(1)] : [])]; }, "li[data-id]");
    const box = h("div", { class: "home__q", "data-open": "" }, h("div", { class: "q__box" }, list), pre); box.show = () => fill(pre); fill(pre); return box;
  }
  function fill(pre) {
    const x = data.items.find((y) => y.id === at); pre.replaceChildren(); pre.press = null; if (!x) return;
    const body = h("div", { class: "pre__b" }); try { x.view(body); } catch (e) { broke("the preview", e); body.replaceChildren(h("h2", {}, x.title), h("p", { class: "mute" }, "This cannot be shown here just now. Open it to see it.")); } pre.press = body.press;
    pre.append(h("header", {}, h("button", { type: "button", class: "icon pre__back", "aria-label": "Back to the list", onclick: () => { pre.parentNode.dataset.open = ""; } }, icon("back")), h("span", {}, x.line), x.ref && Co.check && link("Check it", "#/check?at=" + enc(x.ref), "btn btn--small"), h("button", { type: "button", class: "icon", title: "Open beside this page (Shift Enter)", "aria-label": "Open beside this page", hidden: innerWidth < 1280, onclick: () => Look.beside(x.open) }, icon("split")), h("a", { class: "icon", href: "#/" + x.open, title: "Open it (Enter)", "aria-label": "Open it" }, icon("open"))), body);
  }
  function choose(id, open) { at = id; const box = document.querySelector("#page .home__q"); if (!box) return; box.querySelectorAll(".q__b").forEach((b) => b.dataset.row === id ? b.setAttribute("aria-current", "true") : b.removeAttribute("aria-current")); box.show(); if (open && !wide()) { box.dataset.open = "1"; document.getElementById("page").scrollTo({ top: box.offsetTop - 60 }); } }
  const step = (n) => { const all = data.items, i = all.findIndex((x) => x.id === at), x = all[Math.max(0, Math.min(all.length - 1, i + n))]; if (!x) return; choose(x.id); document.querySelector(`#page [data-k="q${CSS.escape(x.id)}"]`)?.focus(); };
  async function finish() {
    const i = data.items.findIndex((x) => x.id === at), x = data.items[i]; if (!x) return; const next = data.items[i + 1] || data.items[i - 1];
    const gone = () => { data.items = data.items.filter((y) => y !== x); at = next?.id || ""; Co.redraw(); document.querySelector(`#page [data-k="q${CSS.escape(at)}"]`)?.focus({ preventScroll: true }); };
    if (x.done) { const undo = await Co.act(async () => { const u = await x.done(); return u || (() => {}); }); if (undo === undefined) return; back = async () => { await undo(); at = x.id; await again(true); }; gone(); }
    else { away.set([...away.get(), x.id]); back = async () => { away.set(away.get().filter((y) => y !== x.id)); at = x.id; await again(true); }; gone(); Co.said("Put away until tomorrow. It still waits for you.", { text: "Undo", run: () => takeBack() }); }
    Co.count();
  }
  const takeBack = async () => { const f = back; back = null; if (!f) return; await f(); document.querySelector(`#page [data-k="q${CSS.escape(at)}"]`)?.focus({ preventScroll: true }); };
  const again = async () => { if (Co.route().page === "today") await Co.refresh(); };

  /* What comes next, so a quiet day still shows what is ahead. */
  function comes(tasks) {
    const list = (tasks || []).filter((t) => t.status !== "done" && t.due_on && (Co.daysFrom(t.due_on) > 0 || (Co.daysFrom(t.due_on) === 0 && t.due_time))).sort((a, b) => `${a.due_on} ${a.due_time || ""}`.localeCompare(`${b.due_on} ${b.due_time || ""}`)).slice(0, 5);
    return list.length > 0 && section("Next", "", h("ul", { class: "next" }, list.map((t) => h("li", {}, h("button", { type: "button", class: "plain name", onclick: () => Co.act(() => Co.taskForm(t)) }, Co.title(t)), h("small", { class: "mute" }, Co.due(t.due_on).text + (t.due_time ? ", " + t.due_time : ""))))));
  }

  /* ---- the page ---- */
  function draw(el) {
    const d = data, n = d.items.length + d.beyond, hour = new Date().getHours(), name = d.me ? ", " + d.me.split(" ")[0] : "", answers = d.items.filter((x) => x.order === 1).length;
    const word = (k) => ["No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve"][k] || k.toLocaleString("en-GB");
    const say = d.isNew && Co.edition !== "personal" ? "Let us set up your company." : !n ? "Nothing waits for you." : `${word(n)} ${n === 1 ? "thing needs" : "things need"} you.${!answers ? "" : n === 1 ? " It waits for an answer." : ` ${word(answers)} of them ${answers === 1 ? "waits" : "wait"} for an answer.`}`;
    el.append(h("header", { class: "head brief" }, h("h1", {}, h("span", {}, `Good ${hour < 12 ? "morning" : hour < 18 ? "afternoon" : "evening"}${name}. `), say), h("div", { class: "acts" }, n > 0 && !d.isNew && Co.check && (!Co.access || Co.access.activity) && link(n === 1 ? "Check it" : "Check them", "#/check", "btn btn--main brief__check"), Co.edition !== "personal" && btn("New deal", () => Co.act(() => Co.dealForm(null)), { class: "writes money-only" }), btn("New task", () => Co.act(() => Co.taskForm(null)), { class: "writes" }))));
    if (noAI) el.append(noAILine());
    if (Co.edition !== "personal" && (bots.length || Co.netie)) el.append(part("Who works here", counter));
    if (d.isNew && Co.edition !== "personal") { el.append(h("div", { class: "first" }, h("div", {}, h("h2", {}, "Start with the files you already have"), h("p", {}, "Drop in your customer list, invoices or price list. Netie cleans them, shows you what it kept, and then you can ask questions about them."), h("div", { class: "acts" }, link("Set up", "#/setup", "btn btn--main writes"), btn("Add a customer by hand", () => Co.act(() => Co.accountForm(null)), { class: "writes" }))), h("div", {}, h("h2", {}, "Or get help first"), h("p", {}, "A helper has one job, its own chat and its own files. Say what you need, and see who that would be."), h("div", { class: "acts" }, btn("New helper", () => Co.newHelper?.(), { class: "writes" }))), h("div", {}, h("h2", {}, "Or look first"), h("p", {}, "A made-up factory shows what this looks like when it is full. One press takes it away again."), h("div", { class: "acts" }, link("See a made-up factory", "#/demo", "btn"))))); return; }
    const personal = Co.edition === "personal", ready = part("What Netie has ready", () => Look.slot("today-ready")?.()), stand = !personal && h("div", { class: "home__stand" }, part("What stands out", () => Co.standOut?.(points)) || null), figures_ = !personal && part("Figures", figures), news = (!Co.access || Co.access.activity) && part("Since yesterday", () => section("Since yesterday", "", changes(d))), next = part("Next", () => comes(d.tasks));
    if (!personal && (!Co.access || Co.access.money)) el.append(part("Billing", unbilled));
    if (d.lost.length) el.append(h("p", { class: "mute small home__lost", role: "status" }, d.lost.join(" "), " Everything else is here."));
    if (n) el.append(h("div", { class: "home" }, h("div", { class: "home__m" }, ready, queue(), next, d.hidden > 0 && h("p", { class: "mute small home__hid" }, `${Co.some(d.hidden, "thing")} put away until tomorrow. `, h("button", { type: "button", class: "plain small", onclick: () => { away.set([]); again(); } }, "Show again"))), h("aside", { class: "home__s" }, figures_, stand, news)));
    else el.append(h("div", { class: "home home--clear" }, h("div", { class: "home__m" }, ready, next, figures_, stand), h("aside", { class: "home__s" }, d.hidden > 0 && h("p", { class: "mute small home__hid" }, `${Co.some(d.hidden, "thing")} put away until tomorrow. `, h("button", { type: "button", class: "plain small", onclick: () => { away.set([]); again(); } }, "Show again")), news)));
  }
  Co.page("today", { title: "Home", icon: "today", draw, async render(el) {
    const start = Co.day(Co.plusDays(-1)).toISOString();
    const [list, log, past, acc, room] = await Promise.all([gather(), api("/activity" + Co.qs({ since: start, limit: 200 })).then((r) => rows(r, "entries", "activity"), () => null), api("/company/history?limit=200").then((r) => rows(r, "history"), () => null), Co.accounts().catch(() => []), Co.netie ? Co.netie.api("/room").catch(() => null) : null]), tasks = await Co.list("tasks").catch(() => []);
    noAI = (room ? room.model_ok : (await api("/bots/status").catch(() => null))?.model_ok) === false;
    if (!list().all.length && !figs) await numbers();
    const got = list();
    data = { tasks, items: got.all, hidden: got.hidden, beyond: got.beyond, cuts: got.cuts, lost: got.lost, log, past, me: room && !room.me.alone ? room.me.name : "", isNew: !got.all.length && !got.hidden && !got.lost.length && !acc.length && !figs?.length }; draw(el);
  }, keys(e) {
    if (!data?.items.length) return false; const k = e.key.toLowerCase(), pre = document.querySelector("#page .pre");
    if (k === "j" || e.key === "ArrowDown") { step(1); return true; } if (k === "k" || e.key === "ArrowUp") { step(-1); return true; }
    if (k === "e") { finish(); return true; } if (k === "z" && back) { Co.act(takeBack); return true; }
    if (/^[1-4]$/.test(e.key) && pre?.press) return pre.press(+e.key - 1);
    if (e.key === "Enter" && (e.target === document.body || e.target.closest?.(".q__b, #page") && !e.target.closest("a, button:not(.q__b), input"))) { const x = data.items.find((y) => y.id === at); if (x) { Co.go(x.open); return true; } }
    return false;
  } });
  for (const [k, t] of [["J", "The next one"], ["K", "The one before"], ["Enter", "Open it"], ["E", "Done, or put away for today"], ["Z", "Take the last one back"], ["1 to 4", "Press a choice of the question"]]) Look.key(k, t, null, "Home");
  Look.news((b) => { if (Co.route().page !== "today" || !data) return; const was = JSON.stringify(bots.map((x) => [x.id, x.busy, x.now, x.questions, x.needs_you])); bots = b.map((x) => ({ team: [], ...x })); if (was === JSON.stringify(bots.map((x) => [x.id, x.busy, x.now, x.questions, x.needs_you]))) return; const old = document.querySelector("#page .counter"); if (old) { const left = old.scrollLeft, next = counter(); old.replaceWith(next); next.scrollLeft = left; } if (bots.some((x) => x.questions || x.needs_you)) again(); });
})();

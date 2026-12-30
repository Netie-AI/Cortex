"use strict";
/* Home. One list of what waits for the person, from every part of the app, with a preview beside it. Then the figures
   and what stands out. The helpers are in Chat, not here.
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
  let bots = []; const WAS = new Map();
  /* What stands behind the thing on the left, so the person need not look for it: what the helper did last, or what happened with that customer. */
  async function behind(el, b) {
    const v = await api(`/bots/${enc(b.id)}/chat`).catch(() => null), last = (v?.items || []).filter((i) => i.kind === "said" && i.text).at(-1); if (!last || !el.isConnected) return;
    el.append(h("div", { class: "pre__more" }, h("h3", {}, `What ${b.name} did so far`), Co.steps(last.results, true), last.files.length > 0 && h("div", { class: "ms-files" }, last.files.slice(0, 2).map((f) => Co.chatFile(b.id, { ...f, at: last.at })))));
  }
  async function history(el, id) {
    const v = id && await api(`/company/accounts/${enc(id)}/story`).catch(() => null), past = (v?.events || []).slice(-5).reverse(); if (!past.length || !el.isConnected) return;
    el.append(h("div", { class: "pre__more" }, h("h3", {}, `Lately with ${v.account.name}`), h("ul", { class: "since" }, past.map((x) => { const note = x.kind === "notes" && v.notes.find((n) => n.id === x.id); return h("li", {}, note ? Co.linked(note.text) : x.kind === "accounts" && x.action !== "update" ? "Customer added" : Co.changed(x), h("small", {}, `${Co.who(x.who) || "Someone"}, ${Co.niceDay(Co.iso(Co.at(x)))}`)); }))));
  }
  const roundIcon = (name) => h("span", { class: "q__i" }, icon(name)), facts = (xs) => h("dl", { class: "facts" }, xs.filter(([, v]) => v).map(([k, v]) => h("div", {}, h("dt", {}, k), h("dd", {}, v))));
  const head = (title, line) => [h("h2", {}, title), line && h("p", { class: "pre__l" }, line)].filter(Boolean);
  Look.needs("questions", async () => { const [qs, all] = await Promise.all([api("/questions").catch(() => []), readJobs().catch(() => [])]); return qs.map((q) => {
    const go = q.go || "messages/" + enc(q.space_id), b = bots.find((x) => x.id === q.space_id) || asker(all, q) || { id: q.space_id, name: q.who, team: [] }, netie = go.startsWith("netie"), share = q.kind === "share", face = (size, more) => netie || b.id === "netie" ? Look.face("ready", { size }) : Look.who(b, { size, state: "waiting", ...more });
    return { id: "q" + q.id, ref: "question/" + q.id, order: 1, who: () => face(32), title: share ? (q.shows.find((s) => /^(Title|Name|Subject)$/.test(s.label)) || q.shows[0])?.text.split("\n")[0] || q.question : q.question, line: share ? `${b.name} asks before the company sees it` : `${b.name} asks`, at: q.asked_at, open: go,
      view: (el) => { const card = Co.questionCard(q, answered, { bare: true }); el.append(h("div", { class: "pre__who" }, face(netie ? 40 : 48, { look: "down" }), h("p", {}, h("b", {}, b.name), b.job ? ` works on ${b.job}.` : " asks you to choose.")), ...head(Co.linked(q.question)), card); el.press = card.press; if (!netie && !b.job) behind(el, b); } };
  }); });
  Look.needs("approvals", async () => (await Promise.all(bots.filter((b) => b.needs_you).map((b) => api(`/bots/${enc(b.id)}/chat`).then((v) => v.asks.map((a) => ({ a, b })), () => [])))).flat().map(({ a, b }) => ({
    id: "a" + a.id, ref: "approval/" + a.id, order: 1, who: () => Look.who(b, { size: 32, state: "waiting" }), title: a.title, line: `${b.name} needs your OK`, at: a.at, open: "messages/" + enc(b.id),
    view: (el) => { el.append(...head(a.title, `Nothing happens until you allow it.`), Co.approvalCard(a, answered, { bare: true })); behind(el, b); } })));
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
    return { id: "t" + t.id, ref: "task/" + t.id, order, late: d.late, who: () => roundIcon("tasks"), title: Co.title(t), line: [who, t.owner && t.owner !== "me" ? Co.who(t.owner) : "", t.status === "waiting" ? "needs you" : ""].filter(Boolean).join(", ") || Co.shortId(t), tag: d.text, open: t.account_id ? "customers/" + enc(t.account_id) : "tasks", menu: () => Co.taskMenu(t),
      done: async () => { await Co.save("tasks", t, { status: "done" }, `${Co.shortId(t)} done`); const v = await api("/company/tasks/" + enc(t.id)); return () => Co.save("tasks", v, { status: t.status }, "Put back"); },
      view: (el) => { el.append(...head(Co.title(t)), facts([["Due", h("span", { class: d.late ? "late" : null }, d.text ? `${d.text}${t.due_on && !/^\d/.test(Co.niceDay(t.due_on)) ? "" : d.late || d.text === "Today" || d.text === "Tomorrow" ? ", " + Co.niceDay(t.due_on) : ""}` : "No date")], ["Customer", t.account_id && Co.chip("accounts/" + t.account_id, { label: who })], ["Who", t.owner ? Co.who(t.owner) : "Nobody yet"], ["Number", Co.shortId(t)], ["Notes", t.detail && Co.linked(t.detail)]]),
        h("div", { class: "acts" }, btn("Mark done", () => finish(), { class: "writes btn--main" }), btn("Tomorrow", () => Co.act(async () => { await Co.save("tasks", t, { due_on: Co.plusDays(1) }, `${Co.shortId(t)} is due tomorrow`); again(true); }), { class: "writes" }), btn("Next Monday", () => Co.act(async () => { const m = Co.NEXT()[2][1]; await Co.save("tasks", t, { due_on: m }, `${Co.shortId(t)} is due ${Co.niceDay(m)}`); again(true); }), { class: "writes" }), btn("Edit", () => Co.act(() => Co.taskForm(t)), { class: "writes btn--quiet" }), btn("Ask Netie", () => Co.askAbout(`task ${Co.shortId(t)}, ${Co.title(t)}`), { class: "btn--quiet" }))); history(el, t.account_id); } };
  }
  function deal(x, order) {
    const d = Co.due(x.next_on), who = Co.nameOf(x.account_id), worth = Co.money(x.amount, x.currency);
    return { id: "d" + x.id, ref: "deal/" + x.id, order, late: d.late, who: () => roundIcon("deals"), title: x.next_step || `Next step for ${Co.title(x)}`, line: [x.next_step && Co.title(x), who, worth].filter(Boolean).join(", "), tag: x.next_step ? d.text : "", open: x.account_id ? "customers/" + enc(x.account_id) : "deals", menu: () => Co.dealMenu(x),
      view: (el) => { el.append(...head(x.next_step || "What happens next?", x.next_step ? "" : "No next step yet."), facts([["Deal", Co.chip("deals/" + x.id, { label: Co.title(x) })], ["Customer", x.account_id && Co.chip("accounts/" + x.account_id, { label: who })], ["Worth", worth || "No amount yet"], ["Stage", Co.word(Co.STAGES, x.stage)], ["When", d.text && h("span", { class: d.late ? "late" : null }, d.text)], ["Notes", x.about && Co.linked(x.about)]]),
        h("div", { class: "acts" }, btn("Set next step", () => Co.act(() => nextStep(x)), { class: "writes btn--main" }), btn("Open deal", () => Co.act(() => Co.dealForm(x))), btn("Ask Netie", () => Co.askAbout("the deal " + Co.title(x)), { class: "btn--quiet" }))); history(el, x.account_id); } };
  }

  /* ---- jobs (docs/JOBS.md). What runs stands above the list, one line each; what is ready or needs you is in the list ---- */
  const WORD = { planning: "Planning", plan: "Plan ready", waiting: "Waiting", working: "Working", checking: "Checking", needs_you: "Needs you", ready: "Ready", done: "Done", stopped: "Stopped", failed: "Not finished" };
  const RUNS = new Set(["planning", "working", "checking"]);
  const word = (s) => { try { return Co.jobs?.state?.(s)?.word || WORD[s] || s; } catch { return WORD[s] || s; } };
  let jobs = [];
  /* "4 min", "1 h 20 min": how long it has run. */
  const took = (from) => { const m = Math.max(0, Math.floor((Date.now() - Co.stamp(from)) / 6e4)); return !from ? "" : m < 1 ? "now" : m < 60 ? m + " min" : Math.floor(m / 60) + " h" + (m % 60 ? " " + (m % 60) + " min" : ""); };
  const leadOf = (j, size) => j.lead?.id && j.lead.id !== "netie" ? Look.who(j.lead, { size, state: RUNS.has(j.state) ? "working" : "waiting", look: "down" }) : Look.face(RUNS.has(j.state) ? "thinking" : "ready", { size });
  /* Two parts of the list read them at the same moment: once is enough. */
  let reading = null;
  const readJobs = () => reading ||= (async () => { try { const v = await api("/jobs"); jobs = rows(v, "jobs"); } catch (e) { if (e.status === 0) throw e; jobs = []; } return jobs; })().finally(() => { reading = null; });
  /* Who asks in a job, with their own face: the helper of that step. */
  const asker = (all, q) => { for (const j of all) { const a = j.asks?.find((x) => x.card?.id === q.id); if (a) return { team: [], ...(j.steps?.find((s) => s.key === a.step)?.who || j.lead), job: j.title || j.goal }; } return null; };
  /* A plan to start, a result to look at, what the checker is not sure about, and what did not finish until somebody looked. What a
     helper of a job asks stands by itself: its question with the other questions, its yes here. A campaign and a chat of several
     helpers are on the same board but are no job of ours, so Check has no look for them: ``also`` says that the row goes when another
     part has the same page on the list. */
  const waits = (j) => j.kind && j.kind !== "job" ? j.kind !== "team" && j.state === "needs_you" : ["ready", "plan"].includes(j.state) || (j.state === "needs_you" && !j.asks?.length) || (j.state === "failed" && !Co.jobs?.kit?.seen.has(j));
  /* What waits now: a job that waits for something else later is another thing on the list, so "later" and "done" are for this one only. */
  const now_ = (j) => j.state + (j.steps || []).filter((s) => s.state === "needs_you").map((s) => "." + s.key).join("");
  const yeses = (j) => (j.asks || []).filter((a) => a.kind === "approval").map(({ card: a, step }) => {
    const w = j.steps?.find((s) => s.key === step)?.who || j.lead, by = w?.name || "Netie", face = (size) => w?.face ? Look.who(w, { size, state: "waiting", look: "down" }) : leadOf(j, size);
    return { id: "a" + a.id, ref: "approval/" + a.id, order: 1, who: () => face(32), title: a.title, line: `${by} needs your OK`, at: a.at, open: j.open || "jobs/" + enc(j.id), view: (el) => { el.append(h("div", { class: "pre__who" }, face(40), h("p", {}, h("b", {}, by), ` works on ${j.title || j.goal}.`)), ...head(a.title, "Nothing happens until you allow it."), Co.approvalCard(a, answered, { bare: true })); } };
  });
  Look.needs("jobs", async () => { const all = await readJobs(); return [...all.flatMap(yeses), ...all.filter(waits).map((j) => ({
    id: "j" + j.id + ":" + now_(j), ref: !j.kind || j.kind === "job" ? "job/" + j.id : "", also: !!j.kind && j.kind !== "job", order: j.state === "ready" ? 2.5 : 1, who: () => leadOf(j, 32), title: j.title || j.goal, line: j.state === "needs_you" ? j.why || word(j.state) : word(j.state), at: j.ended_at || j.changed_at || j.made_at, open: j.open || "jobs/" + enc(j.id),
    view: (el) => {
      let card = null; try { card = Co.jobCard?.(j, {}) || null; } catch (e) { broke("the job card", e); }
      if (card) { el.append(card); return; }   /* it says the title and the reason, and has the one button that goes on */
      el.append(...head(j.title || j.goal, j.state === "needs_you" ? j.why : word(j.state)));
      el.append(facts([["State", word(j.state)], ["Steps", j.progress ? `${j.progress.done} of ${j.progress.all}` : ""], ["Lead", j.lead?.name], ["Check", j.result?.check?.looked], ["Result", j.result?.words]]));
      el.append(h("div", { class: "acts" }, link("Open job", "#/" + (j.open || "jobs/" + enc(j.id)), "btn btn--main")));
    } }))]; });
  /* One line for each job that runs, at most three, then All jobs. Nothing at all when nothing runs. */
  function running() {
    const now = jobs.filter((j) => RUNS.has(j.state)); if (!now.length) return null;
    return h("section", { class: "runs", "aria-label": "Running" }, now.slice(0, 3).map((j) => {
      const steps = j.steps || [], done = steps.filter((s) => s.state === "done" || s.state === "ready").length;
      return h("a", { class: "run", href: "#/" + (j.open || "jobs/" + enc(j.id)), "data-k": "run" + j.id, "data-row": "run" + j.id }, leadOf(j, 24), h("b", { class: "run__t" }, j.title || j.goal),
        steps.length > 0 && h("span", { class: "run__steps", role: "img", "aria-label": `${done} of ${steps.length} steps done` }, steps.map((s) => h("i", { "data-state": s.state, title: `${s.title}: ${word(s.state)}` }))),
        h("small", { class: "run__now" }, j.now || word(j.state)), h("time", { class: "run__at" }, took(j.started_at || j.made_at)));
    }), link(now.length > 3 ? `All jobs (${now.length})` : "All jobs", "#/jobs", "run__all"));
  }
  /* The one bell of the app (Co.jobs.on) says that a job changed, and it is still while nobody looks. Home that is on screen reads
     it again. Elsewhere only the numbers in the menu can differ, and only when a job came to another state: a helper at work rings
     every few seconds, and each count asks every part. */
  let bell = null, soon = 0; const was = new Map();
  function listen() {
    bell ||= Co.jobs?.on?.((x) => {
      const other = x.id ? was.get(x.id) !== x.state : !!x.back; if (x.id) was.set(x.id, x.state); if (!other && !(x.id && Co.route().page === "today")) return;
      if (other) { clearTimeout(soon); soon = 0; } soon ||= setTimeout(() => { soon = 0; if (Co.route().page === "today") again(); else Co.count(); }, other ? 250 : 1500);
    });
  }

  /* ---- Next: the next thing that needs this person, whatever kind it is. The server knows the jobs (GET /crew/jobs/next). When it
     names none, or the one that is open already, it is the first of Home's list that leads elsewhere. It is opened only when
     asked: after an answer it is offered, never opened. ---- */
  const here = () => location.hash.replace(/^#\/?/, "").split("?")[0], isHere = (open) => (here() + "/").startsWith(open + "/");   /* a step of a job is that job */
  async function nextOne() {
    try { const n = await api("/jobs/next"); if (n?.open && !isHere(n.open)) return n; } catch (e) { if (e.status === 0) throw e; }
    const xs = await Co.home.list(), x = xs.find((y) => y.open && !isHere(y.open)) || null;
    return x && { ref: x.ref, title: x.title, kind: String(x.ref || "").split("/")[0], open: x.open };
  }
  Co.next = {
    find: nextOne,
    async go() { const on = Co.from(), n = await nextOne().catch(() => null); if (n?.open) on(n.open, "Next: " + n.title); else Co.said("Nothing needs you"); return n; },
    async offer() { const n = await nextOne().catch(() => null); if (n?.open) Co.said("Next: " + n.title, { text: "Open", run: () => Co.go(n.open) }); else Co.said("All clear"); return n; },
  };
  Look.key("N", "Next that needs you", () => Co.next.go());   /* a page that has its own N keeps it there (company.js) */
  document.getElementById("barNext")?.addEventListener("click", () => Co.next.go());
  /* Answered here: Home is read again, and the next one is offered. */
  const answered = async () => { await again(); await Co.next.offer(); };

  /* Put away for today: kept in this browser, gone tomorrow. What waits still waits, and says so. */
  const away = { get() { try { const x = JSON.parse(localStorage.getItem("netie:away") || "{}"); return x.day === Co.iso() ? x.ids : []; } catch { return []; } }, set(ids) { try { localStorage.setItem("netie:away", JSON.stringify({ day: Co.iso(), ids })); } catch { /* private window */ } } };
  /* Home stands on parts that others write. One that breaks is left out and named; everything else stays. */
  const PARTS = { suggested: "What helpers suggest", questions: "Questions from the helpers", approvals: "What needs your yes", work: "Tasks and deals", mail: "Mail", ready: "What Netie has ready", jobs: "Jobs" };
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
    const own = new Set(found.filter((x) => !x.also).map((x) => x.open)), hid = new Set(away.get()), all = [...found.filter((x) => !x.also || !own.has(x.open)), ...mine]; all.sort((a, b) => a.order - b.order || (a.at || "").localeCompare(b.at || "")); return { all: all.filter((x) => !hid.has(x.id)), hidden: all.filter((x) => hid.has(x.id)).length, beyond: got.reduce((n, xs) => n + (xs.beyond || 0), 0), cuts: got.flatMap((xs) => xs.cuts || []), lost: [...lost].map(([name, n]) => `${PARTS[name] || name}: ${n ? Co.some(n, "thing") : "this part"} could not be shown just now.`) };
  }
  /* The same list, for the page that goes through it one by one (co-check.js). */
  Co.home = { away, helper: (name) => bots.find((b) => b.name === name), cheer: (name) => { const b = bots.find((x) => x.name === name); if (b) WAS.set(b.id, { s: "still", cheer: Date.now() + CHEER }); }, list: async () => { const g = (await gather())(); g.all.beyond = g.beyond; g.all.lost = g.lost; return g.all; } };
  /* The count beside Jobs is only what needs this person there: a plan to start, a question, a yes, a result to look at. */
  Co.today = async () => { const g = (await gather())(); g.all.total = g.all.length + g.beyond; Co.badge(document.getElementById("railJobs"), g.all.filter((x) => /^(jobs|trail|team)\//.test(x.open)).length); return g.all; };

  /* With no AI, a question to Netie or a helper gets no answer: Home says so and who can change it. */
  let noAI = false;
  const noAILine = () => h("p", { class: "home__noai", role: "status" }, h("b", {}, "No AI is connected, so Netie cannot answer yet."), !Co.access || Co.access.role === "owner" ? link("Connect one on the Vault page", "#/vault", "btn") : " Ask an owner to connect one.");

  const since = (t) => { const d = Co.stamp(t), m = (Date.now() - d) / 6e4, n = Co.daysFrom(Co.iso(d)); return m < 60 ? "just now" : n === 0 ? "at " + Co.clock(d) : n === -1 ? "yesterday" : Co.niceDay(Co.iso(d)); };

  /* ---- figures. They come a moment later than the page and keep their place ---- */
  function spark(xs) {
    if (!xs || xs.length < 3) return null; const lo = Math.min(...xs), hi = Math.max(...xs), pts = xs.map((v, i) => [2 + i * 116 / (xs.length - 1), 34 - (v - lo) / (hi - lo || 1) * 28]), line = "M" + pts.map((p) => p.map((n) => n.toFixed(1)).join(" ")).join("L");
    return Co.svg("svg", { class: "spark", viewBox: "0 0 122 38", "aria-hidden": "true" }, Co.svg("path", { class: "spark__u", d: `${line}L118 38L2 38Z` }), Co.svg("path", { d: line }), Co.svg("circle", { cx: pts.at(-1)[0].toFixed(1), cy: pts.at(-1)[1].toFixed(1), r: 3 }));
  }
  let figs = null, figsAt = 0, points = [];
  function figures() {
    const box = h("div", { class: "figs", "aria-label": "Figures", role: "group" });
    const put = () => box.replaceChildren(...(figs.length ? figs.map((f) => h("a", { class: "fig", href: "#/numbers?figure=" + enc(f.tile.id), "data-k": "fig" + f.title, "data-beside": "numbers?figure=" + enc(f.tile.id) }, h("h2", { title: f.title }, f.title), h("div", { class: "fig__s" }, Look.tally(h("p", { class: "fig__v" }), f.title, f.value), spark(f.line)), h("p", { class: "fig__n" }, f.note || f.when))).concat(Co.suite.dms(figs.map((f) => f.asks)) || []) : [h("p", { class: "figs__none mute" }, "No figures yet. ", link("Set up", "#/setup"))]));
    if (figs) put(); else Co.add(box, [...[0, 1, 2, 3].map(() => h("div", { class: "fig fig--soon" }, h("h2", {}, h("span", { class: "bone" })), h("div", { class: "fig__s" }, h("p", { class: "fig__v" }, h("span", { class: "bone" }))), h("p", { class: "fig__n" }, h("span", { class: "bone" })))), Co.suite.dms()]);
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

  /* ---- activity since yesterday: changes people made and work helpers did, newest first ---- */
  function changes(d) {
    if (!d.log && !d.past) return h("p", { class: "mute" }, "Activity could not load. Try again soon.");
    const start = Co.day(Co.plusDays(-1)), own = /^(create|update|delete|undo|import)$/;
    const all = [...(d.past || []).filter((x) => Co.at(x) >= start && !x.undone_by && x.action !== "undo").map((x) => ({ at: Co.at(x), who: x.who, text: Co.changeText(x), link: Co.changed(x) })), ...(d.log || []).filter((x) => Co.isHelper(x.who) && !own.test(x.action)).map((x) => ({ at: Co.at(x), who: x.who, text: Co.didText(x), link: Co.did(x), bad: /^Not done/.test(Co.didText(x)) }))].sort((a, b) => b.at - a.at);
    if (!all.length) return h("p", { class: "mute" }, "No changes since yesterday");
    return [h("ul", { class: "since" }, all.slice(0, 6).map((x) => h("li", { class: x.bad ? "is-bad" : null }, x.link || x.text, h("small", {}, `${Co.who(x.who) || "Someone"}, ${Co.iso(x.at) === Co.iso() ? "" : "yesterday "}${Co.clock(x.at)}`)))), link(all.length > 6 && (d.log || []).length < 200 && (d.past || []).length < 200 ? `All ${all.length} changes` : "All activity", "#/activity?days=1", "plain small")];
  }

  /* ---- the one list, with its preview ---- */
  const NAMES = { 1: "Needs reply", 2: "Ready to send", 2.5: "Ready", 3: "Late", 4: "Today", 5: "No next step" };
  let data = null, at = "", back = null;
  function queue() {
    const items = data.items; if (!items.some((x) => x.id === at)) at = items[0]?.id || "";
    const list = h("ol", { class: "q", "aria-label": "What needs you" }), pre = h("section", { class: "pre", "aria-label": "The one you picked", "aria-live": "polite" }); let group = 0;
    const rest = () => list.append(...data.cuts.filter((c) => c.order === group).map((c) => h("li", { class: "q__g q__cut" }, c.text, link("See all", "#/" + c.to))));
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
    const body = h("div", { class: "pre__b" }); try { x.view(body); } catch (e) { broke("the preview", e); body.replaceChildren(h("h2", {}, x.title), h("p", { class: "mute" }, "No preview. Open it to see it.")); } pre.press = body.press;
    pre.append(h("header", {}, h("button", { type: "button", class: "icon pre__back", "aria-label": "Back to the list", onclick: () => { pre.parentNode.dataset.open = ""; } }, icon("back")), h("span", {}, x.line), x.ref && Co.check && link("Review", "#/check?at=" + enc(x.ref), "btn btn--small"), h("button", { type: "button", class: "icon", title: "Open beside this page (Shift Enter)", "aria-label": "Open beside this page", hidden: innerWidth < 1280, onclick: () => Look.beside(x.open) }, icon("split")), h("a", { class: "icon", href: "#/" + x.open, title: "Open it (Enter)", "aria-label": "Open it" }, icon("open"))), body);
  }
  function choose(id, open) { at = id; const box = document.querySelector("#page .home__q"); if (!box) return; box.querySelectorAll(".q__b").forEach((b) => b.dataset.row === id ? b.setAttribute("aria-current", "true") : b.removeAttribute("aria-current")); box.show(); if (open && !wide()) { box.dataset.open = "1"; document.getElementById("page").scrollTo({ top: box.offsetTop - 60 }); } }
  const step = (n) => { const all = data.items, i = all.findIndex((x) => x.id === at), x = all[Math.max(0, Math.min(all.length - 1, i + n))]; if (!x) return; choose(x.id); document.querySelector(`#page [data-k="q${CSS.escape(x.id)}"]`)?.focus(); };
  async function finish() {
    const i = data.items.findIndex((x) => x.id === at), x = data.items[i]; if (!x) return; const next = data.items[i + 1] || data.items[i - 1];
    const gone = () => { data.items = data.items.filter((y) => y !== x); at = next?.id || ""; Co.redraw(); document.querySelector(`#page [data-k="q${CSS.escape(at)}"]`)?.focus({ preventScroll: true }); };
    if (x.done) { const undo = await Co.act(async () => { const u = await x.done(); return u || (() => {}); }); if (undo === undefined) return; back = async () => { await undo(); at = x.id; await again(true); }; gone(); }
    else { away.set([...away.get(), x.id]); back = async () => { away.set(away.get().filter((y) => y !== x.id)); at = x.id; await again(true); }; gone(); Co.said("Hidden until tomorrow", { text: "Undo", run: () => takeBack() }); }
    Co.count();
  }
  const takeBack = async () => { const f = back; back = null; if (!f) return; await f(); document.querySelector(`#page [data-k="q${CSS.escape(at)}"]`)?.focus({ preventScroll: true }); };
  const again = async () => { if (Co.route().page === "today") await Co.refresh(); };

  /* What comes next, so a quiet day still shows what is ahead. */
  function comes(tasks) {
    const list = (tasks || []).filter((t) => t.status !== "done" && t.due_on && (Co.daysFrom(t.due_on) > 0 || (Co.daysFrom(t.due_on) === 0 && t.due_time))).sort((a, b) => `${a.due_on} ${a.due_time || ""}`.localeCompare(`${b.due_on} ${b.due_time || ""}`)).slice(0, 5);
    return list.length > 0 && section("Next", "", h("ul", { class: "next" }, list.map((t) => h("li", {}, h("button", { type: "button", class: "plain name", onclick: () => Co.act(() => Co.taskForm(t)) }, Co.title(t)), h("small", { class: "mute" }, Co.due(t.due_on).text + (t.due_time ? ", " + t.due_time : ""))))));
  }

  /* ---- the first minute of a new copy. The one question stands in the page and covers nothing. Then three steps, each can
     be skipped: a name, one file or the made-up example, and one first job on made-up data that shows its plan, its helpers and
     its check. Kept in this browser: a step once done or skipped is not asked again. ---- */
  const firstKept = { get() { try { return JSON.parse(localStorage.getItem("netie:first") || "{}"); } catch { return {}; } }, set(v) { try { localStorage.setItem("netie:first", JSON.stringify({ ...firstKept.get(), ...v })); } catch { /* a private window */ } } };
  const FIRST_JOB = { business: "Which machine stood still longest this week, and what did it cost?", personal: "Plan my week from my tasks and my calendar" };
  function firstMinute() {
    const kept = firstKept.get(), personal = Co.edition === "personal", box = h("ol", { class: "first1", "aria-label": "First steps" });
    const skip = (k) => btn("Skip", () => { firstKept.set({ [k]: "skipped" }); Co.redraw(); }, { class: "btn--quiet" });
    const step = (k, n, title, body) => h("li", { class: "first1__s" + (kept[k] ? " is-done" : ""), "data-step": k }, h("span", { class: "first1__n", "aria-hidden": "true" }, kept[k] ? Look.icon("check") : String(n)), h("div", {}, h("h2", {}, title), kept[k] ? h("p", { class: "mute" }, kept[k] === "skipped" ? "Skipped" : kept[k]) : body(skip(k))));
    if (Co.menu?.asking) return h("section", { class: "first1__ask", "aria-label": "Who is it for" }, h("h2", {}, "For yourself or a company?"), h("div", { class: "acts" }, btn("Use for myself", () => Co.menu.answer("personal"), { class: "btn--main" }), btn("Use for a company", () => Co.menu.answer("business"))), h("p", { class: "mute small" }, "Change it at any time, at the top."));
    const name = h("input", { class: "input", name: "name", "aria-label": personal ? "Your name" : "Company name", placeholder: personal ? "Your name" : "Company name", maxlength: 120, autocomplete: personal ? "name" : "organization" });
    box.append(step("name", 1, "Name", (s) => h("form", { class: "quick", onsubmit: (e) => { e.preventDefault(); const v = name.value.trim(); if (!v) return; Co.act(async () => { const was = await api("/outputs/brand").catch(() => null); await api("/outputs/brand", { method: "PUT", json: { name: v, colors: was?.colors || [] } }); const b = document.getElementById("brandName"); if (b) b.textContent = v; firstKept.set({ name: v }); Co.redraw(); }); } }, name, h("button", { type: "submit", class: "btn btn--main" }, "Save"), s)));
    const pick = h("input", { type: "file", hidden: true, onchange: () => { const f = pick.files[0]; if (f) Co.act(async () => { const x = await api("/gather/start", { json: { company: kept.name && kept.name !== "skipped" ? kept.name : "First file" } }); await api(`/gather/${enc(x.setup_id)}/file?filename=${enc(f.name)}`, { method: "POST", body: f, headers: { "content-type": "application/octet-stream" } }); firstKept.set({ file: f.name }); Co.redraw(); }); } });
    box.append(step("file", 2, personal ? "One file" : "One file or example", (s) => h("div", { class: "acts" }, pick, btn("Add file", () => pick.click(), { class: "btn--main" }), !personal && btn("Use example", () => Co.act(async () => { await api("/factory", { json: {} }); firstKept.set({ file: "Made-up factory" }); Co.redraw(); })), s)));
    box.append(step("job", 3, "First job", (s) => { const out = h("div", { class: "first1__plan", "aria-live": "polite" }); return [h("p", {}, h("b", {}, FIRST_JOB[personal ? "personal" : "business"])), h("div", { class: "acts" }, btn("Run it", (e) => firstJob(out, e.currentTarget), { class: "btn--main" }), s), out]; }));
    return box;
  }
  /* The first job really runs, on made-up data: the plan, who does each step, and who checks it, as the server gives them. */
  async function firstJob(out, b) {
    const goal = FIRST_JOB[Co.edition === "personal" ? "personal" : "business"]; b.disabled = true;
    try {
      const j = await api("/jobs", { json: { goal, mode: "team", files: [], about: "made-up", start: false } });
      firstKept.set({ job: "Planned" }); Co.go("jobs/" + enc(j.id));   /* its page shows the plan as it is written, who does what, and Start */
    } catch (e) {
      if (e.status === 0) throw e; b.disabled = false;
      out.replaceChildren(h("p", { class: "mute" }, e.status === 404 || e.status === 405 ? "Jobs cannot run in this copy yet." : e.message), h("div", { class: "acts" }, btn("Open Jobs", () => makeJob(goal))));
    }
  }
  /* What was written goes to Jobs, into its box. Nothing starts: the person reads the plan and presses Start. */
  const makeJob = (text) => { if (Co.jobs?.make) return Co.jobs.make(text, {}); return Co.go("jobs?new=" + enc(text)); };
  Co.makeJob = makeJob;
  const needsBox = () => { const say = h("input", { class: "input", "data-k": "home-say", "aria-label": "What needs doing?", placeholder: "What needs doing?", maxlength: 4000, autocomplete: "off" });
    const all = h("p", { class: "mute small", hidden: !Co.several }, "Everybody here can open a job. What you ask in your own chat with Netie stays yours."); Co.known.then(() => { all.hidden = !Co.several; });
    return h("div", {}, h("form", { class: "home__say", onsubmit: (e) => { e.preventDefault(); const t = say.value.trim(); if (t) makeJob(t); else say.focus(); } }, say, h("button", { type: "submit", class: "btn btn--main" }, "Make job")), all); };

  /* ---- the helpers on one line ---- */
  const CHEER = 4200; let floor = null;
  function crew() {
    const el = h("nav", { class: "crew", "aria-label": "Your helpers" }); floor = el;
    const wants = (b) => data.items.find((x) => x.by === b.name || x.open === "messages/" + enc(b.id));
    el.sync = () => {
      const old = new Map([...el.children].map((c) => [c.dataset.id, c])), shown = bots.filter((b) => !b.hidden).sort((a, b) => !!wants(b) - !!wants(a)).slice(0, 7);
      el.replaceChildren(...shown.map((b) => {
        const x = wants(b), now = x ? "waiting" : Co.chat.stateOf(b), was = WAS.get(b.id) || {}; if (was.s !== now) WAS.set(b.id, { s: now, cheer: was.s === "working" && now === "still" ? Date.now() + CHEER : was.cheer });
        const left = (WAS.get(b.id).cheer || 0) - Date.now(), st = left > 0 ? "done" : now; if (left > 0) setTimeout(() => { if (floor === el && el.isConnected) el.sync(); }, left + 20);
        const a = old.get(b.id) || h("a", { class: "crew__b", "data-id": b.id, "data-k": "crew" + b.id, title: b.job }, Look.who(b, { size: 44, state: st, look: "down" }), h("b", {}), h("small", {})), [face, name, line] = a.children;
        a.href = "#/" + (x?.by ? "today" : "messages/" + enc(b.id)); a.onclick = x?.by ? (e) => { e.preventDefault(); choose(x.id, true); } : null; a.dataset.s = st;
        if (face.dataset.state !== st) face.set(st); name.textContent = b.name; line.textContent = { done: "Done", waiting: "Needs you", working: b.now || "Working" }[st] || "Ready"; return a;
      }));
    };
    el.sync(); return el;
  }

  /* ---- the page. On top only what runs; then the one list. With nothing at all: All clear and one box ---- */
  function draw(el) {
    const d = data, n = d.items.length + d.beyond, personal = Co.edition === "personal", fk = firstKept.get(), first = Co.menu?.asking || (d.isNew && !fk.closed && !(fk.name && fk.file && fk.job));
    const say = first ? (Co.menu?.asking ? "Welcome" : "First steps") : !n ? "All clear" : `${n.toLocaleString("en-GB")} to review`;
    el.append(h("header", { class: "head brief" }, h("h1", {}, say), h("div", { class: "acts" }, !first && btn("Next", () => Co.next.go(), { class: "brief__next", title: "Next that needs you (N)" }), first && !Co.menu?.asking && btn("Close", () => { firstKept.set({ closed: true }); Co.redraw(); }, { class: "btn--quiet" }), n > 0 && Co.check && (!Co.access || Co.access.activity) && link("Review", "#/check", "btn brief__check"), n > 0 && !personal && btn("New deal", () => Co.act(() => Co.dealForm(null)), { class: "writes money-only" }), n > 0 && btn("New task", () => Co.act(() => Co.taskForm(null)), { class: "writes" }))));
    if (first) { el.append(firstMinute()); return; }
    const runs = part("Running", running), hid = d.hidden > 0 && h("p", { class: "mute small home__hid" }, `${Co.some(d.hidden, "thing")} hidden until tomorrow. `, h("button", { type: "button", class: "plain small", onclick: () => { away.set([]); again(); } }, "Show"));
    if (runs) el.append(runs);
    if (bots.length) el.append(part("Your helpers", crew));
    if (!n) { el.append(h("div", { class: "home home--clear" }, h("div", { class: "home__m" }, needsBox(), noAI && noAILine(), hid))); return; }
    const ready = part("What Netie has ready", () => Look.slot("today-ready")?.()), stand = !personal && h("div", { class: "home__stand" }, part("What stands out", () => Co.standOut?.(points)) || null), figures_ = !personal && part("Figures", figures), news = (!Co.access || Co.access.activity) && part("Activity", () => section("Activity", "", changes(d))), next = part("Next", () => comes(d.tasks));
    const bill = !personal && (!Co.access || Co.access.money) && part("Billing", unbilled);
    el.append(h("div", { class: "home" }, h("div", { class: "home__m" }, queue(), d.lost.length > 0 && h("p", { class: "mute small home__lost", role: "status" }, d.lost.join(" "), " Everything else is here."), noAI && noAILine(), ready, next, hid), h("aside", { class: "home__s" }, bill, figures_, stand, news)));
  }
  Co.page("today", { title: "Home", icon: "today", draw, async render(el) {
    listen();
    const start = Co.day(Co.plusDays(-1)).toISOString();
    const [list, log, past, acc, room] = await Promise.all([gather(), api("/activity" + Co.qs({ since: start, limit: 200 })).then((r) => rows(r, "entries", "activity"), () => null), api("/company/history?limit=200").then((r) => rows(r, "history"), () => null), Co.accounts().catch(() => null), Co.netie ? Co.netie.api("/room").catch(() => null) : null]), tasks = await Co.list("tasks").catch(() => []);
    noAI = (room ? room.model_ok : (await api("/bots/status").catch(() => null))?.model_ok) === false;
    if (!list().all.length && !figs) await numbers();
    const got = list();
    data = { tasks, items: got.all, hidden: got.hidden, beyond: got.beyond, cuts: got.cuts, lost: got.lost, log, past, isNew: !got.all.length && !got.hidden && !got.lost.length && !!acc && !acc.length && !figs?.length && !bots.length }; draw(el);
  }, keys(e) {
    if (!data?.items.length) return false; const k = e.key.toLowerCase(), pre = document.querySelector("#page .pre");
    if (k === "j" || e.key === "ArrowDown") { step(1); return true; } if (k === "k" || e.key === "ArrowUp") { step(-1); return true; }
    if (k === "e") { finish(); return true; } if (k === "z" && back) { Co.act(takeBack); return true; }
    if (/^[1-4]$/.test(e.key) && pre?.press) return pre.press(+e.key - 1);
    if (e.key === "Enter" && (e.target === document.body || e.target.closest?.(".q__b, #page") && !e.target.closest("a, button:not(.q__b), input"))) { const x = data.items.find((y) => y.id === at); if (x) { Co.go(x.open); return true; } }
    return false;
  } });
  for (const [k, t] of [["J", "The next one"], ["K", "The one before"], ["Enter", "Open it"], ["E", "Done, or put away for today"], ["Z", "Take the last one back"], ["1 to 4", "Press a choice of the question"]]) Look.key(k, t, null, "Home");
  Look.news((b) => { if (Co.route().page !== "today" || !data) return; queueMicrotask(() => { if (floor?.isConnected) floor.sync(); }); const was = JSON.stringify(bots.map((x) => [x.id, x.questions, x.needs_you])); bots = b.map((x) => ({ team: [], ...x })); if (was === JSON.stringify(bots.map((x) => [x.id, x.questions, x.needs_you]))) return; if (bots.some((x) => x.questions || x.needs_you)) again(); });
})();

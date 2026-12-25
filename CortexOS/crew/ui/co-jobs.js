"use strict";
/* Jobs: one goal, done by a few helpers. This is what the other pages share: a job as a card, its state, its marks and one
   bell. The pages themselves are in co-jobs-page.js, which comes when Jobs is opened. The contract is docs/JOBS.md.

     Co.jobCard(job, {small, live})  a job as a card, for any width. job: a Card or a Job of the contract, or only its id. It keeps
                                     itself up to date while it is on the page, unless live is false. small: the title, the
                                     state and the one thing to press
     Co.jobs.state(state)            an element with the icon and the word. Its .word and its .icon give each of them alone
     Co.jobs.line(steps)             the steps as small marks, wave by wave: what stands close together runs side by side
     Co.jobs.make(text, {files, mode, room, about})   opens Jobs with the box filled. Nothing starts. Without a text the
                                     box is opened as it was left, for a plus or a "New job"
     Co.jobs.next()                  goes to the next thing that needs this person, as the key N does (Co.next in co-today.js)
     Co.jobs.on(fn)                  fn({id, state}) when the bell rings, fn({}) when anything may have changed, fn({back: true}) when
                                     somebody looks at the app again or the line to the server was broken; gives back how to stop. It is one bell for the whole app: open
                                     no second one. It rings at each thing a helper does, so ask for little then

   The same marks stand on a card, at the head of a job and in its plan: the plan is the progress. A tick is earned. A step has
   it from the checker, a job only from the person. What a helper, a file or another app wrote goes in as text nodes only. */
(() => {
  const { h, svg, btn, api } = Co, enc = encodeURIComponent, doc = document, $ = (id) => doc.getElementById(id), icon = Look.icon;
  Object.assign(Look.ICONS, { upward: "M12 19V5.5M6 11.5l6-6 6 6", downward: "M12 5v13.500M6 12.500l6 6 6-6", board: "M4.5 5h4v14h-4zM10 5h4v9h-4zM15.5 5h4v11.5h-4z", note: "M5 5.5h14V16h-7l-4 3.5V16H5z", lock: "M6.5 11h11v8.5h-11zM9 11V8.500a3 3 0 0 1 6 0V11", clip: "M19 11.5l-7.6 7.6a4.6 4.6 0 0 1-6.5-6.5l8.2-8.2a3.1 3.1 0 0 1 4.4 4.4l-8 8a1.6 1.6 0 0 1-2.3-2.3l7.3-7.3" });
  const phone = () => innerWidth <= 760, coarse = () => matchMedia("(pointer: coarse)").matches, viewer = () => Co.access?.role === "viewer";
  const post = (path, json = {}, method = "POST") => api("/jobs/" + path, { method, json });

  /* ---- words ---- */
  const low = (t) => String(t || "").replace(/^\p{Lu}(?=\p{Ll}| \p{Ll})/u, (c) => c.toLowerCase()), and = (xs) => xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs.at(-1)}`;
  const put = (el, v) => { if (el.textContent !== v) el.textContent = v; return el; };
  /* A part of the page is drawn again only when what it shows is different, so nothing flickers and half-written words stay. */
  function part(el, sees, make) {
    const key = JSON.stringify(sees); if (el.sees === key) return false; el.sees = key;
    const had = el.contains(doc.activeElement) ? doc.activeElement.dataset.k : ""; el.replaceChildren(); Co.add(el, [make()]);
    if (had) el.querySelector(`[data-k="${CSS.escape(had)}"]`)?.focus({ preventScroll: true }); return true;
  }
  const ms = (t) => { const d = t && Co.stamp(t); return d ? d.getTime() : 0; }; let skew = 0; const clock = () => Date.now() + skew;
  const took = (s) => s < 60 ? "<1 min" : s < 3600 ? `${Math.floor(s / 60)} min` : `${Math.floor(s / 3600)} h ${Math.floor(s % 3600 / 60)} min`;
  const since = (from, to) => took(Math.max(0, (to ? ms(to) : clock()) - ms(from)) / 1000);
  function when(t) { const d = t && Co.stamp(t); if (!d) return ""; const s = (clock() - d) / 1000, n = Co.daysFrom(Co.iso(d)); return s < 60 ? "Now" : s < 3600 ? `${Math.floor(s / 60)} min` : n === 0 ? Co.clock(d) : n === -1 ? "Yesterday" : n > -7 ? d.toLocaleDateString("en-GB", { weekday: "long" }) : Co.niceDay(Co.iso(d)); }

  /* ---- the marks: a state by its shape first, then by its colour ---- */
  const WORD = { planning: "Planning", plan: "Plan ready", waiting: "Waiting", working: "Working", checking: "Checking", needs_you: "Needs you", ready: "Ready", done: "Done", stopped: "Stopped", failed: "Not finished" };
  const O = (r, cls, more) => ["circle", { cx: 9, cy: 9, r, class: cls, ...more }], P = (d, cls = "l") => ["path", { d, class: cls }], DISC = O(8, "f"), RING = O(6.7, "l");
  const SHAPE = {
    planning: [O(6.7, "l jb-turn", { "stroke-dasharray": "4.2 2.82" })], plan: [P("M4.400 2.800h9.200v12.400H4.400z"), P("M7 7h4M7 10.500h4")], waiting: [RING],
    working: [O(6.7, "l is-faint"), P("M9 2.300a6.700 6.700 0 0 1 6.700 6.700", "l jb-turn"), O(2.3, "f")], checking: [P("M1.400 9C3.400 5.700 5.900 4 9 4s5.600 1.700 7.600 5c-2 3.300-4.500 5-7.600 5S3.400 12.300 1.400 9z"), O(2.3, "f jb-read")],
    needs_you: [DISC, P("M9 4.900v4.900M9 12.900v.1", "c")], ready: [DISC], done: [DISC, P("M5.400 9.300l2.400 2.400 4.800-5.100", "c")], stopped: [RING, P("M6.500 6.500h5v5h-5z", "f")], failed: [DISC, P("M6.400 6.400l5.200 5.200M11.600 6.400l-5.200 5.200", "c")],
  };
  function mark(state, more = "") {
    const el = h("i", { class: "jb-m" + more, "aria-hidden": "true" });
    el.set = (s) => { if (el.dataset.st === s) return el; el.dataset.st = s; el.replaceChildren(svg("svg", { viewBox: "0 0 18 18" }, (SHAPE[s] || SHAPE.waiting).map(([t, p]) => svg(t, p)))); return el; };
    return el.set(state);
  }
  function stateOf(s) { const word = WORD[s] || Co.sentence(s), el = h("span", { class: "jb-state", "data-st": s }, mark(s), h("b", {}, word)); el.word = word; Object.defineProperty(el, "icon", { get: () => mark(s) }); return el; }
  /* A finished step that nobody checked has a full disc, not a tick. A card does not say who checked: there a step that is done was. */
  const last = (s) => s.tries?.find((t) => t.n === s.picked) || s.tries?.findLast((t) => t.who?.id === s.who?.id) || s.tries?.at(-1), shown = (s) => s.state === "done" && s.tries && !last(s)?.check ? "ready" : s.state;
  const waves = (steps) => { const by = new Map(); for (const s of steps) by.set(s.wave || 0, [...(by.get(s.wave || 0) || []), s]); return [...by].sort((a, b) => a[0] - b[0]).map(([, xs]) => xs); };
  const counted = (steps) => { const by = new Map(); for (const s of steps) by.set(s.state, (by.get(s.state) || 0) + 1); return `${Co.some(steps.length, "step")}: ${[...by].map(([s, n]) => `${n} ${low(WORD[s] || s)}`).join(", ")}`; };
  function line(steps, el = h("span", { class: "jb-line", role: "img" })) {
    const all = waves(steps), shape = all.map((w) => w.map((s) => s.key).join()).join("|");
    if (el.shape !== shape) { el.shape = shape; el.marks = new Map(steps.map((s) => [s.key, mark(shown(s))])); el.replaceChildren(...all.flatMap((w, i) => [...(i ? [h("i", { class: "jb-line__t" })] : []), h("span", { class: "jb-line__w" + (w.length > 1 ? " is-many" : "") }, w.map((s) => el.marks.get(s.key)))])); }
    for (const s of steps) el.marks.get(s.key).set(shown(s)); el.setAttribute("aria-label", counted(steps)); return el;
  }

  /* Netie is the square logo, a helper has a face of its own. */
  const isNetie = (w) => !w || w.id === "netie" || (!w.face && w.name === "Netie"), DOES = { working: "working", checking: "working", needs_you: "waiting", done: "done" };
  const face = (w, size, state = "still", look = "right") => isNetie(w) ? Look.face(state === "working" ? "thinking" : "still", { size }) : Look.who(w, { size, state, look });
  function faces(job, most = 3) {
    const by = new Map(); for (const s of job.steps) { const k = s.who?.id || s.who?.name || "netie"; if (!by.has(k) || s.state === "working") by.set(k, s); }
    const all = [...by.values()], names = and(all.map((s) => s.who?.name || "Netie"));
    return h("span", { class: "jb-faces", role: "img", "aria-label": names, title: names }, all.slice(0, most).map((s) => face(s.who, 22, DOES[s.state], "down")), all.length > most && h("small", {}, "+" + (all.length - most)));
  }

  /* ---- the one line of a job ---- */
  const checked = (c) => !c ? "" : c.state === "passed" ? `Checked, ${c.looked}` : c.state === "unsure" ? c.reasons[0] || `Not sure, ${c.looked}` : `Sent back: ${low(c.reasons[0] || c.looked)}`;
  /* What the checker did, in a line or two: what it compared, and what it sent back before that. */
  const times = (n) => n === 1 ? "once" : n === 2 ? "twice" : `${n} times`;
  const checks = (c, back, why) => h("ul", { class: "jb-checks" }, c && h("li", { class: "is-" + c.state }, mark(c.state === "passed" ? "done" : "needs_you"), h("span", {}, h("b", {}, c.state === "passed" ? "Checked" : "Not sure"), " ", c.looked)), back > 0 && h("li", { class: "is-back" }, icon("undo"), h("span", {}, h("b", {}, `Sent back ${times(back)}`), back > 1 ? ", last: " : ": ", why)));
  /* How often its helper had a step in a row: the last time, and each one before it that came back. */
  const tried = (s) => { const mine = (s.tries || []).filter((t) => t.who?.id === s.who?.id); let n = 1; while (n < mine.length && mine.at(-n - 1).check?.state === "sent_back") n++; return n; };
  /* What it could not settle, and why. The page that shows it has the presses. */
  const odd = (c, about, acts) => h("section", { class: "jb-odd", "aria-label": "The checker is not sure" }, h("h3", {}, face(c.by, 28, "waiting"), h("span", {}, c.tried > 1 ? `Not sure after ${c.tried} tries` : "Not sure"), h("small", {}, c.looked)), about, h("ul", {}, c.reasons.map((t) => h("li", {}, t))), acts);
  const order = (steps) => waves(steps).map((w, i) => and(w.map((s, k) => i || k ? low(s.title) : s.title))).join(", then ");
  function says(j) {
    const ask = j.asks?.[0]?.card;
    if (j.state === "planning") return `${j.lead?.name || "Netie"} writes the plan`; if (j.state === "plan") return order(j.steps);
    if (j.state === "needs_you") return ask?.question || ask?.title || j.why || checked(j.result?.check); if (j.state === "ready") return checked(j.result?.check) || "Finished, for you to look at";
    if (j.state === "done") return j.result?.files?.length ? and(j.result.files.slice(0, 2).map((f) => f.name)) + (j.result.files.length > 2 ? ` and ${j.result.files.length - 2} more` : "") : ""; if (j.state === "stopped") return j.why || "What was made is kept";
    return j.state === "failed" ? brokeOff(j) : j.now || j.why || "";
  }
  /* Why it broke off, once for all steps that did for the same reason. */
  const whys = (j) => [...new Set(j.steps.filter((s) => s.state === "failed").map((s) => s.why))], brokeOff = (j) => { const n = j.steps.filter((s) => s.state === "failed").length, all = whys(j); return n < 2 ? j.why : all.length > 1 ? `${n} steps broke off` : all[0] || j.why; };
  /* The way on of a job that stands still: Start again from where it was, or the steps that broke off once more. "" when there is none for this person. */
  const wayOn = (j) => j.kind !== "job" || viewer() ? "" : j.state === "stopped" && j.can?.start ? "Go on" : j.state === "failed" && j.steps.some((s) => s.state === "failed") ? "Try again" : "";
  const goOn = (j) => j.state === "stopped" ? post(`${enc(j.id)}/start`, { seal: j.seal }) : post(`${enc(j.id)}/again`);
  const RUNS = ["planning", "waiting", "working", "checking"], stamp = (j) => ["working", "checking"].includes(j.state) && j.started_at ? since(j.started_at) : when(j.changed_at || j.made_at);

  /* A job that broke off waits for a look, once. What was seen is remembered in this browser. */
  const SEEN = "netie:jobs-seen", seen = { all() { try { return JSON.parse(localStorage.getItem(SEEN) || "{}"); } catch { return {}; } }, has: (j) => (seen.all()[j.id] || "") >= (j.changed_at || ""), add(j) { if (seen.has(j)) return; try { localStorage.setItem(SEEN, JSON.stringify(Object.fromEntries([...Object.entries(seen.all()).filter(([k]) => k !== j.id).slice(-150), [j.id, j.changed_at]]))); } catch { /* a private window */ } } };

  /* ---- one bell for the whole page. Nothing is asked while the page is hidden ---- */
  const EARS = new Set(); let bell = null, slow = 0;
  const ring = (x) => { for (const fn of [...EARS]) fn(x); };
  function tune() {
    const want = EARS.size > 0 && !doc.hidden; if (!want) { bell?.close(); bell = null; clearInterval(slow); slow = 0; return; } if (bell) return;
    const born = performance.now(), mine = bell = Co.stream("/crew/jobs/events"); slow ||= setInterval(() => ring({}), 25000);   /* in case the bell broke */
    mine.addEventListener("job", (e) => { let x = {}; try { x = JSON.parse(e.data); } catch { /* then everything is looked at */ } ring(x); });
    /* What happened before the line stood was heard by nobody. When it took a while everybody looks once. A line that broke comes back by
       itself and says "resync" (co-bell.js). */
    mine.addEventListener("resync", () => ring({ back: true })); mine.onopen = (e) => { if (!e.data && performance.now() - born > 200) ring({}); };
    /* Who may not hear jobs at all does not knock again and again. */
    mine.onerror = () => { if (bell !== mine || mine.readyState !== 2 || mine.status === 403) return; bell = null; setTimeout(tune, 30000); };
  }
  const on = (fn) => { EARS.add(fn); tune(); return () => { EARS.delete(fn); tune(); }; };
  doc.addEventListener("visibilitychange", () => { tune(); if (!doc.hidden && EARS.size) ring({ back: true }); });

  /* ---- a job as a card ---- */
  const at = (j) => "#/" + (j.open || "jobs/" + enc(j.id)), CHANGED = "The plan changed. This is the new one.", TOLD = new Map();
  /* An answer takes a moment. It takes along who is still where the press was; who has gone somewhere else gets a line with a way there. */
  const staying = () => { const from = location.hash; return (id, words) => { if (location.hash === from) Co.go("jobs/" + enc(id)); else Co.said(words, { text: "Open", run: () => Co.go("jobs/" + enc(id)) }); }; };
  /* A start is for the plan that was shown. When it is not that one any more, the job opens and shows the new one. */
  async function begin(job, then) { const lead = staying(); try { then(await post(`${enc(job.id)}/start`, { seal: job.seal })); } catch (e) { if (e.status !== 409) throw e; TOLD.set(job.id, CHANGED); lead(job.id, CHANGED); } }
  const LIVE = new Set(); let deaf = null;
  function heard(x) {
    for (const c of [...LIVE]) { if (!c.el.isConnected) { if (Date.now() - c.born > 15000) LIVE.delete(c); } else if (x.id ? x.id === c.id : !["done", "stopped"].includes(c.job?.state)) c.load(); }
    if (!LIVE.size) { deaf?.(); deaf = null; }
  }
  class Card {
    constructor(job, { small = false, live = true, record = false } = {}) {
      this.id = typeof job === "string" ? job : job.id; this.small = small;
      this.name = h("a", { class: "jb-card__t", "data-row": this.id, "data-k": "jb" + this.id, "data-record": record ? this.id : null }); this.tags = h("span", { class: "jb-card__g" }); this.time = h("time", { class: "jb-card__w" });
      this.state = h("span"); this.now = h("span", { class: "jb-card__now" }); this.line = h("span"); this.who = h("span"); this.do = h("div", { class: "jb-card__d" });
      this.el = h("article", { class: "jb-card" + (small ? " jb-card--small" : "") }, h("div", { class: "jb-card__in" }, h("div", { class: "jb-card__a" }, this.name), this.time, h("p", { class: "jb-card__n" }, this.state, " ", this.now), h("div", { class: "jb-card__m" }, this.line, this.who, this.tags), this.do)); this.el.card = this;
      if (typeof job === "string") { this.name.href = "#/jobs/" + enc(job); put(this.name, "A job"); this.load(); } else this.put(job);
      if (live) { this.born = Date.now(); LIVE.add(this); deaf ||= on(heard); }
    }
    async load() { try { const n = this.pressed, j = await api("/jobs/" + enc(this.id)); if (n !== this.pressed) return this.load(); this.put(j); } catch (e) { if (e.status === 404) this.el.remove(); } }
    put(j) {
      this.job = j; this.el.dataset.st = j.state; this.name.href = at(j); put(this.name, j.title).title = j.title; put(this.now, says(j)); put(this.time, stamp(j));
      part(this.tags, [j.mode, j.private, j.kind], () => [j.mode === "race" && h("span", { class: "chip" }, "Race"), j.kind !== "job" && h("span", { class: "chip" }, Co.sentence(j.kind)), j.private && h("span", { class: "jb-lock", role: "img", "aria-label": "Only you see this", title: "Only you see this" }, icon("lock"))]);
      part(this.state, j.state, () => stateOf(j.state)); if (j.steps.length > 1) { if (!this.marks) this.line.replaceWith(this.line = this.marks = line(j.steps)); else line(j.steps, this.marks); }
      if (!this.small) part(this.who, j.steps.map((s) => [s.who?.id, s.who?.name, s.state]), () => j.steps.length > 0 && faces(j)); part(this.do, [j.state, j.seal, j.can?.start, viewer(), seen.has(j), wayOn(j)], () => this.press(j)); return this;
    }
    /* The one thing to press now. A job that runs by itself has none. */
    press(j) {
      const go = (text, cls = "") => h("a", { class: "btn " + cls, href: at(j), "data-k": "do" + j.id, "aria-label": `${text}: ${j.title}` }, text); if (viewer()) return null;
      const run = (text, fn) => h("button", { type: "button", class: "btn", "data-k": "do" + j.id, "aria-label": `${text}: ${j.title}`, onclick: (e) => { const b = e.currentTarget; b.disabled = true; Co.act(fn).finally(() => { b.disabled = false; }); } }, text), now = (got) => { this.pressed = (this.pressed || 0) + 1; this.put(got); this.changed?.(got); };
      if (j.state === "plan" && j.can?.start) return run("Start", () => begin(j, now)); if (wayOn(j)) return run(wayOn(j), async () => now(await goOn(j)));
      return j.state === "needs_you" ? go("Answer", "btn--ask") : j.state === "ready" || (j.state === "failed" && !seen.has(j)) ? go("Look") : null;
    }
  }
  Co.jobCard = (job, opt) => new Card(job, opt).el;

  /* ---- the next thing that needs this person ---- */
  const upNext = () => api("/jobs/next").catch(() => null);
  /* When the server names the job that is open, the one after it is taken from the list. */
  async function following(id) { const x = await upNext(); if (!x || x.open !== "jobs/" + id) return x; const all = (await api("/jobs")).jobs.filter((j) => j.id !== id && ["needs_you", "ready", "plan"].includes(j.state)); all.sort((a, b) => rank(a) - rank(b) || ms(a.changed_at) - ms(b.changed_at)); return all[0] ? { title: all[0].title, open: all[0].open || "jobs/" + all[0].id } : null; }
  const rank = (j) => ({ needs_you: 0, failed: 1, ready: 2, plan: 3, planning: 4 }[j.state] ?? 5);
  const next = () => Co.next.go();

  /* ---- what the box holds, before it is sent. Any page can fill it, and nothing starts by that ---- */
  const EMPTY = () => ({ text: "", files: [], mode: "team", room: "", about: "", way: null, hand: null, focus: false }), DRAFT = EMPTY();
  function make(text = "", { files = [], mode = "team", room = "", about = "", way = null } = {}) { if (text || files.length) Object.assign(DRAFT, EMPTY(), { text: String(text).slice(0, 4000), files: files.map((f) => ({ ...f })), mode, room, about, way }); DRAFT.focus = true; if (!kit.here?.refill?.()) Co.go("jobs"); }

  /* here: what stands on the page of Jobs, the list or one job, while it is open */
  const kit = { here: null, hear: (read_at) => { skew = ms(read_at) - Date.now(); }, phone, coarse, viewer, post, low, and, put, part, ms, since, when, mark, last, shown, waves, isNetie, face, DOES, checked, checks, times, tried, odd, says, RUNS, stamp, seen, rank, following, CHANGED, TOLD, staying, begin, Card, EMPTY, DRAFT, whys, wayOn, goOn };
  Co.jobs = { state: stateOf, line, next, on, make, WORD, kit };
  for (const [k, t] of [["J", "The next one"], ["K", "The one before"], ["Enter", "Open it"], ["S", "Start"], ["A", "Answer"], ["C", "Comment"], ["B", "Board or list"]]) Look.key(k, t, null, "Jobs");
  /* The pages are fetched while nothing else happens, so the first press on Jobs does not wait for them. */
  addEventListener("load", () => setTimeout(() => (globalThis.requestIdleCallback || setTimeout)(() => Co.load?.("jobs").catch(() => {})), 2500), { once: true });
})();

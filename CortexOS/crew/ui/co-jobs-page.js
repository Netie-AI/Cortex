"use strict";
/* The pages of Jobs: everything in flight, then one job from its plan to its result. What other pages share is in co-jobs.js,
   the contract is docs/JOBS.md. #/jobs, #/jobs/<id>, #/jobs/<id>/<step>, and #/jobs?new=<text>&from=<app>&ref=<url> (docs/SUITE.md).

   The plan is the progress: the same steps in the same order, before the start, while they run and beside the result.
   What a helper, a file or another app wrote goes in as text nodes only. */
(() => {
  const { h, svg, btn, api } = Co, enc = encodeURIComponent, doc = document, $ = (id) => doc.getElementById(id), icon = Look.icon;
  const { state: stateOf, line, on, make, WORD, kit } = Co.jobs, { phone, coarse, viewer, post, low, and, put, part, ms, since, when, mark, last, shown, waves, isNetie, face, DOES, checked, times, says, RUNS, stamp, seen, rank, following, CHANGED, TOLD, begin, Card, EMPTY, DRAFT, whys, wayOn, goOn } = kit;
  /* What needs a width or a scroll waits until the shell has put the page on the screen. */
  const once = (el, fn, tries = 240) => requestAnimationFrame(() => el.isConnected ? fn() : tries && once(el, fn, tries - 1));

  /* ---- the box: what needs doing. It fills, it plans, it never starts ---- */
  const seg = (label, items, now, pick, cls = "") => {
    const el = h("div", { class: "jb-seg " + cls, role: "group", "aria-label": label }, items.map(([k, t]) => h("button", { type: "button", value: k, "aria-pressed": String(k === now), "data-k": "seg-" + k, onclick: () => { el.set(k); pick(k); } }, t)));
    el.set = (k) => { for (const b of el.children) b.setAttribute("aria-pressed", String(b.value === k)); }; return el;
  };
  const tool = (name, label, run, more = {}) => h("button", { type: "button", title: label, "aria-label": label, onclick: run, ...more, class: "icon " + (more.class || "") }, icon(name));
  const grow = (el, most = 220) => { el.style.height = "auto"; el.style.height = Math.min(el.scrollHeight, most) + "px"; };
  class Box {
    constructor() {
      this.text = h("textarea", { class: "jb-box__t", rows: 1, maxlength: 4000, "data-k": "jb-goal", "aria-label": "What needs doing?", placeholder: "What needs doing?", oninput: () => { DRAFT.text = this.text.value; grow(this.text); }, onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !coarse()) { e.preventDefault(); this.el.requestSubmit(); } else if (e.key === "Escape") this.text.blur(); }, onpaste: (e) => { const f = [...e.clipboardData.files]; if (f.length) { e.preventDefault(); this.add(f); } } });
      this.pick = h("input", { type: "file", multiple: true, hidden: true, onchange: () => { this.add([...this.pick.files]); this.pick.value = ""; } });
      this.way = h("p", { class: "jb-box__w" }); this.files = h("div", { class: "jb-box__f" }); this.hint = h("p", { class: "jb-box__h", role: "status" }); this.go = h("button", { type: "submit", class: "btn btn--main" }, "Plan");
      this.mode = seg("How", [["team", "Team"], ["race", "Race"]], DRAFT.mode, (k) => { DRAFT.mode = k; this.draw(); });
      const over = (e, on_) => { if (!e.dataTransfer?.types.includes("Files")) return; e.preventDefault(); this.el.classList.toggle("is-over", on_); };
      this.el = h("form", { class: "jb-box", onsubmit: (e) => { e.preventDefault(); this.send(); }, ondragover: (e) => over(e, true), ondragleave: (e) => over(e, false), ondrop: (e) => { over(e, false); this.add([...e.dataTransfer.files]); } },
        this.way, this.text, this.files, h("div", { class: "jb-box__r" }, tool("clip", "Add files", () => this.pick.click()), this.pick, this.mode, this.hint, this.go));
      this.fill();
    }
    fill(focus = DRAFT.focus) { DRAFT.focus = false; this.text.value = DRAFT.text; this.mode.set(DRAFT.mode); this.draw(); once(this.el, () => { grow(this.text); if (focus) { this.text.focus(); this.text.setSelectionRange(DRAFT.text.length, DRAFT.text.length); } }); }
    add(files) { DRAFT.files.push(...files.map((f) => ({ name: f.name, file: f }))); this.draw(); this.text.focus(); }
    draw() {
      const w = DRAFT.way; this.way.replaceChildren(...(w ? [`From ${w.name}`, h("a", { href: w.url, rel: "noreferrer" }, "Back to it")] : []));
      put(this.hint, DRAFT.mode === "race" ? "Two or three try. The best is picked." : Co.several && !DRAFT.room ? "Everybody here can open it." : "");
      this.files.replaceChildren(...DRAFT.files.map((f, i) => h("button", { type: "button", class: "ms-chip", title: "Leave it out", "aria-label": `Leave out ${f.name}`, onclick: () => { DRAFT.files.splice(i, 1); this.draw(); } }, icon("file"), h("span", {}, f.name), icon("close"))));
    }
    async send() {
      const goal = this.text.value.trim(); if (!goal) { this.text.focus(); return; } if (this.go.disabled) return; this.go.disabled = true; put(this.go, DRAFT.files.length ? "Adding files" : "Plan"); const lead = Co.from();
      await Co.act(async () => {
        for (const f of DRAFT.files) if (!f.url && !f.path) f.url = (await api("/docs/files" + Co.qs({ filename: f.name }), { method: "POST", body: f.file })).url;   /* they are kept with the files of the company, and the job is told where */
        const job = await api("/jobs", { json: { goal, mode: DRAFT.mode, files: DRAFT.files.map(({ name, url, path }) => path ? { name, path } : { name, url }), room: DRAFT.room, about: DRAFT.about, start: false } });
        Object.assign(DRAFT, EMPTY()); lead("jobs/" + enc(job.id), `${job.lead?.name || "Netie"} writes the plan`);
      });
      this.go.disabled = false; put(this.go, "Plan");
    }
  }
  /* A way back is shown only when it leads to an app of this install. Anything else is dropped. */
  async function wayBack(from, ref) {
    let to; try { to = new URL(ref); } catch { return null; } if (!/^https?:$/.test(to.protocol) || to.username || to.password) return null;
    const app = (await api("/suite").catch(() => null))?.apps?.find((a) => a.id === from && a.id !== "crew" && a.url); if (!app) return null;
    try { return new URL(app.url).origin === to.origin ? { name: app.name, url: to.href } : null; } catch { return null; }
  }
  /* Another app hands over words: they fill the box and leave the address. Nothing is sent and nothing starts. */
  function handed(r) {
    if (!r.q.has("new")) return; const from = r.q.get("from") || "", ref = r.q.get("ref") || ""; history.replaceState(null, "", "#/jobs"); if (viewer()) return;
    const hand = {}; Object.assign(DRAFT, EMPTY(), { text: r.q.get("new").slice(0, 4000), hand, focus: true }); if (ref) wayBack(from, ref).then((way) => { if (!way || DRAFT.hand !== hand) return; DRAFT.way = way; if (kit.here instanceof All) kit.here.box?.draw(); });
  }

  /* ---- everything in flight: a list, or a board ---- */
  const GROUPS = [["you", "Needs you"], ["run", "Working"], ["ready", "Ready"], ["over", "Done"]], LANES = [["plan", "Plan ready"], ["working", "Working"], ["checking", "Checking"], ["needs_you", "Needs you"], ["ready", "Ready"]];
  const broke = (j) => j.state === "failed" && !seen.has(j), group = (j) => ["needs_you", "plan"].includes(j.state) || broke(j) ? "you" : RUNS.includes(j.state) ? "run" : j.state === "ready" ? "ready" : "over";
  const lane = (j) => broke(j) ? "needs_you" : ({ planning: "plan", waiting: "working" })[j.state] || j.state, MANY = 8, STEP = 30;
  const VIEW = "netie:jobs-view", viewOf = () => { try { return localStorage.getItem(VIEW) === "board" ? "board" : "list"; } catch { return "list"; } };
  const IDEAS = {
    business: ["Close the month: sales, stock, late payers", "Compare our prices with three suppliers", "Answer every open customer question", "Slides for Monday's sales meeting"],
    personal: ["Plan a weekend in Penang for four", "Compare three phone plans and pick one", "Sort my receipts and add them up by month", "Turn my notes into one clear page"],
  };
  class All {
    constructor(r) {
      this.jobs = new Map(); this.own = new Map(); this.li = new Map(); this.cap = new Map(); this.rung = new Set(); this.q = r.q.get("q") || ""; this.only = r.q.get("state") || ""; this.view = viewOf(); this.total = 0;
      this.box = viewer() ? null : new Box(); this.views = seg("Show as", [["list", "List"], ["board", "Board"]], this.view, (k) => this.turn(k), "only-wide"); this.flip = tool("board", "Show as a board", () => this.turn(), { class: "jb-flip only-phone", "data-k": "jb-flip" });
      this.find = h("input", { type: "search", value: this.q, "data-k": "jb-q", placeholder: "Search jobs", "aria-label": "Search jobs", oninput: Co.later((v) => this.ask({ q: v }), 180) });
      this.pick = h("select", { "aria-label": "State", "data-k": "jb-state", onchange: (e) => this.ask({ only: e.target.value }) }, [["", "All states"], ...Object.entries(WORD).filter(([k]) => k !== "waiting")].map(([k, t]) => h("option", { value: k, selected: k === this.only }, t)));
      this.bar = h("div", { class: "filters jb-find", hidden: true }, h("label", { class: "grow" }, this.find), h("label", { class: "jb-find__s" }, this.pick)); this.body = h("div", { class: "jb-body" });
      this.top = Co.head("Jobs", "", this.views); this.parts = [this.top, this.box?.el, this.bar, this.body].filter(Boolean);
    }
    fits(r) { return !r.id; }
    refill() { if (!this.box?.el.isConnected) return false; this.box.fill(); $("page").scrollTop = 0; return true; }
    async load() {
      const me = this.turns = (this.turns || 0) + 1, asked = performance.now(), got = await api("/jobs" + Co.qs({ q: this.q, state: this.only })); if (me !== this.turns) return; kit.hear(got.read_at);
      this.total = Object.values(got.counts).reduce((n, x) => n + x, 0); this.jobs = new Map(got.jobs.map((j) => [j.id, this.newer(j, asked)])); this.draw();
    }
    /* What a press on a card gave back is newer than an answer that was asked for before it. That one is asked for again. */
    newer(j, asked) { if ((this.own.get(j.id) || 0) < asked) return j; this.heard({ id: j.id }); return this.jobs.get(j.id) || j; }
    start() { this.box?.draw(); this.off = on((x) => this.heard(x)); this.beat = setInterval(() => { if (!doc.hidden) for (const { card } of this.li.values()) if (card.job && RUNS.includes(card.job.state)) put(card.time, stamp(card.job)); }, 20000); once(this.body, () => { if (this.shape === "board") this.first(); }); }
    end() { this.off?.(); clearInterval(this.beat); clearTimeout(this.soon); clearTimeout(this.rest); }
    async update(r) { if (r.q.has("new")) { handed(r); this.refill(); } await this.load(); }
    heard(x) { if (x.id) this.rung.add(x.id); else this.whole = true; clearTimeout(this.soon); this.soon = setTimeout(() => this.some().catch(() => {}), 220); }
    /* Only the jobs that rang are asked for. When it is not known which, or a search is on, the whole list is. */
    async some() {
      const ids = [...this.rung], whole = this.whole || ids.length > 8 || this.q || this.only; this.rung.clear(); this.whole = false; if (whole) return this.load();
      const asked = performance.now(); await Promise.all(ids.map(async (id) => { try { const j = await api("/jobs/" + enc(id)); if (!this.jobs.has(id)) this.total++; this.jobs.set(id, this.newer(j, asked)); } catch (e) { if (e.status !== 404) throw e; if (this.jobs.delete(id)) this.total--; } })); this.draw();
    }
    ask({ q = this.q, only = this.only }) { this.q = q; this.only = only; this.pick.value = only; Co.setQuery({ q, state: only }); if (only && this.view === "board") this.turn("list", true); return Co.act(() => this.load()); }
    turn(k = this.view === "board" ? "list" : "board", still) { this.view = k; this.views.set(k); try { localStorage.setItem(VIEW, k); } catch { /* a private window */ } if (k === "board" && this.only) { this.only = ""; this.pick.value = ""; Co.setQuery({ state: "" }); Co.act(() => this.load()); } if (!still) { this.draw(); if (k === "board") this.first(); } }

    /* ---- drawing. A card keeps its element for good, so its marks go on turning and the focus stays ---- */
    item(j) {
      let x = this.li.get(j.id); if (!x) { const card = new Card(j, { live: false, record: true }); card.changed = (got) => { this.own.set(got.id, performance.now()); this.jobs.set(got.id, got); this.draw(); }; x = { card, el: h("li", { "data-m": "job" + j.id, "data-id": j.id }, card.el) }; this.li.set(j.id, x); } else if (x.job !== j) x.card.put(j);
      x.job = j; return x.el;
    }
    draw() {
      const none = !this.total && !this.q && !this.only, board = this.view === "board" && !none; this.bar.hidden = this.total < MANY && !this.q && !this.only; this.views.hidden = this.flip.hidden = none; this.flip.replaceChildren(icon(board ? "list" : "board")); for (const a of ["title", "aria-label"]) this.flip.setAttribute(a, board ? "Show as a list" : "Show as a board");
      const shape = none ? "none" : board ? "board" : "list"; if (this.shape !== shape) { this.shape = shape; this.boxes = new Map(); this.body.dataset.view = shape; this.body.replaceChildren(...(none ? this.blank() : board ? this.lanes() : this.groups())); }
      if (!none) this.place();
    }
    blank() {
      if (viewer()) return [Co.empty("No jobs yet", "What the helpers work on shows here.")];
      return [h("div", { class: "jb-none" }, h("p", { class: "mute" }, "You see the plan before anything starts."), h("div", { class: "ms-ideas" }, (IDEAS[Co.edition] || IDEAS.business).map((t) => h("button", { type: "button", "data-row": t, onclick: () => { DRAFT.text = t; this.box.fill(true); } }, t, icon("chev")))))];
    }
    slot(k, name, el, more = {}) { const n = h("small"), ul = h("ul", { class: "jb-list", "aria-label": name }), rest = h("button", { type: "button", class: "btn btn--small btn--quiet jb-more", hidden: true, onclick: () => { this.cap.set(k, this.most(k) + STEP); this.place(); } }); Co.add(el, [h("header", { class: "jb-h" }, h("h2", {}, name, " ", n), more.top), ul, more.none, rest]); this.boxes.set(k, { el, ul, n, rest, none: more.none, tab: more.tab }); return el; }
    groups() { this.nothing = h("div", {}, Co.empty("No match", "No job fits.", btn("Clear", () => { this.find.value = ""; this.ask({ q: "", only: "" }); }))); return [this.flip, ...GROUPS.map(([k, name]) => this.slot(k, name, h("section", { class: "jb-group", "data-lane": k }))), this.nothing]; }
    lanes() {
      const lanes = h("div", { class: "jb-lanes", onscroll: () => this.swiped() }), tabs = h("div", { class: "jb-tabs", role: "group", "aria-label": "Columns" }); this.track = lanes;
      for (const [k, name] of LANES) { const n = h("small"), tab = h("button", { type: "button", "aria-pressed": "false", onclick: () => this.show(k) }, name, n); tab.n = n; tabs.append(tab); lanes.append(this.slot(k, name, h("section", { class: "jb-lane", "data-lane": k, "aria-label": name }), { none: h("p", { class: "jb-lane__0" }, "Nothing here"), tab })); }
      this.over = h("p", { class: "jb-over" }); return [h("div", { class: "jb-tabrow" }, tabs, this.flip), lanes, this.over];
    }
    show(k, slow = true) { const el = this.boxes.get(k)?.el; if (el && phone()) this.track.scrollTo({ left: el.offsetLeft - this.track.offsetLeft - 16, behavior: slow && !Look.calm() ? "smooth" : "auto" }); this.tabbed(k); }
    tabbed(k) { for (const [x, b] of this.boxes) b.tab?.setAttribute("aria-pressed", String(x === k)); const tab = this.boxes.get(k)?.tab; if (tab && phone()) tab.parentNode.scrollTo({ left: tab.offsetLeft - 60, behavior: Look.calm() ? "auto" : "smooth" }); }
    swiped() { clearTimeout(this.rest); this.rest = setTimeout(() => { const mid = this.track.scrollLeft + this.track.clientWidth / 2, near = [...this.boxes].map(([k, b]) => [k, Math.abs(b.el.offsetLeft - this.track.offsetLeft + b.el.offsetWidth / 2 - mid)]).sort((a, b) => a[1] - b[1])[0]; if (near) this.tabbed(near[0]); }, 90); }
    first() { const has = (k) => this.boxes.get(k)?.ul.childElementCount; this.show(["needs_you", "plan", "ready", "working", "checking"].find(has) || "plan", false); }
    sorted(k, xs) { const old = (a, b) => ms(a.changed_at) - ms(b.changed_at); return xs.sort(k === "you" || k === "needs_you" ? (a, b) => rank(a) - rank(b) || old(a, b) : k === "ready" ? old : k === "plan" ? (a, b) => rank(a) - rank(b) || old(a, b) : (a, b) => k === "run" || k === "working" ? ms(b.started_at || b.made_at) - ms(a.started_at || a.made_at) : -old(a, b)); }
    most(k) { return this.cap.get(k) || (k === "over" && !this.only && !this.q ? 10 : STEP); }
    place() {
      const board = this.shape === "board", by = new Map([...this.boxes.keys()].map((k) => [k, []])); for (const j of this.jobs.values()) by.get((board ? lane : group)(j))?.push(j);
      const want = new Map([...by].map(([k, xs]) => { const cap = this.most(k); return [k, { all: xs.length, now: this.sorted(k, xs).slice(0, cap).map((j) => this.item(j)) }]; }));
      const moved = [...want].some(([k, w]) => { const is = this.boxes.get(k).ul.children; return is.length !== w.now.length || w.now.some((el, i) => el !== is[i]); });
      const change = () => {
        for (const [k, w] of want) {
          const b = this.boxes.get(k); put(b.n, w.all ? w.all.toLocaleString("en-GB") : ""); if (b.tab) put(b.tab.n, w.all || ""); if (b.none) b.none.hidden = w.all > 0; else b.el.hidden = !w.all;
          b.rest.hidden = w.all <= w.now.length; put(b.rest, `Show ${Math.min(STEP, w.all - w.now.length)} more`); if (moved && ([...b.ul.children].some((el, i) => el !== w.now[i]) || b.ul.children.length !== w.now.length)) b.ul.replaceChildren(...w.now);
        }
      };
      const at_ = doc.activeElement?.dataset?.k; if (moved && this.drawn) this.steady(() => Look.move(this.body, change, "li[data-m]")); else change(); this.drawn = true; if (at_ && doc.activeElement === doc.body) this.body.querySelector(`[data-k="${CSS.escape(at_)}"]`)?.focus({ preventScroll: true });
      if (this.nothing) this.nothing.hidden = this.jobs.size > 0; if (board) part(this.over, [...this.jobs.values()].filter((j) => !["plan", "working", "checking", "needs_you", "ready"].includes(lane(j))).map((j) => j.state).sort(), () => { const n = new Map(); for (const j of this.jobs.values()) if (["done", "stopped"].includes(j.state) || (j.state === "failed" && !broke(j))) n.set(j.state, (n.get(j.state) || 0) + 1); return [...n].map(([s, x]) => h("button", { type: "button", class: "btn btn--quiet btn--small", onclick: () => this.ask({ only: s }) }, mark(s), `${WORD[s]} ${x.toLocaleString("en-GB")}`)); });
    }
    /* What the person reads stays under their eyes when something above it comes or goes. */
    steady(change) { const page = $("page"), top = page.getBoundingClientRect().top + 60, li = page.scrollTop > 60 && [...this.body.querySelectorAll("li[data-m]")].find((x) => x.getBoundingClientRect().bottom > top), was = li && li.getBoundingClientRect().top; change(); if (li?.isConnected) page.scrollTop += li.getBoundingClientRect().top - was; }
    keys(e) {
      const k = e.key.toLowerCase(), id = doc.activeElement?.closest?.("li[data-id]")?.dataset.id, press = (state) => { const j = (id && this.jobs.get(id)) || null, xs = [...this.jobs.values()].filter((x) => x.state === state), it = j?.state === state ? j : xs.length ? this.sorted("you", xs)[0] : null; if (!it) return false; const b = this.li.get(it.id)?.el.querySelector(".jb-card__d .btn"); b?.focus({ preventScroll: true }); b?.click(); return !!b; };
      if (k === "b") { this.turn(); return true; } if (k === "j" || k === "k") return walk(k === "j" ? 1 : -1); if (k === "s") return press("plan"); if (k === "a") return press("needs_you"); if (k === "/" && !this.bar.hidden) { this.find.focus(); return true; } return false;
    }
  }
  function walk(n, sel = "#page [data-row]") { const all = [...doc.querySelectorAll(sel)].filter((x) => x.offsetParent), i = all.indexOf(doc.activeElement?.closest?.("[data-row]")), to = all[i < 0 ? (n > 0 ? 0 : all.length - 1) : Math.max(0, Math.min(all.length - 1, i + n))]; to?.focus({ preventScroll: true }); (to?.closest("li, article") || to)?.scrollIntoView({ block: "nearest" }); return !!to; }

  /* ---- a file, big enough to judge. A row, a slide or marked words can be picked, for a comment ---- */
  const keyOf = (f) => f?.path || f?.url || "", KIND = { pptx: "Slides", xlsx: "Workbook", csv: "Table", tsv: "Table", md: "Text", txt: "Text", pdf: "PDF", docx: "Document", eml: "Email draft", mp4: "Video", png: "Picture", jpg: "Picture", jpeg: "Picture" };
  const size = (n) => !n ? "" : n < 1048576 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1048576).toFixed(1)} MB`, isNum = (v) => /^-?[\d,.]+%?$/.test(v), short = (t, n = 160) => t.length > n ? t.slice(0, n - 3).trimEnd() + "..." : t;
  const from = (room, f) => f.url || `/crew/bots/${enc(room)}/file?path=${enc(f.path)}`, show_ = (room, f) => `/crew/bots/${enc(room)}/show?${f.url ? "file=" + enc(f.url.split("/").pop()) : "path=" + enc(f.path)}`;
  /* What there is to show of a file: its rows, its words, its slides, its picture, or else only its first page. */
  async function read(room, f) {
    if (f.url && f.kind === "pptx" && f.picture) { const got = await api(f.url.replace(/^\/crew/, "") + "/slides").catch(() => null); if (got?.count) return { kind: "slides", count: got.count }; }
    if (["png", "jpg", "jpeg", "webp", "gif"].includes(f.kind)) return { kind: "image" }; if (["mp4", "webm"].includes(f.kind)) return { kind: "video" };
    if (f.path) { const d = await api(`/bots/${enc(room)}/preview?path=${enc(f.path)}`); return d.kind === "table" ? { ...d, total: d.rows.length } : d.kind === "text" ? d : { kind: "page" }; }
    const id = f.url.split("/").pop(), d = await api(`/docs/files/${f.url.startsWith("/crew/docs/") ? "own" : "made"}-${enc(id)}/view`).catch(() => null), s = d?.sheets?.[0]; return s?.rows?.length ? { kind: "table", columns: s.rows[0], rows: s.rows.slice(1), total: s.total - 1, truncated: s.total > s.rows.length } : { kind: "page" };
  }
  /* A text file as a page: a heading looks like one, the rest as in a chat. It is shown as it was written, so no name in it turns
     into a link later, under the finger that marks it. */
  function leaf(text) {
    const out = [], had = []; let code = false; const flush = () => { if (had.some((l) => l.trim())) out.push(...Co.rich(had.join("\n"), true)); had.length = 0; };
    for (const l of String(text || "").replace(/\r/g, "").split("\n")) { if (/^\s*```/.test(l)) code = !code; const m = !code && /^(#{1,6})\s+(.+?)\s*#*\s*$/.exec(l); if (!m) { had.push(l); continue; } flush(); out.push(h(m[1].length < 2 ? "h3" : "h4", {}, [...(Co.rich(m[2], true)[0]?.childNodes || [])])); }
    flush(); return out;
  }
  class Paper {
    /* picked(spot): somebody chose a place in it. Without it the file can only be read. */
    constructor(picked) {
      this.picked = picked; this.file = null; this.spot = null; this.tabs = h("div", { class: "jb-paper__t", role: "tablist", "aria-label": "Files" }); this.head = h("div", { class: "jb-paper__h" }); this.sheet = h("div", { class: "jb-sheet" }); this.pill = btn("Comment", () => picked?.(this.spot, true), { class: "btn--small jb-pill", hidden: true });
      this.el = h("div", { class: "jb-paper" }, this.tabs, this.head, h("div", { class: "jb-paper__b" }, this.sheet, this.pill)); if (!picked) return;
      this.sheet.addEventListener("click", (e) => { if (e.target.closest("a, button") || String(getSelection()).trim()) return; const el = e.target.closest("[data-spot]"); if (el) this.choose(el === this.spot?.el ? null : el); });
      this.sheet.addEventListener("keydown", (e) => { const n = { ArrowDown: 1, j: 1, ArrowUp: -1, k: -1 }[e.key]; if (!n || e.shiftKey || e.ctrlKey || e.metaKey) return; const all = [...this.sheet.querySelectorAll("[data-spot]")]; if (!all.length) return; e.preventDefault(); e.stopPropagation(); const i = all.indexOf(this.spot?.el), to = all[Math.max(0, Math.min(all.length - 1, i < 0 ? 0 : i + n))]; this.choose(to); to.scrollIntoView({ block: "nearest" }); });
      this.marked = () => { clearTimeout(this.t); this.t = setTimeout(() => this.words(), 140); };
    }
    start() { if (this.picked) doc.addEventListener("selectionchange", this.marked); } end() { doc.removeEventListener("selectionchange", this.marked); clearTimeout(this.t); clearTimeout(this.s); for (const k of ["jb-spot", "jb-note"]) globalThis.CSS?.highlights?.delete(k); }
    put(room, files, stamps = "") {
      this.room = room; this.files = files; this.stamps = stamps; this.el.hidden = !files.length; if (!files.length) return; const now = files.find((f) => keyOf(f) === keyOf(this.file)) || files[0];
      part(this.tabs, files.map(keyOf), () => files.length > 1 && files.map((f) => h("button", { type: "button", role: "tab", "data-k": "file-" + keyOf(f), "data-f": keyOf(f), onclick: () => { this.choose(null); this.open(f, this.stamps); }, onkeydown: (e) => { const n = { ArrowRight: 1, ArrowLeft: -1 }[e.key], b = n && (n > 0 ? e.target.nextSibling : e.target.previousSibling); if (b) { e.preventDefault(); b.focus(); b.click(); } } }, icon("file"), h("span", {}, f.name)))); this.open(now, stamps);
    }
    async open(f, stamps = "") {
      this.file = f; for (const b of this.tabs.children) { const is = b.dataset.f === keyOf(f); b.setAttribute("aria-selected", String(is)); b.tabIndex = is ? 0 : -1; }
      const key = [keyOf(f), f.size, stamps].join("|"); if (this.key === key) return; clearTimeout(this.s); const other = this.key?.split("|")[0] !== keyOf(f); this.key = key;
      part(this.head, [f.name, f.size, this.files.length], () => [h("span", { class: "jb-paper__n" }, this.files.length < 2 && h("b", {}, f.name), h("small", {}, [KIND[f.kind] || "File", size(f.size)].filter(Boolean).join(", "))), tool("open", `Open ${f.name}`, () => openFile(this.room, f, stamps)), h("a", { class: "icon", href: from(this.room, f), download: f.name, title: "Download", "aria-label": `Download ${f.name}` }, icon("down"))]);
      const slow = other && setTimeout(() => { if (this.key === key) this.sheet.replaceChildren(Look.skeleton(4)); }, 160); if (other) this.sheet.classList.add("is-coming");
      let d; try { d = await read(this.room, f); } catch (e) { d = { kind: "lost", why: e.message }; } clearTimeout(slow); if (this.key !== key) return; this.spot = null; this.pill.hidden = true; this.sheet.dataset.kind = d.kind; this.sheet.replaceChildren(); Co.add(this.sheet, [this.draw(d, f, stamps)]); this.sheet.classList.remove("is-coming"); this.marks(this.has || []); this.picked?.(this.spot);
    }
    draw(d, f, stamps) {
      if (d.kind === "slides") return this.slides(f, d.count); if (d.kind === "table") return this.table(d); if (d.kind === "image") return h("img", { class: "jb-pic", src: show_(this.room, f), alt: f.name }); if (d.kind === "video") return h("video", { class: "jb-pic", src: show_(this.room, f), controls: true, playsinline: true, preload: "metadata", "aria-label": f.name });
      if (d.kind === "lost") return h("p", { class: "mute" }, "This file could not be opened. ", d.why); if (d.kind === "page") return [Co.firstPage(this.room, { ...f, at: stamps }, true), h("p", { class: "mute small" }, "This is its first page. Download it to see all of it.")];
      const words = h("div", { class: "jb-text", tabindex: "0", role: "region", "aria-label": f.name }, /\.(md|markdown)$/i.test(f.name) ? leaf(d.text) : d.text.split("\n").map((t) => h("p", {}, t || "\u00a0"))); this.spots(words); return [words, d.truncated && h("p", { class: "mute small" }, "This is the first part. Download it for the rest.")];
    }
    spots(root) { if (this.picked) for (const el of root.querySelectorAll(":scope > :is(p, h3, h4), :scope > ul > li, :scope > ol > li, :scope > * tbody tr")) if (el.textContent.trim()) el.dataset.spot = el.tagName === "TR" ? "row" : "text"; }
    table({ columns, rows, total, truncated }) {
      const nums = columns.map((_, i) => rows.length > 0 && rows.every((r) => !r[i] || isNum(r[i]))), body = h("tbody"); let n = 0;
      const more = h("button", { type: "button", class: "btn btn--small btn--quiet", hidden: true, onclick: () => { body.closest(".jb-table").classList.add("is-long"); add(200); } }), add = (k) => { body.append(...rows.slice(n, n + k).map((r, i) => h("tr", { "data-spot": this.picked ? "row" : null, "data-n": n + i + 1 }, r.map((v, c) => h("td", { class: nums[c] ? "num" : null }, v))))); n = Math.min(rows.length, n + k); more.hidden = n >= rows.length; put(more, `Show ${Math.min(200, rows.length - n)} more of ${rows.length.toLocaleString("en-GB")}`); this.marks(this.has || []); };
      add(phone() ? 12 : 16); return [h("div", { class: "jb-table", tabindex: "0", role: "region", "aria-label": this.file.name }, h("table", { class: "grid" }, h("thead", {}, h("tr", {}, columns.map((c, i) => h("th", { class: nums[i] ? "num" : null }, Co.sentence(c))))), body)), more, truncated && h("p", { class: "mute small" }, `The first ${rows.length.toLocaleString("en-GB")} rows${total > rows.length ? ` of ${total.toLocaleString("en-GB")}` : ""} are here. Download it for all of them.`)];
    }
    slides(f, count) {
      let i = 0; const say = h("span", { role: "status" }), strip = h("div", { class: "jb-slides", tabindex: "0", role: "group", "aria-label": "Slides", onkeydown: (e) => { const n = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (n) { e.preventDefault(); go(i + n); } }, onscroll: () => { clearTimeout(this.s); this.s = setTimeout(() => { const at_ = Math.round(strip.scrollLeft / strip.clientWidth); if (at_ !== i) set(at_); }, 80); } }, Array.from({ length: count }, (_, k) => h("img", { src: `${f.picture}?n=${k}`, alt: `Slide ${k + 1} of ${count}`, loading: k ? "lazy" : null, width: 1280, height: 720 })));
      const set = (k) => { i = k; put(say, `${i + 1} of ${count}`); back.disabled = !i; on_.disabled = i === count - 1; this.spot = this.picked && { where: `Slide ${i + 1}`, label: `slide ${i + 1}` }; this.picked?.(this.spot); }, go = (k) => { k = Math.max(0, Math.min(count - 1, k)); strip.scrollTo({ left: k * strip.clientWidth, behavior: Look.calm() ? "auto" : "smooth" }); set(k); };
      const back = tool("back", "The slide before", () => go(i - 1)), on_ = tool("chev", "The next slide", () => go(i + 1)); set(0); requestAnimationFrame(() => set(0)); return [strip, h("div", { class: "jb-slides__n" }, back, say, on_)];
    }
    choose(el) {
      this.spot?.el?.classList.remove("is-spot"); this.pill.hidden = true; if (!el) { if (this.spot?.el || this.spot?.range) { this.spot = null; this.picked?.(null); } return; } el.classList.add("is-spot");
      const row = el.dataset.spot === "row", n = row && (el.dataset.n || [...el.parentNode.children].indexOf(el) + 1), said = short([...(row ? el.children : [el])].map((x) => x.textContent.trim()).filter(Boolean).join(", ")); this.spot = { el, where: row ? `Row ${n}: ${said}` : `"${said}"`, label: row ? `row ${n}` : "this part", said }; this.picked?.(this.spot);
    }
    /* Marked words, with the mouse or a finger. A small button stands right under them. */
    words() {
      const s = getSelection(), text = String(s).replace(/\s+/g, " ").trim(), mine = text && s.rangeCount && this.sheet.contains(s.getRangeAt(0).commonAncestorContainer); if (!mine) { if (this.spot?.range && !this.held) { this.spot = null; this.pill.hidden = true; this.picked?.(null); } return; }
      this.spot?.el?.classList.remove("is-spot"); const range = s.getRangeAt(0).cloneRange(), rects = range.getClientRects(), r = rects[rects.length - 1], box = this.sheet.parentNode.getBoundingClientRect(); this.spot = { range, where: `"${short(text)}"`, label: "these words", said: short(text) };
      if (r) { this.pill.hidden = false; this.pill.style.left = Math.max(0, Math.min(box.width - this.pill.offsetWidth, r.right - box.left - this.pill.offsetWidth / 2)) + "px"; this.pill.style.top = r.bottom - box.top + 6 + "px"; } this.picked?.(this.spot);
    }
    /* While a comment is written its place stays lit; places that have one are marked. */
    hold(on_) { this.held = on_; if (on_) this.pill.hidden = true; globalThis.CSS?.highlights?.delete("jb-spot"); if (on_ && this.spot?.range && globalThis.Highlight) CSS.highlights.set("jb-spot", new Highlight(this.spot.range)); if (!on_) this.choose(null); }
    marks(notes) {
      this.has = notes; const mine = notes.filter((n) => n.file === fileOf(this.file) && n.where), words = mine.filter((n) => n.where.startsWith("\"")).map((n) => this.find(n.where.slice(1, -1))).filter(Boolean); if (this.picked && globalThis.Highlight) CSS.highlights.set("jb-note", new Highlight(...words));
      for (const el of this.sheet.querySelectorAll("[data-spot]")) { const row = el.dataset.spot === "row", n = el.dataset.n || (row ? [...el.parentNode.children].indexOf(el) + 1 : 0); el.classList.toggle("has-note", mine.some((x) => row ? x.where.startsWith(`Row ${n}:`) : x.where === `"${short(el.textContent.trim())}"`)); }
    }
    /* Where these words stand in the text on the screen. */
    find(words) {
      const root = this.sheet.querySelector(".jb-text"), w = root && doc.createTreeWalker(root, 4), at_ = []; let all = ""; while (w?.nextNode()) { at_.push([w.currentNode, all.length]); all += w.currentNode.data; }
      const from_ = all.indexOf(words); if (from_ < 0 || !words) return null; const r = doc.createRange(), to = (i) => { const [n, a] = at_.findLast((x) => x[1] <= i); return [n, i - a]; }, [n, k] = to(from_ + words.length - 1); r.setStart(...to(from_)); r.setEnd(n, k + 1); return r;
    }
  }
  const fileOf = (f) => f ? f.path || f.name : "";
  function openFile(room, f, stamps) { const paper = new Paper(null), s = Look.sheet({ title: f.name, wide: true, body: paper.el, actions: [btn("Close", () => s.close()), h("a", { class: "btn", href: from(room, f), download: f.name }, "Download")] }); s.el.classList.add("jb-big"); paper.head.hidden = true; paper.put(room, [f], stamps); }
  const chip = (room, f, stamps) => h("button", { type: "button", class: "ms-chip jb-chip", "data-k": "chip-" + keyOf(f), title: `Open ${f.name}`, onclick: (e) => { e.stopPropagation(); openFile(room, f, stamps); } }, icon("file"), h("span", {}, f.name));

  const ago = (t) => { const d = Co.stamp(t), n = Co.daysFrom(Co.iso(d)), w = when(t); return w === "Now" ? "just now" : Date.now() - d < 36e5 ? `${w} ago` : n === 0 ? `at ${w}` : n === -1 ? "yesterday" : `on ${w}`; };

  /* ---- the words of one step ---- */
  const back = (s) => (s.tries || []).filter((t) => t.check?.state === "sent_back");
  function stepSays(s, j) {
    const c = last(s)?.check, ask = j.asks.some((a) => a.step === s.key), over = ["stopped", "failed", "done"].includes(j.state);
    if (s.state === "waiting" && s.why) return s.why; if (s.state === "waiting") { const names = s.needs.map((k) => j.steps.find((x) => x.key === k)).filter((x) => x && x.state !== "done").map((x) => x.title); return over ? "Not started" : names.length ? `Waits for ${and(names.map((t, i) => i ? low(t) : low(t)))}` : "Starts in a moment"; }
    if (s.state === "working") return s.now || "Begins"; if (s.state === "checking") return s.now || "The checker reads it"; if (s.state === "needs_you") return ask ? `Waits for ${viewer() ? "an" : "your"} answer` : c?.state === "unsure" ? "The checker is not sure" : j.mode === "race" ? "None was picked" : s.why || checked(c); if (s.state === "failed") return whys(j).length > 1 ? s.why || "Broke off" : "Broke off"; if (s.state === "stopped") return s.why || "Stopped";
    return !c ? "Not checked" : c.state === "unsure" ? "You said it is fine" : checked(c);
  }
  const HOW = "What should it do?", broad = () => matchMedia("(min-width: 1181px)").matches;
  const doubt = (s) => s.state === "needs_you" && last(s)?.check?.state === "unsure" ? last(s).check : null;

  /* One row for each step: who, what happens now, the files as they come, the time. The row stays, only its words change. */
  class Row {
    constructor(one, s) {
      this.one = one; this.key = s.key; this.a = h("a", { class: "jb-row__t", href: `#/jobs/${enc(one.id)}/${enc(s.key)}`, "data-row": s.key, "data-k": "row-" + s.key }); this.mark = mark(shown(s)); this.face = h("span", { class: "jb-row__w" });
      this.who = h("b"); this.now = h("span"); this.back = h("p", { class: "jb-row__s" }); this.files = h("div", { class: "jb-row__f" }); this.time = h("time");
      this.el = h("li", { class: "jb-row", "data-m": "s" + s.key, "data-key": s.key }, this.mark, this.face, h("div", { class: "jb-row__b" }, this.a, h("p", { class: "jb-row__n" }, this.who, " ", this.now), this.back, this.files), this.time);
    }
    put(s, j) {
      this.s = s; const n = back(s), race = j.mode === "race" && s.tries?.length > 1, at_ = s.state; this.mark.set(shown(s)); this.el.dataset.st = at_; put(this.a, s.title); put(this.who, race && !s.picked ? `${s.tries.length} ${at_ === "needs_you" ? "tried" : "try it"}` : s.who?.name || "Netie"); put(this.now, stepSays(s, j));
      part(this.face, [s.who?.id, s.who?.name], () => face(s.who, 32, DOES[at_], "down")); this.face.firstChild.set?.(isNetie(s.who) ? (at_ === "working" ? "thinking" : "still") : DOES[at_] || "still");
      put(this.back, n.length && at_ !== "waiting" ? `Sent back ${times(n.length)}: ${n.at(-1).check.reasons[0] || ""}` : ""); part(this.files, [s.files.map((f) => [keyOf(f), f.size]), s.ended_at], () => s.files.map((f) => chip(j.room, f, s.ended_at))); this.tick(); this.el.classList.toggle("is-open", this.one.step === s.key); return this;
    }
    tick() { const s = this.s; put(this.time, s.started_at && s.state !== "waiting" ? since(s.started_at, s.ended_at) : ""); }
  }
  class Rows {
    constructor(one) { this.one = one; this.rows = new Map(); this.el = h("div", { class: "jb-rows" }); }
    put(j) {
      const all = waves(j.steps), shape = all.map((w) => w.map((s) => s.key).join()).join("|"); for (const s of j.steps) { if (!this.rows.has(s.key)) this.rows.set(s.key, new Row(this.one, s)); this.rows.get(s.key).put(s, j); }
      if (this.shape !== shape) { this.shape = shape; this.el.replaceChildren(...all.flatMap((w, i) => [...(i ? [h("i", { class: "jb-then", "aria-hidden": "true" })] : []), h("ul", { class: "jb-wave" + (w.length > 1 ? " is-many" : ""), "data-m": "w" + i, "aria-label": w.length > 1 ? `${w.length} at the same time` : null }, w.map((s) => this.rows.get(s.key).el))])); }
    }
    tick() { for (const r of this.rows.values()) if (["working", "checking"].includes(r.s.state)) r.tick(); }
  }

  /* ---- the plan: from top to bottom, and what stands side by side runs side by side ---- */
  const ownWave = (steps) => { const by = new Map(steps.map((s) => [s.key, s])), of = new Map(), deep = (k, seen_ = new Set()) => { if (of.has(k)) return of.get(k); if (seen_.has(k)) return 0; seen_.add(k); const n = by.get(k).needs.filter((x) => by.has(x)).reduce((m, x) => Math.max(m, deep(x, seen_) + 1), 0); of.set(k, n); return n; }; return steps.map((s) => ({ ...s, wave: deep(s.key) })); };
  const rests = (steps, key) => { const on_ = new Set([key]); for (let n = -1; n !== on_.size;) { n = on_.size; for (const s of steps) if (s.needs.some((k) => on_.has(k))) on_.add(s.key); } return on_; };   /* this step and all that waits for it */
  class Plan {
    constructor(one) { this.one = one; this.open = ""; this.kept = null; this.new = null; this.queue = 0; this.last = null; this.wires = svg("svg", { class: "jb-wires", "aria-hidden": "true" }); this.el = h("div", { class: "jb-plan" }); this.fit = new ResizeObserver(() => this.wire()); this.fit.observe(this.el); }
    end() { this.fit.disconnect(); }
    get steps() { return this.local || this.one.job.steps; }
    put(j) {
      const key = JSON.stringify([j.seal, j.state, j.can.edit]); if (this.key === key || this.queue > 1) return; const had = new Map((this.was || []).map((s) => [s.key, s])); this.fresh = new Set(this.was && !this.mine ? j.steps.filter((s) => { const o = had.get(s.key); return !o || o.title !== s.title || o.brief !== s.brief; }).map((s) => s.key) : []);
      this.key = key; this.local = null; this.was = j.steps; if (this.open && this.open !== "new" && !j.steps.some((s) => s.key === this.open)) this.close(); if (this.moved && this.el.clientWidth <= 700) this.fresh.add(this.moved); this.moved = ""; this.draw(true);
    }
    /* glide: steps changed their places. Where they stand in boxes the one that moved lights up instead. */
    draw(glide = false) {
      const j = this.one.job, may = j.can.edit, all = waves(ownWave(this.steps)); let n = 0; this.nums = new Map(all.flat().map((s) => [s.key, ++n])); const had = doc.activeElement?.dataset?.k, inside = this.el.contains(doc.activeElement);
      const kids = [this.wires, h("i", { class: "jb-gap", "data-gap": 0 }), ...all.flatMap((w, i) => [...(i ? [h("i", { class: "jb-then", "data-gap": i, "aria-hidden": "true" }, h("span", {}, "then"))] : []), h("div", { class: "jb-wave" + (w.length > 1 ? " is-many" : ""), "data-wave": i, "data-m": "w" + i, role: "group", "aria-label": w.length > 1 ? `${w.length} at the same time` : `Step ${this.nums.get(w[0].key)}` }, w.length > 1 && h("p", { class: "jb-wave__h" }, `${w.length} at the same time`), w.map((s) => this.open === s.key ? this.form(s) : this.card(s, all, i, may)))]), h("i", { class: "jb-gap", "data-gap": all.length }), ...(this.open === "new" ? [h("i", { class: "jb-then", "aria-hidden": "true" }, h("span", {}, "then")), h("div", { class: "jb-wave" }, this.form(this.new))] : []),
        may && j.mode !== "race" && this.open !== "new" && this.steps.length < 6 && h("button", { type: "button", class: "btn btn--quiet jb-add", "data-k": "step-add", onclick: () => this.add() }, icon("plus"), "Add a step")].filter(Boolean);
      const swap = () => this.el.replaceChildren(...kids); if (glide && this.el.clientWidth > 700) Look.move(this.el, swap, ".jb-st[data-m]"); else swap(); this.fresh = new Set(); if (inside && had) this.el.querySelector(`[data-k="${CSS.escape(had)}"]`)?.focus({ preventScroll: true }); this.wire();
    }
    /* What a step waits for. When it is simply all that stands above it, the thread says so and the words are only for who listens.
       Else its numbers stand there, but not where threads lead from step to step. */
    after(s, all, i) { const before = all[i - 1] || [], names = i ? `After ${and(s.needs.map((k) => this.steps.find((x) => x.key === k)).filter(Boolean).map((x) => low(x.title)))}` : ""; return { names, short: `After ${and(s.needs.map((k) => this.nums.get(k)).filter(Boolean).sort((a, b) => a - b))}`, plain: s.needs.length === before.length && before.every((x) => s.needs.includes(x.key)) }; }
    card(s, all, i, may) {
      const n = this.nums.get(s.key), edit = (where) => may ? () => this.edit(s.key, where) : null, wait_ = this.after(s, all, i), num = h(may ? "button" : "span", { type: may ? "button" : null, class: "jb-num", "data-k": "num-" + s.key, "aria-label": may ? `Move step ${n}: ${s.title}` : null, title: may ? "Drag to move it" : null, onkeydown: (e) => { const to = { ArrowUp: -1, ArrowLeft: -1, ArrowDown: 1, ArrowRight: 1 }[e.key]; if (to) { e.preventDefault(); e.stopPropagation(); this.shift(s.key, to); } } }, n);
      const el = h("article", { class: "jb-st" + (this.fresh.has(s.key) ? " is-fresh" : "") + (may ? " can-move" : ""), "data-m": "s" + s.key, "data-key": s.key, "aria-label": [`Step ${n}: ${s.title}`, wait_.names].filter(Boolean).join(". "), onpointerdown: may ? (e) => this.lift(e, s.key, el) : null, onpointerenter: () => this.lit(s.key), onpointerleave: () => this.lit("") }, num,
        h("div", { class: "jb-st__b" }, h(may ? "button" : "b", { type: may ? "button" : null, class: "jb-st__t", "data-row": may ? s.key : null, "data-k": "st-" + s.key, onclick: edit("title"), onfocus: () => this.lit(s.key), onblur: () => this.lit("") }, s.title), s.brief !== s.title && h("p", { class: "jb-st__p", onclick: edit("brief") }, s.brief)),
        h("div", { class: "jb-st__f" }, h(may ? "button" : "span", { type: may ? "button" : null, class: "jb-who", "data-k": "who-" + s.key, "aria-label": `Who does it: ${s.who?.name || "Netie"}${may ? ". Change" : ""}`, onclick: may ? (e) => this.whoMenu(e.currentTarget, s.who, (w) => this.save(this.steps.map((x) => x.key === s.key ? { ...x, who: w } : x), `${w.name || w} does it`)) : null }, face(s.who, 22), h("span", {}, s.who?.name || "Netie")), h("span", { class: "jb-out", title: "What comes out" }, icon("file"), h("span", {}, s.out)), !wait_.plain && h("span", { class: "jb-after", "aria-hidden": "true" }, wait_.short), this.one.job.mode === "race" && h("span", { class: "jb-after jb-after--race" }, "A few try it, each its own way. The best is picked.")),
        may && tool("more", `Actions for step ${n}`, (e) => Look.menu(e.currentTarget, this.menu(s, all, i), { title: s.title }), { class: "more", "aria-haspopup": "menu", "data-k": "more-" + s.key })); return el;
    }
    menu(s, all, i) { return [{ text: "Edit", icon: "edit", key: "Enter", run: () => this.edit(s.key, "title") }, { text: "Earlier", icon: "upward", key: "Shift Up", off: !i && all[0].length < 2, run: () => this.shift(s.key, -1) }, { text: "Later", icon: "downward", key: "Shift Down", off: i === all.length - 1 && all[i].length < 2, run: () => this.shift(s.key, 1) }, "-", { text: "Take out", icon: "bin", bad: true, off: this.steps.length < 2, run: () => this.drop(s.key) }]; }
    async whoMenu(at_, now, then) {
      const bots = await Co.helpers(), have = new Set(bots.map((b) => b.name)), own = [...new Map(this.steps.map((s) => s.who).filter((w) => w?.name && !have.has(w.name) && !isNetie(w)).map((w) => [w.name, w])).values()];
      Look.menu(at_, [...[...bots, ...own].map((b) => ({ text: b.name, icon: Look.who(b, { size: 20 }), on: b.name === now?.name, run: () => b.name !== now?.name && then({ id: b.id, name: b.name, face: b.face || null }) })), "-", { text: "Somebody new", icon: "plus", run: () => Co.form({ title: "Somebody new", ok: "Use this name", fields: [{ name: "name", label: "Name", required: true, max: 40, placeholder: "Price checker" }], submit: async (_f, all) => { $("coBox").close(); then({ id: "", name: all.name, face: null }); return false; } }) }], { title: "Who does it" });
    }

    /* ---- in place ---- */
    edit(key, where) { if (this.open === key) return; const go = () => { this.open = key; this.draw(); const f = this.kept?.f[where] || this.kept?.f.title; f?.focus({ preventScroll: true }); if (f?.select && where === "title") f.select(); this.kept?.el.scrollIntoView({ block: "nearest" }); }; if (this.open) this.done().then((ok) => ok !== false && go()); else go(); }
    add() { const lead = this.one.job.lead; this.new = { key: "new", title: "", brief: "", out: "", needs: waves(ownWave(this.steps)).at(-1).map((s) => s.key), who: isNetie(lead) ? null : lead, wave: 0 }; this.edit("new", "title"); }
    form(s) {
      if (this.kept?.key === s.key) return this.kept.el; const v = { needs: new Set(s.needs), who: s.who }, isNew = s.key === "new", bad = isNew ? new Set() : rests(this.steps, s.key), esc = (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); this.close(true); } };
      const f = { title: h("input", { class: "input", value: s.title, maxlength: 120, required: true, placeholder: "What this step is", "data-k": "ed-title" }), brief: h("textarea", { class: "input", rows: 3, maxlength: 4000, required: true, value: s.brief, placeholder: "What to do, and what to look at", "data-k": "ed-brief", oninput: () => grow(f.brief, 360) }), out: h("input", { class: "input", value: s.out, maxlength: 120, placeholder: isNew ? "Netie picks a name" : "", "data-k": "ed-out" }) };
      const who = h("button", { type: "button", class: "btn jb-who", "data-k": "ed-who", onclick: (e) => this.whoMenu(e.currentTarget, v.who, (w) => { v.who = w; named(); }) }), named = () => who.replaceChildren(v.who ? face(v.who, 20) : icon("person"), h("span", {}, v.who?.name || (isNew ? "Netie picks" : "Netie"))); named();
      const others = this.steps.filter((x) => !bad.has(x.key)), err = h("p", { class: "err", role: "alert" }), row = (label, el) => h("label", { class: "jb-ed" }, h("span", {}, label), el);
      const el = h("form", { class: "jb-st jb-st--open", "data-m": "s" + s.key, "data-key": s.key, novalidate: true, "aria-label": isNew ? "New step" : `Edit: ${s.title}`, onkeydown: esc, onsubmit: (e) => { e.preventDefault(); this.done(); } }, row("Step", f.title), row("What to do", f.brief), h("div", { class: "jb-ed jb-ed--two" }, h("div", { class: "jb-ed" }, h("span", {}, "Who"), who), row("What comes out", f.out)),
        others.length > 0 && h("div", { class: "jb-ed" }, h("span", {}, "Waits for"), h("div", { class: "jb-needs" }, others.map((x) => h("button", { type: "button", class: "jb-need", "aria-pressed": String(v.needs.has(x.key)), "data-k": "need-" + x.key, onclick: (e) => { const on_ = !v.needs.has(x.key); if (on_) v.needs.add(x.key); else v.needs.delete(x.key); e.currentTarget.setAttribute("aria-pressed", String(on_)); } }, icon("check"), x.title)))),
        err, h("div", { class: "acts" }, h("button", { type: "submit", class: "btn", "data-k": "ed-done" }, isNew ? "Add" : "Done"), btn("Cancel", () => this.close(true), { class: "btn--quiet" }), !isNew && this.steps.length > 1 && btn("Take out", () => { this.close(); this.drop(s.key); }, { class: "btn--quiet btn--bad far" })));
      this.kept = { key: s.key, el, f, v, err, s }; requestAnimationFrame(() => grow(f.brief, 360)); return el;
    }
    close(draw) { const key = this.open; this.open = ""; this.kept = null; this.new = null; if (draw) { this.draw(); if (!coarse()) this.el.querySelector(`[data-k="${key === "new" ? "step-add" : "st-" + CSS.escape(key)}"]`)?.focus({ preventScroll: true }); } }
    /* false when it could not be kept: the words stay in the fields. */
    async done() {
      const k = this.kept; if (!k) return true; const got = { title: k.f.title.value.trim(), brief: k.f.brief.value.trim(), out: k.f.out.value.trim(), who: k.v.who, needs: [...k.v.needs] };
      for (const w of ["title", "brief"]) if (!got[w]) { k.f[w].focus(); put(k.err, w === "title" ? "Give the step a name." : "Say what to do."); return false; }
      if (k.key === "new") { const s = { title: got.title, brief: got.brief, needs: got.needs, ...(got.who && { who: got.who }), ...(got.out && { out: got.out }) }; return this.save([...this.steps, s], "Added", k); }
      if (["title", "brief", "out"].every((w) => got[w] === k.s[w]) && got.who?.name === k.s.who?.name && got.needs.length === k.s.needs.length && got.needs.every((x) => k.s.needs.includes(x))) { this.close(true); return true; }
      return this.save(this.steps.map((s) => s.key === k.key ? { ...s, ...got } : s), "", k);
    }
    drop(key) { const was = this.steps; return this.save(this.steps.filter((s) => s.key !== key).map((s) => ({ ...s, needs: s.needs.includes(key) ? [...new Set([...s.needs.filter((k) => k !== key), ...was.find((x) => x.key === key).needs])] : s.needs })), "Taken out"); }
    /* The whole plan goes to the server with the seal of the one that was shown. If somebody changed it meanwhile, theirs is shown and what was typed here stays. */
    async save(steps, said = "", form = null) {
      if (form && this.queue) return false; if (!form) { this.local = steps; this.draw(true); }
      /* Quick hands: one change after the other, each with the seal of the one before. When one is refused, those behind it are dropped. */
      this.queue++; const before = this.last, mine = this.last = (async () => (!before || await before) && this.keep(steps, said, form))(), ok = await mine; this.queue--; if (this.last === mine) this.last = null; return ok;
    }
    async keep(steps, said, form) {
      const j = this.one.job, was = j.steps;
      const send = (seal, xs) => post(`${enc(j.id)}/steps`, { seal, steps: xs.map(({ key, title, brief, who, needs, out }) => ({ ...(key && { key }), title, brief, ...(who && { who }), needs, ...(out && { out }) })) }, "PUT");
      try {
        const got = await send(j.seal, steps); if (form) this.close(); this.mine = true; this.one.tell(""); this.one.put(got); this.mine = false; if (form && !coarse()) this.el.querySelector(`[data-k="st-${CSS.escape(form.key)}"]`)?.focus({ preventScroll: true });
        if (said) Co.said(said, { text: "Undo", run: async () => this.one.put(await send(this.one.job.seal, was)) }); return true;
      } catch (e) {
        this.local = null; if (e.status === 409) await this.one.changed(); else { if (form) put(form.err, e.status === 0 ? "Not saved. " + e.message : e.message); else { this.draw(); Co.said(e.status === 0 ? "Not saved. " + e.message : e.message); } } return false;
      }
    }

    /* ---- moving: to stand beside others is to run beside them ---- */
    place(key, to) {
      const groups = waves(ownWave(this.steps)).map((w) => w.map((s) => s.key)), from_ = groups.findIndex((g) => g.includes(key)); if (to.join === from_ || (groups[from_].length === 1 && (to.gap === from_ || to.gap === from_ + 1))) return;
      groups[from_] = groups[from_].filter((k) => k !== key); if (to.join !== undefined) groups[to.join].push(key); else groups.splice(to.gap, 0, [key]);
      const left = groups.filter((g) => g.length), level = new Map(left.flatMap((g, i) => g.map((k) => [k, i]))), by = new Map(this.steps.map((s) => [s.key, s]));
      const steps = left.flatMap((g, i) => g.map((k) => { let needs = by.get(k).needs.filter((x) => level.get(x) < i); if (i && !needs.some((x) => level.get(x) === i - 1)) needs = [...needs, ...left[i - 1]]; return { ...by.get(k), needs, wave: i }; })); this.moved = key; return this.save(steps, "Moved");
    }
    shift(key, by) { const all = waves(ownWave(this.steps)), i = all.findIndex((w) => w.some((s) => s.key === key)), alone = all[i].length < 2; if (by < 0 ? i > 0 : i < all.length - 1) this.place(key, { join: i + by }); else if (!alone) this.place(key, { gap: by < 0 ? 0 : all.length }); }
    lift(e, key, el) {
      const grip = e.target.closest(".jb-num"); if (e.button || (e.target.closest("button") && !grip) || (e.pointerType !== "mouse" && !grip)) return; if (grip && e.pointerType !== "mouse") e.preventDefault();
      const page = $("page"), x0 = e.clientX, y0 = e.clientY, top0 = page.scrollTop; let on_ = false, px = x0, py = y0, to = null, turn = 0;
      const aim = () => { const ws = [...this.el.querySelectorAll(".jb-wave[data-wave]")].map((w) => [Number(w.dataset.wave), w.getBoundingClientRect()]); let hit = null; for (const [i, r] of ws) { if (py < r.top + 6) { hit = { gap: i }; break; } if (py <= r.bottom - 6) { hit = { join: i }; break; } } return hit || { gap: ws.length }; };
      const paint = () => { for (const x of this.el.querySelectorAll(".is-aim")) x.classList.remove("is-aim"); if (to) this.el.querySelector(to.gap !== undefined ? `[data-gap="${to.gap}"]` : `[data-wave="${to.join}"]`)?.classList.add("is-aim"); };
      /* The step follows the hand at each move, and it lands where the hand lets go. A frame is only needed to scroll at the edges. */
      const follow = () => { el.style.transform = `translate(${px - x0}px, ${py - y0 + page.scrollTop - top0}px)`; const now = aim(); if (JSON.stringify(now) !== JSON.stringify(to)) { to = now; paint(); } };
      const run = () => { if (!on_) return; const by = py > innerHeight - 90 ? 8 : py < 90 ? -8 : 0; if (by) { page.scrollTop += by; follow(); } turn = requestAnimationFrame(run); };
      const move = (ev) => { px = ev.clientX; py = ev.clientY; if (!on_ && Math.hypot(px - x0, py - y0) > 6) { on_ = true; el.classList.add("is-held"); this.el.classList.add("is-moving"); run(); } if (on_) { ev.preventDefault(); follow(); } };
      const end = (drop) => { removeEventListener("pointermove", move); removeEventListener("pointerup", up); removeEventListener("pointercancel", off); removeEventListener("keydown", esc, true); cancelAnimationFrame(turn); if (!on_) return; on_ = false; const block = (ev) => { ev.preventDefault(); ev.stopPropagation(); }; addEventListener("click", block, { capture: true, once: true }); setTimeout(() => removeEventListener("click", block, true), 0); this.el.classList.remove("is-moving"); const aimed = to; to = null; paint(); const done = drop && aimed ? this.place(key, aimed) : null; if (!done) { const was = el.style.transform; el.style.transform = ""; if (!Look.calm()) el.animate([{ transform: was }, { transform: "none" }], { duration: 200, easing: "ease-out" }); } el.classList.remove("is-held"); };
      const up = (ev) => { px = ev.clientX; py = ev.clientY; if (on_) follow(); end(true); }, off = () => end(false), esc = (ev) => { if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); end(false); } }; addEventListener("pointermove", move, { passive: false }); addEventListener("pointerup", up); addEventListener("pointercancel", off); addEventListener("keydown", esc, true);
    }
    /* A thread from each step to those that wait for it, where there is room to draw them. */
    wire() {
      const box = this.el.getBoundingClientRect(); this.wires.setAttribute("width", Math.max(0, box.width)); this.wires.setAttribute("height", Math.max(0, box.height)); if (!box.width || box.width <= 700) { this.wires.replaceChildren(); return; }
      const at_ = (k) => { const el = this.el.querySelector(`[data-key="${CSS.escape(k)}"]`), w = el?.parentNode; return el && { x: w.offsetLeft + el.offsetLeft + el.offsetWidth / 2, y: w.offsetTop + el.offsetTop, h: el.offsetHeight }; }, out = [];
      for (const s of this.steps) for (const k of s.needs) { const a = at_(k), b = s.key && at_(s.key); if (!a || !b) continue; const x1 = a.x, y1 = a.y + a.h, x2 = b.x, y2 = b.y, m = (y2 - y1) / 2; out.push(svg("path", { d: `M${x1} ${y1}C${x1} ${y1 + m} ${x2} ${y2 - m} ${x2} ${y2}`, "data-a": k, "data-b": s.key })); } this.wires.replaceChildren(...out); this.lit(this.hot || "");
    }
    lit(key) { this.hot = key; for (const p of this.wires.children) p.classList.toggle("is-hot", !!key && (p.dataset.a === key || p.dataset.b === key)); }
  }

  /* ---- one step: beside the job on a wide screen, a page of its own on a phone ---- */
  class Panel {
    constructor(one) {
      this.one = one; const box = (cls = "") => h("div", { class: "jb-p " + cls }); this.top = h("header", { class: "jb-p__top" }); this.say = h("p", { class: "jb-p__now" }); this.odd = box("jb-p__odd"); this.made = box(); this.words = box("jb-words"); this.seen = box(); this.notes = box(); this.did = box(); this.asked = box(); this.past = box();
      this.text = h("textarea", { class: "input", rows: 1, maxlength: 4000, "data-k": "p-say", oninput: () => grow(this.text, 160), onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !coarse()) { e.preventDefault(); this.form.requestSubmit(); } } }); this.go = h("button", { type: "submit", class: "btn", "data-k": "p-go" }); this.stop = btn("Stop", () => this.one.step_("stop", {}, "Stopped. What was made is kept."), { class: "btn--small", "data-k": "p-stop" });
      this.form = h("form", { class: "jb-p__say", onsubmit: (e) => { e.preventDefault(); this.send(); } }, this.text, this.go);
      this.el = h("aside", { class: "jb-panel", tabindex: "-1", hidden: true, "aria-label": "Step" }, this.top, h("div", { class: "jb-p__in" }, this.say, this.odd, this.made, this.words, this.seen, this.notes, this.did, this.asked, this.past), this.form);
    }
    put(j, s) {
      this.el.hidden = !s; if (!s) return; const other = this.s?.key !== s.key; this.s = s; if (other) { const kept = Co.keeps(`job/${j.id}/${s.key}`); this.text.dataset.stay = kept["data-stay"]; this.text.value = kept.value; this.text.style.height = ""; if (kept.value) requestAnimationFrame(() => grow(this.text, 160)); this.all = false; this.el.querySelector(".jb-p__in").scrollTop = 0; } const t = last(s), c = t?.check, run = ["working", "checking"].includes(s.state), ended = ["done", "stopped", "failed", "needs_you"].includes(s.state), mine = !viewer() && !["planning", "plan"].includes(j.state);
      part(this.top, [s.title, s.who?.id, s.who?.name, s.state, shown(s)], () => [face(s.who, 40, DOES[s.state]), h("div", {}, h("h2", {}, s.title), h("p", {}, h("span", {}, s.who?.name || "Netie"), stateOf(s.state))), h("div", { class: "jb-p__do" }, this.stop, tool("close", "Close", () => this.one.shut(), { class: "jb-p__x" }))]);
      put(this.say, s.state === "done" || doubt(s) ? "" : stepSays(s, j)); part(this.odd, doubt(s), () => doubt(s) && this.one.doubtBox(s, doubt(s), true)); part(this.made, [s.files.map((f) => [keyOf(f), f.size]), s.ended_at], () => s.files.length > 0 && [h("h3", {}, "Made"), h("div", { class: "jb-files" }, s.files.map((f) => fileCard(j.room, f, s.ended_at)))]);
      part(this.words, [t?.words], () => t?.words && Co.rich(t.words)); part(this.seen, [c], () => c && c.state !== "sent_back" && !doubt(s) && this.one.checkLines(c, []));
      part(this.notes, s.notes, () => s.notes?.length > 0 && [h("h3", {}, "Comments"), h("ul", { class: "jb-said" }, s.notes.map((x) => h("li", {}, x.where && h("small", {}, x.where), h("p", {}, x.text), h("small", {}, [x.by?.name && x.by.name !== "person" ? x.by.name : "You", when(x.at), x.done ? "done" : ""].filter(Boolean).join(", ")))))]);
      part(this.did, [s.did, s.did_total, this.all], () => { const xs = this.all ? s.did || [] : (s.did || []).slice(-6), more = (s.did_total || xs.length) - xs.length; return xs.length > 0 && [h("h3", {}, "What it did"), more > 0 && (s.did.length > xs.length ? h("button", { type: "button", class: "plain", "data-k": "p-all", onclick: () => { this.all = true; this.put(this.one.job, this.s); } }, `${more} before this`) : h("p", { class: "mute small" }, `${more} before this`)), h("ol", { class: "jb-did" }, xs.map((x) => h("li", { class: x.bad ? "is-bad" : null }, h("time", {}, Co.clock(Co.stamp(x.at))), h("span", {}, x.bad && h("span", { class: "sr" }, "Not done: "), x.text))))]; });
      part(this.asked, [s.brief, s.out, s.needs], () => [h("h3", {}, "Asked for"), h("p", { class: "jb-brief" }, s.brief), h("p", { class: "mute small" }, `Comes out: ${s.out}`)]);
      const old = (s.tries || []).filter((x) => x !== t && (x.files.length || x.words)); part(this.past, [old, s.picked, j.can.notes], () => old.length > 0 && [h("h3", {}, "Earlier"), h("ul", { class: "jb-past" }, old.map((x) => h("li", {}, h("p", {}, h("b", {}, `Version ${x.n}`), " ", x.check && h("span", {}, checked(x.check))), h("div", { class: "jb-row__f" }, x.files.map((f) => chip(j.room, f, x.ended_at)), mine && j.can.notes && x.files.length > 0 && btn("Use this one", () => this.one.step_("pick", { n: x.n }, `Version ${x.n} is used now`), { class: "btn--small", "data-k": "pick" + x.n })))))]);
      this.form.hidden = !mine || !(run || ended) || (j.state === "done" && !j.can.notes); this.stop.hidden = !run || !mine; const name = s.who?.name || "Netie", say = run ? `Tell ${name} something` : doubt(s) ? HOW : "What should change?"; this.text.placeholder = run ? "Tell it something" : say; this.text.setAttribute("aria-label", say); put(this.go, run ? "Tell" : doubt(s) ? "Send back" : "Do it again");
    }
    async send() {
      const s = this.s, words = this.text.value.trim(), run = ["working", "checking"].includes(s.state), box = this.text.dataset.stay; if (run && !words) { this.text.focus(); return; } this.go.disabled = true;
      const j = this.one.job, got = run ? await this.one.step_("tell", { text: words }, "It reads this before its next step") : doubt(s) ? await this.one.sendBack(s, doubt(s), words) : words && j.can.notes ? await this.one.act("notes", { notes: [{ step: s.key, file: "", where: "", text: words }] }, "Sent. The step runs again") : await this.one.step_("again", {}, words ? "" : "The step runs again") && (!words || await this.one.step_("tell", { text: words }, "Sent. The step runs again")); this.go.disabled = false; if (got) { if (this.text.dataset.stay === box) Co.sent(this.text); else Co.say.Drafts.set("box/" + box, ""); }   /* another step may stand there by now, with words of its own */
    }
  }
  const fileCard = (room, f, stamps) => h("button", { type: "button", class: "jb-file", "data-k": "card-" + keyOf(f), "aria-label": `Open ${f.name}`, onclick: () => openFile(room, f, stamps) }, f.picture ? h("img", { src: f.picture, alt: "", loading: "lazy" }) : Co.firstPage(room, { ...f, at: stamps }), h("span", {}, f.name));

  /* The foot sticks to the edge of the screen. A browser that wants to show the letter just typed there scrolls to where the
     foot would stand if it did not stick: the end of the page. So while somebody types in it, only their own hand moves the page. */
  function still(page, feet) {
    let top = page.scrollTop, hand = -Infinity; const mine = () => { hand = performance.now(); }, types = () => feet.some((f) => f.contains(doc.activeElement)) && doc.activeElement.matches("textarea, input");
    const moved = () => { if (!types() || performance.now() - hand < 250) { if (performance.now() - hand < 250) mine(); top = page.scrollTop; } else if (page.scrollTop !== top) page.scrollTop = top; };
    const all = [["scroll", moved], ["wheel", mine], ["touchmove", mine], ["pointerdown", (e) => { if (!feet.some((f) => f.contains(e.target))) mine(); }]]; for (const [k, fn] of all) page.addEventListener(k, fn, { passive: true }); return () => { for (const [k, fn] of all) page.removeEventListener(k, fn); };
  }

  /* ---- one job, from its plan to its result ---- */
  const KEPT = "netie:jobs-notes:";
  class One {
    constructor(id, step) {
      this.id = id; this.step = step; this.job = null; this.pressed = 0; this.notes = this.kept(); this.spot = null; this.then = null;
      this.title = h("h1", { class: "jb-title", "data-record": id, onclick: () => this.title.classList.toggle("is-all") }); this.state = h("span"); this.now = h("span", { class: "jb-lead__n" }); this.time = h("time"); this.line = h("span", { class: "jb-headline" });
      this.stop = btn("Stop", () => this.halt(), { class: "only-wide" }); this.more = tool("more", "More", (e) => Look.menu(e.currentTarget, this.menu()), { class: "more", "aria-haspopup": "menu" });
      this.head = h("header", { class: "head jb-head" }, h("div", {}, this.title, h("p", { class: "lead jb-lead" }, this.state, this.now, this.time), this.line), h("div", { class: "acts" }, this.stop, this.more));
      this.told = h("p", { class: "jb-told", role: "status", hidden: true }); this.heard = h("p", { class: "sr", role: "status" }); this.asks = h("div", { class: "jb-asks" }); this.odd = h("div", { class: "jb-odds" }); this.race = h("section", { class: "jb-racebox", "aria-label": "Tries" }); this.seen = h("div", { class: "jb-seen" }); this.words = h("div", { class: "jb-words" }); this.paper = new Paper((spot, now) => { this.spot = spot; if (now) this.comment(); else this.footer(); }); this.hint = h("p", { class: "mute small jb-hint" });
      this.res = h("section", { class: "jb-res", "aria-label": "Result" }, this.seen, this.words, this.paper.el, this.hint); this.plan = new Plan(this); this.rows = new Rows(this); this.steps = h("section", { class: "jb-steps", "aria-label": "Steps" }); this.about = h("section", { class: "jb-about" }); this.panel = new Panel(this);
      this.left = h("div", { class: "jb-left" }); this.right = h("div", { class: "jb-right" }); this.main = h("div", { class: "jb-one", onscroll: () => this.main.classList.toggle("is-over", this.main.scrollTop > 4) }, this.left, this.right); this.foot = h("footer", { class: "jb-foot", hidden: true }); this.parts = [this.head, this.heard, this.main, this.foot]; this.changeForm();
    }
    fits(r) { return jobOf(r.id) === this.id; }
    kept() { try { return JSON.parse(localStorage.getItem(KEPT + this.id) || "[]"); } catch { return []; } }
    keep() { try { if (this.notes.length) localStorage.setItem(KEPT + this.id, JSON.stringify(this.notes)); else localStorage.removeItem(KEPT + this.id); } catch { /* a private window: only while this page is open */ } }
    /* What was asked for before a press is older than what the press gave back, also when it comes in later: it is asked for again. */
    async load(first) {
      if (this.reading) { this.again = true; return this.reading; }
      this.reading = (async () => { do { this.again = false; const n = this.pressed, j = await api("/jobs/" + enc(this.id)); if (n !== this.pressed) this.again = true; else { this.put(j, true); this.late(); } } while (this.again); })();
      try { await this.reading; } catch (e) { if (first || e.status !== 404) throw e; if (kit.here !== this || !open_(this)) return; this.end(); Co.said("This job is not here any more"); Co.go("jobs"); return; } finally { this.reading = null; }
    }
    /* A press that came too late says so together with the new plan, and once. */
    late() { const told = TOLD.get(this.id); if (!told) return; TOLD.delete(this.id); this.tell(this.job.state === "plan" ? told : "It has started already."); }
    start() {
      this.off = on((x) => { if (!x.id || x.id === this.id) { clearTimeout(this.soon); this.soon = setTimeout(() => this.load().catch(() => {}), 160); } }); this.beat = setInterval(() => { if (doc.hidden || !this.job) return; this.rows.tick(); this.clock(); }, 10000); this.paper.start(); const free = [$("page"), this.main].map((x) => still(x, [this.foot, this.panel.form])); this.free = () => free.forEach((off) => off()); this.shape();
      this.wide = matchMedia("(max-width: 760px)"); this.high = new ResizeObserver(() => { this.room(); this.green(); }); for (const el of [this.foot, this.panel.form, this.head, $("page")]) this.high.observe(el); this.onWide = () => { this.bar(); this.box.dataset.step = this.step; }; this.wide.addEventListener("change", this.onWide); this.box.classList.add("page--job"); this.box.dataset.step = this.step; this.named(); Look.context({ kind: "job", id: this.id, name: this.job.title });
      once(this.head, () => { if (kit.here !== this) return; this.bar(); this.plan.wire(); this.aside(); this.room(); });
    }
    end() { this.off?.(); this.free?.(); clearInterval(this.beat); clearTimeout(this.soon); this.paper.end(); this.plan.end(); this.high?.disconnect(); doc.body.style.removeProperty("--jb-foot"); this.wide?.removeEventListener("change", this.onWide); }
    get box() { return this.head.parentNode || this.main; }
    /* Past its plan a job on a wide screen has a head and a foot that stand, and between them a place that scrolls (co-jobs.css). */
    shape() { this.head.parentNode?.classList.toggle("is-run", !["planning", "plan"].includes(this.job.state)); }
    get pane() { return getComputedStyle(this.main).overflowY === "auto" ? this.main : $("page"); }
    top_() { this.pane.scrollTo({ top: 0, behavior: Look.calm() ? "auto" : "smooth" }); }
    /* How high the foot is, for a line that pops up over it. */
    room() {
      if (!this.main.isConnected) return; const el = [this.foot, phone() && this.panel.form].find((x) => x && x.offsetHeight), end = $("page").getBoundingClientRect().bottom;
      doc.body.style.setProperty("--jb-foot", Math.max(0, Math.round(innerHeight - (el ? Math.min(end, el.getBoundingClientRect().top) : end))) + "px");
    }
    named() { doc.title = `${this.job.title} - Netie`; }
    async update(r, fresh) { this.named(); const s = stepOf(r.id); if (s !== this.step) this.open(s); if (fresh) await this.load(); }
    /* The strip at the top of a phone, which the shell draws only when a page comes in. */
    bar() { const s = phone() && this.job?.steps.find((x) => x.key === this.step), b = $("barBack"); if (!b) return; b.hidden = false; b.href = "#/" + (s ? "jobs/" + enc(this.id) : "jobs"); b.setAttribute("aria-label", s ? "Back to the job" : "Back to Jobs"); put($("barName"), s ? s.title : this.job?.title || ""); }
    open(key) {
      const page = $("page"), had = this.step, small = phone(), change = () => { this.step = key; this.box.dataset.step = key; this.panel.put(this.job, this.job.steps.find((s) => s.key === key)); for (const r of this.rows.rows.values()) r.el.classList.toggle("is-open", r.key === key); this.place(this.job); this.bar(); if (small) page.scrollTop = key ? 0 : this.top || 0; };
      if (small && key && !had) this.top = page.scrollTop; const over = () => { if (key) this.panel.el.focus({ preventScroll: true }); else this.steps.querySelector(`[data-k="row-${CSS.escape(had)}"]`)?.focus({ preventScroll: true }); }; if (small) Look.go(change, key ? "in" : "out").then(over); else { change(); over(); }
    }
    shut() { if (this.step) Co.go("jobs/" + enc(this.id)); }
    tell(text, more) { this.told.hidden = !text; this.told.replaceChildren(); Co.add(this.told, [text, more]); }

    /* ---- drawing ---- */
    clock() { const j = this.job, end = j.steps.map((s) => s.ended_at || "").sort().at(-1) || j.ended_at; put(this.time, !j.started_at ? "" : end && !RUNS.includes(j.state) && j.state !== "needs_you" ? `Took ${since(j.started_at, end)}` : since(j.started_at)); }
    doubts(j) { const c = j.result?.check, out = j.steps.filter(doubt).map((s) => [s, doubt(s)]); return out.length || c?.state !== "unsure" || !j.can.accept ? out : [[null, c]]; }
    put(j, read = false) {
      if (!read) this.pressed++; const was = this.job; this.job = j; if (j.state === "failed" && !seen.has(j)) { seen.add(j); Co.count(); } put(this.title, j.title).title = j.title; part(this.state, j.state, () => stateOf(j.state)); this.clock();
      put(this.now, j.state === "planning" ? `${j.lead?.name || "Netie"} writes the plan. Nothing has started.` : j.state === "plan" ? "Nothing has started yet." : j.state === "done" ? "Accepted" : j.state === "ready" || j.asks.length || this.doubts(j).length ? "" : says(j)); this.stop.hidden = !j.can.stop || j.state === "plan";
      part(this.line, j.steps.map((s) => [s.key, s.wave]), () => j.steps.length > 1 && (this.marks = line(j.steps))); if (this.marks && j.steps.length > 1) line(j.steps, this.marks);
      const mode = (x) => !x ? "" : ["planning", "plan"].includes(x.state) ? "plan" : "run", draw = () => {
        this.keyed(this.asks, j.asks, (a) => a.card.id, (a) => this.ask(a)); const odd = this.doubts(j); this.keyed(this.odd, odd, ([s, c]) => JSON.stringify([s?.key, s?.title, s?.files.map(keyOf), c]), ([s, c]) => this.doubtBox(s, c)); this.result(j, odd); this.raced(j);
        if (mode(j) === "plan") { if (!j.steps.length) part(this.steps, "none", () => h("div", { class: "jb-plan is-coming", role: "status", "aria-label": "The plan is being written" }, [1, 2, 3].map(() => h("div", { class: "jb-st" }, h("div", { class: "bone" }), h("div", { class: "bone" }))))); else { part(this.steps, "plan", () => this.plan.el); this.plan.put(j); } this.plan.el.classList.toggle("is-late", j.state === "planning"); } else { this.rows.put(j); part(this.steps, "rows", () => this.rows.el); }
        this.panel.put(j, j.steps.find((s) => s.key === this.step)); this.place(j); this.told_(j);
      };
      if (was && mode(was) !== mode(j)) Look.move(this.main, draw, ".jb-wave[data-m]"); else draw(); this.footer(); if (this.head.isConnected && was && was.title !== j.title) { this.bar(); this.named(); }
    }
    /* Where each part stands. The steps come first while they run, and beside the result when it is there. */
    place(j) {
      const plan = ["planning", "plan"].includes(j.state), run = ["working", "checking", "waiting"].includes(j.state), has = !this.res.hidden, left = [this.told, this.asks, this.odd, ...(plan || !has || run ? [this.steps] : []), this.race, ...(has ? [this.res] : [])], right = plan ? [this.about] : [this.panel.el, ...(has && !run ? [this.steps] : []), this.about];
      const at_ = doc.activeElement; for (const [el, want] of [[this.left, left], [this.right, right]]) { const is = [...el.children]; if (is.length !== want.length || want.some((x, i) => x !== is[i])) el.replaceChildren(...want); } if (at_ !== doc.activeElement && this.main.contains(at_)) at_.focus({ preventScroll: true }); this.main.classList.toggle("is-plan", plan); this.shape(); this.main.classList.toggle("is-step", !!this.step && !this.panel.el.hidden); this.green();
    }
    keyed(el, items, key, make_) { const had = el.kept || new Map(), now = new Map(items.map((x) => [key(x), had.get(key(x)) || make_(x)])), want = [...now.values()]; el.kept = now; if (want.length === el.children.length && want.every((x, i) => x === el.children[i])) return; const at_ = doc.activeElement; el.replaceChildren(...want); if (at_ !== doc.activeElement && el.contains(at_)) at_.focus({ preventScroll: true }); }
    told_(j) {
      part(this.about, [j.goal, j.given, j.by, j.made_at, j.title], () => [(j.goal && j.goal !== j.title || j.given?.length > 0) && [h("h3", {}, "Asked for"), h("p", { class: "jb-goal" }, j.goal), j.given?.length > 0 && h("div", { class: "jb-row__f" }, j.given.map((f) => chip(j.room, f, "")))], h("p", { class: "mute small" }, j.by?.name && j.by.name !== "person" ? `Asked by ${j.by.name}, ${ago(j.made_at)}` : `Asked ${ago(j.made_at)}`, j.private && ". Only you see it.")]);
    }
    /* One green button on the screen: the first thing that waits has it, the others look like any button. A drawer over the page comes first. */
    green() { [...(this.step && !broad() ? this.panel.odd.children : []), ...this.asks.children, ...this.odd.children].forEach((el, i) => { el.main ||= el.querySelector(".btn--main"); el.main?.classList.toggle("btn--main", !i); }); }
    ask(a) {
      const s = this.job.steps.find((x) => x.key === a.step), w = s?.who || this.job.lead, then = (r) => this.answered(r), card = viewer() ? h("div", { class: "ask-q" }, h("h3", {}, a.card.question || a.card.title), h("p", { class: "mute" }, "Waits for an answer")) : a.kind === "question" ? Co.questionCard(a.card, then) : Co.approvalCard(a.card, then);
      const el = h("div", { class: "jb-ask" }, h("p", { class: "jb-ask__w" }, face(w, 28, "waiting", "down"), h("b", {}, w?.name || "Netie"), s && h("span", {}, s.title)), card); el.press = card.press; return el;
    }
    async answered() { await this.load().catch(() => {}); this.offer(); }
    /* What the checker could not settle is settled here, by the person: it is fine, or it goes back, best with a line how. The drawer has
       that line at its foot, and says already which step it is. */
    doubtBox(s, c, inside) {
      const next_ = () => this.offer(), files = s?.files || [], fine = () => s ? this.step_("pass", {}, "Kept as it is", s.key) : this.accept(), over = async (run) => { const got = await run(); if (got) Co.sent(say); return got; }, back_ = btn("Send back", (e) => this.once(e, () => over(() => this.sendBack(s, c, say.value.trim())), next_));
      const say = h("textarea", { class: "input", rows: 1, maxlength: 2000, placeholder: HOW, "aria-label": HOW, "data-k": "odd-say", ...Co.keeps(`job/${this.id}/odd/${s?.key || ""}`), oninput: () => grow(say, 140), onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !coarse()) { e.preventDefault(); back_.click(); } } });
      const about = s && !inside && this.job.steps.length > 1 && h("p", { class: "jb-odd__s" }, h("b", {}, s.title), files.map((f) => h("button", { type: "button", class: "plain", "data-k": "odd-" + keyOf(f), title: `Show ${f.name}`, onclick: () => this.shows(f) }, f.name)));
      return kit.odd({ ...c, tried: s ? kit.tried(s) : 0 }, about, !viewer() && [!inside && say, h("div", { class: "acts" }, btn("It is fine", (e) => this.once(e, () => over(fine), next_), { class: "btn--main" }), !inside && back_)]);
    }
    /* With a line whoever did it goes on with that. Without one a new helper begins again. */
    sendBack(s, c, words) {
      if (s) return this.step_(words ? "tell" : "again", words ? { text: words } : {}, "Sent back", s.key);
      return this.act("notes", { notes: [c.reasons.join(" "), words].filter(Boolean).map((text) => ({ step: "", file: "", where: "", text })) }, "Sent back");
    }
    async once(e, fn, then) { const b = e.currentTarget.parentNode.querySelectorAll("button"); for (const x of b) x.disabled = true; try { await fn(); } finally { for (const x of b) x.disabled = false; } then?.(); }
    checkLines(c, n) { return kit.checks(c?.state === "sent_back" ? null : c, n.length, n.at(-1)?.check.reasons[0]); }
    result(j, odd) {
      const open = odd.map(([s]) => s).filter(Boolean), r = j.result || (open.length ? { words: open.length < 2 ? last(open[0])?.words : "", files: open.flatMap((s) => s.files), check: null } : null), plan = ["planning", "plan"].includes(j.state); this.res.hidden = !r || plan; if (this.res.hidden) return; const n = j.steps.flatMap(back), stamps = j.steps.map((x) => x.ended_at || "").sort().at(-1) || "";
      part(this.seen, [odd.length, r.check, n.map((t) => t.check.reasons)], () => !odd.length && (r.check || n.length > 0) && this.checkLines(r.check, n)); const same = j.mode === "race" && j.steps.some((x) => x.tries?.length > 1 && last(x)?.words === r.words); part(this.words, [r.words, same], () => r.words && !same && Co.rich(r.words)); this.paper.has = this.notes; this.paper.put(j.room, r.files, stamps); this.paper.marks(this.notes); this.res.classList.toggle("is-old", RUNS.includes(j.state));
    }
    /* A file of the result, chosen from a place above it. */
    shows(f) { this.paper.choose(null); this.paper.open(f, this.paper.stamps); this.paper.el.scrollIntoView({ block: "start", behavior: Look.calm() ? "auto" : "smooth" }); }
    raced(j) {
      const s = j.mode === "race" && j.steps.find((x) => x.tries?.length > 1); this.race.hidden = !s; if (!s) return;
      const may = !viewer() && !["waiting", "working", "checking"].includes(s.state);   /* also when nobody was picked: then it is the one way on */
      const fresh = part(this.race, [s.picked, s.why, s.tries, may], () => [s.picked && h("p", { class: "jb-race__w" }, h("b", {}, `${s.tries.find((t) => t.n === s.picked)?.who?.name || "One"} was picked. `), s.why), h("div", { class: "jb-race", tabindex: "0", role: "group", "aria-label": `${s.tries.length} tries` }, s.tries.map((t) => { const is = t.n === s.picked, f = t.files[0]; return h("article", { class: "jb-try" + (is ? " is-picked" : ""), "aria-label": `Try ${t.n}, by ${t.who?.name}` }, h("header", {}, face(t.who, 28, t.state === "working" ? "working" : is ? "done" : "still"), h("b", {}, t.who?.name)), f ? h("button", { type: "button", class: "jb-try__p", "aria-label": `Open ${f.name}`, onclick: () => openFile(j.room, f, t.ended_at) }, f.picture ? h("img", { src: f.picture, alt: "" }) : Co.firstPage(j.room, { ...f, at: t.ended_at })) : h("div", { class: "jb-try__p is-coming" }, stateOf(t.state)), h("p", {}, t.words), t.check && h("small", {}, checked(t.check)), is ? h("p", { class: "jb-try__y" }, icon("check"), "Picked") : t.files.length > 0 && may && btn("Use this one", () => this.step_("pick", { n: t.n }, `${t.who?.name}'s is used now`, s.key), { "data-k": "use" + t.n })); }))]);
      if (fresh) this.aside();
    }
    /* On a phone the tries are a strip: it stands at the one that was picked. */
    aside() { const strip = this.race.querySelector(".jb-race"), el = strip?.querySelector(".is-picked"); if (el && strip.scrollWidth > strip.clientWidth) strip.scrollLeft = el.offsetLeft - strip.offsetLeft - (strip.clientWidth - el.offsetWidth) / 2; }

    /* ---- the foot: always where the hand is, with the one thing to do now ---- */
    changeForm() {
      this.ask_ = h("textarea", { class: "input", rows: 1, maxlength: 2000, "data-k": "jb-change", ...Co.keeps(`job/${this.id}/plan`), placeholder: "Change it in words", "aria-label": "Change the plan in words", oninput: () => { grow(this.ask_, 120); this.ask_.form.classList.toggle("has-words", !!this.ask_.value.trim()); }, onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); this.ask_.form.requestSubmit(); } if (e.key === "Escape") this.ask_.blur(); } });
      this.begin = h("button", { type: "button", class: "btn btn--main jb-start", "data-k": "jb-start", onclick: () => this.go() }, "Start"); this.planFoot = h("form", { class: "jb-change", onsubmit: (e) => { e.preventDefault(); this.change(); } }, h("div", { class: "jb-change__t" }, this.ask_, h("button", { type: "submit", class: "icon", "aria-label": "Change the plan", title: "Change the plan (Enter)" }, icon("send"))), this.begin); if (this.ask_.value) requestAnimationFrame(() => this.ask_.dispatchEvent(new Event("input")));
    }
    footer() {
      put(this.hint, this.job.can.notes ? { table: "Press a row to comment on it.", text: "Mark words to comment on them." }[this.paper.sheet.dataset.kind] || "" : ""); const j = this.job, n = this.notes.length, odd = this.doubts(j).length > 0, late = j.state === "planning" && j.steps.length > 0, mode = this.saying ? "say" : (j.state === "plan" && (j.can.edit || j.can.start)) || (late && !viewer()) ? "plan" : n && j.can.notes ? "send" : j.can.accept && !odd ? "accept" : wayOn(j) ? "again" : (this.spot?.el || this.spot?.range) && j.can.notes ? "spot" : this.then ? "then" : "";
      this.foot.hidden = !mode; this.foot.dataset.mode = mode; const on_ = !this.spot?.label ? "Comment" : this.spot.where.startsWith("\"") ? "Comment here" : `Comment on ${this.spot.label}`; if (!mode) return;
      if (mode === "plan") { this.begin.disabled = late || !j.can.start; this.ask_.disabled = late || !j.can.edit; this.ask_.placeholder = late ? "Changing the plan" : "Change it in words"; } this.rest ||= h("div", { class: "jb-foot__in" }); const el = mode === "plan" ? this.planFoot : mode === "say" ? this.saying.el : this.rest; if (this.foot.firstChild !== el) this.foot.replaceChildren(el); if (el !== this.rest) return;
      const say = () => btn(on_, () => this.comment(), { "data-k": "jb-say" });
      part(this.rest, [mode, mode === "again" && [j.state, j.can.notes], on_, this.notes, this.list, this.then], () => mode === "accept" ? [say(), h("span", { class: "jb-gap_" }), btn("Accept", () => this.accept(), { class: "btn--main jb-yes", "data-k": "jb-yes" })] : mode === "spot" ? [say()] : mode === "again" ? [j.can.notes && say(), h("span", { class: "jb-gap_" }), btn(wayOn(j), (e) => this.once(e, () => this.redo()), { class: "btn--main jb-yes", "data-k": "jb-again" })]
        : mode === "then" ? [this.then.open && h("span", { class: "jb-gap_" }), this.then.open ? h("a", { class: "btn jb-next", href: "#/" + this.then.open, "data-k": "jb-next" }, h("span", {}, "Next"), " ", h("b", {}, this.then.title), icon("chev")) : h("p", { class: "jb-clear" }, mark("done"), h("b", {}, "All clear"))]
        : [this.list && h("ol", { class: "jb-tray" }, this.notes.map((x, i) => h("li", {}, h("div", {}, h("small", {}, [x.name, x.where].filter(Boolean).join(", ") || "All of it"), h("p", {}, x.text)), tool("close", "Take this comment out", () => { this.notes.splice(i, 1); this.keep(); if (!this.notes.length) this.list = false; this.paper.marks(this.notes); this.footer(); })))), h("button", { type: "button", class: "btn btn--quiet jb-count", "aria-expanded": String(!!this.list), "data-k": "jb-count", onclick: () => { this.list = !this.list; this.footer(); } }, Co.some(n, "comment"), icon("chev")), say(), h("span", { class: "jb-gap_" }), btn("Send", () => this.send(), { class: "btn--main jb-yes", "data-k": "jb-send", "aria-label": `Send ${Co.some(n, "comment")}` })]);
    }
    comment() {
      const j = this.job; if (!j.can.notes) return; const f = this.res.hidden ? null : this.paper.file, spot = this.spot, order_ = [...j.steps].sort((a, b) => b.wave - a.wave), step = f ? order_.find((s) => s.files.some((x) => keyOf(x) === keyOf(f)))?.key || order_[0]?.key : "";
      const text = h("textarea", { class: "input", rows: 2, maxlength: 2000, "aria-label": "Your comment", placeholder: "What should change?", "data-k": "jb-comment", ...Co.keeps(`job/${j.id}/comment`), oninput: () => grow(text, 180), onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !coarse()) { e.preventDefault(); form.requestSubmit(); } if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); shut(); } } }), shut = () => { Co.sent(text); this.saying = null; this.paper.hold(false); this.footer(); };
      const form = h("form", { class: "jb-write", onsubmit: (e) => { e.preventDefault(); const t = text.value.trim(); if (!t) { text.focus(); return; } Co.sent(text); this.notes.push({ step, file: fileOf(f), name: f?.name || "", where: spot?.where || "", text: t }); this.keep(); this.saying = null; this.paper.hold(false); this.paper.marks(this.notes); this.footer(); this.foot.querySelector('[data-k="jb-send"]')?.focus({ preventScroll: true }); } },
        h("p", {}, spot?.where ? h("b", {}, `On ${spot.label}`) : h("b", {}, f ? `On ${f.name}` : "On all of it"), spot?.said && h("span", {}, spot.said)), text, h("div", { class: "acts" }, h("button", { type: "submit", class: "btn btn--main" }, "Add"), btn("Cancel", shut, { class: "btn--quiet" })));
      this.saying = { el: form }; this.paper.hold(true); this.footer(); text.focus({ preventScroll: true }); grow(text, 180);
    }

    /* ---- pressing ---- */
    /* What happened is on the page, so no line pops up for it. Who listens instead of looking hears it. */
    act(what, json, said) { return Co.act(async () => { const got = await post(`${enc(this.id)}/${what}`, json); this.tell(""); this.then = null; this.put(got); put(this.heard, said || ""); return got; }); }
    step_(what, json, said, key = this.step || this.job.steps.find(doubt)?.key) { return this.act(`steps/${enc(key)}/${what}`, json, said); }
    redo() { return Co.act(async () => { this.tell(""); this.then = null; this.put(await goOn(this.job)); }); }
    halt() { return this.act("stop", {}, "Stopped. What was made is kept."); }
    async changed() { await this.load(); this.tell(this.job.state === "plan" ? CHANGED : "It has started already."); }
    async go() {
      if (this.begin.disabled || this.busy) return; this.busy = true; this.begin.disabled = true;
      try { if (this.plan.open && await this.plan.done() === false) return; if (this.plan.last && !await this.plan.last) return; await Co.act(() => begin(this.job, (got) => { this.tell(""); this.put(got); if (!coarse()) this.steps.querySelector("[data-row]")?.focus({ preventScroll: true }); this.top_(); })); } finally { this.busy = false; this.footer(); }
    }
    async change() { const words = this.ask_.value.trim(); if (!words || this.ask_.disabled) return; const back = Co.sent(this.ask_); if (this.plan.last) await this.plan.last; if (!await this.act("change", { text: words })) back(); }
    async send() { const got = await this.act("notes", { notes: this.notes.map(({ step, file, where, text }) => ({ step, file, where, text })) }); if (!got) return; this.notes = []; this.list = false; this.keep(); this.paper.marks([]); this.footer(); const n = got.steps.filter((s) => s.state !== "done").length; this.tell(`Sent. ${Co.some(n, "step")} ${n === 1 ? "runs" : "run"} again, the rest stays.`); this.top_(); }
    /* A small good moment: the marks close into one tick. Then what comes next. */
    async accept() {
      const got = await Co.act(() => post(`${enc(this.id)}/accept`)); if (!got) return; await this.close(); this.tell(""); this.put(got); this.state.querySelector(".jb-m")?.classList.add("is-new"); this.offer(true); return got;
    }
    async close() {
      const ms_ = this.marks?.isConnected && !Look.calm() ? [...this.marks.querySelectorAll(".jb-m")] : [], to = this.state.querySelector(".jb-m")?.getBoundingClientRect(); if (!ms_.length || !to) return; const run = { duration: 240, easing: "cubic-bezier(.4,0,.2,1)", fill: "forwards" }; this.marks.classList.add("is-closing");
      await Promise.race([new Promise((go) => setTimeout(go, 700)), Promise.all(ms_.map((m, i) => { const r = m.getBoundingClientRect(); return m.animate([{ transform: "none", opacity: 1 }, { transform: `translate(${to.left + to.width / 2 - r.left - r.width / 2}px, ${to.top + to.height / 2 - r.top - r.height / 2}px)`, opacity: .2 }], { ...run, delay: i * 22 }).finished; }))]).catch(() => {}); this.marks = null;   /* a phone that goes dark ends no movement */ this.line.sees = null;
    }
    async offer(always) { const x = await following(this.id); if (kit.here !== this) return; this.then = x ? { title: x.title, open: x.open } : always ? { title: "" } : null; this.footer(); }
    menu() {
      const j = this.job; return [j.can.notes && { text: "Comment", icon: "note", key: "C", run: () => this.comment() }, j.chat && { text: "Open the chat", icon: "messages", run: () => Co.go("messages/" + enc(j.chat)) }, !viewer() && { text: "Make another like it", icon: "plus", run: () => make(j.goal, { mode: j.mode }) }, { text: "Copy the link", icon: "clip", run: () => Co.act(async () => { await navigator.clipboard.writeText(location.href); Co.said("Copied"); }) }, ...(phone() && j.can.stop ? ["-", { text: "Stop", icon: "stop", bad: true, run: () => this.halt() }] : [])];
    }
    keys(e) {
      const k = e.key.toLowerCase(), j = this.job, el = doc.activeElement, card = el?.closest?.(".jb-st[data-key]");
      if (e.key === "Escape") { if (this.saying) { this.saying = null; this.paper.hold(false); this.footer(); return true; } if (this.step) { this.shut(); return true; } if (this.spot?.el) { this.paper.choose(null); return true; } return false; }
      if (e.shiftKey && card && (e.key === "ArrowUp" || e.key === "ArrowDown")) { this.plan.shift(card.dataset.key, e.key === "ArrowUp" ? -1 : 1); return true; }
      if (/^[1-4]$/.test(e.key) && this.asks.firstChild?.press) return this.asks.firstChild.press(Number(e.key) - 1); if (k === "j" || k === "k") return walk(k === "j" ? 1 : -1);
      /* The browser gives the keys that scroll to the page, and on a wide screen that one stands still. */
      const by = { PageDown: .9, PageUp: -.9, " ": e.shiftKey ? -.9 : .9, Home: -1e4, End: 1e4 }[e.key]; if (by && this.pane === this.main && [doc.body, $("page")].includes(el)) { this.main.scrollTop += by * this.main.clientHeight; return true; }
      if (k === "s" && j.can.start) { this.go(); return true; } if (k === "a") { const b = (this.asks.firstChild || this.odd.firstChild)?.querySelector(".choice, .btn"); b?.focus(); b?.scrollIntoView({ block: "center" }); return !!b; } if (k === "c" && j.can.notes) { this.comment(); return true; } return false;
    }
  }

  /* ---- the page. What stands on it lives on while its own address changes ---- */
  const jobOf = (id) => id.split("/")[0], stepOf = (id) => id.split("/").slice(1).join("/"), open_ = (page) => { const r = Co.route(); return r.page === "jobs" && page.fits(r); };
  /* The shell can ask for a page twice while it opens, and the older answer can come last. Only the newest that is still meant
     takes the place: else the one on screen would hear no bell, and the one that hears it would be seen by nobody. */
  let asked = 0;
  Co.page("jobs", { title: "Jobs", icon: "trail", up: (r) => stepOf(r.id) ? "jobs/" + enc(jobOf(r.id)) : "jobs",
    get update() { return kit.here?.parts[0].isConnected && kit.here.fits(Co.route()) ? (r, fresh) => kit.here.update(r, fresh) : undefined; },
    async render(el, r) { handed(r); const me = ++asked, mine = r.id ? new One(jobOf(r.id), stepOf(r.id)) : new All(r); await mine.load(true); if (me !== asked || !open_(mine)) return; kit.here?.end(); kit.here = mine; Co.add(el, [mine.parts]); mine.start(); },
    keys: (e) => kit.here?.keys(e) || false,
  });
  addEventListener("hashchange", () => { if (kit.here && Co.route().page !== "jobs") { kit.here.end(); kit.here = null; } });
  kit.Paper = Paper;   /* the page that checks shows the files of a job in the same way */
})();

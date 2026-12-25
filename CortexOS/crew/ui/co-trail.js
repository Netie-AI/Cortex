"use strict";
/* The trail: where a job is now, who has it, what came out. The server writes it from what really ran.
   Co.trail(id) gives an element for one job; Co.trail("room:" + chat) for the job of a chat, which hides itself
   when there is none. Both read again when the event stream rings, and stop when they leave the page. */
(() => {
  const { h, svg, btn, api } = Co;
  const enc = encodeURIComponent;
  const RUNS = ["working", "checking"], OPEN = [...RUNS, "waiting", "needs_you"];
  const STATE = { waiting: "Not started", working: "Working", checking: "Checking", done: "Done", failed: "Failed", needs_you: "Needs you", stopped: "Stopped", unknown: "Not known" };
  /* What a step is called while it runs, and what it makes. */
  const DOING = { figures: ["reading the figures", "the figures"], slides: ["making the slides", "the slides"], video: ["making the video", "the video"], email: ["writing the email draft", "the email draft"], workbook: ["making the workbook", "the workbook"], forecast: ["working out the forecast", "the forecast"], message: ["", "the message"], send: ["", "the email"], file: ["making the file", "the file"] };
  const SHORT = { figures: "Figures", message: "Message", slides: "Slides", video: "Video", email: "Email draft", send: "You send", workbook: "Workbook", forecast: "Forecast", file: "File" };
  const name = (w) => w === "person" || w === "you" ? "You" : String(w || "").replace(/^helper:/, "");
  const low = (s) => s.charAt(0).toLowerCase() + s.slice(1);
  const size = (n) => n >= 1e6 ? (n / 1e6).toFixed(1) + " MB" : n ? Math.max(1, Math.round(n / 1000)) + " KB" : "";
  const ms = (t) => { const d = t && Co.stamp(t); return d ? d.getTime() : 0; };
  function lasted(sec) { const s = Math.max(0, Math.round(sec)), m = Math.floor(s / 60); return s < 60 ? `${s} s` : m < 60 ? `${m} min ${s % 60} s` : `${Math.floor(m / 60)} h ${m % 60} min`; }

  /* ---- one bell for every strip on the page ---- */
  const strips = new Set(); let bell = null;
  function ring(id) { for (const s of strips) if (!id || s.room || s.id === id) s.soon(); }
  function listen() {
    if (strips.size && !bell) {
      bell = new EventSource("/crew/trail/events");
      bell.addEventListener("trail", (e) => { try { ring(JSON.parse(e.data).id); } catch { ring(); } });
      for (const n of ["resync", "open"]) bell.addEventListener(n, () => ring());
    } else if (!strips.size && bell) { bell.close(); bell = null; }
  }

  const DOTS = {
    done: [["circle", { class: "on", cx: 9, cy: 9, r: 8 }], ["path", { class: "cut", d: "M5.4 9.3l2.4 2.4 4.8-5" }]], failed: [["circle", { class: "on", cx: 9, cy: 9, r: 8 }], ["path", { class: "cut", d: "M6.3 6.3l5.4 5.4M11.7 6.3l-5.4 5.4" }]],
    working: [["circle", { class: "line", cx: 9, cy: 9, r: 7 }], ["circle", { class: "on", cx: 9, cy: 9, r: 3.4 }]], needs_you: [["circle", { class: "line", cx: 9, cy: 9, r: 7 }], ["path", { class: "line", d: "M9 5.2v4.6M9 12.6v.1" }]],
    unknown: [["circle", { class: "line", cx: 9, cy: 9, r: 7, "stroke-dasharray": "3 3" }]], stopped: [["circle", { class: "line", cx: 9, cy: 9, r: 7 }], ["path", { class: "on", d: "M6.4 6.4h5.2v5.2H6.4z" }]], waiting: [["circle", { class: "line", cx: 9, cy: 9, r: 7 }]],
  };
  const dot = (s) => svg("svg", { viewBox: "0 0 18 18", class: "trail__dot", role: "img", "aria-label": STATE[s] || s }, (DOTS[s === "checking" ? "working" : s] || DOTS.waiting).map(([t, p]) => svg(t, p)));

  /* ---- a file: picture, name, look, download ---- */
  function look(title, body) {
    const box = Look.sheet({ title, body, wide: true, actions: [btn("Close", () => box.close())] }); return box;
  }
  function film(f) { return look(f.name, h("div", { class: "looker" }, h("video", { src: f.url + "?show=1", poster: f.picture, controls: true, playsinline: true, preload: "metadata", "aria-label": f.name }))); }
  async function slides(f) {
    const { count } = await api(f.url.replace(/^\/crew/, "") + "/slides"); let at = 0;
    const img = h("img", { alt: "" }), say = h("span", { role: "status" }), box = h("div", { class: "looker__pic" }, img), wait = h("p", { class: "mute" }, "Drawing the slide"), err = h("p", { class: "mute", hidden: true }, "This picture could not be drawn. The slide maker may be off. The file itself is fine."); box.append(wait, err);
    const go = (to) => { at = Math.max(0, Math.min(count - 1, to)); img.hidden = true; wait.hidden = false; err.hidden = true; img.alt = `Slide ${at + 1} of ${f.name}`; img.src = `${f.picture}?n=${at}`; say.textContent = `${at + 1} of ${count}`; back.disabled = !at; next.disabled = at === count - 1; };
    img.addEventListener("load", () => { img.hidden = false; wait.hidden = true; });
    img.addEventListener("error", () => { wait.hidden = true; err.hidden = false; });
    const back = btn("Back", () => go(at - 1), { class: "btn--small" }), next = btn("Next", () => go(at + 1), { class: "btn--small" });
    const el = h("div", { class: "looker", onkeydown: (e) => { if (e.key === "ArrowRight") go(at + 1); if (e.key === "ArrowLeft") go(at - 1); } }, box, h("div", { class: "looker__nav" }, back, say, next));
    go(0); look(f.name, el); next.focus();
  }
  const WHAT = { pptx: "Slides", mp4: "Video", eml: "Email draft", xlsx: "Workbook" };
  function fileCard(f) {
    const see = f.kind === "mp4" ? () => film(f) : f.kind === "pptx" && f.picture ? () => Co.act(() => slides(f)) : null, kind = WHAT[f.kind] || (f.kind || "file").toUpperCase().slice(0, 4);
    const pic = f.picture ? h("img", { src: f.picture, alt: "", loading: "lazy" }) : h("b", {}, kind === "Email draft" ? "Email" : kind);
    pic.addEventListener?.("load", () => { if (pic.naturalHeight > pic.naturalWidth) pic.parentNode?.classList.add("is-tall"); });
    if (f.picture) pic.addEventListener("error", () => pic.replaceWith(h("b", {}, kind)), { once: true });
    return h("div", { class: "filecard" }, h(see ? "button" : "span", { type: see ? "button" : null, class: "filecard__pic", onclick: see, "aria-label": see ? `Look at ${f.name}` : null }, pic, f.kind === "mp4" && h("i", { class: "filecard__play", "aria-hidden": "true" })),
      h("span", { class: "filecard__name", title: f.name }, f.name),
      h("span", { class: "filecard__do" }, see && h("button", { type: "button", onclick: see }, f.kind === "mp4" ? "Play" : "Look"), f.url && h("a", { href: f.url, download: f.name }, "Download"), size(f.size)));
  }
  const files = (steps) => steps.flatMap((s) => s.came.filter((c) => c.kind === "file").map((c) => c.file));

  /* ---- the words at the top ---- */
  function headline(t) {
    const now = t.steps.find((s) => RUNS.includes(s.state)), stuck = (s) => t.steps.find((x) => x.state === s), of = (s) => (DOING[s?.key] || ["", low(s?.title || "it")])[1];
    if (t.kind === "team") return t.state === "needs_you" ? `${name(t.now?.who)} waits for your answer` : t.now ? `${name(t.now.who)}: ${low(t.now.title || "working")}` : t.state === "done" ? "The team is done" : "The team stopped before the end";
    if (now) { const p = now.progress; return now.state === "checking" ? `${name(now.who)} is checking ${of(now)}` : `${name(now.who)} is ${(DOING[now.key] || ["working"])[0]}${p ? `, ${Math.floor(100 * p.done / p.whole)}%` : ""}`; }
    if (t.state === "needs_you") return t.ask ? "Your turn: choose the message" : t.draft ? "Your turn: read the email and send it" : "Your turn";
    if (t.state === "failed") return `${Co.sentence(of(stuck("failed")))} did not work out`;
    if (t.state === "unknown") return `Not known what became of ${of(stuck("unknown"))}`;
    if (t.state === "stopped") return "Stopped. What is done is kept";
    if (t.state === "done") return t.steps.length === 1 || t.kind !== "campaign" ? "Done" : "Done and sent";
    return "Starts in a moment";
  }

  class Strip {
    constructor(what, open) {
      this.room = what.startsWith("room:") ? what.slice(5) : ""; this.id = this.room ? "" : what; this.open = Boolean(open); this.alone = Boolean(open);
      this.say = h("p", { class: "trail__say", role: "status" }); this.time = h("span", { class: "trail__time" });
      this.stopBtn = btn("Stop", () => this.press("stop", {}, "Stopped. What is done is kept."), { class: "btn--small", hidden: true });
      this.more = h("button", { type: "button", class: "icon", "aria-label": "Show each step", "aria-expanded": "false", onclick: () => { this.open = !this.open; this.draw(); } }, svg("svg", { viewBox: "0 0 24 24", class: "ico trail__turn", "aria-hidden": "true" }, svg("path", { d: "M6 9.5l6 6 6-6" })));
      this.line = h("ol", { class: "trail__line", "aria-label": "Steps" }); this.askBox = h("div"); this.body = h("div");
      this.el = h("section", { class: "trail", "aria-label": "Where the job is", hidden: Boolean(this.room) }, h("div", { class: "trail__top" }, this.say, this.time, this.stopBtn, this.more), this.line, this.rest = h("div", { class: "trail__rest" }, this.askBox, this.body));
      this.el.trail = this; strips.add(this); listen(); this.load(); this.beat = setInterval(() => this.tick(), 1000); this.beats = 0;
    }
    end() { strips.delete(this); clearInterval(this.beat); clearTimeout(this.wait); this.over = true; listen(); }
    soon() { if (this.over || this.wait) return; this.wait = setTimeout(() => { this.wait = 0; this.load(); }, 180); }
    async load() {
      if (this.busy) { this.again = true; return; }
      this.busy = true;
      try { this.put(this.room ? (await api("/trail/room/" + enc(this.room))).trail : await api("/trail/" + enc(this.id))); }
      catch (e) { if (e.status === 404 && !this.room) { this.end(); this.el.replaceChildren(h("p", { class: "mute" }, "There is no job with this address any more.")); } }
      finally { this.busy = false; if (this.again) { this.again = false; this.soon(); } }
    }
    tick() {
      if (this.el.isConnected) this.seen = true; else if (this.seen || ++this.idle > 60) return this.end();
      if (document.hidden || !this.t) return;
      this.beats++;
      const live = OPEN.includes(this.t.state) && this.t.state !== "needs_you";
      if (live) this.clock();
      if (this.beats % (live ? 5 : 30) === 0) this.soon();   /* in case the bell broke */
    }
    idle = 0;
    put(t) {
      if (this.over) return;
      if (!t) { this.t = null; this.el.hidden = true; return; }
      const other = this.t && this.t.id !== t.id, turned = this.t && this.t.state !== t.state;
      if (other) { this.open = this.alone; this.asked = ""; }
      if ((!this.t || turned || other) && ["failed", "unknown"].includes(t.state)) this.open = true;
      this.t = t; this.skew = ms(t.read_at) - Date.now(); this.el.hidden = false; this.draw();
    }
    async press(what, json, done) {
      try { this.put(await api(`/trail/${enc(this.t.id)}/${what}`, { json })); if (done) Co.said(done); return true; }
      catch (e) { if (this.err?.isConnected) this.err.textContent = e.message; else Co.said(e.message); if (e.status === 409) this.soon(); return false; }
    }
    clock() {
      const now = this.t.steps.find((s) => RUNS.includes(s.state)), at = Co.stamp(this.t.changed_at);
      this.time.textContent = now && ms(now.started_at) ? lasted((Date.now() + this.skew - ms(now.started_at)) / 1000) : this.t.state === "waiting" ? "" : at ? `${Co.iso(at) === Co.iso() ? "" : Co.niceDay(Co.iso(at)) + ", "}${Co.clock(at)}` : "";
      this.time.title = now ? "How long this step has run" : "Last change";
    }

    draw() {
      const t = this.t, many = t.steps.length > 1, had = this.body.contains(document.activeElement) ? document.activeElement.dataset.k : "";
      this.say.replaceChildren(headline(t), this.alone ? "" : h("small", { title: t.title }, t.title)); this.clock();
      this.el.dataset.state = t.state; this.el.dataset.kind = t.kind; this.el.classList.toggle("is-open", this.open);
      this.stopBtn.hidden = !t.can_stop; this.more.hidden = this.alone; this.more.setAttribute("aria-expanded", String(this.open)); this.more.setAttribute("aria-label", this.open ? "Hide the steps" : "Show each step");
      this.line.hidden = !many;
      this.line.replaceChildren(...t.steps.map((s) => h("li", { "data-s": s.state, title: `${s.title}: ${STATE[s.state]}` }, h("b", { class: "trail__bar", style: s.progress ? `--at:${(100 * s.progress.done / s.progress.whole).toFixed(1)}%` : null }, h("i")), h("span", {}, SHORT[s.key] || s.title), h("span", { class: "sr" }, STATE[s.state]))));
      this.drawAsk();
      if (this.open && this.room) { this.rest.tabIndex = 0; this.rest.setAttribute("role", "region"); this.rest.setAttribute("aria-label", "Each step"); } else for (const a of ["tabindex", "role", "aria-label"]) this.rest.removeAttribute(a);
      const over = !this.open && this.room && t.kind === "team" && !OPEN.includes(t.state);   /* its files are in the chat below, and the way to the team is above */
      const out = over ? [] : this.open ? [h("ol", { class: "trail__steps" }, t.steps.map((s) => this.step(s)))] : [this.outcome(t)];
      this.body.replaceChildren(...out.filter(Boolean), over ? "" : this.actions(t));
      if (had) this.body.querySelector(`[data-k="${CSS.escape(had)}"]`)?.focus();
    }
    /* Closed: only what came out, without the sheets that went into it. */
    outcome(t) { const got = files(t.steps).filter((f) => f.kind !== "eml" || t.kind !== "campaign"); return got.length > 0 && h("div", { class: "trail__files" }, got.slice(-3).map(fileCard)); }
    actions(t) {
      const kids = [];
      if (t.team) kids.push(Co.link("Open the team room", t.team, "btn btn--small"));
      if (t.draft && t.state === "needs_you") {
        const f = files(t.steps).find((x) => x.id === t.draft.id);
        kids.push(t.draft.link ? Co.link("Read it and send it", t.draft.link, "btn btn--main") : f && h("a", { class: "btn btn--main", href: f.url, download: f.name }, "Open the draft in your mail program"));
        if (!t.draft.link) kids.push(btn("I have sent it", () => this.press("sent", {}), { "data-k": "sent" }));
      }
      return h("div", { class: "trail__do", hidden: !kids.length }, kids);
    }
    step(s) {
      const facts = s.came.filter((c) => c.kind === "fact"), got = s.came.filter((c) => c.kind === "file"), bad = s.state === "failed", redo = this.t.again.includes(s.key);
      const by = s.state === "waiting" ? "" : s.key === "message" || s.key === "send" ? (s.state === "done" ? name(s.who) : "") : [name(s.who), s.engine_name].filter(Boolean).join(", with ");
      const reach = ["DMS", "deck-engine"].includes(s.engine) && RUNS.includes(s.state) ? (s.reached_at ? " It has answered." : " No answer yet.") : "";
      return h("li", { class: "trail__step", "data-s": s.state }, dot(s.state),
        h("div", {}, h("h4", {}, s.title), by && by !== s.title && h("p", {}, s.key === "message" ? `${by} said yes to:` : by + "." + reach), s.note && s.state !== "done" && s.state !== "waiting" && h("p", { class: bad ? "is-bad" : s.state === "unknown" || s.state === "needs_you" ? "is-ask" : null }, Co.linked(s.note)), facts.map((f) => h("p", {}, Co.linked(f.text)))),
        h("div", { class: "trail__side" }, h("span", {}, s.state === "done" ? (s.seconds >= 1 && s.engine !== "you" ? lasted(s.seconds) : Co.clock(Co.stamp(s.ended_at))) : s.progress ? `${Math.floor(100 * s.progress.done / s.progress.whole)}%` : STATE[s.state]),
          redo && btn(s.state === "done" ? "Make it again" : "Try again", () => this.press("again", { step: s.key }), { class: "btn--small" + (s.state === "done" ? " btn--quiet" : ""), "data-k": "again-" + s.key })),
        got.length > 0 && h("div", { class: "trail__came trail__files" }, got.map((c) => fileCard(c.file))));
    }
    /* Drawn once for each question, so words that are being typed stay. */
    drawAsk() {
      const ask = this.t.ask, key = ask ? this.t.id + ask.options.map((o) => o.label).join("|") : "";
      if (key === this.asked) return;
      this.asked = key; this.askBox.replaceChildren(); if (!ask) return;
      const lock = (on) => box.querySelectorAll("button, input").forEach((b) => { b.disabled = on; });
      const send = async (json) => { lock(true); this.err.textContent = ""; if (!await this.press("answer", json)) lock(false); };
      const own = h("input", { type: "text", maxlength: 140, "aria-label": "Your own message", placeholder: "Your own words" }); this.err = h("p", { class: "trail__err", role: "alert" });
      const box = h("section", { class: "trail__ask", "aria-label": "A question for you" }, h("h4", {}, ask.question), h("p", {}, ask.about),
        ask.options.map((o) => h("button", { type: "button", class: "trail__pick", onclick: () => send({ claim: o.id }) }, h("b", {}, o.label), h("small", {}, o.hint))),
        h("form", { class: "trail__own", onsubmit: (e) => { e.preventDefault(); if (own.value.trim()) send({ words: own.value.trim() }); } }, own, h("button", { type: "submit", class: "btn" }, "Use my words")), h("p", { class: "mute" }, ask.other), this.err);
      this.askBox.append(box);
    }
  }
  Co.trail = (id, { open = false } = {}) => new Strip(String(id), open).el;
  Co.trailRing = () => ring();   /* for a chat that hears its own stream: a team's job has no trail event */
  Co.fileCard = fileCard;

  /* ---- the page: every job, newest first ---- */
  const SHAPES = [["16:9", "Wide, for email and screens"], ["9:16", "Tall, for phones"], ["1:1", "Square"]];
  async function newCampaign() {
    let who = []; try { who = await Co.accounts(); } catch { /* an email without a customer is fine */ }
    return Co.form({ title: "New campaign", ok: "Start", intro: "Netie reads your figures and offers you true messages. You choose one. Then it makes the slides, a short video and an email draft with both attached. You send it.",
      fields: [{ name: "offer", label: "What you offer", hint: "In your own words. It is shown as you write it. You can leave it empty.", max: 90 }, { name: "account_id", label: "Who the email is for", options: [["", "Nobody yet"], ...who.map((a) => [a.id, a.name])] }, { name: "shape", label: "Shape of the video", options: SHAPES }],
      submit: async (f, now) => { const t = await api("/trail/campaign", { json: now }); setTimeout(() => Co.go("trail/" + enc(t.id))); } });
  }
  async function newVideo() {
    const decks = Co.rows(await api("/outputs/files")).filter((f) => f.kind === "pptx" && f.picture);
    if (!decks.length) { Co.said("There are no slides yet. Make slides first, on the Numbers page or by asking Netie."); return; }
    return Co.form({ title: "New video", ok: "Make the video", intro: "It takes a minute or two. There is no sound unless you add your own.",
      fields: [{ name: "file_id", label: "From which slides", options: decks.slice(0, 50).map((d) => [d.id, d.name.replace(/\.pptx$/, "")]) }, { name: "shape", label: "Shape", options: SHAPES }],
      submit: async (f, now) => { const t = await api("/trail/video", { json: now }); setTimeout(() => Co.go("trail/" + enc(t.id))); } });
  }
  /* ---- one line for each job: what it was for, what came out, when ---- */
  const MADE = { deck: "slides", workbook: "a workbook", video: "a video", email: "an email draft", forecast: "a forecast", campaign: "slides, a video and an email draft", team: "a job for the team" };
  /* "Business review 2026-12-18.pptx" is "Business review, 18 Dec": the kind of file stands beside it. */
  const titled = (t) => String(t.title || "").replace(/\.(pptx|xlsx|docx|mp4|eml|csv|pdf)$/i, "").replace(/[ ,]*\b(\d{4}-\d\d-\d\d)\b/, (m, d) => `, ${Co.niceDay(d)}`).replace(/^, /, "");
  function purpose(t) {
    const from = t.steps.some((s) => s.key === "figures") ? " from your figures" : "", what = MADE[t.kind] || "a file";
    return t.kind === "campaign" ? `Campaign: ${what}` : name(t.who) === "You" ? `You asked for ${what}${from}` : `${name(t.who) || "Netie"} prepared ${what}${from}`;
  }
  /* The same job done again and again is one line, with the earlier ones behind a button. */
  function alike(list) {
    const seen = new Map();
    for (const t of list) { const k = t.state === "done" ? [t.kind, name(t.who), titled(t)].join("|") : t.id; if (seen.has(k)) seen.get(k).push(t); else seen.set(k, [t]); }
    return [...seen.values()].map((l) => l.sort((a, b) => files(b.steps).length - files(a.steps).length || ms(b.changed_at) - ms(a.changed_at)));
  }
  function result(t) {
    const f = files(t.steps).filter((x) => x.kind !== "eml" || t.kind !== "campaign"), said = t.steps.flatMap((s) => s.came).filter((c) => c.kind === "fact").map((c) => /^(\d+ slides?)\b/.exec(c.text)?.[1]).find(Boolean);
    if (t.state !== "done") return [h("span", { class: t.state === "failed" ? "is-bad" : "is-ask" }, headline(t))];
    if (!f.length) return [h("span", { class: "mute" }, "The file was deleted or replaced since")];
    const last = f[f.length - 1], see = last.kind === "mp4" ? () => film(last) : last.kind === "pptx" && last.picture ? () => Co.act(() => slides(last)) : null;
    return [h("span", { class: "jobs__kind" }, WHAT[last.kind] || String(last.kind).toUpperCase()), said && h("span", { class: "mute" }, said), f.length > 1 && h("span", { class: "mute" }, `and ${Co.some(f.length - 1, "more file")}`),
      see && h("button", { type: "button", class: "plain", onclick: see, "aria-label": `Look at ${last.name}` }, "Look"), h("a", { href: last.url, download: last.name, "aria-label": `Download ${last.name}` }, "Download")];
  }
  const day = (t) => { const d = Co.stamp(t.changed_at); return d ? `${Co.iso(d) === Co.iso() ? "Today" : Co.niceDay(Co.iso(d))} ${Co.clock(d)}` : ""; };
  function jobRow(list) {
    const [t, ...more] = list, rest = more.length > 0 && h("ul", { class: "jobs__more", role: "list", hidden: true }, more.map((x) => h("li", {}, h("a", { href: "#/trail/" + enc(x.id) }, day(x)), h("div", { class: "jobs__out" }, result(x)))));
    const turn = more.length > 0 && h("button", { type: "button", class: "plain", "aria-expanded": "false", onclick: () => { rest.hidden = !rest.hidden; turn.setAttribute("aria-expanded", String(!rest.hidden)); } }, `${more.length} earlier`);
    return h("li", { "data-k": t.id }, h("div", { class: "jobs__row", "data-s": t.state }, dot(t.state), h("div", { class: "jobs__what" }, h("a", { href: "#/trail/" + enc(t.id) }, titled(t)), h("p", {}, purpose(t))), h("div", { class: "jobs__out" }, result(t)), h("div", { class: "jobs__when" }, h("time", {}, day(t)), turn)), rest);
  }
  Co.page("trail", { title: "Campaigns", icon: "activity", async render(el, r) {
    if (r.id) { const t = await api("/trail/" + enc(r.id)); Co.add(el, [Co.head(titled(t), purpose(t), Co.link("All jobs", "#/trail", "btn")), Co.trail(r.id, { open: true })]); return; }
    const all = Co.rows(await api("/trail" + Co.qs({ limit: 200 }))), now = all.filter((t) => OPEN.includes(t.state)), old = all.filter((t) => !OPEN.includes(t.state));
    Co.add(el, [Co.head("Campaigns", "", btn("New video", () => Co.act(newVideo)), btn("New campaign", () => Co.act(newCampaign), { class: "btn--main" }))]);
    if (!all.length) { Co.add(el, [Co.empty("No jobs yet", "Start a campaign, or ask Netie for slides, a workbook or a video. Each step shows here while it runs.")]); return; }
    if (now.length) Co.add(el, [Co.section("Now", "", h("ul", { class: "trails", role: "list" }, now.map((t) => h("li", {}, Co.trail(t.id)))))]);
    if (old.length) Co.add(el, [Co.section("Before", all.length === 200 ? "The newest 200 are shown." : "", h("ul", { class: "plainlist jobs", role: "list" }, alike(old).map(jobRow)))]);
  } });
})();

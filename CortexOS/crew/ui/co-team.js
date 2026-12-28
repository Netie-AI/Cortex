"use strict";
/* The team room: one job, everyone on it, on one time line. The server sends plain words only;
   the event stream is used as a bell ("something changed"), never as something to show. */
(() => {
  const { h, svg, btn, api } = Co;
  const $ = (id) => document.getElementById(id);
  const SAID = { brief: ["gave", "a job"], tell: ["told"], ask: ["asked"], reply: ["answered"], report: ["reported to"], broadcast: ["told"], answer: ["answered"], stopped: ["stopped"], you: ["told"] };
  const ms = (t) => { const d = Co.stamp(t); return d ? d.getTime() : 0; };
  const clock = (t) => Co.clock(Co.stamp(t));
  function lasted(n) { const s = Math.max(0, Math.round(n / 1000)), m = Math.floor(s / 60); return s < 60 ? `${s} s` : m < 60 ? `${m} min${s % 60 ? ` ${s % 60} s` : ""}` : `${Math.floor(m / 60)} h ${m % 60} min`; }
  /* A finished time in words. What was over at once needs no figure and no time line. */
  const SHORT = 60000, took = (n) => n < SHORT ? "less than a minute" : lasted(n);
  const text = (el, v) => { if (el.textContent !== v) el.textContent = v; };
  const plain = (t) => t.replace(/\*\*([^*\n]+)\*\*/g, "$1").replace(/^#{1,6} /gm, "").replace(/`([^`\n]+)`/g, "$1").replace(/^[-*] /gm, "\u2022 ");
  const active = (p) => ["working", "waiting", "needs_you", "paused"].includes(p.state);
  const wide = matchMedia("(min-width: 1081px)"), choice = {};
  let room = null;
  /* Everybody has the same face here as in Messages. */
  const DOES = { working: "working", waiting: "working", needs_you: "waiting", paused: "waiting", done: "done" };
  const face = (p, i, space) => Look.who(i ? p : S.bots.find((b) => b.id === space) || { id: space }, { size: 34, state: DOES[p.state] || "still", look: "down" });

  class Room {
    constructor(space, job, first) {
      Object.assign(this, { space, wanted: job, rows: new Map(), lines: new Map(), asks: new Map(), view: null, fresh: 0, pinned: true, top: 0, seenOnce: false, skew: 0, at: "/team/" + encodeURIComponent(space) });
      this.title = h("p", { class: "team__job" }); this.sum = h("p", { class: "team__sum", role: "status" });
      this.stop = btn("Stop the job", () => this.stopJob(), { class: "btn--bad" });
      this.add = btn("New helper", () => this.newHelper(), { class: "btn--main" });
      this.jobs = h("select", { "aria-label": "Which job", "data-k": "team-job", onchange: (e) => Co.go(`team/${encodeURIComponent(space)}${e.target.selectedIndex ? "?job=" + encodeURIComponent(e.target.value) : ""}`) });
      this.askBox = h("section", { class: "team__asks", "aria-label": "Waiting for your answer" });
      this.lanes = h("ol", { class: "lanes__list" }); this.wires = svg("svg", { class: "wires", "aria-hidden": "true" });
      this.from = h("span"); this.to = h("span"); this.none = h("div", { class: "team__none" });
      this.log = h("ol", { class: "talk__log", role: "log", tabindex: "0", "aria-label": "What was said", onscroll: () => this.scrolled() });
      this.more = btn("Newest", () => this.follow(), { class: "talk__more", hidden: true });
      this.who = h("select", { "aria-label": "Send to", "data-k": "team-to", onchange: () => { choice[space] = this.who.value; this.hint(); } });
      this.say = h("textarea", { rows: 1, "aria-label": "Message", "data-k": "team-say", ...Co.keeps("team/" + space), maxlength: 4000, oninput: () => this.grow(), onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !matchMedia("(pointer: coarse)").matches) { e.preventDefault(); this.form.requestSubmit(); } } });
      if (this.say.value) requestAnimationFrame(() => this.grow());
      this.send = h("button", { type: "submit", class: "btn btn--main" }, "Send");
      this.form = h("form", { class: "talk__write", onsubmit: (e) => { e.preventDefault(); this.post(); } }, h("label", { class: "talk__to" }, h("span", {}, "To"), this.who), h("div", { class: "talk__row" }, this.say, this.send));
      this.past = h("p", { class: "talk__past" }, "This is an earlier job. ", Co.link("Go to the newest", "#/team/" + encodeURIComponent(space)));
      this.tabs = ["team", "talk"].map((k) => h("button", { type: "button", onclick: () => this.tab(k) }, k === "team" ? "Who does what" : "Talk"));
      this.main = h("div", { class: "team__main", "data-tab": "team" },
        h("section", { class: "lanes", "aria-label": "Who does what" }, h("div", { class: "lanes__in" }, this.lanes, this.wires, h("div", { class: "lanes__time", "aria-hidden": "true" }, this.from, this.to)), this.none),
        h("section", { class: "talk", "aria-label": "Talk" }, h("h2", {}, "Talk"), h("div", { class: "talk__wrap" }, this.log, this.more), this.form, this.past));
      this.el = h("div", { class: "team" },
        h("header", { class: "team__top" }, h("div", { class: "team__name" }, this.head = h("h1"), this.title, this.sum), h("div", { class: "acts" }, this.jobs, this.stop, this.add)),
        this.askBox, h("div", { class: "team__tabs", role: "group", "aria-label": "Show" }, this.tabs), this.main);
      this.tab("team"); this.show(first);
    }

    /* ---- live ---- */
    start() {
      this.bell = Co.stream(`/crew/spaces/${encodeURIComponent(this.space)}/events`);
      for (const name of ["message", "agent", "confirm", "run", "resync", "open"]) this.bell.addEventListener(name, () => this.soon());
      this.beat = setInterval(() => this.tick(), 1000);
      this.size = new ResizeObserver(() => this.draw()); this.size.observe(this.lanes);
      this.fit = new ResizeObserver(() => { if (this.pinned) this.follow(); }); this.fit.observe(this.log);
      this.onWide = () => this.draw(); wide.addEventListener("change", this.onWide);
    }
    end() { this.over = true; this.bell?.close(); clearInterval(this.beat); clearTimeout(this.wait); this.size?.disconnect(); this.fit?.disconnect(); wide.removeEventListener("change", this.onWide); }
    soon() { if (this.over || this.wait) return; this.wait = setTimeout(() => { this.wait = 0; this.load(); }, 300); }
    async load() {
      if (this.busy) { this.again = true; return; }
      this.busy = true;
      try { this.show(await api(this.at + Co.qs({ job: this.wanted }))); } catch (e) { if (e.status === 404 && !this.over) { this.end(); Co.refresh(); } }
      finally { this.busy = false; if (this.again) { this.again = false; this.soon(); } }
    }
    tick() {
      if (this.el.isConnected) this.seenOnce = true; else if (this.seenOnce) return this.end();
      if (document.hidden) return;
      this.beats = (this.beats || 0) + 1;
      if (this.view?.job?.live) { this.words(); this.draw(); }
      if (this.beats % (this.view?.job?.live ? 8 : 30) === 0) this.soon();   /* in case the bell broke */
    }
    now() { return Date.now() + this.skew; }

    /* ---- drawing ---- */
    show(v) {
      if (this.over) return;
      const other = this.view && this.view.job?.id !== v.job?.id;
      if (other) { this.rows.clear(); this.lines.clear(); this.lanes.replaceChildren(); this.log.replaceChildren(); this.fresh = 0; }
      this.view = v; this.skew = ms(v.read_at) - Date.now();
      document.title = v.name + " team - Netie"; text(this.head, v.name + " team");
      text(this.title, v.job ? v.job.title : "No job yet"); this.title.title = v.job?.title || "";
      const pastJob = Boolean(this.wanted && v.jobs[0] && v.jobs[0].id !== v.job?.id);
      this.stop.hidden = !v.job?.live; this.add.hidden = pastJob; this.form.hidden = pastJob; this.past.hidden = !pastJob;
      this.jobs.hidden = v.jobs.length < 2;
      if (this.jobs.dataset.n !== v.jobs.map((j) => j.id).join()) { this.jobs.dataset.n = v.jobs.map((j) => j.id).join(); this.jobs.replaceChildren(...v.jobs.map((j, i) => h("option", { value: j.id }, (i ? `${Co.niceDay(j.at)} ${clock(j.at)}: ` : "Newest: ") + (j.title.length > 34 ? j.title.slice(0, 32) + "..." : j.title)))); }
      if (v.job) this.jobs.value = v.job.id;
      this.people = [v.lead, ...v.helpers].filter(Boolean);
      this.drawAsks(); this.people.forEach((p, i) => this.row(p, i)); this.drawTalk(other); this.drawTo(); this.words(); this.draw();
      const alone = !v.helpers.length; this.none.hidden = !alone; this.lanes.parentNode.hidden = !v.job;
      if (alone) this.none.replaceChildren(h("h2", {}, `Only ${v.name} so far`), h("p", { class: "mute" }, "It brings in helpers when a job has parts that can be done at the same time. You can also add one yourself."));
    }
    words() {
      const v = this.view, j = v.job; if (!j) { text(this.sum, "Give a helper something to do, or write to " + v.name + "."); return; }
      const on = v.helpers.filter(active).length, spent = (j.live ? this.now() : ms(j.ended_at)) - ms(j.started_at);
      const lead = { working: !on ? "Working" : on === v.helpers.length ? `${Co.some(on, "helper")} working` : `${on} of ${v.helpers.length} helpers working`, needs_you: "Waiting for your answer", paused: "Paused until you answer", done: "Finished", stopped: "Stopped before the end", failed: "The job broke off" }[j.state] || "";
      text(this.sum, j.live ? `${lead}, ${lasted(spent)} so far.` : `${lead}, ${Co.niceDay(j.ended_at)} ${clock(j.ended_at)}. It took ${took(spent)}.`); this.sum.dataset.state = j.state;
    }
    drawAsks() {
      const ids = new Set(this.view.asks.map((a) => a.id)); for (const [id, el] of this.asks) if (!ids.has(id)) { el.remove(); this.asks.delete(id); }
      for (const a of this.view.asks) {
        if (this.asks.has(a.id)) continue;
        const go = (body) => async (e) => { const all = el.querySelectorAll("button"); all.forEach((b) => { b.disabled = true; }); try { await api("/confirms/" + encodeURIComponent(a.id), { json: body }); await this.load(); } catch (x) { all.forEach((b) => { b.disabled = false; }); Co.said(x.message); } };
        const many = a.lines.length > 1 && a.kind !== "budget";
        const el = h("article", { class: "ask" }, h("h2", {}, a.title), many ? h("ol", {}, a.lines.map((l) => h("li", {}, l))) : a.lines.map((l) => h("p", {}, l)),
          h("div", { class: "ask__do" }, btn(a.yes, go({ approved: true }), { class: "btn--main" }), btn(a.no, go({ approved: false })), a.own_hands && btn("I will do it myself", go({ approved: false, takeover: true }))));
        this.asks.set(a.id, el); this.askBox.append(el);
      }
    }
    row(p, i) {
      let r = this.rows.get(p.id);
      if (!r) {
        r = { now: h("span", { class: "lane__now" }), files: h("div", { class: "lane__files" }), bar: h("div", { class: "lane__bar" }), cap: h("span", { class: "lane__cap" }), brief: h("p", { class: "lane__brief" }), steps: h("ol", { class: "lane__steps" }), face: face(p, i, this.space) };
        r.stop = btn("Stop", (e) => Co.act(async () => { e.target.disabled = true; try { await api(`${this.at}/${encodeURIComponent(p.id)}/stop`, { json: {} }); await this.load(); Co.said(`${p.name} was stopped`); } finally { e.target.disabled = false; } }), { class: "btn--small btn--bad", "aria-label": "Stop " + p.name });
        r.tell = btn("Message", () => this.pick(p.id), { class: "btn--small", "aria-label": "Message " + p.name });
        r.open = btn("Details", () => { const now = r.more.hidden; r.more.hidden = !now; r.open.setAttribute("aria-expanded", String(now)); this.draw(); }, { class: "btn--small", "aria-expanded": "false", "aria-label": "Details of " + p.name });
        r.more = h("div", { class: "lane__more", hidden: true }, r.brief, r.steps);
        r.el = h("li", { class: "lane1" + (i ? "" : " lane1--lead") }, h("div", { class: "lane__who" }, r.face, h("div", { class: "lane__say" }, h("b", {}, p.name, !i && h("small", {}, " leads")), h("p", {}, r.now, " ", r.cap), r.files, h("div", { class: "lane__do" }, r.tell, i ? r.stop : null, r.open))), h("div", { class: "lane__track" }, r.bar), r.more);
        this.rows.set(p.id, r); this.lanes.append(r.el);
      }
      r.p = p; r.el.dataset.state = p.state; text(r.now, p.now); r.face.set(DOES[p.state] || "still"); r.stop.hidden = !active(p) || !this.view.job?.live; r.tell.hidden = this.form.hidden;
      text(r.brief, p.brief); r.brief.hidden = !p.brief; r.open.hidden = !p.brief && !p.steps.length;
      const n = p.files.map((f) => f.path || f.url).join("\n");
      if (r.files.dataset.n !== n) { r.files.dataset.n = n; r.files.replaceChildren(...p.files.map((f) => this.file(f))); }
      const s = p.steps_total + "/" + p.steps.length;
      if (r.steps.dataset.n !== s) { r.steps.dataset.n = s; r.steps.replaceChildren(...p.steps.map((x) => h("li", { class: x.bad ? "bad" : null }, h("time", {}, clock(x.at)), h("span", {}, x.bad ? x.text + ": did not work" : x.text)))); }
    }
    file(f) {
      const kind = (/\.([a-z0-9]{1,5})$/i.exec(f.name) || [0, "file"])[1], inside = [h("i", {}, kind), h("span", {}, f.name)];
      return f.path ? h("button", { type: "button", class: "file", title: "Open " + f.name, onclick: () => Co.act(() => showFile(f.path, this.space)) }, inside) : h("a", { class: "file", href: f.url, download: true, title: "Download " + f.name }, inside);
    }

    /* The time line: bars for work, a thread for each message, all on one scale. */
    span() { const j = this.view.job, a = ms(j.started_at), b = j.live ? this.now() : ms(j.ended_at); return [a, Math.max(b, a + 10000)]; }
    draw() {
      const j = this.view?.job; if (!j || !this.lanes.isConnected) return;
      this.lanes.parentNode.classList.toggle("is-short", !j.live && ms(j.ended_at) - ms(j.started_at) < SHORT);
      const [a, b] = this.span(), end = j.live ? this.now() : b, pct = (t) => Math.min(100, Math.max(0, (t - a) / (b - a) * 100));
      text(this.from, clock(j.started_at)); text(this.to, j.live ? "Now" : clock(j.ended_at));
      for (const r of this.rows.values()) {
        const p = r.p, bars = p.work.map((w) => [pct(ms(w.from)), pct(w.to ? ms(w.to) : b)]);
        while (r.bar.children.length > bars.length) r.bar.lastChild.remove(); while (r.bar.children.length < bars.length) r.bar.append(h("i"));
        bars.forEach(([x, y], k) => { r.bar.children[k].style.left = x + "%"; r.bar.children[k].style.width = `max(6px, ${y - x}%)`; });
        const worked = p.work.reduce((n, w) => n + Math.max(0, (w.to ? ms(w.to) : end) - ms(w.from)), 0);
        text(r.cap, p.work.length && worked >= SHORT ? `Worked ${lasted(worked)}.` : "");
      }
      this.drawWires(pct);
    }
    drawWires(pct) {
      const box = this.lanes.parentNode, W = box.clientWidth, H = this.lanes.offsetHeight, out = []; this.wires.setAttribute("width", W); this.wires.setAttribute("height", H);
      if (wide.matches && W && !box.classList.contains("is-short")) {
        const at = (id) => { const r = this.rows.get(id); if (!r) return null; const t = r.bar.getBoundingClientRect(), o = box.getBoundingClientRect(); return { x: t.left - o.left, w: t.width, y: t.top - o.top + t.height / 2 }; };
        const used = new Map();
        for (const t of this.view.talk) {
          const from = t.kind === "answer" || t.kind === "note" ? null : at(t.from_id), to = at(t.to_id); if (!from || !to || from.y === to.y) continue;
          let x = from.x + pct(ms(t.at)) / 100 * from.w; const n = used.get(Math.round(x / 7)) || 0; used.set(Math.round(x / 7), n + 1); x = Math.min(from.x + from.w - 4, Math.max(from.x + 4, x + n * 7));
          const g = svg("g", { class: "wire" + (this.hot === t.seq ? " is-hot" : ""), "data-seq": t.seq }, svg("path", { class: "wire__hit", d: `M${x} ${from.y}V${to.y}` }), svg("path", { d: `M${x} ${from.y}V${to.y}` }), svg("circle", { cx: x, cy: to.y, r: 4 }));
          g.addEventListener("click", () => this.jump(t.seq)); out.push(g);
        }
      }
      this.wires.replaceChildren(...out);
    }
    heat(seq) { if (this.hot === seq) return; this.hot = seq; this.wires.querySelectorAll(".wire").forEach((w) => w.classList.toggle("is-hot", Number(w.dataset.seq) === seq)); }
    jump(seq) { const el = this.lines.get(seq); if (!el) return; this.heat(seq); this.log.querySelector(".is-hot")?.classList.remove("is-hot"); el.classList.add("is-hot"); this.pinned = false; this.log.scrollTop = el.offsetTop - this.log.clientHeight / 3; }

    /* ---- talk: only new lines are added, so reading back never jumps. "pinned" is true until the
       person scrolls up themselves; a taller page or a new line does not change it ---- */
    get near() { const l = this.log; return l.scrollHeight - l.scrollTop - l.clientHeight < 60; }
    drawTalk(other) {
      const first = !this.lines.size || other; if (first) this.pinned = true; let added = 0;
      for (const t of this.view.talk) if (!this.lines.has(t.seq)) { const el = this.line(t); this.lines.set(t.seq, el); this.log.append(el); added++; }
      if (!added) return;
      if (!first && (!this.pinned || !this.log.clientHeight)) { this.fresh += added; this.scrolled(); }
      if (this.pinned) this.follow();
    }
    line(t) {
      const said = SAID[t.kind], say = plain(t.text), long = say.length > 460 || say.split("\n").length > 9;
      const first = t.kind === "you" && !this.lines.size, verb = first ? ["asked"] : said;
      const body = say && h("p", { class: "talk__t" + (long ? " is-cut" : "") }, Co.linked(say), t.cut && " (the rest was left out)");
      const b = long && h("button", { type: "button", class: "plain", onclick: () => { b.textContent = body.classList.toggle("is-cut") ? "Show all" : "Show less"; } }, "Show all");
      return h("li", { class: "talk__l talk__l--" + t.kind, onpointerenter: () => this.heat(t.seq), onpointerleave: () => this.heat(0) }, h("time", {}, clock(t.at)), h("div", {}, said && h("p", { class: "talk__h" }, h("b", {}, t.from), ` ${verb[0]} `, h("b", {}, t.to === "You" ? "you" : t.to), verb[1] && " " + verb[1]), body, b));
    }
    scrolled() {
      if (!this.log.clientHeight) return this.count();   /* behind the other tab */
      const now = this.log.scrollTop; if (this.near) this.pinned = true; else if (now < this.top - 1) this.pinned = false; this.top = now;
      if (this.pinned) this.fresh = 0; this.more.hidden = this.pinned; text(this.more, this.fresh ? `${this.fresh} new` : "Newest"); this.count();
    }
    count() { text(this.tabs[1], this.fresh ? `Talk, ${this.fresh} new` : "Talk"); }
    follow() { this.pinned = true; this.log.scrollTop = this.log.scrollHeight; this.scrolled(); }
    tab(k) { this.main.dataset.tab = k; this.tabs.forEach((b, i) => b.setAttribute("aria-pressed", String(["team", "talk"][i] === k))); if (k === "talk" && this.pinned) this.follow(); this.draw(); }

    /* ---- doing ---- */
    drawTo() {
      const ids = this.people.map((p) => p.id).join(); if (this.who.dataset.n === ids) return; this.who.dataset.n = ids;
      this.who.replaceChildren(...this.people.map((p, i) => h("option", { value: p.id }, p.name + (i ? "" : " (leads)")))); const was = choice[this.space]; this.who.value = this.people.some((p) => p.id === was) ? was : this.people[0]?.id; this.hint();
    }
    hint() { const p = this.people.find((x) => x.id === this.who.value); this.say.placeholder = p ? "Write to " + p.name : "Write a message"; }
    grow() { this.say.style.height = "auto"; this.say.style.height = Math.min(this.say.scrollHeight + 2, 130) + "px"; }
    pick(id) { this.tab("talk"); this.who.value = choice[this.space] = id; this.hint(); this.say.focus(); }
    async post() {
      const words = this.say.value.trim(), id = this.who.value; if (!words || !id || this.send.disabled) return; this.send.disabled = true; const back = Co.sent(this.say);
      await Co.act(async () => { try { await api(`${this.at}/${encodeURIComponent(id)}/say`, { json: { text: words } }); } catch (x) { back(); throw x; } this.follow(); await this.load(); });
      this.send.disabled = false; this.say.focus();
    }
    async stopJob() { this.stop.disabled = true; await Co.act(async () => { await api(`${this.at}/${encodeURIComponent(this.view.lead.id)}/stop`, { json: {} }); Co.said("The job was stopped. Saved files stay."); }); this.stop.disabled = false; this.soon(); }
    newHelper() {
      Co.form({ title: "New helper", intro: `It starts at once and works beside the others. ${this.view.name} gets its result. ${this.view.most_at_once} can work at the same time.`, ok: "Start helper",
        fields: [{ name: "name", label: "Name", required: true, max: 40, placeholder: "Price checker" }, { name: "brief", label: "What should it do?", hint: "The goal, which files to read, and what to save.", type: "area", required: true, max: 4000, placeholder: "Compare our prices in prices.csv with the supplier list in new-prices.csv. Save the differences in price-changes.csv." }],
        submit: async (f) => { await api(this.at + "/helper", { json: f }); $("coBox").close(); Co.said(f.name + " has started"); if (this.wanted) Co.go("team/" + encodeURIComponent(this.space)); else await this.load(); return false; } });
    }
  }

  Co.page("team", { title: "Team room", under: "messages", async render(el, r) {
    room?.end(); room = null;
    if (!r.id) { const bots = await api("/bots"); Co.add(el, [Co.head("Team room", "Pick whose team you want to see."), bots.length ? h("ul", { class: "plainlist" }, bots.map((b) => h("li", {}, Co.link(b.name, "#/team/" + encodeURIComponent(b.id))))) : Co.empty("No helpers yet", "Add one first.", Co.link("Go to Helpers", "#/helpers", "btn btn--main"))]); return; }
    const job = r.q.get("job") || "", first = await api("/team/" + encodeURIComponent(r.id) + Co.qs({ job }));
    if (Co.route().page !== "team" || Co.route().id !== r.id) return;   /* left while it loaded */
    room?.end(); room = new Room(r.id, job, first); el.append(room.el); room.start(); requestAnimationFrame(() => room?.draw());
  } });
})();

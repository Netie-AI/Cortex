"use strict";
/* The page of Chat: the list, one talk at a time, and the way to what stands behind a name (co-beside.js). What Home and the
   menu need of the helpers is in co-bots.js, the parts of a talk are in co-say.js, Netie's own talk is in co-netie.js.
   #/messages/netie/me is where I am alone with Netie, with one person as with ten, and #/messages/netie the room of everyone. While
   nobody else is here that is the same chat, and it is open as "me": when somebody comes, whoever writes goes on in a chat of their own. Then #/messages/netie/t/<private thread> and #/messages/<helper>, each also with /about. */
(() => {
  const { h, btn, api } = Co, T = Co.say, C = Co.chat, { tool, put, coarse, viewer } = T, { NOW, first, when, post, DOES, stateOf, crowd, faceFor, fileCard, chip, isNew, mineSeen, count } = C, { questionCard } = Co, enc = encodeURIComponent, icon = Look.icon;
  const narrow = () => innerWidth <= 1000;   /* a phone, and a tablet held upright: each column is a page of its own. The same width is in co-bots.css */
  const refreshBots = (now) => C.refresh(now), beside = () => C.page();
  /* Nothing waits for who only reads, so there it is the state without the "you". */
  const stateWord = (s) => { const el = Co.jobs.state(s); if (s === "needs_you" && viewer()) put(el.querySelector("b"), "Waits"); return el; };
  const plain = (t) => String(t || "").replace(/^\s*\|.*$/gm, "").replace(/^>.*$/gm, "").replace(/\*\*|`|^#+\s/gm, "").replace(/\s+/g, " ").trim();

  /* ---- the list: who needs you, then who works, then what you pinned, then everybody by time ---- */
  let bots = C.all(), open = null, root = null, list = null;
  const RANK = (b) => b.state === "needs_you" ? 0 : b.state === "working" ? 1 : b.pinned ? 2 : 3;
  const keyOf = (to) => { const m = /^(.*?)(\/about)?$/.exec(to || ""); return { key: m[1], about: !!m[2] }; };

  /* Netie's chats that stand over the helpers. Where more than one person works, that is my own chat with it and the room of everyone. */
  const keyFor = (thread) => "netie" + (!thread ? "" : thread === "me" ? "/me" : "/t/" + thread), tops = () => [!viewer() && "netie/me", (Co.several && !Co.access?.guest || viewer()) && "netie"].filter(Boolean), nameOf = (key) => key === "netie" ? "Everyone" : "Netie";
  /* Who reads the room of everyone. First names, unless two people have the same. */
  const readers = (v) => { if (!v) return ""; const all = [v.me.name, ...v.people.filter((n) => n !== v.me.name)], short = all.map((n) => n.split(" ")[0]), names = ["You", ...(new Set(short).size === all.length ? short : all).slice(1)], most = names.length > 5 ? 4 : names.length; return names.length > most ? `${names.slice(0, most).join(", ")} and ${names.length - most} more` : names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : "Only you for now"; };

  class List {
    constructor() {
      this.find = h("input", { class: "input", type: "search", placeholder: "Search", "aria-label": "Find a chat", autocomplete: "off", oninput: () => this.draw(), onkeydown: (e) => { if (e.key === "ArrowDown") { e.preventDefault(); this.box.querySelector("a")?.focus(); } } });
      this.box = h("nav", { class: "ms-list", "aria-label": "Chats" }); this.rows = new Map(); this.order = [];
      this.el = h("aside", { class: "ms-who" }, h("header", {}, h("h1", {}, "Chat"), (() => { const b = tool("find", "Search", () => Co.find()); b.classList.add("only-phone", "ms-findany"); return b; })(), !viewer() && tool("plus", "New helper", () => Co.newHelper())), this.search = h("div", { class: "ms-find", hidden: true }, icon("find"), this.find), this.box, !viewer() && h("footer", {}, h("button", { type: "button", class: "plain", onclick: () => Co.act(() => mapHome()) }, "Find work to hand over")));
      this.box.addEventListener("keydown", (e) => { if (e.altKey || (e.key !== "ArrowDown" && e.key !== "ArrowUp")) return; const all = [...this.box.querySelectorAll("a")], i = all.indexOf(document.activeElement), to = all[i + (e.key === "ArrowDown" ? 1 : -1)]; e.preventDefault(); e.stopPropagation(); (to || (i === 0 && !this.search.hidden ? this.find : null))?.focus(); });
      /* While you point at the list it stays in the order you see. It is sorted when you leave it. */
      this.box.addEventListener("pointerenter", (e) => { this.held = e.pointerType === "mouse"; }); this.box.addEventListener("pointerleave", () => { if (this.held) { this.held = false; this.draw(); } });
      this.box.addEventListener("pointerover", (e) => { const id = e.target.closest?.("a[data-id]")?.dataset.id; if (id && id !== this.near) { this.near = id; clearTimeout(this.soon); this.soon = setTimeout(() => ahead(id), e.pointerType === "mouse" ? 90 : 0); } });
      const bot = (a) => bots.find((b) => b.id === a.dataset.id);
      Look.onMenu(this.box, (a) => bot(a) && this.menu(bot(a)), "a[data-id]"); if (!viewer()) Look.swipe(this.box, "a[data-id]", { right: (a) => this.pin(bot(a)), left: (a) => this.hide(bot(a)), hold: (a) => Look.menu(a, this.menu(bot(a))) });
    }
    menu(b) {
      if (viewer()) return []; const nw = isNew(b) || b.id === open?.id;
      return [{ text: b.pinned ? "Unpin" : "Pin", icon: "pin", run: () => this.pin(b) }, b.last_seq > 0 && { text: nw && b.id !== open?.id ? "Mark as read" : "Mark as unread", icon: "check", off: b.id === open?.id, run: () => this.mark_(b, !isNew(b)) }, { text: b.hidden ? "Show again" : "Hide", icon: b.hidden ? "undo" : "eyeoff", run: () => this.hide(b) }, "-", { text: "Behind its name", icon: "list", run: () => Co.go(`messages/${enc(b.id)}/about`) }, { text: "Name and job", icon: "edit", run: () => beside().then((x) => x.edit(b)) }].filter(Boolean);
    }
    async put(b, change, send) { const was = {}; for (const k of Object.keys(change)) was[k] = b[k]; Object.assign(b, change); this.held = false; this.draw(); count(); try { await send(); } catch (e) { Object.assign(b, was); this.draw(); count(); Co.said(e.message); } }
    pin(b) { return this.put(b, { pinned: !b.pinned }, () => post(`/bots/${enc(b.id)}/mark`, { pinned: b.pinned }, "PUT")); }
    mark_(b, unread) { return this.put(b, { unread }, () => post(`/bots/${enc(b.id)}/seen`, { seq: unread ? Math.max(0, b.last_seq - 1) : b.last_seq })); }
    async hide(b) { const on = !b.hidden; await this.put(b, { hidden: on }, () => post(`/bots/${enc(b.id)}/mark`, { hidden: on }, "PUT")); if (on && b.hidden) Co.said(`${b.name} is hidden`, { text: "Undo", run: () => this.hide(b) }); }
    named(b) { return b.name.toLowerCase().includes(this.q); }
    /* Found by its words and not by its name: then those words are shown. */
    near(text) { const t = plain(text), i = t.toLowerCase().indexOf(this.q); return i < 0 ? "" : i > 24 ? "... " + t.slice(i - 14) : t; }
    /* What stands in the second line: its state and what it is about, or the last words. */
    says(b) {
      if (this.q && !this.named(b)) return [null, this.near(b.last_message) || this.near(b.job)];
      const quiet = b.id !== open?.id && T.Drafts.get(b.id).trim(); if (["needs_you", "working", "failed"].includes(b.state)) return [stateWord(b.state), b.line];
      if (quiet) return [h("em", { class: "ms-draft" }, "Draft"), plain(quiet)]; if (b.state === "stopped") return [Co.jobs.state("stopped"), ""];
      const words = plain(b.last_message); return words ? [b.last_by && h("i", {}, b.last_by + ":"), words] : [null, first(b.job) || "New"];
    }
    row(key, r) {
      const was = JSON.stringify([r.href, r.name, r.sees, r.time, r.cls, r.face_]), old = this.rows.get(key); if (old?.was === was) return old.el;
      const [mark, words] = r.says(), kids = [r.face(), h("b", {}, r.name), h("time", {}, r.pinned && icon("pin"), r.time), h("span", { class: "ms-row__l" }, mark, words && " ", words), r.tag];
      const el = old?.el || h("a", { "data-k": "ms" + key, "data-m": "ms" + key, "data-id": key.startsWith("netie") ? null : key }); el.className = "ms-row" + (r.cls ? " " + r.cls : ""); el.setAttribute("href", r.href); el.replaceChildren(); Co.add(el, kids); this.rows.set(key, { was, el }); return el;
    }
    /* Kept in one place for as long as the pointer is on it. A chat that is new comes in where it belongs. */
    sorted(shown) {
      const at = (b) => b.state === "working" ? b.since || "" : b.last_at || "", best = [...shown].sort((a, b) => RANK(a) - RANK(b) || String(at(b)).localeCompare(String(at(a)))); if (!this.held) { this.order = best.map((b) => b.id); return best; }
      const now = new Map(this.order.map((id, i) => [id, i])); best.forEach((b, i) => { if (!now.has(b.id)) now.set(b.id, i - .5); }); return [...shown].sort((a, b) => now.get(a.id) - now.get(b.id));
    }
    draw() {
      const q = this.q = this.find.value.trim().toLowerCase(), out = []; this.search.hidden = bots.length < 8 && !q; const all = bots.filter((b) => !q || `${b.name} ${b.job} ${b.last_message}`.toLowerCase().includes(q)), away = all.filter((b) => b.hidden && b.state !== "needs_you" && !q && b.id !== open?.id), shown = this.sorted(all.filter((b) => !away.includes(b) || this.whole)); if (q) shown.sort((a, b) => this.named(b) - this.named(a));
      if (Co.netie) for (const key of tops()) if (!q || nameOf(key).toLowerCase().includes(q)) out.push(this.top(key));
      for (const b of shown) { const nw = isNew(b), kit = Co.jobs.kit; out.push(this.row(b.id, { href: "#/messages/" + enc(b.id), face: () => faceFor(b, 38), face_: [b.face, b.team?.length, stateOf(b)], name: b.name, sees: [b.state, b.line, b.last_message, b.last_by, b.job, nw, T.Drafts.get(b.id), b.pinned, open?.id === b.id, q && !this.named(b) && q], says: () => this.says(b), time: b.state === "working" && b.since ? kit.since(b.since) : b.last_seq ? when(b.last_at) : "", pinned: b.pinned, tag: nw && h("i", { class: "ms-dot" }, h("span", { class: "sr" }, "New message")), cls: [nw && "is-new", b.hidden && "is-away"].filter(Boolean).join(" ") })); }
      if (!shown.length && (!q || !out.length)) out.push(h("p", { class: "ms-none mute" }, q ? `Nobody called "${this.find.value.trim()}".` : bots.length ? "Everybody is hidden" : "No helpers yet"));
      if (away.length) out.push(this.off ||= h("button", { type: "button", class: "ms-off", onclick: () => { this.whole = !this.whole; this.draw(); } })); if (away.length) { put(this.off, this.whole ? "Hide them again" : `${away.length} hidden`); this.off.setAttribute("aria-expanded", String(!!this.whole)); }
      const now = [...this.box.children]; if (now.length !== out.length || out.some((el, i) => el !== now[i])) { const had = document.activeElement?.dataset?.k; if (out.length > 60) this.set(out); else Look.move(this.box, () => this.set(out), "[data-m]"); if (had?.startsWith("ms")) this.box.querySelector(`[data-k="${CSS.escape(had)}"]`)?.focus({ preventScroll: true }); }
      this.mark();
    }
    /* Only the row that has a new place moves: two hundred others stay as they are. */
    set(out) { const keep = new Set(out); for (const el of [...this.box.children]) if (!keep.has(el)) el.remove(); let at = this.box.firstChild; for (const el of out) { if (el === at) at = at.nextSibling; else this.box.insertBefore(el, at); } }
    /* Netie's own chat and the room of everyone, over the helpers. */
    top(key) {
      const all = key === "netie", n = Co.netie.chats.find((c) => keyFor(c.thread) === key), st = n?.asks ? "needs_you" : n?.doing ? "working" : "", nw = Co.several && !!n?.new && open?.key !== key && !viewer(), last = n?.last, by = !last || (!all && last.who === "Netie") ? "" : last.me ? "You:" : last.who.split(" ")[0] + ":";
      return this.row(key, { href: "#/" + (all ? "messages/netie" : Co.myNetie()), face: () => all ? h("span", { class: "ms-all" }, icon("helpers")) : Look.face("still", { size: 36, live: true }), name: nameOf(key), sees: [st, n, nw, Co.several], time: last ? when(last.at) : "", cls: [nw && "is-new", key === tops().at(-1) && "ms-row--netie"].filter(Boolean).join(" "), tag: nw && h("i", { class: "ms-dot" }, h("span", { class: "sr" }, "New message")),
        says: () => st ? [stateWord(st), st === "working" ? n.doing : n.asks] : n?.cards ? [Co.jobs.state("ready"), `${Co.some(n.cards, "draft")} for you`] : last ? [by && h("i", {}, by), plain(last.text)] : [null, all ? "Write to everyone here" : Co.several ? "Only you see this" : Co.several === false && "Only you and Netie"] });
    }
    mark() { const key = open?.key.startsWith("netie/t/") ? tops()[0] : open?.key || ""; for (const a of this.box.querySelectorAll("a")) a.dataset.k === "ms" + key ? a.setAttribute("aria-current", "true") : a.removeAttribute("aria-current"); }
  }

  /* ---- a job in the talk: the plan with Start and Change, then the running job, then what came out, all in one place ---- */
  class JobLine {
    constructor(job) {
      const card = Co.jobCard(job); this.more = h("div", { class: "ms-job__more" }); this.el = h("div", { class: "ms-job" }, card, this.more); this.put(job);
      const c = card.card, plain_ = c.put.bind(c); c.put = (j) => { const got = plain_(j); this.put(j); return got; };   /* the card asks for itself what is new; this hears it too */
    }
    /* A start is for the plan that is shown. When it changed meanwhile, the new one stands here first. */
    async start(j) { const card = this.el.firstChild.card; try { card.put(await post(`/jobs/${enc(j.id)}/start`, { seal: j.seal })); } catch (e) { if (e.status !== 409) throw e; await card.load(); Co.said(Co.jobs.kit.CHANGED); } }
    put(j) {
      const plan = j.state === "plan", over = ["ready", "done", "needs_you"].includes(j.state) && j.result, sees = JSON.stringify([j.state, j.seal, plan && j.steps, over && j.result]); if (this.sees === sees) return; if (this.field && plan) return; this.sees = sees; this.field = null;
      const files = over ? j.result.files || [] : [], words = over ? String(j.result.words || "").trim() : "";
      this.more.replaceChildren(); Co.add(this.more, [plan && h("ol", { class: "ms-plan" }, j.steps.map((s) => h("li", {}, Co.jobs.kit.face(s.who, 22), h("span", {}, h("b", {}, s.title), h("small", {}, [s.who?.name || "Netie", s.out].filter(Boolean).join(", ")))))), plan && !viewer() && h("div", { class: "acts" }, btn("Start", (e) => { const b = e.currentTarget; b.disabled = true; Co.act(() => this.start(j)).finally(() => { b.disabled = false; }); }, { class: "btn--main" }), btn("Change", () => this.change(j))), words && h("div", { class: "ms-said__t" }, Co.rich(words)), files.length > 0 && h("div", { class: "ms-files" }, files.map((f) => fileCard(j.room, { ...f, at: j.ended_at })))]);
    }
    /* In words. The new plan comes in the same place, and nothing starts by it. */
    change(j) {
      const last = this.more.lastElementChild, text = this.field = h("textarea", { class: "input", rows: 2, maxlength: 2000, placeholder: "Also the Penang branch", "aria-label": "What should be different?", oninput: () => T.fit(text, 160), onkeydown: (e) => { e.stopPropagation(); if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !coarse()) { e.preventDefault(); form.requestSubmit(); } else if (e.key === "Escape") shut(); } }), shut = () => { form.replaceWith(last); this.field = null; last.lastChild.focus({ preventScroll: true }); };
      const form = h("form", { class: "ms-change", onsubmit: (e) => { e.preventDefault(); const t = text.value.trim(); if (!t) return; Co.act(async () => { go.disabled = true; try { const got = await post(`/jobs/${enc(j.id)}/change`, { text: t }); this.field = null; this.el.firstChild.card.put(got); } finally { go.disabled = false; } }); } }, text, h("div", { class: "acts" }, go_(), btn("Cancel", shut, { class: "btn--quiet btn--small" }))), go = form.querySelector("[type=submit]"); last.replaceWith(form); text.focus();
    }
  }
  const go_ = () => h("button", { type: "submit", class: "btn btn--small" }, "Change the plan");

  let own = 0;
  /* Where the work of a chat is seen live: its computer, a drawing, a campaign (co-computers, co-flows, co-trail). Each reads for
     itself and hides when it has nothing. What the helpers do now stands in the talk, so the trail of a team's job stays away. */
  const trailOf = (id) => [Co.computers?.strip(id), Co.flows?.inChat(id), Co.trail ? Co.trail("room:" + id) : Look.slot("chat-trail")?.(id)].filter(Boolean);
  const dayLine = (d) => h("p", { class: "ms-mid ms-day" }, Co.daysFrom(d) === 0 ? "Today" : Co.daysFrom(d) === -1 ? "Yesterday" : Co.niceDay(d, true));

  /* The name over a chat is the way to what stands behind it. */
  const nameBtn = (chat, face, title, state, line) => h("button", { type: "button", class: "ms-name", "aria-expanded": String(!!side), "aria-controls": "ms-side", title: "What stands behind this name", onclick: () => showSide() }, face, h("span", {}, h("h2", { "data-record": chat.id }, title, icon("chev")), h("span", { class: "ms-name__s" }, state && stateWord(state), line)));

  /* ---- one chat with a helper ---- */
  const PAGE = 60, FEW = 16, CHATS = new Map();
  class Chat {
    constructor(id) {
      Object.assign(this, { id, key: id, lines: new Map(), all: [], more: false, from: 0, view: null, live: "", own: [], jobs: new Map(), noJobs: false, line: "", came: false, few: 0 }); this.name = this.bot?.name || "this helper";
      this.log = new T.Log({ cls: "ms-log", label: "Chat", older: () => this.older(), end: () => this.saw() });
      this.next = new T.Next({ base: () => "/bots/" + enc(id), busy: () => this.busy, back: (t) => this.write.fill(t, { add: true }), told: () => this.load().catch(() => {}) });
      this.write = new T.Box({ key: id, k: "ms-say", cls: "ms-write", place: "Write to " + this.name, next: this.next, send: (m) => this.say(m), works: () => this.busy, stop: () => this.halt(), can: () => this.can(), typed: (t) => this.face?.gaze?.(t ? "down" : "right") });
      this.trail = h("div", { class: "ms-trail" }); this.el = h("section", { class: "ms-chat", "aria-label": "Chat with " + this.name }, this.top = h("header", { class: "ms-top" }), this.trail, this.log.el, h("div", { class: "ms-foot" }, this.next.el, this.write.el)); this.write.takes(this.el); this.drawTop();
      Look.onMenu(this.log.in, (el) => el.menu?.(), "[data-say]");
    }
    get bot() { return bots.find((b) => b.id === this.id); }
    /* Also between the press on Send and the first word from the server. */
    get busy() { return !!(this.view?.busy || this.own.some((m) => m.state === "sending" || m.busy)) && !this.halted; }
    can() {
      const cmd = (this.cmds || []).map((c) => ({ title: c.title, what: c.hint, icon: c.slash === "memory" ? "list" : "note", run: () => c.say ? this.write.fill(`/${c.slash} `) : this.say({ text: "/" + c.slash, files: [] }) }));
      return [Co.jobs && { title: "Make a job", what: "A plan first, then a few helpers at once", icon: "board", run: () => { const t = this.write.text.value.replace(/^\/\S*\s*/, ""); this.write.fill(""); Co.jobs.make(t, { room: this.id }); } }, { title: "New routine", what: "The same work, by itself at a time", icon: "clock", run: () => { this.write.fill(this.write.text.value.replace(/^\/\S*$/, "")); beside().then((x) => x.routine(this)); } }, ...cmd].filter(Boolean);
    }
    /* Shown at once: in the talk, or under it as Next while a job runs. It stays, with a way to try again, when it does not go. */
    say(m) { m.id = "own" + ++own; m.at = Date.now(); m.knew = this.view && new Set([...this.all, ...this.view.next].map((i) => i.id)); this.own.push(m); this.line = ""; return this.give(m, true); }
    async give(m, first) {
      m.lost = this.own.slice(0, this.own.indexOf(m)).some((x) => x.lost); m.next = !m.lost && this.busy; this.halted = false; m.state = m.lost ? "failed" : "sending"; m.why = ""; this.draw();
      if (first) { if (!m.next) this.log.lead(this.lines.get(m.id).el); else this.log.follow(); } if (m.lost) { T.lost(this, true); return; }   /* what was written before it goes first */
      try {
        let text = m.text; const names = m.names ||= []; for (const f of m.files.slice(names.length)) { const r = await api(`/bots/${enc(this.id)}/files?name=${enc(f.name)}`, { method: "POST", body: f }); names.push(r.path); if (r.note) Co.said(`${f.name}: ${r.note}`); }
        if (names.length) text = `${text || "Please look at this."}\n\nFiles added: ${names.join(", ")}`;
        const r = await post(`/spaces/${enc(this.id)}/messages`, { text }); m.state = "sent"; m.sent = r.id || ""; m.busy = !r.error && !!r.run_id; if (r.error) Co.said("Your message is in the chat, but no AI model is connected, so nobody can answer yet."); if (this.halted && r.run_id) await this.halt(r.run_id);
        await this.load(); this.own = this.own.filter((x) => x !== m); this.draw(); refreshBots().catch(() => {});
      } catch (e) { if (m.state === "sent") { this.own = this.own.filter((x) => x !== m); this.draw(); return; } m.state = "failed"; m.lost = e.status === 0; m.why = e.message; m.next = false; this.draw(); if (m.lost) T.lost(this); }
    }
    has(m) { return T.there(m, [...this.all.filter((i) => i.kind === "you" && !i.by), ...this.view.next.filter((i) => !i.by)]); }
    async halt(run) {
      const id = typeof run === "string" ? run : this.view?.run_id; this.halted = true; this.draw(); if (!id) return;
      try { await post(`/runs/${enc(id)}/cancel`, {}); } catch (e) { this.halted = false; Co.said(e.message); } await this.load().catch(() => {}); this.halted = false; this.draw(); refreshBots().catch(() => {});
    }
    drawTop() {
      const b = this.bot || { id: this.id, name: this.name, team: [] }, v = this.view, wants = v ? v.asks.length > 0 || v.items.some((i) => i.kind === "question" && i.state === "open") : b.state === "needs_you", st = wants ? "needs_you" : this.busy || (!v && b.busy) ? "working" : "";
      const was = JSON.stringify([b.name, st, b.job, b.face, b.team?.length, !!side]); if (this.was === was) return; this.was = was; this.name = b.name; this.face = b.team?.length ? crowd(b, DOES[st] || "still", 34) : Look.who(b, { size: 34, state: DOES[st] || "still" });
      this.top.replaceChildren(h("a", { class: "icon ms-back", href: "#/messages", "aria-label": "Back to the chats" }, icon("back")), nameBtn(this, this.face, b.name, st, st ? "" : first(b.job)));
    }
    async load() {
      if (this.loading) { this.again = true; return this.loading; }
      this.loading = (async () => { do { this.again = false; this.take(await api(`/bots/${enc(this.id)}/chat?n=${PAGE}${this.view ? "" : "&unread=true"}`, this.view ? NOW : {})); } while (this.again); })();
      if (!this.view || Date.now() - (this.jobsAt || 0) > 1500) this.findJobs(); try { await this.loading; } finally { this.loading = null; }
    }
    /* The newest page. What was read further up stays, when the two meet. */
    take(v) {
      const had = this.view, knew = new Set(this.all.map((i) => i.id)), at = this.all.findIndex((i) => i.seq && i.seq >= v.from); if (had && at > 0) this.all = [...this.all.slice(0, at), ...v.items]; else { this.all = v.items; this.more = v.cut; this.from = v.from; }
      this.view = v; if (!v.busy) this.live = ""; if (viewer()) v.seen = Math.max(v.seen, mineSeen.get(this.id));
      const fresh = v.items.filter((i) => i.kind === "said" && i.real && (had ? !knew.has(i.id) : v.seen && i.seq > v.seen)); if (fresh.length && !this.line && (!had || this.came || document.hidden || !(this.log.pinned || this.log.waits))) this.line = "said" + fresh[0].id; this.came = false;
      if (!had && !this.line && v.items.length > 2 * FEW) { this.few = FEW; const rest = () => { this.few = 0; this.draw(); this.log.near(); }; if (document.hidden) setTimeout(rest); else requestAnimationFrame(() => setTimeout(rest, 40)); }   /* the last ones first: they are the ones you see */
      if (had && fresh.length && !this.log.pinned) this.log.fresh += fresh.length; this.draw(); if (had && fresh.length && this.log.pinned) { const id = "said" + fresh[0].id; this.log.tail = (this.line === id && this.lines.get("new") || this.lines.get(id))?.el; this.log.settle(); } this.saw();
    }
    async older() {
      if (!this.more || !this.view || this.few) return false; const v = await api(`/bots/${enc(this.id)}/chat?n=${PAGE}&before=${this.from}`), knew = new Set(this.all.map((i) => i.kind + i.id)); this.all = [...v.items.filter((i) => !knew.has(i.kind + i.id)), ...this.all]; this.more = v.cut && v.from < this.from; this.from = v.from; this.draw(); return true;
    }
    /* Read, as soon as its last line is on the screen and somebody can see it. */
    saw() {
      const v = this.view; if (!v || this !== open || document.hidden || !this.log.box.isConnected || !(this.log.pinned || this.log.atEnd()) || (this.told_ || 0) >= v.seq) return; this.told_ = v.seq; const b = this.bot; if (b) b.unread = false;
      if (viewer()) mineSeen.set(this.id, v.seq); else post(`/bots/${enc(this.id)}/seen`, { seq: v.seq }).catch(() => {}); count();
    }
    async findJobs() {
      if (this.noJobs || !Co.jobCard) return; this.jobsAt = Date.now(); let got; try { got = ((await api("/jobs?chat=" + enc(this.id))).jobs || []).filter((j) => j.kind === "job"); } catch (e) { if (e.status === 404) this.noJobs = true; return; }
      let change = false; for (const j of got) { const old = this.jobs.get(j.id); if (!old) { this.jobs.set(j.id, { at: +Co.stamp(j.made_at), line: null, job: j }); change = true; } else if (!old.line) old.job = j; } for (const id of this.jobs.keys()) if (!got.some((j) => j.id === id)) { this.jobs.delete(id); change = true; }
      if (change && this.view) this.draw();
    }
    keep(id, was, make) { const old = this.lines.get(id); if (old && old.was === was) return old.el; const el = make(); if (old) this.log.swap(old.el, el); this.lines.set(id, { was, el }); return el; }
    draw() {
      const v = this.view, out = []; this.drawTop(); this.write.draw(); if (!v) { this.log.put(this.own.length ? this.own.map((m) => this.ours(m)) : [this.keep("bones", "", T.bones)]); return; }
      if (this.el.isConnected) { if (!this.trail.firstChild) this.trail.append(...trailOf(this.id)); else Co.flows?.inChat(this.id); }
      const items = this.few ? this.all.slice(-this.few) : this.all, live = v.items.find((i) => i.kind === "live"), jobs = [...this.jobs.values()].sort((a, b) => a.at - b.at), floor = (this.more || this.few) && items.length ? +Co.stamp(items.find((i) => i.at)?.at) : 0; let day = "", at = 0, last = null;
      const mine = this.own.filter((m) => !(m.sent && (items.some((i) => i.id === m.sent) || v.next.some((i) => i.id === m.sent)))), talk = mine.filter((m) => !m.next), job = (x) => { x.line ||= new JobLine(x.job); return x.line.el; };
      const days = (t) => { const d = t && Co.iso(Co.stamp(t)); if (d && d !== day) { day = d; out.push(this.keep("day" + d, d + Co.iso(), () => dayLine(d))); } };
      if (this.more) out.push(this.keep("more", "", () => h("p", { class: "ms-mid ms-older", role: "status" }, "Older messages")));
      const empty = !talk.length && !v.asks.length && !v.busy && !jobs.length && !v.next.length && items.every((i) => i.kind === "routine"); if (empty) out.push(this.hello()); else for (const x of items) {
        if (x === live) continue; const t = x.at ? +Co.stamp(x.at) : 0; while (t && jobs[at] && jobs[at].at <= t) { const j = jobs[at++]; if (j.at >= floor) { days(j.job.made_at); out.push(job(j)); } }
        days(x.at); if (this.line === x.kind + x.id) out.push(this.keep("new", this.line, () => h("p", { class: "ms-new" }, h("span", {}, "New")))); const el = this.keep(x.kind + x.id, JSON.stringify(x), () => this[x.kind](x)); if (x.kind === "said" && x.text) last = el; out.push(el);
      }
      for (const j of jobs.slice(at)) if (j.at >= floor && !empty) { days(j.job.made_at); out.push(job(j)); }
      /* The words of a sent message give their place to the ones of the server, so nothing jumps. */
      for (const m of this.own) if (m.sent && this.lines.has(m.id)) { const here = this.lines.get("you" + m.sent)?.el; if (here) { this.log.swap(this.lines.get(m.id).el, here); this.lines.delete(m.id); } }
      for (const m of talk) { days(m.at); out.push(this.ours(m)); }
      if (this.busy || live) out.push(this.now(live));
      for (const a of v.asks) out.push(this.keep("ask" + a.id, JSON.stringify(a), () => h("div", { class: "ms-card" }, Co.approvalCard(viewer() ? { ...a, own_hands: false } : a, () => { this.load().catch(() => {}); refreshBots().catch(() => {}); }, { space: this.id }))));
      const end = items.at(-1); for (const x of items) if (x.kind === "note" || x.kind === "stop") this.lines.get(x.kind + x.id)?.el.classList.toggle("is-last", x === end && !this.busy && !talk.length);
      if (last !== this.last_) { this.last_?.classList.remove("is-last"); last?.classList.add("is-last"); this.last_ = last; }
      this.log.put(out); this.next.draw([...v.next, ...mine.filter((m) => m.next).map((m) => ({ id: m.id, text: m.text || "Please look at this.", files: m.files.map((f) => ({ name: f.name })), by: "", state: m.state }))]);
    }
    /* what each line is */
    ours(m) { return this.keep(m.id, m.state + m.why + !!m.lost, () => h("div", { class: "ms-you is-" + (m.lost ? "lost" : m.state) }, h("div", { class: "ms-you__b" }, T.mine(m.text || "Please look at this.")), m.files.length > 0 && h("div", { class: "ms-you__f" }, m.files.map((f) => h("span", { class: "ms-chip" }, icon("file"), h("span", {}, f.name)))), h("p", { class: "ms-you__s", role: "status" }, T.way(m, this)))); }
    you(x) {
      const el = h("div", { class: "ms-you" + (x.by ? " is-theirs" : ""), "data-say": "" }); return Co.add(el, [(x.by || x.to) && h("small", {}, x.by ? x.by.name + (x.to ? ` to ${x.to}` : "") : "To " + x.to), h("div", { class: "ms-you__b" }, T.mine(x.text)), x.files.length > 0 && h("div", { class: "ms-you__f" }, x.files.map((f) => chip(this.id, f))), T.foot(Co.stamp(x.at), () => [{ icon: "copy", text: "Copy", run: (t) => T.copy(t || x.text) }, !viewer() && { icon: "answer", text: "Answer this", run: (t) => this.write.quote(short(t || x.text)) }, !viewer() && { icon: "edit", text: "Write it again", far: true, run: () => this.write.fill(x.text) }, !viewer() && Co.jobs && { icon: "board", text: "Make it a job", far: true, run: () => Co.jobs.make(x.text, { room: this.id }) }].filter(Boolean), el)]);
    }
    said(x) {
      const el = h("div", { class: "ms-said", "data-say": "" }), good = () => Co.act(async () => { const on = !x.good, b = el.querySelector(".ms-good"), show = (v) => { x.good = v; b?.setAttribute("aria-pressed", String(v)); }; show(on); try { await post(`/bots/${enc(this.id)}/good`, { message_id: x.id, on }); Co.said(on ? "Noted. It will do it like this again" : "Taken back"); side?.load(); } catch (e) { show(!on); throw e; } });
      const acts = () => [{ icon: "copy", text: "Copy", run: (t) => T.copy(t || x.text) }, !viewer() && { icon: "answer", text: "Answer this", run: (t) => this.write.quote(short(t || x.text)) }, x.real && !viewer() && { icon: "thumb", text: "Good answer", on: !!x.good, cls: "ms-good", title: "Good. It will do it like this again", run: good }, !viewer() && Co.jobs && { icon: "board", text: "Make it a job", far: true, run: (t) => Co.jobs.make(t || this.asked(x) || x.text, { room: this.id }) }, x.real && !viewer() && Co.skills?.fromJob && { icon: "skills", text: "Do it like this every time", far: true, run: () => Co.skills.fromJob(this.id, x.id) }].filter(Boolean);
      return Co.add(el, [T.steps(x.results, x.seconds), x.text && h("div", { class: "ms-said__t" }, Co.rich(x.text)), x.files?.length > 0 && h("div", { class: "ms-files" }, x.files.map((f) => fileCard(this.id, { ...f, at: x.at }))), x.text && T.foot(Co.stamp(x.at), acts, el), x.real && Co.skills?.under(this.id, x.id)]);
    }
    /* What was asked before an answer: that is what a job would do again. */
    asked(x) { const i = this.all.indexOf(this.all.find((y) => y.kind === "said" && y.id === x.id)); return this.all.slice(0, i).filter((y) => y.kind === "you").at(-1)?.text || ""; }
    handed(x) {
      const body = h("div", { class: "ms-handed__t", hidden: true }), names = x.parts.flatMap((p, i) => [i > 0 && (i === x.parts.length - 1 ? " and " : ", "), h("button", { type: "button", class: "ms-from", "aria-expanded": "false", onclick: (e) => show(p, e.currentTarget) }, Look.who(p.who, { size: 22, state: p.ok ? "done" : "still" }), h("b", {}, p.who.name))]), el = h("div", { class: "ms-handed" }, h("p", { class: "ms-mid" }, h("span", {}, "From"), names), body);
      const show = (p, b) => { const same = !body.hidden && body.dataset.id === p.id; for (const o of el.querySelectorAll(".ms-from")) o.setAttribute("aria-expanded", String(o === b && !same)); body.hidden = same; body.dataset.id = p.id; body.replaceChildren(h("p", { class: "mute small" }, `${p.who.name}, ${Co.clock(Co.stamp(p.at))}`), ...Co.rich(p.text), ...(p.files.length ? [h("div", { class: "ms-you__f" }, p.files.map((f) => chip(this.id, f)))] : [])); };
      return el;
    }
    routine(x) { return h("p", { class: "ms-mid" }, icon("clock"), h("span", {}, "Routine made:"), h("button", { type: "button", class: "ms-from", onclick: () => showSide("routines") }, h("b", {}, x.name)), !x.on && h("span", {}, "(off)")); }
    stop() { return h("div", { class: "ms-mid ms-over" }, h("p", {}, Co.jobs.state("stopped")), !viewer() && btn("Go on", () => this.say({ text: "Go on.", files: [] }), { class: "btn--small" })); }
    note(x) { return h("div", { class: "ms-mid ms-over" + (x.failed ? " is-bad" : "") }, h("p", {}, x.failed && Co.jobs.state("failed"), h("span", {}, x.text)), x.retry && !viewer() && btn("Try again", (e) => { const b = e.currentTarget; b.disabled = true; Co.act(async () => { try { const r = await post(`/bots/${enc(this.id)}/next/go`, {}); await this.load(); if (!r.run_id) Co.said("There is nothing to try again."); } finally { b.disabled = false; } }); }, { class: "btn--small" })); }
    question(x) { return h("div", { class: "ms-card" }, questionCard(x, () => { this.load().catch(() => {}); refreshBots().catch(() => {}); })); }
    /* What happens now, with the time and with who helps. The words of the answer come in under it. */
    now(x) {
      const v = this.view; this.live_ ||= new T.Live({ cls: "ms-said ms-live", face: Look.who(this.bot || { id: this.id }, { size: 26, look: "down" }), mate: (t) => Look.who(t, { size: 20, look: "down" }) }); this.live_.el.key = "live";
      this.live_.set({ text: this.halted ? "Stopping" : v.busy ? v.now || "Thinking" : "Reading it", did: x?.results || [], elapsed: v.busy ? v.elapsed : 0, waits: v.asks.length > 0, words: this.live, team: (v.team || []).filter((t) => t.busy).map((t) => ({ ...t, now: t.now })) }); return this.live_.el;
    }
    /* Nothing was said yet: what it can really do now, one press each (chat_ideas.py). */
    hello() {
      const b = this.bot || {}; return this.keep("hello", (b.job || "") + b.name, () => {
        const ideas = h("div", { class: "ms-ideas" }), file = !viewer() && btn("Add a file", () => this.write.pick.click(), { class: "btn--small" }), put_ = (xs) => { ideas.replaceChildren(...xs.map((x) => h("button", { type: "button", onclick: () => this.say({ text: x.text, files: [] }) }, icon(x.icon), h("span", {}, h("b", {}, x.text), h("small", {}, x.from)), icon("send")))); if (file) file.hidden = xs.length > 2; };
        let tries = 0; const ask = async () => { const got = await api(`/bots/${enc(this.id)}/ideas`).catch(() => ({ ideas: [], soon: false })); put_(got.ideas); if (got.soon && tries++ < 6 && !this.all.some((i) => i.kind === "you")) setTimeout(ask, 1500 + tries * 700); }; if (!viewer()) ask();
        return h("div", { class: "ms-hello" }, Look.who(b, { size: 56, look: "down" }), h("h3", {}, b.name || "New helper"), b.job && h("p", { class: "mute" }, b.job), ideas, file); });
    }
    start() {
      let timer = 0; const ring = () => { if (timer) return; timer = setTimeout(() => { timer = 0; this.load().catch(() => {}); refreshBots(true).catch(() => {}); if (side?.id === this.id) side.load().catch(() => {}); }, 160); };
      /* after: what was said between the reading and the listening is said again. A line that broke comes back by itself (co-bell.js). */
      const s = this.bell = Co.stream(`/crew/spaces/${enc(this.id)}/events?after=${this.view?.seq || 0}`); s.onopen = () => T.online();
      for (const e of ["message", "agent", "run", "confirm", "question", "read", "resync"]) s.addEventListener(e, () => { if (e === "message") this.live = ""; ring(); Co.trailRing?.(); });
      s.addEventListener("delta", (e) => { this.live += JSON.parse(e.data).text || ""; this.paint ||= requestAnimationFrame(() => { this.paint = 0; if (this.view?.busy && this.live_?.el.isConnected) { this.live_.set({ text: this.view.now || "Thinking", did: this.live_.did, elapsed: this.view.elapsed, words: this.live, team: [] }); } }); });
      this.beat = setInterval(() => { if (!document.hidden && this.view?.busy) this.load().catch(() => {}); }, 3000); this.look = T.back(this); document.addEventListener("visibilitychange", this.look);
      if (!this.cmds) api(`/bots/${enc(this.id)}/can`).then((c) => { this.cmds = c; }, () => {});
    }
    /* Back again: what was read before is there at once, and where you were in it. Then what is new comes in. */
    come() { this.draw(); if (!this.view) return; this.came = true; this.log.come(); }
    /* Left, not thrown away. */
    end() { const b = this.bell; this.bell = null; b?.close(); clearInterval(this.beat); document.removeEventListener("visibilitychange", this.look); this.write.end(); this.log.leave(); this.line = ""; this.trail.replaceChildren(); this.fold(); }
    /* Whoever left at the end comes back to the end: what was read further up is asked for again when it is wanted, so coming back is quick. */
    fold() {
      const v = this.view; if (!v || !this.log.left?.end || this.all.length <= v.items.length) return; this.all = v.items; this.more = v.cut; this.from = v.from; const keep = new Set(v.items.map((x) => x.kind + x.id));
      for (const [k, l] of this.lines) if (l.el.dataset.say !== undefined && !keep.has(k)) this.lines.delete(k);
    }
  }
  /* What is quoted: what was marked, or the beginning. */
  const short = (t) => { const s = String(t).split("\n").filter((l) => !/^\s*\|/.test(l)).join("\n").replace(/\*\*|^#+\s/gm, "").trim(); return s.length > 320 ? s.slice(0, 300).replace(/\s+\S*$/, "") + " ..." : s; };
  /* A chat you point at is read before you press. */
  function ahead(id) { if (id === open?.id || !bots.some((b) => b.id === id)) return; const c = chatOf(id); if (!c.view && !c.loading) c.load().catch(() => {}); }
  function chatOf(id) { let c = CHATS.get(id); if (c) CHATS.delete(id); else c = id.startsWith("netie") ? new Room(id.replace(/^netie\/?(t\/)?/, "")) : new Chat(id); CHATS.set(id, c); if (CHATS.size > 12) for (const [k, old] of CHATS) { if (old !== open && old !== c && !old.own.length) { old.log.stop(); CHATS.delete(k); break; } } return c; }

  /* A chat with Netie: my own, the room of everyone, or a private thread. Its talk and its drafts come from co-netie.js. */
  class Room {
    constructor(thread) {
      this.thread = thread; this.key = keyFor(thread); this.name = nameOf(this.key); this.id = "netie"; this.trail = h("div", { class: "ms-trail" });
      this.talk = new Co.netie.Talk({ thread }); this.write = this.talk.write; this.talk.changed = (v) => { if (this.view && this.view.space_id !== v.space_id) this.trail.replaceChildren(); this.view = v; this.drawTop(); if (v.space_id && !this.trail.firstChild) this.trail.append(...trailOf(v.space_id)); else { Co.trailRing?.(); if (v.space_id) Co.flows?.inChat(v.space_id); } if (side?.id === "netie") side.load().catch(() => {}); };
      this.el = h("section", { class: "ms-chat ms-chat--netie", "aria-label": this.name }, this.top = h("header", { class: "ms-top" }), this.trail, this.talk.el); this.write.takes(this.el); this.drawTop();
    }
    drawTop() {
      const v = this.view, all = this.key === "netie", st = v?.asks?.length ? "needs_you" : v?.doing ? "working" : "";
      const line = st ? "" : (v ? v.private : this.thread === "me" ? Co.several : this.thread) ? "Only you see this" : all ? readers(v) : "Asks before anything leaves " + (Co.edition === "personal" ? "your computer" : "the company");
      const was = JSON.stringify([st, line, !!side]); if (this.was === was) return; this.was = was; this.el.setAttribute("aria-label", all ? "Everyone" : "Chat with Netie"); this.face = all ? h("span", { class: "ms-all" }, icon("helpers")) : this.tile ||= Look.face("still", { size: 32, live: true });
      this.top.replaceChildren(h("a", { class: "icon ms-back", href: "#/messages", "aria-label": "Back to the chats" }, icon("back")), nameBtn(this, this.face, this.key.startsWith("netie/t/") ? "Netie, private" : this.name, st, line));
    }
    get log() { return this.talk.log; } get own() { return this.talk.own; }
    come() { this.talk.come(); }
    async load() { await this.talk.load(); }
    start() { this.talk.start(); }
    end() { this.talk.end(); this.trail.replaceChildren(); }
  }

  /* ---- behind the name (co-beside.js). A column on a wide screen, a page that slides over the chat on a phone ---- */
  let side = null, wants = null, went = false;
  const remember = (v) => { try { localStorage.setItem("netie:side", v); } catch { /* private window */ } };
  const roomy = () => { let was = ""; try { was = localStorage.getItem("netie:side"); } catch { /* private window */ } return innerWidth >= 1280 && was !== "0" && (innerWidth >= 1500 || was === "1"); };
  /* No word: open or close. A part's name: open at that part. On a phone it has an address of its own, so Back closes it. */
  function showSide(want) {
    if (!open || !root) return; const on = typeof want === "string" ? true : want === undefined ? !side : want; if (typeof want === "string") wants = want; const here = keyOf(Co.route().id);
    if (narrow() && on !== here.about) { if (on) { went = true; Co.go(`messages/${open.key}/about`); } else if (history.state?.about) history.back(); else Co.go("messages/" + open.key); return; } if (!narrow() && typeof want !== "string") remember(on ? "1" : "0"); setSide(on);
  }
  async function setSide(on, quick) {
    const chat = open; if (on && side?.id === chat.id && side.chat === chat) { side.want(wants); wants = null; Co.act(() => side.load()); return; } if (side) { const old = side.el; side = null; if (old.contains(document.activeElement)) setTimeout(() => chat.top.querySelector(".ms-name")?.focus({ preventScroll: true })); if (quick || !narrow() || Look.calm()) old.remove(); else old.animate([{ transform: "none" }, { transform: "translateX(100%)" }], { duration: 180, easing: "cubic-bezier(.4,0,.8,.4)" }).finished.finally(() => old.remove()); }
    root.classList.toggle("has-side", on); if (on) { const kit = await beside(); if (open !== chat || side) return; side = new kit.Side(chat, { close: () => showSide(false) }); side.want(wants); wants = null; root.append(side.el); if (narrow() && !quick && !Look.calm()) side.el.animate([{ transform: "translateX(100%)" }, { transform: "none" }], { duration: 220, easing: "cubic-bezier(.2,.7,.2,1)" }); if (narrow()) side.el.focus({ preventScroll: true }); Co.act(() => side.load()); } chat.was = ""; chat.drawTop();
  }

  /* ---- the page ---- */
  function pick(key) { if (key === "netie" || key.startsWith("netie/")) return !Co.netie ? "" : key.startsWith("netie/t/") || tops().includes(key) ? key : tops()[0]; if (key) return bots.some((b) => b.id === key) ? key : null; return narrow() ? "" : Co.netie ? tops()[0] : bots[0]?.id || ""; }
  /* The number of a chat that is no helper's: one of Netie's, or the room of a job. The server says where a person meets it. */
  async function place(id) { const at = await api("/links/about" + Co.qs({ ref: "chats/" + id })).catch(() => null), go = !at?.gone && at?.go || ""; return go && go !== "messages/" + id ? go : ""; }
  /* What the app says for a moment stands over the box and what waits above it, however high that is, and over a keyboard. */
  const foot = new ResizeObserver((seen) => document.body.style.setProperty("--foot", seen.at(-1).target.offsetHeight + "px"));
  const middle = (el) => { root.querySelector(".ms-chat")?.remove(); root.querySelector(".ms-who").after(el); foot.disconnect(); const f = el.querySelector(".ms-foot, .nt-foot"); if (f) foot.observe(f); };
  const drop = () => { if (side) { side.el.remove(); side = null; } root.classList.remove("has-side"); };
  const lone = (el) => { open?.end(); open = null; drop(); middle(h("section", { class: "ms-chat ms-chat--none" }, h("a", { class: "icon ms-back", href: "#/messages", "aria-label": "Back to the chats" }, icon("back")), h("div", { class: "ms-hello" }, el))); list.draw(); };
  async function show(r) {
    const want = keyOf(r.id); let key = pick(want.key); if (key === null) { await refreshBots(); key = pick(want.key); } if (key === null) { const to = await place(want.key); if (to) { if (Co.route().page === "messages") { history.replaceState(null, "", "#/" + to); Co.refresh(); } return; } } const was = root.dataset.at; root.dataset.at = key === "" ? "list" : "chat"; document.body.dataset.chat = key === "" ? "" : "1";
    if (key === null) return lone([h("h3", {}, "Not found"), h("p", { class: "mute" }, "This helper was removed, or the link is old."), btn("New helper", () => Co.newHelper(), { class: "btn--main" })]);
    if (!key) return lone([h("h3", {}, "Who do you need?"), h("p", { class: "mute" }, "A helper does one job, with its own chat and files."), !viewer() && btn("New helper", () => Co.newHelper(), { class: "btn--main" })]);
    if (want.about && went) history.replaceState({ about: 1 }, ""); went = false;   /* came from the chat, so closing it goes back there */ if (open?.key === key) { if (narrow() || want.about) setSide(want.about); return open.load(); }
    open?.end(); const stays = !!side && !narrow(); if (side) { side.el.remove(); side = null; } const chat = chatOf(key), there = !!chat.view; open = chat; middle(chat.el);
    /* The frame is there at once, and what was read before. Then what is new comes in. */
    if (narrow() && was === "list" && !Look.calm()) chat.el.animate([{ transform: "translateX(28px)", opacity: 0 }, { transform: "none", opacity: 1 }], { duration: 180, easing: "cubic-bezier(.2,.7,.2,1)" }); chat.come(); list.draw(); count(); const with_ = want.about || (!narrow() && (stays || roomy())); root.classList.toggle("has-side", with_ && !narrow()); if (with_) setSide(true, true);
    const t = chat.write?.text; if (t && !coarse() && !Look.inside) t.focus({ preventScroll: true });
    /* Without a line the chat stays, with its box: what is written waits, and the chat is read when the line is back. */
    try { await chat.load(); } catch (e) { if (open !== chat) return; if (e.status !== 0) { if (!there) lone([h("h3", {}, "This chat could not be loaded"), h("p", { class: "mute" }, e.message), btn("Try again", () => Co.act(() => show(r)), { class: "btn--main" })]); return; } }
    if (open !== chat) return; chat.start(); if (chat.lines && chat.view && !there) { const at = chat.line && chat.lines.get("new")?.el; if (at) chat.log.show(at); else chat.log.follow(); } chat.saw?.();
  }

  /* An iPhone and an iPad lay the keyboard over the page. There the chat takes the part that is left, so the box stands on the keyboard. */
  function keys() {
    const v = globalThis.visualViewport; if (!root || !v) return; const on = coarse() && innerHeight - v.height > 120 && root.contains(document.activeElement); if (!on) { if (root.classList.contains("has-keys")) { root.classList.remove("has-keys"); document.body.style.removeProperty("--under"); open?.write?.grow(); } return; }
    open?.write?.grow();   /* first the box takes its part of what is left. A paper that has no room at all, even for a moment, forgets where it was */
    /* All sizes stand before the class: for a paper without a height the browser forgets the place. Asking for the offset makes it lay out the page. */
    const top = Math.round(v.offsetTop), high = Math.round(v.height), new_ = !root.classList.contains("has-keys"), at = new_ && root.getBoundingClientRect(), set = (k, px) => root.style.setProperty("--keys-" + k, px + "px");
    if (new_) { set("left", at.left); set("wide", at.width); } set("top", top); set("high", high); document.body.style.setProperty("--under", innerHeight - top - high + "px"); if (new_) root.classList.add("has-keys");
  }
  globalThis.visualViewport?.addEventListener("resize", keys); globalThis.visualViewport?.addEventListener("scroll", keys); addEventListener("focusout", () => setTimeout(keys, 60));

  /* What the helpers did somewhere else. The chat that is open and was read to its end has nothing new. */
  const here = {
    get id() { return open?.id; }, get open() { return open; },
    news() { bots = C.all(); if (open) { const b = bots.find((x) => x.id === open.id); if (b && b.unread && open.told_ >= b.last_seq) b.unread = false; } list?.draw(); open?.drawTop?.(); },
    /* Something is new in one of Netie's chats (co-netie.js). */
    rooms() { list?.draw(); open?.drawTop?.(); },
    /* Somebody else came, or the last one left. Whoever is alone with Netie in the chat that is open stays alone with it, with all that stands in the box: an address that meant this chat means the room of everyone from now on. */
    others() { const at = keyOf(Co.route().id); if (open?.key === "netie/me" && at.key) history.replaceState(history.state, "", "#/messages/netie/me" + (at.about ? "/about" : "")); Co.refresh(); },
    write(key, text) { if (open?.key === key) { open.write.fill(text); return true; } const c = CHATS.get(key); if (c) c.write.text.value = text; return false; },
  };
  Co.page("messages", { title: "Chat", icon: "messages",
    /* Two of these can run at once, when the page is asked for again before its first answer. Each has a page of its own, and the later one goes on. */
    async render(el, r) {
      open?.end(); open = null; side = null; const at = keyOf(r.id).key ? "chat" : "list", box = root = h("div", { class: "ms", "data-at": at }, (list = new List()).el, h("section", { class: "ms-chat" })); C.here = here; document.body.dataset.chat = at === "chat" ? "1" : "";
      const news = refreshBots(); if (!bots.length) await news; else news.catch(() => {}); el.append(box); if (root !== box) return; list.draw(); if (!Co.netie?.chats.length) Co.netie?.pulse();
      /* A chat reads its place from the page, so it is opened when the page is on the screen. */
      const go = () => root !== box ? null : box.isConnected ? show(r) : requestAnimationFrame(go); setTimeout(() => Co.act(go));
    },
    update: (r) => show(r),
    keys(e) { if (e.key === "Escape" && side && innerWidth < 1280) { showSide(false); return true; } const q = open?.el.querySelector(".ask-q[data-state=open]"); if (q && /^[1-4]$/.test(e.key)) return q.press(+e.key - 1); if (e.key === "/") { if (list.search.hidden) Co.find(); else list.find.focus(); return true; } return false; } });
  addEventListener("hashchange", () => { if (Co.route().page !== "messages" && root) { open?.end(); open = side = list = root = C.here = null; document.body.dataset.chat = ""; } });
  Look.key("/", "Find a chat", null, "Chat"); Look.key("1 to 4", "Press a choice of the open question", null, "Chat"); Look.key("Up", "Change what you wrote last, while it waits", null, "Chat");

  /* How the helpers move. It comes here, a moment after the page, so the first load stays small: until then they stand still. */
  const moves = new CSSStyleSheet(); document.adoptedStyleSheets = [...document.adoptedStyleSheets, moves];
  moves.replaceSync(`@media (prefers-reduced-motion: no-preference) {
    .rail a[aria-current] .ico path { animation: ico-draw .42s ease-out; } @keyframes ico-draw { from { stroke-dasharray: 1; stroke-dashoffset: 1; } to { stroke-dasharray: 1; } }
    .mate.is-eyed .mate__pupil { transform: translate(var(--gx, 0), var(--gy, 0)); }
    .mate[data-state="working"] .mate__body { animation: mate-tap 1.7s ease-in-out infinite; } @keyframes mate-tap { 0%, 44%, 100% { transform: none; } 8%, 24% { transform: translateY(.9px) scale(1.015, .975); } 16%, 32% { transform: translateY(-.5px); } }
    .mate[data-state="waiting"] .mate__body { animation: mate-hop 5.6s ease-out infinite; } @keyframes mate-hop { 0%, 80%, 100% { transform: none; } 83%, 92% { transform: scale(1.06, .91); } 87.5% { transform: translateY(-4.6px) scale(.97, 1.05); } }
    .mate[data-state="done"] .mate__body { animation: mate-yes .72s ease-out !important; } @keyframes mate-yes { 0% { transform: scale(1.07, .88); } 34% { transform: translateY(-5.5px) rotate(-5deg); } 60% { transform: scale(1.05, .94); } 100% { transform: none; } }
    :is(a, button):hover > .mate:not([data-state="working"]) .mate__body { transform: scale(.98, 1.05); } :is(a, button):active > .mate .mate__body { animation: none; transform: scale(1.08, .86); }
  }`);
  /* The helpers on the screen look at the pointer while it moves near them, and go back to their own look when it rests. Only
     where there is a pointer, and never for who has asked for less movement. Read first, then written, once a frame. */
  function eyes() {
    if (!matchMedia("(hover: hover)").matches) return;
    let at = null, frame = 0, rest = 0, seen = []; const NEAR = 460;
    const let_go = () => { for (const el of seen) el.classList.remove("is-eyed"); seen = []; };
    const look = () => {
      frame = 0; if (!at || Look.calm()) { let_go(); return; }
      const all = [...document.querySelectorAll(".mate")].slice(0, 40).map((el) => { const r = el.getBoundingClientRect(); return { el, w: r.width, dx: at.x - r.left - r.width / 2, dy: at.y - r.top - r.height * .6 }; }).filter((m) => m.w >= 26 && Math.hypot(m.dx, m.dy) < NEAR && m.el.dataset.state !== "working"), now = all.map((m) => m.el);
      for (const el of seen) if (!now.includes(el)) el.classList.remove("is-eyed");
      for (const m of all) { const far = Math.hypot(m.dx, m.dy) || 1, k = Math.min(1, far / 60); m.el.style.setProperty("--gx", (m.dx / far * 1.5 * k).toFixed(2) + "px"); m.el.style.setProperty("--gy", (m.dy / far * 1.9 * k).toFixed(2) + "px"); m.el.classList.add("is-eyed"); }
      seen = now; clearTimeout(rest); rest = setTimeout(let_go, 2200);
    };
    addEventListener("pointermove", (e) => { if (e.pointerType === "touch") return; at = { x: e.clientX, y: e.clientY }; frame ||= requestAnimationFrame(look); }, { passive: true });
    document.documentElement.addEventListener("pointerleave", () => { at = null; frame ||= requestAnimationFrame(look); });
  }
  eyes();
})();

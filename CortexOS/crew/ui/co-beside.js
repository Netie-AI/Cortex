"use strict";
/* What stands behind a name in Chat: what the helper is for, its files, its routines, what it may use, what it does without
   asking, what it remembers and its computer. One page, no tabs. And the sheet where a new helper is made.
   Fetched together with Chat (ui_bundle.PARTS, co-lazy.js).

     new Co.beside.Side(chat, {close})   the column beside a chat. On a phone it is a page over it
     Co.beside.hire(need)                who to add, from one sentence
     Co.beside.edit(helper)              its name and its job
     Co.beside.routine(chat)             a new routine for the helper of a chat */
(() => {
  const { h, btn, link, api } = Co, { tool, put, viewer } = Co.say, narrow = () => innerWidth <= 1000, { part, since } = Co.jobs.kit, enc = encodeURIComponent, icon = Look.icon;
  const post = (path, json, method = "POST") => api(path, { method, json });
  const and = (xs) => xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs.at(-1)}`;
  /* In one line what it may use. The switches say it in full. */
  const SHORT = { records: "customers", figures: "figures", loaded: "loaded data", papers: "slides and workbooks", plan: "the plan", mail: "mail", docs: "docs", calendar: "the calendar", tables: "tables", flows: "flows", apps: "apps", stock: "the warehouse", past: "past work", campaign: "campaigns", web: "the internet", team: "other helpers" };
  const DAY = { mon: "Monday", tue: "Tuesday", wed: "Wednesday", thu: "Thursday", fri: "Friday", sat: "Saturday", sun: "Sunday" };
  const days = (d) => { if (!d.length || d.length === 7) return "Every day"; if (d.join() === "mon,tue,wed,thu,fri") return "Weekdays"; const n = d.map((x) => DAY[x] + "s"); return n.length === 1 ? n[0] : n.slice(0, -1).join(", ") + " and " + n.at(-1); };
  const LAST = { started: "running now", failed: "did not finish last time", missed: "missed last time", busy: "was busy last time", interrupted: "broke off last time", cancelled: "was stopped last time" };
  const next = (t) => { const d = Co.stamp(t); if (!d) return ""; const n = Co.daysFrom(Co.iso(d)); return "next " + (n === 0 ? "today" : n === 1 ? "tomorrow" : n < 7 ? d.toLocaleDateString("en-GB", { weekday: "long" }) : Co.niceDay(Co.iso(d))); };
  const flip = (label, on, run) => h("input", { type: "checkbox", class: "flip", role: "switch", checked: on, disabled: viewer(), "aria-label": label, onchange: (e) => { const t = e.target, want = t.checked; Co.act(async () => { try { await run(want); } catch (err) { t.checked = !want; throw err; } }); } });
  const row = (label, more, ctl, run, title) => h("li", {}, run ? h("button", { type: "button", class: "ms-set__t", title, onclick: run }, h("b", {}, label), more && h("small", {}, more)) : h("span", { class: "ms-set__t", title }, more ? h("b", {}, label) : label, more && h("small", {}, more)), ctl);

  class Side {
    constructor(chat, { close }) {
      Object.assign(this, { chat, id: chat.id, close, parts: new Map() }); this.box = h("div", { class: "ms-side__in" });
      this.el = h("aside", { class: "ms-side", id: "ms-side", tabindex: "-1", "aria-label": "Behind the name", onkeydown: (e) => { if (e.key === "Escape" && !e.defaultPrevented) { e.stopPropagation(); close(); } } }, h("header", { class: "ms-side__x" }, tool("back", "Back to the chat", close, { class: "icon ms-side__b" }), tool("close", "Close", close, { class: "icon ms-side__c" })), this.box);
    }
    want(name) { if (name) this.wants = name; }
    /* Each part is drawn again only when what it shows is different: half-written words and an open list stay. */
    part(name, title, sees, make) {
      let el = this.parts.get(name); if (!sees) { el?.remove(); this.parts.delete(name); return; } if (!el) { this.parts.set(name, el = h("section", { class: "ms-part", "data-part": name }, title && h("h3", {}, title), h("div"))); el.body = el.lastChild; } this.now.push(el); part(el.body, sees, make);
    }
    done() { const at = [...this.box.children]; if (at.length !== this.now.length || this.now.some((e, i) => e !== at[i])) this.box.replaceChildren(...this.now); if (!this.wants) return; const el = this.parts.get(this.wants); this.wants = ""; el?.scrollIntoView({ block: "start", behavior: Look.calm() ? "auto" : "smooth" }); }
    async load() { if (this.id === "netie") return this.netie(); const a = await api(`/bots/${enc(this.id)}/about`); if (!this.el.isConnected) return; this.a = a; this.draw(); }
    draw() {
      const a = this.a, id = this.id, path = "/bots/" + enc(id), b = this.chat.bot || { id, name: this.chat.name, job: a.job }, may = !viewer(), on = a.uses.filter((u) => u.on); this.now = [];
      this.part("who", "", [b.name, a.job, b.face], () => [h("div", { class: "ms-who1" }, Look.who(b, { size: 52, look: "down" }), h("div", {}, h("h2", {}, b.name), may && btn("Name and job", () => edit({ ...b, job: a.job }), { class: "btn--small btn--quiet" }))), h("p", { class: "ms-job1" }, a.job || "No job written yet.")]);
      this.part("computer", "Its computer", Co.computers ? "yes" : "", () => Co.computers.strip(id));
      this.part("files", "Files", a.files.length ? [a.files.slice(0, this.all ? 60 : 4), a.files_total, this.all] : "", () => [h("div", { class: "ms-grid" }, a.files.slice(0, this.all ? 60 : 4).map((f) => Co.chatFile(id, f))), a.files.length > 4 && !this.all && btn(`All ${Math.min(60, a.files_total)} files`, () => { this.all = true; this.draw(); }, { class: "btn--small btn--quiet ms-add" })]);
      this.part("routines", "Routines", [a.routines, a.routines_on], () => [a.routines.length > 0 && !a.routines_on && h("p", { class: "ms-hint" }, "This server does not start routines by itself yet. Run them by hand."), h("ul", { class: "ms-set" }, a.routines.map((r) => row(r.name, [`${days(r.days)} at ${r.at}`, r.enabled && a.routines_on && next(r.next_run), LAST[r.last_status]].filter(Boolean).join(", "), h("span", { class: "ms-set__c" }, may && tool("play", "Run now: " + r.name, (e) => this.run(r, e.currentTarget)), flip("Routine " + r.name, r.enabled, async (v) => { await post(`${path}/routines/${r.id}`, { enabled: v }, "PATCH"); Co.said(`${r.name} is ${v ? "on" : "off"}`); await this.load(); })), () => this.routine(r), r.instruction))), may && btn("New routine", () => newRoutine(this.chat, this), { class: "btn--small btn--quiet ms-add" })]);
      this.part("uses", "May use", [a.uses, this.wide], () => this.wide ? [h("ul", { class: "ms-set" }, a.uses.map((u) => row(u.label, "", flip(u.label, u.on, async (v) => { u.on = v; try { await post(path + "/uses", { uses: a.uses.filter((x) => x.on).map((x) => x.id) }, "PUT"); } catch (e) { u.on = !v; throw e; } Co.said(v ? "Switched on" : "Switched off. It is refused from now on"); })))), btn("Done", () => { this.wide = false; Co.act(() => this.load()); }, { class: "btn--small btn--quiet ms-add" })] : [h("p", { class: "ms-uses" }, and(["Its own files", ...on.map((u) => SHORT[u.id] || u.label.split(",")[0].toLowerCase())])), may && btn("Change", () => { this.wide = true; this.draw(); }, { class: "btn--small btn--quiet ms-add" })]);
      this.part("asks", "Without asking", [a.asks], () => [a.asks.length > 0 && h("ul", { class: "ms-set" }, a.asks.map((k) => row(k.label, k.back, flip(k.label + " without asking", !k.first, async (v) => { await post(path + "/asks", { kind: k.id, first: !v }, "PUT"); Co.said(v ? "It does this without asking" : "It asks you first from now on"); await this.load(); })))), h("p", { class: "ms-hint" }, "Sending, paying, deleting and a new website always ask you.")]);
      this.part("remembers", "Remembers", [a.remembers], () => [a.remembers.length > 0 && h("ul", { class: "ms-mem" }, a.remembers.map((m) => h("li", {}, h("span", {}, m.text), may && tool("close", "Take this out", () => Co.act(async () => { await api(`${path}/remembers/${enc(m.name)}`, { method: "DELETE" }); Co.said("Taken out", { text: "Undo", run: async () => { await post(path + "/remembers", { text: m.text }); await this.load(); } }); await this.load(); this.chat.load(); }))))), may ? this.keep(path) : !a.remembers.length && h("p", { class: "ms-hint" }, "Nothing yet.")]);
      this.part("skills", "Skills", Co.skills ? "yes" : "", () => Co.skills.side(id));
      this.part("end", "", [may], () => h("div", { class: "ms-end" }, link("Team room", "#/team/" + enc(id), "btn btn--small"), may && btn("Remove", () => edit({ ...b, job: a.job }, true), { class: "btn--small btn--quiet btn--bad" })));
      this.done();
    }
    keep(path) {
      const text = h("input", { class: "input", maxlength: 600, "data-k": "keep", placeholder: "We never call before 10", "aria-label": "Something it should remember" });
      return h("form", { class: "ms-keep", onsubmit: (e) => { e.preventDefault(); const t = text.value.trim(); if (!t) return; const back = Co.sent(text); Co.act(async () => { try { await post(path + "/remembers", { text: t }); } catch (x) { back(); throw x; } Co.said("It reads this before every job"); await this.load(); }); } }, text, h("button", { type: "submit", class: "btn" }, "Add"));
    }
    async run(r, b) { b.disabled = true; await Co.act(async () => { await post(`/bots/${enc(this.id)}/routines/${r.id}/run`, {}); Co.said(`${r.name} runs now`); await this.chat.load(); if (narrow()) this.close(); }); b.disabled = false; }
    routine(r) {
      const path = `/bots/${enc(this.id)}/routines/${r.id}`, s = Look.sheet({ title: r.name, body: [h("p", {}, r.instruction), h("p", { class: "mute" }, `${days(r.days)} at ${r.at}, ${r.tz}. ${r.enabled ? r.next_run ? `Next on ${Co.niceDay(Co.iso(Co.stamp(r.next_run)), true)}.` : "" : "Off."}`)],
        actions: [!viewer() && btn("Delete", (e) => { const b = e.currentTarget; if (!b.dataset.sure) { b.dataset.sure = "1"; put(b, "Delete for good?"); return; } Co.act(async () => { await api(path, { method: "DELETE" }); s.close(); Co.said("Routine deleted"); await this.load(); }); }, { class: "btn--bad far" }), btn("Close", () => s.close()), !viewer() && btn("Run now", (e) => { const b = e.currentTarget; s.close(); this.run(r, b); }, { class: "btn--main" })].filter(Boolean) });
    }
    async netie() {
      const v = this.chat.view, [flows, known] = await Promise.all([Co.netie.api("/routines").catch(() => null), Co.netie.api("/known").catch(() => null)]); if (!this.el.isConnected) return; this.now = []; if (!v) { this.part("who", "", ["soon"], () => h("div", { class: "ms-who1" }, Look.face("still", { size: 40 }), h("h2", {}, "Netie"))); this.done(); return; }
      const wait = v.cards.filter((c) => c.state === "ready"), go = (c) => { if (narrow()) this.close(); setTimeout(() => this.chat.talk.show("card-" + c.id), narrow() ? 260 : 0); }, live = known?.items.filter((k) => k.state === "live") || [], personal = Co.edition === "personal", all = v.several && !this.chat.thread;
      if (all) this.part("who", "", [v.people], () => [h("div", { class: "ms-who1" }, h("span", { class: "ms-all" }, icon("helpers")), h("div", {}, h("h2", {}, "Everyone"))), h("p", { class: "ms-job1" }, "These people read this. Netie answers when you name it."), h("ul", { class: "ms-set ms-all__who" }, v.people.map((n) => row(n, "", n === v.me.name && h("small", { class: "mute" }, "You"))))]);
      else this.part("who", "", [v.model_ok], () => [h("div", { class: "ms-who1" }, Look.face("still", { size: 40 }), h("div", {}, h("h2", {}, "Netie"))), h("p", { class: "ms-job1" }, !v.model_ok ? "No AI model is connected, so Netie cannot answer yet. The drafts it makes by rule still work." : personal ? "Plans, writes and keeps things in order for you. It never sends anything by itself." : "Knows your company, prepares work it has seen you do, and leads the helpers. It never sends anything by itself.")]);
      this.part("ready", "Ready for you", wait.length ? wait.map((c) => [c.id, c.title]) : "", () => h("ul", { class: "ms-set" }, wait.map((c) => row(c.title, c.asked_for ? "You asked for it" : "Netie noticed", icon("chev"), () => go(c)))));
      this.part("routines", "Workflows", flows?.workflows.length ? [flows.workflows.map((f) => [f.id, f.name, f.on, f.picture.when])] : "", () => h("ul", { class: "ms-set" }, flows.workflows.map((f) => row(f.name, f.on ? f.picture.when : "Off", flip("Workflow " + f.name, f.on, async (on) => { await Co.netie.post("/workflows/" + f.id, { on }, "PATCH"); Co.said(`${f.name} is ${on ? "on" : "off"}`); }), () => Co.go("netie/work")))));
      if (all) { this.done(); return; }
      this.part("remembers", "Remembers", known ? live.map((k) => k.text) : "", () => live.length ? h("ul", { class: "ms-mem" }, live.slice(-6).reverse().map((k) => h("li", {}, h("span", {}, k.text)))) : h("p", { class: "ms-hint" }, "Nothing yet. Tell it how your company works."));
      this.part("pages", "", ["pages"], () => h("ul", { class: "ms-links" }, Co.netie.pages.map(([k, t]) => h("li", {}, h("a", { href: "#/netie/" + k }, t, icon("chev"))))));
      this.part("private", "Private threads", [v.threads.map((t) => t.id), this.chat.thread], () => [h("ul", { class: "ms-links" }, this.chat.key.startsWith("netie/t/") && h("li", {}, h("a", { href: "#/" + Co.myNetie() }, personal ? "Back to the main chat" : "Back to Netie", icon("chev"))), v.threads.slice(-5).reverse().map((t) => h("li", {}, h("a", { href: "#/messages/netie/t/" + t.id, "aria-current": t.id === this.chat.thread ? "true" : null }, "Private thread, " + Co.niceDay(Co.iso(Co.stamp(t.created_at))), icon("chev"))))), !viewer() && btn("New private thread", () => Co.act(async () => { const t = await Co.netie.post("/threads"); Co.go("messages/netie/t/" + t.id); }), { class: "btn--small btn--quiet ms-add" })]);
      this.done();
    }
  }

  function newRoutine(chat, side) {
    return Co.form({ title: "New routine", intro: "It starts by itself at this time. Anything risky still waits for your yes.", ok: "Make routine", fields: [{ name: "name", label: "Name", required: true, max: 60 }, { name: "instruction", label: "What to do", type: "area", required: true, max: 2000 }, { name: "at", label: "Time", type: "time", value: "08:30", required: true, half: true }, { name: "days", label: "Days", options: [["", "Every day"], ["mon,tue,wed,thu,fri", "Weekdays"], ...Object.entries(DAY)], half: true }],
      submit: async (f) => { await post(`/bots/${enc(chat.id)}/routines`, { ...f, days: f.days ? f.days.split(",") : [], tz: Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Singapore" }); Co.said("Routine made"); side?.want("routines"); await side?.load(); chat.load(); } });
  }
  const edit = (b, bye) => { const f = Co.form({ title: b.name, ok: "Save", values: { name: b.name, job: b.job }, fields: [{ name: "name", label: "Name", required: true, max: 60 }, { name: "job", label: "Its job", type: "area", max: 2000 }], submit: async (v) => { if (Object.keys(v).length) await post("/bots/" + enc(b.id), v, "PATCH"); Co.said("Saved"); await Co.chat.refresh(); },
    remove: { text: "Remove helper", run: async () => { await api("/bots/" + enc(b.id), { method: "DELETE" }); Co.said(`${b.name} was removed. Its chat and files are kept`); await Co.chat.refresh(); }, after: () => Co.go("messages") } }); if (bye) document.querySelector("dialog[open] .btn--bad")?.focus(); return f; };

  /* ---- a new helper: one sentence, then who that would be, then yes ---- */
  let KINDS = null;
  const USES = [["records", "Customers, deals and tasks"], ["figures", "Your company figures"], ["loaded", "The files you loaded in Set up"], ["papers", "Make slides, workbooks and email drafts"], ["plan", "The plan, as proposals"], ["team", "Bring in more helpers for a big job"]];
  async function hire(need = "") {
    KINDS ||= await api("/bots/kinds").catch(() => []); const bots = Co.chat.all();
    const text = h("textarea", { class: "input", rows: 3, maxlength: 600, placeholder: "Someone who chases unpaid invoices every Monday at 9", "aria-label": "What do you need help with?" }), body = h("div", { class: "hire" }), s = Look.sheet({ title: "New helper", wide: true, body }); text.value = need;
    const free = (name) => { let n = 2, out = name; while (bots.some((b) => b.name.toLowerCase() === out.toLowerCase())) out = `${name} ${n++}`; return out; };
    const cuts = Object.keys(Look.CUT), again = () => { body.replaceChildren(h("form", { onsubmit: (e) => { e.preventDefault(); if (text.value.trim()) Co.act(async () => propose(await post("/bots/propose", { need: text.value.trim() }))); } }, h("p", {}, "Say what you need in a sentence."), text, h("div", { class: "box__do" }, btn("Cancel", () => s.close()), h("button", { type: "submit", class: "btn btn--main" }, "Show me who that would be"))), h("h3", {}, "Or take one that is ready"), h("ul", { class: "hire__k" }, KINDS.map((k, i) => h("li", {}, h("button", { type: "button", onclick: () => propose({ kind: k.id, name: free(k.name), job: k.job, uses: k.uses, routines: k.routines, why: "" }) }, Look.who({ face: { outline: cuts[(i * 5) % 12], colour: Look.PAINT[(i * 3) % 10], mark: "" } }, { size: 44, look: "down" }), h("b", {}, k.name), h("small", {}, Co.chat.first(k.job))))))); text.focus(); };
    function propose(p) {
      const name = h("input", { class: "input", value: p.name, maxlength: 60 }), job = h("textarea", { class: "input", rows: 7, maxlength: 2000 }), on = new Set(p.uses), runs = p.routines.map((r) => ({ ...r, enabled: !!r.yours })), tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Singapore"; job.value = p.job;
      const make = async (b) => { b.disabled = true; const got = await Co.act(() => post("/bots", { name: name.value, job: job.value, kind: p.kind || null, uses: [...on], routines: runs.map((r) => ({ name: r.name, instruction: r.instruction, at: r.at, days: r.days, enabled: r.enabled, tz })) })); b.disabled = false; if (!got) return; s.close(); await Co.chat.refresh(); Co.go("messages/" + got.id); Co.said(`${got.name} is here`); };
      body.replaceChildren(...[p.why && h("p", { class: "mute" }, p.why), h("div", { class: "hire__two" }, h("div", {}, h("label", {}, "Name", name), h("label", {}, "Its job", job)), h("div", {}, h("h3", {}, "May use"), h("ul", { class: "ms-set" }, USES.map(([k, t]) => row(t, "", flip(t, on.has(k), (v) => { if (v) on.add(k); else on.delete(k); })))), runs.length > 0 && h("h3", {}, "Routines"), h("ul", { class: "ms-set" }, runs.map((r) => row(r.name, `${days(r.days)} at ${r.at}`, flip("Routine " + r.name, r.enabled, (v) => { r.enabled = v; }), null, r.instruction))))),
        h("div", { class: "box__do" }, btn("Back", again, { class: "btn--quiet far" }), btn("Cancel", () => s.close()), btn("Yes, add this helper", (e) => make(e.currentTarget), { class: "btn--main" }))].filter(Boolean)); name.focus(); name.select();
    }
    again();
  }

  Co.beside = { Side, hire, edit, routine: (chat) => newRoutine(chat), days, since };
})();

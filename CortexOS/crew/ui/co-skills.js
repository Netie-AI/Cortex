"use strict";
/* Skills: one page for how a job is done here, who has it, how it was tried and how it went.
   Pages: #/skills, #/skills/new, #/skills/ready/<name>, #/skills/<id>. Everything goes in as text nodes; nothing here writes markup.

   Shared with the other pages:
     Co.skills.under(space, message)  what stands under a finished job: which skill it used and if it worked, "Do it like this every time", and the one offer
     Co.skills.side(space)            the skills that are on for one helper, for the column beside its chat
     Co.skills.fromJob(space, message)  opens a draft made from that job
   "/" at the start of a message box, or of what a routine should do, finds a skill. */
(() => {
  const { h, btn, link, api } = Co, enc = encodeURIComponent, icon = Look.icon, NS = "http://www.w3.org/2000/svg";
  Look.ICONS.skills = "M5 4.500h10l4 4V19.500H5zM15 4.500v4h4M8 12.500l1.500 1.500 2.500-3M14 12.500h2M8 16.500h8";
  const post = (path, json = {}, method = "POST") => api("/skills" + path, { method, json });
  const detail = async (path, json, method = "POST") => {   /* the server's own words and what a page can do with them */
    const res = await fetch("/crew/skills" + path, { method, headers: { "content-type": "application/json", ...NetieCompany.head() }, body: JSON.stringify(json) }), body = await res.json().catch(() => null);
    if (res.ok) return { ok: true, body }; const d = body?.detail; return { ok: false, status: res.status, message: typeof d === "string" ? d : d?.message || "That did not work. Try again.", ...(typeof d === "object" ? d : {}) };
  };
  const when = (v) => { const d = Co.stamp(v); if (!d) return ""; const n = Co.daysFrom(Co.iso(d)); return n === 0 ? "today" : n === -1 ? "yesterday" : "on " + Co.niceDay(Co.iso(d)); };
  const by = (w) => Co.who(w) || "Somebody", low = (t) => t.charAt(0).toLowerCase() + t.slice(1);
  const face = (x, size = 30) => x.id === "netie" ? Look.face("still", { size: Math.round(size * .86) }) : Look.who(x, { size });
  const HEADS = [["when", "When"], ["needs", "Needs"], ["steps", "Steps"], ["result", "Result"], ["never", "Never"], ["checks", "Check first"], ["second", "A second look"], ["stop", "Stop and ask"], ["missing", "If it is missing"], ["lessons", "Lessons"]];
  const LONG = { what: "What it does, in one line", more: "The rest of the page", when: "When to use it", needs: "What it needs", steps: "Steps", result: "What the result looks like", never: "What never happens", checks: "Checks before it is shown", second: "What the second one looks for", stop: "When to stop and ask", missing: "When something is missing" };
  const HINT = { when: "In which moment somebody should reach for this.", needs: "One line for each thing.", steps: "One step for each line. A word in {curly brackets} is filled in from the request.", result: "One part for each line: its name, a colon, and what is in it.", never: "Hard rules. One for each line.", checks: "Somebody else goes through these before you see the result.", stop: "One line for each case.", missing: "What to do instead of guessing.", second: "The one who made it does not approve it alone." };

  /* ---- the tally: strokes in gates of five, as on a workshop wall. A corrected one is a stroke in amber ---- */
  function tally(marks, most = 30) {
    const shown = marks.slice(-most), gates = Math.ceil(shown.length / 5), W = 27, svg = document.createElementNS(NS, "svg"); svg.setAttribute("class", "sk-tally"); svg.setAttribute("viewBox", `0 0 ${Math.max(gates, 1) * W} 20`); svg.setAttribute("width", Math.max(gates, 1) * W); svg.setAttribute("height", 20); svg.setAttribute("aria-hidden", "true");
    shown.forEach((m, i) => { const x = Math.floor(i / 5) * W, k = i % 5, p = document.createElementNS(NS, "path"); p.setAttribute("d", k < 4 ? `M${x + 3.5 + k * 5} ${2.6 + (k % 2) * .8}L${x + 2.9 + k * 5} ${17.6 - (k % 3) * .6}` : `M${x + .8} 14.800L${x + 22.4} 5`); if (m === "corrected") p.setAttribute("class", "is-off"); svg.append(p); });
    return svg;
  }
  const marksOf = (s) => { const n = s.worked + s.corrected, out = Array(n).fill("worked"); for (let i = 0; i < s.corrected; i++) out[Math.floor((i + .5) * n / s.corrected)] = "corrected"; return out; };
  const went = (s) => s.worked + s.corrected ? `Worked ${s.worked} of ${s.worked + s.corrected}` : s.used ? `Used ${Co.some(s.used, "time")}` : "Not used yet";
  const TRIED = (t) => t.state === "never" ? ["Never tried", "is-ask"] : t.state === "changed" ? ["Changed since it was tried", "is-ask"] : t.good === true ? ["Tried, good", "is-good"] : t.good === false ? ["Tried, not good", "is-bad"] : ["Tried", ""];
  const badge = (t, calm) => { let [text, cls] = TRIED(t); if (calm && t.state === "never") cls = ""; return h("span", { class: "sk-state " + cls }, text); };

  /* ---- words with blanks in them ---- */
  const blank = (text) => String(text || "").split(/(\{[^{}\n]{1,40}\})/g).filter(Boolean).map((b) => /^\{.*\}$/.test(b) ? h("span", { class: "sk-blank", title: "Filled in from the request" }, b.slice(1, -1)) : b);

  /* ---- one skill as a page to read ---- */
  function leaf(p, { helpers = [], odd = [], open } = {}) {
    const isOdd = (t) => odd.some((o) => o === t || o.endsWith(": " + t)), text = (t) => [blank(t), isOdd(t) && h("small", { class: "sk-odd" }, "This line does nothing. A skill cannot give a right.")];
    const part = (key, name, ...kids) => h("section", { class: "sk-part sk-part--" + key }, h("h2", {}, name), h("div", {}, kids));
    const ul = (rows, mark) => h("ul", { class: "sk-ul" }, rows.map((t) => h("li", {}, mark && icon(mark), h("span", {}, text(t)))));
    const make = {
      when: () => h("p", {}, text(p.when)), needs: () => ul(p.needs), steps: () => h("ol", { class: "sk-steps" }, p.steps.map((t) => h("li", {}, h("span", {}, text(t))))),
      result: () => [h("dl", { class: "sk-result" }, p.result.map((t) => { const i = t.indexOf(":"), named = i > 0 && i <= 60; return h("div", {}, h("dt", {}, blank(named ? t.slice(0, i) : t)), named && h("dd", {}, blank(t.slice(i + 1).trim()))); })), p.words > 0 && h("p", { class: "mute small" }, `At most ${p.words} words.`)],
      never: () => ul(p.never.map((t) => t.replace(/^Never\s+(\w)/, (_m, c) => c.toUpperCase())), "close"), checks: () => ul(p.checks, "check"), stop: () => ul(p.stop), missing: () => ul(p.missing),
      second: () => { const who = helpers.find((x) => x.name.toLowerCase() === (p.second_by || "").toLowerCase()); return h("p", { class: "sk-second" }, who && face(who, 26), h("span", {}, h("b", {}, (p.second_by || "Somebody else") + ": "), text(p.second))); },
      lessons: () => h("ol", { class: "sk-lessons" }, [...p.lessons].reverse().map((x) => h("li", {}, h("time", {}, Co.niceDay(x.on)), h("div", {}, h("b", {}, blank(x.rule)), (x.failed || x.cause) && x.failed !== x.rule && h("small", {}, [x.failed, x.cause].filter(Boolean).join(" ")))))),
    };
    return h("article", { class: "sk-leaf" }, HEADS.filter(([k]) => p[k]?.length).map(([k, n]) => part(k, n, make[k]())),
      p.files.length > 0 && part("files", "Files beside it", h("div", { class: "sk-files" }, p.files.map((f) => h("button", { type: "button", class: "ms-chip", onclick: () => Look.sheet({ title: f.name, wide: true, body: h("pre", { class: "sk-pre" }, f.text) }) }, icon("file"), f.name)))),
      p.more && part("more", "And more", h("div", { class: "sk-more" }, (Co.rich || ((t) => h("p", {}, t)))(p.more))), open);
  }

  /* ---- the list ---- */
  let all = null, only = "";
  const FLAG = ["", "Every helper"];
  function row(s, helpers) {
    const who = s.on.map((id) => helpers.find((x) => x.id === id)).filter(Boolean), names = who.map((x) => x.name).join(", ");
    return h("li", {}, h("a", { class: "sk-row", href: "#/skills/" + s.id, "data-row": "", "data-beside": "skills/" + s.id, "data-k": "sk" + s.id },
      h("span", { class: "sk-row__t" }, h("b", { "data-record": s.id }, s.title), h("span", {}, s.what)),
      h("span", { class: "sk-row__w", title: names || null }, who.length ? [who.slice(0, 4).map((x) => face(x, 26)), who.length > 4 && h("small", {}, "+" + (who.length - 4)), h("span", { class: "sr" }, "On for " + names)] : h("small", {}, "On for nobody")),
      h("span", { class: "sk-row__n" }, s.worked + s.corrected > 0 && tally(marksOf(s), 15), h("small", {}, went(s))),
      s.proposal ? h("span", { class: "sk-state is-ask" }, "Needs you") : s.worked > 0 && s.tried.state === "never" ? h("span") : badge(s.tried)));
  }
  function list(el, r) {
    const d = all, q = (r.q.get("q") || "").toLowerCase(), has = r.q.get("for") || "", hit = (s) => (!q || `${s.title} ${s.what} ${s.slug}`.toLowerCase().includes(q)) && (!has || s.on.includes(has));
    if (!d.skills.length) { el.append(Co.head("Skills", "One page for each job that comes back: how your company likes it done.", d.may_change && link("New skill", "#/skills/new", "btn btn--main")), first(d)); return; }
    const rows = d.skills.filter(hit), group = (name, xs, note) => xs.length > 0 && h("section", { class: "part sk-group" }, h("h2", {}, name, h("small", {}, xs.length.toLocaleString("en-GB"))), note && h("p", { class: "mute part__note" }, note), h("ul", { class: "sk-list" }, xs.map((s) => row(s, d.helpers))));
    const ready = d.ready.filter((x) => !x.have && (!q || `${x.title} ${x.what}`.toLowerCase().includes(q)));
    el.append(...[Co.head("Skills", "How your company likes its jobs done.", d.may_change && link("New skill", "#/skills/new", "btn btn--main")),
      h("div", { class: "filters" }, h("div", { class: "grow" }, h("input", { type: "search", "data-k": "sk-q", placeholder: "Find a skill", "aria-label": "Find a skill", value: r.q.get("q") || "", oninput: Co.later((v) => { Co.setQuery({ q: v }); Co.redraw(); }, 120) })),
        h("select", { "aria-label": "Which helper", onchange: (e) => { Co.setQuery({ for: e.target.value }); Co.redraw(); } }, [FLAG, ...d.helpers.map((x) => [x.id, x.name])].map(([k, t]) => h("option", { value: k, selected: k === has }, t)))),
      group("On for somebody", rows.filter((s) => s.on.length && !s.mine)), group("On for nobody yet", rows.filter((s) => !s.on.length && !s.mine)), group("Only yours", rows.filter((s) => s.mine), "Nobody else sees these. They work in your own chats with Netie."),
      !rows.length && h("p", { class: "mute" }, "No skill of yours fits that."), !has && d.may_change && ready.length > 0 && shelf(ready)].filter(Boolean));
  }
  const shelf = (xs, name = "Ready to take") => h("section", { class: "part sk-shelf" }, h("h2", {}, name, h("small", {}, xs.length)), h("p", { class: "mute part__note" }, "Written for small companies, with two examples each. Yours to change once you take one."), h("ul", {}, xs.map((x) => h("li", {}, h("a", { href: "#/skills/ready/" + x.name, "data-row": "" }, h("b", {}, x.title), h("span", {}, x.what))))));
  /* Nothing yet: say it in a sentence, or take a page that is there. */
  function first(d) {
    if (!d.may_change) return h("p", { class: "mute" }, "There are no skills yet. The owner and members can make them.");
    return h("div", {}, h("div", { class: "sk-first" }, h("div", {}, h("h2", {}, "What do you explain again and again?"), h("p", { class: "mute" }, "Say it once, in your own words. You get a page to read and change before anything is kept."), sayIt()),
      h("div", { class: "sk-first__how" }, h("h2", {}, "Or let a good job become one"), h("ol", { class: "sk-steps" }, ["Ask a helper for something, as always.", "When it is right, press \u201cDo it like this every time\u201d under the answer.", "Names, amounts and dates of that job become blanks. You try it and switch it on."].map((t) => h("li", {}, h("span", {}, t)))))), shelf(d.ready));
  }

  /* ---- a new skill: a sentence, a file, or one that is ready. Then the draft, to read and change ---- */
  let draft = null;
  const keepDraft = (d) => { draft = d; if (Co.route().page === "skills" && Co.route().id === "new") Co.redraw(); else Co.go("skills/new"); };
  function sayIt() {
    const text = h("textarea", { class: "input", rows: 3, maxlength: 1000, "data-k": "sk-say", "aria-label": "What should be done, and how you like it", placeholder: "Compare supplier prices each month, in one table, and tell me who is cheapest and why" }), go = h("button", { type: "submit", class: "btn btn--main" }, "Write the page");
    return h("form", { class: "sk-say", onsubmit: (e) => { e.preventDefault(); if (text.value.trim().length < 8) { text.focus(); return; } go.disabled = true; go.textContent = "Writing"; Co.act(async () => keepDraft({ ...(await post("/write", { sentence: text.value })), from: "sentence" })).finally(() => { go.disabled = false; go.textContent = "Write the page"; }); } }, text, go);
  }
  async function bring(files) {
    files = [...files]; if (!files.length) return; let got;
    if (files.length === 1 && !files[0].webkitRelativePath) got = await api(`/skills/read?filename=${enc(files[0].name)}`, { method: "POST", body: files[0], headers: { "content-type": "application/octet-stream" } });
    else got = await post("/read", { files: await Promise.all(files.slice(0, 400).map(async (f) => ({ path: f.webkitRelativePath || f.name, text: /\.(md|txt|csv|json)$/i.test(f.name) && f.size < 60000 ? await f.text() : null }))) });
    if (got.length === 1) { keepDraft({ ...got[0], from: "file" }); return; }
    const s = Look.sheet({ title: `${got.length} skills are in there`, body: h("ul", { class: "sk-pick" }, got.map((g) => h("li", {}, h("button", { type: "button", onclick: () => { s.close(); keepDraft({ ...g, from: "file" }); } }, h("b", {}, g.parts.title), h("span", {}, g.parts.what))))) });
  }
  function makePage(el) {
    if (draft) { draftPage(el); return; }
    const one = h("input", { type: "file", accept: ".md,.zip,.skill", hidden: true, onchange: () => { Co.act(() => bring(one.files)); } }), dir = h("input", { type: "file", webkitdirectory: true, multiple: true, hidden: true, onchange: () => { Co.act(() => bring(dir.files)); } });
    const drop = h("div", { class: "sk-drop", ondragover: (e) => { e.preventDefault(); drop.classList.add("is-over"); }, ondragleave: () => drop.classList.remove("is-over"), ondrop: (e) => { e.preventDefault(); drop.classList.remove("is-over"); Co.act(() => bring(e.dataTransfer.files)); } }, h("h2", {}, "Bring one in"), h("p", { class: "mute" }, "A SKILL.md, a zip or a folder in the open Agent Skills format. You read all of it first. Scripts in it are left out and never run."), h("div", { class: "acts" }, btn("Choose a file", () => one.click()), btn("Choose a folder", () => dir.click(), { class: "btn--quiet" })), h("p", { class: "mute small sk-drop__or" }, "Or drop it here."), one, dir);
    el.append(Co.head("New skill", "Nothing is kept before you say so, and it is on for nobody until you switch it on."), h("div", { class: "sk-first" }, h("div", {}, h("h2", {}, "Say it in a sentence"), h("p", { class: "mute" }, "What should be done, and how you like it."), sayIt()), drop), all?.ready ? shelf(all.ready.filter((x) => !x.have), "Or start from one that is ready") : "");
  }
  const WROTE = { model: "Netie wrote this from what you gave it. Read it once and change what is not right.", rules: "Written by fixed rules, without an AI model. Read it once and put it in your own words.", file: "This is all of what was in the file." };
  function draftPage(el) {
    const d = draft, form = editor(d.parts, { helpers: all?.helpers || [] }), err = h("p", { class: "err", role: "alert" }), save = btn(d.mine ? "Keep it, only for me" : "Keep it", () => go(), { class: "btn--main" });
    async function go(anyway) {
      save.disabled = true; err.textContent = ""; const got = await detail("/new", { parts: form.read(), from: d.from, mine: !!d.mine, ...(d.job ? { job: d.job } : {}), ...(anyway ? { anyway: true } : {}) }).catch(() => ({ message: "Netie did not answer. Nothing was kept yet." })); save.disabled = false;
      if (got.ok) { draft = null; all = null; Co.skills.changed(); Co.said("Kept. Try it before you switch it on"); Co.go("skills/" + got.body.id); return; }
      err.replaceChildren(got.message + " ", got.left ? h("button", { type: "button", class: "plain", onclick: () => go(true) }, "Keep it like this anyway") : "");
    }
    el.append(...[Co.head("Read it before you keep it", WROTE[d.written] || "", btn("Throw it away", () => { draft = null; Co.redraw(); }, { class: "btn--quiet" })),
      d.mine && h("p", { class: "sk-note" }, icon("vault"), "That job was in a chat only you see, so this skill is yours alone. You can share it later."),
      d.blanks?.length > 0 && h("section", { class: "sk-became" }, h("h2", {}, "What belonged to that one job is a blank now"), h("ul", {}, d.blanks.map((b) => h("li", {}, h("s", {}, b.was), icon("move"), h("span", { class: "sk-blank" }, b.name))))),
      d.odd?.length > 0 && h("section", { class: "sk-note is-ask" }, icon("care"), h("div", {}, h("b", {}, "These lines ask for a right. A skill cannot give one, so they do nothing and no helper reads them."), h("ul", {}, d.odd.map((t) => h("li", {}, t))))),
      d.left_out?.length > 0 && h("details", { class: "sk-left", open: d.left_out.length < 6 || null }, h("summary", {}, `${Co.some(d.left_out.length, "thing")} left out`), h("ul", {}, d.left_out.map((x) => h("li", {}, h("b", {}, x.name), " ", h("span", { class: "mute" }, x.why))))),
      form.el, h("div", { class: "sk-foot" }, err, save)].filter(Boolean));
  }

  /* ---- the page as a form. The same places, so nothing has to be looked for ---- */
  function editor(p, { helpers = [], clash = {} } = {}) {
    const fields = {}, grow = (t) => { t.style.height = "auto"; t.style.height = t.scrollHeight + 2 + "px"; };
    const put = (key, el) => { fields[key] = el; el.dataset.k = "sk-f-" + key; return el; };
    const area = (key, value, rows = 1) => { const t = put(key, h("textarea", { class: "input", rows, "aria-label": LONG[key] || key, value, oninput: () => grow(t) })); let wide = 0; new ResizeObserver(() => { if (t.offsetWidth !== wide) { wide = t.offsetWidth; grow(t); } }).observe(t); return t; };
    const field = (key, name, ctl) => h("section", { class: "sk-part" + (clash[key] ? " is-clash" : "") }, h("h2", {}, name), h("div", {}, ctl, HINT[key] && h("small", { class: "mute" }, HINT[key]), clash[key] && h("div", { class: "sk-theirs" }, h("small", {}, `${clash[key].by} wrote:`), h("p", {}, clash[key].text || "(nothing)"), btn("Take that", () => { fields[key].value = clash[key].text; grow(fields[key]); }, { class: "btn--small" }))));
    const files = p.files.map((f) => ({ ...f })), box = h("div", { class: "sk-files" }), pick = h("input", { type: "file", multiple: true, accept: ".md,.txt,.csv,.json", hidden: true, onchange: () => Co.act(async () => { for (const f of pick.files) files.push({ name: f.name, text: await f.text() }); pick.value = ""; drawFiles(); }) });
    const drawFiles = () => box.replaceChildren(...files.map((f, i) => h("button", { type: "button", class: "ms-chip", title: "Take it out", onclick: () => { files.splice(i, 1); drawFiles(); } }, icon("file"), f.name, icon("close"))), btn("Add a text file", () => pick.click(), { class: "btn--small btn--quiet" })); drawFiles();
    const lessons = p.lessons.map((x) => ({ ...x })), lbox = h("ul", { class: "sk-ul" }), drawLessons = () => lbox.replaceChildren(...lessons.map((x, i) => h("li", {}, h("span", {}, x.rule), h("button", { type: "button", class: "icon", "aria-label": "Take this lesson out", onclick: () => { lessons.splice(i, 1); drawLessons(); } }, icon("close"))))); drawLessons();
    const lines = (v) => v.join("\n"), uses = new Set(p.uses), kinds = all?.kinds || KINDS;
    const el = h("div", { class: "sk-leaf sk-leaf--form" }, field("title", "Name", put("title", h("input", { class: "input", maxlength: 60, value: p.title, "aria-label": "Name" }))), field("what", "In one line", area("what", p.what)),
      field("when", "When", area("when", p.when)), field("needs", "Needs", area("needs", lines(p.needs))), field("steps", "Steps", area("steps", lines(p.steps), 3)), field("result", "Result", area("result", lines(p.result), 2)), field("words", "At most", h("span", { class: "sk-words" }, put("words", h("input", { class: "input", type: "number", min: 0, max: 5000, value: p.words || "", "aria-label": "At most this many words" })), " words")),
      field("never", "Never", area("never", lines(p.never))), field("checks", "Check first", area("checks", lines(p.checks))),
      field("second", "A second look", [h("select", { class: "input", "aria-label": "Who takes a second look" }, [["", "Anybody but the one who made it"], ...helpers.filter((x) => x.id !== "netie").map((x) => [x.name, x.name])].map(([k, t]) => h("option", { value: k, selected: k.toLowerCase() === (p.second_by || "").toLowerCase() }, t))), area("second", p.second)].map((x, i) => i ? x : put("second_by", x))),
      field("stop", "Stop and ask", area("stop", lines(p.stop))), field("missing", "If it is missing", area("missing", lines(p.missing))), lessons.length > 0 && field("lessons", "Lessons", lbox), field("files", "Files beside it", [box, pick]), (p.more || clash.more) && field("more", "And more", area("more", p.more, 4)),
      field("uses", "May need", h("div", { class: "sk-uses" }, Object.entries(kinds).map(([k, t]) => h("label", {}, h("input", { type: "checkbox", class: "check", checked: uses.has(k), onchange: (e) => { if (e.target.checked) uses.add(k); else uses.delete(k); } }), t)))));
    const read = () => { const list_ = (k) => fields[k].value.split("\n").map((t) => t.trim()).filter(Boolean), out = { ...p, uses: [...uses], files, lessons, words: Number(fields.words.value) || 0 }; for (const k of ["title", "what", "when", "second", "second_by"]) out[k] = fields[k].value.trim(); for (const k of ["needs", "steps", "result", "never", "checks", "stop", "missing"]) out[k] = list_(k); if (fields.more) out.more = fields.more.value; return out; };
    return { el, read };
  }
  const KINDS = { records: "Customers, deals and tasks", figures: "Your company figures", loaded: "The files you loaded in Set up", papers: "Make slides, workbooks and email drafts", mail: "Read mail and draft replies, never send", docs: "Docs, as suggestions", web: "Open web pages" };

  /* ---- one skill ---- */
  let one = null, editing = null, tryWith = "", busy = new Map();
  const changedParts = (a, b) => Object.fromEntries(Object.keys(b).filter((k) => JSON.stringify(a[k]) !== JSON.stringify(b[k])).map((k) => [k, b[k]]));
  const asText = (v) => Array.isArray(v) ? v.map((x) => typeof x === "string" ? x : x.rule || x.name).join("\n") : String(v ?? "");
  async function save(form, base) {
    const parts = changedParts(base.parts, form.read()); if (!Object.keys(parts).length) { editing = null; Co.redraw(); return; }
    const got = await detail("/" + base.id, { version: base.version, parts }, "PATCH");
    if (got.ok) { one = got.body.helpers ? got.body : { ...one, ...got.body }; editing = null; await load(base.id); Co.redraw(); Co.said(got.body.others.length ? "Saved, together with what somebody else changed" : "Saved. The one before is one press away"); return; }
    if (got.clash) { editing = { base: { ...base, parts: got.now, version: got.version }, start: { ...got.now, ...parts }, clash: Object.fromEntries(got.clash.map((k) => [k, { by: by(got.by), text: asText(got.now[k]) }])), say: got.message }; Co.redraw(); return; }
    throw new Co.Fail(got.message, got.status);
  }
  const load = async (id) => { one = await api("/skills/" + enc(id)); };

  function skillPage(el, r) {
    const s = one, p = s.parts, can = s.may_change, old = s.before;
    if (editing) {
      const form = editor(editing.start || s.parts, { helpers: s.helpers.length > 1 ? s.helpers : all?.helpers || [], clash: editing.clash || {} }), b = btn("Save", async () => { b.disabled = true; await Co.act(() => save(form, editing.base)); b.disabled = false; }, { class: "btn--main" });
      el.append(Co.head("Change " + p.title, "The page as it is now is kept, and one press brings it back.", btn("Cancel", () => { editing = null; Co.redraw(); }, { class: "btn--quiet" })), editing.say ? h("p", { class: "sk-note is-ask", role: "alert" }, icon("care"), editing.say + " Both are here: keep yours or take the other, then save again.") : "", form.el, h("div", { class: "sk-foot" }, b)); return;
    }
    const undo = () => Co.act(async () => { const got = await post(`/${s.id}/undo`, { version: s.version }); await load(got.id); Co.redraw(); Co.said(`Version ${old.version} is back`, { text: "Undo", run: async () => { await post(`/${s.id}/undo`, { version: one.version }); await load(s.id); Co.redraw(); } }); });
    const menu = () => [{ text: "Download as SKILL.md", icon: "down", run: () => { location.href = `/crew/skills/${s.id}/file`; } }, s.mine && can && { text: "Share with the company", icon: "share", run: () => share(s) }, { text: "Older versions", icon: "clock", run: () => versions(s) }, can && "-", can && { text: "Put it away", icon: "bin", bad: true, run: () => Co.act(async () => { await api("/skills/" + s.id, { method: "DELETE" }); all = null; Co.go("skills"); Co.said(`${p.title} is put away`, { text: "Undo", run: async () => { await post(`/${s.id}/back`); all = null; Co.go("skills/" + s.id); } }); }) }].filter(Boolean);
    el.append(...[h("header", { class: "head sk-head" }, h("div", {}, h("h1", { "data-record": s.id }, p.title), h("p", { class: "lead" }, blank(p.what))), h("div", { class: "acts" }, can && btn("Change", () => { editing = { base: s }; Co.redraw(); document.getElementById("page").scrollTop = 0; }), h("button", { type: "button", class: "icon more", "aria-label": "More", "aria-haspopup": "menu", onclick: (e) => Look.menu(e.currentTarget, menu()) }, icon("more")))),
      h("p", { class: "sk-line" }, badge(s.tried), h("span", {}, `Version ${s.version}, ${s.version === 1 ? "made" : "changed"} by ${low(by(s.changed_by)) === "you" ? "you" : by(s.changed_by)} ${when(s.changed_at)}`), s.mine && h("span", {}, "Only you see it"), can && old && h("button", { type: "button", class: "plain", onclick: undo }, `Put version ${old.version} back`)),
      h("div", { class: "sk-one" }, h("div", {}, s.proposals.map((x) => proposal(s, x)), leaf(p, { helpers: all?.helpers || s.helpers, odd: s.odd }), trySection(s, can)), h("aside", { class: "sk-side" }, whoHas(s, can), h("section", { class: "part" }, h("h2", {}, "How it went"), s.marks.length ? [tally(s.marks), h("p", { class: "mute small" }, `${went(s)}${s.corrected ? `. ${Co.some(s.corrected, "time")} it had to be corrected` : ""}.`)] : h("p", { class: "mute small" }, s.used ? `Used ${Co.some(s.used, "time")}. Say under an answer if it worked.` : "Not used in real work yet."))))].filter(Boolean));
    if (r.q.get("at") === "try") requestAnimationFrame(() => el.querySelector(".sk-try")?.scrollIntoView({ block: "start" }));
  }

  /* who has it: a switch each, and what is missing said before the press */
  function whoHas(s, can) {
    const flip = (x) => { const t = h("input", { type: "checkbox", class: "flip", role: "switch", checked: x.on, disabled: !can, "aria-label": `${s.parts.title} for ${x.name}`, onchange: () => Co.act(async () => { const want = t.checked, got = await detail(`/${s.id}/on`, { helper: x.id, on: want, knows_missing: want ? x.missing : [] }, "PUT"); if (!got.ok) { t.checked = !want; throw new Co.Fail(got.message, got.status); } x.on = want; Co.skills.changed(); all = null; Co.said(want ? `On for ${x.name}. It opens the page before such a job` : `Off for ${x.name}`); }) }); return t; };
    return h("section", { class: "part" }, h("h2", {}, "Who has it"), s.tried.state !== "tried" && can && h("p", { class: "mute small" }, "Try it first. Then you know what you switch on."), h("ul", { class: "sk-who" }, s.helpers.map((x) => h("li", {}, h("label", {}, face(x, 32), h("span", {}, h("b", {}, x.name), x.missing.length > 0 && h("small", { class: "ask-ink" }, "Stays without: " + x.missing.map(low).join("; "))), flip(x))))));
  }

  /* a change somebody proposes: what failed, why, and the rule. A person puts it in better words and says yes */
  function proposal(s, x) {
    const was = s.parts.lessons.length, lesson = x.parts.lessons.length > was || x.parts.lessons.some((l) => !s.parts.lessons.some((m) => m.rule === l.rule)) ? x.parts.lessons.at(-1) : null, can = s.may_change;
    const say = (yes, more = {}) => Co.act(async () => { await post(`/${s.id}/proposals/${x.id}`, { yes, ...more }); await load(s.id); all = null; Co.redraw(); Co.said(yes ? "It is on the page now. Try it beside the one before" : "Left as it is"); });
    if (!lesson) { const ch = Object.keys(x.parts).filter((k) => JSON.stringify(x.parts[k]) !== JSON.stringify(s.parts[k]) && HINT[k]); return h("section", { class: "sk-ask" }, h("h2", {}, `${by(x.by)} proposes a change`), h("p", {}, x.why), ch.map((k) => h("div", { class: "sk-pair" }, h("div", {}, h("small", {}, LONG[k] + ", now"), h("p", {}, asText(s.parts[k]) || "(nothing)")), h("div", {}, h("small", {}, "Proposed"), h("p", {}, asText(x.parts[k]))))), can && h("div", { class: "acts" }, btn("Yes, change it", () => say(true), { class: "btn--main" }), s.examples.length > 0 && btn("Try it first", () => begin(s, s.examples[0], { proposal: x.id, beside: true })), btn("No", () => say(false), { class: "btn--quiet" }))); }
    const f = {}, inp = (k, name, v, ph) => h("label", {}, h("span", {}, name), f[k] = h("textarea", { class: "input", rows: 1, maxlength: 300, value: v || "", placeholder: ph || "", "data-k": `sk-l-${x.id}-${k}`, disabled: !can })), ask = x.example && !x.example.job && x.example.ask;
    return h("section", { class: "sk-ask" }, h("h2", {}, "A lesson from the last time"), h("p", { class: "mute" }, "It had to be corrected. Put it in your own words, then it stands on the page."), h("div", { class: "sk-lesson" }, inp("failed", "What failed", lesson.failed), inp("cause", "Why", lesson.cause, "Not known yet"), inp("rule", "The rule from now on", lesson.rule)), x.example && h("p", { class: "mute small" }, ask ? ["An example comes with it, with made-up names: ", h("q", {}, ask.length > 140 ? ask.slice(0, 137) + "..." : ask)] : "That job becomes an example, so you see if the rule holds."),
      can && h("div", { class: "acts" }, btn("Keep the lesson", () => say(true, { lesson: { failed: f.failed.value, cause: f.cause.value, rule: f.rule.value } }), { class: "btn--main" }), btn("No, leave it out", () => say(false), { class: "btn--quiet" })));
  }

  /* ---- try it ---- */
  function begin(s, example, more = {}) {
    return Co.act(async () => { const got = await post(`/${s.id}/try`, { example_id: example.id, helper: tryWith || s.on[0] || "netie", ...more }); busy.set(example.id, got.tries); watch(s.id, example.id); Co.redraw(); });
  }
  async function watch(id, eid) {
    const ids = busy.get(eid); if (!ids) return; let open = false;
    for (const t of ids) { let got; try { got = await api("/skills/tries/" + t); } catch { open = true; continue; } if (got.state === "running") { open = true; const line = document.querySelector(`[data-try="${t}"]`); if (line) line.replaceChildren(h("span", {}, got.doing || "Working"), got.steps?.length ? h("small", {}, got.steps.at(-1).text) : ""); } }
    if (open) { setTimeout(() => watch(id, eid), 900); return; }
    busy.delete(eid); all = null; if (one?.id === id && Co.route().id === id) { await load(id).catch(() => {}); if (!editing) Co.redraw(); }
  }
  function trySection(s, can) {
    const who = all?.helpers?.length ? s.helpers : s.helpers, now = who.find((x) => x.id === (tryWith || s.on[0] || "netie")) || who[0];
    return h("section", { class: "part sk-try" }, h("div", { class: "sk-try__h" }, h("div", {}, h("h2", {}, "Try it"), h("p", { class: "mute" }, "The real helper does the job. Whatever would change something is held back and shown to you.")),
      can && who.length > 1 && h("button", { type: "button", class: "btn", "aria-haspopup": "menu", onclick: (e) => Look.menu(e.currentTarget, who.map((x) => ({ text: x.name, icon: face(x, 20), on: x.id === now.id, run: () => { tryWith = x.id; Co.redraw(); } })), { title: "Who does the try" }) }, face(now, 22), now.name, icon("chev"))),
      s.examples.length === 0 && h("p", { class: "mute" }, "No example yet. Write one request it should handle well."),
      h("ul", { class: "sk-ex" }, s.examples.map((e) => example(s, e, can))), can && s.examples.length < 8 && btn(s.examples.length === 1 ? "Add a second example" : "Add an example", () => addExample(s), { class: "btn--small btn--quiet" }));
  }
  function example(s, e, can) {
    const ids = busy.get(e.id), runs = s.tries.filter((t) => t.example_id === e.id), job = e.job, ago = runs[0] && runs.every((t) => t.version !== s.version && !t.proposal);
    return h("li", { class: "sk-ex__i" }, h("header", {}, h("div", {}, h("b", {}, e.title), h("p", {}, job ? (job.space_id ? "The request as it stands in that chat." : "From a chat you cannot open.") : e.ask), (e.files.length > 0 || e.expect?.has?.length || e.expect?.not?.length) && h("p", { class: "sk-files" }, e.files.map((f) => h("button", { type: "button", class: "ms-chip", onclick: () => Look.sheet({ title: f.name, wide: true, body: h("pre", { class: "sk-pre" }, f.text) }) }, icon("file"), f.name)), e.expect?.has?.length > 0 && h("small", {}, "Must say: " + e.expect.has.join(", ")), e.expect?.not?.length > 0 && h("small", {}, "Must not say: " + e.expect.not.join(", ")))),
      can && h("div", { class: "acts" }, ids ? btn("Stop", () => Co.act(async () => { for (const t of ids) await post(`/tries/${t}/stop`); }), { class: "btn--small" }) : [s.before && btn("Old beside new", () => begin(s, e, { beside: true }), { class: "btn--small" }), btn(runs.length ? "Try again" : "Try it", () => begin(s, e), { class: "btn--small" + (runs.length ? "" : " btn--main"), disabled: job && !job.space_id })], h("button", { type: "button", class: "icon", "aria-label": "Take this example out", title: "Take this example out", onclick: () => Co.act(async () => { await api(`/skills/${s.id}/examples/${e.id}`, { method: "DELETE" }); await load(s.id); Co.redraw(); }) }, icon("close")))),
      ids ? h("div", { class: "sk-runs" + (ids.length > 1 ? " is-two" : "") }, ids.map((t) => h("div", { class: "sk-run is-busy" }, Look.face("thinking", { size: 22 }), h("p", { role: "status", "data-try": t }, "Getting ready"))))
        : runs.length > 0 && [ago && h("p", { class: "sk-note is-ask" }, icon("clock"), "This is how an older version did it."), h("div", { class: "sk-runs" + (runs.length > 1 ? " is-two" : "") }, runs.map((t) => run(s, t, runs, can)))]);
  }
  const words = (t) => (Co.rich || ((x) => h("p", {}, x)))(String(t).replace(/^#{1,6}\s+(.+)$/gm, "\n**$1**\n"));
  function run(s, t, runs, can) {
    const off = t.look && (t.look.problem || t.look.wrong.length), name = t.proposal ? "As proposed" : t.version === s.version ? `Version ${t.version}, now` : `Version ${t.version}, before`, bad = t.checks?.filter((c) => !c.ok) || [], sum = t.state === "done" ? (bad.length ? `${bad.length} of ${t.checks.length} checks did not pass` : t.look?.problem ? "Nobody else checked it" : off ? "The second look found something" : "All checks passed") : { stopped: "Stopped", failed: "Not finished", broken: "Broke off when the server restarted" }[t.state] || t.state;
    const thumb = (v, label, ic) => h("button", { type: "button", class: "btn btn--small" + (t.thumb === v ? " is-on" : ""), "aria-pressed": String(t.thumb === v), onclick: () => Co.act(async () => { const got = await post(`/tries/${t.id}/thumb`, { good: t.thumb === v ? null : v }); t.thumb = got.thumb; await load(s.id); all = null; Co.redraw(); }) }, icon(ic), label);
    return h("article", { class: "sk-run" + (bad.length || off || t.state !== "done" ? " is-off" : "") }, h("header", {}, h("h3", {}, runs.length > 1 ? name : sum), runs.length > 1 && h("p", {}, sum), h("small", { class: "mute" }, [t.who && `By ${t.who}`, when(t.at), t.seconds && `${t.seconds < 1 ? "under a second" : Math.round(t.seconds) + " s"}`, t.tokens && `${t.tokens.toLocaleString("en-GB")} tokens`].filter(Boolean).join(", "))),
      t.problem && h("p", { class: "sk-note is-ask" }, t.problem), t.note && h("p", { class: "mute small" }, t.note),
      t.checks?.length > 0 && h("ul", { class: "sk-checks" }, t.checks.map((c) => h("li", { class: c.ok ? null : "is-bad" }, icon(c.ok ? "check" : "cross"), h("span", {}, h("span", { class: "sr" }, c.ok ? "Passed: " : "Did not pass: "), c.text, c.more?.length > 0 && h("small", {}, c.more.join(", "))))),
        t.look && h("li", { class: off ? "is-bad" : null }, icon(off ? "cross" : "check"), h("span", {}, t.look.problem || `Second look by ${t.look.by}: ${t.look.passed} of ${t.look.asked}`, t.look.wrong.map((w) => h("small", {}, `${w.what} ${w.why}`))))),
      t.text && h("div", { class: "sk-text", tabindex: "0", role: "region", "aria-label": "The result" }, words(t.text)), t.files?.map((f) => h("div", { class: "sk-held" }, h("h4", {}, icon("file"), "Would have saved ", h("b", {}, f.name)), h("pre", { class: "sk-pre" }, f.text.slice(0, 1500)))),
      t.held?.map((x) => h("div", { class: "sk-held" }, h("h4", {}, "Would have ", h("b", {}, x.would)), h("dl", {}, x.shows.map((d) => h("div", {}, h("dt", {}, d.label), h("dd", {}, d.text)))))),
      t.steps?.length > 0 && h("details", {}, h("summary", {}, Co.some(t.steps.length, "step")), h("ul", { class: "ms-did" }, t.steps.map((x) => h("li", { class: x.ok ? null : "is-bad" }, icon(x.ok ? "check" : "cross"), h("span", {}, x.text, x.why && h("small", {}, x.why)))))),
      can && t.state === "done" && h("footer", {}, thumb(true, "Good", "thumb"), thumb(false, "Not good", "cross")));
  }
  const addExample = (s) => Co.form({ title: "An example", intro: "A request as somebody would write it. With text of its own it is tried on that alone.", ok: "Add it", fields: [{ name: "title", label: "Name", max: 80, placeholder: "A customer who asks for two things" }, { name: "ask", label: "What you ask for", type: "area", required: true, max: 4000 }, { name: "text", label: "Text or table to work on", hint: "May stay empty. Then the helper's own files are used, as a copy.", type: "area", max: 60000 }, { name: "has", label: "The result must say", half: true, max: 200 }, { name: "not", label: "It must not say", half: true, max: 200 }],
    submit: async (f) => { const split = (v) => (v || "").split(",").map((x) => x.trim()).filter(Boolean); one = { ...one, ...(await post(`/${s.id}/examples`, { title: f.title, ask: f.ask, files: f.text ? [{ name: f.text.includes(",") && f.text.includes("\n") ? "table.csv" : "text.txt", text: f.text }] : [], expect: { has: split(f.has), not: split(f.not) } })) }; Co.redraw(); } });

  /* ---- share, and older versions ---- */
  function share(s) {
    const err = h("p", { class: "err", role: "alert" }), b = btn("Share exactly this", () => go(), { class: "btn--main" }), box = Look.sheet({ title: `Everybody will see ${s.parts.title}`, wide: true, body: [h("p", { class: "mute" }, "This page and the files beside it go to the whole company. Your examples, tries and older versions stay behind."), h("div", { class: "sk-peek" }, leaf(s.parts)), err], actions: [btn("Cancel", () => box.close()), b] });
    async function go(anyway) { const got = await detail(`/${s.id}/share`, { version: s.version, ...(anyway ? { anyway: true } : {}) }); if (got.ok) { box.close(); all = null; Co.go("skills/" + got.body.id); Co.said("Shared. It is on for nobody yet"); return; } err.replaceChildren(got.message + " ", got.left ? h("button", { type: "button", class: "plain", onclick: () => go(true) }, "Share it with these names") : ""); }
  }
  function versions(s) {
    const view = h("div", { class: "sk-peek" }), box = Look.sheet({ title: "Older versions", wide: true, body: [h("ul", { class: "sk-vers" }, s.versions.map((v) => h("li", {}, h("button", { type: "button", onclick: () => Co.act(async () => { const got = await api(`/skills/${s.id}/versions/${v.version}`); view.replaceChildren(leaf(got.parts)); }) }, h("b", {}, "Version " + v.version), h("span", {}, `${v.why}, ${by(v.by)}, ${when(v.at)}`)), v.version !== s.version && s.may_change && btn("Put it back", () => Co.act(async () => { await post(`/${s.id}/versions/${v.version}`, { version: s.version }); box.close(); await load(s.id); Co.redraw(); Co.said(`Version ${v.version} is back`); }), { class: "btn--small" })))), view] });
  }

  /* ---- a ready-made one, to read before it is taken ---- */
  function readyPage(el, d) {
    const take = btn("Take it", () => Co.act(async () => { take.disabled = true; const got = await post("/ready/" + d.name); all = null; Co.go("skills/" + got.id); Co.said("It is yours now. Try it, then switch it on"); }), { class: "btn--main" });
    el.append(Co.head(d.parts.title, d.parts.what, take), h("div", { class: "sk-one" }, leaf(d.parts), h("aside", { class: "sk-side" }, d.needs.length > 0 && h("section", { class: "part" }, h("h2", {}, "A helper may need"), h("ul", { class: "sk-ul" }, d.needs.map((t) => h("li", {}, h("span", {}, t))))), h("section", { class: "part" }, h("h2", {}, "Comes with two examples"), h("ul", { class: "sk-ul" }, d.examples.map((e) => h("li", {}, h("span", {}, h("b", {}, e.title), h("small", {}, e.ask)))))))));
  }

  Co.page("skills", { title: "Skills", icon: "skills",
    async render(el, r, fresh) {
      if (!all || !r.id || fresh) all = await api("/skills/all"); const id = r.id;
      if (id && id !== "new" && !id.startsWith("ready/")) { if (one?.id !== id) editing = null; await load(id); for (const x of one.running || []) { const t = one.tries.find((y) => y.id === x.id); if (t && !busy.has(t.example_id)) { busy.set(t.example_id, one.running.map((y) => y.id)); watch(id, t.example_id); } } }
      if (id.startsWith("ready/")) this.ready = await api("/skills/ready/" + enc(id.slice(6))); this.draw(el, r);
    },
    draw(el, r) { if (!r.id) list(el, r); else if (r.id === "new") makePage(el); else if (r.id.startsWith("ready/")) readyPage(el, this.ready); else skillPage(el, r); },
    keys(e) { if (e.key === "/" && !Co.route().id) { document.querySelector('[data-k="sk-q"]')?.focus(); return true; } return false; } });
  Look.command(async (q) => { if (!q) return []; try { const got = await api(`/skills/find?q=${enc(q)}`); return got.items.slice(0, 4).map((s) => ({ name: s.title, more: s.what, kind: "Skill", go: () => Co.go("skills/" + s.id) })); } catch { return []; } });

  /* ---- under a finished job ---- */
  const ROOMS = new Map();
  function look(space) {
    const room = ROOMS.get(space); if (!room || room.timer) return; room.timer = setTimeout(async () => { room.timer = 0; try { room.data = await api("/skills/in/" + enc(space)); } catch { return; } for (const [id, el] of room.els) if (el.isConnected || !room.seen?.has(id)) fillUnder(space, id, el); room.seen = new Set(room.els.keys()); }, 90);
  }
  function under(space, id) { if (!space || !id) return null; let room = ROOMS.get(space); if (!room) ROOMS.set(space, room = { els: new Map(), data: null, timer: 0 }); const el = h("div", { class: "sk-under" }); room.els.set(id, el); if (room.data) fillUnder(space, id, el); look(space); return el; }
  function fillUnder(space, id, el) {
    const d = ROOMS.get(space).data, uses = d.uses[id] || [], offer = d.offer?.message_id === id, was = JSON.stringify([uses, offer, d.makes.includes(id)]); if (el.dataset.was === was) return; el.dataset.was = was; const again = () => { ROOMS.get(space).data && look(space); };
    const judge = (u, verdict, words_) => Co.act(async () => { const got = await post("/used/" + u.id, { verdict, words: words_ || "" }); if (got.proposal) Co.said("Noted. A lesson is ready for you to read", { text: "Read it", run: () => Co.go("skills/" + got.skill_id) }); again(); });
    const correct = (u) => Co.form({ title: "What had to be corrected?", intro: "Netie proposes a lesson from it. The skill changes only when you say yes.", ok: "Note it", fields: [{ name: "words", label: "In your own words", type: "area", max: 600, placeholder: "It took the price of last year" }], submit: async (f) => { await judge(u, "corrected", f.words); } });
    el.replaceChildren(...[...uses.map((u) => h("p", { class: "sk-used" }, icon("skills"), h("span", {}, "Done with ", u.there ? link(u.title, "#/skills/" + u.skill_id) : h("b", {}, u.title), u.looked && !u.looked.problem ? `. ${u.looked.by.charAt(0).toUpperCase() + u.looked.by.slice(1)} looked at it: ${u.looked.passed} of ${u.looked.asked}` : u.needs_look ? h("em", {}, u.looked?.problem ? ". " + u.looked.problem : ". Nobody else checked it, and this skill asks for that") : ""),
      d.may_change && h("span", { class: "sk-used__b" }, h("button", { type: "button", class: "plain" + (u.verdict === "worked" ? " is-on" : ""), "aria-pressed": String(u.verdict === "worked"), onclick: () => judge(u, u.verdict === "worked" ? "" : "worked") }, "Worked"), h("button", { type: "button", class: "plain" + (u.verdict === "corrected" ? " is-on" : ""), "aria-pressed": String(u.verdict === "corrected"), onclick: () => u.verdict === "corrected" ? judge(u, "") : correct(u) }, "Had to be corrected")))),
      offer && h("p", { class: "sk-offer" }, h("span", {}, "You liked this kind of job twice. Keep it as a skill?"), btn("Show me", () => fromJob(space, id), { class: "btn--small" }), btn("No", () => Co.act(async () => { await post("/offer", { space_id: space, kind: d.offer.kind }); again(); }), { class: "btn--small btn--quiet" })),
      !offer && !uses.length && d.makes.includes(id) && h("button", { type: "button", class: "sk-again", onclick: async (e) => { const b = e.currentTarget; b.disabled = true; b.lastChild.textContent = "Reading what was done"; await fromJob(space, id); b.disabled = false; b.lastChild.textContent = "Do it like this every time"; } }, icon("skills"), h("span", {}, "Do it like this every time"))].filter(Boolean));
  }
  const fromJob = (space, id) => Co.act(async () => { const got = await post("/from-job", { space_id: space, message_id: id }); keepDraft({ ...got, from: "job" }); });

  /* beside a helper's chat */
  function side(space) {
    const el = h("div", { class: "sk-beside" }); api("/skills/all").then((d) => { const on = d.skills.filter((s) => s.on.includes(space)); el.replaceChildren(on.length ? h("ul", { class: "ms-links" }, on.slice(0, 8).map((s) => h("li", {}, h("a", { href: "#/skills/" + s.id }, s.title, icon("chev"))))) : h("p", { class: "ms-hint" }, "None yet. Press \u201cDo it like this every time\u201d under a good answer."), link(on.length > 8 ? `All ${on.length} skills` : "All skills", "#/skills?for=" + enc(space), "btn btn--small btn--quiet ms-add")); }, () => {}); return el;
  }

  /* ---- "/" in a message box ---- */
  const BOXES = '[data-k="ms-say"], [data-k="room-say"], [data-k="dock-say"], textarea[name="instruction"]'; let slash = null, asked = 0;
  const spaceOf = (t) => { if (t.dataset.k === "ms-say") return Co.route().id.split("/")[0]; if (t.name === "instruction") return Co.route().page === "messages" ? Co.route().id.split("/")[0] : ""; const m = /^netie\/t\/([^/]+)/.exec(Co.route().id); return t.dataset.k === "room-say" && m ? m[1] : "netie"; };
  function shut() { asked++; slash?.el.remove(); if (slash) { slash.at.removeAttribute("aria-activedescendant"); slash = null; } }   /* an answer that is still on its way opens nothing any more */
  async function offerSlash(t) {
    const m = /^\/([a-z0-9-]*)$/i.exec(t.value); if (!m || t.selectionStart !== t.value.length) { shut(); return; } const me = ++asked, word = m[1].toLowerCase(); let got; try { got = await api(`/skills/find?q=${enc(m[1])}&space=${enc(spaceOf(t))}`); } catch { return; }
    if (me !== asked || t.value !== m[0] || !t.isConnected) return; const items = [...got.items, ...(Co.say?.can(t) || []).filter((x) => x.title.toLowerCase().split(" ").some((w) => w.startsWith(m[1].toLowerCase()))).map((x) => ({ ...x, on: true, blanks: [] }))];
    if (!items.length) { shut(); return; }
    const key = (s) => s.slug || s.title, same = slash && slash.at === t && slash.items.length === items.length && slash.items.every((s, i) => key(s) === key(items[i]));
    if (same) { slash.word = word; return; }   /* a later letter of the same list must not reset the arrow */
    const keep = slash?.at === t ? key(slash.items[slash.n] || {}) : "", n = Math.max(0, items.findIndex((s) => key(s) === keep));
    shut();   /* and what this chat can do besides (co-say.js) */
    const pick = (s) => { if (s.run) { shut(); s.run(); return; } t.value = `/${s.slug} `; shut(); t.focus(); t.dispatchEvent(new Event("input", { bubbles: true })); };
    const el = h("div", { class: "sk-slash glass", role: "listbox", id: "sk-slash", "aria-label": "What this chat can do" }, items.map((s, i) => h("button", { type: "button", role: "option", id: "sk-slash-" + i, tabindex: "-1", "aria-selected": String(i === n), class: s.on ? null : "is-out", onpointerdown: (e) => { e.preventDefault(); pick(s); } }, s.icon && icon(s.icon), h("b", {}, s.title), h("small", {}, s.on ? s.what : "Not switched on here"), s.on && s.blanks.length > 0 && h("small", { class: "sk-slash__b" }, "Say: " + s.blanks.slice(0, 4).join(", ")))));
    (t.closest("dialog") || document.body).append(el); const r = t.getBoundingClientRect(), up = r.top > innerHeight / 2; Object.assign(el.style, { left: Math.max(8, Math.min(r.left - 6, innerWidth - el.offsetWidth - 8)) + "px", top: (up ? Math.max(8, r.top - el.offsetHeight - 10) : r.bottom + 8) + "px" }); slash = { el, at: t, items, n, pick, word }; t.setAttribute("aria-activedescendant", "sk-slash-" + n);
  }
  document.addEventListener("input", (e) => { if (e.target.matches?.(BOXES)) offerSlash(e.target); });
  document.addEventListener("focusout", (e) => { if (slash?.at === e.target) setTimeout(() => { if (document.activeElement !== slash?.at) shut(); }, 120); });
  addEventListener("hashchange", shut);
  document.addEventListener("keydown", (e) => {
    if (!slash || e.target !== slash.at || e.isComposing) return; const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (step) { const all_ = [...slash.el.children]; all_[slash.n].setAttribute("aria-selected", "false"); slash.n = (slash.n + step + all_.length) % all_.length; all_[slash.n].setAttribute("aria-selected", "true"); const opt = all_[slash.n], box = slash.el.getBoundingClientRect(), r = opt.getBoundingClientRect(); if (r.bottom > box.bottom) slash.el.scrollTop += r.bottom - box.bottom; else if (r.top < box.top) slash.el.scrollTop -= box.top - r.top; slash.at.setAttribute("aria-activedescendant", "sk-slash-" + slash.n); }
    else if (e.key === "Enter" || e.key === "Tab") {
      /* The list may still be the one of the first letters. Then it is what was typed since that counts. The arrow stays if that line still matches. */
      const word = slash.at.value.slice(1).toLowerCase(), match = (x) => [x.slug || "", ...x.title.toLowerCase().split(" ")].some((w) => w.startsWith(word));
      const one = match(slash.items[slash.n] || {}) ? slash.items[slash.n] : slash.items.find(match); if (!one) { shut(); return; } slash.pick(one);
    } else if (e.key === "Escape") shut(); else return;
    e.preventDefault(); e.stopPropagation();
  }, true);

  Co.skills = { under, side, fromJob, changed: () => { for (const s of ROOMS.keys()) look(s); }, tally };
})();

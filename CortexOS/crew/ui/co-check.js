"use strict";
/* Check one by one. One thing on the screen: what it is, the result as large as it needs, and what a yes does. The rest is folded
   until somebody asks. The list is Home's own (Co.home.list); the server says everything about one thing (/check/one) and names
   the call it has always had, and this page makes that call. Each press says which look it belongs to, so a yes counts only for
   what was on the screen. Page: #/check, #/check?at=<ref>, #/check/all. Co.check.peek(el, ref) draws a thing small, for Home. */
(() => {
  const { h, btn, link, api } = Co, enc = encodeURIComponent, icon = Look.icon;
  Object.assign(Look.ICONS, { check1: "M4.500 5.500h15v13h-15zM8.500 12l2.500 2.500 4.500-5", later: "M12 4.500a7.500 7.500 0 1 0 0 15 7.500 7.500 0 0 0 0-15M12 8v4.200l2.800 1.600", side: "M4 5.500h16v13H4zM14.500 5.500v13" });
  const $ = (id) => document.getElementById(id), some = Co.some, who = (w) => Co.who(w) || "Somebody", bare = (w) => String(w || "").replace(/^helper:/, "");
  const when = (t) => { const d = typeof t === "number" ? new Date(t * 1000) : Co.stamp(t); if (!d || isNaN(d)) return ""; const n = Co.daysFrom(Co.iso(d)), hm = /^\d{4}-\d\d-\d\d$/.test(t) ? "" : Co.clock(d); return [n === 0 ? "today" : n === -1 ? "yesterday" : Co.niceDay(Co.iso(d)), hm].filter(Boolean).join(", "); };
  const nice = (v) => /^-?\d{4,}(\.\d+)?$/.test(v) ? String(v).replace(/^-?\d+/, (n) => Number(n).toLocaleString("en-GB")) : v, isNum = (v) => /^-?[\d,]+(\.\d+)?%?$/.test(String(v).trim());
  const cap = (s) => s ? s.charAt(0).toUpperCase() + s.slice(1).replace(/_/g, " ") : "";
  /* The other part's chips when they are here, a plain link when not. */
  const KIN = [[/^customers\/(A-\d+)$/, "accounts/"], [/^docs\/([0-9a-f]{12})$/, "docs/"], [/^tables\/([a-z0-9]+)$/i, "tables/"], [/^numbers\?figure=([\w-]+)$/, "figures/"], [/^flows\/([0-9a-f]+)$/, "flows/"], [/^apps\/([0-9a-f]+)$/, "apps/"], [/^skills\/([\w-]+)$/, "skills/"], [/^mail\/(\d+)$/, "mail/"], [/^messages\/([0-9a-f]{12})$/, "chats/"]];
  function chip(text, go) { const kin = Co.chip && KIN.map(([re, k]) => { const m = re.exec(go || ""); return m && k + m[1]; }).find(Boolean); return kin ? Co.chip(kin, { label: text }) : go ? link(text, "#/" + go) : h("span", {}, text); }
  const words = (text, outside) => Co.linked ? Co.linked(text, outside ? { from: "outside" } : {}) : text;

  /* ---- the result, one drawing for each form ---- */
  function table(columns, rows, { most = 40, ticks, label = "Table" } = {}) {
    const nums = columns.map((_, i) => rows.some((r) => r[i]) && rows.every((r) => !r[i] || isNum(r[i]))), body = h("tbody"), box = h("div", { class: "ck-table", tabindex: "0", role: "region", "aria-label": label }, h("table", { class: "grid" }, h("thead", {}, h("tr", {}, ticks && h("th", { class: "ck-tick" }, h("span", { class: "sr" }, "Take along")), columns.map((c, i) => h("th", { class: nums[i] ? "num" : null }, cap(c))))), body)); let shown = 0;
    const more = h("button", { type: "button", class: "plain small", hidden: true, onclick: () => add() });
    const add = () => { body.append(...rows.slice(shown, shown + most).map((r, k) => h("tr", {}, ticks && h("td", { class: "ck-tick" }, ticks(shown + k)), r.map((v, i) => h("td", { class: nums[i] ? "num" : null }, nice(v)))))); shown = Math.min(rows.length, shown + most); most = 200; more.hidden = shown >= rows.length; more.textContent = `Show ${some(rows.length - shown, "more row", "more rows")}`; };
    add(); return [box, more];
  }
  const tick = (cur, id, label) => h("input", { type: "checkbox", class: "check", checked: !cur.off.has(id), "aria-label": label, onchange: (e) => { if (e.target.checked) cur.off.delete(id); else cur.off.add(id); e.target.closest(".ck-item, tr")?.classList.toggle("is-off", !e.target.checked); cur.picked?.(); } });
  const FORM = {
    rows(p, cur) { return [p.title && h("h3", {}, p.title), table(p.columns, p.rows, { ticks: p.pick && cur && p.rows.length > 1 ? (i) => tick(cur, i, "Take " + (p.rows[i][0] || "this row") + " along") : null, label: p.title }), p.file && fileLine(p.file)]; },
    fields(p) { return [p.title && h("h3", {}, p.title), p.to && h("p", { class: "ck-to" }, p.to), h("dl", { class: "ck-fields" }, p.fields.map((f) => h("div", {}, h("dt", {}, f.name), h("dd", {}, words(f.text, !!p.to), f.note && h("small", {}, f.note))))), p.screen && h("details", { class: "ck-screen" }, h("summary", {}, "See the page"), h("img", { src: p.screen, alt: "The page on the computer now", loading: "lazy", onerror: (e) => e.target.replaceWith(h("p", { class: "mute" }, "The picture of the page is not there now.")) }))]; },
    text(p) {
      let t = p.md ? Co.rich(p.text) : words(p.text); if (p.marks?.length) t = lit(p.text, p.marks);
      return [p.title && h("h3", {}, p.title), h("div", { class: "ck-text" + (p.md ? " is-md" : "") }, t), p.cut && h("p", { class: "mute small" }, "This is the first part. Open its own page for all of it.")];
    },
    letter(p) {
      const line = (k, v) => v && h("p", {}, h("span", {}, k), h("b", {}, v)), size = (n) => n ? ` (${n < 1048576 ? Math.max(1, Math.round(n / 1024)) + " KB" : (n / 1048576).toFixed(1) + " MB"})` : "";
      return [p.title && h("h3", {}, p.title), p.warn?.length > 0 && h("div", { class: "ck-warn", role: "note" }, p.warn.map((w) => h("p", {}, w))), h("article", { class: "ck-letter" + (p.came ? " is-came" : "") }, h("header", {}, line("From", p.from), !p.came && h("p", {}, h("span", {}, "To"), h("b", { class: p.to ? null : "ask-ink" }, p.to || "Nobody yet")), line("Copy to", p.cc), line("Subject", p.subject)), h("div", {}, words(p.body, p.came)), p.quote && h("details", {}, h("summary", {}, "The mail below it"), h("div", {}, p.quote)), p.files?.length > 0 && h("footer", {}, icon("file"), p.files.map((f) => f.name + size(f.size)).join(", "))), p.file && fileLine(p.file)];
    },
    changes(p, cur) {
      return [h("div", { class: "ck-items" }, p.items.map((x) => h("section", { class: "ck-item" + (x.gone ? " is-gone" : "") }, h("header", {}, p.pick && cur && p.items.length > 1 && !x.gone && tick(cur, x.id, "Take " + (x.name || "the new row") + " along"), h("h3", {}, x.new ? "New: " + (x.name || x.cells[0]?.after || "row") : x.name), x.new && !p.pick && h("small", {}, "New")),
        h("dl", {}, x.cells.map((c) => h("div", {}, h("dt", {}, c.name), h("dd", {}, !x.new && (c.before ? h("del", {}, c.before) : h("span", { class: "ck-none" }, "empty")), !x.new && h("span", { class: "ck-to-is", "aria-hidden": "true" }, icon("move")), h("ins", {}, c.after || "empty"), c.moved && h("small", { class: "ask-ink" }, `It is ${c.now || "empty"} now, so it stays`)))))))) ];
    },
    words(p, cur) {   /* changes that stand one below the other read as one place in the doc: the lines between them are there once */
      const many = p.items.length > 1, xs = p.items.map((x, i) => { const next = p.items[i + 1], was = p.items[i - 1]; return x.head ? x : { ...x, above: was && (x.above === was.gone || x.above === was.above) ? "" : x.above, below: next && next.below === x.below ? "" : x.below }; });
      return [h("div", { class: "ck-doc" + (p.pick && cur && many ? " has-ticks" : "") }, xs.map((x) => h("section", { class: "ck-item" + (x.lost ? " is-gone" : "") }, p.pick && cur && many && !x.lost && h("header", {}, tick(cur, x.id, "Take this change along")), h("div", { class: "ck-lines" }, x.above && (x.head ? h("h3", {}, x.above) : h("p", { class: "ck-near" }, x.above)), x.gone && h("p", { class: "ck-gone" }, h("span", { class: "sr" }, "Goes: "), differ(x.gone, x.new, true)), x.new && h("p", { class: "ck-new" }, h("span", { class: "sr" }, "Comes: "), differ(x.new, x.gone)), x.below && h("p", { class: "ck-near" }, x.below)))))];
    },
    steps(p) { return [p.title && h("h3", {}, p.title), h(p.numbered ? "ol" : "ul", { class: "ck-steps" + (p.numbered ? "" : " is-plain") }, p.lines.map((t) => h("li", {}, t)))]; },
    flow(p) { return [Co.netie?.drawn ? Co.netie.drawn.steps(p) : h("ol", { class: "ck-steps" }, p.nodes.map((n) => h("li", {}, n.text))), h("p", { class: "ck-when" }, p.when)]; },
    slides(p) {
      const drawn = () => Co.netie?.drawn ? Co.netie.drawn.slides({ slides: p.slides }) : h("ol", { class: "ck-steps" }, p.slides.map((s) => h("li", {}, s.title)));
      if (!p.file?.picture) return [drawn()]; const n = p.slides.length; let at = 0; const box = h("div", { class: "ck-deck" }), img = h("img", { alt: "" }), say = h("span", { role: "status" });
      const go = (to) => { at = (to + n) % n; img.alt = `Slide ${at + 1}: ${p.slides[at].title}`; img.src = `${p.file.picture}?n=${at}`; say.textContent = `${at + 1} of ${n}`; };
      img.addEventListener("error", () => { box.replaceChildren(drawn()); }, { once: true }); box.append(img, h("div", { class: "ck-deck__do" }, btn("Back", () => go(at - 1), { class: "btn--small" }), say, btn("Next", () => go(at + 1), { class: "btn--small" }))); go(0); return [box, fileLine(p.file)];
    },
    page(p) { const frame = h("iframe", { class: "ck-frame", src: p.src, title: `${p.title}, as it will look`, sandbox: "allow-scripts allow-forms allow-modals", referrerpolicy: "no-referrer" }); return [h("div", { class: "switch only-wide ck-size", role: "group", "aria-label": "Size" }, [["", "On a screen"], ["phone", "On a phone"]].map(([v, t]) => h("button", { type: "button", "aria-pressed": String(!v), onclick: (e) => { frame.dataset.size = v; for (const b of e.target.parentNode.children) b.setAttribute("aria-pressed", String(b === e.target)); } }, t))), frame]; },
    /* ---- a job (check_job.py), in the words and the shapes of its own page ---- */
    asked(p) {   /* three lines of it, in any script; how many that is only the page knows */
      const q = p.text && h("blockquote", { class: "ck-asked is-cut" }, p.text), all = h("button", { type: "button", class: "plain small", hidden: true, onclick: () => { q.classList.remove("is-cut"); all.remove(); } }, "Show all of it");
      if (q) requestAnimationFrame(() => { all.hidden = q.scrollHeight <= q.clientHeight + 2; }); return [q, all, p.files.length > 0 && h("p", { class: "mute small ck-with" }, icon("clip"), " ", and(p.files))];
    },
    race(p) { return [h("p", { class: "jb-race__w" }, h("b", {}, `${p.tried} tried. ${p.who ? p.who + " was picked. " : ""}`), p.why)]; },
    checked(p) { return [Co.jobs.kit.checks(p.looked && { state: "passed", looked: p.looked }, p.back, p.last)]; },
    odd(p) { return [Co.jobs.kit.odd(p, p.step && h("p", { class: "jb-odd__s" }, h("b", {}, p.step)))]; },
    broke(p) { return p.lines.map((x) => h("p", { class: "ck-broke" }, x.text, x.of && h("small", {}, x.of))); },
    /* What stands in one box runs side by side; a thread leads to what comes after it. */
    plan(p) {
      const K = Co.jobs.kit, li = (s) => h("li", {}, p.race ? h("span", { class: "q__i" }, icon("trail")) : K.face(s.who, 32, "still", "down"), h("div", {}, h("b", {}, s.title), h("small", {}, p.race ? "Two or three try" : s.who.name), s.brief && s.brief !== s.title && h("p", {}, s.brief)));
      return [h("div", { class: "ck-plan" }, K.waves(p.steps).flatMap((w, i) => [i > 0 && h("i", { "aria-hidden": "true" }), h("ul", { "aria-label": i ? "Then" : "First" }, w.map(li))]))];
    },
    /* The files themselves, in the viewer of the job page. Its code comes later than this page; without it there are the names. */
    files(p) {
      const box = h("div", { class: "ck-files" }, Look.skeleton(4)), names = () => box.replaceChildren(...p.files.map((f) => fileLine({ name: f.name, url: f.url || `/crew/bots/${enc(p.room)}/file?path=${enc(f.path)}` })));
      Promise.resolve(Co.load?.("jobs")).then(() => { const paper = new Co.jobs.kit.Paper(null); paper.put(p.room, p.files, p.at); box.replaceChildren(paper.el); }).catch(names); return [box];
    },
    film(p) { return [h("video", { class: "ck-film", src: p.src, poster: p.still || null, controls: true, playsinline: true, preload: "metadata", "aria-label": p.title })]; },
  };
  const fileLine = (f) => h("p", { class: "ck-file" }, icon("file"), h("a", { href: f.url, download: f.name }, f.name));
  function lit(text, marks) { const out = []; let rest = String(text); while (rest) { const hits = marks.map((m) => [rest.toLowerCase().indexOf(m.toLowerCase()), m.length]).filter(([i, n]) => i >= 0 && n); if (!hits.length) { out.push(rest); break; } const [i, n] = hits.sort((a, b) => a[0] - b[0])[0]; out.push(rest.slice(0, i), h("mark", {}, rest.slice(i, i + n))); rest = rest.slice(i + n); } return out; }
  /* The words that differ stand out in both lines; what is the same stays quiet. */
  function differ(mine, other) {
    if (!other) return mine; const a = String(mine).split(/(\s+)/), b = String(other).split(/(\s+)/); if (a.length > 400 || b.length > 400) return mine; let i = 0, j = 0; while (i < a.length && a[i] === b[i]) i++; while (j < a.length - i && j < b.length - i && a[a.length - 1 - j] === b[b.length - 1 - j]) j++;
    const mid = a.slice(i, a.length - j).join(""); return [a.slice(0, i).join(""), mid && h("b", {}, mid), a.slice(a.length - j).join("")];
  }
  const drawn = (ps, cur, say_ = "") => ps.map((p) => { let kids; try { kids = (FORM[p.form] || FORM.text)(cur !== undefined && p.title && say_.toLowerCase().includes(p.title.toLowerCase()) ? { ...p, title: "" } : p, cur); } catch (e) { console.warn("check: a result could not be drawn", e); kids = [h("p", { class: "mute" }, "This cannot be shown here just now. Open its own page to see it.")]; } return h("div", { class: "ck-piece ck-piece--" + p.form }, kids, p.note && h("p", { class: "mute small ck-note" }, p.note)); });

  /* ---- the details ---- */
  const copy = (text) => h("button", { type: "button", class: "btn btn--small", onclick: () => Co.act(async () => { await navigator.clipboard.writeText(text); Co.said("Copied"); }) }, "Copy");
  function number(n) {
    const dates = [n.as_of && `Data as of ${when(n.as_of)}`, n.read_at && `${n.when === "now" ? "read" : "asked"} ${when(n.read_at)}`].filter(Boolean).join(", ");
    return h("section", { class: "ck-num" }, h("h4", {}, n.go ? chip(n.title, n.go) : n.url && /^https?:\/\//.test(n.url) ? h("a", { href: n.url, target: "_blank", rel: "noopener noreferrer nofollow", referrerpolicy: "no-referrer" }, n.title) : n.title), dates && h("p", { class: "mute small" }, cap(dates) + "."), n.question && n.question !== n.title && h("p", { class: "small" }, "What it counts: ", n.question), n.answer && !n.rows.length && h("p", {}, n.answer),
      n.rows.length > 0 && table(n.columns, n.rows, { most: 6, label: n.title }), n.total > n.rows.length && n.rows.length > 0 && h("p", { class: "mute small" }, `${n.rows.length.toLocaleString("en-GB")} of ${some(n.total, "row")} are here.`), n.notes.map((t) => h("p", { class: "ck-odd small" }, t)),
      n.sql && h("details", { class: "ck-sql" }, h("summary", {}, "The query, as DMS gave it"), h("pre", { tabindex: "0" }, n.sql), copy(n.sql)));
  }
  const step = (s) => h("li", { class: s.ok ? s.soon ? "is-soon" : null : "is-bad" }, s.soon ? h("i", { "aria-hidden": "true" }) : icon(s.ok ? "check" : "cross"), h("div", {}, h("span", { class: "sr" }, s.soon ? "Not yet: " : s.ok ? "Done: " : "Not done: "), s.text, s.read.length > 0 && h("small", {}, s.read.map((r, i) => [i > 0 && ", ", chip(r.text, r.go)])), s.made.length > 0 && h("small", {}, "Made " + s.made.join(", ")), s.why && h("small", {}, s.why)), s.at && h("time", {}, typeof s.at === "number" ? Co.clock(new Date(s.at * 1000)) : Co.clock(Co.stamp(s.at))));
  function model(m) { return !m ? null : m.names.length ? `${m.names.join(" and ")}${m.calls ? `, asked ${some(m.calls, "time")}` : ""}.` : m.known ? "None. It was worked out by fixed rules from your own data." : null; }
  function asked(l) {
    const a = l.asked; if (!a) return null;
    const by = a.outside ? `${a.outside}, from outside` : a.itself ? (a.itself === "Netie" ? "Nobody. Netie prepared it by itself" : `Nobody. It runs by itself: ${a.itself}`) : a.who ? who(a.who === "person" ? "me" : a.who) : "";
    return [by && h("p", {}, h("b", {}, by), a.at && h("span", { class: "mute" }, `, ${when(a.at)}`)), a.words && h("blockquote", {}, words(a.words, !!a.outside))];
  }
  /* What is not there is not shown as an empty place: it is said, in words, under "What is not known". */
  function details(l, open, flip) {
    const part = (key, title, body, n) => body && h("details", { class: "ck-part", open: open.has(key) || null, ontoggle: (e) => flip(key, e.target.open) }, h("summary", { "data-k": "ck-" + key }, title, n ? h("small", {}, n) : null, icon("chev")), h("div", { class: "ck-part__b" }, body));
    const said = model(l.model), src = l.numbers.length, off = [!src && l.rests !== false && l.unknown.length === 0 && "No figure was read for this."].filter(Boolean);
    return [
      l.why && h("p", { class: "ck-why" }, h("span", {}, `Why ${bare(l.who) || "it"} wants this: `), words(l.why)),
      part("numbers", "Where the numbers come from", src > 0 && l.numbers.map(number), src), part("steps", "What was done", l.steps.length > 0 && [l.left > 0 && h("p", { class: "mute small" }, `The last ${l.steps.length} of ${l.steps.length + l.left} steps.`), h("ol", { class: "ck-did" }, l.steps.map(step))], l.steps.length),
      part("asked", "Who asked", asked(l)), part("changed", "What changed", l.changed.length > 0 && h("ul", { class: "ck-list" }, l.changed.map((t) => h("li", {}, t))), l.changed.length || 0), part("model", "Which AI model", said && h("p", {}, said)),
      l.links.length > 0 && h("p", { class: "ck-links" }, l.links.map((x) => chip(x.text, x.go))), (l.unknown.length > 0 || off.length > 0) && h("div", { class: "ck-unknown" }, h("h3", {}, "What is not known"), h("ul", { class: "ck-list" }, [...l.unknown, ...off].map((t) => h("li", {}, t)))),
    ].filter(Boolean);
  }

  /* ---- the session: Home's list, gone through once ---- */
  let S = null, ui = null, poll = 0, busy = false, armed = "", turn = 0;
  const OPEN = "netie:check-open", kept = () => { try { return new Set(JSON.parse(localStorage.getItem(OPEN) || "[]")); } catch { return new Set(); } };
  const open_ = kept(), flip = (key, on) => { if (open_.has(key) === on) return; if (on) open_.add(key); else open_.delete(key); try { localStorage.setItem(OPEN, JSON.stringify([...open_])); } catch { /* only remembered where that is allowed */ } };
  const entry = (x) => ({ id: x.id, ref: x.ref || "", x, state: "", look: null, off: new Set(), note: "", words: "" });
  async function build(fresh, last = () => true) {
    /* What Netie has ready comes with its first word after the page was loaded: waited for a moment, so that the count is right from the start. */
    for (let n = 0; n < 24 && Co.netie && !Look.ready.heard; n++) await new Promise((r) => setTimeout(r, 50)); Look.ready.heard = true;
    const xs = await Co.home.list(), company = NetieCompany.head()["x-netie-company"] || ""; if (!last()) return;
    if (!S || fresh || S.company !== company) S = { list: [], at: 0, beyond: 0, company, began: new Date().toISOString(), before: [] };
    /* A job has another name on the list for each state, so its result comes again after its plan was answered here. While it is not answered it keeps its place. */
    const here = cur(), known = new Map(S.list.map((e) => [e.id, e])), open = new Map(S.list.filter((e) => e.ref && !e.state).map((e) => [e.ref, e])), now = new Set(xs.map((x) => x.id));
    for (const x of xs) { const e = known.get(x.id) || open.get(x.ref); if (!e) S.list.push(entry(x)); else { e.id = x.id; e.x = x; if (e.state === "gone" && !e.look?.over) e.state = ""; } }
    /* what somebody else answered meanwhile is not waiting any more; what was answered here stays, for the end */
    S.list = S.list.filter((e) => e.state || now.has(e.id) || e === here); S.beyond = xs.beyond || 0; S.lost = xs.lost || []; S.at = Math.max(0, S.list.indexOf(here));
  }
  const cur = () => S?.list[S.at], waits = () => S.list.filter((e) => !e.state), total = () => S.list.length + S.beyond;
  const placed = (ref) => { const i = S.list.findIndex((e) => e.ref === ref && !e.state); return i < 0 ? S.list.findIndex((e) => e.ref === ref) : i; };
  function seek(from, by) { const n = S.list.length; for (let k = 0, i = from; k < n; k++, i = (i + by + n) % n) if (!S.list[i].state) return i; return -1; }
  async function load(e, { again } = {}) {
    if (!e.ref) { e.look = { ref: "", plain: true, say: e.x.title, state: "waiting" }; return e.look; }
    if (!again && e.ahead && Date.now() - e.aheadAt < 15000) { e.look = await e.ahead; e.ahead = null; } else e.look = await api("/check/one?ref=" + enc(e.ref));
    return e.look;
  }
  function ahead() { const i = seek((S.at + 1) % S.list.length, 1), e = S.list[i]; if (e && e !== cur() && e.ref && !e.ahead) { e.aheadAt = Date.now(); e.ahead = api("/check/one?ref=" + enc(e.ref)); e.ahead.catch(() => { e.ahead = null; }); } }

  /* ---- drawing ---- */
  const face = (l, x) => { const w = l?.who || "", b = Co.isHelper(w) && Co.home.helper(bare(w)); if (l && w === "Netie" && l.kind !== "run") return Look.face("ready", { size: 30 }); if (b) return Look.who(b, { size: 32, state: "waiting" }); try { return typeof x.who === "function" ? x.who() : x.who; } catch { return h("span", { class: "q__i" }, icon("check1")); } };
  const and = (xs) => Co.jobs.kit.and(xs);
  /* Several who did it: their faces and their names. */
  function team(l) {
    const xs = [...new Map(l.team.map((w) => [w.id || w.name, w])).values()], some_ = xs.length > 3 ? 2 : 3;
    return [h("span", { class: "jb-faces", "aria-hidden": "true" }, xs.slice(0, some_).map((w) => Co.jobs.kit.face(w, 32, "still", "down"))), and([...xs.slice(0, some_).map((w) => w.name), ...(xs.length > some_ ? [`${xs.length - some_} more`] : [])])];
  }
  function frame() {
    ui = { top: h("header", { class: "ck-top" }), main: h("section", { class: "ck-main", tabindex: "-1", "aria-live": "polite" }), side: h("aside", { class: "ck-side", "aria-label": "Details" }), foot: h("footer", { class: "ck-do" }), last: h("p", { class: "ck-last", role: "status", hidden: true }) };
    ui.root = h("div", { class: "ck" }, ui.top, ui.last, h("div", { class: "ck-body" }, ui.main, ui.side), ui.foot); return ui.root;
  }
  function top() {
    const n = total(), done = S.list.filter((e) => e.state && e.state !== "later").length;
    ui.top.replaceChildren(link("Home", "#/today", "ck-home"), h("div", { class: "ck-count", role: "status" }, h("b", {}, `${Math.min(S.at + 1, n).toLocaleString("en-GB")} of ${n.toLocaleString("en-GB")}`), h("i", { class: "ck-line", "aria-hidden": "true" }, h("i", { style: `width:${n ? 100 * done / n : 100}%` }))), h("div", { class: "ck-top__do" }, h("button", { type: "button", class: "icon", "aria-label": "The one before (K)", title: "The one before (K)", onclick: () => walk(-1) }, icon("back")), h("button", { type: "button", class: "icon ck-next", "aria-label": "The next one (J)", title: "The next one (J)", onclick: () => walk(1) }, icon("back")), link("The whole list", "#/check/all", "btn btn--small")));
  }
  const loading = () => { ui.drawn = null; ui.main.replaceChildren(Look.skeleton(4)); ui.side.replaceChildren(); ui.foot.replaceChildren(); };
  async function show(i, { note = "", again = false, way = 1 } = {}) {
    if (i < 0) return finish(); ui.end = false; ui.root.classList.remove("is-end"); S.at = i; armed = ""; const e = cur(), me = ui, was = again && !note && ui.drawn === e ? e.look : null; e.note = note || e.note; top(); if (!e.look || again || !e.look.plain) { const t = setTimeout(() => { if (ui === me && cur() === e && !e.look) loading(); }, 160); let l; try { l = await load(e, { again }); } catch (x) { clearTimeout(t); if (ui !== me || cur() !== e) return; ui.drawn = null; ui.main.replaceChildren(h("div", { class: "blank" }, h("h2", {}, x.status === 0 ? "No connection" : "This could not be read just now"), h("p", { class: "mute" }, x.message), btn("Try again", () => show(S.at, { again: true }), { class: "btn--main" }))); ui.side.replaceChildren(); foot(e, null); return; } clearTimeout(t); if (ui !== me || cur() !== e) return; if (l.state === "over") e.state = "gone"; if (was?.seal && was.seal === l.seal && was.state === l.state) { look(); return; } /* read again and the same: what is on the screen stays, with its line and its place */ }
    draw(e, way); history.replaceState(null, "", "#/check" + (e.ref ? "?at=" + enc(e.ref) : "")); ahead(); look();
  }
  function draw(e, way = 1) {
    const l = e.look, x = e.x; ui.drawn = e; e.at_ = performance.now(); top(); ui.root.dataset.kind = l.kind || "plain"; ui.root.classList.toggle("is-over", l.state === "over");
    const by = l.team?.length ? team(l) : [face(l, x), l.kind === "task" || l.kind === "deal" ? x.line || "Your own work" : l.asked?.outside || who(l.who || x.title)];
    const body = h("div", { class: "ck-in" }, h("div", { class: "ck-who" }, by[0], h("p", {}, h("b", {}, by[1]), l.at && h("span", {}, when(l.at))), l.job && Co.jobs.state(l.job)), h("h1", { "data-record": "" }, l.say || x.title), e.note && h("p", { class: "ck-say", role: "alert" }, e.note));
    if (l.state === "over") body.append(h("p", { class: "ck-over" }, l.over));
    else if (l.plain) { const v = h("div", { class: "ck-plain pre__b" }); try { x.view(v); } catch { v.append(h("p", { class: "mute" }, "This cannot be shown here just now. Open its own page to see it.")); } body.append(v); }
    else { if (l.asks.length) body.append(...l.asks.map((a) => choice(e, a))); body.append(...drawn(l.result, l.yes?.pick ? e : null, l.say)); if (l.beside.length) body.append(h("div", { class: "ck-beside" }, drawn(l.beside))); if (l.choices) { const c = options(e, l.choices); if (c) body.append(c); } }
    ui.main.replaceChildren(body); ui.main.scrollTop = 0; if (!Look.calm()) body.animate([{ opacity: 0, transform: `translateX(${18 * way}px)` }, { opacity: 1, transform: "none" }], { duration: 200, easing: "ease-out" });
    side(e); foot(e, l); last(); ui.main.focus({ preventScroll: true }); document.getElementById("page").scrollTop = 0;
  }
  function side(e) {
    const l = e.look; ui.side.replaceChildren(); if (l.state === "over" || l.plain) { ui.side.hidden = !l.plain || true; return; } ui.side.hidden = false;
    const will = h("section", { class: "ck-will" }); e.picked = () => { const y = l.yes, off = e.off.size, of = l.result.find((p) => p.pick), n = (of?.items || of?.rows || []).filter((p) => !p.gone && !p.lost).length; const t = l.stop ? [h("h2", {}, "Not yet"), h("p", { class: "ask-ink" }, l.stop)] : l.cannot ? [h("h2", {}, "Not yours to answer"), h("p", {}, l.cannot)] : y || l.choices ? [h("h2", {}, l.choices ? "What your answer does" : "What a yes does"), h("ul", {}, (y || l.choices).will.map((w) => h("li", {}, w))), (l.no?.now || l.no?.line) && h("p", { class: "ck-else" }, h("b", {}, l.no.text + ":"), ` ${l.no.will[0]}`), off > 0 && h("p", { class: "ask-ink", role: "status" }, l.kind === "run" ? `${some(n - off, "row goes", "rows go")} on. The others stay behind.` : `Only ${n - off} of ${n}. The others wait on.`)] : []; will.replaceChildren(...t.filter(Boolean)); will.hidden = !t.length; if (ui.yes) ui.yes.disabled = !!off && off >= n; }; e.picked();
    ui.side.append(will, ...details(l, open_, flip));
  }
  /* A gap in a letter that only the person can fill: the same choice as on the Mail page. */
  const choice = (e, a) => h("section", { class: "ck-choice" }, h("h3", {}, a.question), h("div", { class: "choices" }, a.options.map((o) => h("button", { type: "button", class: "choice", "aria-pressed": String(o.on), onclick: () => send(e, "yes", o.call, async () => { await show(S.at, { again: true }); }) }, h("span", {}, h("b", {}, o.text), o.hint && h("small", {}, o.hint))))));
  /* A question with choices. One press answers it; several may be ticked when the question says so. */
  function options(e, c) {
    const picks = new Set(), own = c.other && h("input", { class: "input", maxlength: 1000, placeholder: "Or write your own answer", "aria-label": "Your own answer", onkeydown: (x) => { x.stopPropagation(); if (x.key === "Enter" && !x.isComposing) { x.preventDefault(); give(); } if (x.key === "Escape") x.target.blur(); } });
    const body = (ids, text) => c.key ? { [c.key]: ids[0] || "", [c.own]: text } : { picks: ids, other: text }, said = (ids, text) => [...c.options.filter((o) => ids.includes(o.id)).map((o) => o.label), text].filter(Boolean).join(", ");
    const answer = (ids, text) => send(e, "yes", { ...c.call, body: body(ids, text) }, (r) => over(e, "answered", { words: said(ids, text), next: c.will[0], came: r })), give = () => { const text = own ? own.value.trim() : ""; if (picks.size || text) answer([...picks], text); };
    const el = h("section", { class: "ck-choice" }, h("div", { class: "choices", role: "group", "aria-label": e.look.say }, c.options.map((o, i) => { const b = h("button", { type: "button", class: "choice", "aria-pressed": c.many ? "false" : null, onclick: () => { if (!c.many) { if (ready(e)) answer([o.id], ""); return; } if (picks.has(o.id)) picks.delete(o.id); else picks.add(o.id); b.setAttribute("aria-pressed", String(picks.has(o.id))); } }, h("span", { class: "choice__n", "aria-hidden": "true" }, c.many ? icon("check") : i + 1), h("span", {}, h("b", {}, o.label), o.hint && h("small", {}, o.hint))); return b; })), h("div", { class: "ck-own" }, own, (c.many || own) && btn("Send answer", give)));
    e.pressChoice = (n) => { const b = el.querySelectorAll(".choice")[n]; if (!b) return false; b.click(); return true; }; return el;
  }
  const key = (k) => h("kbd", { class: "only-wide", "aria-hidden": "true" }, k);
  function foot(e, l) {
    ui.yes = null; const over_ = l?.state === "over", live = l && !over_, plain = l?.plain, go = l?.open || e.x.open, on = (fn) => () => { if (ready(e)) fn(); };
    const yes = live && (plain ? e.x.done && ["Done", on(() => plainDone(e))] : l.step ? !l.cannot && [l.step.text, () => Co.act(async () => Co.nextStep(await api("/company/deals/" + enc(l.step.id))))] : l.yes && !l.stop && [l.yes.text, on(() => say(e, "yes"))]);
    /* What has another thing to do on its own page has that as its second press; the others only a quiet link. */
    const page = live && l.page && h("a", { class: "btn ck-page" + (yes || l.cannot ? "" : " btn--main"), href: "#/" + go, "data-k": "ck-page" }, l.page);
    ui.foot.replaceChildren(h("div", { class: "ck-do__in" }, ...[
      over_ && btn("Next", () => onward(e), { class: "btn--main", "data-k": "ck-next" }), yes && (ui.yes = h("button", { type: "button", class: "btn btn--main ck-yes", "data-k": "ck-yes", onclick: yes[1] }, yes[0], key("Y"))),
      live && l.no && h("button", { type: "button", class: "btn ck-no", "data-k": "ck-no", onclick: l.no.now ? on(() => say(e, "no")) : () => ask(e, "no") }, l.no.text, key("N")), live && l.choices?.skip && btn("Skip this question", on(() => send(e, "no", { ...l.choices.call, body: { skip: true } }, () => over(e, "no", { next: "It goes on without an answer." })))),
      page, live && l.change && h("button", { type: "button", class: "btn", "data-k": "ck-change", onclick: () => ask(e, "change") }, "Change it", key("C")), live && h("button", { type: "button", class: "btn btn--quiet", "data-k": "ck-later", onclick: () => later(e) }, "Later", key("E")),
      h("span", { class: "ck-gap" }), go && !page && link("Open it", "#/" + go, "btn btn--quiet"),
    ].filter(Boolean)));
  }
  /* No, with one line why, or a change in words. Both say where the line goes. */
  function ask(e, what) {
    const l = e.look, c = what === "no" ? l.no : l.change; if (!c || busy) return; const helper = l.who && Co.isHelper(l.who) && bare(l.who);
    const where = what === "change" ? c.will : c.line ? "" : c.why === "tell" && helper ? `${helper} gets this line as your next message.` : c.why === "words" ? "Netie keeps this line with your answer." : "This line is kept with your answer, for you.";
    const field = h("textarea", { class: "input", rows: 1, maxlength: what === "no" && !c.line ? 300 : 1000, placeholder: c.hint || "Why not? You may leave this empty", "aria-label": what === "change" ? "What to change" : c.hint || "Why not", oninput: () => { field.style.height = "auto"; field.style.height = Math.min(field.scrollHeight, 140) + "px"; }, onkeydown: (x) => { x.stopPropagation(); if (x.key === "Enter" && !x.shiftKey && !x.isComposing) { x.preventDefault(); form.requestSubmit(); } if (x.key === "Escape") { x.preventDefault(); foot(e, l); ui.main.focus({ preventScroll: true }); } } });
    const form = h("form", { class: "ck-ask", onsubmit: (x) => { x.preventDefault(); const t = field.value.trim(); if (what === "change" && !t) { field.focus(); return; } if (what === "no") say(e, "no", t); else change(e, t); } }, h("label", {}, h("span", {}, what === "no" ? l.no.will[0] : "Say it in your own words."), field), where && h("small", {}, where), h("div", {}, h("button", { type: "submit", class: "btn btn--main" }, what === "no" ? l.no.text : "Change it"), btn("Cancel", () => foot(e, l), { class: "btn--quiet" })));
    ui.foot.replaceChildren(form); field.focus({ preventScroll: true });
  }

  /* ---- pressing ---- */
  /* A press that comes before the thing could be seen was meant for the one before it. */
  const ready = (e) => !busy && cur() === e && e.look && performance.now() - (e.at_ || 1e12) > 350;
  async function send(e, way, call, then) {
    if (busy) return; busy = true; ui.root.classList.add("is-busy"); const me = ui, lock = (v) => me.foot.querySelectorAll("button").forEach((b) => { b.disabled = v; }); lock(true);
    const slow = setTimeout(() => { if (ui === me) me.foot.append(h("p", { class: "ck-wait", role: "status" }, "Working on it")); }, 900);
    try {
      const opt = { method: call.method, headers: { "x-crew-shown": `${way} ${e.ref} ${e.look.seal}` } }; if (call.method !== "GET") opt.json = call.body;
      const got = await api(call.path, opt); busy = false; await then(got);
    } catch (x) {
      busy = false; if (x.status) { if (ui === me && cur() === e) await show(S.at, { again: true, note: x.message }); else Co.said(x.message); } else { e.note = "Not done. " + x.message; if (ui === me && cur() === e) { draw(e, 0); } else Co.said(e.note); e.note = ""; }
    } finally { clearTimeout(slow); if (ui === me) { me.root.classList.remove("is-busy"); lock(false); me.foot.querySelector(".ck-wait")?.remove(); } }
  }
  function picked(e, call) {
    const p = e.look.yes.pick, of = e.look.result.find((r) => r.pick); if (!p || !e.off.size || !of) return call.body; const ids = of.items ? of.items.map((x) => x.id) : of.rows.map((_, i) => i); return { ...call.body, [p]: ids.filter((i) => !e.off.has(i)) };
  }
  const came = (r, call) => { const s = r?.items?.[0]?.send, out = { path: call.path }; for (const k of ["group", "change", "version", "history_ids", "moves"]) if (r?.[k] !== undefined) out[k] = r[k]; if (s?.id) out.send = s.id; return out; };
  function say(e, way, why = "") {
    const l = e.look, c = way === "yes" ? l.yes : l.no; if (!c) return; const body = way === "yes" ? picked(e, c.call) : c.why === "words" && why ? { ...c.call.body, words: why } : c.call.body, part = way === "yes" && e.off.size > 0 && c.pick !== "rows";
    /* A line that has a call of its own goes where that one has an empty text. */
    const line = way === "no" && why && c.line, to = line ? { ...line, body: JSON.parse(JSON.stringify(line.body), (k, v) => k === "text" && v === "" ? why : v) } : { ...c.call, body };
    return send(e, way, to, async (r) => {
      if (c.again) { await show(S.at, { again: true, note: c.again === true ? "" : c.again }); return; }
      const odd = [r?.lost > 0 && "A line was not in the doc any more, so it was left.", ...(r?.clashes?.length ? [`${some(r.clashes.length, "cell")} had been changed by somebody else and stayed.`] : []), ...(r?.problems || []).map((p) => p.why || p.text || String(p)).slice(0, 2), ...(r?.notes || []).slice(0, 1)].filter(Boolean);
      const did = r?.text && l.kind === "computer" ? r.text : r?.said || "", next = way === "yes" ? [did || c.after || c.will[0], ...odd].join(" ") : line?.after || c.after || c.will[0]; await over(e, c.as || way, { words: why, next, came: came(r, to), tell: way === "no" && c.why === "tell" && !!why, partly: part });
    });
  }
  async function change(e, text) {
    const l = e.look, c = l.change;
    if (c.tell) return send(e, "no", c.call, () => over(e, "changed", { words: text, next: `${bare(l.who)} does it again with your words.`, came: { path: c.call.path }, tell: true }));
    return send(e, "yes", { ...c.call, body: { ...c.call.body, [c.key]: text } }, async (r) => { await api("/check/said", { json: { ref: e.ref, answer: "changed", say: l.say, words: text, next: c.will } }).catch(() => {}); await show(S.at, { again: true, note: r?.said || r?.done || "" }); });
  }
  /* The thing's own route has done it. Now it is written down for the end, and the next one comes. */
  async function over(e, answer, { words: text = "", next = "", came: got = {}, tell = false, partly = false }) {
    const l = e.look, row = { e, say: l.say, answer, words: text, next, id: 0, told: "" }; let kept_ = null;
    try { kept_ = await api("/check/said", { json: { ref: e.ref, answer, say: l.say, who: l.who, words: text, next, came: got, tell, partly } }); row.id = kept_.id; row.told = kept_.told; row.can = kept_.back; } catch (x) { row.lost = x.message; }
    if (tell && !row.told) row.next += ` ${bare(l.who)} could not be told, so write to it yourself.`;
    e.said = row; if (partly) { e.off.clear(); S.last = row; await show(S.at, { again: true, note: "Done. The ones you left out still wait." }); return; }
    e.state = answer; S.last = row; Co.count(); if (Co.route().page === "check" && ui && cur() === e) onward(e);   /* who has gone on already stays there */
  }
  const DID = { yes: "Yes", no: "No", answered: "Answered", changed: "Sent back", later: "Later" };
  /* What was just answered, in a line of its own above the next thing. It covers nothing, and it holds the way back. */
  function last() { const r = S.last; ui.last.hidden = !r; ui.last.replaceChildren(...(r ? [h("span", {}, h("b", {}, DID[r.answer]), ` ${r.say}`), (r.can || r.undo) && h("button", { type: "button", class: "plain", "data-k": "ck-back", onclick: () => back(r) }, r.answer === "later" ? "Bring it back" : "Take back", " ", key("Z")), r.lost && h("span", { class: "ask-ink" }, "Done, but it is not in your list of answers.")].filter(Boolean) : [])); }
  async function plainDone(e) { const undo = await Co.act(async () => (await e.x.done()) || (() => {})); if (undo === undefined) return; e.state = "yes"; e.said = S.last = { e, say: e.x.title, answer: "yes", words: "", next: "", undo }; Co.count(); onward(e); }
  function later(e) { if (busy) return; Co.home.away.set([...Co.home.away.get(), e.id]); e.state = "later"; S.last = { e, say: e.look?.say || e.x.title, answer: "later", undo: () => Co.home.away.set(Co.home.away.get().filter((i) => i !== e.id)) }; e.said = S.last; Co.count(); onward(e); }
  async function onward(e) {
    if (!e.state) e.state = "gone"; const i = S.list.indexOf(e); let n = seek((i + 1) % S.list.length, 1);
    if (n < 0) { try { await build(); } catch { /* the bar says offline; the end shows what is known */ } n = seek(0, 1); } show(n);
  }
  const walk = (by) => { if (busy || !S.list.length) return; const i = seek((S.at + by + S.list.length) % S.list.length, by); if (i >= 0 && i !== S.at) show(i, { way: by }); };
  async function back(row) {
    if (busy || !row) return; S.last = null;
    if (row.undo) { await row.undo(); row.e.state = ""; await build(); show(S.list.indexOf(row.e)); return; }
    await Co.act(async () => {
      const got = await api(`/check/said/${row.id}/back`); if (!got.call) { Co.said(got.why); if (ui && !ui.end) last(); return; }
      await api(got.call.path, { method: got.call.method, json: got.call.body }); await api(`/check/said/${row.id}/back`, { json: {} }); row.back = true; Co.said("Taken back"); Co.count(); if (Co.route().page !== "check" || !ui) return;
      row.e.look = null; await build(); const i = S.list.indexOf(row.e), l = await load(row.e, { again: true }).catch(() => null); if (l?.state === "waiting") { row.e.state = ""; show(i); } else { row.e.state = "back"; if (ui.end) finish(); else last(); }
    });
  }
  /* While somebody reads: is it still what is on the screen? */
  function look() {
    clearTimeout(poll); const e = cur(), me = ui; poll = setTimeout(async () => {
      if (ui !== me || !me.root.isConnected || cur() !== e || !e.look?.seal) return;
      if (!document.hidden && !busy && !me.foot.querySelector(".ck-ask")) try { const s = await api(`/check/still?ref=${enc(e.ref)}&seal=${enc(e.look.seal)}`); if (ui === me && cur() === e && !busy && !s.same && !me.foot.querySelector(".ck-ask")) { await show(S.at, { again: true, note: s.state === "over" ? "" : "This changed just now. Here is how it is." }); return; } } catch { /* the bar says offline */ }
      look();
    }, 6000);
  }

  /* ---- the end ---- */
  async function finish() {
    clearTimeout(poll); const me = ui; ui.end = true; ui.root.classList.add("is-end"); const did = S.list.filter((e) => e.said && !e.said.back).map((e) => e.said), group = (t, a) => { const rows = did.filter((r) => a.includes(r.answer)); return rows.length > 0 && h("section", { class: "part" }, h("h2", {}, t, h("small", {}, rows.length)), h("ul", { class: "ck-end" }, rows.map((r) => h("li", {}, h("div", {}, h("b", {}, r.say), r.words && h("q", {}, r.words), r.next && h("p", {}, r.next)), (r.can || r.undo) && h("button", { type: "button", class: "plain small", onclick: () => back(r) }, r.answer === "later" ? "Look at it now" : "Take back"))))); };
    const gone = S.list.filter((e) => e.state === "gone" && e.look?.over && !e.said), n = did.filter((r) => r.answer !== "later").length; let before = []; try { before = (await api("/check/said?since=" + enc(Co.day(Co.iso()).toISOString()))).items.filter((r) => r.state === "said" && !did.some((d) => d.id === r.id)); } catch { /* only what this page knows, then */ } if (ui !== me) return;
    ui.top.replaceChildren(link("Home", "#/today", "ck-home")); ui.side.replaceChildren(); ui.side.hidden = true; ui.foot.replaceChildren(); ui.last.hidden = true; $("said").hidden = true;
    const left = did.filter((r) => r.answer === "later").length; history.replaceState(null, "", "#/check");
    ui.main.replaceChildren(h("div", { class: "ck-in ck-in--end" }, Look.face("still", { size: 46 }), h("h1", { tabindex: "-1" }, n ? "That was everything." : left ? "The rest waits until tomorrow." : "Nothing waits for you."), h("p", { class: "lead" }, n ? `You went through ${some(n, "thing")}.${S.beyond ? ` ${some(S.beyond, "more waits", "more wait")} on their own pages.` : left ? ` ${some(left, "waits", "wait")} until tomorrow.` : " Nothing else waits for you now."}` : "When a helper has something for you, it is here and on Home."), S.lost.length > 0 && h("p", { class: "ask-ink" }, S.lost.join(" ")),
      group("You said yes to", ["yes"]), group("You said no to", ["no"]), group("You sent back", ["changed"]), group("You answered", ["answered"]), group("For later", ["later"]), gone.length > 0 && h("section", { class: "part" }, h("h2", {}, "Settled without you", h("small", {}, gone.length)), h("ul", { class: "ck-end" }, gone.map((e) => h("li", {}, h("div", {}, h("b", {}, e.x.title), h("p", {}, e.look.over)))))),
      before.length > 0 && h("details", { class: "ck-part" }, h("summary", {}, "Earlier today", h("small", {}, before.length), icon("chev")), h("ul", { class: "ck-end" }, before.map((r) => h("li", {}, h("div", {}, h("b", {}, r.say || "Something you checked"), r.words && h("q", {}, r.words), h("p", {}, `${{ yes: "Yes", no: "No", changed: "Sent back", answered: "Answered" }[r.answer]}, ${when(r.at)}. ${r.next}`)))))), h("div", { class: "acts" }, link("Back to Home", "#/today", "btn btn--main"))));
  }

  /* ---- the whole list, and several at once where that is allowed ---- */
  const NAMES = { 1: "Waiting for your answer", 2: "Ready for you", 3: "Late", 4: "Today", 5: "Needs a next step" };
  async function all(el) {
    clearTimeout(poll); ui = null; await build(); const xs = waits(), n = xs.length + S.beyond; let got = 0; const list = h("ol", { class: "ck-all" }), more = btn("Show more", () => add()), several = xs.filter((e) => e.ref).length > 1;
    const part_ = (e) => Math.floor(e.x.order), add = () => { let g = got ? part_(xs[got - 1]) : 0; for (const e of xs.slice(got, got + 100)) { if (part_(e) !== g) { g = part_(e); list.append(h("li", { class: "ck-all__g" }, NAMES[g] || "Later")); } list.append(h("li", {}, h("button", { type: "button", "data-row": e.id, onclick: () => { S.at = S.list.indexOf(e); S.jump = true; Co.go("check"); } }, face(null, e.x), h("b", {}, e.x.title), h("small", {}, e.x.line)))); } got = Math.min(xs.length, got + 100); more.hidden = got >= xs.length; };
    el.append(Co.head("The whole list", n ? `${some(n, "thing waits", "things wait")} for you.` : "Nothing waits for you.", several && btn("Say yes to several", () => Co.act(together)), link(n ? "One by one" : "Back to Home", n ? "#/check" : "#/today", "btn btn--main"))); add(); Co.add(el, [list, more, S.beyond > 0 && h("p", { class: "mute" }, `${some(S.beyond, "more is", "more are")} on their own pages: ${S.list.length.toLocaleString("en-GB")} are here at once.`)]);
  }
  /* Only what may go together, each with all of what it does in view, and each with the seal of what is shown. */
  async function together() {
    const xs = waits().filter((e) => e.ref), some_ = xs.slice(0, 50), got = await api("/check/together?refs=" + enc(some_.map((e) => e.ref).join(","))), can = got.items.filter((i) => !i.why), not = got.items.filter((i) => i.why && i.state === "waiting"), on = new Set(), box = h("div", { class: "ck-many" }), boxes = [];
    const ok = btn("Yes", () => go(), { class: "btn--main", disabled: true }), every = h("input", { type: "checkbox", class: "check", "aria-label": "Tick all", onchange: (e) => { for (const b of boxes) { b.checked = e.target.checked; if (b.checked) on.add(b.value); else on.delete(b.value); } paint(); } }), paint = () => { ok.disabled = !on.size; ok.textContent = on.size ? `Yes to ${on.size === 1 ? "this one" : "these " + on.size}` : "Yes"; every.checked = on.size > 0 && on.size === can.length; };
    const row = (i) => { const b = h("input", { type: "checkbox", class: "check", value: i.ref, onchange: () => { if (b.checked) on.add(i.ref); else on.delete(i.ref); paint(); } }); boxes.push(b); return h("li", { "data-ref": i.ref }, h("label", {}, b, h("span", {}, h("b", {}, i.say), i.brief && h("span", {}, i.brief), h("small", {}, i.yes.will.join(" "))))); };
    Co.add(box, [can.length ? [h("p", { class: "mute" }, "Read them, tick them, and say yes once. Each one is checked again before it is done."), can.length > 1 && h("label", { class: "ck-every" }, every, "Tick all " + can.length), h("ul", { class: "ck-pickme" }, can.map(row))] : h("p", {}, "None of these may go together."), not.length > 0 && h("details", { class: "ck-part" }, h("summary", {}, "Only one by one", h("small", {}, not.length), icon("chev")), h("ul", { class: "ck-list" }, not.map((i) => h("li", {}, h("b", {}, i.say), " ", i.why)))), xs.length > some_.length && h("p", { class: "mute" }, `These are the first ${some_.length} of ${some(xs.length, "thing")}. The rest comes after them.`)]);
    const s = Look.sheet({ title: "Say yes to several", wide: true, body: box, actions: [btn("Cancel", () => s.close()), ok], onclose: () => { if (went) Co.refresh(); } });
    let went = false; async function go() {
      went = true;       ok.disabled = true; every.disabled = true; boxes.forEach((b) => { b.disabled = true; }); let n = 0; const bad = [];
      for (const i of can.filter((x) => on.has(x.ref))) {
        const li = box.querySelector(`[data-ref="${CSS.escape(i.ref)}"]`), e = S.list.find((x) => x.ref === i.ref), note = (t, cls) => li.querySelector("label > span").append(h("em", { class: cls, role: "status" }, t));
        try { const c = i.yes.call, r = await api(c.path, { method: c.method, json: c.body, headers: { "x-crew-shown": `yes ${i.ref} ${i.seal}` } }); n++; note("Done", "is-ok"); const row_ = { e, say: i.say, answer: "yes", words: "", next: i.yes.will[0], id: 0 }; try { const kept_ = await api("/check/said", { json: { ref: i.ref, answer: "yes", say: i.say, who: i.who, next: i.yes.will[0], came: came(r, c) } }); row_.id = kept_.id; row_.can = kept_.back; } catch { /* it is done; only the note about it is not there */ } if (e) { e.state = "yes"; e.said = row_; } }
        catch (x) { bad.push(i); note(x.message, "is-bad"); if (x.status === 0) break; }
      }
      Co.count(); ok.remove(); s.el.querySelector(".box__do .btn").textContent = "Close"; Co.said(`${some(n, "thing")} done${bad.length ? `, ${bad.length} not` : ""}`);
    }
  }

  /* ---- the page, its keys, and its place on Home ---- */
  let drawing = 0; // the shell may ask for the page twice while it is being made: only the last one gets it, or that one would stay empty
  /* What the address asks for and is not on the list comes before it. */
  const first = (want) => { S.list.unshift({ ...entry({ id: "at" + want, title: "", line: "", open: "today", who: () => h("span", { class: "q__i" }, icon("check1")) }), ref: want }); return 0; };
  async function paint(el, r) {
    const mine = ++drawing;
    if (r.id === "all") return all(el); if (r.id) throw new Co.Fail("There is nothing at this address.", 404);
    const want = r.q.get("at"), jump = S?.jump; if (S) S.jump = false; await build(!S || !waits().length && !jump, () => mine === drawing); if (mine !== drawing) return; el.append(frame()); const i = want ? placed(want) : -1;
    if (want && i < 0) { S.at = first(want); await show(0); return; }
    await show(i >= 0 ? i : jump ? S.at : seek(Math.min(S.at, Math.max(0, S.list.length - 1)), 1));
  }
  Co.page("check", { title: "Check", icon: "check1", under: "today", render: paint, async update(r, fresh) {
    if (r.id === "all" || !ui?.root.isConnected) { const el = h("div", { class: "page__in page--check" }), me = ++turn; await Co.pages.check.render(el, r); if (me === turn) document.querySelector("#page .page--check")?.replaceWith(el); return; }
    const want = r.q.get("at"); let i = want ? placed(want) : -1; if (want && i < 0 && !fresh && !busy) { await build(); i = placed(want); return show(i < 0 ? first(want) : i); }   /* it came in after the list was read */
    if (i >= 0 && i !== S.at && !S.list[i].state) return show(i); if (fresh && !busy && !ui.end) { await build(); const e = cur(), step = e?.look?.step; if (e?.look && !ui.foot.querySelector(".ck-ask")) await show(S.at, { again: true }); if (step && e.look.state === "over") { e.state = "answered"; e.said = { e, say: e.x.title, answer: "answered", words: "", next: e.look.over, id: 0 }; onward(e); } }
  }, keys(e) {
    if (!S || !ui || ui.end || !ui.root.isConnected || e.repeat || e.defaultPrevented) return false;   /* an arrow in a row of files or slides is for that row */ const c = cur(), k = e.key.toLowerCase(), l = c?.look; if (!c) return false;
    if (k === "j" || e.key === "ArrowRight") { walk(1); return true; } if (k === "k" || e.key === "ArrowLeft") { walk(-1); return true; }
    if (k === "y" && ui.yes && !ui.yes.disabled) { if (!ready(c)) return true; if (l.twice && armed !== c.id) { armed = c.id; ui.yes.focus(); ui.yes.classList.add("is-armed"); Co.said(`Press Y once more to ${low(l.yes.text)}`); return true; } ui.yes.click(); return true; }
    if (k === "n" && l?.no && l.state !== "over") { if (!l.no.now) ask(c, "no"); else if (ready(c)) say(c, "no"); return true; } if (k === "c" && l?.change && l.state !== "over") { ask(c, "change"); return true; }
    if (k === "e") { if (l && l.state !== "over") later(c); return true; } if (k === "z") { if (S.last?.can || S.last?.undo) back(S.last); return true; }
    if (k === "d") { const ds = [...ui.side.querySelectorAll("details.ck-part")], on = !ds.some((d) => d.open); ds.forEach((d) => { d.open = on; }); if (on && innerWidth <= 860) { const box = ui.side.parentNode; box.scrollTo({ top: ui.side.offsetTop - box.offsetTop, behavior: Look.calm() ? "auto" : "smooth" }); } return true; }
    if (/^[1-4]$/.test(e.key) && c.pressChoice && l?.choices) return ready(c) ? c.pressChoice(+e.key - 1) : true; if (e.key === "Enter" && l?.state === "over") { onward(c); return true; } return false;
  } });
  const low = (t) => t.charAt(0).toLowerCase() + t.slice(1);
  for (const [k, t] of [["J", "The next one"], ["K", "The one before"], ["Y", "Yes"], ["N", "No, with one line why"], ["C", "Change it in words"], ["D", "Open or fold the details"], ["E", "Later: put away for today"], ["Z", "Take the last one back"], ["1 to 4", "Press a choice of the question"]]) Look.key(k, t, null, "Check");
  Look.command((q) => /^(check|go through|one by one|what waits)/i.test(q) ? [{ name: "Check what waits, one by one", icon: "check1", go: () => Co.go("check") }] : []);

  /* The same thing small, beside the list on Home. */
  async function peek(el, ref) { const l = await api("/check/one?ref=" + enc(ref)).catch((e) => ({ state: "over", over: e.message })); if (!el.isConnected) return; if (l.state === "over") { el.append(h("p", { class: "mute" }, l.over)); return; } el.append(h("h2", {}, l.say), l.why ? h("p", { class: "pre__l" }, l.why) : "", h("div", { class: "ck-peek" }, drawn(l.result)), h("div", { class: "acts" }, link("Look and answer", "#/check?at=" + enc(ref), "btn btn--main"))); }
  Look.needs("suggested", async () => { const got = await api("/check/more").catch((e) => { if (e.status === 403 || e.status === 404) return { items: [], total: 0, lost: [] }; throw e; }), out = got.items.map((i) => ({ id: "k" + i.ref, ref: i.ref, order: i.order, who: () => Co.isHelper(i.who) ? Look.who(Co.home.helper(bare(i.who)) || { id: i.who, name: bare(i.who) }, { size: 32, state: "waiting" }) : /^Netie$/.test(i.who) ? Look.face("ready", { size: 30 }) : h("span", { class: "q__i" }, icon({ table: "tables", doc: "docs", app: "apps", plan: "plan", skill: "skills", trail: "trail" }[i.kind] || "check1")), title: i.say, line: i.line, at: i.at, open: i.open, view: (el) => { peek(el, i.ref); } })); out.beyond = Math.max(0, got.total - got.items.length); return out; });
  Co.check = { peek };
})();

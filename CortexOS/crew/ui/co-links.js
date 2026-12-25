"use strict";
/* Links everywhere: one small chip for every kind of thing, the words of a text with its chips in it, the small card,
   "What links here", and the page of a thing that has no page of its own.

   Co.chip(ref, {label, found})      an <a class="ln"> at once. Its name, icon and state come a moment later
   Co.linked(text, {from})           a <span class="ln-t"> with the same words, where each thing that is named is a chip.
                                     from: "outside" for words of others (mail, web, files): a dotted link, never a chip
   Co.links.back(ref)                the block "What links here"
   Co.links.dress(root)              the chips inside an open doc, which the editor draws itself
   Co.links.at(field)                "@" in a text field
   Co.links.stale()                  something changed: what is on screen asks again

   Everything on a page is asked for in one request (POST /crew/links/page). The server decides what a person may see and what
   a name means; this file only draws. All words go in as text nodes. */
(() => {
  const { h, api, btn } = Co, doc = document, enc = encodeURIComponent, $ = (id) => doc.getElementById(id);
  Object.assign(Look.ICONS, { code: Look.ICONS.code || "M9 7l-5 5 5 5M15 7l5 5-5 5", shut: "M6.500 11h11v8.500h-11zM9 11V8.500a3 3 0 0 1 6 0V11", tables: Look.ICONS.tables || "M4 5.500h16v13H4zM4 10h16M4 14.300h16M10 5.500v13" });

  /* ---- what is known: faces by ref, places by text. Old answers are drawn at once and asked again behind the page ---- */
  const FRESH = 20000, FACES = new Map(), FOUND = new Map(), MOST = 3000;
  const keep = (map, key, v) => { map.delete(key); map.set(key, { v, at: Date.now() }); if (map.size > MOST) map.delete(map.keys().next().value); return v; };
  const REF = /^[a-z]{2,12}\/[^()\s]{1,400}$/;
  let refs = new Set(), texts = new Map(), timer = 0, going = 0;
  const chips = new Set(), spots = new Set();   /* weak by hand: what left the page is dropped before each question */
  const soon = () => { if (!timer) timer = setTimeout(ask, 8); };
  const key = (text, out) => (out ? "o" : "i") + text;

  async function ask() {
    timer = 0; sweep(); const some = [...refs].slice(0, 400), words = []; let size = 0;
    for (const [k, t] of texts) { size += t.t.length * 3; if (words.length && (words.length >= 600 || size > 180000)) break; words.push([k, t]); }
    if (!some.length && !words.length) return; some.forEach((r) => refs.delete(r)); words.forEach(([k]) => texts.delete(k)); if (refs.size || texts.size) soon();
    going++; let got = null; try { got = await api("/links/page", { json: { refs: some, texts: words.map(([, t]) => t) } }); } catch { /* the words stay as they are */ } finally { going--; }
    if (!got) return;
    for (const [ref, f] of Object.entries(got.faces)) keep(FACES, ref, f); words.forEach(([k], i) => keep(FOUND, k, got.found[i]));
    const mine = new Set(words.map(([k]) => k)); for (const s of [...spots]) { if (mine.has(s.k)) s.draw(); } for (const c of [...chips]) paint(c);
    const late = some.filter((r) => got.faces[r]?.wait); if (late.length && !ask.again) { ask.again = setTimeout(() => { ask.again = 0; late.forEach((r) => refs.add(r)); soon(); }, 4000); }
  }
  const want = (ref) => { const f = FACES.get(ref); if (!f || Date.now() - f.at > FRESH) { refs.add(ref); soon(); } return f?.v; };
  const sweep = () => { for (const s of [chips, spots]) for (const x of s) { const el = x.el || x; if (!el.isConnected && Date.now() - x.born > 5000) s.delete(x); } };
  let staleAt = 0;
  function stale(own = true) {
    if (own) channel?.postMessage("changed"); clearTimeout(staleAt); staleAt = setTimeout(() => { sweep(); for (const f of FACES.values()) f.at = 0; for (const f of FOUND.values()) f.at = 0; for (const c of chips) want(c.dataset.ref || c.dataset.to.slice(6)); for (const s of spots) s.want(); }, 250);
  }
  let channel = null; try { channel = new BroadcastChannel("netie-links"); channel.onmessage = () => stale(false); } catch { /* one window only, then */ }
  setInterval(() => { if (!doc.hidden && doc.hasFocus()) { sweep(); if (chips.size + spots.size) stale(false); } }, 45000);
  addEventListener("focus", () => { if (chips.size) stale(false); });

  /* ---- the chip ---- */
  const urls = new Map();
  function picture(name) {
    if (!urls.has(name)) { const d = Look.ICONS[name] || doc.querySelector(`#rail a[data-page="${CSS.escape(name)}"] path`)?.getAttribute("d") || Look.ICONS.list; urls.set(name, `url("data:image/svg+xml,${enc(`<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'><path d='${d}' fill='none' stroke='#000' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'/></svg>`)}")`); }
    return urls.get(name);
  }
  const NONE = "something you cannot open";
  const said = (f) => f.hidden ? NONE : f.lost ? f.name : `${f.word}: ${f.name}${f.state ? ", " + f.state : ""}`;
  /* Only what the server vouched for looks like a chip. Until then, and when it cannot be asked, there are only the words. */
  function paint(el) {
    const ref = el.dataset.ref, f = FACES.get(ref)?.v; if (!ref) return dressed(el); if (!f) return;
    const now = JSON.stringify([f.name, f.state, f.tone, f.go, f.hidden, f.gone, f.icon, f.url]); if (el.face === now) return; el.face = now;
    const quiet = el.dataset.found === "1", shut = f.hidden || f.lost; el.className = (quiet ? "ln-found" : "ln") + (shut ? " is-shut" : "") + (f.gone ? " is-gone" : "");
    el.textContent = quiet && !f.gone ? el.words || f.name : short(f.name); el.style.setProperty("--i", picture(shut ? "shut" : f.icon));
    if (f.state && !shut) el.dataset.s = f.state; else delete el.dataset.s; if (f.tone) el.dataset.t = f.tone; else delete el.dataset.t;
    if (shut || f.gone) { el.removeAttribute("href"); el.removeAttribute("target"); el.removeAttribute("rel"); el.tabIndex = -1; el.title = f.gone ? "This is not here any more" : f.lost ? "It could not be read just now" : "It is somebody's own, or it is not here"; }
    else { el.href = f.away ? f.url : "#/" + f.go; if (f.away) { el.target = "_blank"; el.rel = "noopener noreferrer"; } el.removeAttribute("tabindex"); el.removeAttribute("title"); }
    el.setAttribute("aria-label", said(f));
  }
  const short = (t) => t.length > 90 ? t.slice(0, 88).trimEnd() + "..." : t;
  function chip(ref, { label = "", found = false, words = "" } = {}) {
    if (!REF.test(ref || "")) return h("span", {}, label);
    const el = h("a", { class: "ln-w", "data-ref": ref, "data-found": found ? "1" : null }, words || label || "..."); el.words = words; el.born = Date.now(); chips.add(el); want(ref); paint(el); return el;
  }

  /* ---- a text with its chips ---- */
  const MARK = /\[((?:\\.|[^\[\]\\\n]){0,300})\]\(netie:([a-z]{2,12}\/[^()\s]{1,400})\)/g, OUT = /\[((?:\\.|[^\[\]\\\n]){1,300})\]\((https?:\/\/[^\s()<>"']{3,2000})\)|https?:\/\/[^\s<>"'\[\]]{3,2000}/gi;
  const bare = (s) => s.replace(/\\([\\*~`\[\]])/g, "$1");
  /* A web address in our own text is an ordinary link that shows where it goes, also when it has words of its own. */
  function away(text) {
    const out = []; let at = 0;
    for (const m of text.matchAll(OUT)) {
      let to = m[2] || m[0], n = m[0].length; if (!m[2]) { while (/[.,;:!?'"]$/.test(to) || (to.endsWith(")") && (to.match(/\(/g) || []).length < (to.match(/\)/g) || []).length)) to = to.slice(0, -1); n = to.length; }
      let host = ""; try { const u = new URL(to); if (u.username || u.password) continue; host = u.host; } catch { continue; }
      const seen = to.replace(/^https?:\/\/(www\.)?/i, "").replace(/\/$/, ""), a = h("a", { class: "ln-out", href: to, target: "_blank", rel: "noopener noreferrer nofollow", title: to }, m[2] ? bare(m[1]) : seen.length > 60 ? seen.slice(0, 57) + "..." : seen);
      out.push(text.slice(at, m.index), a, m[2] && !bare(m[1]).includes(host) && h("small", { class: "ln-host" }, ` ${host}`)); at = m.index + n;
    }
    out.push(text.slice(at)); return out;
  }
  function linked(text, { from = "", still = false } = {}) {
    if (text === null || text === undefined || text === "") return doc.createDocumentFragment();
    text = String(text); const outside = from === "outside", el = h("span", { class: "ln-t" }), k = key(text, outside), spot = { el, k, born: Date.now(), last: null };
    const plain = (t) => outside ? t : away(t);
    const piece = (f) => f.many ? several(text.slice(f.a, f.b), f.many) : chip(f.ref, { label: text.slice(f.a, f.b), found: outside, words: outside ? text.slice(f.a, f.b) : "" });
    /* Before the answer: marks are their own words, nothing is coloured yet. */
    const first = () => { if (outside) return [text]; const out = []; let at = 0; for (const m of text.matchAll(MARK)) { out.push(plain(text.slice(at, m.index)), still ? bare(m[1]) : chip(m[2], { label: bare(m[1]) })); at = m.index + m[0].length; } out.push(plain(text.slice(at))); return out; };
    spot.draw = () => {
      const got = FOUND.get(k)?.v; if (!got) return; const now = JSON.stringify(got); if (now === spot.last) return; spot.last = now;
      const out = []; let at = 0; for (const f of got) { if (f.a < at) continue; const m = !outside && new RegExp("^" + MARK.source).exec(text.slice(f.a, f.b)); out.push(plain(text.slice(at, f.a)), m ? chip(f.ref, { label: bare(m[1]) }) : piece(f)); at = f.b; } out.push(plain(text.slice(at)));
      const focus = el.contains(doc.activeElement) && doc.activeElement.dataset.ref; el.replaceChildren(); Co.add(el, out); if (focus) el.querySelector(`[data-ref="${CSS.escape(focus)}"]`)?.focus({ preventScroll: true });
    };
    spot.want = () => { const f = FOUND.get(k); if (!f || Date.now() - f.at > FRESH) { texts.set(k, outside ? { t: text, outside: true } : { t: text }); soon(); } };
    const had = !still && FOUND.has(k); if (had) spot.draw(); else Co.add(el, first());
    if (!still && /[\p{L}\p{N}]/u.test(text)) { spots.add(spot); spot.want(); }
    return el;
  }
  /* Two things of one name. The page does not guess: a press asks which one. */
  function several(words, many) {
    const open = (e) => { e.preventDefault(); e.stopPropagation(); many.forEach(want); const items = many.map((r) => [r, FACES.get(r)?.v]).filter(([, f]) => f?.go || f?.url).map(([, f]) => ({ text: `${f.name}, ${f.word.toLowerCase()}`, key: f.state, icon: f.icon, run: () => go(f) })); Look.menu(el, items, { title: "Which one?" }); };
    const el = h("button", { type: "button", class: "ln-many", "aria-haspopup": "menu", "aria-label": `${words}, ${many.length} things have this name. Choose one`, title: `${many.length} things have this name`, onclick: open }, words); return el;
  }

  /* ---- inside an open doc. The editor owns those letters, so only attributes are set and nothing in the text changes ---- */
  function dress(root) { for (const el of root.querySelectorAll(".dx-at:not([data-kind='figures'], [data-kind='web'])")) { if (!el.born) { el.born = Date.now(); chips.add(el); } want(el.dataset.to.slice(6)); dressed(el); } }
  function dressed(el) {
    const f = FACES.get(el.dataset.to?.slice(6))?.v; if (!f) return; const shut = f.hidden || f.lost; el.classList.toggle("is-shut", !!shut); el.classList.toggle("is-gone", !!f.gone); el.classList.add("is-known"); el.style.setProperty("--i", picture(shut ? "shut" : f.icon));
    if (f.name !== el.textContent && !f.lost && el.asked !== f.name) { el.asked = f.name; el.dispatchEvent(new CustomEvent("netie-renamed", { bubbles: true })); }   /* the doc is read again: the server puts the name of now in it */ if (f.state && !shut) el.dataset.s = f.state; else delete el.dataset.s; if (f.tone) el.dataset.t = f.tone; else delete el.dataset.t; el.setAttribute("aria-label", said(f)); el.removeAttribute("title");
  }

  /* ---- opening: beside on a wide screen, in full on a phone ---- */
  function go(f) { if (!f || f.hidden || f.lost || f.gone) return; if (f.away) { h("a", { href: f.url, target: "_blank", rel: "noopener noreferrer" }).click(); return; } if (!Look.beside(f.go)) Co.go(f.go); }
  const refOf = (el) => el.dataset.ref || el.dataset.to?.slice(6), CHIP = ".ln, .ln-found, .dx-at.is-known";
  doc.addEventListener("click", (e) => {
    const el = e.target.closest?.(".ln, .ln-found, .ln-w"); if (!el) return; e.stopPropagation(); card.end();
    if (e.ctrlKey || e.metaKey || e.shiftKey || e.button) return; e.preventDefault(); go(FACES.get(refOf(el))?.v);
  }, true);
  doc.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && card.el) { const back = card.of, inside = card.el.contains(doc.activeElement); card.end(); if (inside && back?.isConnected) back.focus({ preventScroll: true }); e.preventDefault(); e.stopPropagation(); return; }
    const el = e.target.closest?.(".ln[href], .ln-found[href]"); if (!el) return;
    if (e.key === "ArrowDown" && card.el && card.of === el) { const first = card.el.querySelector("button, a[href]"); if (first) { first.focus(); e.preventDefault(); e.stopPropagation(); } } else if ((e.key === " " || e.key === "ArrowDown") && !card.el) { e.preventDefault(); e.stopPropagation(); card.show(el); }
  }, true);

  /* ---- the small card: three facts and what can be done ---- */
  const value = (x, faces) => { const f = x.ref && faces?.[x.ref]; if (f) keep(FACES, x.ref, f); return x.ref ? [x.text && x.text !== f?.name ? x.text + " " : "", chip(x.ref, { label: x.text })] : x.money ? Co.money(x.money[0], x.money[1]) : x.who ? Co.who(x.who) + (Co.isHelper(x.who) ? " (helper)" : "") : x.text; };
  const facts = (d, most = 99) => d.facts?.length > 0 && h("dl", { class: "ln-facts" }, d.facts.slice(0, most).map((x) => h("div", {}, h("dt", {}, x.label), h("dd", { class: x.tone === "late" ? "late" : null }, value(x, d.faces)))));
  const lines = (c) => c && (c.lines ? h("figure", { class: "ln-code" }, h("pre", { tabindex: "0", "aria-label": "Lines of code, read only" }, h("code", {}, c.lines.map((t, i) => h("span", { "data-n": c.first + i }, t + "\n")))), c.left > 0 && h("figcaption", {}, `${c.left} more lines are not shown`)) : h("p", { class: "ln-note" }, c.note));
  const DO = {
    done: ["Mark done", "check", async (d) => { const t = await api("/company/tasks/" + enc(d.rid)); await Co.save("tasks", t, { status: "done" }, `${d.rid} done`); }], undone: ["Not done yet", "undo", async (d) => { const t = await api("/company/tasks/" + enc(d.rid)); await Co.save("tasks", t, { status: "todo" }, `${d.rid} is to do again`); }],
    due: ["Date", "date", (d, at) => new Promise((ok) => { Look.menu(at, Co.NEXT().map(([n, day]) => ({ text: n, icon: day ? "date" : "close", run: () => ok(Co.act(async () => { const t = await api("/company/tasks/" + enc(d.rid)); await Co.save("tasks", t, { due_on: day }, day ? `${d.rid} is due ${Co.niceDay(day)}` : `${d.rid} has no date now`); after(); })) })), { title: "Due" }); })],
    edit_task: ["Edit", "edit", async (d) => Co.taskForm(await api("/company/tasks/" + enc(d.rid)))], edit_deal: ["Edit", "edit", async (d) => Co.dealForm(await api("/company/deals/" + enc(d.rid)))], next_step: ["Next step", "date", async (d) => Co.nextStep(await api("/company/deals/" + enc(d.rid)))],
    new_task: ["New task", "tasks", (d) => Co.taskForm(null, { account_id: d.rid })], new_deal: ["New deal", "deals", (d) => Co.dealForm(null, { account_id: d.rid })], ask: ["Ask Netie", "netie", (d) => Co.askAbout(/^[ADJTNP]-/.test(d.rid) ? `${d.name} (${d.rid})` : `the ${d.word.toLowerCase()} ${d.name}`)],
    download: ["Download", "down", (d) => { const a = h("a", { href: d.url, download: "" }); doc.body.append(a); a.click(); a.remove(); }], see_moves: ["Its moves", "list", (d) => open_("stock/moves?item=" + enc(d.rid))], away: ["Open at GitHub", "open", (d) => go(d)],
  };
  const open_ = (to) => { if (!Look.beside(to)) Co.go(to); }, after = () => { stale(); if (Co.route().page === "thing") Co.refresh(); };
  function acts(d, small) {
    return d.acts.filter((a) => DO[a] && !(small && /^edit_/.test(a))).map((a, i) => { const [text, icon, run] = DO[a]; return btn(small ? text : [Look.icon(icon), text], async (e) => { const at = e.currentTarget; if (a !== "due") card.end(); await Co.act(() => run(d, at)); if (["done", "undone"].includes(a)) after(); }, { class: (small ? "btn--small " : "") + (i === 0 && !small ? "btn--main" : small && i ? "btn--quiet" : "") }); });
  }
  const mark = (f) => h("span", { class: "ln-mark", "data-t": f.tone || null }, f.state);
  const card = {
    el: null, of: null, wait: 0, gone: 0,
    async show(of) {
      const ref = refOf(of), f = FACES.get(ref)?.v; if (!f || f.hidden || f.lost || f.gone || (this.el && this.of === of)) return; this.end(); this.of = of; const quiet = of.dataset.found === "1";
      const body = h("div", { class: "ln-card__b" }, Array.from({ length: 3 }, () => h("div", { class: "bone" }))), el = this.el = h("div", { class: "ln-card", role: "dialog", "aria-label": said(f), popover: "manual", onpointerenter: () => clearTimeout(this.gone), onpointerleave: () => this.later() },
        h("header", {}, Look.icon(Look.ICONS[f.icon] ? f.icon : "list"), h("div", {}, h("p", { class: "ln-card__w" }, f.word, f.state && mark(f)), h("b", {}, short(f.name)))), body);
      el.querySelector("svg path").setAttribute("d", Look.ICONS[f.icon] || doc.querySelector(`#rail a[data-page="${CSS.escape(f.icon)}"] path`)?.getAttribute("d") || Look.ICONS.list);
      (of.closest("dialog[open]") || doc.body).append(el); el.showPopover?.(); this.place(); requestAnimationFrame(() => el.classList.add("is-open"));
      let d = null; try { d = await api("/links/about" + Co.qs({ ref })); } catch (e) { if (this.el === el) body.replaceChildren(h("p", { class: "ln-note" }, e.message)); return; }
      if (this.el !== el) return; if (d.hidden || d.lost) { this.end(); stale(); return; } d.rid = ref.slice(ref.indexOf("/") + 1);
      const words = d.outside || d.text;
      body.replaceChildren(); Co.add(body, [facts(d, 3), d.code ? lines(d.code) : words && h("p", { class: "ln-card__t" }, linked(words.slice(0, 240), { from: d.outside ? "outside" : "" })), quiet && h("p", { class: "ln-note" }, "Found by its name in words that came from outside."),
        h("footer", {}, d.go && btn("Open", () => { this.end(); go(d); }, { class: "btn--small" + (d.acts.length ? "" : " btn--main") }), !quiet && acts(d, true))]);
      this.place();
    },
    place() {
      const el = this.el, r = [...this.of.getClientRects()].at(-1); if (!el || !r) return; const W = el.offsetWidth, H = el.offsetHeight, top_ = this.of.getClientRects()[0].top, below = r.bottom + 6 + H < innerHeight - 8 || top_ < H + 14;
      el.style.left = Math.max(8, Math.min(r.left, innerWidth - W - 8)) + "px"; el.style.top = Math.max(8, below ? Math.min(r.bottom + 6, innerHeight - H - 8) : top_ - H - 6) + "px"; el.style.setProperty("--from", below ? "0 0" : "0 100%");
    },
    later() { clearTimeout(this.gone); this.gone = setTimeout(() => { if (!this.el?.contains(doc.activeElement) || !doc.hasFocus()) this.end(); }, 260); },
    end() { clearTimeout(this.wait); clearTimeout(this.gone); this.el?.remove(); this.el = this.of = null; },
  };
  const rests = matchMedia("(hover: hover)"); let pressed = null;   /* a chip that was just pressed shows no card until the pointer has left it */
  doc.addEventListener("pointerdown", (e) => { const el = e.target.closest?.(CHIP); if (el) { pressed = el; card.end(); } }, true);
  doc.addEventListener("pointerover", (e) => {
    if (e.pointerType === "touch" || !rests.matches) return; const el = e.target.closest?.(CHIP); if (!el) return; if (card.of === el) { clearTimeout(card.gone); return; } if (card.el?.contains(el)) return;
    if (el === pressed) return; clearTimeout(card.wait); card.wait = setTimeout(() => { if (el.isConnected && el.matches(":hover")) card.show(el); }, 380);
  });
  doc.addEventListener("pointerout", (e) => { const el = e.target.closest?.(CHIP); if (!el || el.contains(e.relatedTarget)) return; if (pressed === el) pressed = null; clearTimeout(card.wait); if (card.of === el) card.later(); });
  doc.addEventListener("focusout", () => { if (card.el) setTimeout(() => { if (card.el && doc.activeElement !== card.of && !card.el.contains(doc.activeElement) && !card.el.matches(":hover")) card.end(); }, 60); });
  addEventListener("scroll", (e) => { if (card.el && !card.el.contains(e.target)) card.end(); }, true); addEventListener("hashchange", () => card.end());

  /* ---- what links here ---- */
  /* lists: false on a page that shows its own tasks, deals and people already. */
  function back(ref, { none = "", lists = true } = {}) {
    const el = h("section", { class: "ln-back", hidden: !none, "aria-label": "Linked" }); let n = 0;
    const row = (x) => h("li", {}, h("a", { href: "#/" + x.go, "data-beside": x.go, onclick: (e) => { if (e.ctrlKey || e.metaKey || e.shiftKey) return; if (Look.beside(x.go)) e.preventDefault(); } }, h("span", { class: "ln-back__i", style: `--i:${picture(x.icon)}` }), h("span", { class: "ln-back__b" }, h("b", {}, x.title), h("small", {}, [x.place, when(x.at)].filter(Boolean).join(", ")), x.text && h("span", { class: "ln-back__t" }, x.text))));
    const more = async (list, b) => { const r = await api("/links/back" + Co.qs({ ref, after: n || "", lists: lists ? "" : "0" })); n += r.items.length; list.append(...r.items.map(row)); b.hidden = !r.more; return r; };
    (async () => {
      const list = h("ul"), b = btn("Show more", () => Co.act(() => more(list, b)), { class: "btn--small btn--quiet", hidden: true }); let r = null; try { r = await more(list, b); } catch { return; }
      if (!r.items.length) { if (none) el.replaceChildren(h("h2", {}, "Linked"), h("p", { class: "mute" }, none)); return; }
      el.hidden = false; el.replaceChildren(h("h2", {}, "Linked"), list, b);
    })();
    return el;
  }
  const when = (v) => { const d = Co.stamp(v); return !d || d.getFullYear() < 1990 ? "" : Co.iso(d) === Co.iso() ? Co.clock(d) : Co.niceDay(Co.iso(d)); };

  /* ---- "@" in a field. What goes in are words that anybody can read: a name and its number, or a mark ---- */
  function at(el) {
    if (el.dataset.at) return el; el.dataset.at = "1"; let pop = null, asked = 0, wait = 0; const pop_ = () => pop ||= new Co.docs.Pop();
    const look = () => {
      if (pop) pop.wants = false; const m = el.selectionStart === el.selectionEnd && /(^|[^\p{L}\p{N}]|[\u3040-\u9fff])@((?:[^\s@][^@\n]{0,30})?)$/u.exec(el.value.slice(0, el.selectionStart)); if (!m) { pop?.hide(); return; }
      if (!Co.docs?.Pop) { Co.load?.("docs").then(() => { if (Co.docs?.Pop && doc.activeElement === el) look(); }, () => {}); return; }   /* typed before its code was here */
      const me = ++asked, end = el.selectionStart, from = end - m[2].length - 1; clearTimeout(wait);
      wait = setTimeout(async () => {
        const got = await api("/links/pick" + Co.qs({ q: m[2] })).catch(() => ({ items: [] })); if (me !== asked || doc.activeElement !== el) return; const r = el.getBoundingClientRect();
        pop_().show({ left: r.left, top: r.top, bottom: r.bottom }, got.items.map((x) => ({ text: x.name, more: x.more, icon: x.icon, run: () => { el.focus(); el.setRangeText(x.say + " ", from, end, "end"); el.dispatchEvent(new Event("input", { bubbles: true })); } })), "Link to", me);
      }, m[2] ? 110 : 0);
    };
    el.addEventListener("input", (e) => { if (!e.isComposing) look(); }); el.addEventListener("blur", () => pop?.hide()); el.addEventListener("keydown", (e) => { if (!e.isComposing && pop?.open && pop.key(e, asked)) { e.preventDefault(); e.stopImmediatePropagation(); } }, true); return el;
  }
  /* Fields say themselves that a link may stand in them: a mark has no place in a letter that goes out. */
  doc.addEventListener("focusin", (e) => { if (e.target.matches?.("textarea[data-links]")) at(e.target); });

  /* ---- the page of a thing that has no page of its own ---- */
  const LISTS = { tasks: "tasks", deals: "deals", people: "customers", notes: "customers", accounts: "customers", projects: "plan", orders: "stock/orders", items: "stock/items", places: "stock", files: "docs/files", docs: "docs", questions: "messages", figures: "numbers" };
  Co.page("thing", { title: "Details", icon: "list", up: (r) => LISTS[r.id.split("/")[0]] || "today", async render(el, r) {
    const ref = r.id; if (!REF.test(ref)) throw new Co.Fail("There is nothing at this address.", 404); const d = await api("/links/about" + Co.qs({ ref }));
    if (d.hidden || d.lost) throw new Co.Fail(d.lost ? "It could not be read just now. Try again in a moment." : "It is somebody's own, or it is not here.", 404);
    d.rid = ref.slice(ref.indexOf("/") + 1); if (d.faces) for (const [k, f] of Object.entries(d.faces)) keep(FACES, k, f); keep(FACES, ref, { ...d });
    el.append(h("header", { class: "head ln-head" }, h("div", {}, h("p", { class: "ln-card__w" }, d.word, d.state && mark(d)), h("h1", { "data-record": ref, class: d.gone ? "is-gone" : null }, d.name), d.gone && h("p", { class: "lead" }, "This is not here any more. What was said about it is still below.")), d.acts.length + (d.go && !d.go.startsWith("thing/") ? 1 : 0) > 0 && h("div", { class: "acts" }, acts(d), d.go && !d.go.startsWith("thing/") && Co.link("Open its page", "#/" + d.go, "btn"))));
    Co.add(el, [facts(d), d.text && h("div", { class: "ln-words" }, linked(d.text)), d.outside && h("div", { class: "ln-words" }, linked(d.outside, { from: "outside" })), d.code && lines(d.code), back(ref, { none: "Nothing else names this yet." })]);
    if (!d.gone) Look.context({ kind: d.kind, id: d.rid, name: d.name });
  } });

  Object.assign(Co, { chip, linked }); Co.links = { back, dress, at, stale, card, known: (ref) => FACES.get(ref)?.v, go: (ref) => go(FACES.get(ref)?.v), open: (to) => open_(to), busy: () => going + (timer ? 1 : 0) };
})();

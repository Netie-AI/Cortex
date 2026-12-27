"use strict";
/* The Constructor: the company's own map, and work that begins on it.

   The map is what DMS calls confirmed, drawn in columns (constructor_draw.py says where), with what Netie itself keeps
   below it. What nobody has confirmed stands beside it as a list and never in the drawing. A thing that is pressed
   becomes a flow, and the flow is the one of the Flows page: Co.flows draws it, changes it, tries it and keeps it.
   Text goes in as text nodes only: a name on this map comes from somebody's database. */
(() => {
  const { h, svg, btn, link, api } = Co, enc = encodeURIComponent, icon = Look.icon, some = Co.some, cap = (s) => s ? s.charAt(0).toUpperCase() + s.slice(1) : "", many = (n) => n.toLocaleString("en-GB");
  Object.assign(Look.ICONS, { constructor: "M4 5h6v4.500H4zM14 9.700h6v4.500h-6zM4 14.500h6V19H4zM10 7.200h2v9.500h-2M12 12h2" });
  const CARD = 184, TIGHT = 44, WIDE = 132, LIST = 560, SHEET = 1000, F = () => Co.flows;
  let M = null, across = 3, focus = "", seen = null, side = null, maps = [], page_ = null, words = "";
  const post = (path, json) => api("/constructor" + path, { json }), act = (fn) => () => Co.act(fn), by = (rows, id) => rows.find((x) => x.id === id);
  const open = (flow) => Co.go("constructor/" + flow.id), start = (given) => Co.act(async () => open(await post("/start", given)));
  const thing = (id) => by(M.things, id), figure = (id) => by(M.figures, id), mine = (id) => by(M.here.things, id);
  const day = (iso) => { const d = Co.stamp(iso); return d ? `${Co.niceDay(Co.iso(d))}, ${Co.clock(d)}` : ""; };

  /* ---- one drawing: cards in columns, lines in the gaps between them ---- */
  function board({ get, label, face, press }) {
    const el = h("div", { class: "cr-board", role: "group", "aria-label": label }); let was = 0;
    el.draw = () => {
      const w = el.clientWidth; if (!w) return; was = w; wider(w); const { map: P, lines } = get(), focus_ = el.contains(document.activeElement) ? document.activeElement.dataset.id : "";
      const near = seen ? new Set(P.lines.filter((x) => x.from === seen.id || x.to === seen.id).flatMap((x) => [x.from, x.to])) : null, on = near?.size > 0, list = w < LIST;
      const card = (c, style) => { const f = face(c.id), here = seen?.id === c.id; return h("button", { type: "button", class: "cr-card" + (on && !near.has(c.id) ? " is-far" : "") + (f.off ? " is-off" : ""), "data-id": c.id, "aria-pressed": String(here), "aria-label": f.says, title: f.name.length > 30 ? f.name : null, style, onclick: () => press(c.id) },
        h("span", { class: "cr-card__a" }, h("b", {}, f.name), f.count !== "" && h("em", {}, f.count)), f.rows.length > 0 && h("span", { class: "cr-card__b" }, f.rows.map(([a, b]) => h("span", {}, h("i", {}, a), b && h("u", {}, b)))), list && f.ties && h("small", {}, f.ties)); };
      el.classList.toggle("is-list", list);
      if (list) { el.replaceChildren(...[...P.cards].sort((a, b) => face(a.id).name.localeCompare(face(b.id).name)).map((c) => card(c))); }
      else {
        const gap = P.cols > 1 ? Math.max(TIGHT, Math.min(WIDE, (w - P.cols * CARD) / (P.cols - 1))) : 0, W = P.cols * CARD + (P.cols - 1) * gap, left = Math.max(0, (w - W) / 2), x = (c) => left + c * (CARD + gap), n = (v) => Math.round(v * 10) / 10;
        const ink = svg("svg", { class: "cr-ink", width: Math.max(w, W), height: P.h, "aria-hidden": "true" });
        for (const l of P.lines) {
          const lit = seen && (l.from === seen.id || l.to === seen.id); let d = `M${n(x(l.way[0][0]) + CARD)} ${l.way[0][1]}`;
          l.way.slice(1).forEach(([c, y], i) => { const y0 = l.way[i][1], a = x(c) - gap, b = x(c), m = gap * .5; d += Math.abs(y - y0) < .2 ? `H${n(b)}` : `C${n(a + m)} ${y0} ${n(b - m)} ${y} ${n(b)} ${y}`; if (i < l.way.length - 2) d += `H${n(b + CARD)}`; });
          const [c1, y1] = l.way.at(-1), ends = P.cards.find((k) => k.id === l.to).col === c1 ? [x(c1) - 5, y1] : [x(l.way[0][0]) + CARD + 5, l.way[0][1]];
          ink.append(svg("path", { d, class: "cr-line" + (lit ? " is-on" : on ? " is-far" : "") }), svg("circle", { cx: n(ends[0]), cy: ends[1], r: 3.5, class: "cr-dot" + (lit ? " is-on" : on ? " is-far" : "") }));
        }
        if (seen) ink.append(...ink.querySelectorAll(".is-on"));
        el.replaceChildren(h("div", { class: "cr-field", style: `width:${Math.max(w, W)}px;height:${P.h}px` }, ink, P.alone !== null && h("p", { class: "cr-alone", style: `top:${P.alone}px;left:${left}px` }, lines), P.cards.map((c) => card(c, `left:${n(x(c.col))}px;top:${c.y}px;width:${CARD}px;height:${c.h}px`))));
      }
      if (focus_) el.querySelector(`[data-id="${CSS.escape(focus_)}"]`)?.focus({ preventScroll: true });
    };
    /* The arrow keys go to the nearest card that way. */
    el.addEventListener("keydown", (e) => {
      const at = e.target.closest?.(".cr-card"), way = { ArrowRight: [1, 0], ArrowLeft: [-1, 0], ArrowDown: [0, 1], ArrowUp: [0, -1] }[e.key]; if (!at || !way || e.ctrlKey || e.metaKey || e.altKey) return; e.preventDefault(); e.stopPropagation();
      const mid = (b) => { const r = b.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }, here = mid(at); let best = null, worth = Infinity;
      for (const b of document.querySelectorAll(".cr-main .cr-card")) { if (b === at) continue; const m = mid(b), dx = m[0] - here[0], dy = m[1] - here[1], along = dx * way[0] + dy * way[1], off = Math.abs(dx * way[1]) + Math.abs(dy * way[0]); if (along > 8 && along + off * 2 < worth) { worth = along + off * 2; best = b; } }
      best?.focus();
    });
    new ResizeObserver(() => { if (el.clientWidth && el.clientWidth !== was) el.draw(); }).observe(el); return el;
  }
  const fits = (w) => Math.max(2, Math.min(6, Math.floor((w + TIGHT + 8) / (CARD + TIGHT + 8))));
  /* Another width may hold another number of columns, and then the places are asked for again. */
  let turn = 0;
  function wider(w) { clearTimeout(turn); turn = setTimeout(() => { if (page_?.isConnected && w >= LIST && fits(w) !== across) { across = fits(w); act(() => again())(); } }, 200); }
  async function again(more = {}) { const got = await api("/constructor" + Co.qs({ across, focus, quick: true, ...more })); if (!page_?.isConnected) return; M = got; body(); after(() => page_?.isConnected, body); }
  /* The page stands on what was read before. What DMS says now comes after it, and is drawn only when something is different. */
  const meant = (m) => JSON.stringify([m.state, m.say, m.old, m.things, m.figures, m.links]);
  async function after(here, draw) {
    const was = M; if (!was.later) return; let got;
    try { got = await api("/constructor" + Co.qs({ across, focus })); } catch (e) { got = { ...was, later: false, ...(was.state === "asking" && { state: "down", say: e.message }) }; }
    if (M !== was || !here()) return; M = got; if (meant(got) !== meant(was)) draw();
  }

  const FACE = {
    dms(id) {
      const t = thing(id), figs = t.figures.map(figure), shown = figs.slice(0, 3), left = figs.length - shown.length, ties = M.links.filter((x) => x.use && x.from === id).map((x) => x.to_name);
      return { name: t.name, count: t.rows === null ? "" : many(t.rows), off: !t.use, rows: t.use ? [...shown.map((f) => [cap(f.name), f.now]), ...(left > 0 ? [[`and ${left} more`, ""]] : [])] : [["Cannot be used now", ""]], ties: ties.length ? `Has one ${[...new Set(ties)].join(", ")}` : "", says: `${t.name}${t.rows === null ? "" : ", " + many(t.rows)}. ${t.use ? "Confirmed." : t.why} ${figs.map((f) => `${cap(f.name)} ${f.now}`).join(". ")}` };
    },
    here(id) { const t = mine(id); return { name: t.name, count: many(t.count), off: false, rows: t.line ? [[cap(t.line), ""]] : [], ties: "", says: `${t.name}: ${many(t.count)}${t.line ? ", " + t.line : ""}` }; },
  };

  /* ---- what is pressed, looked at more closely ---- */
  const fact = (head, ...kids) => h("section", {}, h("h3", {}, head), kids), row = (text, small, onclick, end) => h("li", {}, h("div", {}, onclick ? h("button", { type: "button", class: "plain", onclick }, text) : h("b", {}, text), end && h("span", { class: "cr-now" }, end)), small && h("small", { class: "mute" }, small));
  const mark = (x) => h("p", { class: "cr-mark", "data-state": M.old ? "old" : x.use ? "sure" : x.state }, M.old ? `As DMS said it on ${day(M.at)}` : x.use ? [icon("check"), "Confirmed in DMS"] : x.why || { waiting: "Nobody has confirmed this in DMS yet. Work cannot rest on it.", unknown: "DMS cannot say here whether this is confirmed." }[x.state]);
  const idea = (text, given) => h("button", { type: "button", class: "cr-idea", onclick: () => start(given) }, icon("flows"), text), ask = (name) => btn("Ask about this", () => Co.askAbout(name));
  const mayWork = (x) => x.use && !M.old && M.can_change;
  function aboutThing(t) {
    const out = M.links.filter((x) => x.from === t.id && x.use), into = M.links.filter((x) => x.to === t.id && x.use), figs = t.figures.map(figure), all = M.figures.filter((f) => f.use && f.by.includes(t.id)), first = t.reach[0] && thing(t.reach[0]);
    return [h("header", {}, h("h2", {}, t.name), t.rows !== null && h("p", { class: "cr-big" }, many(t.rows))), mark(t), t.says && h("p", {}, t.says), t.warning && h("p", { class: "cr-warn" }, t.warning),
      mayWork(t) && h("div", { class: "cr-do" }, btn("Put it to work", () => start({ thing: t.id }), { class: "btn--main" }), ask(t.name)), !mayWork(t) && h("div", { class: "cr-do" }, ask(t.name)),
      figs.length > 0 && fact("Figures on it", h("ul", {}, figs.map((f) => row(cap(f.name), "", () => look("figure", f.id), f.now)))),
      out.length + into.length > 0 && fact("What it hangs together with", h("ul", {}, [...out.map((x) => row(x.to_name, cap([x.name, x.on && `found by ${x.on}`].filter(Boolean).join(", ")), () => look("thing", x.to))), ...into.slice(0, 12).map((x) => row(x.from_name, x.says || `Each has one ${t.name}`, () => look("thing", x.from)))]), into.length > 12 && h("p", { class: "mute small" }, `and ${into.length - 12} more`)),
      mayWork(t) && fact("Work that fits it", all.slice(0, 3).map((f) => idea(`${cap(f.name)} for each ${t.name}, largest first`, { figure: f.id, by: t.id, down: true })), first && idea(`Every ${t.name} with its ${first.name}`, { thing: t.id, beside: first.id }), idea(`The list of every ${t.name}, each Monday at 8:00`, { thing: t.id, at: "08:00", days: ["mon"] })),
      t.facts.length > 0 && fact("How DMS knows", t.facts.map((f) => h("p", { class: "mute" }, f)), t.example && h("p", { class: "mute" }, `For example: ${t.example}.`)),
      M.map.total > M.map.shown && M.map.focus !== t.id && t.state === "confirmed" && h("p", {}, h("button", { type: "button", class: "plain", onclick: () => around(t.id) }, "Draw the map round this one"))];
  }
  function aboutFigure(f) {
    return [h("header", {}, h("h2", {}, cap(f.name)), f.now && h("p", { class: "cr-big" }, f.now)), mark(f), f.says && h("p", {}, f.says), f.warning && h("p", { class: "cr-warn" }, f.warning),
      h("div", { class: "cr-do" }, mayWork(f) && btn("Put it to work", () => start({ figure: f.id }), { class: "btn--main" }), ask(f.name)), f.on && fact("Counted on", h("ul", {}, row(f.on_name, f.latest ? `Only the latest ${f.latest}` : "", () => look("thing", f.on)))),
      mayWork(f) && f.by.length > 0 && fact("Split it", f.by.slice(0, 5).map((i) => idea(`For each ${thing(i).name}, largest first`, { figure: f.id, by: i, down: true }))), mayWork(f) && fact("Let it come back", idea("Every Monday at 8:00", { figure: f.id, at: "08:00", days: ["mon"] })),
      f.formula && fact("How it is worked out", h("p", { class: "cr-code" }, f.formula))];
  }
  function aboutMine(t) {   /* what Netie keeps itself: its newest, its ties, what can be done */
    const kids = [h("header", {}, h("h2", {}, t.name), h("p", { class: "cr-big" }, many(t.count))), h("p", { class: "mute" }, t.line || "Kept in Netie")]; if (!t.newest) return [...kids, h("div", { class: "bones", role: "status", "aria-label": "Loading" }, h("div", { class: "bone" }), h("div", { class: "bone" }))];
    return [...kids, h("div", { class: "cr-do" }, t.do.filter((d) => d.go).map((d) => link(d.text, "#/" + d.go, "btn btn--main")), btn("Ask about this", () => Co.askAbout(t.ask))), t.count === 0 && h("p", {}, "There is nothing here yet."),
      t.newest.length > 0 && fact(t.kind === "events" ? "Coming up" : t.kind === "items" ? "Runs out first" : "The newest", h("ul", {}, t.newest.map((n) => h("li", {}, h("a", { href: n.file || "#/" + (n.go || t.go), download: n.file ? n.title : null }, n.title || "No name"), h("small", { class: "mute" }, [n.line, n.at && Co.niceDay(n.at.length > 16 ? Co.iso(Co.stamp(n.at)) : n.at)].filter(Boolean).join(", ")))))),
      t.links.length > 0 && fact("What it hangs together with", h("ul", {}, t.links.map((x) => row(x.name, x.text, () => look("here", x.id))))),
      M.can_change && t.do.some((d) => d.draw) && fact("Work that fits it", t.do.filter((d) => d.draw).map((d) => h("button", { type: "button", class: "cr-idea", onclick: act(async () => open(await api("/flows", { json: { say: d.draw } }))) }, icon("flows"), d.draw)))];
  }
  function about() {
    if (!seen) {
      const tops = M.figures.filter((f) => f.use && f.now).slice(0, 5);
      return h("div", { class: "cr-about" }, h("h2", {}, "Press one to look closer"), h("p", { class: "mute" }, "What it hangs together with, how much there is, and what work fits it.", M.map.lines.length > 0 && " A dot on a line stands at the one that each of the others has one of, such as the customer of an order."), tops.length > 0 && fact("Figures now", h("ul", {}, tops.map((f) => row(cap(f.name), `Counted on ${f.on_name}`, () => look("figure", f.id), f.now)))));
    }
    const x = seen.kind === "here" ? seen.row || mine(seen.id) : seen.kind === "figure" ? figure(seen.id) : thing(seen.id);
    return h("div", { class: "cr-about" }, seen.kind === "here" ? aboutMine(x) : seen.kind === "figure" ? aboutFigure(x) : aboutThing(x));
  }
  let sheet_ = null;
  function look(kind, id) {
    if (seen && seen.id === id && seen.kind === kind && innerWidth >= SHEET) seen = null; else seen = { kind, id };
    maps.forEach((m) => m.draw()); show(); if (seen?.kind !== "here") return;
    const me = seen; api("/flows/things/" + enc(id)).then((got) => { if (seen === me) { me.row = got; show(); } }).catch((e) => Co.said(e.message));
  }
  function show() {
    if (innerWidth >= SHEET) { side?.replaceChildren(about()); return; }
    if (!seen) return; const inner = about(); if (sheet_?.el.isConnected) { sheet_.el.querySelector(".cr-about").replaceWith(inner); return; }
    const s = sheet_ = Look.sheet({ body: [inner], onclose: () => { sheet_ = null; seen = null; maps.forEach((m) => m.draw()); } }); s.el.classList.add("cr-sheet"); s.el.setAttribute("aria-label", "Looked at more closely"); s.el.append(h("div", { class: "box__do" }, btn("Close", () => s.close())));
    s.el.addEventListener("click", (e) => { if (e.target.closest("a, .cr-idea, .cr-do .btn")) s.close(); });
  }
  const around = (id) => { focus = id; act(() => again())(); };

  /* ---- the page of the map ---- */
  function notice() {
    if ((M.state === "told" && !M.old) || M.state === "asking") return null;
    return h("div", { class: "cr-notice", "data-state": M.state, role: "status" }, h("p", {}, h("b", {}, M.say), M.old && ` This is how the map was on ${day(M.at)}. What rests on it waits until DMS is back.`, M.state === "down" && !M.old && " What Netie keeps itself is below, and work on it runs as always."), M.state !== "off" ? btn("Look again", act(() => again({ now: true })), { class: "btn--small" }) : M.can_change && link("Bring in your data", "#/setup", "btn btn--small"));
  }
  function finder() {   /* a big map: any name, one press */
    const names = M.things.filter((t) => t.state === "confirmed"), out = h("ul", { class: "cr-found" }), find = h("input", { type: "search", class: "input", placeholder: `Find one of ${many(names.length)} by name`, "aria-label": "Find a thing by name", value: words, oninput: () => { words = find.value; draw(); } });
    const draw = () => { const q = words.trim().toLowerCase().split(/\s+/).filter(Boolean), hits = q.length ? names.filter((t) => q.every((x) => t.name.toLowerCase().includes(x))) : []; out.replaceChildren(...hits.slice(0, 8).map((t) => h("li", {}, h("button", { type: "button", class: "plain", onclick: () => { words = ""; seen = { kind: "thing", id: t.id }; around(t.id); } }, t.name))), ...(q.length && !hits.length ? [h("li", { class: "mute" }, "No thing has that name.")] : hits.length > 8 ? [h("li", { class: "mute" }, `and ${many(hits.length - 8)} more`)] : [])); };
    draw(); return h("div", { class: "cr-find" }, find, out);
  }
  const plainList = (rows, kind) => h("ul", { class: "cr-list" }, rows.slice(0, 200).map((x) => h("li", {}, h("button", { type: "button", class: "plain", onclick: () => look(kind, x.id) }, kind === "figure" ? cap(x.name) : x.name), x.says && h("small", { class: "mute" }, x.says))), rows.length > 200 && h("li", { class: "mute" }, `and ${many(rows.length - 200)} more`));
  function apart() {   /* what is not confirmed, never in the drawing */
    const things = M.things.filter((t) => t.state !== "confirmed"), figs = M.figures.filter((f) => f.state !== "confirmed"), links = M.links.filter((x) => x.state === "waiting"), n = things.length + figs.length + links.length; if (!n) return null;
    const unsure = M.state === "untold", el = h("details", { class: "cr-apart", open: unsure }, h("summary", {}, h("b", {}, unsure ? `Found in your data (${many(n)})` : `Not confirmed yet (${many(n)})`), h("small", { class: "mute" }, unsure ? "DMS cannot say here which are confirmed" : "Somebody says yes or no to them in DMS, under Ontology, Review")),
      things.length > 0 && [h("h3", {}, "Things"), plainList(things, "thing")], figs.length > 0 && [h("h3", {}, "Figures"), plainList(figs, "figure")], links.length > 0 && [h("h3", {}, "Links"), h("ul", { class: "cr-list" }, links.slice(0, 200).map((x) => h("li", {}, h("b", {}, `${x.from_name} to ${x.to_name}`), h("small", { class: "mute" }, x.says))))]); return el;
  }
  function body() {
    if (seen && seen.kind !== "here" && !(seen.kind === "figure" ? figure : thing)(seen.id)) seen = null;
    const P = M.map, big = P.total > P.shown || P.focus, main = h("div", { class: "cr-main" }); maps = [];
    if (M.state === "asking") main.append(h("section", { class: "cr-part" }, h("header", {}, h("h2", {}, "Your company"), h("p", { class: "mute", role: "status" }, M.say)), h("div", { class: "bones cr-wait", "aria-hidden": "true" }, [1, 2, 3, 4, 5, 6].map(() => h("div", { class: "bone" })))));
    if (P.cards.length) {
      const el = board({ get: () => ({ map: M.map, lines: M.map.lines.length ? "Not linked to anything yet" : "" }), label: "The things of your company and how they hang together. Arrow keys go from one to the next.", face: FACE.dms, press: (id) => look("thing", id) }); maps.push(el);
      main.append(h("section", { class: "cr-part" + (M.old ? " is-old" : "") }, h("header", {}, h("h2", {}, "Your company"), h("p", { class: "mute" }, big ? (P.focus ? `${thing(P.focus).name} and what it is linked to, ${some(P.shown - 1, "thing")}.` : `The ${P.shown} of ${many(P.total)} that hang together most.`) : `${some(P.total, "thing")}${M.old ? "" : ", confirmed in DMS"}`), P.focus && h("button", { type: "button", class: "plain", onclick: () => { seen = null; around(""); } }, "The whole map")), big && finder(), h("div", { class: "cr-tray" }, el)));
    }
    Co.add(main, [apart()]);
    if (M.here.things.some((t) => t.count) || !P.cards.length) { const el = board({ get: () => ({ map: M.here.map, lines: M.here.map.lines.length ? "On their own" : "" }), label: "What Netie keeps for your company", face: FACE.here, press: (id) => look("here", id) }); maps.push(el); main.append(h("section", { class: "cr-part" }, h("header", {}, h("h2", {}, "Kept in Netie"), h("p", { class: "mute" }, `Counted now, where it is kept${M.here.missing.length ? `. Could not be read just now: ${M.here.missing.join(", ")}` : ""}`)), h("div", { class: "cr-tray" }, el))); }
    side = h("aside", { class: "cr-side", "aria-live": "polite" });
    page_.replaceChildren(...[notice(), h("div", { class: "cr-two" }, main, side)].filter(Boolean)); if (innerWidth >= SHEET) show(); requestAnimationFrame(() => maps.forEach((m) => m.draw()));
  }
  async function whole(el) {
    seen = null; focus = ""; words = ""; page_ = h("div", { class: "cr-page" });
    const room = document.getElementById("page").clientWidth - 64 - (innerWidth >= SHEET ? 340 : 0); across = fits(Math.max(LIST, room - 40));
    M = await api("/constructor" + Co.qs({ across, quick: true })); const names = M.things.filter((t) => t.use), f = M.figures.find((x) => x.use && x.by.length && (x.name + thing(x.by.at(-1)).name).length < 36), hint = f ? `Show me ${f.name} for each ${thing(f.by.at(-1)).name}, largest first` : names.length && names[0].name.length < 36 ? `Every Monday at 8:00, list every ${names[0].name}` : "Every Friday, look at late jobs and write one line to each customer";
    const box = M.can_change && F().sayBox({ stay: "picture", big: true, label: "Say what should happen", hint, ok: "Draw it", go: async (text) => open(await F().asked("/say", { say: text }, "/constructor")) });
    Co.add(el, [Co.head("Constructor", "", link("All flows", "#/flows", "btn")), box, page_]); body(); after(() => page_?.isConnected || el.contains(page_), body);
  }

  /* ---- the bench: what there is on the left, the work on the right ---- */
  let bench = null;
  async function work(el, id) {
    page_ = null; const now = { chosen: "", flow: null, fits: null, sig: "" }, rail = h("div", { class: "cr-rail__in" }), canvas = h("div", { class: "cr-canvas" }); let q = ""; bench = now;
    across = 3; focus = ""; M = await api("/constructor" + Co.qs({ across, quick: true })); const can = M.can_change;
    const steps = async () => {   /* what fits after the card that is chosen, or after the first one that gives rows */
      const f = now.flow, card = now.chosen || f.steps.find((s) => f.picture.cards[s.id].gives === "table")?.id || f.steps[0].id, sig = `${f.version}/${card}`; if (now.sig === sig) return; now.sig = sig;
      try { const got = await F().fitting(card); if (now.sig === sig && bench === now) { now.fits = { card, ...got }; draw(); } } catch { now.sig = ""; }
    };
    const press = (e, x, kind) => {
      const given = kind === "figure" ? { measure: x.id } : { thing: x.id }, does = kind === "figure" ? "read_measure" : "read_thing", f = now.flow, on = now.chosen && f.steps.find((s) => s.id === now.chosen), reads = on && f.picture.cards[on.id].gives === "table" && !Object.values(on.with).some((v) => v?.from);
      const add = (more) => Co.act(() => F().change("press", { how: "source", does, with: { ...given, ...more } }, `${cap(x.name)} is on the canvas`));
      Look.menu(e.currentTarget, [{ text: "Put it on the canvas", icon: "plus", run: () => add({}) }, ...(kind === "figure" ? x.by.slice(0, 4).map((i) => ({ text: `The same for each ${thing(i).name}`, icon: "plus", run: () => add({ by: i, down: true }) })) : x.reach.slice(0, 3).map((i) => ({ text: `The same with its ${thing(i).name}`, icon: "plus", run: () => add({ beside: i }) }))),
        ...(reads ? ["-", { text: `In place of "${f.picture.cards[on.id].title}"`, icon: "move", run: () => Co.act(() => F().change("press", on.does === does ? { how: "set", step: on.id, with: given } : { how: "instead", step: on.id, does, with: given }, "Another one is in its place")) }] : [])], { title: x.name });
    };
    const item = (text, small, onclick, pic) => h("li", {}, h("button", { type: "button", onclick, disabled: !can }, pic && F().picture(pic, 22), h("span", {}, text), small && h("small", {}, small)));
    const group = (head, rows, note) => rows.length > 0 && h("section", {}, h("h3", {}, head), note && h("p", { class: "mute" }, note), h("ul", {}, rows));
    const many_ = () => M.things.filter((t) => t.use).length + M.figures.filter((f) => f.use).length > 14;
    function draw() {
      const most = M.things.filter((t) => t.use).length > 14 ? 9 : 14; find.hidden = !many_();
      const hit = (x) => q.toLowerCase().split(/\s+/).every((w) => x.name.toLowerCase().includes(w)), things = M.things.filter((t) => t.use && hit(t)), figs = M.figures.filter((f) => f.use && hit(f)), fits = now.fits, after = fits ? [...fits.after, ...fits.also] : [], card = fits && now.flow?.picture.cards[fits.card];
      rail.replaceChildren(...[M.state !== "told" || M.old ? h("p", { class: "cr-short" }, M.say) : null, !M.old && group("Things", things.slice(0, q ? 40 : most).map((t) => item(t.name, t.rows === null ? "" : many(t.rows), (e) => press(e, t, "thing")))), things.length > (q ? 40 : most) && h("p", { class: "mute" }, `and ${many(things.length - (q ? 40 : most))} more: type a name`), !M.old && group("Figures", figs.slice(0, q ? 30 : most).map((f) => item(cap(f.name), f.now, (e) => press(e, f, "figure")))),
        !q && group("Kept in Netie", M.sources.map((s) => item(s.says.replace(/^(?:Read|Look at) (?:the )?/, "").replace(/^./, (c) => c.toUpperCase()), "", () => Co.act(() => F().change("press", { how: "source", does: s.does, with: {} }, "It is on the canvas")), s.picture))), !q && card && group("Next steps", after.map((x) => item(x.says, "", () => F().add(x, fits.after.includes(x) ? "after" : "also", fits.card, () => {}))), `After "${card.title}"`), q && !things.length && !figs.length && h("p", { class: "mute" }, "Nothing on your map has that name.")].filter(Boolean));
    }
    const find = h("input", { type: "search", class: "input", placeholder: "Find by name", "aria-label": "Find a thing or a figure by name", oninput: () => { q = find.value.trim(); draw(); } });
    const aside = h("aside", { class: "cr-rail", "aria-label": "What you can put on the canvas" }, h("h2", {}, "Put on the canvas"), find, rail), narrow = innerWidth < SHEET;
    if (can && !narrow) el.append(h("div", { class: "cr-bench" }, aside, canvas)); else el.append(canvas);
    const into = h("div", { class: "cr-work" }); canvas.append(into);   /* the title of the work first, then what adds to it */
    if (can && narrow) canvas.append(h("p", { class: "cr-more" }, btn("Add a step", () => { const s = Look.sheet({ body: [aside] }); s.el.classList.add("cr-sheet"); s.el.append(h("div", { class: "box__do" }, btn("Close", () => s.close()))); s.el.addEventListener("click", (e) => { if (e.target.closest(".cr-rail li button") && !e.target.closest(".cr-rail li button[aria-haspopup]")) setTimeout(() => { if (!document.querySelector(".menu")) s.close(); }, 60); }); }, { class: "btn--small" })));
    draw(); after(() => bench === now, draw);
    await F().open(into, id, (at) => { now.flow = at.flow; now.chosen = at.chosen; if (can) steps(); });
  }

  Co.page("constructor", { title: "Constructor", icon: "constructor", async render(el, r) { F().leave(); bench = null; if (r.id) return work(el, r.id); return whole(el); }, keys(e) { if (bench) return F().keys(e); if (e.key === "Escape" && seen && innerWidth >= SHEET) { const id = seen.id; look(seen.kind, id); document.querySelector(`.cr-card[data-id="${CSS.escape(id)}"]`)?.focus(); return true; } return false; } });
})();

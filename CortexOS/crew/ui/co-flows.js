"use strict";
/* Flows: a sentence becomes a picture of the work, the picture can be changed, tried, run and kept. The map of what the
   company has is the Constructor's (co-constructor.js), which puts the same picture beside it.

   The server says where each card stands and how the lines run (flow_draw.py), so the same work is always the same
   picture. This page only draws it, in the widest form that fits. Text goes in as text nodes only.

   For other parts: Co.flows.card(flow or id) gives the picture for a chat, Co.flows.inChat(chat id) what was drawn there,
   Co.flows.open(el, id, seen) one piece of work to change, with seen({flow, run, chosen}) called after each change. */
(() => {
  const { h, svg, btn, link, api } = Co, enc = encodeURIComponent, icon = Look.icon, some = Co.some;
  Object.assign(Look.ICONS, { flows: "M3.500 5h6v5h-6zM14.500 14h6v5h-6zM9.500 7.500H13a2 2 0 0 1 2 2V14", redo: "M16 5l4 4-4 4M20 9h-9a6 6 0 0 0 0 11h3", play: "M8 5.500l10 6.500-10 6.500z", history: "M5 12a7 7 0 1 0 2.300-5.200L5 9M5 4.500V9h4.500M12 8.500V12l2.500 1.500" });
  const post = (path, json = {}) => api("/flows" + path, { json }), cap = (s) => s ? s.charAt(0).toUpperCase() + s.slice(1) : "", YOU = "person", who = (n) => n === YOU ? "You" : n;
  const isNum = (v) => /^-?[\d,]+(\.\d+)?$/.test(String(v).trim()), nice = (v) => /^-?\d{4,}(\.\d+)?$/.test(v) ? v.replace(/^(-?\d+)/, (n) => Number(n).toLocaleString("en-GB")) : /^\d{4}-\d\d-\d\d$/.test(v) ? Co.niceDay(v) : v;
  const DAYS = [["mon", "Mon"], ["tue", "Tue"], ["wed", "Wed"], ["thu", "Thu"], ["fri", "Fri"], ["sat", "Sat"], ["sun", "Sun"]];

  /* ---- the small drawings: one filled shape and one line, on 48 by 48, drawn for this app ---- */
  const PICS = {
    tasks: ["M13 11h22v29H13z", "M13 11h22v29H13zM19 8h10v6H19zM18 22l2.500 2.500 4.500-5M29 22h2M18 32l2.500 2.500 4.500-5M29 32h2"], figure: ["M11 27h7v12h-7zM21 19h7v20h-7zM31 11h7v28h-7z", "M8 39h33M11 39V27h7v12M21 39V19h7v20M31 39V11h7v28"],
    room: ["M7 12h22v15H16l-5 5v-5H7z", "M7 12h22v15H16l-5 5v-5H7zM33 19h8v14h-4v5l-5-5H21v-2M13 18h10M13 22h6"], customers: ["M17 11a6 6 0 1 0 0 12 6 6 0 0 0 0-12M6 38c1-7 5-10 11-10s10 3 11 10z", "M17 11a6 6 0 1 0 0 12 6 6 0 0 0 0-12M6 38c1-7 5-10 11-10s10 3 11 10zM31 13a5 5 0 0 1 0 10M33 28c5 .7 8 4 9 10"],
    deals: ["M9 24L24 9h14v14L23 38z", "M9 24L24 9h14v14L23 38zM32 13.500a1.800 1.800 0 1 0 0 3.600 1.800 1.800 0 0 0 0-3.600M20 23l6 6"], calendar: ["M9 12h30v8H9z", "M9 12h30v27H9zM9 20h30M17 8v7M31 8v7M15 26h4M22 26h4M29 26h4M15 32h4M22 32h4"],
    table: ["M8 11h32v8H8z", "M8 11h32v27H8zM8 19h32M8 28.500h32M19 11v27M30 11v27"], doc: ["M12 8h16l8 8v24H12z", "M12 8h16l8 8v24H12zM28 8v8h8M18 23h12M18 28h12M18 33h7"], question: ["M9 14c0-3 7-5 15-5s15 2 15 5-7 5-15 5-15-2-15-5", "M9 14c0-3 7-5 15-5s15 2 15 5-7 5-15 5-15-2-15-5v19c0 3 7 5 15 5s15-2 15-5V14M9 23.500c0 3 7 5 15 5s15-2 15-5"],
    online: ["M24 9a15 15 0 1 0 0 30 15 15 0 0 0 0-30", "M24 9a15 15 0 1 0 0 30 15 15 0 0 0 0-30M9 24h30M24 9c5 4 6.500 9 6.500 15S29 35 24 39c-5-4-6.500-9-6.500-15S19 13 24 9"], stock: ["M9 17l15-8 15 8-15 8z", "M9 17l15-8 15 8v15l-15 8-15-8zM9 17l15 8 15-8M24 25v15M16.500 13l15 8"],
    keep: ["M9 11h30L28 25v13l-8-4v-9z", "M9 11h30L28 25v13l-8-4v-9z"], columns: ["M19 11h10v27H19z", "M9 11h6v27H9zM19 11h10v27H19zM33 11h6v27h-6"], sort: ["M9 12h22v5H9zM9 21h15v5H9zM9 30h9v5H9z", "M9 12h22v5H9zM9 21h15v5H9zM9 30h9v5H9zM36 14v21M31.500 30.500L36 35l4.500-4.500"],
    top: ["M9 10h30v7H9zM9 20h30v7H9z", "M9 10h30v7H9zM9 20h30v7H9zM11 32.500h22M11 38h16"], count: ["M9 38h30v2H9z", "M12 12v20M19 12v20M26 12v20M33 12v20M7 27l31-10M9 39h30"], soon: ["M24 24l0-10a10 10 0 0 1 9 14z", "M24 9a15 15 0 1 0 0 30 15 15 0 0 0 0-30M24 15v9l6 4"],
    person: ["M20 14a6 6 0 1 0 0 12 6 6 0 0 0 0-12M8 40c1-7 6-10 12-10s11 3 12 10z", "M20 14a6 6 0 1 0 0 12 6 6 0 0 0 0-12M8 40c1-7 6-10 12-10s11 3 12 10M31 8h10v8h-4l-3 3v-3h-3z"], wait: ["M14 33a10 10 0 0 1 20 0z", "M7 33h34M14 33a10 10 0 0 1 20 0M24 13v5M10.500 19.500l3.500 3.500M37.500 19.500L34 23M13 39h22"],
    excel: ["M10 9h19l9 9v21H10z", "M10 9h19l9 9v21H10zM29 9v9h9M16 23h16M16 29h16M16 35h16M24 23v12"], slides: ["M8 10h32v21H8z", "M8 10h32v21H8zM24 31v4M17 40l7-5 7 5M15 26v-4M21 26v-9M27 26v-6M33 26V15"], note: ["M11 8h26v24l-8 8H11z", "M11 8h26v24l-8 8H11zM29 40v-8h8M17 17c2-3 4-3 5 0s3 3 5 0 3-2 4-1M17 25h9"],
    email: ["M7 12h34v25H7z", "M7 12h34v25H7zM7 13l17 14 17-14"], show: ["M24 18a6 6 0 1 0 0 12 6 6 0 0 0 0-12", "M6 24c5-8 11-12 18-12s13 4 18 12c-5 8-11 12-18 12S11 32 6 24zM24 18a6 6 0 1 0 0 12 6 6 0 0 0 0-12"], lines: ["M31 9l7 7-17 17-9 2 2-9z", "M31 9l7 7-17 17-9 2 2-9zM27 13l7 7M8 41h32"],
    together: ["M9 15h20v25H9z", "M9 15h20v25H9zM16 15V8h23v25H29M14 23h10M14 28h10M14 33h6"], film: ["M8 19h32v20H8z", "M8 19h32v20H8zM8 19l-1.500-6 31-6.500 1.500 6L8 19M16 11l5 5.500M25 9l5 5.500M21 25.500l8 4-8 4z"], thing: ["M8 12h32v9H8z", "M8 12h32v25H8zM8 21h32M14 28h10M14 32h16M33 16.500h.01"], people: ["M24 10a7 7 0 1 0 0 14 7 7 0 0 0 0-14M10 40c1-8 6-12 14-12s13 4 14 12z", "M24 10a7 7 0 1 0 0 14 7 7 0 0 0 0-14M10 40c1-8 6-12 14-12s13 4 14 12z"],
    projects: ["M13 10h22l-5 7 5 7H13z", "M13 41V8M13 10h22l-5 7 5 7H13"], papers: ["M8 11h32v9H8z", "M8 11h32v9H8zM11 20v19h26V20M19 27h10"], files: ["M7 13h12l4 5h18v20H7z", "M7 13h12l4 5h18v20H7z"], places: ["M10 22h28v7H10z", "M10 8v32M38 8v32M10 14h28M10 22h28M10 30h28M10 38h28M15 14v8M23 14v8M28 22v8"],
    orders: ["M12 9h24v31H12z", "M12 9h24v31H12zM18 17h12M18 23h12M20 31h9M26 28l3 3-3 3"], work: ["M7 11h13v10H7zM28 27h13v10H28z", "M7 11h13v10H7zM28 27h13v10H28zM20 16h7a7 7 0 0 1 7 7v4"], app: ["M8 11h32v7H8z", "M8 11h32v27H8zM8 18h32M12 14.500h.01M16 14.500h.01M15 25h8v7h-8zM28 26h6M28 31h6"],
  };
  const pic = (name, size = 40) => { const [fill, line] = PICS[name] || PICS.table; return svg("svg", { viewBox: "0 0 48 48", width: size, height: size, class: "fw-pic", "aria-hidden": "true" }, svg("path", { class: "fw-pic__f", d: fill }), svg("path", { class: "fw-pic__l", d: line })); };
  const strip = (steps) => h("span", { class: "fw-strip", "aria-hidden": "true" }, steps.slice(0, 9).map((s) => h("i", {}, pic(s.picture, 24))));
  const strip_words = (steps) => steps.map((s) => s.title).join(", then ");

  /* ---- a small look at what came of a step ---- */
  function peek(k) {
    if (k.kind === "rows" && k.rows.length) return h("span", { class: "fw-peek fw-peek--rows" }, k.rows.slice(0, 3).map((r) => h("span", {}, r.slice(0, 2).map((c) => h("i", {}, nice(c) || "-")))));
    if (k.kind === "slide" && k.slide) { const s = k.slide, bars = s.bars?.values?.length ? s.bars.values : [], top = Math.max(1, ...bars.map(Math.abs)); return h("span", { class: "fw-peek fw-peek--slide" }, h("span", {}, h("i", {}), bars.length ? h("em", {}, bars.slice(-9).map((v) => h("u", { style: `height:${Math.max(8, Math.abs(v) / top * 100)}%` }))) : s.kpis ? h("em", { class: "is-kpi" }, s.kpis.slice(0, 3).map(() => h("u"))) : h("em", { class: "is-text" }, h("u"), h("u"), h("u")))); }
    if (k.kind === "parts") return h("span", { class: "fw-peek fw-peek--rows" }, k.names.map((n) => h("span", {}, h("i", {}, n))));
    const text = k.kind === "lines" && k.lines.length ? k.lines[0].text : k.more || k.text;
    return h("span", { class: "fw-peek fw-peek--text" }, text);
  }
  const soon = (iso) => { const n = Co.daysFrom(iso); return n === 1 ? "tomorrow" : n !== null && n < 7 ? "on " + Co.day(iso).toLocaleDateString("en-GB", { weekday: "long" }) : "on " + Co.niceDay(iso); };
  const SAYS = { working: () => "Working on it", you: () => "Waits for you", day: (s) => "Goes on " + soon(s.until), stopped: () => "Stopped here", done: (s) => s.look?.text || "Done" };
  const MARK = { working: "", you: "", done: "M4.500 9.500l3 3 6-7", stopped: "M9 5v5M9 13v.01", day: "M9 5.500V9l2.500 1.500" };
  const mark = (state) => h("span", { class: "fw-mark", "data-state": state, "aria-hidden": "true" }, svg("svg", { viewBox: "0 0 18 18" }, svg("circle", { cx: 9, cy: 9, r: 7.6 }), MARK[state] && svg("path", { d: MARK[state] })));

  /* ---- the picture ---- */
  const END = 84;
  function board({ get, pick, small }) {   /* get: {flow, run, chosen}. The element redraws itself when its room changes */
    const el = h("div", { class: "fw-board" + (small ? " fw-board--small" : ""), role: "group" }); let room = 0, held = "";
    const fits = (p, w) => p.w + END <= w;
    function draw() {
      const { flow, run, chosen } = get(), P = flow.picture, w = el.clientWidth || room; if (!w) return; room = w;
      const wide = small || w < 620 ? null : P.wide.find((p) => fits(p, w) && p.bands < 4) || null, p = wide || P.down, focus = el.contains(document.activeElement) ? document.activeElement.dataset.id : "";
      const down = !wide, W = down ? Math.min(w, 460) : p.w + END, H = p.h + (down ? 62 : 0), grow = down ? W - p.w : 0, order = p.cards.map((c) => c.id), steps = run?.steps || {};
      const key = JSON.stringify([flow.id, flow.version, W, down, run?.id, run?.tick, chosen]); if (key === held) return; held = key;
      const on = (id) => steps[id]?.state || "", last = p.cards.at(-1), lines = svg("svg", { class: "fw-lines", width: W, height: H, "aria-hidden": "true" });
      for (const x of p.lines) { const a = on(x.from), b = on(x.to); lines.append(svg("path", { d: x.d, class: "fw-line" + (a === "done" && b && b !== "waiting" ? " is-done" : "") + (b === "working" ? " is-live" : "") + (chosen && (x.from === chosen || x.to === chosen) ? " is-near" : "") })); }
      const over = run?.state === "done", ex = down ? last.x + 34 : last.x + last.w, ey = down ? last.y + last.h : last.y + last.h / 2;
      lines.append(svg("path", { class: "fw-line fw-line--you" + (over ? " is-done" : ""), d: down ? `M${ex} ${ey}V${ey + 22}` : `M${ex} ${ey}H${ex + 26}` }));
      const cards = p.cards.map((c, n) => {
        const t = P.cards[c.id], s = steps[c.id] || {}, state = s.state || "", look = state === "done" && s.look, said = SAYS[state]?.(s) || t.line, feeds = p.lines.filter((x) => x.to === c.id).map((x) => P.cards[x.from].title);
        const label = `Step ${n + 1} of ${order.length}: ${t.title}${t.line ? ", " + t.line : ""}.${feeds.length ? ` After ${feeds.join(" and ")}.` : ""}${state && state !== "waiting" ? ` ${said}.` : ""}${t.missing ? " " + t.missing : ""}`;
        return h("button", { type: "button", class: "fw-card" + (look ? " has-look" : ""), "data-id": c.id, "data-k": c.id, "data-state": state || null, "data-off": t.missing ? "" : null, "aria-label": label, "aria-pressed": pick ? String(chosen === c.id) : null, tabindex: (chosen && order.includes(chosen) ? chosen === c.id : n === 0) ? "0" : "-1", style: `left:${c.x}px;top:${c.y}px;width:${c.w + grow}px;height:${c.h}px`, onclick: () => pick?.(c.id) },
          h("span", { class: "fw-card__top" }, look && !down ? peek(look) : pic(t.picture, down ? 34 : 44)), h("span", { class: "fw-card__say" }, h("b", {}, t.title), h("small", {}, t.missing && !state ? "Cannot run now" : said)), state && state !== "waiting" ? mark(state) : null);
      });
      const you = h("span", { class: "fw-you" + (over ? " is-done" : ""), style: down ? `left:${ex - 17}px;top:${ey + 22}px` : `left:${ex + 26}px;top:${ey - 17}px` }, h("i", {}, icon("person")), h("em", {}, down ? "Ends with you. Nothing is sent." : "You"));
      el.setAttribute("aria-label", `${flow.name}: ${some(order.length, "step")}. Arrow keys go along the lines.`); el.classList.toggle("is-down", down);
      el.replaceChildren(h("div", { class: "fw-field", style: `width:${W}px;height:${H}px` }, lines, cards, you)); el.shape = { p, down };
      if (focus) el.querySelector(`[data-id="${CSS.escape(focus)}"]`)?.focus({ preventScroll: true });
    }
    /* Along the lines: the arrow that points the way of the work goes to what comes next, the other one back, and the two across go to what stands beside it. */
    el.addEventListener("keydown", (e) => {
      const at = e.target.closest?.(".fw-card")?.dataset.id; if (!at || !el.shape || e.ctrlKey || e.metaKey || e.altKey) return; const { p, down } = el.shape, by = Object.fromEntries(p.cards.map((c) => [c.id, c])), here = by[at], first = p.cards;
      const next = p.lines.filter((x) => x.from === at).map((x) => by[x.to]), back = p.lines.filter((x) => x.to === at).map((x) => by[x.from]), near = (list) => [...list].sort((a, b) => Math.abs(a.y - here.y) + Math.abs(a.x - here.x) - Math.abs(b.y - here.y) - Math.abs(b.x - here.x))[0], row = first.indexOf(here);
      const beside = (d) => near(p.cards.filter((c) => c.x === here.x && (d > 0 ? c.y > here.y : c.y < here.y))), to = { [down ? "ArrowDown" : "ArrowRight"]: () => down ? first[row + 1] : near(next), [down ? "ArrowUp" : "ArrowLeft"]: () => down ? first[row - 1] : near(back), [down ? "ArrowRight" : "ArrowDown"]: () => down ? near(next) : beside(1), [down ? "ArrowLeft" : "ArrowUp"]: () => down ? near(back) : beside(-1), Home: () => first[0], End: () => first.at(-1) }[e.key];
      if (!to) return; e.preventDefault(); e.stopPropagation(); const go = to(); if (!go) return;
      el.querySelectorAll(".fw-card").forEach((c) => { c.tabIndex = c.dataset.id === go.id ? 0 : -1; if (c.dataset.id === go.id) { c.focus(); c.scrollIntoView({ block: "nearest", inline: "nearest" }); } });
    });
    new ResizeObserver(() => { if (el.clientWidth && el.clientWidth !== room) draw(); }).observe(el);
    el.draw = draw; return el;
  }

  /* ---- a draft, whole ---- */
  const grid = (cols, rows) => { const nums = cols.map((_, i) => rows.some((r) => r[i]) && rows.every((r) => !r[i] || isNum(r[i]))); return h("div", { class: "fw-grid scroll", tabindex: "0", role: "region", "aria-label": "Rows" }, h("table", { class: "grid" }, h("thead", {}, h("tr", {}, cols.map((c, i) => h("th", { class: nums[i] ? "num" : null }, cap(c))))), h("tbody", {}, rows.map((r) => h("tr", {}, r.map((v, i) => h("td", { class: nums[i] ? "num" : null }, nice(v)))))))); };
  function slide(s, i, n) {
    const bars = s.bars?.values?.length > 1 ? s.bars : null, top = bars && Math.max(...bars.values.map(Math.abs), 1);
    return h("figure", { class: "fw-slide", "aria-label": `Slide ${i + 1} of ${n}` }, h("b", {}, s.title), s.kpis ? h("dl", {}, s.kpis.slice(0, 2).map((k) => h("div", {}, h("dd", {}, k.value), h("dt", {}, k.label)))) : bars ? h("div", { class: "fw-slide__b", role: "img", "aria-label": bars.title || "A chart" }, bars.values.map((v) => h("i", { style: `height:${Math.max(4, Math.abs(v) / top * 100)}%` }))) : s.points ? h("ul", {}, s.points.slice(0, 3).map((p) => h("li", {}, p.title || p.text))) : s.table ? h("ul", {}, s.table.rows.slice(0, 3).map((r) => h("li", {}, r.slice(0, 2).join("  ")))) : s.sub && h("p", {}, s.sub), h("figcaption", {}, i + 1));
  }
  function draft(d) {
    const file = d.file && h("a", { class: "btn", href: d.file.url, download: d.file.name }, icon("down"), d.form === "slides" ? "PowerPoint file" : d.form === "table" ? "Excel file" : "Mail file"), copy = (text) => btn("Copy", async () => { try { await navigator.clipboard.writeText(text); Co.said("Copied"); } catch { Co.said("This browser does not let a page copy. Select the words instead."); } }, { class: "btn--quiet btn--small" });
    let inner;
    if (d.parts) return h("div", { class: "fw-parts" }, d.parts.map((p) => h("section", {}, draft(p))));
    if (d.form === "table") inner = [d.rows.length ? grid(d.columns.map((c) => c.name), d.rows) : h("p", { class: "mute" }, "Nothing was found, so the list is empty."), d.total > d.rows.length && h("p", { class: "mute small" }, `The first ${d.rows.length} of ${d.total.toLocaleString("en-GB")}. ${d.file ? "The file holds more." : ""}`)];
    else if (d.form === "slides") inner = h("div", { class: "fw-slides", tabindex: "0", role: "region", "aria-label": "Slides" }, d.slides.map((s, i) => slide(s, i, d.slides.length)));
    else if (d.lines) inner = d.lines.length ? h("ul", { class: "fw-msgs" }, d.lines.map((x) => h("li", {}, h("b", {}, x.to), h("p", {}, x.text), copy(x.text)))) : h("p", { class: "mute" }, d.text);
    else if (d.form === "email") inner = h("div", { class: "fw-letter" }, h("p", {}, h("span", { class: "mute" }, "To "), d.to || "No address on record"), h("b", {}, d.subject), h("p", {}, d.body), copy(d.body));
    else inner = h("div", { class: "fw-letter" }, h("p", {}, d.text), copy(d.text));
    return h("article", { class: "fw-draft" }, h("header", {}, h("h3", {}, d.title), h("div", { class: "acts" }, file, d.go && link("Open it", "#/" + d.go, "btn"))), inner, d.source && h("p", { class: "mute small" }, "From: " + d.source));
  }

  /* ---- one piece of work ---- */
  const phone = () => innerWidth < 760, $page = () => document.getElementById("page"); let told = null, sheeted = false, F = null, run = null, chosen = "", B = null, box = null, below = null, tell_ = null, top_ = null, bar_ = null, poll = 0, fit = null, busy = "", unticked = new Set();
  const can = () => F?.can_change !== false, going = () => run?.state === "going";
  function took(f) { const c = F?.can_change; F = { ...f, can_change: f.can_change ?? c, model: f.model ?? F?.model }; if (chosen && !F.picture.cards[chosen]) chosen = ""; fit = null; paint(); under(); }
  /* Every change goes through here: what the person saw goes with it, and a newer one is shown and not written over. */
  async function change(what, body = {}, done) {
    if (busy) return; busy = what; try { const f = await post(`/${F.id}/${what}`, { tick: F.tick, ...body }); if (what !== "keep" && what !== "switch") run = null; took(f); if (done) Co.said(done, F.can_undo && what !== "keep" && what !== "switch" ? { text: "Undo", run: () => change("version", { to: "undo" }) } : null); return true; }
    catch (e) { if (e.status === 409) { Co.said(e.message + " This is the latest."); await load(F.id); paint(); } else throw e; } finally { busy = ""; }
  }
  const act = (fn) => () => Co.act(fn);
  async function load(id) { F = await api("/flows/" + enc(id)); run = F.run && F.run.version === F.version ? F.run : null; }
  function follow() {
    clearTimeout(poll); if (!run || !box?.isConnected || !["going", "waits", "asks"].includes(run.state)) return;
    poll = setTimeout(async () => { try { const now = await api(`/flows/runs/${run.id}?since=${run.tick}`); if (!now.same) { const was = run.state; run = now; if (was !== now.state && now.state === "asks") unticked = new Set(); if (was !== now.state && now.state !== "going") chosen = ""; paint(); } } catch { /* the bar says offline */ } follow(); }, going() ? 450 : 8000);
  }
  async function start(kind) { chosen = ""; run = await post(`/${F.id}/${kind}`); unticked = new Set(); paint(); follow(); }
  async function ofRun(what, body) { run = await post(`/runs/${run.id}/${what}`, body); paint(); follow(); }

  function paint() {
    if (!box) return; const drawn = JSON.stringify([F.version, F.tick, F.kept, run?.state, run?.trying, busy]);
    if (top_.dataset.now !== drawn) { top_.dataset.now = drawn; top_.replaceChildren(...head()); }
    const at = run && F.steps.find((s) => !["done", "waiting"].includes(run.steps[s.id]?.state)), said = !run ? "" : run.state === "done" ? "Done. What came out is below." : at ? `${F.picture.cards[at.id].title}: ${SAYS[run.steps[at.id].state]?.(run.steps[at.id])}` : ""; if (tell_.textContent !== said) tell_.textContent = said;
    told?.({ flow: F, run, chosen }); B.draw(); if (!below.contains(document.activeElement) || !/^(INPUT|TEXTAREA)$/.test(document.activeElement.tagName)) under();
  }
  function head() {
    const r = F.routine, name = h("h1", { "data-record": F.id, class: can() ? "is-edit" : null }, F.name);
    if (can()) name.addEventListener("click", () => Look.edit(name, { value: F.name, label: "Name", max: 80, save: act2((v) => change("clock", { name: v }, "Name changed")) }));
    const when = h("button", { type: "button", class: "fw-when", disabled: !can(), onclick: clock }, icon("clock"), F.when);
    const small = phone(), undo = { text: "Undo", icon: "undo", off: !F.can_undo, run: act(() => change("version", { to: "undo" })) }, redo = { text: "Redo", icon: "redo", off: !F.can_redo, run: act(() => change("version", { to: "redo" })) }, runs = { text: "Run it now", icon: "play", run: act(() => start("run")) };
    const more = [...(small ? [undo, redo, !F.kept && runs, "-"].filter(Boolean) : []), { text: "Earlier versions", icon: "history", run: versions }, F.kept && r && { text: r.on ? "Stop it coming back" : "Let it come back again", icon: r.on ? "stop" : "play", run: act(() => change("switch", { on: !r.on }, r.on ? "It does not come back by itself now" : "It comes back again")) }, { text: "Copy the sentence", icon: "file", off: !F.say, run: async () => { try { await navigator.clipboard.writeText(F.say); Co.said("Copied"); } catch { Co.said("This browser does not let a page copy."); } } }, "-",
      { text: "Put away", icon: "bin", bad: true, run: act(async () => { const id = F.id; await post(`/${id}/away`); Co.said("Put away", { text: "Undo", run: async () => { await post(`/${id}/back`); Co.go("flows/" + id); } }); Co.go("flows"); }) }].filter(Boolean);
    const acts = !can() ? [] : going() ? [btn("Stop", act(() => ofRun("stop")), {})] : [
      ...(small ? [] : [undo, redo].map((x) => h("button", { type: "button", class: "icon", "aria-label": x.text, title: x.text, disabled: x.off, onclick: x.run }, icon(x.icon)))),
      btn("Try it", act(() => start("try")), { title: "Runs on today's data and keeps nothing" }), (!small || F.kept) && btn("Run it now", runs.run, { class: F.kept ? "btn--main" : "" }), !F.kept && btn("Keep it", act(async () => { await change("keep", {}, ""); Co.said(F.at ? `Kept. ${F.when}, Netie prepares it for you` : "Kept"); }), { class: "btn--main" }), h("button", { type: "button", class: "icon more", "aria-label": "More", "aria-haspopup": "menu", onclick: (e) => Look.menu(e.currentTarget, more) }, icon("more"))];
    const lines = [...F.notes.map((n) => [n, ""])];
    if (F.only_you) lines.push(["Only you see this until you keep it.", ""]);
    if (F.kept && r && !r.same) lines.push([`What comes back by itself is still version ${r.version}. This is version ${F.version}.`, "Use this one from now on"]); else if (F.kept && F.at && !r) lines.push(["It has a time, but it does not come back by itself yet.", "Let it come back"]);
    if (F.kept && r && !r.on) lines.push(["It is stopped and does not come back by itself.", ""]); else if (r?.on && r.next && r.same) lines.push([`Next on ${Co.niceDay(Co.iso(Co.stamp(r.next)), true)}, ${Co.clock(Co.stamp(r.next))}.`, ""]);
    return [h("header", { class: "head" }, h("div", {}, name, h("p", { class: "lead" }, when)), h("div", { class: "acts" }, acts)), lines.length ? h("ul", { class: "fw-notes" }, lines.map(([t, b]) => h("li", {}, Co.linked(t), b && can() && [" ", h("button", { type: "button", class: "plain", onclick: act(() => change("keep", {}, "Changed from now on")) }, b)]))) : null].filter(Boolean);
  }
  const act2 = (fn) => (v) => Co.act(() => fn(v));

  /* What stands under the picture: the pressed card, a question, or what came out. */
  function under() {
    const s = chosen && run?.steps?.[chosen], kids = [];
    if (chosen && !sheeted) kids.push(card(chosen, s));
    else if (run?.state === "asks") kids.push(question());
    else if (run?.state === "done" && run.result) { if (can()) kids.push(words()); kids.push(h("section", { class: "fw-out" }, run.trying && h("p", { class: "fw-try" }, h("b", {}, "This was a try. "), "Nothing was kept or changed. ", F.kept ? "Run it to keep the drafts." : "Keep it or run it when it looks right."), draft(run.result))); }
    else if (run?.state === "stopped") { const [id, x] = Object.entries(run.steps).find(([, x]) => x.state === "stopped") || []; if (x) kids.push(h("section", { class: "fw-stop" }, h("h2", {}, `It stopped at "${F.picture.cards[id]?.title}"`), h("p", {}, x.why), x.do && h("p", { class: "mute" }, x.do), can() && h("div", { class: "acts" }, btn("Go on", act(() => ofRun("go-on")), { class: "btn--main" }), btn("Look at this step", () => choose(id))))); }
    else if (run?.state === "waits") { const x = Object.values(run.steps).find((x) => x.state === "day"); kids.push(h("section", { class: "fw-stop is-calm" }, h("h2", {}, "It goes on by itself " + soon(x?.until || run.until)), h("p", { class: "mute" }, "What was read before is read again on that day."), can() && h("div", { class: "acts" }, btn("End it here", act(() => ofRun("stop")))))); }
    if ((!chosen || sheeted) && can() && !going() && !kids.some((k) => k.classList.contains("fw-say")) && run?.state !== "asks") kids.push(words());
    below.replaceChildren(...kids);
  }
  function choose(id) {
    chosen = chosen === id ? "" : id; fit = null; sheeted = !!chosen && phone(); told?.({ flow: F, run, chosen }); B.draw(); under(); if (!chosen) return;
    if (sheeted) { const s = Look.sheet({ title: F.picture.cards[id].title, body: [card(id, run?.steps?.[id])], onclose: () => { sheeted = false; if (chosen === id) chosen = ""; B.draw(); under(); } }); s.el.classList.add("fw-sheet"); fill(id, () => s.el.querySelector(".fw-step"), s); }
    else { fill(id, () => below.querySelector(".fw-step")); requestAnimationFrame(() => below.firstElementChild?.scrollIntoView({ block: "nearest", behavior: Look.calm?.() ? "auto" : "smooth" })); }
  }
  async function fill(id, where, sheet) { try { const got = await api(`/flows/${F.id}/steps/${enc(id)}`); if (chosen !== id) return; fit = { id, ...got }; const old = where(); old?.replaceWith(card(id, run?.steps?.[id], sheet)); } catch (e) { if (e.status !== 404) Co.said(e.message); } }

  function card(id, s, sheet) {
    const t = F.picture.cards[id], ready = fit?.id === id ? fit : null, shut = () => { sheet?.close(); }, open = can() && !going();
    const set = (name) => act2((v) => change("press", { how: "set", step: id, with: { [name]: v } }, "Changed").then(() => { if (chosen === id) fill(id, () => (sheet?.el || below).querySelector(".fw-step"), sheet); }));
    const more = (label, list, how, ico) => list?.length ? h("button", { type: "button", class: "btn btn--small", "aria-haspopup": "menu", onclick: (e) => Look.menu(e.currentTarget, list.map((x) => ({ text: x.says, icon: "flows", run: () => add(x, how, id, shut) })), { title: label }) }, ico && icon(ico), label) : null;
    const look = s?.state === "done" ? s.look : null;
    return h("section", { class: "fw-step", "data-step": id }, h("div", { class: "fw-step__a" }, h("header", {}, pic(t.picture, 40), h("div", {}, h("h2", {}, t.words), h("p", { class: "mute" }, t.missing || (t.you ? "The work stops here until you say which rows go on." : `Gives ${{ table: "rows to the next step", figures: "your figures to the next step", talk: "what people said or wrote to the next step", draft: "a draft for you" }[t.gives]}.`))), !sheet && h("button", { type: "button", class: "icon", "aria-label": "Close", onclick: () => choose(id) }, icon("close"))),
      !open ? null : !ready ? h("div", { class: "bones", role: "status", "aria-label": "Loading" }, h("div", { class: "bone" })) : [ready.fields.length ? h("div", { class: "fields" }, ready.fields.map((f) => field(f, set(f.name)))) : null,
        h("div", { class: "acts" }, more("Use another step here", ready.instead, "instead", "move"), more("Add a step after it", ready.after, "after", "plus"), more("Also make", ready.also, "also", "plus"), ready.can_go && h("button", { type: "button", class: "btn btn--small btn--quiet btn--bad", onclick: act(async () => { shut(); await change("press", { how: "out", step: id }, "Taken out"); }) }, "Take it out"))]),
      s && s.state !== "waiting" && h("div", { class: "fw-step__b" }, h("h3", {}, { done: "What came of it", working: "Working on it", you: "Waits for you", day: "Goes on " + (s.until ? soon(s.until) : "later"), stopped: "Why it stopped" }[s.state]),
        s.state === "stopped" ? [h("p", {}, Co.linked(s.why)), s.do && h("p", { class: "mute" }, s.do), open && btn("Go on", act(async () => { shut(); await ofRun("go-on"); }), { class: "btn--main btn--small" })] : look && [look.kind === "rows" && look.rows.length ? grid(look.columns, look.rows) : look.kind === "lines" ? h("ul", { class: "fw-msgs" }, look.lines.map((x) => h("li", {}, h("b", {}, x.to), h("p", {}, x.text)))) : look.kind === "slide" && look.slide ? slide(look.slide, 1, 2) : look.kind === "parts" ? h("ul", {}, look.names.map((n) => h("li", {}, n))) : h("p", {}, look.more || look.text), look.total > 3 && h("p", { class: "mute small" }, `${look.text} in all.`)], s.notes?.map((n) => h("p", { class: "mute small" }, n))));
  }
  let fieldN = 0;
  function field(f, save, value = f.value) {
    const id = "fw" + ++fieldN; let input;
    if (f.kind === "choice") input = h("select", { id, name: f.name, class: "input", onchange: (e) => save?.(e.target.value) }, !f.options.some((o) => String(o.value) === String(value ?? "")) && h("option", { value: value ?? "", selected: true }, value || "Choose"), f.options.map((o) => h("option", { value: o.value, selected: String(o.value) === String(value ?? "") }, o.text)));
    else if (f.kind === "yes") input = h("input", { id, name: f.name, type: "checkbox", class: "check", checked: value === true, onchange: (e) => save?.(e.target.checked) });
    else if (f.kind === "columns") { const on = new Set(value || []); input = h("div", { class: "fw-ticks", role: "group", "aria-label": f.label }, f.options.map((o) => h("label", {}, h("input", { type: "checkbox", class: "check", name: f.name, value: o.value, checked: on.has(o.value), onchange: () => { const now = [...input.querySelectorAll("input:checked")].map((x) => x.value); if (now.length) save?.(now); } }), o.text))); }
    else if (f.kind === "customer") { input = h("select", { id, name: f.name, class: "input", onchange: (e) => save?.(e.target.value) }, h("option", { value: value || "" }, value ? "Loading" : "Choose")); Co.accounts().then((all) => input.replaceChildren(!value && h("option", { value: "" }, "Choose"), ...all.map((a) => h("option", { value: a.id, selected: a.id === value }, a.name)))).catch(() => {}); }
    else input = h("input", { id, name: f.name, class: "input", type: f.kind === "number" ? "number" : "text", min: f.kind === "number" ? 1 : null, max: f.kind === "number" ? 60 : null, maxlength: 200, value: value ?? "", onchange: (e) => save?.(f.kind === "number" ? Number(e.target.value) : e.target.value.trim()) });
    return h("div", { class: "field" + (f.kind === "columns" ? "" : " field--half") + (f.kind === "yes" ? " fw-yes" : "") }, h("label", { for: id }, f.label), input);
  }
  /* A step that needs a word first asks for it in a small form, everything else goes in with one press. */
  function add(x, how, id, shut) {
    const go = async (given) => { const was = chosen; chosen = ""; try { await change("press", { how, step: id, does: x.does, with: given }, how === "instead" ? "Another step is in its place" : "Added"); } catch (e) { chosen = was; throw e; } };
    if (!x.needs.length) return Co.act(async () => { shut(); await go(x.with); });
    const wrong = h("p", { class: "err", role: "alert" }), form = h("form", { onsubmit: async (e) => { e.preventDefault(); wrong.textContent = ""; const given = { ...x.with }; for (const f of x.fields) { const all = [...form.querySelectorAll(`[name="${f.name}"]`)]; if (!all.length) continue; const v = f.kind === "columns" ? all.filter((i) => i.checked).map((i) => i.value) : f.kind === "yes" ? all[0].checked : f.kind === "number" ? Number(all[0].value) : all[0].value.trim(); if (v !== "" && v !== 0) given[f.name] = v; else delete given[f.name]; } try { await go(given); s.close(); shut(); } catch (err) { wrong.textContent = err.message; } } }, h("div", { class: "fields" }, x.fields.map((f) => field(f, null, x.with[f.name] ?? f.value))), wrong, h("div", { class: "box__do" }, btn("Cancel", () => s.close()), h("button", { type: "submit", class: "btn btn--main" }, "Put it in")));
    const s = Look.sheet({ title: x.says, body: [form] }); form.querySelector("input,select")?.focus();
  }

  function question() {
    const a = run.ask, all = a.rows.length, boxes = [], n = () => all - unticked.size, main = btn("", act(() => ofRun("answer", { yes: true, rows: a.rows.map((_, i) => i).filter((i) => !unticked.has(i)) })), { class: "btn--main" }), whole = h("input", { type: "checkbox", class: "check", "aria-label": "All of them", onchange: () => { unticked = new Set(whole.checked ? [] : a.rows.map((_, i) => i)); boxes.forEach((b) => { b.checked = whole.checked; }); say(); } });
    const say = () => { main.textContent = n() === all ? `Go on with all ${all}` : `Go on with ${n()}`; main.disabled = !n(); whole.checked = n() === all; whole.indeterminate = n() > 0 && n() < all; };
    const tick = (r, i) => { const b = h("input", { type: "checkbox", class: "check", checked: !unticked.has(i), "aria-label": r[a.first[0]] || `Row ${i + 1}`, onchange: () => { if (b.checked) unticked.delete(i); else unticked.add(i); say(); } }); boxes.push(b); return b; }, press = (b) => (e) => { if (e.target !== b && !getSelection()?.toString()) b.click(); };
    const el = h("section", { class: "fw-ask" }, h("header", {}, h("div", {}, h("h2", {}, a.question), h("p", { class: "mute" }, "Untick what should not go on. Nothing is sent: you get drafts to read.")), can() && h("div", { class: "acts" }, btn("No, end it here", act(() => ofRun("answer", { yes: false }))), main)),
      phone() ? h("ul", { class: "fw-pick" }, h("li", { class: "mute" }, whole, "All of them"), a.rows.map((r, i) => { const b = tick(r, i), more = r.filter((v, k) => v && k !== a.first[0] && !/^(task|id)$/i.test(a.columns[k].key)).map(nice).join(", "); return h("li", { onclick: press(b) }, b, h("span", {}, h("b", {}, r[a.first[0]] || `Row ${i + 1}`), h("small", { class: "mute" }, more))); })) : h("div", { class: "fw-grid scroll", tabindex: "0", role: "region", "aria-label": "Rows to choose from" }, h("table", { class: "grid" }, h("thead", {}, h("tr", {}, h("th", {}, whole), a.columns.map((c) => h("th", {}, cap(c.name))))), h("tbody", {}, a.rows.map((r, i) => { const b = tick(r, i); return h("tr", { onclick: press(b) }, h("td", {}, b), r.map((v) => h("td", {}, nice(v)))); })))), a.total > all && h("p", { class: "mute small" }, `The first ${all} of ${a.total}.`));
    say(); return el;
  }

  /* One field that asks in a sentence. what: the words on it, go(text) */
  function sayBox({ label, hint, ok, go, big, stay }) {
    const wrong = h("div", { class: "fw-wrong", role: "alert" }), area = h("textarea", { class: "input", rows: 1, maxlength: 600, "data-k": "fw-say", ...Co.keeps(stay), "aria-label": label, placeholder: hint, oninput: () => { area.style.height = "auto"; if (area.value) area.style.height = Math.min(160, area.scrollHeight) + "px"; } }), send = h("button", { type: "submit", class: big ? "btn btn--main" : "btn" }, ok);  /* one green button a page: beside a picture it is Run it now */
    const form = h("form", { class: "fw-say" + (big ? " fw-say--big" : ""), onsubmit: async (e) => { e?.preventDefault(); const text = area.value.trim(); if (!text) { area.focus(); return; } wrong.replaceChildren(); send.disabled = true; const was = send.textContent, back = Co.sent(area); send.textContent = "Drawing"; form.classList.add("is-busy"); try { await go(text); } catch (x) { back(); if (form.isConnected) tell(x); else Co.said(x.message); } finally { send.disabled = false; send.textContent = was; form.classList.remove("is-busy"); } } }, h("div", { class: "fw-say__in" }, area, send), wrong);
    const tell = (x) => { wrong.replaceChildren(h("p", {}, x.message.split(" This would work")[0]), x.offer?.length ? h("div", { class: "fw-offer" }, "This would work: ", x.offer.map((o) => h("button", { type: "button", class: "plain", onclick: () => { area.value = o; form.requestSubmit(); } }, o))) : ""); };
    area.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); } }); form.set = (t) => { area.value = t; area.focus(); area.dispatchEvent(new Event("input", { bubbles: true })); }; if (area.value) requestAnimationFrame(() => area.dispatchEvent(new Event("input"))); return form;
  }
  /* Co.api gives only the words of a refusal, so the sentences that would work are asked for here. */
  async function asked(path, body, root = "/flows") {
    const res = await fetch("/crew" + root + path, { method: "POST", headers: { "content-type": "application/json", ...NetieCompany.head() }, body: JSON.stringify(body) }).catch(() => { throw Object.assign(new Error("Netie did not answer. Check that you are connected, then try again."), { status: 0 }); });
    if (res.ok) return res.json(); let d = {}; try { d = (await res.json()).detail; } catch { /* no words came */ } throw Object.assign(new Error(typeof d === "string" ? d : d?.message || "That did not work. Try again."), { status: res.status, offer: Co.rows(d?.offer) });
  }
  const HINTS = ["Ask me first", "Only the first 5", "Also make an Excel list", "Every Monday at 9:00"];
  function words() {
    const form = sayBox({ stay: "flow/" + F.id, label: "Change it in words", hint: phone() ? "Change it in words" : "Change it in words, or press a card", ok: "Change", go: async (text) => { try { const f = await asked(`/${F.id}/say`, { tick: F.tick, say: text }); run = null; took(f); $page().scrollTop = 0; Co.said("Changed", { text: "Undo", run: () => change("version", { to: "undo" }) }); } catch (e) { if (e.status === 409) { await load(F.id); paint(); } throw e; } } });
    form.append(h("p", { class: "fw-hints" }, "Such as ", HINTS.map((t) => h("button", { type: "button", class: "plain", onclick: () => form.set(t) }, t)))); return form;
  }

  function clock() {
    let on = !!F.at, days = new Set(F.days); const time = h("input", { type: "time", class: "input", value: F.at || "08:00", "aria-label": "Time" }), wrong = h("p", { class: "err", role: "alert" }), chips = h("div", { class: "fw-days", role: "group", "aria-label": "Days" }), part = h("div", { class: "fw-clock" }, h("div", { class: "field" }, h("label", {}, "At"), time), h("div", { class: "field" }, h("label", {}, "On"), chips, h("small", { class: "mute" }, "No day chosen means every day.")));
    const draw = () => { chips.replaceChildren(...DAYS.map(([k, t]) => h("button", { type: "button", "aria-pressed": String(days.has(k)), onclick: () => { if (days.has(k)) days.delete(k); else days.add(k); draw(); } }, t))); part.hidden = !on; pick.querySelectorAll("button").forEach((b, i) => b.setAttribute("aria-pressed", String(!!i === on))); };
    const pick = h("div", { class: "fw-days fw-days--two", role: "group", "aria-label": "When" }, h("button", { type: "button", onclick: () => { on = false; draw(); } }, "When I ask"), h("button", { type: "button", onclick: () => { on = true; draw(); } }, "By itself"));
    const s = Look.sheet({ title: "When should this be done?", body: [pick, part, wrong], actions: [btn("Cancel", () => s.close()), btn("Set it", async () => { wrong.textContent = ""; try { if (!on && !F.at) { s.close(); return; } await change("clock", on ? { at: time.value, days: [...days] } : { at: "", days: [] }, "Changed"); s.close(); } catch (e) { wrong.textContent = e.message; } }, { class: "btn--main" })] }); draw();
  }
  function versions() {
    const s = Look.sheet({ title: "Earlier versions", side: true, body: [h("ol", { class: "fw-vers" }, F.versions.map((v) => h("li", { class: v.now ? "is-now" : null }, h("div", {}, h("b", {}, `Version ${v.n}`), h("p", {}, v.changed.join(". ")), h("small", { class: "mute" }, `${who(v.by).replace(/^helper:/, "")}, ${Co.niceDay(Co.iso(Co.stamp(v.at)))} ${Co.clock(Co.stamp(v.at))}`)), v.now ? h("span", { class: "mute small" }, "This one") : can() && btn("Go to it", act(async () => { await change("version", { to: v.n }, `This is version ${v.n} again`); s.close(); }), { class: "btn--small" }))))] });
  }

  async function open(el, id) {
    try { await load(id); } catch (e) { if (e.status === 404) { el.append(Co.empty("Nothing at this address", "It was put away, or it is somebody's own drawing.", link("All work", "#/flows", "btn btn--main"))); return; } throw e; }
    chosen = ""; fit = null; box = el; top_ = h("div", { class: "fw-top" }); below = h("div", { class: "fw-below" }); tell_ = h("p", { class: "sr", role: "status" }); B = board({ get: () => ({ flow: F, run, chosen }), pick: choose });
    el.append(top_, h("div", { class: "fw-tray" }, B), tell_, below); paint(); requestAnimationFrame(() => { B.draw(); follow(); });
  }

  /* ---- all work ---- */
  const WENT = { going: "Running now", asks: "Waits for you", waits: "Waits for a day", done: "Done", stopped: "Stopped on the way" };
  let Q = "", all = null, more_ = 0, READY = null;
  /* Which of the ready-made ones fit is worked out from the business data and can take seconds, so they come when they come: last on the page, where nothing moves away for them. */
  function readyMade() {
    const box = h("div", {}), put = () => box.replaceChildren(...(READY.length ? [Co.section(all.items.length ? "Ready-made" : "Start from one of these", "Each is only a sentence. Take one and change it.", h("ul", { class: "fw-list" }, READY.map((r) => h("li", {}, h("button", { type: "button", class: "fw-row", "data-row": "", onclick: act(async () => { const on = Co.from(), f = await post("", { say: r.say, name: r.name }); on("flows/" + f.id, `"${f.name}" is drawn`); }) }, strip(r.steps), h("span", { class: "fw-row__t" }, h("b", {}, r.name), h("small", {}, r.say)), h("span", { class: "fw-row__s" }, "Take it"))))))] : []));
    if (READY) put(); else api("/flows/ready").then((r) => { READY = r.items; put(); }).catch(() => {}); return box;
  }
  async function list(el) {
    [all, more_] = [await api("/flows" + Co.qs({ q: Q, limit: 60 })), 60];
    const form = all.can_change && sayBox({ stay: "flow", big: true, label: "Say what should happen", hint: "Every Friday, look at late jobs and write one line to each customer", ok: "Draw it", go: async (text) => { const on = Co.from(), f = await asked("", { say: text }); on("flows/" + f.id, `"${f.name}" is drawn`); } });
    const kept = h("div", {}), rows = () => { const k = all.items.filter((x) => x.kept), d = all.items.filter((x) => !x.kept); kept.replaceChildren(...[(k.length > 0 || Q) && Co.section(["What this company does", all.total > 60 || Q ? "" : k.length].filter((x) => x !== ""), null, all.total > 12 || Q ? find() : null, k.length ? h("ul", { class: "fw-list" }, k.map(row)) : h("p", { class: "mute" }, "Nothing has those words.")), d.length > 0 && Co.section("Drawn, not kept yet", null, h("ul", { class: "fw-list" }, d.slice(0, 8).map(row))), all.total > all.items.length && btn(`Show more of ${all.total.toLocaleString("en-GB")}`, act(async () => { const got = await api("/flows" + Co.qs({ q: Q, offset: all.items.length, limit: 60 })); all.items.push(...got.items); rows(); }))].filter(Boolean)); };
    const find = () => h("input", { type: "search", class: "input fw-find", placeholder: "Find by name", "aria-label": "Find by name", value: Q, oninput: Co.later(async (v) => { Q = v; all = await api("/flows" + Co.qs({ q: Q, limit: 60 })); rows(); const f = kept.querySelector(".fw-find"); f?.focus(); f?.setSelectionRange(v.length, v.length); }) });
    rows();
    Co.add(el, [Co.head("Flows", "", link("Company map", "#/constructor", "btn")), form, all.needs_you.length > 0 && h("ul", { class: "fw-needs" }, all.needs_you.map((n) => h("li", {}, h("span", {}, h("b", {}, n.name), " asks: ", n.question), link(all.can_change ? "Answer" : "Look", "#/flows/" + n.flow, "btn btn--ask btn--small")))), kept,
      all.can_change && readyMade(),
      !all.can_change && !all.items.length && Co.empty("No work is drawn yet", "Somebody who may change things can draw it here.")]);
  }
  function row(x) {
    const when = x.last ? `${WENT[x.last.state]}${x.last.trying ? ", a try" : ""}, ${Co.niceDay(Co.iso(Co.stamp(x.last.at)))}` : x.kept ? "Not run yet" : "";
    return h("li", {}, h("a", { class: "fw-row", href: "#/flows/" + x.id, "data-row": "", "aria-label": `${x.name}. ${x.when}. ${strip_words(x.steps)}. ${when}` }, strip(x.steps), h("span", { class: "fw-row__t" }, h("b", { "data-record": x.id }, x.name), h("small", {}, x.when)), h("span", { class: "fw-row__s", "data-state": x.last?.state || null }, when)));
  }

  /* ---- in a chat ---- */
  function chatCard(given) {
    const el = h("section", { class: "fw-chat", "aria-label": "A piece of work" }); let f = null, r = null, t = 0;
    const draw = () => { const b = board({ small: true, get: () => ({ flow: f, run: r, chosen: "" }), pick: () => Co.go("flows/" + f.id) }); el.replaceChildren(h("header", {}, h("b", {}, f.name), h("small", { class: "mute" }, f.when)), ...f.notes.map((n) => h("p", { class: "mute small" }, n)), b, r?.state === "stopped" ? h("p", { class: "small" }, Object.values(r.steps).find((s) => s.why)?.why || "It stopped.") : "", h("div", { class: "acts" }, btn("Try it", act(async () => { r = await post(`/${f.id}/try`); draw(); watch(); }), { class: "btn--small" }), link(r?.state === "done" || r?.state === "asks" ? "See it" : "Open it", "#/flows/" + f.id, "btn btn--small btn--main"))); requestAnimationFrame(b.draw); };
    const watch = () => { clearTimeout(t); if (r?.state !== "going" || !el.isConnected) return; t = setTimeout(async () => { try { const now = await api(`/flows/runs/${r.id}?since=${r.tick}`); if (!now.same) { r = now; draw(); } } catch { /* the bar says offline */ } watch(); }, 600); };
    (async () => { try { f = typeof given === "string" ? await api("/flows/" + enc(given)) : given; r = f.run; draw(); setTimeout(watch, 50); } catch { el.remove(); } })(); return el;
  }
  /* One line for each drawing of a chat. What was drawn a moment ago stands open under it; later it is a line, so that the talk keeps its room. */
  function drawn(f) {
    const el = h("details", { class: "fw-drawn" }, h("summary", {}, icon("flows"), h("b", {}, f.name), h("small", {}, f.when))), show = () => { if (el.open && el.children.length === 1) el.append(chatCard(f)); };
    el.addEventListener("toggle", show); el.open = Date.now() - Co.stamp(f.changed_at) < 6e5; show(); return el;
  }
  /* A chat draws itself again and again, so each has one element that is kept, asked about at most every three seconds and rebuilt only when something is new. */
  const CHATS = new Map();
  function inChat(room) {
    const c = CHATS.get(room) || { el: h("div", { class: "fw-inchat", hidden: true }), at: 0, sig: "", later: 0 }, wait = 3000 - (Date.now() - c.at); CHATS.set(room, c);
    if (wait > 0) { c.later ||= setTimeout(() => { c.later = 0; if (c.el.isConnected) inChat(room); }, wait); return c.el; } c.at = Date.now();
    api("/flows/in/" + enc(room)).then((got) => { const sig = JSON.stringify(got.items.map((f) => [f.id, f.tick])); if (sig !== c.sig) { c.sig = sig; c.el.replaceChildren(...got.items.toReversed().map(drawn)); c.el.hidden = !got.items.length; } }).catch(() => {}); return c.el;
  }
  /* The Constructor puts this same picture beside the map: one engine, one way to change a piece of work. */
  const leave = () => { clearTimeout(poll); box = null; F = null; run = null; told = null; };
  Co.flows = { card: chatCard, inChat, picture: pic, open: (el, id, seen) => { leave(); told = seen; return open(el, id); }, leave, change, add, fitting: (id) => api(`/flows/${F.id}/steps/${enc(id)}`), sayBox, asked, keys };

  Look.needs?.("flows", async () => { try { const got = await api("/flows/waiting"); return (got.can_change ? got.needs_you : []).map((n) => ({ id: "flow-" + n.run, ref: "run/" + n.run, order: 1, who: () => pic("person", 32), title: n.question, line: n.name, at: n.at, open: "flows/" + n.flow, view: (el) => { el.append(h("h2", {}, n.question), h("p", { class: "mute" }, `"${n.name}" waits until you say which rows go on.`), link("Answer it", "#/flows/" + n.flow, "btn btn--main")); } })); } catch { return []; } });
  Look.command?.((text) => text.length > 12 && /^(?:draw|every|each|make|list|write|show me)\s/i.test(text) ? [{ name: `Draw it: ${text}`, more: "Flows", icon: "flows", last: true, go: () => Co.act(async () => { const on = Co.from(), f = await post("", { say: text }); on("flows/" + f.id, `"${f.name}" is drawn`); }) }] : []);

  function keys(e) { if (!F || !box) return false; if (e.key === "Escape" && chosen) { const id = chosen; choose(id); box.querySelector(`[data-id="${CSS.escape(id)}"]`)?.focus(); return true; } return false; }
  Co.page("flows", { title: "Flows", icon: "flows", async render(el, r) { leave(); if (r.id === "things") { location.replace("#/constructor"); return; } if (r.id) return open(el, r.id); return list(el); }, keys });
})();

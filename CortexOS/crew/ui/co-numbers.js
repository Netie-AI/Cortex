"use strict";
/* Numbers: the business figures DMS worked out, each with its date and source. One line, one axis. */
(() => {
  const { h, svg, btn, api, rows, section } = Co;
  const MONEY = /(_rm|myr|amount|sales|value|profit|revenue|outstanding|overdue|owed|total)/i, COUNT = /(count|number|num_|_num|orders|invoices|deals|qty|quantity|days|level|hand)/i;
  /* DMS says when a figure counts things or is money. Without that, the column name decides. */
  const isMoney = (c, t) => t?.unit === "count" ? /(_rm|myr|amount|value|worth)/i.test(c) && !COUNT.test(c) : t?.unit === "money" && c === values(t)[0] ? !COUNT.test(c) : MONEY.test(c) && !COUNT.test(c);
  const num = (v) => typeof v === "number" ? (Number.isFinite(v) ? v : null) : typeof v === "string" && /^-?\d+(\.\d+)?$/.test(v) && !/^0\d/.test(v) ? Number(v) : null;
  const get = (t, row, c) => Array.isArray(row) ? row[t.columns.indexOf(c)] : row[c];
  const values = (t) => t.columns.filter((c) => t.rows.some((r) => num(get(t, r, c)) !== null) && t.rows.every((r) => { const v = get(t, r, c); return v === null || v === undefined || v === "" || num(v) !== null; }));
  const labelOf = (t) => { const v = new Set(values(t)); return t.columns.find((c) => !v.has(c)) ?? t.columns[0]; };
  const heading = (c) => Co.sentence(String(c).replace(/_(rm|myr)$/i, "").replace(/^avg(?=_)/i, "average").replace(/_age_days$/i, "_age"));
  /* A figure that is not there is called missing, never 0 and never "None". */
  const full = (c, v, t) => { const n = num(v); if (n === null) return /^\d{4}-\d\d-\d\d/.test(v || "") ? Co.niceDay(v) : v === null || v === undefined || v === "" ? (t?.rows && values(t).includes(c) ? "Missing" : "None") : String(v); return isMoney(c, t) ? Co.money(typeof v === "string" ? v : n.toFixed(2), t.currency) || String(v) : /_age_days$/i.test(c) ? Math.round(n) + (Math.round(n) === 1 ? " day" : " days") : n.toLocaleString("en-GB", { maximumFractionDigits: 2 }); };
  const short = (n) => { const a = Math.abs(n); return a >= 1e6 ? (n / 1e6).toFixed(a >= 1e7 ? 0 : 1).replace(/\.0$/, "") + "m" : a >= 1e4 ? Math.round(n / 1e3) + "k" : a >= 1e3 ? (n / 1e3).toFixed(1).replace(/\.0$/, "") + "k" : String(Math.round(n * 10) / 10); };
  const month = (s, long) => {
    if (/^\d{4}-\d\d-\d\d/.test(s) && weekly.has(String(s).slice(0, 10))) { const w = Co.day(String(s).slice(0, 10)); return (long ? "the week of " : "") + w.toLocaleDateString("en-GB", { day: "numeric", month: long ? "long" : "short", year: long ? "numeric" : undefined }); }
    const d = Co.day(String(s).length === 7 ? s + "-01" : s); return d && /^\d{4}-\d\d/.test(s) ? d.toLocaleDateString("en-GB", { month: long ? "long" : "short", year: long ? "numeric" : undefined }) : String(s); };
  /* The first days of the weeks on this page, so that a week is never read as a month. */
  const weekly = new Set(), step = (t) => t.every === "week" ? "week" : "month";
  /* The month or week still running when the data was read, or today when the data does not say. */
  function running(t) { const now = Co.iso(), at = t.as_of && t.as_of < now ? t.as_of : now; if (t.every !== "week") return at.slice(0, 7); const d = Co.day(at); d.setDate(d.getDate() - (d.getDay() + 6) % 7); return Co.iso(d); }
  const isOpen = (t, x) => String(x).slice(0, running(t).length) >= running(t);
  /* The currency a figure is in: its own word for it, or what a column name says. Rows in more than one are never compared. */
  const CODE = { rm: "MYR", myr: "MYR", sgd: "SGD", usd: "USD", eur: "EUR", gbp: "GBP" };
  function prepare(t, fallback) {
    const col = t.columns.find((c) => /(^|_|\b)currency(_|\b|$)/i.test(c)), seen = new Set(col ? t.rows.map((r) => String(get(t, r, col) || "").toUpperCase()) : t.columns.flatMap((c) => String(c).toLowerCase().split(/[^a-z]+/)).map((w) => CODE[w]).filter(Boolean));
    const mixed = seen.size > 1; if (t.every === "week" && t.kind === "series") for (const r of t.rows) weekly.add(String(get(t, r, labelOf(t))).slice(0, 10));
    return { ...t, currency: mixed ? "" : t.currency || [...seen][0] || fallback || "", mixed, kind: mixed ? "table" : t.kind };
  }
  let view = {};
  /* Where a figure is from and how fresh it is. What the server does not say is not made up. */
  function origin(t) {
    const last = t.kind === "series" && t.rows.length ? String(get(t, t.rows.at(-1), labelOf(t))) : "", asOf = t.as_of || view.as_of, d = asOf && Co.stamp(asOf);
    const date = d ? "as of " + Co.niceDay(Co.iso(d)) : last ? "up to " + month(last, true) : view.read_at ? "read " + Co.niceDay(Co.iso(Co.stamp(view.read_at))) : "date not given";
    const out = (t.left_out || []).map((w) => h("p", { class: "origin origin--warn" }, w));
    return h("div", {}, h("p", { class: "origin" }, `From ${t.source || view.source || "your loaded business data"}, ${date}`), out);
  }

  /* What DMS asked itself for a figure, and the way there beside where the figure is from. */
  const asks = (t) => ({ name: t.title, question: t.question, space: view.space_id });
  const foot = (t, more) => { const go = Co.suite.dms([asks(t)]); return go || more ? h("div", { class: "fig__foot" }, origin(t), go, more) : origin(t); };

  /* One line. The part ahead is a shaded range with a broken line, always named in words too. */
  /* Every chart on the page listens for the month that is pointed at in one of them. */
  let LINKED = [], pointed = "";
  function point(at, from) { if (at === pointed) return; pointed = at; for (const fn of LINKED) if (fn !== from) fn(at); }
  function chart(t, name, points, ahead, half) {
    const box = h("div", { class: "chart" + (half ? " chart--half" : "") }), tip = h("div", { class: "tip", hidden: true }), money = (v) => full(name, typeof v === "number" ? v : num(v), t);
    const all = [...points, ...ahead]; let i = -1, width = 0, hear = () => {}; const heard = (at) => hear(at); LINKED.push(heard);
    function draw() {
      const W = width, H = half ? 220 : W < 480 ? 210 : 268, L = 50, R = 18, T = 20, B = 28, hi = Math.max(...all.map((p) => p.high ?? p.y), 0), lo = Math.min(...all.map((p) => p.low ?? p.y), 0);
      const raw = (hi - lo || 1) / 4, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((k) => k >= raw), top = Math.ceil(hi / step) * step, bot = Math.floor(lo / step) * step;
      const x = (k) => L + (all.length < 2 ? (W - L - R) / 2 : k * (W - L - R) / (all.length - 1)), y = (v) => T + (top - v) * (H - T - B) / (top - bot || 1), n = points.length;
      const el = svg("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: "img", tabindex: 0, "aria-label": `${t.title}. ${points.length} points, from ${money(points[0].y)} in ${month(points[0].x, true)} to ${money(points.at(-1).y)} in ${month(points.at(-1).x, true)}. ${ahead.length ? `Forecast for ${month(ahead.at(-1).x, true)}: between ${money(ahead.at(-1).low)} and ${money(ahead.at(-1).high)}. ` : ""}Use the arrow keys to read each point.` });
      for (let v = bot; v <= top + step / 2; v += step) el.append(svg("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), class: Math.abs(v) < step / 1e6 ? "axis" : "grid" }), svg("text", { x: L - 8, y: y(v) + 4, "text-anchor": "end" }, short(v)));
      const every = Math.ceil(all.length / Math.max(2, Math.floor((W - L - R) / 84)));
      let year = ""; all.forEach((p, k) => { if ((all.length - 1 - k) % every !== 0) return; const y4 = String(p.x).slice(0, 4), turned = /^\d{4}-\d\d/.test(p.x) && y4 !== year; year = y4; el.append(svg("text", { x: x(k), y: H - 8, "text-anchor": k === all.length - 1 && k ? "end" : k === 0 ? "start" : "middle" }, month(p.x) + (turned ? " " + y4 : ""))); });
      if (ahead.length) {
        const from = points.at(-1), low = ahead.map((p, k) => [x(n + k), y(p.low)]), high = ahead.map((p, k) => [x(n + k), y(p.high)]), at = [x(n - 1), y(from.y)];
        el.append(svg("polygon", { class: "range", points: [at, ...high, ...low.reverse()].map((q) => q.join()).join(" ") }), svg("polyline", { class: "ahead", points: [at, ...ahead.map((p, k) => [x(n + k), y(p.y)])].map((q) => q.join()).join(" ") }));
      }
      el.append(svg("polygon", { class: "under", points: [`${x(0)},${y(Math.max(0, bot))}`, ...points.map((p, k) => [x(k), y(p.y)].join()), `${x(n - 1)},${y(Math.max(0, bot))}`].join(" ") }), svg("polyline", { class: "past", points: points.map((p, k) => [x(k), y(p.y)].join()).join(" ") }), svg("circle", { class: "dot", cx: x(n - 1), cy: y(points.at(-1).y), r: 4.5 }));
      const hair = svg("line", { class: "hair", y1: T, y2: H - B, visibility: "hidden" }), spot = svg("circle", { class: "dot", r: 5, visibility: "hidden" }); el.append(hair, spot);
      const show = (k, told) => { i = k; if (!told) point(k < 0 ? "" : all[k].x, heard); if (k < 0) { tip.hidden = true; hair.setAttribute("visibility", "hidden"); spot.setAttribute("visibility", "hidden"); return; }
        const p = all[k]; hair.setAttribute("x1", x(k)); hair.setAttribute("x2", x(k)); hair.setAttribute("visibility", "visible"); spot.setAttribute("cx", x(k)); spot.setAttribute("cy", y(p.y)); spot.setAttribute("visibility", "visible");
        tip.replaceChildren(h("b", {}, p.high !== undefined ? `${money(p.low)} to ${money(p.high)}` : money(p.v ?? p.y)), h("span", {}, month(p.x, true) + (p.high !== undefined ? ", forecast" : ""))); tip.hidden = false; const w = tip.offsetWidth; tip.style.left = Math.max(0, Math.min(W - w, x(k) - w / 2)) + "px"; };
      const near = (e) => { const b = el.getBoundingClientRect(); show(Math.max(0, Math.min(all.length - 1, Math.round((e.clientX - b.left - L) / ((W - L - R) / Math.max(1, all.length - 1)))))); };
      hear = (at) => show(at ? all.findIndex((p) => p.x === at) : -1, true);
      el.addEventListener("pointermove", near); el.addEventListener("pointerdown", near); el.addEventListener("pointerleave", () => show(-1)); el.addEventListener("blur", () => show(-1)); el.addEventListener("focus", () => { if (el.matches(":focus-visible")) show(points.length - 1); });
      el.addEventListener("keydown", (e) => { if (e.key === "ArrowLeft" || e.key === "ArrowRight") { e.preventDefault(); show(Math.max(0, Math.min(all.length - 1, i + (e.key === "ArrowLeft" ? -1 : 1)))); } });
      box.replaceChildren(el, tip);
    }
    new ResizeObserver(([e]) => { const w = Math.floor(e.contentRect.width); if (w && w !== width) { width = w; draw(); } }).observe(box);
    return box;
  }

  const asTable = (t) => h("details", { class: "steps" }, h("summary", { style: "display:flex;align-items:center;min-height:44px" }, "Show as a table"), Co.table(t.columns, t.rows.map((r) => t.columns.map((c) => get(t, r, c))), (c, v) => c === labelOf(t) && t.kind === "series" ? month(v, true) : full(c, v, t), (c) => values(t).includes(c)));

  function normal(f) {
    return rows(f.months).map((p) => ({ x: String(p.month), y: num(p.estimate), low: num(p.low), high: num(p.high) })).filter((p) => p.y !== null && p.low !== null && p.high !== null);
  }
  function forecastWords(f, last, name, t) {
    const off = num(f.past_error?.pct), miss = num(f.past_error?.average_miss), held = f.test?.held_back_months;
    return h("div", { class: "note" }, h("p", {}, h("b", {}, `${month(last.x, true).replace(/^the/, "The")}: between ${full(name, last.low, t)} and ${full(name, last.high, t)}`)), h("p", {}, off !== null || miss !== null ? `Tested on the last ${held ? held + " " : ""}${step(t)}s, it was wrong by ${off !== null ? "about " + Math.round(off * 10) / 10 + "%" : full(name, miss, t)} on average. The range is as wide as its past misses.` : "How far off this was in the past was not given, so read it with care."),
      h("p", { class: "mute" }, [f.method?.name && `How: ${f.method.name.charAt(0).toLowerCase() + f.method.name.slice(1)}.`, "It is an estimate, not a promise. News such as a lost customer is not in it.", ...rows(f.notes)].filter(Boolean).join(" ")));
  }

  async function seriesPart(t, r, half) {
    const x = labelOf(t), name = values(t)[0]; if (!name) return null;
    const points = t.rows.map((row) => ({ x: String(get(t, row, x)), y: num(get(t, row, name)), v: get(t, row, name) })).filter((p) => p.y !== null), want = r.q.get("ahead") === t.id; let ahead = [], words = null;
    if (!points.length) return null;
    if (want) {
      try { const f = await api("/outputs/forecast", { json: { space_id: view.space_id, tile_id: t.id, periods: 3 } }); ahead = normal(f); if (t.every === "week") ahead.forEach((p) => weekly.add(p.x)); words = ahead.length ? forecastWords(f, ahead.at(-1), name, t) : h("div", { class: "note" }, h("p", {}, f.message || "A forecast could not be made from these figures.")); }
      catch (e) { if (e.status === 0) throw e; words = h("div", { class: "note" }, h("p", {}, e.message)); }
    }
    const full12 = points.filter((p) => !isOpen(t, p.x)).length >= 12;
    return section(t.title, "", chart(t, name, ahead.length ? points.filter((p) => p.x.slice(0, ahead[0].x.length) < ahead[0].x) : points, ahead, half), words, foot(t, full12 ? btn(want ? "Hide the forecast" : `Show the next 3 ${step(t)}s`, () => Co.setFilter({ ahead: want ? "" : t.id }), { "data-k": "ahead" + t.id, class: "btn--small" }) : h("p", { class: "mute small" }, `A forecast needs 12 full ${step(t)}s.`)), asTable(t));
  }
  function rankPart(t) {
    const x = labelOf(t), name = values(t)[0]; if (!name) return tablePart(t); const max = Math.max(...t.rows.map((r) => num(get(t, r, name)) || 0), 0) || 1;
    return section(t.title, "", h("ol", { class: "bars" }, t.rows.map((r) => { const v = get(t, r, name); return h("li", {}, h("span", { class: "bars__n" }, String(get(t, r, x) ?? "No name")), h("span", { class: "bars__v" }, full(name, v, t)), h("span", { class: "bars__t", "aria-hidden": "true" }, h("i", { style: `width:${Math.max(0, (num(v) || 0) / max * 100)}%` }))); })), foot(t));
  }
  const tablePart = (t) => section(t.title, "", Co.table(t.columns, t.rows.map((r) => t.columns.map((c) => get(t, r, c))), (c, v) => full(c, v, t), (c) => values(t).includes(c)), foot(t));

  /* The four figures at the top: the newest month or week of each line, and the totals. */
  function top4(tiles) {
    const out = [];
    for (const t of tiles) {
      if (t.kind === "totals" && t.rows[0]) for (const c of values(t)) out.push({ title: heading(c), value: full(c, get(t, t.rows[0], c), t), note: "", tile: t });
      if (t.kind === "series" && t.rows.length) { const name = values(t)[0], x = labelOf(t); if (!name) continue; const last = t.rows.at(-1), when = String(get(t, last, x)), prev = t.rows.at(-2), a = num(get(t, last, name)), b = prev ? num(get(t, prev, name)) : null, open = isOpen(t, when), given = a === null ? t.rows.findLast((r) => num(get(t, r, name)) !== null) : null;
        const diff = !open && a !== null && b ? Math.round((a - b) / Math.abs(b) * 100) : null;
        out.push({ title: `${t.title.replace(/ by (month|week)$/i, "")}, ${month(when, true)}`, value: full(name, get(t, last, name), t), note: given ? `The last one we have is ${month(String(get(t, given, x)), true)}: ${full(name, get(t, given, name), t)}` : open ? `So far, this ${step(t)} is not finished` : diff === null ? "" : diff === 0 ? `Same as the ${step(t)} before` : `${Math.abs(diff)}% ${diff > 0 ? "up on" : "down on"} the ${step(t)} before`, tile: t, line: t.rows.slice(-12).map((r) => num(get(t, r, name))).filter((v) => v !== null) }); }
    }
    return out.slice(0, 4);
  }
  const ready = (t) => t.status === "ok" && t.rows?.length > 0 && t.columns?.length > 0;
  const lead = (good) => top4([...good.filter((t) => t.kind === "series").slice(0, 2), ...good.filter((t) => t.kind === "totals")]);
  /* Where the four figures are from: said once under them when it is the same for all, else under each. A figure left out of a total keeps its own warning. */
  const figures = (good) => { const four = lead(good), go = Co.suite.dms(four.map((f) => asks(f.tile))), from = four.map((f) => origin(f.tile)), said = from.map((o) => o.querySelector(".origin").textContent), one = said.length > 1 && said.every((t) => t === said[0]) && from.every((o) => !o.querySelector(".origin--warn"));
    return h("div", { class: "figs" }, four.map((f, i) => {
    const name = h("h2", { title: f.title }, f.title), value = Look.tally(h("p", { class: "fig__v" }), f.title, f.value), note = h("p", { class: "fig__n" }, f.note || "\u00a0"), t = f.tile, col = values(t)[0], x = labelOf(t);
    /* While a month is pointed at in any chart, a figure that has months shows that month. */
    if (t.kind === "series") LINKED.push((at) => { const row = at && t.rows.find((r) => String(get(t, r, x)) === at); name.textContent = row ? `${t.title.replace(/ by (month|week)$/i, "")}, ${month(at, true)}` : f.title; value.textContent = row ? full(col, get(t, row, col), t) : f.value; note.textContent = row ? "\u00a0" : f.note || "\u00a0"; });
    return h("a", { class: "fig", href: "#/numbers?figure=" + encodeURIComponent(t.id), onclick: (e) => { e.preventDefault(); openFigure(t.id, true); } }, name, value, note, one ? null : from[i]);
  }), (one || go) && h("div", { class: "fig__foot" }, one && h("p", { class: "origin" }, said[0]), go)); };
  function openFigure(id, smooth) { const el = document.querySelector(`#page [data-tile-id="${CSS.escape(id)}"]`); if (!el) return; el.scrollIntoView({ block: "center", behavior: smooth && !Look.calm() ? "smooth" : "auto" }); el.classList.remove("is-open"); void el.offsetWidth; el.classList.add("is-open"); }
  /* The same four for Today, where one small line says how it moved or how fresh it is. */
  Co.standOut = (points) => points.length > 0 && section("What stands out", "", h("ul", { class: "points" }, points.map((p) => h("li", {}, h("div", {}, h("b", {}, p.headline), h("p", {}, p.because), p.do_next && h("p", { class: "mute" }, "Do next: " + p.do_next)), btn("Make a task", () => pointTask(p), { class: "btn--small", "aria-label": "Make a task: " + p.headline })))));
  Co.topFigures = (v) => { view = v; return lead((v.tiles || []).filter(ready).map((t) => prepare(t, v.currency))).map((f) => { const at = f.tile.as_of || v.as_of; return { ...f, asks: asks(f.tile), when: at ? "As of " + Co.niceDay(Co.iso(Co.stamp(at))) : "" }; }); };

  function made(kind) {
    return Co.form({ title: kind === "deck" ? "Make slides" : "Make a workbook", intro: kind === "deck" ? "PowerPoint slides with the figures on this page. Every slide says where its numbers come from and their date." : "An Excel file with one sheet for each figure on this page.", ok: "Make it", fields: kind === "deck" ? [{ name: "title", label: "Title", required: true, value: "Business review, " + new Date().toLocaleDateString("en-GB", { month: "long", year: "numeric" }) }] : [],
      submit: async (f) => { const x = await api("/outputs/" + kind, { json: { space_id: view.space_id, ...f } }), box = document.getElementById("coBox"), file = x.file || {}, id = file.id; if (id === undefined) return true;
        box.replaceChildren(h("h2", {}, kind === "deck" ? "Your slides are ready" : "Your workbook is ready"), h("p", {}, file.name || ""), rows(x.left_out).length ? h("div", { class: "note" }, h("p", {}, h("b", {}, "Left out")), rows(x.left_out).map((o) => h("p", {}, `${o.figure}: ${o.why}`))) : "", rows(x.notes).length ? h("ul", { class: "say" }, rows(x.notes).map((n) => h("li", {}, n))) : "", h("div", { class: "box__do" }, btn("Close", () => { box.close(); Co.refresh(); }), h("a", { class: "btn btn--main", href: "/crew/outputs/files/" + encodeURIComponent(id), download: "" }, "Download"))); return false; } });
  }
  /* Which page this is, and the way to the other one. */
  function pageChoice(x) {
    const other = rows(x?.options).filter((o) => o.id !== x.id); if (!other.length) return null;
    return h("p", { class: "mute small" }, `These are the figures for a ${x.title.toLowerCase()}${x.chosen_by === "data" ? ", chosen from what your files hold" : ""}. `, other.map((o) => h("button", { type: "button", class: "plain small", onclick: () => Co.act(async () => { await api("/company/numbers/template", { json: { template: o.id } }); await Co.refresh(); }) }, `Show those for a ${o.title.toLowerCase()}`)));
  }
  const pointTask = (p) => Co.act(() => Co.taskForm(null, { title: p.do_next || p.headline, source: "numbers" }));

  /* Makes slides or a workbook from anywhere, such as the command bar. */
  Co.make = async (kind) => { if (!view.space_id) view = await api("/company/numbers"); return made(kind); };
  const tileMenu = (t) => [{ text: "Ask Netie about this", icon: "netie", run: () => Co.askAbout(t.title.charAt(0).toLowerCase() + t.title.slice(1)) }, { text: "Make a task", icon: "tasks", run: () => Co.act(() => Co.taskForm(null, { title: "Look into " + t.title.charAt(0).toLowerCase() + t.title.slice(1), source: "numbers" })) }, "-", { text: "Make slides", icon: "file", run: () => made("deck") }, { text: "Make a workbook", icon: "file", run: () => made("workbook") }];
  Co.page("numbers", { title: "Numbers", icon: "numbers", async render(el, r) {
    let files; [view, files] = await Promise.all([api("/company/numbers").catch((e) => { if (e.status === 409) return { none: e.message }; throw e; }), api("/outputs/files").then((x) => rows(x, "files"), () => [])]);
    LINKED = []; pointed = ""; const tiles = view.tiles || [], good = tiles.filter(ready).map((t) => prepare(t, view.currency)), rest = tiles.filter((t) => !ready(t));
    const building = view.building || {}, waiting = rest.some((t) => t.status === "unfitted" || t.status === "refit"), build = () => Co.act(async () => { await api("/company/numbers/build", { json: {} }); await Co.refresh(); });
    Co.add(el, [Co.head("Numbers", "", good.length > 0 && waiting && !building.running && btn("Work out the rest", build), good.length > 0 && btn("Make a workbook", () => made("workbook")), good.length > 0 && btn("Make slides", () => made("deck"), { class: "btn--main" }))]);
    if (building.running) el.append(Co.buildLine(building, Co.refresh));
    if (!building.running && rows(building.problems).length) el.append(h("div", { class: "note note--ask part" }, h("p", {}, h("b", {}, "Some numbers could not be worked out")), rows(building.problems).map((p) => h("p", {}, typeof p === "string" ? p : [p.title || p.id, p.why || p.message].filter(Boolean).join(": ")))));
    if (!tiles.length) { el.append(Co.empty("No numbers yet", view.none || "Bring in your invoices, orders or customer list, and your sales, money owed and best customers show here.", Co.link("Set up", "#/setup", "btn btn--main"))); return; }
    if (!good.length && !building.running) el.append(waiting ? Co.empty("Your data is loaded", "Next, work out your sales, money owed, best customers and more. It takes a few minutes, and you can leave this page.", btn("Work out my numbers", build, { class: "btn--main" })) : Co.empty("No number could be worked out", "See below what each one needs, then add those files.", Co.link("Set up", "#/setup", "btn btn--main")));
    if (good.length) el.append(figures(good));
    /* The main line and what stands out side by side, then the rest two by two, then the tables. */
    const tag = (part, t) => { if (part) part.dataset.tileId = t.id; return part; }, series = good.filter((t) => t.kind === "series"), lines = (await Promise.all(series.map(async (t, i) => tag(await seriesPart(t, r, i > 0), t)))).filter(Boolean);
    const stand = Co.standOut(view.insights?.points || []);
    const small = [...lines.slice(1), ...good.filter((t) => t.kind === "rank").map((t) => tag(rankPart(t), t)), ...good.filter((t) => !["series", "rank", "totals"].includes(t.kind)).map((t) => tag(tablePart(t), t))].filter(Boolean);
    if (lines.length || stand) el.append(Co.add(h("div", { class: "lead2" }), [lines[0], stand || small.shift()]));
    if (small.length) el.append(h("div", { class: "pair" }, small));
    Look.onMenu(el, (part) => { const t = good.find((x) => x.id === part.dataset.tileId); return t && tileMenu(t); }, "[data-tile-id]");
    const want = r.q.get("figure"); if (want) { Co.setQuery({ figure: "" }); setTimeout(() => openFigure(want), 420); }
    if (rest.length) el.append(section("Not available yet", "", h("ul", { class: "plainlist" }, rest.map((t) => h("li", {}, h("b", {}, t.title), t.status === "empty" ? ": nothing to show right now" : t.status === "refit" ? ": your data changed, so it must be worked out again" : t.status === "unfitted" ? ": not worked out yet" + (t.needs ? ", needs " + t.needs : "") : t.needs ? ": needs " + t.needs : ": your data does not hold this")))));
    const choice = !building.running && pageChoice(view.template); if (choice) el.append(choice);
    if (files.length) el.append(section("Files you made", "", h("ul", { class: "plainlist" }, files.slice(0, 8).map((f) => h("li", {}, h("a", { href: "/crew/outputs/files/" + encodeURIComponent(f.id), download: "", style: "display:inline-block;max-width:100%;padding:12px 0;margin:-12px 0;overflow-wrap:anywhere" }, f.name), h("span", { class: "mute" }, " " + (Co.at(f) ? Co.niceDay(Co.iso(Co.at(f))) : "")))))));
  } });
})();

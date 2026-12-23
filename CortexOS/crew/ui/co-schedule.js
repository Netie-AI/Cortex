"use strict";
/* Plan: one set of work in three views that share the selection and the edits.
   Network is the precedence diagram, Gantt is the same work on a calendar, Table is for typing.
   Every date comes from the server (plan.py). An edit is tried there first and shown here with what
   it moves; it is written only by Keep. This file draws and asks, it never works out a date. */
(() => {
  const { h, svg, btn, api, qs } = Co;
  const doc = globalThis.document, $ = (s, el = doc) => el.querySelector(s);
  const phone = () => matchMedia("(max-width: 760px)").matches;
  const VIEWS = [["network", "Network"], ["gantt", "Gantt"], ["table", "Table"]];
  const KINDS = [["FS", "After it finishes"], ["SS", "After it starts"], ["FF", "Finish after its finish"], ["SF", "Finish after its start"]];
  /* What stays while the page is redrawn. ``page`` is what the server keeps, ``tried`` is what an edit would make of it. */
  const st = { page: null, project: "", view: "", baseline: "", sel: "", edits: new Map(), start: "", tried: null, prop: null, refused: "", note: "", linking: "", net: null, day: 0, col: 1, side: true, left: 0, top: 0 };
  let ui = {}, asked = 0;

  /* ---- words and days ---- */
  const num = (iso) => Math.round(Date.parse(iso + "T00:00:00Z") / 864e5), isoOf = (n) => new Date(n * 864e5).toISOString().slice(0, 10);
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], WEEK = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], WEEK_LONG = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
  const short = (iso) => iso ? `${+iso.slice(8)} ${MONTHS[+iso.slice(5, 7) - 1]}` : "";
  const dayName = (n) => WEEK[(((n + 3) % 7) + 7) % 7];
  const full = (iso) => { if (!iso) return ""; const y = iso.slice(0, 4); return `${dayName(num(iso))} ${short(iso)}${y === st.page?.today.slice(0, 4) ? "" : " " + y}`; };
  const days = (n) => Co.some(n, "day");
  const cur = () => st.tried?.plan || st.page;
  /* While a change is tried the rows keep their places, so that only what moves is seen to move. */
  function steady(plan) { const at = new Map(st.page.tasks.map((t, i) => [t.id, i])); plan.tasks = plan.tasks.map((t, i) => [at.get(t.id) ?? 1e6 + i, t]).sort((a, b) => a[0] - b[0]).map(([, t]) => t); return plan; }
  const byId = new WeakMap(), one = (id, plan = cur()) => { if (!plan) return undefined; let m = byId.get(plan); if (!m) byId.set(plan, m = new Map(plan.tasks.map((t) => [t.id, t]))); return m.get(id); };
  const was = (id) => st.tried ? one(id, st.page) : null;
  const moved = (t) => { const w = was(t.id); return !!w && (w.start !== t.start || w.finish !== t.finish); };
  const linkText = (k) => k.type === "FS" && !k.lag ? "" : k.type + (k.lag ? (k.lag > 0 ? "+" : "") + k.lag : "");
  const waits = (t) => t.links.map((k) => k.task + linkText(k)).join(", ");
  const span = (t) => t.days ? (t.start === t.finish ? full(t.start) : `${full(t.start)} to ${full(t.finish)}`) : full(t.start);
  function slip(t) {
    if (t.progress === 100) return "Done.";
    if (t.misses_date) return `Misses its date, ${short(t.due_on)}.`;
    if (t.total_float < 0) return `${days(-t.total_float)} too late for a date further on.`;
    if (t.critical) return "Holds the finish. A day late here is a day late at the end.";
    if (t.free_float === t.total_float) return `Can slip ${days(t.total_float)} before anything else moves.`;
    return t.free_float ? `Can slip ${days(t.free_float)} before another task moves, ${days(t.total_float)} before the finish does.` : `Can slip ${days(t.total_float)} before the finish moves, but other tasks move at once.`;
  }
  /* "3FS+2, T-5 SS" as links. */
  function readWaits(text) {
    return text.split(/[,;]+/).map((x) => x.trim()).filter(Boolean).map((x) => {
      const m = /^(?:T-)?(\d+)\s*(FS|SS|FF|SF)?\s*(?:([+-])\s*(\d+)\s*(?:d|days?)?)?$/i.exec(x);
      if (!m) throw new Co.Fail(`"${x}" is not clear. Write it like T-3, T-3SS or T-3FS+2.`, 422);
      return { task: "T-" + m[1], type: (m[2] || "FS").toUpperCase(), lag: (m[3] === "-" ? -1 : 1) * (Number(m[4]) || 0) };
    });
  }
  const works = (n, cal = cur().calendar) => { const d = isoOf(n); return !cal.holidays.some((x) => x.on === d) && (cal.workdays.includes((((n + 3) % 7) + 7) % 7) || cal.worked.some((x) => x.on === d)); };
  function workdays(a, b) { let n = 0; for (let d = a; d <= b; d++) if (works(d)) n++; return n; }

  /* ---- the network, laid out in layers ----
     1 each task one layer after the last it waits for, 2 long links get a place in every layer they pass,
     3 sweeps by the mean place of the neighbours leave few crossings, 4 heights by least squares with the
     order kept (the heavy path weighs most, so it runs straight), 5 upright pieces get tracks of their own. */
  const W = 184, H = 88, GAP = 30;
  function layout(tasks, links) {
    const at = new Map(tasks.map((t) => [t.id, { id: t.id, hot: t.critical, into: [], out: [], layer: 0 }]));
    const edges = links.filter((k) => at.has(k.pred) && at.has(k.succ)).map((k) => ({ link: k, a: at.get(k.pred), b: at.get(k.succ), hot: k.critical }));
    for (const e of edges) { e.a.out.push(e); e.b.into.push(e); }
    const seen = new Set(), parts = [], alone = [];
    for (const t of at.values()) {
      if (seen.has(t)) continue; const part = [t]; seen.add(t);
      for (let i = 0; i < part.length; i++) for (const e of [...part[i].into, ...part[i].out]) for (const n of [e.a, e.b]) if (!seen.has(n)) { seen.add(n); part.push(n); }
      if (part.length === 1) alone.push(t); else parts.push(part);
    }
    parts.sort((a, b) => b.length - a.length);
    const nodes = new Map(), lines = []; let top = 0, wide = 0;
    for (const part of parts) { const p = place(part); for (const n of part) nodes.set(n.id, { x: n.x, y: n.y + top - p.top }); for (const l of p.lines) lines.push({ link: l.link, pts: l.pts.map(([x, y]) => [x, y + top - p.top]), label: l.label && [l.label[0], l.label[1] + top - p.top] }); top += p.height + 64; wide = Math.max(wide, p.width); }
    const aloneTop = top, across = Math.max(3, Math.round(Math.max(wide, 3 * (W + GAP)) / (W + GAP)));
    alone.forEach((n, i) => nodes.set(n.id, { x: (i % across) * (W + GAP), y: top + 26 + Math.floor(i / across) * (H + 18) }));
    if (alone.length) { top += 26 + Math.ceil(alone.length / across) * (H + 18); wide = Math.max(wide, Math.min(alone.length, across) * (W + GAP) - GAP); }
    return { nodes, lines, width: wide, height: Math.max(0, top - (alone.length ? 18 : 64)), aloneTop: alone.length && parts.length ? aloneTop : null };
  }
  /* The drawing only changes when tasks or links do. New days or dates change what is written in the boxes. */
  let drawn = { key: "" };
  function laid(plan) {
    const name = (k) => `${k.pred} ${k.succ} ${k.type}${k.lag}`, key = plan.tasks.map((t) => t.id).sort().join() + "|" + plan.links.map(name).sort().join();
    if (drawn.key !== key) drawn = { key, lay: layout(plan.tasks, plan.links) };
    const now = new Map(plan.links.map((k) => [name(k), k])); for (const l of drawn.lay.lines) l.link = now.get(name(l.link)); return drawn.lay;
  }
  function place(part) {
    const left = new Map(part.map((n) => [n, n.into.length])), line = part.filter((n) => !n.into.length);
    for (let i = 0; i < line.length; i++) for (const e of line[i].out) { e.b.layer = Math.max(e.b.layer, line[i].layer + 1); left.set(e.b, left.get(e.b) - 1); if (!left.get(e.b)) line.push(e.b); }
    for (const n of [...line].reverse()) if (n.out.length > n.into.length || !n.into.length) n.layer = Math.max(n.layer, Math.min(...n.out.map((e) => e.b.layer)) - 1);
    const count = Math.max(...line.map((n) => n.layer)) + 1, layers = Array.from({ length: count }, () => []);
    for (const n of line) { n.tall = H; n.up = []; n.down = []; layers[n.layer].push(n); }
    const edges = line.flatMap((n) => n.out);
    for (const e of edges) {
      e.via = []; let last = e.a;
      for (let l = e.a.layer + 1; l < e.b.layer; l++) { const d = { tall: 0, up: [], down: [], layer: l, hot: e.hot }; layers[l].push(d); e.via.push(d); join(last, d, e); last = d; }
      join(last, e.b, e);
    }
    function join(a, b, e) { const weight = (e.hot ? 8 : 1) * (a.tall ? 1 : 2) * (b.tall ? 1 : 2); a.down.push([b, weight]); b.up.push([a, weight]); }
    const number = () => layers.forEach((l) => l.forEach((n, i) => { n.i = i; })); number();
    const crossings = () => { let all = 0; for (const l of layers) { const ends = l.flatMap((n) => n.down.map(([b]) => b.i).sort((x, y) => x - y)), tree = new Array(ends.length ? Math.max(...ends) + 2 : 1).fill(0); ends.forEach((v, k) => { let below = 0; for (let i = v + 1; i > 0; i -= i & -i) below += tree[i]; all += k - below; for (let i = v + 1; i < tree.length; i += i & -i) tree[i]++; }); } return all; };
    let best = layers.map((l) => [...l]), least = crossings();
    for (let pass = 0; pass < 16 && least; pass++) {
      const side = pass % 2 ? "down" : "up", turn = pass % 2 ? [...layers].reverse() : layers;
      for (const l of turn) { for (const n of l) n.want = n[side].length ? n[side].reduce((s, [m]) => s + m.i, 0) / n[side].length : n.i; l.sort((a, b) => a.want - b.want || a.i - b.i); l.forEach((n, i) => { n.i = i; }); }
      const now = crossings(); if (now < least) { least = now; best = layers.map((l) => [...l]); }
    }
    best.forEach((l, i) => { layers[i] = l; }); number();
    const apart = (a, b) => a.tall && b.tall ? H + GAP : a.tall || b.tall ? H / 2 + 20 : 13;
    for (const l of layers) { let y = 0; l.forEach((n, i) => { if (i) y += apart(l[i - 1], n); n.y = y; }); for (const n of l) n.y -= y / 2; }
    for (let pass = 0; pass < 14; pass++) {
      const side = pass < 12 ? (pass % 2 ? "down" : "up") : "";
      for (const l of pass % 2 ? [...layers].reverse() : layers) {
        const blocks = []; let shift = 0;
        l.forEach((n, i) => {
          if (i) shift += apart(l[i - 1], n);
          const near = side ? n[side] : [...n.up, ...n.down], weight = near.reduce((s, [, w]) => s + w, 0), want = weight ? near.reduce((s, [m, w]) => s + m.y * w, 0) / weight : n.y;
          let block = { sum: (want - shift) * (weight || .1), weight: weight || .1, list: [[n, shift]] };
          while (blocks.length && blocks.at(-1).sum / blocks.at(-1).weight > block.sum / block.weight) { const b = blocks.pop(); block = { sum: b.sum + block.sum, weight: b.weight + block.weight, list: b.list.concat(block.list) }; }
          blocks.push(block);
        });
        for (const b of blocks) for (const [n, s] of b.list) n.y = b.sum / b.weight + s;
      }
    }
    /* Where a link leaves and arrives: plain ones share the middle of the side, the others get their own place and a label. */
    for (const n of line) for (const side of ["left", "right"]) {
      const own = n.into.filter((e) => linkText(e.link) && (e.link.type[1] === "S") === (side === "left")).sort((x, y) => x.a.y - y.a.y), plain = n.into.some((e) => !linkText(e.link)) && side === "left";
      const spots = own.length === 1 && !plain ? [0] : [-26, 26, -13, 13, -36, 36].slice(0, own.length).sort((x, y) => x - y); own.forEach((e, i) => { e.port = spots[i % spots.length] || 0; });
    }
    for (const e of edges) {
      const [from, to] = e.link.type, below = (e.via[0] || e.b).y > e.a.y + 1, above = (e.via.at(-1) || e.a).y < e.b.y - 1;
      e.first = from === "F" ? e.a.y : e.a.y + (below ? 1 : -1) * (H / 2 + 9); e.last = to === "S" ? e.b.y + (e.port || 0) : e.b.y + (above ? -1 : 1) * (H / 2 + 9);
      e.ys = [e.first, ...e.via.map((d) => d.y), e.last]; for (let i = 1; i < e.ys.length - 1; i++) if (Math.abs(e.ys[i] - e.ys[i - 1]) < 3) e.ys[i] = e.ys[i - 1];
    }
    let x = 0; const xs = [];
    for (let g = 0; g < count; g++) {
      xs.push(x); const cuts = new Map(); let label = false;
      for (const e of edges) { const s = g - e.a.layer; if (s < 0 || s >= e.ys.length - 1) continue; const a = e.ys[s], b = e.ys[s + 1]; if (s === e.ys.length - 2 && linkText(e.link)) label = true; if (Math.abs(a - b) < 1) continue; const key = !s && e.link.type[0] === "F" ? e.a : e, c = cuts.get(key) || { a, low: a, high: a, down: 0, list: [] }; c.low = Math.min(c.low, b); c.high = Math.max(c.high, b); c.down += Math.sign(b - a); c.list.push([e, s]); cuts.set(key, c); }
      const run = [...cuts.values()].sort((p, q) => (p.down >= 0) - (q.down >= 0) || (p.down >= 0 ? q.a - p.a : p.a - q.a)), done = []; let tracks = 0;
      for (const c of run) { c.track = 0; for (const d of done) if (d.low <= c.high + 6 && d.high >= c.low - 6) c.track = Math.max(c.track, d.track + 1); done.push(c); tracks = Math.max(tracks, c.track + 1); }
      const step = tracks > 24 ? 216 / tracks : 9; for (const c of run) for (const [e, s] of c.list) (e.xs ||= [])[s] = x + W + 20 + c.track * step;
      x += W + 40 + Math.max(0, tracks - 1) * step + (label ? 28 : 8);
    }
    let low = Infinity, high = -Infinity; for (const l of layers) for (const n of l) { low = Math.min(low, n.y - (n.tall ? H / 2 : 0)); high = Math.max(high, n.y + (n.tall ? H / 2 : 0)); }
    const lines = edges.map((e) => {
      const [from, to] = e.link.type, ax = xs[e.a.layer], bx = xs[e.b.layer], pts = [];
      if (from === "F") pts.push([ax + W, e.a.y]); else pts.push([ax, e.a.y + (e.first > e.a.y ? 14 : -14)], [ax - 11, e.a.y + (e.first > e.a.y ? 14 : -14)], [ax - 11, e.first]);
      e.ys.slice(0, -1).forEach((y, s) => { if (e.xs?.[s] !== undefined) pts.push([e.xs[s], y], [e.xs[s], e.ys[s + 1]]); });
      if (to === "S") pts.push([bx, e.last]); else { const y = e.b.y + (e.port || 0); pts.push([bx + W + 11, e.last], [bx + W + 11, y], [bx + W, y]); }
      return { link: e.link, pts, label: linkText(e.link) ? [to === "S" ? bx - 9 : bx + W + 15, to === "S" ? e.last - 4 : e.b.y + (e.port || 0) - 4] : null };
    });
    for (const n of line) { n.x = xs[n.layer]; n.y -= H / 2; }
    return { lines, top: low, height: high - low, width: xs.at(-1) + W };
  }
  /* A line of straight pieces with soft corners. */
  function path(pts, r = 6) {
    const p = pts.filter((q, i) => !i || Math.abs(q[0] - pts[i - 1][0]) + Math.abs(q[1] - pts[i - 1][1]) > .5); let d = `M${f(p[0][0])} ${f(p[0][1])}`;
    for (let i = 1; i < p.length; i++) {
      const [x, y] = p[i], [u, v] = p[i - 1], n = p[i + 1]; if (!n) { d += `L${f(x)} ${f(y)}`; break; }
      const a = Math.abs(x - u) + Math.abs(y - v), b = Math.abs(n[0] - x) + Math.abs(n[1] - y), c = Math.min(r, a / 2, b / 2);
      d += `L${f(x - Math.sign(x - u) * c)} ${f(y - Math.sign(y - v) * c)}Q${f(x)} ${f(y)} ${f(x + Math.sign(n[0] - x) * c)} ${f(y + Math.sign(n[1] - y) * c)}`;
    }
    return d;
  }
  const f = (n) => Math.round(n * 10) / 10;
  function head(pts, s = 5) { const [x, y] = pts.at(-1); let i = pts.length - 2; while (i > 0 && Math.abs(pts[i][0] - x) + Math.abs(pts[i][1] - y) < .5) i--; const dx = Math.sign(x - pts[i][0]), dy = dx ? 0 : Math.sign(y - pts[i][1]); return dx ? `M${f(x)} ${f(y)}l${-dx * s * 1.5} ${-s * .8}v${s * 1.6}z` : `M${f(x)} ${f(y)}l${-s * .8} ${-dy * s * 1.5}h${s * 1.6}z`; }

  /* A name on at most two lines, cut with "..." where it does not fit. */
  const pen = doc.createElement("canvas").getContext("2d"), wrapped = new Map();
  function wrap(text, wide, font, most = 2) {
    const key = font + wide + most + text; if (wrapped.has(key)) return wrapped.get(key);
    pen.font = font; const fits = (s) => pen.measureText(s).width <= wide, cut = (s) => { if (fits(s)) return s; while (s && !fits(s + "...")) s = s.slice(0, -1); return s.trimEnd() + "..."; };
    const out = [""]; for (const w of text.split(" ")) { const next = out.at(-1) ? out.at(-1) + " " + w : w; if (fits(next) || !out.at(-1)) out[out.length - 1] = next; else out.push(w); }
    const lines = out.length > most ? [...out.slice(0, most - 1), out.slice(most - 1).join(" ")].map(cut) : out.map(cut);
    if (wrapped.size > 4000) wrapped.clear(); wrapped.set(key, lines); return lines;
  }

  /* ---- network view ---- */
  function network(box) {
    const plan = cur(), lay = laid(plan), root = svg("svg", { class: "pl-net", tabindex: "0", role: "application", "aria-label": "Network of the plan. Arrow keys walk along the links, Enter opens the details, L makes a link.", "data-k": "plan-view" }), world = svg("g"), under = svg("g"), over = svg("g");
    const by = new Map(plan.tasks.map((t) => [t.id, t])); world.append(under, over); root.append(world); let z = st.net, last = "";
    const size = () => [root.clientWidth || 800, root.clientHeight || 500];
    function fit() { const [w, g] = size(), k = Math.min(1, Math.max(.05, Math.min((w - 48) / Math.max(1, lay.width), (g - 48) / Math.max(1, lay.height)))); z = st.net = { k, x: Math.max(24, (w - lay.width * k) / 2), y: Math.max(24, (g - lay.height * k) / 2) }; draw(); }
    /* Opens at a size that can be read: the whole plan when it fits, else its start. */
    function open() { fit(); if (z.k < .5) { const [, g] = size(), first = lay.nodes.get(plan.path[0]) || { x: 0, y: 0 }; z = st.net = { k: .8, x: 28 - first.x * .8, y: g / 2 - (first.y + H / 2) * .8 }; draw(); } }
    function zoom(by_, px, py) { const [w, g] = size(), x = px ?? w / 2, y = py ?? g / 2, k = Math.min(2.2, Math.max(.05, z.k * by_)); z = st.net = { k, x: x - (x - z.x) * k / z.k, y: y - (y - z.y) * k / z.k }; draw(); }
    function reveal(id) { const n = lay.nodes.get(id); if (!n) return; const [w, g] = size(), x = n.x * z.k + z.x, y = n.y * z.k + z.y, m = 40; let dx = 0, dy = 0; if (x < m) dx = m - x; else if (x + W * z.k > w - m) dx = w - m - x - W * z.k; if (y < m) dy = m - y; else if (y + H * z.k > g - m - 40) dy = g - m - 40 - y - H * z.k; if (dx || dy) { z = st.net = { ...z, x: z.x + dx, y: z.y + dy }; draw(); } }
    function draw() {
      world.setAttribute("transform", `translate(${f(z.x)} ${f(z.y)}) scale(${z.k})`);
      const [w, g] = size(), m = 200, seen = [(-z.x - m) / z.k, (-z.y - m) / z.k, (w - z.x + m) / z.k, (g - z.y + m) / z.k], how = z.k >= .5 ? "full" : z.k >= .24 ? "name" : "block";
      const key = [how, ...seen.map((v, i) => Math.round(v / (100 / z.k)) + ":" + i), st.sel, st.linking, st.tried ? asked : 0].join(); if (key === last) return; last = key;
      root.dataset.how = how; under.replaceChildren(); over.replaceChildren();
      if (lay.aloneTop !== null && how !== "block") under.append(svg("text", { class: "pl-net__h", x: 0, y: lay.aloneTop + 8 }, "Not linked to anything"));
      const plain = [], heavy = [], tips = [], hotTips = [];
      for (const l of lay.lines) {
        let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity; for (const [x, y] of l.pts) { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
        if (x1 < seen[0] || x0 > seen[2] || y1 < seen[1] || y0 > seen[3]) continue;
        const d = path(l.pts); if (st.sel && (l.link.pred === st.sel || l.link.succ === st.sel)) over.append(svg("path", { class: "pl-l is-sel" + (l.link.critical ? " is-hot" : ""), d }), svg("path", { class: "pl-a is-sel", d: head(l.pts) }));
        else if (l.link.critical) { heavy.push(d); hotTips.push(head(l.pts, 6)); } else { plain.push(d); tips.push(head(l.pts)); }
        if (l.label && how === "full") over.append(svg("text", { class: "pl-lag" + (l.link.critical ? " is-hot" : ""), x: l.label[0], y: l.label[1], "text-anchor": l.link.type[1] === "S" ? "end" : "start" }, linkText(l.link)));
      }
      under.append(svg("path", { class: "pl-l", d: plain.join("") || "M0 0" }), svg("path", { class: "pl-l is-hot", d: heavy.join("") || "M0 0" })); if (how !== "block") under.append(svg("path", { class: "pl-a", d: tips.join("") || "M0 0" }), svg("path", { class: "pl-a is-hot", d: hotTips.join("") || "M0 0" }));
      for (const [id, n] of lay.nodes) if (n.x < seen[2] && n.x + W > seen[0] && n.y < seen[3] && n.y + H > seen[1]) over.append(boxOf(by.get(id), n, how));
    }
    function boxOf(t, n, how) {
      const cls = "pl-n" + (t.critical ? " is-hot" : "") + (t.id === st.sel ? " is-on" : "") + (t.outside ? " is-out" : "") + (t.progress === 100 ? " is-done" : "") + (t.id === st.linking ? " is-from" : "") + (t.late || t.misses_date ? " is-late" : "");
      const g = svg("g", { class: cls, transform: `translate(${f(n.x)} ${f(n.y)})`, "data-id": t.id });
      const shape = t.milestone ? `M14 0H${W - 14}L${W} ${H / 2}L${W - 14} ${H}H14L0 ${H / 2}Z` : `M5 0H${W - 5}Q${W} 0 ${W} 5V${H - 5}Q${W} ${H} ${W - 5} ${H}H5Q0 ${H} 0 ${H - 5}V5Q0 0 5 0Z`;
      g.append(svg("path", { class: "pl-n__b", d: shape }));
      if (how === "block") return g;
      if (how === "name") { const lines = wrap(t.name, W - 24, "600 21px " + ui.font, 3); g.append(svg("text", { class: "pl-n__big", x: W / 2, y: H / 2 - (lines.length - 1) * 12 + 7, "text-anchor": "middle" }, lines.map((x, i) => svg("tspan", { x: W / 2, dy: i ? 24 : 0 }, x)))); grips(g, t); return g; }
      const w = was(t.id), text = (x, y, s, anchor, c) => svg("text", { x, y, "text-anchor": anchor, class: c }, s), v = (now, k) => "pl-n__v" + (w && w[k] !== now ? " is-moved" : "");
      const names = wrap(t.name, W - 22, "600 13px " + ui.font), mid = H / 2 - (names.length - 1) * 8 + 4.5;
      g.append(svg("text", { class: "pl-n__name", x: W / 2, y: mid, "text-anchor": "middle" }, names.map((x, i) => svg("tspan", { x: W / 2, dy: i ? 16 : 0 }, x))));
      if (t.milestone) g.append(text(W / 2, 15, short(t.start), "middle", v(t.start, "start")), text(W / 2, H - 8, t.total_float ? `float ${t.total_float}` : "float 0", "middle", "pl-n__v"));
      else {
        g.append(svg("path", { class: "pl-n__r", d: `M0 22H${W}M0 ${H - 22}H${W}M${W * .36} 0V22M${W * .64} 0V22M${W * .36} ${H - 22}V${H}M${W * .64} ${H - 22}V${H}` }));
        g.append(text(9, 15.5, short(t.start), "start", v(t.start, "start")), text(W / 2, 15.5, t.guessed ? "1?" : t.days, "middle", v(t.days, "days") + " is-key"), text(W - 9, 15.5, short(t.finish), "end", v(t.finish, "finish")),
          text(9, H - 6.5, short(t.late_start), "start", "pl-n__v is-late-d"), text(W / 2, H - 6.5, t.total_float, "middle", v(t.total_float, "total_float") + " is-key"), text(W - 9, H - 6.5, short(t.late_finish), "end", "pl-n__v is-late-d"));
        if (t.progress > 0) g.append(svg("path", { class: "pl-n__p", d: `M0 ${H - 22}H${f(W * t.progress / 100)}` }));
      }
      const inTitle = t.outside ? ` In ${plan.projects.find((p) => p.id === t.project_id)?.title || "work without a project"}.` : "";
      g.append(svg("title", {}, `${t.name}. ${span(t)}. ${slip(t)}${inTitle}`));
      grips(g, t); return g;
    }
    /* The round handles a link is drawn from; as large to the hand at every size of the drawing. */
    function grips(g, t) { if (t.id !== st.sel && t.id !== st.over) return; const big = Math.max(1, .8 / z.k); for (const [side, x] of [["S", 0], ["F", W]]) g.append(svg("circle", { class: "pl-n__h", cx: x, cy: H / 2, r: 6 * big, "data-side": side }), svg("circle", { class: "pl-n__hit", cx: x, cy: H / 2, r: 15 * big, "data-side": side })); }
    /* pointer: drag the ground to move, a round handle to link, press a box to choose it */
    const spot = (e) => { const r = root.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; }, near = (px, py) => { const x = (px - z.x) / z.k, y = (py - z.y) / z.k; for (const [id, n] of lay.nodes) if (x > n.x - 18 && x < n.x + W + 18 && y > n.y - 8 && y < n.y + H + 8) return { id, side: x < n.x + W / 2 ? "S" : "F", n }; return null; };
    const fingers = new Map(); let grab = null;
    root.addEventListener("pointerdown", (e) => {
      if (e.button) return; const [x, y] = spot(e); fingers.set(e.pointerId, [x, y]); root.setPointerCapture(e.pointerId); const g = e.target.closest?.("[data-id]"), side = e.target.dataset?.side;
      grab = { x, y, z: { ...z }, id: g?.dataset.id, side, far: false }; if (side && g) { grab.line = svg("path", { class: "pl-l is-new" }); grab.tip = h("div", { class: "pl-tip", role: "status" }); over.append(grab.line); box.append(grab.tip); }
    });
    root.addEventListener("pointermove", (e) => {
      const [x, y] = spot(e);
      if (!grab) { const id = e.target.closest?.("[data-id]")?.dataset.id || ""; if (id !== (st.over || "")) { const old = st.over; st.over = id; for (const i of [old, id]) if (i && lay.nodes.has(i)) { const g = $(`[data-id="${i}"]`, over); if (g) g.replaceWith(boxOf(by.get(i), lay.nodes.get(i), root.dataset.how)); } } return; }
      if (fingers.size === 2 && fingers.has(e.pointerId)) { const [a, b] = [...fingers.values()], before = Math.hypot(a[0] - b[0], a[1] - b[1]); fingers.set(e.pointerId, [x, y]); const [c, d] = [...fingers.values()]; grab.far = true; zoom(Math.hypot(c[0] - d[0], c[1] - d[1]) / Math.max(1, before), (c[0] + d[0]) / 2, (c[1] + d[1]) / 2); grab.z = { ...z }; grab.x = x; grab.y = y; return; }
      if (Math.abs(x - grab.x) + Math.abs(y - grab.y) > 4) grab.far = true; if (!grab.far) return;
      if (grab.line) {
        const n = lay.nodes.get(grab.id), to = near(x, y), aim = to && to.id !== grab.id ? to : null, sx = n.x + (grab.side === "F" ? W : 0), sy = n.y + H / 2, ex = aim ? aim.n.x + (aim.side === "F" ? W : 0) : (x - z.x) / z.k, ey = aim ? aim.n.y + H / 2 : (y - z.y) / z.k;
        grab.line.setAttribute("d", `M${sx} ${sy}L${ex} ${ey}`); grab.aim = aim; grab.tip.textContent = aim ? sayLink(one(aim.id), grab.id, grab.side + aim.side) : "Let go on the edge of another task"; grab.tip.style.transform = `translate(${Math.min(x + 14, size()[0] - 250)}px, ${y + 16}px)`;
      } else { z = st.net = { ...grab.z, x: grab.z.x + x - grab.x, y: grab.z.y + y - grab.y }; root.classList.add("is-held"); draw(); }
    });
    const drop = (e) => { fingers.delete(e.pointerId); const g = grab; grab = null; root.classList.remove("is-held"); if (!g) return; g.line?.remove(); g.tip?.remove(); if (e.type === "pointercancel") return; if (g.line && g.aim) addLink(g.aim.id, { task: g.id, type: g.side + g.aim.side, lag: 0 }); else if (!g.far) { if (st.linking && g.id && g.id !== st.linking) endLink(g.id); else choose(g.id || ""); } };
    root.addEventListener("pointerup", drop); root.addEventListener("pointercancel", drop);
    root.addEventListener("dblclick", (e) => { const id = e.target.closest?.("[data-id]")?.dataset.id; if (id) details(id, true); });
    root.addEventListener("wheel", (e) => { e.preventDefault(); const [x, y] = spot(e); if (e.ctrlKey || e.metaKey) zoom(Math.exp(-e.deltaY * (e.deltaMode ? .05 : .01)), x, y); else { z = st.net = { ...z, x: z.x - (e.shiftKey ? e.deltaY : e.deltaX), y: z.y - (e.shiftKey ? 0 : e.deltaY) }; draw(); } }, { passive: false });
    function walk(dx, dy) {
      const n = lay.nodes.get(st.sel); if (!n) { choose(plan.path[0] || plan.tasks[0]?.id || ""); return reveal(st.sel); }
      const linked = dx ? plan.links.filter((k) => k[dx > 0 ? "pred" : "succ"] === st.sel).map((k) => k[dx > 0 ? "succ" : "pred"]) : null; let best = "", least = Infinity;
      for (const [id, m] of lay.nodes) { if (id === st.sel || (linked?.length && !linked.includes(id))) continue; const x = m.x - n.x, y = m.y - n.y; if (!linked?.length && (dx ? x * dx <= 0 : y * dy <= 0)) continue; const far = dx ? Math.abs(x) + 2.2 * Math.abs(y) - (by.get(id).critical ? 40 : 0) : Math.abs(y) + 2.2 * Math.abs(x); if (far < least) { least = far; best = id; } }
      if (best) { choose(best); reveal(best); }
    }
    box.append(root, h("div", { class: "pl-zoom glass", role: "group", "aria-label": "Size" }, tool("-", "Smaller", () => zoom(1 / 1.25)), tool("+", "Larger", () => zoom(1.25)), h("button", { type: "button", class: "btn btn--quiet btn--small", title: "Show everything (0)", onclick: fit }, "Fit")), readBox());
    const watch = new ResizeObserver(() => { last = ""; if (!z) open(); else draw(); }); watch.observe(root);
    return { draw: () => { last = ""; if (z) draw(); else open(); }, reveal, walk, zoom, fit, end: () => watch.disconnect(), lay };
  }
  const tool = (sign, label, run) => h("button", { type: "button", class: "icon", "aria-label": label, title: label, onclick: run }, svg("svg", { viewBox: "0 0 24 24", class: "ico", "aria-hidden": "true" }, svg("path", { d: sign === "+" ? "M12 6v12M6 12h12" : "M6 12h12" })));
  /* The key to a box, drawn as a box. Folded away when the person closes it. */
  function readBox() {
    const open = (() => { try { return localStorage.getItem("netie:plan-key") !== "0"; } catch { return true; } })();
    return h("details", { class: "pl-key glass", open, ontoggle: (e) => { try { localStorage.setItem("netie:plan-key", e.target.open ? "1" : "0"); } catch { /* private window */ } } }, h("summary", {}, "How to read a box"),
      h("table", {}, h("tbody", {}, h("tr", {}, h("td", {}, "Earliest start"), h("td", {}, "Days"), h("td", {}, "Earliest finish")), h("tr", {}, h("td", { colspan: 3 }, h("b", {}, "Task"))), h("tr", {}, h("td", {}, "Latest start"), h("td", {}, "Float"), h("td", {}, "Latest finish")))),
      h("p", {}, h("i", { class: "pl-key__hot" }), "A heavy outline and heavy lines hold the finish."));
  }
  const sayLink = (to, from, type) => { const a = one(from).name, b = to.name; return { FS: `${b} starts after ${a} finishes`, SS: `${b} starts after ${a} starts`, FF: `${b} finishes after ${a} finishes`, SF: `${b} finishes after ${a} starts` }[type] + ` (${type})`; };

  /* ---- Gantt view ---- */
  const ROW = 34, TOP = 46;
  function gantt(box) {
    const plan = cur(), tasks = plan.tasks, row = new Map(tasks.map((t, i) => [t.id, i])), base = plan.baseline?.tasks || st.page.baseline?.tasks || {}, LEFT = Math.min(330, Math.max(272, Math.round((ui.view.clientWidth || 900) * .28)));
    const every = tasks.flatMap((t) => [num(t.start), num(t.late_start), num(t.finish), num(t.late_finish), ...(base[t.id] || []).map(num), ...(was(t.id) ? [num(was(t.id).start), num(was(t.id).finish)] : [])]), first = Math.min(...every, num(plan.start)) - 3, last = Math.max(...every) + 12, total = last - first + 1;
    const room = (ui.view.clientWidth || 900) - LEFT - 4; if (!st.day) { st.day = Math.min(30, Math.max(5, room / total)); st.auto = true; }
    const scroller = h("div", { class: "pl-g", tabindex: "0", role: "grid", "aria-label": "Gantt chart. Up and down choose a task, Alt with left or right moves it, Shift with left or right changes its days.", "aria-rowcount": tasks.length, "data-k": "plan-view" }), inner = h("div", { class: "pl-g__in" }), names = h("div", { class: "pl-g__names", style: `width:${LEFT}px` }), corner = h("div", { class: "pl-g__corner", style: `width:${LEFT}px` }, h("span", {}, "Task"), h("span", { class: "num" }, "Days"), h("span", { class: "num" }, "Float")), chart = svg("svg", { class: "pl-g__c", style: `left:${LEFT}px` }), scale = svg("svg", { class: "pl-g__s" });
    inner.append(h("div", { class: "pl-g__top" }, corner, scale), names, chart); scroller.append(inner); box.append(scroller);
    const X = (n) => (n - first) * st.day; let done = "", grab = null;
    const edges = (t, a = t.start, b = t.finish) => t.milestone ? (() => { const x = X(num(a) + (t.at_end ? 1 : 0)); return [x, x]; })() : [X(num(a)), X(num(b) + 1)];
    function size() { const wide = Math.max(room, total * st.day), tall = tasks.length * ROW + 110; inner.style.width = LEFT + wide + "px"; inner.style.height = TOP + tall + "px"; chart.setAttribute("width", wide); chart.setAttribute("height", tall); scale.setAttribute("width", wide); scale.setAttribute("height", TOP); done = ""; }
    function draw() {
      const y0 = Math.max(0, Math.floor(scroller.scrollTop / ROW) - 6), y1 = Math.min(tasks.length, y0 + Math.ceil((scroller.clientHeight || 600) / ROW) + 14), x0 = Math.max(0, Math.floor(scroller.scrollLeft / 200) - 1), key = [y0, y1, x0, st.day, st.sel].join(); if (key === done) return; done = key;
      const from = first + Math.floor(x0 * 200 / st.day), to = Math.min(first + Math.ceil(Math.max(room, total * st.day) / st.day), from + Math.ceil(((scroller.clientWidth || 900) + 600) / st.day)), tall = Number(chart.getAttribute("height"));
      /* the calendar */
      const off = [], grid = [], marks = [];
      for (let n = from; n <= to; n++) {
        const d = isoOf(n), x = X(n), dom = +d.slice(8), mon = dayName(n) === "Mon"; if (!works(n) && st.day >= 3) off.push(`M${f(x)} 0h${f(st.day)}v${tall}h${f(-st.day)}z`);
        if (dom === 1 || (mon && st.day >= 5)) grid.push(`M${f(x)} 0V${tall}`);
        if (dom === 1 || n === from) { const next = new Date(Date.UTC(+d.slice(0, 4), +d.slice(5, 7), 1)) / 864e5; if ((next - n) * st.day > 62) marks.push(svg("text", { class: "pl-g__m", x: x + 6, y: 17 }, `${MONTHS[+d.slice(5, 7) - 1]} ${d.slice(0, 4)}`)); if (dom === 1) marks.push(svg("path", { class: "pl-g__line", d: `M${f(x)} 0V${TOP}` })); }
        const near = X(num(plan.today)) - x; if (near > -44 && near < 20 && st.day < 22) continue; /* the word Today stands there */
        if (st.day >= 22) marks.push(svg("text", { class: "pl-g__d" + (works(n) ? "" : " is-off"), x: x + st.day / 2, y: 37, "text-anchor": "middle" }, dom)); else if (mon && st.day >= 4) marks.push(svg("text", { class: "pl-g__d", x: x + 6, y: 37 }, st.day >= 7 || Math.round(n / 7) % 2 ? dom : ""));
      }
      const now = X(num(plan.today)), today = num(plan.today) >= first && num(plan.today) <= to;
      if (today) marks.push(svg("rect", { class: "pl-g__nowb", x: now - 1, y: 23, width: 42, height: 18, rx: 4 }), svg("text", { class: "pl-g__nowt", x: now + 20, y: 36, "text-anchor": "middle" }, "Today"));
      scale.replaceChildren(...marks);
      const back = svg("g"), lines = svg("g"), bars = svg("g"); back.append(svg("path", { class: "pl-g__off", d: off.join("") || "M0 0" }), svg("path", { class: "pl-g__line", d: grid.join("") || "M0 0" }));
      const rows = []; for (let i = y0; i < y1; i++) rows.push(`M0 ${(i + 1) * ROW}H${f(X(to))}`); back.append(svg("path", { class: "pl-g__rule", d: rows.join("") || "M0 0" }));
      if (row.has(st.sel)) back.append(svg("rect", { class: "pl-g__on", x: 0, y: row.get(st.sel) * ROW, width: f(X(to)), height: ROW }));
      if (today) back.append(svg("path", { class: "pl-g__now", d: `M${f(now)} 0V${tall}` }));
      for (const k of plan.links) {
        const a = row.get(k.pred), b = row.get(k.succ); if (a === undefined || b === undefined || Math.max(a, b) < y0 || Math.min(a, b) > y1) continue; const p = tasks[a], s = tasks[b], ax = edges(p)[k.type[0] === "F" ? 1 : 0], bx = edges(s)[k.type[1] === "F" ? 1 : 0], out = k.type[0] === "F" ? 1 : -1, come = k.type[1] === "S" ? -1 : 1, ay = a * ROW + ROW / 2, by = b * ROW + ROW / 2, step = b > a ? 1 : -1, gap = p.milestone ? 9 : 0, land = s.milestone ? 8 : 0;
        const x1 = ax + out * (7 + gap), x2 = bx + come * (9 + land), pts = [[ax + out * gap, ay]]; if ((out > 0 && come < 0 && x1 <= x2)) pts.push([x1, ay], [x1, by]); else if (out === come) { const x = out > 0 ? Math.max(x1, x2) : Math.min(x1, x2); pts.push([x, ay], [x, by]); } else pts.push([x1, ay], [x1, ay + step * ROW / 2], [x2, ay + step * ROW / 2], [x2, by]); pts.push([bx + come * land, by]);
        const mark = (k.critical ? " is-hot" : "") + (st.sel === k.pred || st.sel === k.succ ? " is-sel" : ""); lines.append(svg("path", { class: "pl-l" + mark, d: path(pts, 4) }), svg("path", { class: "pl-a" + mark, d: head(pts, 4) }));
      }
      const left = [];
      for (let i = y0; i < y1; i++) { const t = tasks[i]; bars.append(barOf(t, i)); left.push(nameOf(t, i)); }
      chart.replaceChildren(back, lines, bars); names.replaceChildren(...left);
    }
    function nameOf(t, i) { const w = was(t.id); return h("div", { class: "pl-g__n" + (t.critical ? " is-hot" : "") + (t.id === st.sel ? " is-on" : "") + (t.progress === 100 ? " is-done" : "") + (t.outside ? " is-out" : ""), style: `top:${i * ROW}px`, "data-id": t.id, role: "row", "aria-rowindex": i + 1, "aria-selected": String(t.id === st.sel), title: t.name, onclick: () => choose(t.id), ondblclick: () => details(t.id, true) }, h("span", { role: "gridcell" }, t.name), h("span", { class: "num" + (w && w.days !== t.days ? " is-moved" : ""), role: "gridcell" }, t.milestone ? "" : t.guessed ? "1?" : t.days), h("span", { class: "num" + (w && w.total_float !== t.total_float ? " is-moved" : ""), role: "gridcell" }, t.total_float)); }
    function barOf(t, i) {
      const [a, b] = edges(t), y = i * ROW, g = svg("g", { class: "pl-b" + (t.critical ? " is-hot" : "") + (t.id === st.sel ? " is-on" : "") + (t.outside ? " is-out" : "") + (t.progress === 100 ? " is-done" : "") + (t.late || t.misses_date ? " is-late" : ""), "data-id": t.id, "data-row": i }), mid = y + ROW / 2, w = was(t.id), old = base[t.id];
      if (old) { const [c, d] = edges(t, old[0], old[1]); g.append(t.milestone ? svg("path", { class: "pl-b__was", d: `M${f(c)} ${y + ROW - 9}l4 4l-4 4l-4 -4z` }) : svg("rect", { class: "pl-b__was", x: c, y: y + ROW - 6, width: Math.max(2, d - c), height: 3, rx: 1.5 })); }
      if (w && moved(t)) { const [c, d] = edges(w); g.append(w.milestone ? svg("path", { class: "pl-b__ghost", d: `M${f(c)} ${mid - 8}l8 8l-8 8l-8 -8z` }) : svg("rect", { class: "pl-b__ghost", x: c + .5, y: mid - 8.5, width: Math.max(3, d - c - 1), height: 17, rx: 3 })); }
      if (t.total_float > 0 && t.progress < 100) { const end = edges(t, t.late_start, t.late_finish)[1], free = t.free_float >= t.total_float ? end : t.free_float > 0 ? X(freeEnd(t)) : b, from = b + (t.milestone ? 8 : 0); if (free > from) g.append(svg("path", { class: "pl-b__free", d: `M${f(from)} ${mid}H${f(free)}` })); if (end > free) g.append(svg("path", { class: "pl-b__slack", d: `M${f(Math.max(free, from))} ${mid}H${f(end)}` })); g.append(svg("path", { class: "pl-b__free", d: `M${f(end)} ${mid - 4}v8` })); }
      if (t.milestone) g.append(svg("path", { class: "pl-b__b", d: `M${f(a)} ${mid - 8}l8 8l-8 8l-8 -8z` }));
      else { const wide = Math.max(3, b - a - 1); g.append(svg("rect", { class: "pl-b__b", x: a + .5, y: mid - 8.5, width: wide, height: 17, rx: 3 })); if (t.progress > 0) g.append(svg("rect", { class: "pl-b__p", x: a + 2.5, y: mid + 2.5, width: Math.max(1, (wide - 4) * t.progress / 100), height: 3.5, rx: 1.5 })); }
      if (t.due_on) { const x = X(num(t.due_on) + 1); g.append(svg("path", { class: "pl-b__due" + (t.misses_date ? " is-bad" : ""), d: `M${f(x)} ${mid - 11}v22M${f(x)} ${mid - 11}l7 3.500l-7 3.500` })); }
      g.append(svg("title", {}, `${t.name}. ${span(t)}. ${slip(t)}`));
      if (!t.outside) g.append(svg("rect", { class: "pl-b__hit", x: a - (t.milestone ? 10 : 0), y: y + 3, width: Math.max(8, b - a) + (t.milestone ? 12 : 0), height: ROW - 6 }), t.milestone ? null : svg("rect", { class: "pl-b__end", x: b - Math.min(7, (b - a) / 3), y: y + 3, width: 12, height: ROW - 6 }));
      return g;
    }
    /* the day after the last one of the free float */
    function freeEnd(t) { let n = num(t.finish), left = t.free_float; while (left > 0) { n++; if (works(n)) left--; } return n + 1; }
    chart.addEventListener("pointerdown", (e) => { const g = e.target.closest("[data-id]"); if (e.button || !g) { if (!g) choose(""); return; } const t = one(g.dataset.id); choose(t.id); if (t.outside || e.pointerType === "touch") return; e.preventDefault(); scroller.focus({ preventScroll: true }); chart.setPointerCapture(e.pointerId); grab = { t, x: e.clientX, end: e.target.classList.contains("pl-b__end"), tip: h("div", { class: "pl-tip", role: "status" }), n: 0 }; });
    chart.addEventListener("pointermove", (e) => {
      if (!grab) return; const by = Math.round((e.clientX - grab.x) / st.day), t = grab.t; if (by === grab.n && grab.tip.isConnected) return; if (!by && !grab.tip.isConnected) return; grab.n = by; const g = $(`[data-id="${t.id}"]`, chart), bar = g && $(".pl-b__b", g), r = box.getBoundingClientRect(); if (!grab.tip.isConnected) box.append(grab.tip); grab.tip.style.transform = `translate(${Math.min(e.clientX - r.left + 12, r.width - 200)}px, ${e.clientY - r.top + 18}px)`;
      if (grab.end) { const n = Math.max(1, workdays(num(t.start), num(t.finish) + by)); let end = num(t.start) - 1, left = n; while (left) { end++; if (works(end)) left--; } grab.days = n; grab.tip.textContent = `${days(n)}, to ${full(isoOf(end))}`; bar?.setAttribute("width", Math.max(3, X(end + 1) - X(num(t.start)) - 1)); }
      else { let d = num(t.start) + by; while (!works(d)) d += by < 0 ? -1 : 1; grab.start = isoOf(d); grab.tip.textContent = `Not before ${full(grab.start)}`; g?.setAttribute("transform", `translate(${X(d) - X(num(t.start))} 0)`); }
    });
    const drop = (e) => { const g = grab; grab = null; if (!g) return; g.tip.remove(); if (e.type === "pointercancel" || !g.n) { done = ""; return draw(); } if (g.end) { if (g.days !== g.t.days) return edit(g.t.id, { days: g.days }); } else if (g.start !== g.t.start) return moveTo(g.t, g.start); done = ""; draw(); };
    chart.addEventListener("pointerup", drop); chart.addEventListener("pointercancel", drop); chart.addEventListener("dblclick", (e) => { const id = e.target.closest("[data-id]")?.dataset.id; if (id) details(id, true); });
    function zoom(by, px) { const x = px ?? (scroller.clientWidth - LEFT) / 2, day = (scroller.scrollLeft + x) / st.day; st.auto = false; st.day = Math.min(48, Math.max(1.2, st.day * by)); size(); draw(); scroller.scrollLeft = day * st.day - x; draw(); }
    function fit() { st.day = Math.min(30, Math.max(1.2, room / total)); size(); scroller.scrollLeft = 0; draw(); }
    scroller.addEventListener("wheel", (e) => { if (!e.ctrlKey && !e.metaKey) return; e.preventDefault(); zoom(Math.exp(-e.deltaY * .006), Math.max(0, e.clientX - scroller.getBoundingClientRect().left - LEFT)); }, { passive: false });
    let wait = 0; scroller.addEventListener("scroll", () => { st.left = scroller.scrollLeft; st.top = scroller.scrollTop; if (!wait) wait = requestAnimationFrame(() => { wait = 0; draw(); }); }, { passive: true });
    function reveal(id) { const i = row.get(id); if (i === undefined) return; const y = i * ROW, tall = scroller.clientHeight - TOP; if (y < scroller.scrollTop) scroller.scrollTop = y; else if (y + ROW > scroller.scrollTop + tall - 50) scroller.scrollTop = y + ROW - tall + 50; const t = tasks[i], a = X(num(t.start)), b = X(num(t.finish) + 1), wide = scroller.clientWidth - LEFT; if (a < scroller.scrollLeft) scroller.scrollLeft = a - 30; else if (b > scroller.scrollLeft + wide) scroller.scrollLeft = Math.min(a - 30, b - wide + 40); draw(); }
    box.append(h("div", { class: "pl-zoom glass", role: "group", "aria-label": "Size" }, tool("-", "Smaller", () => zoom(1 / 1.3)), tool("+", "Larger", () => zoom(1.3)), h("button", { type: "button", class: "btn btn--quiet btn--small", title: "Show everything (0)", onclick: fit }, "Fit")), legend(Object.keys(base).length));
    size(); const built = ui.view.clientWidth, watch = new ResizeObserver(() => { if (!grab && Math.abs(ui.view.clientWidth - built) > 40) { if (st.auto) st.day = 0; return paint(); } done = ""; return draw(); }); watch.observe(scroller); requestAnimationFrame(() => { scroller.scrollLeft = st.left; scroller.scrollTop = st.top; draw(); });
    return { draw: () => { done = ""; draw(); }, reveal, zoom, fit, end: () => watch.disconnect(), walk: (dx, dy) => { if (!dy) return; const i = row.has(st.sel) ? row.get(st.sel) + dy : 0, t = tasks[Math.max(0, Math.min(tasks.length - 1, i))]; if (t) { choose(t.id); reveal(t.id); } } };
  }
  const sample = (cls, d) => svg("svg", { width: 34, height: 14, viewBox: "0 0 34 14", class: "pl-b " + cls, "aria-hidden": "true" }, d);
  const legend = (base) => h("ul", { class: "pl-legend" }, h("li", {}, sample("is-hot", svg("rect", { class: "pl-b__b", x: 1, y: 1.5, width: 32, height: 11, rx: 2 })), "Holds the finish"), h("li", {}, sample("", svg("rect", { class: "pl-b__b", x: 1, y: 1.5, width: 32, height: 11, rx: 2 })), "Has room"), h("li", {}, sample("", svg("path", { class: "pl-b__free", d: "M1 7H33M33 3v8" })), "Can slip alone"), h("li", {}, sample("", svg("path", { class: "pl-b__slack", d: "M1 7H33" })), "Slips and pushes others"), base ? h("li", {}, sample("", svg("rect", { class: "pl-b__was", x: 1, y: 5, width: 32, height: 3, rx: 1.5 })), "The plan you compare with") : null);

  /* ---- table view ---- */
  const COLS = [
    { k: "id", t: "Id", w: 58 }, { k: "name", t: "Task", w: 0, edit: "text" }, { k: "days", t: "Days", w: 52, n: 1, edit: "number" }, { k: "links", t: "Waits for", w: 140, edit: "text" },
    { k: "start", t: "Starts", w: 74 }, { k: "finish", t: "Finishes", w: 74 }, { k: "total_float", t: "Float", w: 52, n: 1 }, { k: "free_float", t: "Free", w: 48, n: 1 }, { k: "late_start", t: "Late start", w: 80 }, { k: "late_finish", t: "Late finish", w: 86 },
    { k: "start_on", t: "Not before", w: 100, edit: "date" }, { k: "due_on", t: "Must finish by", w: 112, edit: "date" }, { k: "progress", t: "Done", w: 66, n: 1, edit: "number" }, { k: "owner", t: "Who", w: 104 },
  ];
  function table(box) {
    const plan = cur(), tasks = plan.tasks, row = new Map(tasks.map((t, i) => [t.id, i])), grid = `grid-template-columns:${COLS.map((c) => c.w ? c.w + "px" : "minmax(190px, 1fr)").join(" ")}`, wide = COLS.reduce((s, c) => s + (c.w || 190), 0);
    const scroller = h("div", { class: "pl-t", role: "grid", tabindex: "0", "aria-label": "Plan as a table. Arrow keys move, Enter changes a cell.", "aria-rowcount": tasks.length, "data-k": "plan-view" }), body = h("div", { class: "pl-t__b", style: `height:${tasks.length * ROW + 110}px;min-width:${wide}px` });
    scroller.append(h("div", { class: "pl-t__h", role: "row", style: grid + `;min-width:${wide}px` }, COLS.map((c) => h("span", { role: "columnheader", class: c.n ? "num" : "" }, c.t))), body); box.append(scroller); let done = "", busy = false;
    const show = (t, c) => c.k === "days" ? (t.milestone ? "0" : t.guessed ? "1?" : t.days) : c.k === "links" ? waits(t) : /^(start|finish|late_start|late_finish|start_on|due_on)$/.test(c.k) ? short(t[c.k]) : c.k === "progress" ? (t.progress ? t.progress + "%" : "") : c.k === "owner" ? Co.who(t.owner) : c.k === "free_float" || c.k === "total_float" ? t[c.k] : t[c.k] || "";
    function draw() {
      if (busy) return; const y0 = Math.max(0, Math.floor(scroller.scrollTop / ROW) - 8), y1 = Math.min(tasks.length, y0 + Math.ceil((scroller.clientHeight || 600) / ROW) + 18), key = [y0, y1, st.sel, st.col].join(); if (key === done) return; done = key;
      body.replaceChildren(...tasks.slice(y0, y1).map((t, i) => { const w = was(t.id); return h("div", { class: "pl-t__r" + (t.critical ? " is-hot" : "") + (t.id === st.sel ? " is-on" : "") + (t.progress === 100 ? " is-done" : "") + (t.outside ? " is-out" : ""), role: "row", "aria-rowindex": y0 + i + 1, "aria-selected": String(t.id === st.sel), "data-id": t.id, style: `top:${(y0 + i) * ROW}px;${grid}` }, COLS.map((c, n) => h("span", { role: "gridcell", "data-c": n, class: (c.n ? "num" : "") + (c.edit && !t.outside ? " can" : "") + (t.id === st.sel && n === st.col ? " is-cell" : "") + (w && String(show(w, c)) !== String(show(t, c)) ? " is-moved" : "") + (c.k === "finish" && (t.late || t.misses_date) ? " is-bad" : ""), title: c.k === "name" ? t.name : c.k === "total_float" ? slip(t) : c.k === "links" ? t.links.map((k) => sayLink(t, k.task, k.type)).join("\n") : null }, show(t, c)))); }));
    }
    function change() {
      const t = one(st.sel), c = COLS[st.col], cell = $(".is-cell", body); if (!t || !cell) return; if (c.k === "owner" || c.k === "id" || !c.edit) return details(t.id, true); if (t.outside) return say("This task belongs to another project. Open that plan to change it.");
      busy = true; const first = c.k === "links" ? waits(t) : c.k === "days" ? (t.guessed ? "" : t.days) : c.k === "progress" ? t.progress : t[c.k] || "", input = h("input", { type: c.edit === "text" ? "text" : c.edit, value: first, "aria-label": `${c.t}, ${t.name}`, min: c.edit === "number" ? 0 : null, max: c.k === "progress" ? 100 : c.edit === "number" ? 3650 : null }); let over = false;
      const end = async (keep, go) => { if (over) return; over = true; busy = false; const v = input.value.trim(); done = ""; draw(); scroller.focus({ preventScroll: true }); if (keep && v !== String(first)) await typed(t, c.k, v); if (go) walk(...go); };
      input.addEventListener("keydown", (e) => { e.stopPropagation(); if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); end(true, [0, 1]); } else if (e.key === "Tab") { e.preventDefault(); end(true, [e.shiftKey ? -1 : 1, 0]); } else if (e.key === "Escape") { e.preventDefault(); end(false); } }); input.addEventListener("blur", () => end(true)); cell.replaceChildren(input); cell.classList.add("is-edit"); input.focus(); input.select?.();
    }
    function reveal(id) { const i = row.get(id); if (i === undefined) return; const y = i * ROW, tall = scroller.clientHeight - ROW; if (y < scroller.scrollTop) scroller.scrollTop = y; else if (y + ROW > scroller.scrollTop + tall - 40) scroller.scrollTop = y + ROW - tall + 40; draw(); $(".is-cell", body)?.scrollIntoView({ block: "nearest", inline: "nearest" }); }
    function walk(dx, dy) { if (busy) return; if (!row.has(st.sel)) { choose(tasks[0]?.id || ""); return reveal(st.sel); } st.col = Math.max(0, Math.min(COLS.length - 1, st.col + dx)); const id = tasks[Math.max(0, Math.min(tasks.length - 1, row.get(st.sel) + dy))].id; if (id !== st.sel) choose(id); draw(); reveal(id); }
    body.addEventListener("click", (e) => { const c = e.target.closest("[data-c]"), r = c?.closest("[data-id]"); if (!r || busy) return; const again = r.dataset.id === st.sel && +c.dataset.c === st.col; st.col = +c.dataset.c; if (r.dataset.id !== st.sel) choose(r.dataset.id); done = ""; draw(); if (again || !st.col) change(); }); body.addEventListener("dblclick", () => { if (!busy) change(); });
    let wait = 0; scroller.addEventListener("scroll", () => { st.top = scroller.scrollTop; if (!wait) wait = requestAnimationFrame(() => { wait = 0; draw(); }); }, { passive: true });
    const watch = new ResizeObserver(() => draw()); watch.observe(scroller); requestAnimationFrame(() => { scroller.scrollTop = st.top; draw(); });
    return { draw: () => { done = ""; draw(); }, reveal, walk, change, end: () => watch.disconnect(), zoom() {}, fit() {} };
  }
  async function typed(t, k, v) {
    try {
      if (k === "name") return v && saveNow(t, { title: v }, "Task renamed");
      if (k === "links") return edit(t.id, { links: v ? readWaits(v) : [] });
      if (k === "progress") return saveNow(t, { progress: whole(v || "0", 100) }, "Progress saved");
      if (k === "days") return v === "" ? undefined : edit(t.id, { days: whole(v, 3650) });
      return edit(t.id, { [k]: v || null });
    } catch (e) { say(e.message, true); }
    return undefined;
  }
  const whole = (v, most) => { if (!/^\d+$/.test(v) || +v > most) throw new Co.Fail(`Write a whole number from 0 to ${most}.`, 422); return +v; };

  /* ---- small screens: the list, each with its place in the whole ---- */
  function list(box) {
    const plan = cur(), a = num(plan.first || plan.start), b = Math.max(num(plan.finish || plan.start), ...plan.tasks.map((t) => num(t.finish))) + 1, X = (n) => f(100 * (n - a) / (b - a)), months = []; for (let n = a; n < b; n++) if (isoOf(n).endsWith("-01") || n === a) months.push([n, MONTHS[+isoOf(n).slice(5, 7) - 1]]);
    const shown = months.filter(([n], i) => !i ? X(months[1]?.[0] ?? b) > 11 : true), line = (cls = "") => shown.map(([n]) => h("i", { class: "pl-p__tick " + cls, style: `left:${X(n)}%` })), today = num(plan.today);
    box.append(h("div", { class: "pl-p" }, h("div", { class: "pl-p__s", "aria-hidden": "true" }, shown.map(([n, m]) => h("span", { style: `left:${X(n)}%` }, m))), h("ol", { "aria-label": "Tasks in the plan" }, plan.tasks.map((t) => {
      const x = X(num(t.start) + (t.milestone && t.at_end ? 1 : 0)), w = Math.max(1.2, X(num(t.finish) + 1) - X(num(t.start))), tail = X(num(t.late_finish) + 1) - x - w;
      return h("li", { class: (t.critical ? "is-hot " : "") + (t.progress === 100 ? "is-done " : "") + (t.id === st.sel ? "is-on" : ""), "data-id": t.id }, h("button", { type: "button", "data-k": "p" + t.id, onclick: () => details(t.id, true) }, h("b", {}, t.name), h("span", { class: moved(t) ? "is-moved" : "" }, t.days ? t.start === t.finish ? short(t.start) : `${short(t.start)} to ${short(t.finish)}` : short(t.start)), h("small", {}, t.progress === 100 ? "Done" : t.misses_date ? `Misses ${short(t.due_on)}` : t.late ? "Late" : t.critical ? "Holds the finish" : `Can slip ${days(t.total_float)}`),
        h("span", { class: "pl-p__t", "aria-hidden": "true" }, line(), today >= a && today < b && h("i", { class: "pl-p__now", style: `left:${X(today)}%` }), tail > 0 && t.progress < 100 && h("i", { class: "pl-p__tail", style: `left:${x + w}%;width:${tail}%` }), t.milestone ? h("i", { class: "pl-p__m", style: `left:${x}%` }) : h("i", { class: "pl-p__b", style: `left:${x}%;width:${w}%` }, t.progress > 0 && h("i", { style: `width:${t.progress}%` })))));
    }))));
    return { draw() { box.querySelectorAll(".pl-p li").forEach((l) => l.classList.toggle("is-on", l.dataset.id === st.sel)); }, reveal(id) { $(`[data-id="${CSS.escape(id)}"]`, box)?.scrollIntoView({ block: "nearest" }); }, walk() {}, zoom() {}, fit() {}, end() {} };
  }

  /* ---- trying, keeping, putting back ---- */
  function body() { const changes = [...st.edits].map(([id, x]) => ({ id, version: one(id, st.page).version, ...x })); return { project_id: st.project, changes, ...(st.start ? { start: st.start } : {}) }; }
  async function attempt(undo) {
    const me = ++asked; st.refused = ""; if (!st.edits.size && !st.start) { st.tried = null; paint(); return; }
    try { const got = await api("/schedule/what-if", { json: body() }); if (me !== asked) return; steady(got.plan); st.tried = got; }
    catch (e) { if (me !== asked) return; undo(); if (e.status === 409) { putBack(); Co.said("Somebody changed this task first. This is the latest."); await Co.refresh(); return; } st.refused = e.message; }
    paint();
  }
  /* Joins one more change to what is being tried. A field that is back to what is kept is no change. */
  function edit(id, fields) {
    if (st.prop) return say("Answer the proposal first, then change the plan.");
    const t = one(id, st.page); if (!t || t.outside) return say("This task belongs to another project. Open that plan to change it.");
    const before = st.edits.get(id), next = { ...before, ...fields }, same = (k, v) => k === "links" ? JSON.stringify(v) === JSON.stringify(t.links) : k === "days" && t.guessed ? false : v === t[k];
    if ("days" in fields) delete next.milestone; if ("milestone" in fields) delete next.days;
    for (const [k, v] of Object.entries(next)) if (same(k, v)) delete next[k];
    const old = new Map(st.edits); if (Object.keys(next).length) st.edits.set(id, next); else st.edits.delete(id);
    st.note = ""; return attempt(() => { st.edits = old; });
  }
  async function moveTo(t, day) {
    const kept = one(t.id, st.page).start_on; await edit(t.id, { start_on: day }); const now = one(t.id);
    if (now && now.start > day) { const why = now.why; await edit(t.id, { start_on: kept && kept > day ? null : kept }); say(`${t.name} cannot start before ${full(now.start)}. ${why}`); }
  }
  function putBack() { st.edits.clear(); st.start = ""; st.tried = null; st.prop = null; st.refused = st.note = ""; st.linking = ""; asked++; }
  async function keep() {
    if (st.prop) return answer(true); if (!st.tried) return;
    await Co.act(async () => { let got; try { got = await api("/schedule/keep", { json: body() }); } catch (e) { if (e.status === 409) putBack(); throw e; } const said = got.diff.finish_before !== got.diff.finish_after ? `Kept. The plan now finishes ${full(got.diff.finish_after)}.` : "Kept."; putBack(); Co.said(said, got.history_ids.length ? { text: "Undo", run: async () => { await api("/schedule/undo", { json: { history_ids: got.history_ids } }); Co.said("Put back as it was"); await Co.refresh(); } } : null); await Co.refresh(); });
  }
  async function saveNow(t, fields, done) { if (st.tried) return say("Keep or put back the change first."); await Co.act(async () => { await Co.save("tasks", t, fields, done); await Co.refresh(); }); }
  function say(text, bad) { if (st.tried && !bad) { st.note = text; bar(); } else { st.refused = text; bar(); } }
  function addLink(id, link) {
    const t = one(id); if (id === link.task) return undefined; if (t.links.some((k) => k.task === link.task && k.type === link.type)) return say("That link is already there.");
    choose(id); return edit(id, { links: [...t.links.map((k) => ({ ...k })), link] });
  }
  function endLink(id) { const from = st.linking; st.linking = ""; addLink(id, { task: from, type: "FS", lag: 0 }); }

  /* ---- proposals ---- */
  async function look(id, note) { await Co.act(async () => { putBack(); const p = await api("/schedule/proposals/" + id); st.prop = p; st.note = note || ""; st.tried = p.refused ? null : { plan: steady(p.plan), diff: p.diff }; paint(); }); }
  /* A yes carries ``seen``, the mark of what this page showed. When anything moved since, the server says no and it is shown again. */
  async function answer(yes) {
    const p = st.prop; await Co.act(async () => {
      let got; try { got = await api(`/schedule/proposals/${p.id}/${yes ? "accept" : "refuse"}`, { json: yes ? { seen: p.seen } : {} }); }
      catch (e) { if (e.status !== 409) throw e; await Co.refresh(); return look(p.id, e.message); }
      putBack(); Co.said(yes ? "Added to the plan" : "Not added", yes && got.history_ids?.length ? { text: "Undo", run: async () => { await api("/schedule/undo", { json: { history_ids: got.history_ids } }); await Co.refresh(); } } : null); await Co.refresh(); });
  }
  const asksTo = (p) => [p.changed && `change ${Co.some(p.changed, "task")}`, p.new && `add ${Co.some(p.new, "new task")}`].filter(Boolean).join(" and ");
  /* Every change in the proposal, field by field, as the server read it from the record. What the helper wrote about it comes last, as its words. */
  function askCard(p, d) {
    const row = (x) => h("div", {}, h("dt", {}, x.label), h("dd", {}, x.from && [h("span", {}, x.from), " becomes "], h("b", {}, x.to))), others = (d?.moved || []).filter((m) => !p.lines.some((l) => l.id === m.id));
    return h("div", { class: "pl-ask" },
      h("p", { role: "status" }, h("b", {}, p.refused ? "This proposal no longer fits." : p.kind === "file" ? `${p.title} would ${asksTo(p)}` : `${Co.who(p.made_by)} asks to ${asksTo(p)}`), st.note && h("span", { class: "pl-ask__new" }, st.note), h("span", {}, p.refused || [d.sentence, d.more].filter(Boolean).join(" "))),
      p.lines.length > 0 && h("div", { class: "pl-ask__all", tabindex: "0", role: "region", "aria-label": "Every change in this proposal" }, h("ul", {}, p.lines.map((l) => h("li", {}, h("strong", {}, l.new ? "New task: " : "", l.name, l.id && h("small", {}, " " + l.id)), h("dl", {}, l.fields.map(row))))),
        others.length > 0 && h("details", {}, h("summary", {}, `${Co.some(others.length, "other task")} ${others.length === 1 ? "moves" : "move"} with it`), h("ul", {}, others.map((m) => h("li", {}, `${m.name}: finishes ${short(m.finish_after)}, was ${short(m.finish_before)}`)))),
        (p.problems || []).length > 0 && h("details", {}, h("summary", {}, Co.some(p.problems.length, "note") + " about the file"), h("ul", {}, p.problems.map((x) => h("li", {}, x))))),
      p.kind !== "file" && (p.why || p.title) && h("p", { class: "pl-ask__say" }, `${Co.who(p.made_by)} wrote: "`, Co.linked(p.why || p.title), '"'));
  }

  /* ---- the bar that says what a change does ---- */
  function bar() {
    const el = ui.bar; if (!el) return; const d = st.tried?.diff, p = st.prop; $(".pl-asks")?.classList.toggle("is-open", !!p); el.hidden = !d && !p && !st.refused && !st.linking; if (el.hidden) return;
    const key = (k) => h("kbd", {}, k), stop = () => { putBack(); paint(); };
    if (st.linking && !d) { fill(el, h("p", {}, h("b", {}, `Which task starts after ${one(st.linking)?.name} finishes?`), h("span", {}, "Choose it with the arrow keys and press Enter, or press it.")), btn("Stop", stop)); return; }
    el.classList.toggle("is-ask", !!p);
    if (p) { fill(el, askCard(p, d), h("div", { class: "pl-ask__do" }, btn("Not this", () => answer(false)), !p.refused && btn(p.kind === "file" ? "Add to the plan" : "Accept these changes", () => answer(true), { class: "btn--main" }), h("button", { type: "button", class: "icon", "aria-label": "Decide later", title: "Decide later", onclick: stop }, closeIcon()))); return; }
    if (st.refused && !d) { fill(el, h("p", { role: "alert" }, h("b", {}, "Not changed."), h("span", {}, st.refused)), btn("Close", () => { st.refused = ""; bar(); })); return; }
    const many = st.edits.size + (st.start ? 1 : 0);
    fill(el, h("p", { role: "status" }, h("b", {}, d.sentence), h("span", { class: st.refused ? "err" : "" }, [st.refused ? "The last change was left out. " + st.refused : st.note || d.more, !st.refused && many > 1 && `${many} changes together.`].filter(Boolean).join(" "))), btn(["Put back", key("Esc")], stop), btn(["Keep", key("K")], keep, { class: "btn--main" }));
  }
  const fill = (el, ...kids) => { el.replaceChildren(); return Co.add(el, kids); };
  const closeIcon = () => svg("svg", { viewBox: "0 0 24 24", class: "ico", "aria-hidden": "true" }, svg("path", { d: "M6.500 6.500l11 11M17.500 6.500l-11 11" }));

  /* ---- the task that is chosen ---- */
  function choose(id) { if (st.sel === id && ui.side && !ui.side.hidden === !!id) return; st.sel = id; ui.shown?.draw(); sideDraw(); const t = one(id); if (ui.live) ui.live.textContent = t ? `${t.name}. ${span(t)}. ${slip(t)}` : ""; if (t && window.Look?.context) Look.context({ kind: "task", id, name: t.name }); }
  function details(id, open) { st.side = open; st.sheet = open; if (st.sel !== id) choose(id); sideDraw(); if (open && !phone()) ui.side.querySelector("input,select,button")?.focus({ preventScroll: true }); }
  function sideDraw() {
    const el = ui.side, t = one(st.sel); if (!el) return; const small = phone(); el.hidden = !t || (small ? !st.sheet : !st.side || (st.view === "table" && !st.sheet)); if (el.hidden) return;
    const plan = cur(), kept = one(t.id, st.page), after = plan.links.filter((k) => k.pred === t.id), field = (label, input, hint) => { const id = "pl-" + label.replace(/\W+/g, "-").toLowerCase(); input.id = id; return h("div", { class: "pl-f" }, h("label", { for: id }, label), input, hint && h("small", {}, hint)); };
    const number = (v, name, run, most = 3650) => h("input", { type: "number", min: name === "lag" ? -most : 0, max: most, step: 1, value: v, disabled: off, class: "input num", "data-k": "pl-" + name, onchange: (e) => { const n = Number(e.target.value); if (Number.isInteger(n) && Math.abs(n) <= most) run(n); } });
    const step = (by) => { const n = Math.max(1, (one(t.id).days || 0) + by); edit(t.id, { days: n }); };
    const off = !!t.outside || !!st.prop, linkRow = (k, i) => { const p = one(k.task), set = (x) => edit(t.id, { links: one(t.id).links.map((l, n) => n === i ? { ...l, ...x } : { ...l }) }), real = plan.links.find((l) => l.pred === k.task && l.succ === t.id && l.type === k.type); return h("li", {}, h("span", { class: "pl-f__t" }, h("button", { type: "button", class: "plain", onclick: () => { choose(k.task); ui.shown.reveal(k.task); } }, p ? p.name : k.task + ", deleted"), !off && h("button", { type: "button", class: "icon", "aria-label": "Take this link away", title: "Take this link away", onclick: () => edit(t.id, { links: one(t.id).links.filter((_, n) => n !== i).map((l) => ({ ...l })) }) }, closeIcon())), h("span", { class: "pl-f__l" }, h("select", { class: "input", "aria-label": "Kind of link", disabled: off, onchange: (e) => set({ type: e.target.value }) }, KINDS.map(([v, n]) => h("option", { value: v, selected: v === k.type }, `${v}  ${n}`))), number(k.lag, "lag", (n) => set({ lag: n })), h("span", { class: "mute" }, "days")), h("small", {}, !real ? "" : real.slack === 0 ? "This is what holds it" : `${days(real.slack)} of room`)); };
    const others = plan.tasks.filter((x) => x.id !== t.id && !t.links.some((k) => k.task === x.id && k.type === "FS")), pick = h("input", { class: "input", list: "plTasks", placeholder: "Add a task it waits for", "aria-label": "Add a task it waits for", onchange: (e) => { const v = e.target.value.trim(), hit = others.find((x) => `${x.name} (${x.id})` === v || x.id.toLowerCase() === v.toLowerCase() || x.name.toLowerCase() === v.toLowerCase()); if (hit) { e.target.value = ""; addLink(t.id, { task: hit.id, type: "FS", lag: 0 }); } } });
    const focus = doc.activeElement?.dataset?.k;
    el.replaceChildren(); Co.add(el, [h("header", {}, h("small", { class: "mute" }, t.id), h("button", { type: "button", class: "icon", "aria-label": "Close", title: "Close", onclick: () => { st.sheet = false; if (small || st.view === "table") sideDraw(); else choose(""); } }, closeIcon())), h("h2", {}, t.name),
      h("p", { class: "pl-side__when" }, span(t), t.days > 0 && h("span", { class: "mute" }, t.guessed ? ", 1 day assumed" : ", " + days(t.days))), h("p", { class: "pl-side__slip" + (t.misses_date || t.late ? " is-bad" : "") }, t.late ? "Late. It was to finish " + full(t.finish) + "." : slip(t)), h("p", { class: "mute" }, t.why),
      off ? h("p", { class: "mute" }, t.outside ? "This task belongs to another project. " : "", t.outside && Co.link("Open that plan", "#/plan" + qs({ project: t.project_id, view: st.view }))) : h("fieldset", {}, h("legend", { class: "sr" }, "Plan of this task"),
        h("div", { class: "pl-f" }, h("label", { for: "pl-days" }, "Days"), h("div", { class: "pl-days" }, h("button", { type: "button", class: "icon", "aria-label": "One day less", disabled: t.milestone || t.days <= 1, onclick: () => step(-1) }, svg("svg", { viewBox: "0 0 24 24", class: "ico" }, svg("path", { d: "M6 12h12" }))), Object.assign(number(t.days, "days", (n) => edit(t.id, { days: n })), { id: "pl-days" }), h("button", { type: "button", class: "icon", "aria-label": "One day more", onclick: () => step(1) }, svg("svg", { viewBox: "0 0 24 24", class: "ico" }, svg("path", { d: "M12 6v12M6 12h12" }))))),
        h("div", { class: "pl-f" }, h("span"), h("label", { class: "pl-tick" }, h("input", { type: "checkbox", class: "check", checked: t.milestone, onchange: (e) => edit(t.id, { milestone: e.target.checked }) }), "Milestone")),
        field("Not before", h("input", { type: "date", class: "input", value: t.start_on || "", "data-k": "pl-start", onchange: (e) => edit(t.id, { start_on: e.target.value || null }) })), field("Must finish by", h("input", { type: "date", class: "input", value: t.due_on || "", "data-k": "pl-due", onchange: (e) => edit(t.id, { due_on: e.target.value || null }) })),
        field("Done", h("input", { type: "range", min: 0, max: 100, step: 5, value: t.progress, "data-k": "pl-done", "aria-valuetext": t.progress + " percent", oninput: (e) => { e.target.nextSibling.textContent = e.target.value + "%"; }, onchange: (e) => saveNow(kept, { progress: +e.target.value }, "Progress saved") }), t.progress + "%")),
      h("h3", {}, "Waits for"), t.links.length ? h("ul", { class: "pl-links" }, t.links.map(linkRow)) : h("p", { class: "mute" }, "Nothing. It starts with the plan."), !off && pick, h("datalist", { id: "plTasks" }, others.map((x) => h("option", { value: `${x.name} (${x.id})` }))),
      after.length > 0 && [h("h3", {}, "Then"), h("ul", { class: "pl-links" }, after.map((k) => h("li", {}, h("button", { type: "button", class: "plain", onclick: () => { choose(k.succ); ui.shown.reveal(k.succ); } }, one(k.succ)?.name || k.succ), h("small", {}, [linkText(k), k.slack ? `${days(k.slack)} of room` : "Moves with this task"].filter(Boolean).join(", ")))))],
      !off && h("div", { class: "acts" }, btn("Open the task", () => Co.act(() => Co.taskForm(kept)), { class: "btn--small" }), btn("What links here", () => Co.links.open("thing/tasks/" + t.id), { class: "btn--small btn--quiet" }))]);
    if (focus) el.querySelector(`[data-k="${CSS.escape(focus)}"]`)?.focus({ preventScroll: true });
  }

  /* ---- the page ---- */
  function paint() {
    if (!ui.view) return; const plan = cur(); ui.shown?.end(); ui.view.querySelectorAll(":scope > *").forEach((x) => x.remove());
    ui.shown = (phone() ? list : st.view === "gantt" ? gantt : st.view === "table" ? table : network)(ui.view); ui.shown.draw?.(); sum(plan); bar(); sideDraw();
  }
  function sum(plan) {
    const mine = plan.tasks.filter((t) => !t.outside), hot = mine.filter((t) => t.critical).length, late = mine.filter((t) => t.late).length, miss = mine.filter((t) => t.misses_date).length, base = st.page.baseline, gap = base && plan.finish ? num(plan.finish) - num(base.finish) : 0, changed = st.tried && plan.finish !== st.page.finish;
    const start = st.project ? h("button", { type: "button", class: "plain", title: "Change when the plan starts", "data-k": "plan-start", onclick: startForm }, full(plan.start)) : full(plan.first);
    ui.sum.replaceChildren(h("p", {}, "Finishes ", h("b", { class: changed ? "is-moved" : "" }, full(plan.finish)), ". Starts ", start, ". ", `${hot} of ${Co.some(mine.length, "task")} ${hot === 1 ? "holds" : "hold"} the finish.`, late > 0 && h("span", { class: "is-bad" }, ` ${late} ${late === 1 ? "is" : "are"} late.`), miss > 0 && h("span", { class: "is-bad" }, ` ${miss} ${miss === 1 ? "misses its" : "miss their"} date.`), base && ` ${gap ? `${days(Math.abs(gap))} ${gap > 0 ? "later" : "earlier"} than` : "Same finish as"} "${base.name}".`));
  }
  function startForm() { Co.form({ title: "When the plan starts", ok: "Try it", values: { start: cur().start }, fields: [{ name: "start", label: "First day", type: "date", required: true }], submit: async (x) => { if (!x.start) return; const old = st.start; st.start = x.start; await attempt(() => { st.start = old; }); $("#coBox").close(); return false; } }); }
  const menu = (at, items) => window.Look?.menu ? Look.menu(at, items) : Co.form({ title: "What to do", fields: [{ name: "what", label: "Choose", options: items.filter((x) => x !== "-").map((x, i) => [i, x.text]) }], ok: "Go on", submit: async (x) => { $("#coBox").close(); items.filter((y) => y !== "-")[+x.what].run(); return false; } });
  function save(format) { const a = h("a", { href: "/crew/schedule/export" + qs({ project_id: st.project, format }), download: "" }); doc.body.append(a); a.click(); a.remove(); }
  function bring() {
    const input = h("input", { type: "file", accept: ".xlsx,.csv,.xml", onchange: () => { const file = input.files[0]; if (file) Co.act(async () => { const got = await api("/schedule/import" + qs({ filename: file.name, project_id: st.project }), { method: "POST", body: file, headers: { "content-type": "application/octet-stream" } }); if (!got.proposal) return Co.said("This file says the same as the plan. Nothing to add."); await Co.refresh(); return look(got.proposal.id); }); } }); input.click();
  }
  function addForm() {
    if (st.tried) return say("Keep or put back the change first.");
    const names = st.page.projects.map((p) => [p.id, p.title]);
    return Co.form({ title: "New task in the plan", ok: "Add task", fields: [{ name: "title", label: "What needs doing", required: true }, { name: "days", label: "Days", mode: "numeric", value: "1", half: true, max: 4, hint: "0 makes it a milestone" }, { name: "links", label: "Waits for", value: st.sel, half: true, hint: "Such as T-3 or T-3FS+2" }, { name: "project_id", label: "Project", options: [["", "No project"], ...names], value: st.project }],
      submit: async (x) => { const got = await Co.save("tasks", null, { title: x.title, days: whole(x.days || "1", 3650), ...(x.links ? { links: readWaits(x.links) } : {}), ...(x.project_id ? { project_id: x.project_id } : {}), owner: "me" }, "Task added to the plan"); st.sel = got.id; } });
  }
  function projectForm() { Co.form({ title: "New project", ok: "Add project", fields: [{ name: "title", label: "Name", required: true }], submit: async (x) => { const p = await Co.save("projects", null, { title: x.title, status: "active" }, "Project added"); $("#coBox").close(); Co.go("plan" + qs({ project: p.id })); return false; } }); }
  function calendarForm() {
    const cal = st.page.calendar, box = $("#coBox"), err = h("p", { class: "err", role: "alert" }), off = h("textarea", { class: "input", rows: 6, id: "plOff", placeholder: "2027-01-01 New Year", value: cal.holidays.map((x) => `${x.on} ${x.name}`.trim()).join("\n") }), on = h("textarea", { class: "input", rows: 2, id: "plOn", value: cal.worked.map((x) => `${x.on} ${x.name}`.trim()).join("\n") }), ticks = WEEK_LONG.map((name, i) => h("input", { type: "checkbox", class: "check", value: i, checked: cal.workdays.includes(i), "aria-label": name })), effect = h("p", { class: "pl-effect", role: "status" });
    const lines = (el) => el.value.split("\n").map((x) => x.trim()).filter(Boolean).map((x) => { const m = /^(\d{4}-\d\d-\d\d)\s*(.*)$/.exec(x); if (!m) throw new Co.Fail(`"${x}" needs a date first, such as 2027-01-01 New Year.`, 422); return { on: m[1], name: m[2] }; }), read = () => ({ workdays: ticks.filter((x) => x.checked).map((x) => +x.value), holidays: lines(off), worked: lines(on) });
    const attemptIt = Co.later(async () => { try { err.textContent = ""; effect.textContent = (await api("/schedule/what-if", { json: { project_id: st.project, calendar: read() } })).diff.sentence; } catch (e) { effect.textContent = ""; err.textContent = e.message; } }, 350);
    box.replaceChildren(h("form", { method: "dialog", oninput: attemptIt, onsubmit: async (e) => { e.preventDefault(); try { await api("/schedule/calendar", { method: "PUT", json: read() }); box.close(); Co.said("Working days saved", { text: "Undo", run: async () => { await api("/schedule/calendar", { method: "PUT", json: cal }); await Co.refresh(); } }); await Co.refresh(); } catch (x) { err.textContent = x.message; } } }, h("h2", {}, "Working days"), h("p", { class: "mute" }, "For the whole company. Lags and lengths count only these days."), h("div", { class: "pl-week" }, ticks.map((x, i) => h("label", {}, x, WEEK[i]))),
      h("div", { class: "field" }, h("label", { for: "plOff" }, "Days off"), h("small", { class: "mute" }, "One on each line: the date, then its name"), off), h("div", { class: "field" }, h("label", { for: "plOn" }, "Worked although it is a day off"), on), effect, err, h("div", { class: "box__do" }, btn("Cancel", () => box.close()), h("button", { type: "submit", class: "btn btn--main" }, "Save")))); box.showModal();
  }
  const keepPlan = () => Co.form({ title: "Keep this plan to compare with", ok: "Keep a copy", fields: [{ name: "name", label: "Name", value: "Plan of " + full(st.page.today), required: true, max: 80 }], submit: async (x) => { const b = await api("/schedule/baselines", { json: { project_id: st.project, name: x.name } }); Co.setQuery({ compare: b.id }); Co.said("Kept. The Gantt shows it under each bar."); } });

  Co.page("plan", { title: "Plan", icon: "plan", async render(el, r) {
    const project = r.q.get("project") || "", baseline = r.q.get("compare") || ""; if (project !== st.project) { putBack(); Object.assign(st, { project, sel: "", net: null, day: 0, left: 0, top: 0 }); } st.view = VIEWS.some(([k]) => k === r.q.get("view")) ? r.q.get("view") : st.view || "network";
    if (r.q.get("task")) st.sel = r.q.get("task");
    const page = st.page = await api("/schedule" + qs({ project_id: project, baseline })); if (st.tried && !st.prop) { for (const id of st.edits.keys()) if (!one(id, page)) st.edits.delete(id); }
    ui.shown?.end(); ui = { font: getComputedStyle(doc.documentElement).getPropertyValue("--sans").trim() || "sans-serif" };
    const pick = h("select", { class: "input pl-project", "aria-label": "Project", "data-k": "plan-project", onchange: (e) => { if (e.target.value === "+") { e.target.value = project; return projectForm(); } return Co.go("plan" + qs({ project: e.target.value, view: st.view })); } }, h("option", { value: "" }, "All work"), page.projects.map((p) => h("option", { value: p.id, selected: p.id === project }, p.title)), h("option", { value: "+" }, "New project"));
    const views = h("div", { class: "pl-views", role: "radiogroup", "aria-label": "How to show the plan" }, VIEWS.map(([k, t], i) => h("button", { type: "button", role: "radio", "aria-checked": String(k === st.view), "data-v": k, "data-k": "view-" + k, title: `${t} (${i + 1})`, onclick: () => show(k) }, t)));
    const compare = page.baselines.length > 0 && h("select", { class: "input", "aria-label": "Compare with", "data-k": "plan-compare", onchange: (e) => Co.setFilter({ compare: e.target.value }) }, h("option", { value: "" }, "Compare with nothing"), page.baselines.map((b) => h("option", { value: b.id, selected: String(b.id) === baseline }, b.name)));
    const more = h("button", { type: "button", class: "btn", "aria-haspopup": "menu", "data-k": "plan-more", onclick: (e) => menu(e.currentTarget, [{ text: "Bring in a file", run: bring }, { text: "Save as Excel", run: () => save("xlsx") }, { text: "Save as CSV", run: () => save("csv") }, { text: "Save for Microsoft Project", run: () => save("xml") }, "-", { text: "Keep a copy to compare with", run: keepPlan }, page.baseline && { text: `Delete "${page.baseline.name}"`, bad: true, run: () => Co.act(async () => { await api("/schedule/baselines/" + page.baseline.id, { method: "DELETE" }); Co.setQuery({ compare: "" }); Co.said("Deleted"); await Co.refresh(); }) }, "-", { text: "Working days", run: calendarForm }].filter(Boolean)) }, "More");
    el.append(h("header", { class: "pl-top" }, h("h1", {}, "Plan"), pick, views, h("span", { class: "pl-top__gap" }), compare, more, btn("Add task", addForm, { class: "btn--main" })));
    if (page.proposals.length) el.append(h("ul", { class: "pl-asks", "aria-label": "Proposals" }, page.proposals.slice(0, 3).map((p) => h("li", {}, h("span", {}, h("b", {}, p.kind === "file" ? `${p.title} is ready to add` : `${Co.who(p.made_by)} asks to ${asksTo(p)}`), p.kind === "file" ? ` ${Co.some(p.new, "new task")}, ${p.changed} changed.` : ` In its words: "${p.title}"`), btn("See what it does", () => look(p.id), { class: "btn--small" })))));
    if (page.problems.length) el.append(h("p", { class: "pl-problem" }, page.problems[0], page.problems.length > 1 && ` And ${page.problems.length - 1} more like this.`));
    if (!page.tasks.length && !st.tried) { el.append(Co.empty(project ? "Nothing in this plan yet" : "No plan yet", "Say what has to be done, how many days each takes and what waits for what. The dates work themselves out.", btn("Add the first task", addForm, { class: "btn--main" }), btn("Bring in an Excel or Project file", bring), page.not_planned > 0 && Co.link(`${Co.some(page.not_planned, "task")} without a plan`, "#/tasks", "btn"))); return; }
    ui.sum = h("div", { class: "pl-sum" }); ui.view = h("div", { class: "pl-view" }); ui.side = h("aside", { class: "pl-side", "aria-label": "The chosen task", hidden: true }); ui.bar = h("div", { class: "pl-try glass", hidden: true }); ui.live = h("p", { class: "sr", role: "status" });
    Co.add(el, [ui.sum, h("div", { class: "pl-work" }, ui.view, ui.side, ui.bar), ui.live, !project && page.not_planned > 0 && h("p", { class: "pl-foot mute" }, `${Co.some(page.not_planned, "task")} without days, a project or a link ${page.not_planned === 1 ? "is" : "are"} left out. `, Co.link("See the tasks", "#/tasks"))]);
    const mine = ui; requestAnimationFrame(() => { if (ui === mine) paint(); });
  }, keys(e) {
    if (!ui.view || e.target.closest?.(".pl-side,.pl-try,.pl-top") && !/^(Escape|k|K)$/.test(e.key)) return false; const s = ui.shown, k = e.key, dir = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[k];
    if (k === "Escape") { if (st.linking || st.tried || st.prop || st.refused) { putBack(); paint(); return true; } if (st.sel) { st.sheet = false; choose(""); return true; } return false; }
    if (k.toLowerCase() === "k" && (st.tried || st.prop)) { keep(); return true; }
    if (/^[123]$/.test(k) && !phone()) { show(VIEWS[k - 1][0]); return true; }
    if (dir) { const t = one(st.sel); if (st.view === "gantt" && e.shiftKey && dir[0] && t && !t.milestone) { edit(t.id, { days: Math.max(1, t.days + dir[0]) }); return true; } s.walk(...dir); return true; }
    if (k === "Enter") { if (st.linking && st.sel !== st.linking) endLink(st.sel); else if (st.view === "table") s.change(); else if (st.sel) details(st.sel, true); return true; }
    if (k.toLowerCase() === "l" && st.sel && st.view === "network") { st.linking = st.sel; paint(); return true; }
    if (k === "+" || k === "=") { s.zoom(1.25); return true; } if (k === "-") { s.zoom(.8); return true; } if (k === "0") { s.fit(); return true; }
    if (k.toLowerCase() === "n") { addForm(); return true; }
    return false;
  } });
  /* Alt with an arrow moves a bar by a day; the shared key handler leaves Alt alone. */
  doc.addEventListener("keydown", (e) => { if (!e.altKey || e.ctrlKey || e.metaKey || Co.route().page !== "plan" || st.view !== "gantt" || !/^Arrow(Left|Right)$/.test(e.key) || !st.sel || !doc.activeElement?.matches?.(".pl-g")) return; e.preventDefault(); const t = one(st.sel), by = e.key === "ArrowLeft" ? -1 : 1; if (t.outside) return; let d = num(t.start) + by; while (!works(d)) d += by; moveTo(t, isoOf(d)); });
  function show(view) { if (st.view === view) return; st.view = view; if (view !== "table") st.top = 0; Co.setQuery({ view }); const go = () => { doc.querySelectorAll(".pl-views button").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.v === view))); paint(); if (st.sel) ui.shown.reveal(st.sel); $("[data-k=plan-view]", ui.view)?.focus({ preventScroll: true }); }; if (window.Look?.go) Look.go(go); else go(); }
  let small = phone(); addEventListener("resize", () => { if (phone() !== small) { small = phone(); if (Co.route().page === "plan" && ui.view?.isConnected) paint(); } });
  if (window.Look?.key) for (const [k, t] of [["1 2 3", "Network, Gantt, Table"], ["+ - 0", "Larger, smaller, show everything"], ["L", "Link the chosen task to another"], ["Shift Left", "One day shorter in the Gantt, Right for longer"], ["Alt Left", "One day earlier in the Gantt, Right for later"], ["K", "Keep the change"], ["Esc", "Put the change back"]]) Look.key(k, t, null, "Plan");
  Co.planLayout = layout; Co.planState = st;
})();

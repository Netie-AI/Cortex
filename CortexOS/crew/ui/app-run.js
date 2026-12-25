"use strict";
/* What draws a page that was made in Netie. It goes into the page itself (apps_look.py), so there is no address in here and
   nothing is asked for. All words and figures come from the block "held" and only ever go in as text. A number is a text of
   digits from end to end: it is written with commas, sorted and added up, and never becomes a half number on the way. */
(() => {
  const P = JSON.parse(document.getElementById("held").textContent), root = document.getElementById("page");
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;

  /* ---- building ---- */
  function h(tag, props, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else if (k === "class") el.className = v;
      else if (k === "css") for (const [n, x] of Object.entries(v)) el.style.setProperty(n, x);
      else if (k === "value" || k === "checked" || k === "selected") el[k] = v;
      else el.setAttribute(k, v === true ? "" : String(v));
    }
    return put(el, kids);
  }
  function put(el, kids) { for (const k of kids.flat(Infinity)) if (k !== undefined && k !== null && k !== false && k !== "") el.append(k instanceof Node ? k : document.createTextNode(String(k))); return el; }
  function s(tag, props, ...kids) { const el = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const [k, v] of Object.entries(props || {})) if (v !== undefined && v !== null) el.setAttribute(k, String(v)); return put(el, kids); }
  const some = (n, one, many = one + "s") => `${comma(String(n))} ${n === 1 ? one : many}`;
  let ids = 0; const id = () => "i" + ++ids;

  /* ---- a number as a text of digits ---- */
  const comma = (whole) => whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  function fix(text, places) {   /* rounded half away from nothing, as apps_data.show does it */
    const m = /^(-?)(\d*)(?:\.(\d*))?$/.exec(String(text)); if (!m) return ["", "0", ""];
    const rest = (m[3] || "").padEnd(places + 1, "0"); let n = BigInt((m[2] || "0") + rest.slice(0, places)); if (rest[places] >= "5") n += 1n;
    const all = n.toString().padStart(places + 1, "0"); return [m[1] && n > 0n ? "-" : "", all.slice(0, all.length - places), places ? all.slice(-places) : ""];
  }
  const SIGN = { MYR: "RM", SGD: "S$", USD: "US$", EUR: "\u20ac", GBP: "\u00a3" };
  function write(value, places = 0, coin = "") { const [minus, a, b] = fix(value, places), c = coin ? SIGN[coin] || coin : ""; return minus + (c ? c + "\u00a0" : "") + comma(a) + (b ? "." + b : ""); }
  const MONTHS = "January February March April May June July August September October November December".split(" ");
  function show(v, c) {
    if (v === null || v === undefined || v === "") return "";
    if (c.kind === "yes") return v ? "Yes" : "No";
    if (c.kind === "num") return write(v, c.places); if (c.kind === "money") return write(v, c.places, c.coin);
    const d = /^(\d{4})-(\d\d)(?:-(\d\d))?$/.exec(v);
    return d && c.kind === "date" ? `${+d[3]} ${MONTHS[d[2] - 1].slice(0, 3)} ${d[1]}` : d && c.kind === "month" ? `${MONTHS[d[2] - 1]} ${d[1]}` : String(v);
  }
  const isNum = (c) => c.kind === "num" || c.kind === "money";
  const niceDay = (t) => { const d = /^(\d{4})-(\d\d)-(\d\d)$/.exec(t || ""); return d ? `${+d[3]} ${MONTHS[d[2] - 1]} ${d[1]}` : ""; };

  /* ---- sums: whole numbers of a billionth of a thousandth, the same rules as apps_formula.work ---- */
  const ONE = 10n ** 12n, MOST = 10n ** 24n * ONE, abs = (n) => (n < 0n ? -n : n);
  class Wait extends Error {}
  const over = (a, b) => { const minus = a < 0n !== b < 0n; a = abs(a); b = abs(b); const n = (2n * a + b) / (2n * b); return minus ? -n : n; };
  const whole = (text) => { const [m, a, b] = fix(String(text).replace(/,/g, ""), 12); const n = BigInt(a + b); return m ? -n : n; };
  const plain = (n, places) => { const t = `${n < 0n ? "-" : ""}${abs(n) / ONE}.${(abs(n) % ONE).toString().padStart(12, "0")}`, [m, a, b] = fix(t, places); return m + a + (b ? "." + b : ""); };
  const fits = (n) => { if (abs(n) > MOST) throw new Wait("This number is too large."); return n; };
  function to(n, places, how) { const step = ONE / 10n ** BigInt(places); if (how === "round") return over(n, step) * step; let low = n / step; if (n < 0n && n % step !== 0n) low -= 1n; return (how === "rounddown" || n % step === 0n ? low : low + 1n) * step; }
  function work(t, get) {
    const k = t[0];
    if (k === "n") return whole(t[1]); if (k === "t" || k === "y") return t[1];
    if (k === "v" || k === "f") { const got = get(t[1], k === "f" ? t[2] : "", t[t.length - 1]); if (got === null || got === undefined) throw new Wait("Fill in the rest."); return got; }
    if (k === "neg") return -work(t[1], get);
    if (k === "c") return call(t[1], t[2], get);
    let a = work(t[1], get), b = work(t[2], get);
    if (k === "+") return fits(a + b); if (k === "-") return fits(a - b); if (k === "*") return fits(over(a * b, ONE));
    if (k === "/") { if (b === 0n) throw new Wait("This cannot be divided by 0."); return fits(over(a * ONE, b)); }
    if (typeof a === "string" && typeof b === "string") { a = a.toLowerCase(); b = b.toLowerCase(); }
    return { "=": a === b, "<>": a !== b, "<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b }[k];
  }
  function call(name, parts, get) {
    if (name === "if") return work(parts[work(parts[0], get) ? 1 : 2], get);
    if (name === "and" || name === "or") { const got = parts.map((p) => work(p, get)); return name === "and" ? got.every(Boolean) : got.some(Boolean); }
    if (name === "not") return !work(parts[0], get);
    if (name.startsWith("round")) { const n = parts.length > 1 ? work(parts[1], get) : 0n; if (n % ONE || n < 0n || n / ONE > 9n) throw new Wait("A number is rounded to 0 to 9 places."); return to(work(parts[0], get), Number(n / ONE), name); }
    const all = parts.flatMap((p) => work(p, get)); if (!all.length) throw new Wait("There is nothing filled in yet.");
    if (name === "sum") return fits(all.reduce((a, b) => a + b, 0n));
    return name === "average" ? over(all.reduce((a, b) => a + b, 0n), BigInt(all.length)) : all.reduce((a, b) => (name === "min" ? a < b : a > b) ? a : b);
  }

  /* ---- small pictures ---- */
  const icon = (d) => s("svg", { viewBox: "0 0 24 24", class: "ico", "aria-hidden": "true" }, s("path", { d }));
  const ICONS = { phone: "M6.5 4h3l1.500 4-2 1.500a11 11 0 0 0 5.500 5.500l1.500-2 4 1.500v3a1.500 1.500 0 0 1-1.500 1.500A15 15 0 0 1 5 5.500 1.500 1.500 0 0 1 6.500 4z", mail: "M4 6h16v12H4zM4 7l8 6 8-6", place: "M12 20.500s6.500-5.800 6.500-10.500a6.500 6.500 0 1 0-13 0c0 4.700 6.500 10.500 6.500 10.500zM12 12.300a2.300 2.300 0 1 0 0-4.600 2.300 2.300 0 0 0 0 4.600", hours: "M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16M12 7.500V12l3 2", note: "M5 5h14v10l-4 4H5zM15 19v-4h4", find: "M10.500 4.500a6 6 0 1 0 0 12 6 6 0 0 0 0-12M15 15l4.500 4.500", close: "M6.500 6.500l11 11M17.500 6.500l-11 11", next: "M9.500 5.500L16 12l-6.500 6.500", prev: "M14.500 5.500L8 12l6.500 6.500", plus: "M12 5.500v13M5.500 12h13", print: "M7 9V4h10v5M7 17H4.500V9.500h15V17H17M7 14h10v6H7z", copy: "M8.500 8.500V5h10v10H15M5.500 8.500h9.500v10H5.500z", down: "M6 9.500l6 6 6-6" };

  let saidAt = 0;
  function said(text) { let el = document.querySelector(".said"); if (!el) document.body.append(el = h("p", { class: "said", role: "status" })); el.textContent = text; el.classList.add("is-on"); clearTimeout(saidAt); saidAt = setTimeout(() => el.classList.remove("is-on"), 2600); }
  function copy(text) {   /* the page has no right to the clipboard, so it does it the old way: with what is selected */
    const box = h("textarea", { class: "off", readonly: true, "aria-hidden": "true" }); box.value = text; document.body.append(box); box.select(); let ok = false; try { ok = document.execCommand("copy"); } catch { /* said below */ } box.remove(); said(ok ? "Copied" : "This browser did not let it copy. Select the words and copy them.");
  }

  /* ================= the parts ================= */
  const DRAW = {};

  DRAW.text = (b) => [b.paras.length > 0 && h("div", { class: "prose" + (b.paras.length === 1 && b.paras[0].length < 220 ? " prose--short" : "") }, b.paras.map((p) => h("p", {}, p))), b.points.length > 0 && h("ul", { class: "points" }, b.points.map((p) => h("li", {}, p)))];

  /* -- key figures -- */
  function spark(trail) {
    const v = trail.map(Number), lo = Math.min(...v), hi = Math.max(...v), y = (n) => 30 - (hi === lo ? 13 : ((n - lo) / (hi - lo)) * 26), x = (i) => 2 + (i * 116) / (v.length - 1), line = v.map((n, i) => `${i ? "L" : "M"}${x(i).toFixed(1)} ${y(n).toFixed(1)}`).join("");
    return s("svg", { class: "spark", viewBox: "0 0 124 34", "aria-hidden": "true" }, s("path", { class: "spark__a", d: `${line}L${x(v.length - 1)} 34L2 34z` }), s("path", { class: "spark__l", d: line }), s("circle", { cx: x(v.length - 1), cy: y(v[v.length - 1]), r: 3 }));
  }
  DRAW.figures = (b) => h("dl", { class: "figs", "data-n": b.items.length, "data-long": b.items.some((i) => show(i.value, i).length > 11) }, b.items.map((i) => { const text = show(i.value, i) || "Not known"; return h("div", { class: "fig" }, h("dt", {}, i.label), h("dd", {}, h("b", {}, i.kind === "money" && i.value !== null && i.value !== undefined ? [text.slice(0, text.indexOf("\u00a0")).replace("-", ""), " "].map((x, n) => n ? "" : h("small", {}, (text[0] === "-" ? "-" : "") + x + "\u00a0")).concat(text.slice(text.indexOf("\u00a0") + 1)) : text), (i.when || i.note) && h("span", {}, [i.when, i.note].filter(Boolean).join(", "))), i.trail && spark(i.trail)); }));

  /* -- chart -- */
  function ticks(top, low) {
    const span = top - low || 1, raw = span / 4, p = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 2.5, 5, 10].map((m) => m * p).find((x) => x >= raw), out = [];
    for (let v = Math.floor(low / step) * step; v < top + step * .999; v += step) out.push(+v.toPrecision(12)); return out;
  }
  const short = (n) => { const a = Math.abs(n), [d, w] = a >= 1e6 ? [1e6, "m"] : a >= 1e4 ? [1e3, "k"] : [1, ""]; return comma2(+(n / d).toPrecision(4)) + w; };
  const comma2 = (n) => { const [a, b] = String(Math.abs(n)).split("."); return (n < 0 ? "-" : "") + comma(a) + (b ? "." + b : ""); };
  DRAW.chart = (b) => {
    const c = { kind: b.kind_, coin: b.coin, places: b.places }, brief = { ...c, places: b.points.some((p) => Math.abs(Number(p.value)) >= 1000) ? 0 : b.places }, pts = b.points.map((p) => ({ ...p, n: p.value === null ? null : Number(p.value) })), full = pts.filter((p) => p.n !== null);
    if (!full.length) return h("p", { class: "none" }, "There is nothing to draw yet.");
    const top = Math.max(0, ...full.map((p) => p.n)), low = Math.min(0, ...full.map((p) => p.n)), foot = h("p", { class: "foot" }, [b.open && `${pts[pts.length - 1].name} is not over: up to ${b.open}.`, b.left > 0 && `${some(b.left, "more")} not shown here.`.replace("mores", "more")].filter(Boolean).join(" "));
    const table = h("table", { class: "sr" }, h("caption", {}, b.title || b.what), h("tbody", {}, pts.map((p) => h("tr", {}, h("th", { scope: "row" }, p.name), h("td", {}, show(p.value, c) || "Nothing")))));
    if (b.shape === "bar") {
      const best = full.reduce((a, p) => p.n > a.n ? p : a, full[0]), wide = Math.max(top, -low) || 1;
      return [h("ol", { class: "bars" + (low < 0 ? " bars--both" : "") }, pts.map((p) => h("li", { class: p === best ? "is-top" : null }, h("span", { class: "bars__n" }, p.name), h("span", { class: "bars__t" }, h("i", { css: { "--w": `${Math.max(p.n ? .6 : 0, (Math.abs(p.n || 0) / wide) * 100)}%` }, class: p.n < 0 ? "is-less" : null })), h("b", {}, show(p.value, c))))), foot.textContent && foot];
    }
    const box = h("div", { class: "plot" }), tip = h("div", { class: "tip", hidden: true }); let W = 0, left = 4;
    function draw() {
      const w = Math.max(280, box.clientWidth || 640); if (w === W) return; W = w;
      const H = w < 520 ? 230 : 300, all = full.every((p) => show(p.value, brief).length * 7.4 + 8 < (w - 12) / pts.length), L = all ? 4 : 40, R = 8, T = 30, B = 30, ts = ticks(top, low), hi = Math.max(top, ts[ts.length - 1]), lo = Math.min(low, ts[0]), y = (n) => T + ((hi - n) / (hi - lo)) * (H - T - B), step = (w - L - R) / pts.length, x = (i) => L + step * (i + .5), one = b.shape === "line";
      left = L; const last = full[full.length - 1], best = full.reduce((a, p) => p.n > a.n ? p : a, full[0]), told = new Set(all ? full : [best, last]), wide = Math.min(56, step * .66), skip = Math.ceil(pts.length / Math.max(2, Math.floor(w / 46)));
      const svg = s("svg", { viewBox: `0 0 ${w} ${H}`, width: w, height: H, "aria-hidden": "true" }, ts.map((t) => s("line", { class: t === 0 ? "ax ax--0" : "ax", x1: all ? 0 : L, x2: w - R, y1: y(t), y2: y(t) })), all ? null : ts.map((t) => s("text", { class: "tick", "data-own": "", x: L - 8, y: y(t) + 4, "text-anchor": "end" }, short(t))));
      if (one) {
        const run = []; let line = "", area = ""; pts.forEach((p, i) => { if (p.n === null) { run.length = 0; return; } line += `${run.length ? "L" : "M"}${x(i).toFixed(1)} ${y(p.n).toFixed(1)}`; run.push(i); }); const a = pts.findIndex((p) => p.n !== null), z = pts.length - 1 - [...pts].reverse().findIndex((p) => p.n !== null); if (!pts.slice(a, z + 1).some((p) => p.n === null)) area = `${line}L${x(z)} ${y(0)}L${x(a)} ${y(0)}z`;
        put(svg, [area && s("path", { class: "area", d: area }), s("path", { class: "curve", d: line }), full.map((p) => s("circle", { class: "dot" + (p === last ? " is-last" : ""), cx: x(pts.indexOf(p)), cy: y(p.n), r: p === last ? 5 : 3 }))]);
      } else pts.forEach((p, i) => { if (p.n === null) return; const a = y(Math.max(0, p.n)), z = y(Math.min(0, p.n)), r = Math.min(4, wide / 2, Math.max(0, z - a)); put(svg, [s("path", { class: "col" + (p === best ? " is-top" : "") + (b.open && i === pts.length - 1 ? " is-open" : ""), d: p.n >= 0 ? `M${x(i) - wide / 2} ${z}V${a + r}q0 ${-r} ${r} ${-r}h${wide - 2 * r}q${r} 0 ${r} ${r}V${z}z` : `M${x(i) - wide / 2} ${a}V${z}h${wide}V${a}z` })]); });
      const say = (p) => { const t = show(p.value, brief); return t.length * 7.4 < step * 1.1 ? t : null; };
      full.forEach((p) => { if (!told.has(p)) return; const i = pts.indexOf(p), t = say(p) || (p === best || p === last ? show(p.value, brief) : ""); if (!t) return; const half = t.length * 3.9, at = Math.min(w - R - half, Math.max(L + half, x(i))); if (p === last && best !== last && !say(p) && Math.abs(x(i) - x(pts.indexOf(best))) < half * 2 + 8) return; put(svg, [s("text", { class: "val" + (p === best ? " is-top" : ""), x: at, y: y(p.n) - (one ? 12 : p.n < 0 ? -18 : 8), "text-anchor": "middle" }, t)]); });
      pts.forEach((p, i) => { if ((pts.length - 1 - i) % skip) return; put(svg, [s("text", { class: "name", x: Math.min(w - R - 12, Math.max(L + 12, x(i))), y: H - 9, "text-anchor": "middle" }, cut(p.short || p.name, step * skip))]); });
      box.replaceChildren(svg, tip);
    }
    const cut = (t, w) => { const n = Math.floor(w / 6.8); return t.length <= n ? t : t.slice(0, Math.max(2, n - 1)) + "\u2026"; };
    const over_ = (e) => { const r = box.getBoundingClientRect(), i = Math.min(pts.length - 1, Math.max(0, Math.floor(((e.clientX - r.left - left) / (r.width - left - 8)) * pts.length))), p = pts[i]; tip.hidden = false; tip.replaceChildren(h("span", {}, p.name), h("b", {}, show(p.value, c) || "Nothing")); const at = left + ((r.width - left - 8) / pts.length) * (i + .5), half = tip.offsetWidth / 2; tip.style.left = `${Math.min(r.width - half, Math.max(half, at))}px`; };
    box.addEventListener("pointermove", over_); box.addEventListener("pointerdown", over_); box.addEventListener("pointerleave", () => { tip.hidden = true; });
    new ResizeObserver(draw).observe(box); addEventListener("beforeprint", () => { W = 0; draw(); }); setTimeout(draw);
    return [box, table, foot.textContent && foot];
  };

  /* -- list -- */
  DRAW.list = (b) => {
    const cols = b.columns, marks = new Set(b.marks || []), lead = Math.max(0, cols.findIndex((c) => c.kind === "text")), key = cols.findIndex((c) => isNum(c)), text = b.rows.map((r) => r.map((v, i) => show(v, cols[i])));
    const low = text.map((r) => r.join("\u0001").toLowerCase()), values = (f) => b.filters[f] >= 0 ? text.map((r) => r[b.filters[f]]) : b.hidden[b.filter_names[f]], picks = b.filter_names.map(() => ""), pools = b.filter_names.map((_, f) => values(f));
    let sort = null, now = b.rows.map((_, i) => i), shown = 0, q = "", onlyMarked = false;
    const body = h("tbody"), count = h("p", { class: "count", role: "status" }), end = h("div", { class: "end" }), heads = cols.map((c, i) => h("th", { class: isNum(c) ? "n" : null, scope: "col", "aria-sort": "none" }, h("button", { type: "button", onclick: () => { sort = sort?.i === i ? (sort.down ? null : { i, down: true }) : { i, down: false }; draw(); } }, c.name, icon(ICONS.down))));
    function row(n) {
      const marked = marks.has(n);
      return h("tr", { class: marked ? "is-marked" : null }, cols.map((c, i) => { const v = text[n][i], yes = c.kind === "yes"; return h("td", { class: [isNum(c) && "n", (c.kind === "date" || c.kind === "month") && "d", i === lead && "lead", i === key && "key", !v && "is-empty", c.kind === "long" && "long"].filter(Boolean).join(" ") || null, "data-c": c.name }, yes ? h("span", { class: "yn", "data-y": v === "Yes" ? "1" : "0" }, v) : h("span", {}, v), marked && i === lead && h("i", { class: "badge" }, b.word)); }));
    }
    const more = (n = 100) => { const next = now.slice(shown, shown + n); body.append(...next.map(row)); shown += next.length; end.hidden = shown >= now.length; tell(); };
    const tell = () => { count.textContent = now.length === b.rows.length ? some(b.rows.length, "row") : `${comma(String(now.length))} of ${some(b.rows.length, "row")}`; };
    const cmp = (a, z) => { const c = cols[sort.i], x = b.rows[a][sort.i], y = b.rows[z][sort.i], none = (v) => v === null || v === ""; if (none(x) || none(y)) return none(x) - none(y); const d = isNum(c) ? Number(x) - Number(y) : c.kind === "yes" ? Number(y) - Number(x) : String(x).localeCompare(String(y), undefined, { numeric: true }); return sort.down ? -d : d; };
    function draw() {
      const ws = q.toLowerCase().split(/\s+/).filter(Boolean); now = b.rows.map((_, i) => i).filter((i) => ws.every((w) => low[i].includes(w)) && picks.every((p, f) => !p || pools[f][i] === p) && (!onlyMarked || marks.has(i))); if (sort) now.sort((a, z) => cmp(a, z) || a - z);
      heads.forEach((th, i) => th.setAttribute("aria-sort", sort?.i === i ? (sort.down ? "descending" : "ascending") : "none")); body.replaceChildren(); shown = 0; more(60); empty.hidden = now.length > 0; table.hidden = !now.length;
    }
    const empty = h("p", { class: "none", hidden: true }, b.rows.length ? "Nothing fits these words." : "Nothing here at the moment."), table = h("div", { class: "tablebox" }, h("table", { class: "table", "data-cols": cols.length }, h("thead", {}, h("tr", {}, heads)), body));
    const find = b.search && b.rows.length > 5 && h("label", { class: "find" }, icon(ICONS.find), h("span", { class: "sr" }, "Search"), h("input", { type: "search", placeholder: "Search", autocomplete: "off", oninput: (e) => { q = e.target.value; draw(); } }));
    const filters = b.filter_names.map((name, f) => { const n = new Map(); for (const v of pools[f]) if (v) n.set(v, (n.get(v) || 0) + 1); if (n.size < 2 || n.size > 200) return null; const all = [...n].sort((a, z) => a[0].localeCompare(z[0], undefined, { numeric: true }));
      if (all.length <= 5) { const g = h("div", { class: "chips", role: "group", "aria-label": name }, [["", "All", b.rows.length], ...all.map(([v, k]) => [v, cols[b.filters[f]]?.kind === "yes" ? `${name}: ${v.toLowerCase()}` : v, k])].map(([v, t, k], i) => h("button", { type: "button", "aria-pressed": String(!i), onclick: (e) => { picks[f] = v; g.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === e.currentTarget))); draw(); } }, t, h("small", {}, comma(String(k)))))); return g; }
      return h("label", { class: "pick" }, h("span", { class: "sr" }, name), h("select", { onchange: (e) => { picks[f] = e.target.value; draw(); } }, h("option", { value: "" }, `${name}: all`), all.map(([v, k]) => h("option", { value: v }, `${v} (${k})`)))); });
    const marked = marks.size > 0 && marks.size < b.rows.length && h("div", { class: "chips" }, h("button", { type: "button", "aria-pressed": "false", class: "chip--mark", onclick: (e) => { onlyMarked = !onlyMarked; e.currentTarget.setAttribute("aria-pressed", String(onlyMarked)); draw(); } }, b.word, h("small", {}, comma(String(marks.size)))));
    const tools = [find, marked, ...filters].filter(Boolean); draw();
    new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting) && shown < now.length) more(); }, { rootMargin: "600px" }).observe(end); addEventListener("beforeprint", () => { if (shown < now.length) more(now.length); });
    return [(tools.length > 0 || b.rows.length > 5) && h("div", { class: "tools" }, tools, count), table, empty, end, b.count > b.rows.length && h("p", { class: "foot" }, `The first ${comma(String(b.rows.length))} of ${comma(String(b.count))}.`)];
  };

  /* -- calculator -- */
  function combo(i, on, label) {   /* one row of a long list, found by typing */
    const listId = id(), list = h("ul", { class: "combo__l", role: "listbox", id: listId, hidden: true }), input = h("input", { type: "text", role: "combobox", "aria-expanded": "false", "aria-controls": listId, "aria-label": label, placeholder: "Type to find", autocomplete: "off", spellcheck: "false" }); let at = -1, hits = [], picked = null;
    const price = (r) => { const m = i.columns.findIndex((c) => c.kind === "money" || c.kind === "num"); return m < 0 ? "" : show(r[m + 1], i.columns[m]); };
    const close = () => { list.hidden = true; input.setAttribute("aria-expanded", "false"); input.removeAttribute("aria-activedescendant"); at = -1; };
    const take = (r) => { picked = r; input.value = r ? r[0] : ""; close(); on(r); };
    const move = (n) => { at = Math.max(0, Math.min(hits.length - 1, n)); [...list.children].forEach((li, k) => { li.setAttribute("aria-selected", String(k === at)); if (k === at) { input.setAttribute("aria-activedescendant", li.id); li.scrollIntoView({ block: "nearest" }); } }); };
    function open() { const q = (picked && input.value === picked[0] ? "" : input.value).toLowerCase().split(/\s+/).filter(Boolean); hits = i.rows.filter((r) => q.every((w) => r[0].toLowerCase().includes(w))).slice(0, 40); list.replaceChildren(...(hits.length ? hits.map((r) => h("li", { role: "option", id: id(), "aria-selected": "false", onpointerdown: (e) => { e.preventDefault(); take(r); } }, h("span", {}, r[0]), h("small", {}, price(r)))) : [h("li", { class: "is-none" }, "Nothing with these words")])); list.hidden = false; input.setAttribute("aria-expanded", "true"); at = -1; if (q.length && hits.length) move(0); }
    input.addEventListener("focus", () => { input.select(); open(); }); input.addEventListener("input", () => { if (!input.value) { picked = null; on(null); } open(); }); input.addEventListener("blur", () => { close(); input.value = picked ? picked[0] : ""; });
    input.addEventListener("keydown", (e) => { if (e.key === "ArrowDown") { e.preventDefault(); list.hidden ? open() : move(at + 1); } else if (e.key === "ArrowUp") { e.preventDefault(); move(at - 1); } else if (e.key === "Enter" && !list.hidden && hits[at]) { e.preventDefault(); take(hits[at]); } else if (e.key === "Escape") close(); });
    return h("div", { class: "combo" }, input, list);
  }
  DRAW.calc = (b) => {
    const each = b.inputs.filter((i) => i.each), all = b.inputs.filter((i) => !i.each), fresh = (xs) => Object.fromEntries(xs.map((i) => [i.key, i.kind === "yes" ? i.start === true : i.kind === "choice" ? 0 : i.kind === "row" ? null : i.start ?? ""])), top = fresh(all), lines = [fresh(each)];
    const kinds = new Map([...b.inputs, ...b.results].map((i) => [i.key, i])), perLine = b.results.filter((r) => r.each), total = b.results.filter((r) => !r.each), main = total[total.length - 1] || perLine[perLine.length - 1];
    /* what a name stands for: a field, a part of a picked row, or an earlier sum */
    function value(key, column, many, line) {
      const i = kinds.get(key); if (many) return lines.flatMap((l) => { try { const v = value(key, column, false, l); return v === null ? [] : [v]; } catch (e) { if (e instanceof Wait) return []; throw e; } });
      if (i.tree) return work(i.tree, (k, c, m) => value(k, c, m, line));
      const v = (i.each ? line : top)[key];
      if (i.kind === "yes") return v; if (i.kind === "choice") return whole(i.options[v].is);
      if (i.kind === "row") { if (!v) return null; const at = i.columns.findIndex((c) => c.name === column), c = i.columns[at], got = v[at + 1]; return got === null || got === undefined || got === "" ? (c.kind === "yes" ? false : null) : isNum(c) ? whole(got) : got; }
      const t = String(v).trim().replace(/,/g, ""); return /^-?(\d+\.?\d*|\.\d+)$/.test(t) && t.length < 25 ? whole(t.replace(/^(-?)\./, "$10.")) : null;
    }
    const answer = (r, line) => { try { const v = value(r.key, "", false, line); return { v, text: r.kind === "text" ? v : r.trim ? tidy(plain(v, r.places)) + (r.unit ? "\u00a0" + r.unit : "") : write(plain(v, r.places), r.places, r.coin) + (r.unit ? "\u00a0" + r.unit : "") }; } catch (e) { if (e instanceof Wait) return { why: e.message, text: "" }; throw e; } };
    const tidy = (t) => { const p = t.includes(".") ? t.replace(/0+$/, "").split(".")[1].length : 0; return write(t, p); };
    const outs = []; const tell = () => outs.forEach((f) => f());
    function field(i, where, short_) {
      const fid = id(), set = (v) => { where[i.key] = v; tell(); }; let el;
      if (i.kind === "yes") { const box = h("input", { type: "checkbox", id: fid, checked: where[i.key], onchange: (e) => set(e.target.checked) }); return h("div", { class: "f f--yes" }, h("label", { for: fid }, box, h("i", { "aria-hidden": "true" }), h("span", {}, i.label)), i.note && h("small", {}, i.note)); }
      if (i.kind === "choice" && i.options.length <= 4 && !short_ && i.options.every((o) => o.label.length < 18)) { const g = h("div", { class: "seg", role: "radiogroup", "aria-label": i.label }, i.options.map((o, n) => h("label", {}, h("input", { type: "radio", name: fid, checked: n === where[i.key], onchange: () => set(n) }), h("span", {}, o.label)))); return h("div", { class: "f" }, h("span", { class: "f__l" }, i.label), g, i.note && h("small", {}, i.note)); }
      if (i.kind === "choice") el = h("select", { id: fid, onchange: (e) => set(Number(e.target.value)) }, i.options.map((o, n) => h("option", { value: n, selected: n === where[i.key] }, o.label)));
      else if (i.kind === "row" && i.rows.length <= 12) el = h("select", { id: fid, onchange: (e) => set(i.rows[Number(e.target.value)] || null) }, h("option", { value: "-1" }, "Choose"), i.rows.map((r, n) => h("option", { value: n, selected: r === where[i.key] }, r[0])));
      else if (i.kind === "row") { el = combo(i, set, i.label); if (where[i.key]) el.firstChild.value = where[i.key][0]; }
      else {
        const num = h("input", { type: "text", id: fid, inputmode: "decimal", autocomplete: "off", value: where[i.key], placeholder: "0", oninput: (e) => { where[i.key] = e.target.value; check(); tell(); } }), bad = h("small", { class: "f__bad", role: "alert" });
        const check = () => { const t = num.value.trim().replace(/,/g, ""), ok = !t || /^-?(\d+\.?\d*|\.\d+)$/.test(t), n = Number(t); bad.textContent = !ok ? "Write a number, such as 12.50" : t && i.least !== undefined && n < Number(i.least) ? `At least ${write(i.least, 0)}` : t && i.most !== undefined && n > Number(i.most) ? `At most ${write(i.most, 0)}` : ""; num.setAttribute("aria-invalid", String(!!bad.textContent)); };
        const by = (d) => { const step = whole(i.step || "1"), t = num.value.trim().replace(/,/g, ""); let n = (/^-?\d+(\.\d+)?$/.test(t) ? whole(t) : 0n) + step * BigInt(d); const lo = i.least !== undefined ? whole(i.least) : 0n; if (n < lo) n = lo; if (i.most !== undefined && n > whole(i.most)) n = whole(i.most); const p = (String(i.step || "").split(".")[1] || "").length, q = (t.split(".")[1] || "").length; num.value = where[i.key] = plain(n, Math.min(12, Math.max(p, q))); check(); tell(); };
        el = h("div", { class: "num" }, h("button", { type: "button", tabindex: "-1", "aria-label": `Less: ${i.label}`, onclick: () => by(-1) }, "\u2212"), num, i.unit && h("span", {}, i.unit), h("button", { type: "button", tabindex: "-1", "aria-label": `More: ${i.label}`, onclick: () => by(1) }, "+")); num.addEventListener("keydown", (e) => { if (e.key === "ArrowUp" || e.key === "ArrowDown") { e.preventDefault(); by(e.key === "ArrowUp" ? 1 : -1); } });
        return h("div", { class: "f f--num" }, h("label", { for: fid, class: "f__l" }, i.label), el, bad, i.note && h("small", {}, i.note));
      }
      return h("div", { class: "f" }, h("label", { for: el.id ? fid : null, class: "f__l" }, i.label), el, i.note && h("small", {}, i.note));
    }
    const box = h("div", { class: "lines" });
    function drawLines() {
      outs.length = kept; box.replaceChildren(...lines.map((l, n) => { const res = perLine.map((r) => { const out = h("b"); outs.push(() => { const a = answer(r, l); out.textContent = a.text || "\u2013"; }); return h("div", { class: "line__r" }, h("span", {}, r.label), out); }); return h("div", { class: "line" }, h("div", { class: "line__f" }, each.map((i) => field(i, l, true))), res, b.lines && h("button", { type: "button", class: "icon", "aria-label": `Take line ${n + 1} out`, disabled: lines.length === 1 || null, onclick: () => { lines.splice(n, 1); drawLines(); } }, icon(ICONS.close))); }));
      if (b.lines) box.append(h("button", { type: "button", class: "add", onclick: () => { lines.push(fresh(each)); drawLines(); box.querySelectorAll(".line")[lines.length - 1].querySelector("input, select")?.focus(); } }, icon(ICONS.plus), "Add a line")); tell();
    }
    const big = h("output", { class: "big" }), why = h("p", { class: "why" }), rest = h("dl", { class: "rest" }); if (main) outs.push(() => { const a = answer(main, lines[0]); big.textContent = a.text || ""; big.classList.toggle("is-long", (a.text || "").length > 13); why.textContent = a.text ? "" : /filled in|Fill in/.test(a.why) ? "Fill in the form, and the answer stands here." : a.why; why.classList.toggle("is-big", !a.text); });
    total.filter((r) => r !== main).forEach((r) => { const dd = h("dd"); rest.append(h("div", {}, h("dt", {}, r.label), dd)); outs.push(() => { dd.textContent = answer(r, lines[0]).text || "\u2013"; }); }); const kept = outs.length;
    const words = () => { const inWords = (i, w) => i.kind === "yes" ? (w[i.key] ? "yes" : "no") : i.kind === "choice" ? i.options[w[i.key]].label : i.kind === "row" ? w[i.key]?.[0] || "" : `${w[i.key]}${i.unit ? " " + i.unit : ""}`; const out = [P.title]; if (each.length) lines.forEach((l) => out.push([...each.map((i) => inWords(i, l)), ...perLine.map((r) => answer(r, l).text)].filter(Boolean).join(", "))); all.forEach((i) => out.push(`${i.label}: ${inWords(i, top)}`)); total.forEach((r) => out.push(`${r.label}: ${answer(r, lines[0]).text}`)); return out.join("\n").replace(/\u00a0/g, " "); };
    const el = h("div", { class: "calc" + (b.lines ? " calc--lines" : "") }, h("div", { class: "calc__in" }, each.length > 0 && box, all.length > 0 && h("div", { class: "calc__all" }, all.map((i) => field(i, top)))),
      h("div", { class: "calc__out", "data-own": "", "aria-live": "polite" }, h("p", { class: "calc__l" }, main.label), big, why, rest.childElementCount > 0 && rest, h("div", { class: "calc__do" }, h("button", { type: "button", onclick: () => copy(words()) }, icon(ICONS.copy), "Copy"), h("button", { type: "button", onclick: () => print() }, icon(ICONS.print), "Print"))));
    drawLines(); return el;
  };

  /* -- pictures -- */
  DRAW.gallery = (b) => {
    const src = (p) => P.pictures?.[p.file] || "", box = h("dialog", { class: "view", "aria-label": "Picture" }); let at = 0;
    const turn = (d) => { at = (at + d + b.pictures.length) % b.pictures.length; const p = b.pictures[at]; box.querySelector("img").src = src(p); box.querySelector("img").alt = p.words || ""; box.querySelector("p").textContent = [p.words, `${at + 1} of ${b.pictures.length}`].filter(Boolean).join(" \u00b7 "); };
    box.append(h("img", { alt: "" }), h("p", {}), h("div", { class: "view__do" }, h("button", { type: "button", "aria-label": "The one before", onclick: () => turn(-1) }, icon(ICONS.prev)), h("button", { type: "button", "aria-label": "The next one", onclick: () => turn(1) }, icon(ICONS.next)), h("button", { type: "button", "aria-label": "Close", onclick: () => box.close() }, icon(ICONS.close))));
    box.addEventListener("click", (e) => { if (e.target === box) box.close(); }); box.addEventListener("keydown", (e) => { if (e.key === "ArrowLeft" || e.key === "ArrowRight") turn(e.key === "ArrowLeft" ? -1 : 1); });
    const n = b.pictures.length, words = b.pictures.some((p) => p.words); return [h("ul", { class: "pics", "data-n": n < 5 ? n : n % 3 === 1 && !words ? "lead" : "many" }, b.pictures.map((p, i) => h("li", {}, h("button", { type: "button", "aria-label": p.words ? `Open: ${p.words}` : `Open picture ${i + 1}`, onclick: () => { at = i; turn(0); box.showModal(); } }, h("img", { src: src(p), alt: p.words || "", loading: "lazy" })), p.words && h("span", {}, p.words)))), box];
  };

  /* -- the warehouse, each aisle seen from the front -- */
  DRAW.warehouse = (b) => {
    const nat = (a, z) => a.localeCompare(z, undefined, { numeric: true }), by = (xs, k) => { const m = new Map(); for (const x of xs) { const v = x[k] || "\u2013"; m.has(v) ? m.get(v).push(x) : m.set(v, [x]); } return [...m].sort((a, z) => nat(a[0], z[0])); }; if (!b.spots.length) return h("p", { class: "none" }, "There are no shelves yet.");
    const told = h("p", { class: "ware__t", role: "status" }, "Press a place to see what is there."), key = { low: "Runs low", late: "Past its date", ok: "In order", empty: "Empty" }, have = [...new Set(b.spots.map((x) => x.tone))];
    const spot = (x) => { const name = [x.aisle, x.bay, x.level, x.spot].filter(Boolean).join("-"), full = x.full === null ? (x.item ? 1 : 0) : x.full; return h("button", { type: "button", class: "spot", "data-t": x.item ? x.tone : "empty", css: { "--f": `${Math.round(full * 100)}%` }, "aria-label": `${name}: ${x.item || "empty"}${x.have ? ", " + x.have : ""}`, onclick: (e) => { root.querySelectorAll(".spot.is-on").forEach((o) => o.classList.remove("is-on")); e.currentTarget.classList.add("is-on"); told.classList.add("is-on"); told.replaceChildren(h("b", {}, name), " ", x.item || "Empty", x.have ? `, ${x.have}` : ""); } }); };
    return [h("div", { class: "ware__k" }, ["low", "late", "ok", "empty"].filter((k) => have.includes(k)).map((k) => h("span", { "data-t": k }, key[k]))), told, h("div", { class: "ware" }, by(b.spots, "aisle").map(([aisle, xs]) => { const bays = by(xs, "bay"), levels = by(xs, "level").map(([l]) => l).reverse(); return h("section", {}, h("h3", {}, "Aisle " + aisle), h("div", { class: "rack", role: "group", tabindex: "0", "aria-label": "Aisle " + aisle, css: { "--b": bays.length } }, levels.map((l) => [h("span", { class: "rack__l" }, l), bays.map(([, ys]) => h("div", { class: "cell" }, ys.filter((y) => (y.level || "\u2013") === l).sort((a, z) => nat(a.spot, z.spot)).map(spot)))]), h("span", {}), bays.map(([n]) => h("span", { class: "rack__b" }, n)))); }))];
  };

  DRAW.steps = (b) => h("ol", { class: "steps" }, b.items.map((i, n) => h("li", {}, h("span", { class: "steps__n", "data-own": "", "aria-hidden": "true" }, n + 1), h("div", {}, h("h3", {}, i.title), i.text && h("p", {}, i.text)))));
  const WORD = { phone: "Phone", mail: "Email", place: "Where", hours: "Open", note: "" };
  DRAW.contact = (b) => h("dl", { class: "lines2" }, b.items.map((i) => { const dial = i.value.replace(/[^\d+]/g, ""), to = i.kind === "phone" && dial.length > 5 ? "tel:" + dial : i.kind === "mail" && /^[^\s@]+@[^\s@]+$/.test(i.value) ? "mailto:" + i.value : ""; return h("div", {}, h("dt", {}, icon(ICONS[i.kind]), i.label || WORD[i.kind]), h("dd", {}, to ? h("a", { href: to }, i.value) : i.value)); }));

  /* ================= the page ================= */
  const PAIR = { chart: ["chart", "text", "steps"], text: ["chart", "contact", "text"], steps: ["contact", "text"], contact: ["text", "steps"] }, PAIR_LIST = ["contact", "text", "steps"], small = (b) => b.kind === "list" ? b.columns.length < 4 && b.rows.length < 14 : b.kind !== "text" || b.paras.join("").length + b.points.join("").length < 700;
  function part(b) {
    const head = (b.title || b.note) && h("header", {}, b.title && h("h2", {}, b.title), b.note && h("p", {}, b.note)), old = b.day && P.day && b.day !== P.day && h("p", { class: "foot" }, `${b.of}, ${niceDay(b.day)}`);
    return h("section", { class: `part part--${b.kind}`, id: b.id, "aria-label": b.title || null }, head, DRAW[b.kind](b), old);
  }
  function page() {
    const b = P.brand || {}, name = b.name && h("span", { class: "who" }, b.logo && h("img", { src: b.logo, alt: "" }), h("span", {}, b.name)), body = [];
    for (let i = 0; i < P.parts.length; i++) { const x = P.parts[i], y = P.parts[i + 1], wide = (z) => z.kind === "chart" && z.points.length > 14; if (y && (x.kind === "list" ? PAIR_LIST : PAIR[x.kind])?.includes(y.kind) && small(x) && small(y) && !wide(x) && !wide(y)) { body.push(h("div", { class: "pair" }, part(x), part(y))); i++; } else body.push(part(x)); }
    const of = [...new Set(P.parts.flatMap((x) => (x.of || "").split(", ")).filter(Boolean))], day = P.day ? `Figures from ${niceDay(P.day)}` : "";
    root.replaceChildren(); put(root, [h("header", { class: "top" }, h("div", { class: "in" }, h("div", { class: "top__r" }, name || (b.logo ? h("span", { class: "who" }, h("img", { src: b.logo, alt: "" })) : h("span")), day && h("span", { class: "day" }, day)), h("h1", {}, P.title), P.lead && h("p", { class: "lead" }, P.lead))),
      P.made_up && h("p", { class: "madeup", role: "note" }, h("b", {}, "Made-up figures, to try. "), "Nothing on this page is real yet."), h("main", { class: "in" }, body), h("footer", { class: "in end_" }, h("span", {}, b.name || P.title), day && h("span", {}, `${day}${of.length ? ", out of " + of.slice(0, 4).join(", ") + (of.length > 4 ? " and more" : "") : ""}`))]);
    if (!calm) root.classList.add("is-in");
  }
  page();
})();

"use strict";
/* The writing surface of Docs. A doc is a list of blocks {id, k, t, d, on, rows, also}; t is a small fixed
   inline Markdown, the same rules as CortexOS/crew/docs_text.py (a test holds the two together).

   The browser does what it is good at: letters, input methods, spelling, the caret, inside one block. What it did
   is read back from the page, so nothing typed is lost whatever it did. Everything that crosses blocks
   is done here on the blocks. While an input method is composing, nothing on the page is touched.

   DocText   parse(t) runs, write(runs) t, plain(t), fromHtml(html) and fromText(text) blocks, words(a, b) what changed
   DocEdit   new DocEdit({blocks, edit, on: {change, caret, menu, open}}): el, blocks, take(blocks, clashes), undo(), ... */
const DocText = (() => {
  const SIGN = { b: "**", i: "*", s: "~~" }, KINDS = ["p", "h1", "h2", "h3", "ul", "ol", "check", "quote", "code", "table", "hr"], LISTS = ["ul", "ol", "check"];
  const id = () => { let s = ""; for (const b of crypto.getRandomValues(new Uint8Array(10))) s += (b % 36).toString(36); return s; };
  const block = (k, t = "", more = {}) => k === "table" ? { id: id(), k, rows: more.rows || [["", ""], ["", ""]] } : k === "hr" ? { id: id(), k } : LISTS.includes(k) ? { id: id(), k, t, d: more.d || 0, ...(k === "check" ? { on: !!more.on } : {}) } : { id: id(), k, t };
  const isText = (b) => !!b && b.k !== "table" && b.k !== "hr";

  /* A run is {t: words, m: marks as a string in the order b i s, or "c", to: where a link goes} */
  function joined(runs) { const out = []; for (const r of runs) { if (!r.t) continue; const l = out.at(-1); if (l && l.m === r.m && l.to === r.to) out[out.length - 1] = { ...l, t: l.t + r.t }; else out.push(r); } return out; }
  const order = (set) => ["b", "i", "s"].filter((m) => set.includes(m)).join("");
  function parse(text) {
    const parts = [], n = text.length, to = /\]\(([^()\s]+)\)/y; let i = 0;
    while (i < n) {
      const c = text[i];
      if (c === "\\" && i + 1 < n && "\\*~`[]".includes(text[i + 1])) { parts.push(["text", text[i + 1]]); i += 2; }
      else if (c === "`" && text.indexOf("`", i + 1) > i + 1) { const e = text.indexOf("`", i + 1); parts.push(["code", text.slice(i + 1, e)]); i = e + 1; }
      else if (text.startsWith("**", i)) { parts.push(["mark", "b"]); i += 2; }
      else if (c === "*") { parts.push(["mark", "i"]); i++; }
      else if (text.startsWith("~~", i)) { parts.push(["mark", "s"]); i += 2; }
      else if (c === "[") { parts.push(["open", "["]); i++; }
      else { to.lastIndex = i; const m = c === "]" && to.exec(text); if (m) { parts.push(["close", m[1]]); i = to.lastIndex; } else { parts.push(["text", c]); i++; } }
    }
    const last = new Map(), links = new Map(), ends = new Set(); let opened = -1;
    parts.forEach(([what, v], at) => { if (what === "mark") { if (last.has(v)) last.delete(v); else last.set(v, at); } else if (what === "open") opened = at; else if (what === "close") { if (opened >= 0) { links.set(opened, v); ends.add(at); } opened = -1; } });
    const lone = new Set(last.values()), runs = []; let marks = "", link = "";
    parts.forEach(([what, v], at) => {
      if (what === "mark" && !lone.has(at)) marks = marks.includes(v) ? marks.replace(v, "") : order(marks + v);
      else if (what === "open" && links.has(at)) link = links.get(at); else if (what === "close" && ends.has(at)) link = "";
      else runs.push({ t: what === "mark" ? SIGN[v] : what === "close" ? `](${v})` : v, m: what === "code" ? "c" : marks, to: link });
    });
    return joined(runs);
  }
  const blank = (t) => /^\s+$/.test(t);
  function write(runs) {
    const pieces = [];
    for (const r of runs) { if (r.m === "c" && !r.t.includes("`")) { if (r.t) pieces.push(r); } else if (r.t) { const m = /^(\s*)([\s\S]*?)(\s*)$/.exec(r.t), marks = r.m.replace("c", ""); for (const t of m.slice(1)) if (t) pieces.push({ t, m: marks, to: r.to }); } }
    let left = ""; const tidy = pieces.map((p, at) => {
      if (p.m && p.m !== "c" && blank(p.t)) { const right = pieces.slice(at).find((x) => !blank(x.t) || x.m === "c")?.m || ""; return { ...p, m: [...p.m].filter((m) => left.includes(m) && right.includes(m)).join("") }; }
      if (!blank(p.t) || p.m === "c") left = p.m; return p;
    });
    let out = "", now = "", link = "";
    for (const { t, m, to } of joined(tidy)) {
      const marks = m === "c" ? "" : m; if (link && to !== link) out += `](${link})`;
      for (const x of "bis") if (now.includes(x) !== marks.includes(x)) out += SIGN[x];
      if (to && to !== link) out += "["; out += m === "c" ? "`" + t.replace(/\n/g, " ") + "`" : t.replace(/[\\*`[\]]|^~|~(?=~|$)|(?<=~)~/g, "\\$&"); now = marks; link = to;
    }
    if (link) out += `](${link})`; for (const x of "bis") if (now.includes(x)) out += SIGN[x];
    return out;
  }
  const plain = (t) => parse(t).map((r) => r.t).join(""), textOf = (b) => b.k === "table" ? b.rows.map((r) => r.map(plain).join("\t")).join("\n") : b.k === "code" ? b.t : b.k === "hr" ? "" : plain(b.t);
  const runsOf = (b, t = b.t) => b.k === "code" ? (t ? [{ t, m: "", to: "" }] : []) : parse(t), putRuns = (b, runs) => b.k === "code" ? runs.map((r) => r.t).join("") : write(runs);
  /* the runs between two places in the words */
  function slice(runs, a, b = Infinity) { const out = []; let at = 0; for (const r of runs) { const x = Math.max(a - at, 0), y = Math.min(b - at, r.t.length); if (y > x) out.push({ ...r, t: r.t.slice(x, y) }); at += r.t.length; } return out; }
  function safe(to) { to = String(to || "").trim().replace(/[()\s]/g, (c) => c.charCodeAt(0) < 128 ? "%" + c.charCodeAt(0).toString(16).toUpperCase().padStart(2, "0") : "").slice(0, 2000); return /^(https?:\/\/[^/]|mailto:[^@]+@|tel:\+?\d|netie:[a-z]+\/)/i.test(to) ? to : ""; }

  /* ---- what is pasted ---- */
  const NAMED = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: "\u00a0", copy: "\u00a9", reg: "\u00ae", trade: "\u2122", hellip: "\u2026", ndash: "\u2013", mdash: "\u2014", lsquo: "\u2018", rsquo: "\u2019", ldquo: "\u201c", rdquo: "\u201d", bull: "\u2022", middot: "\u00b7", deg: "\u00b0", plusmn: "\u00b1", frac12: "\u00bd", frac14: "\u00bc", frac34: "\u00be", times: "\u00d7", divide: "\u00f7", euro: "\u20ac", pound: "\u00a3", yen: "\u00a5", cent: "\u00a2", sect: "\u00a7", para: "\u00b6", laquo: "\u00ab", raquo: "\u00bb", rarr: "\u2192", larr: "\u2190", uarr: "\u2191", darr: "\u2193", check: "\u2713", eacute: "\u00e9", egrave: "\u00e8", ecirc: "\u00ea", agrave: "\u00e0", aacute: "\u00e1", acirc: "\u00e2", auml: "\u00e4", ouml: "\u00f6", uuml: "\u00fc", szlig: "\u00df", ccedil: "\u00e7", ntilde: "\u00f1", iacute: "\u00ed", oacute: "\u00f3", uacute: "\u00fa", ensp: " ", emsp: " ", thinsp: " ", shy: "", zwnj: "", zwj: "\u200d", ZeroWidthSpace: "" };
  const unescape_ = (s) => s.replace(/&(?:#x([0-9a-f]{1,6})|#(\d{1,7})|([a-z0-9]{2,20}));?/gi, (all, x, d, name) => { if (name) return Object.hasOwn(NAMED, name) ? NAMED[name] : all; const n = x ? parseInt(x, 16) : Number(d); return n > 0 && n < 0x110000 && !(n >= 0xd800 && n < 0xe000) ? String.fromCodePoint(n) : ""; });
  const HIDE = new Set(["style", "script", "head", "title", "noscript", "template", "svg", "math", "object", "select"]), FLOW = new Set(["p", "div", "section", "article", "header", "footer", "main", "aside", "nav", "figure", "figcaption", "address", "dl", "dt", "dd", "form", "fieldset", "center", "details", "summary", "body", "html"]);
  const clean = (s) => s.replace(/[\x00-\x08\x0b-\x1f\x7f\x85\ue000\ufdd0-\ufdef\ufeff\ufffe\uffff]/g, "");
  /* Markup from Word, a web page or a mail, read as text with a small reader of our own. It is never put into the page. */
  function fromHtml(html) {
    const out = [], stack = [], lists = []; let runs = [], hide = 0, pre = 0, quote = 0, kind = null, table = null, row = null, cell = null;
    html = String(html).replace(/\r\n?/g, "\n"); const frag = /<!--StartFragment-->([\s\S]*?)<!--EndFragment-->/.exec(html); if (frag) { const open = html.slice(0, frag.index).match(/<(?:table|ol|ul|pre)\b[^>]*>/gi) || []; html = (/<t[drh]\b/i.test(frag[1].slice(0, 300)) && !/<table\b/i.test(frag[1].slice(0, 300)) && open.some((t) => /^<table/i.test(t)) ? "<table>" : "") + frag[1]; }
    const marks = () => { const m = { b: false, i: false, s: false, c: false }; for (const s of stack) Object.assign(m, s.set); return m.c && !pre ? "c" : order(["b", "i", "s"].filter((k) => m[k]).join("")); };
    const link = () => stack.findLast((s) => s.to !== undefined)?.to || "";
    const tidy = (rs) => { rs = joined(rs.map((r) => ({ ...r, t: clean(r.t) }))); if (!rs.length) return rs; if (kind?.k !== "code") { let gap = true; rs = rs.map((r) => ({ ...r, t: [...r.t].map((c) => { if (c === "\n") { gap = true; return c; } if (c === " ") { if (gap) return ""; gap = true; return c; } gap = false; return c; }).join("") })).filter((r) => r.t); while (rs.length && /\s$/.test(rs.at(-1).t)) { const l = rs.pop(), t = l.t.replace(/\s+$/, ""); if (t) { rs.push({ ...l, t }); break; } } } return rs; };
    const flush = () => {
      const rs = tidy(runs); runs = []; if (cell) { if (rs.length) { if (cell.runs.length) cell.runs.push({ t: "\n", m: "", to: "" }); cell.runs.push(...rs); } return; }
      const li = kind; if (!rs.length) { if (li?.k === "code") kind = null; return; } kind = li?.k === "code" || li?.once ? null : li;
      if (li?.k === "code") { out.push(block("code", rs.map((r) => r.t).join("").replace(/^\n|\n$/g, ""))); return; }
      const k = li?.k || (quote ? "quote" : "p"); if (li?.li) kind = { k: "p" };   /* a second paragraph in the same item */
      out.push(block(k, write(k[0] === "h" ? rs.map((r) => ({ ...r, m: r.m.replace("b", "") })) : rs), li || {}));
    };
    const RE = /<!--[\s\S]*?(?:-->|$)|<!\[[\s\S]*?\]>|<![^>]*>|<\?[^>]*>|<(\/?)([a-z][a-z0-9:]*)((?:"[^"]*"|'[^']*'|[^'">])*)>|([^<]+|<)/gi;
    for (let m; (m = RE.exec(html));) {
      const [, close, raw, attrs = "", text] = m;
      if (text !== undefined) { if (hide) continue; if (table && !cell && blank(text)) continue; const said = unescape_(pre ? text : text.replace(/[ \t\n\f]+/g, " ")); runs.push({ t: pre ? said : said.replace(/\u00a0/g, " "), m: marks(), to: link() }); continue; }
      if (!raw) continue; const tag = raw.toLowerCase(), empty = /\/\s*$/.test(attrs) || ["br", "hr", "img", "input", "meta", "link", "col", "wbr", "area", "base", "embed", "source", "track"].includes(tag);
      const attr = (n) => { const a = new RegExp(`(?:^|\\s)${n}\\s*=\\s*(?:"([^"]*)"|'([^']*)'|([^\\s"'>]+))`, "i").exec(attrs); return a ? unescape_(a[1] ?? a[2] ?? a[3] ?? "") : ""; };
      if (close) {
        const at = stack.findLastIndex((s) => s.tag === tag); if (at < 0) { if (tag === "p") flush(); continue; }
        for (const s of stack.splice(at)) { if (s.hide) hide--; }
        if (hide) continue; if (tag === "pre") { flush(); pre = Math.max(0, pre - 1); kind = null; } else if (tag === "blockquote") { flush(); quote--; } else if (/^h[1-6]$/.test(tag) || FLOW.has(tag)) { flush(); if (!lists.length) kind = null; }
        else if (tag === "li") { flush(); kind = null; } else if (tag === "ul" || tag === "ol") { flush(); lists.pop(); kind = null; }
        else if (tag === "td" || tag === "th") { flush(); if (cell && row) { row.push(write(joined(cell.runs))); for (let n = 1; n < cell.span; n++) row.push(""); } cell = null; }
        else if (tag === "tr") { if (row?.length) table?.rows.push(row); row = null; }
        else if (tag === "table" && table) { const t = table; table = t.up; cell = t.cell; row = t.row; const wide = Math.max(0, ...t.rows.map((r) => r.length)); if (cell) { for (const r of t.rows) cell.runs.push(...(cell.runs.length ? [{ t: "\n", m: "", to: "" }] : []), ...parse(r.join("  "))); } else if (wide === 1) for (const r of t.rows) for (const line of r[0].split("\n")) line.trim() && out.push(block("p", write(parse(line)))); else if (wide) out.push(block("table", "", { rows: t.rows.map((r) => [...r, ...Array(wide - r.length).fill("")]) })); }
        continue;
      }
      if (tag === "br") { if (!hide) runs.push({ t: "\n", m: "", to: link() }); continue; } if (tag === "hr") { if (!hide && !cell) { flush(); out.push(block("hr")); } continue; }
      if (tag === "input" && !hide && /checkbox/i.test(attr("type")) && lists.length) { kind = { k: "check", li: true, d: lists.length - 1, on: /(^|\s)checked/i.test(attrs) }; continue; }
      if (empty) continue; const s = { tag, set: {} }, style = attr("style").toLowerCase().replace(/\s*:\s*/g, ":");
      if (HIDE.has(tag) || /(^|;)\s*(display:none|mso-hide:all)/.test(style)) { s.hide = true; hide++; }
      const ignore = /mso-list:ignore/.test(style); if (ignore && !s.hide) { const rest = html.slice(RE.lastIndex, RE.lastIndex + 300).replace(/<[^>]*>/g, ""), sign = unescape_(rest).trim(); if (kind) kind.k = /^(\(?[0-9]{1,3}|\(?[a-z]{1,4})[.)]/i.test(sign) ? "ol" : "ul"; s.hide = true; hide++; }
      if (tag === "b" || tag === "strong") s.set.b = true; if (tag === "i" || tag === "em" || tag === "cite") s.set.i = true; if (tag === "s" || tag === "del" || tag === "strike") s.set.s = true; if (tag === "code" || tag === "kbd" || tag === "samp" || tag === "tt") s.set.c = true;
      const w = /font-weight:([a-z0-9]+)/.exec(style)?.[1]; if (w) s.set.b = w === "bold" || w === "bolder" || Number(w) >= 600; const it = /font-style:([a-z]+)/.exec(style)?.[1]; if (it) s.set.i = it !== "normal"; if (/text-decoration[a-z-]*:[^;]*line-through/.test(style)) s.set.s = true;
      if (tag === "a") s.to = safe(attr("href")); stack.push(s); if (hide) continue;
      if (/^h[1-6]$/.test(tag)) { flush(); kind = { k: "h" + Math.min(3, Number(tag[1])), once: true }; s.set.b = false; } else if (tag === "pre") { flush(); pre++; kind = { k: "code" }; } else if (tag === "blockquote") { flush(); quote++; }
      else if (tag === "ul" || tag === "ol") { flush(); lists.push(tag); kind = null; } else if (tag === "li") { flush(); kind = { k: lists.at(-1) || "ul", li: true, d: Math.min(5, Math.max(0, lists.length - 1)) }; if (/^\s*\[[ x]\]/i.test(unescape_(html.slice(RE.lastIndex, RE.lastIndex + 40).replace(/<[^>]*>/g, "")))) { kind.k = "check"; kind.on = /^\s*(<[^>]*>)*\s*\[x\]/i.test(html.slice(RE.lastIndex, RE.lastIndex + 80)); RE.lastIndex += /^(?:\s|<[^>]*>)*\[[ x]\]/i.exec(html.slice(RE.lastIndex))[0].length; } }
      else if (tag === "table") { flush(); table = { up: table, rows: [], cell, row }; cell = row = null; } else if (tag === "tr") { row = []; } else if (tag === "td" || tag === "th") { row ||= []; cell = { runs: [], span: Math.min(20, Number(attr("colspan")) || 1) }; runs = []; s.set.b = false; }
      else if (FLOW.has(tag)) { flush(); const list = /mso-list:\s*l\d+\s+level(\d)/.exec(style), head = /mso(?:heading|title)|^heading/i.test(attr("class")) || /mso-outline-level:([1-3])/.exec(style); if (list) kind = { k: "ul", li: true, d: Number(list[1]) - 1 }; else if (head && tag === "p") kind = { k: "h" + (Array.isArray(head) ? head[1] : /title/i.test(attr("class")) ? 1 : 2), once: true }; else if (!lists.length) kind = null; }
    }
    flush(); return out;
  }
  /* Plain text: a line is a paragraph, and the usual signs for headings and lists are understood. */
  function fromText(text) {
    const out = []; let code = null;
    for (const line of clean(String(text).replace(/\r\n?/g, "\n")).split("\n")) {
      if (/^\s*```/.test(line)) { if (code) { out.push(block("code", code.join("\n"))); code = null; } else code = []; continue; } if (code) { code.push(line); continue; }
      const m = /^(\s*)(?:(#{1,3})\s+|([-*+\u2022])\s+(?:\[([ xX])\]\s+)?|(\d{1,3})[.)]\s+|(>)\s?)?(.*)$/.exec(line), t = write([{ t: m[7], m: "", to: "" }]), d = Math.min(5, Math.floor(m[1].replace(/\t/g, "  ").length / 2)); if (!m[7].trim() && !m[2] && !m[3] && !m[5]) continue;
      out.push(m[2] ? block("h" + m[2].length, t) : m[4] ? block("check", t, { d, on: m[4] !== " " }) : m[3] ? block("ul", t, { d }) : m[5] ? block("ol", t, { d }) : block(m[6] ? "quote" : "p", t));
    }
    if (code) out.push(block("code", code.join("\n"))); return out;
  }
  const spoken = (s) => s.match(/[\p{L}\p{N}]+/gu) || [];
  /* The marked-up form, unless a word of the plain form is missing from it. */
  function fromPaste(html, text) { const got = html ? fromHtml(html) : []; if (!got.length) return fromText(text); const have = got.map(textOf).join(" "), low = have.replace(/\s+/g, ""); return spoken(text).every((w) => have.includes(w) || low.includes(w)) ? got : fromText(text); }

  /* What changed between two texts, as [["same" | "out" | "in", words], ...] */
  function words(a, b) {
    const x = a.match(/[\u3040-\u30ff\u3400-\u9fff]|[\p{L}\p{N}]+|\s+|./gu) || [], y = b.match(/[\u3040-\u30ff\u3400-\u9fff]|[\p{L}\p{N}]+|\s+|./gu) || [], out = [], put = (w, t) => { if (t) { if (out.at(-1)?.[0] === w) out.at(-1)[1] += t; else out.push([w, t]); } };
    if (x.length * y.length > 4e6) return [["out", a], ["in", b]]; const L = Array.from({ length: x.length + 1 }, () => new Uint16Array(y.length + 1)); for (let i = x.length - 1; i >= 0; i--) for (let j = y.length - 1; j >= 0; j--) L[i][j] = x[i] === y[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
    let i = 0, j = 0; while (i < x.length || j < y.length) { if (i < x.length && j < y.length && x[i] === y[j]) { put("same", x[i]); i++; j++; } else if (i < x.length && (j >= y.length || L[i + 1][j] >= L[i][j + 1])) put("out", x[i++]); else put("in", y[j++]); }
    /* a lone space between two changes belongs to them, so a changed phrase reads as one */
    const flat = []; for (const [w, t] of out) { const prev = flat.at(-1); if (w === "same" && blank(t) && prev && prev[0] !== "same") flat.push(["gap", t]); else flat.push([w, t]); }
    const done = []; let olds = "", news = ""; const end = () => { if (olds) done.push(["out", olds]); if (news) done.push(["in", news]); olds = news = ""; }; flat.forEach(([w, t], n) => { if (w === "gap" && flat[n + 1] && flat[n + 1][0] !== "same") { olds += t; news += t; } else if (w === "out") olds += t; else if (w === "in") news += t; else { end(); done.push(["same", t]); } }); end(); return done;
  }
  return { KINDS, LISTS, id, block, isText, parse, write, plain, textOf, runsOf, putRuns, slice, safe, fromHtml, fromText, fromPaste, words, joined };
})();

const DocEdit = (() => {
  const T = DocText, h = (...a) => Co.h(...a), same = (a, b) => a === b || JSON.stringify(a) === JSON.stringify(b), atomic = (n) => n?.nodeType === 1 && n.classList.contains("dx-at");
  const TAG = { b: "strong", i: "em", s: "s", c: "code" };

  /* ---- a block on the page ---- */
  function nodes(runs) {
    return runs.map((r) => {
      if (r.to.startsWith("netie:")) return h("span", { class: "dx-at", contenteditable: "false", "data-to": r.to, "data-kind": r.to.slice(6).split("/")[0], title: r.t }, r.t);
      let n = document.createTextNode(r.t); for (const m of [...r.m].reverse()) n = h(TAG[m], {}, n); return r.to ? h("a", { href: r.to, class: "dx-a", rel: "noopener noreferrer", target: "_blank" }, n) : n;
    });
  }
  function fill(el, runs) { const text = runs.map((r) => r.t).join(""); el.replaceChildren(...nodes(runs)); if (!text || text.endsWith("\n")) el.append(h("br")); el.classList.toggle("is-empty", !text); }
  /* The runs a piece of the page holds, whatever the browser made of it. */
  function readRuns(el) {
    const out = []; let loose = false;
    const walk = (n, m, to) => {
      for (const c of n.childNodes) {
        if (c.nodeType === 3) { if (c.data) { out.push({ t: c.data, m, to }); loose = false; } continue; } if (c.nodeType !== 1) continue; const tag = c.tagName;
        if (tag === "BR") { out.push({ t: "\n", m: "", to: "", br: true }); loose = true; continue; } if (atomic(c)) { out.push({ t: c.textContent, m: "", to: c.dataset.to }); loose = false; continue; }
        if ((tag === "DIV" || tag === "P") && out.length && !loose) out.push({ t: "\n", m: "", to: "" });
        const k = { STRONG: "b", B: "b", EM: "i", I: "i", S: "s", STRIKE: "s", DEL: "s", CODE: "c" }[tag]; walk(c, k === "c" ? "c" : k && m !== "c" && !m.includes(k) ? ["b", "i", "s"].filter((x) => (m + k).includes(x)).join("") : m, tag === "A" ? T.safe(c.getAttribute("href")) : to);
      }
    };
    walk(el, "", ""); if (out.at(-1)?.br) out.pop(); return out.map(({ t, m, to }) => ({ t, m, to }));
  }

  return class {
    constructor({ blocks, edit = true, on = {} }) {
      Object.assign(this, { on, blocks: blocks.length ? blocks : [T.block("p")], els: new Map(), past: [], future: [], composing: false, waiting: [], pending: null, edit });
      this.el = h("div", { class: "dx", role: "textbox", "aria-multiline": "true", "aria-label": "Text of the doc", contenteditable: edit ? "true" : null, spellcheck: "true", "aria-readonly": edit ? null : "true" });
      this.patch(); if (!edit) return;
      this.seen = new MutationObserver((r) => this.moved.push(...r)); this.moved = []; this.seen.observe(this.el, { subtree: true, childList: true, characterData: true });
      const l = (n, fn) => this.el.addEventListener(n, fn.bind(this)); l("beforeinput", this.before); l("input", this.after); l("keydown", this.keys); l("copy", this.copy); l("cut", this.copy); l("paste", this.paste); l("drop", this.drop); l("click", this.click); l("dragstart", (e) => { if (!e.target.closest?.("a")) return; e.preventDefault(); });
      l("compositionstart", () => { this.composing = true; this.was = this.sel(); }); l("compositionend", () => { this.composing = false; queueMicrotask(() => { this.read("type"); for (const f of this.waiting.splice(0)) f(); this.on.caret?.(); }); });
      this.caret = () => { if (this.el.contains(getSelection().anchorNode)) { this.light(); this.on.caret?.(); } }; document.addEventListener("selectionchange", this.caret);
    }
    end() { document.removeEventListener("selectionchange", this.caret); this.seen?.disconnect(); }
    /* Runs fn now, or when the input method has finished its word. */
    calmly(fn) { if (this.composing) this.waiting.push(fn); else fn(); }
    at(id) { return this.blocks.findIndex((b) => b.id === id); }
    of(id) { return this.blocks[this.at(id)]; }

    /* ---- blocks to page ---- */
    draw(b, el) {
      if (el && (el.dataset.k === "table" || el.dataset.k === "hr" || b.k === "table" || b.k === "hr") && el.dataset.k !== b.k) { const old = el; el = null; old.remove(); }
      el ||= h("div", { "data-id": b.id }); const was = el.made; el.className = "dx-b dx-" + b.k + (b.also ? " is-also" : "") + (b.on ? " is-on" : "") + (el.classList.contains("is-here") ? " is-here" : ""); el.dataset.k = b.k; if (b.d) el.style.setProperty("--d", b.d); else el.style.removeProperty("--d");
      if (b.k === "check") { el.setAttribute("role", "group"); el.setAttribute("aria-label", b.on ? "Ticked" : "Not ticked"); } else { el.removeAttribute("role"); el.removeAttribute("aria-label"); }
      if (b.k === "hr") { el.setAttribute("contenteditable", "false"); if (!was) el.append(h("hr")); } else if (b.k === "table") this.table(el, b, was); else if (!was || was.t !== b.t || (was.k === "code") !== (b.k === "code") || !el.childNodes.length) fill(el, T.runsOf(b)); el.classList.toggle("is-empty", T.isText(b) && !b.t);
      el.made = b; this.els.set(b.id, el); return el;
    }
    table(el, b, was) {
      el.setAttribute("contenteditable", "false"); const wide = b.rows[0].length, num = b.rows[0].map((_, c) => b.rows.length > 1 && b.rows.slice(1).some((r) => r[c].trim()) && b.rows.slice(1).every((r) => /^(\W{0,3}[A-Z$]{0,3}\s?-?[\d,.]*\d%?)?$/.test(T.plain(r[c]).trim())));
      if (was?.k === "table" && was.rows.length === b.rows.length && was.rows[0].length === wide) { b.rows.forEach((r, y) => r.forEach((t, x) => { const td = this.cell(el, y, x); if (was.rows[y][x] !== t) fill(td, T.parse(t)); td.classList.toggle("num", num[x]); })); return; }
      const side = (r, y) => h("tr", {}, r.map((t, x) => { const td = h(y ? "td" : "th", { contenteditable: this.edit ? "true" : null, class: num[x] ? "num" : null, scope: y ? null : "col" }); fill(td, T.parse(t)); return td; }));
      el.replaceChildren(h("div", { class: "dx-scroll" }, h("table", {}, h("thead", {}, side(b.rows[0], 0)), h("tbody", {}, b.rows.slice(1).map((r, y) => side(r, y + 1))))));
    }
    cell(el, y, x) { return el.querySelectorAll("tr")[y]?.children[x]; }
    patch() {
      const ids = new Set(this.blocks.map((b) => b.id)); for (const [id, el] of this.els) if (!ids.has(id)) { el.remove(); this.els.delete(id); }
      for (const n of [...this.el.childNodes]) if (!n.dataset || this.els.get(n.dataset.id) !== n) n.remove();
      let at = this.el.firstChild; for (const b of this.blocks) { let el = this.els.get(b.id); if (!el || el.made !== b) { if (at && at === el) at = el.nextSibling; const old = el; el = this.draw(b, el); if (old === el) { if (el.nextSibling === at) continue; at = el; } } if (el === at) at = at.nextSibling; else this.el.insertBefore(el, at); }
      this.el.classList.toggle("is-long", this.blocks.length > 300); this.count(); if (this.seen) { this.seen.takeRecords(); this.moved.length = 0; } this.on.drawn?.();
    }
    count() { const n = []; for (const b of this.blocks) { if (!T.LISTS.includes(b.k)) { n.length = 0; continue; } n.length = b.d + 1; if (b.k !== "ol") { n[b.d] = 0; continue; } n[b.d] = (n[b.d] || 0) + 1; const el = this.els.get(b.id), said = (b.d % 3 === 1 ? String.fromCharCode(96 + ((n[b.d] - 1) % 26) + 1) : n[b.d]) + "."; if (el.dataset.n !== said) el.dataset.n = said; } }

    /* ---- page to blocks ---- */
    read(how = "type") {
      if (!this.seen) return false; const recs = [...this.moved, ...this.seen.takeRecords()]; this.moved.length = 0; if (!recs.length) return false; const dirty = new Set(); let whole = false;
      for (const r of recs) { if (r.target === this.el) { whole = true; continue; } let n = r.target; while (n && n.parentNode !== this.el) n = n.parentNode; if (n) dirty.add(n); }
      /* Nearly always it is the inside of one block, so only that one is read: a long doc types as fast as a short one. */
      if (!whole && dirty.size === 1) { const [n] = dirty, i = this.at(n.dataset?.id), was = this.blocks[i]; if (was && T.isText(was) && this.els.get(was.id) === n && !n.querySelector("div,p,span:not(.dx-at),font")) { const t = T.putRuns(was, readRuns(n)); if (t === was.t) return false; const b = { ...was, t }, before = this.blocks; n.made = b; n.classList.toggle("is-empty", !t); this.blocks = before.slice(); this.blocks[i] = b; this.note(before, this.blocks, how, [{ id: b.id, b: was, a: b }]); return true; } }
      const next = [], used = new Set(), by = new Map(this.blocks.map((b) => [b.id, b])); let redo = false;
      for (const n of [...this.el.childNodes]) {
        const id = n.nodeType === 1 ? n.dataset.id : "", was = id && !used.has(id) ? by.get(id) : null;
        if (was && this.els.get(id) === n && !dirty.has(n)) { next.push(was); used.add(id); continue; }
        if (!was || this.els.get(id) !== n) { redo = true; if (n.nodeType === 3 && !n.data.trim()) continue; if (n.tagName === "BR") continue; const inner = n.nodeType === 1 && n.querySelectorAll?.(".dx-b") || []; if (inner.length) { inner.forEach((x) => next.push(T.block("p", T.write(readRuns(x))))); continue; } const runs = n.nodeType === 3 ? [{ t: n.data, m: "", to: "" }] : readRuns(n); next.push(was && T.isText(was) ? { ...was, t: T.putRuns(was, runs) } : T.block("p", T.write(runs))); if (was) used.add(id); continue; }
        used.add(id); if (was.k === "hr") { next.push(was); continue; }
        if (was.k === "table") { const rows = was.rows.map((r, y) => r.map((t, x) => { const td = this.cell(n, y, x); return td ? T.write(readRuns(td)) : t; })), b = same(rows, was.rows) ? was : { ...was, rows }; n.made = b; next.push(b); n.querySelectorAll("th,td").forEach((td) => td.classList.toggle("is-empty", !td.textContent)); continue; }
        const runs = readRuns(n), t = T.putRuns(was, runs), b = t === was.t ? was : { ...was, t }; n.made = b; n.classList.toggle("is-empty", !t); next.push(b); if (n.querySelector("div,p,span:not(.dx-at),font")) { n.made = null; redo = true; }
      }
      if (!next.length) { next.push(T.block("p")); redo = true; }
      if (!whole && !redo && next.length === this.blocks.length && next.every((b, i) => b === this.blocks[i])) return false;
      const before = this.blocks, sel = redo ? this.sel() : null; this.blocks = next; if (redo) { this.patch(); if (sel) this.set(sel.a, sel.b); } else this.count();
      this.note(before, next, how); return true;
    }

    /* ---- the caret, as a block, a cell and a number of letters ---- */
    pos(node, off) {
      if (node === this.el) { const n = this.el.childNodes[off]; if (n?.dataset) return { id: n.dataset.id, o: 0 }; const l = this.el.lastElementChild; return l ? { id: l.dataset.id, o: Infinity } : null; }
      let el = node; while (el && el.parentNode !== this.el) el = el.parentNode; if (!el?.dataset?.id) return null; const td = (node.nodeType === 1 ? node : node.parentNode).closest("th,td"), box = td || el, r = document.createRange(); if (!box.contains(node)) return { id: el.dataset.id, o: 0 }; r.setStart(box, 0); r.setEnd(node, off); const p = { id: el.dataset.id, o: r.toString().length };
      if (td) { p.y = td.parentNode.rowIndex; p.x = td.cellIndex; } return p;
    }
    sel() { const s = getSelection(); if (!s.rangeCount || !this.el.contains(s.anchorNode)) return null; const r = s.getRangeAt(0), a = this.pos(r.startContainer, r.startOffset), b = r.collapsed ? a : this.pos(r.endContainer, r.endOffset); if (!a || !b) return null; const n = (p) => { const x = this.of(p.id); return { ...p, o: Math.min(p.o, !x || x.k === "hr" ? 0 : x.k === "table" ? (p.y === undefined ? 0 : T.plain(x.rows[p.y]?.[p.x] || "").length) : T.textOf(x).length) }; }; return { a: n(a), b: n(b), flat: r.collapsed }; }
    place(p) {
      const el = this.els.get(p.id); if (!el) return null; const box = p.y !== undefined ? this.cell(el, p.y, p.x) : el; if (!box || el.dataset.k === "hr") return [this.el, [...this.el.childNodes].indexOf(el)]; let left = p.o, last = null;
      const walk = document.createTreeWalker(box, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT, { acceptNode: (n) => atomic(n) ? NodeFilter.FILTER_ACCEPT : n.nodeType === 3 ? (atomic(n.parentNode) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT) : NodeFilter.FILTER_SKIP });
      for (let n; (n = walk.nextNode());) { const size = n.textContent.length, i = atomic(n) ? [...n.parentNode.childNodes].indexOf(n) : 0; if (left < size || (left === size && !atomic(n))) return atomic(n) ? [n.parentNode, i + (left ? 1 : 0)] : [n, left]; left -= size; last = atomic(n) ? [n.parentNode, i + 1] : [n, size]; }
      return last || [box, 0];
    }
    set(a, b = a) { const x = this.place(a), y = b === a ? x : this.place(b); if (!x || !y) return; const td = a.y !== undefined && this.cell(this.els.get(a.id), a.y, a.x); (td || this.el).focus({ preventScroll: true }); try { getSelection().setBaseAndExtent(x[0], x[1], y[0], y[1]); } catch { /* the place is gone; the caret stays */ } }
    show() { const el = this.els.get(this.sel()?.a.id); el?.scrollIntoView({ block: "nearest" }); }
    light() { const id = this.sel()?.b.id; for (const e of this.el.querySelectorAll(".is-here")) if (e.dataset.id !== id) e.classList.remove("is-here"); this.els.get(id)?.classList.add("is-here"); }
    rect() { const s = getSelection(); if (!s.rangeCount) return null; const r = s.getRangeAt(0), got = r.getClientRects(); if (got.length) return got[got.length - 1]; const n = r.startContainer; return (n.nodeType === 1 ? n.childNodes[r.startOffset] || n : n.parentNode).getBoundingClientRect?.() || null; }

    /* ---- one change ---- */
    commit(next, sel, how = "do") { const before = this.blocks; this.was ??= this.sel(); this.blocks = next.length ? next : [T.block("p")]; if (!next.length) sel = { a: { id: this.blocks[0].id, o: 0 } }; this.patch(); if (sel) { this.set(sel.a, sel.b || sel.a); this.light(); } this.note(before, this.blocks, how); if (sel) this.show(); }
    note(before, after, how, items) {
      if (!items) { items = []; const A = new Map(before.map((b, i) => [b.id, [b, before[i - 1]?.id, i]])), B = new Map(after.map((b, i) => [b.id, [b, after[i - 1]?.id, i]]));
      for (const [id, [b, p, i]] of A) { const n = B.get(id); if (!n) items.push({ id, b, a: null, p, n: i }); else if (n[0] !== b && !same(n[0], b)) items.push({ id, b, a: n[0] }); } for (const [id, [a, p, i]] of B) if (!A.has(id)) items.push({ id, b: null, a, p, n: i });
      const x = before.filter((b) => B.has(b.id)).map((b) => b.id), y = after.filter((b) => A.has(b.id)).map((b) => b.id); if (x.join() !== y.join()) items.push({ order: [x, y] }); }
      if (!items.length) { this.was = null; return; } const now = Date.now(), sel = this.sel(), l = this.past.at(-1);
      if (how === "type" && l?.how === "type" && now - l.at < 900 && now - l.from < 6000 && items.length === 1 && l.items.length === 1 && items[0].id === l.items[0].id && items[0].a && l.items[0].a) { l.items[0].a = items[0].a; l.at = now; l.to = sel; } else { this.past.push({ how, items, at: now, from: now, was: this.was || sel, to: sel }); if (this.past.length > 400) this.past.shift(); }
      this.future.length = 0; this.was = null; this.on.change?.(how);
    }
    /* Takes back one change of mine. A block somebody else changed since keeps their words, or is left alone. */
    undo(back = true) {
      const e = (back ? this.past : this.future).pop(); if (!e) return; let list = this.blocks.slice(); const find = (id) => list.findIndex((b) => b.id === id);
      for (const it of e.items) {   /* in the order of the page, so a line put back finds the one before it */
        if (it.order) { const want = it.order[back ? 0 : 1], have = want.filter((id) => find(id) >= 0), at = have.map(find).sort((x, y) => x - y), by = new Map(list.map((b) => [b.id, b])); at.forEach((n, i) => { list[n] = by.get(have[i]); }); continue; }
        const from = back ? it.a : it.b, to = back ? it.b : it.a, i = find(it.id); if (!to) { if (i >= 0 && same(list[i], from)) list.splice(i, 1); continue; } if (!from) { const p = find(it.p); if (i < 0) list.splice(p < 0 && it.p ? Math.min(it.n, list.length) : p + 1, 0, to); continue; }
        if (i < 0) continue; if (same(list[i], from)) list[i] = to; else { const got = this.rebased(from, to, list[i]); if (got) list[i] = got; }
      }
      (back ? this.future : this.past).push(e); this.blocks = list.length ? list : [T.block("p")]; this.patch(); const s = back ? e.was : e.to; if (s) { this.set(s.a, s.b); this.show(); } this.on.change?.("undo");
    }
    rebased(from, to, now) { if (!T.isText(from) || !T.isText(to) || !T.isText(now)) return null; const a = from.t, b = now.t; let p = 0; while (p < Math.min(a.length, b.length) && a[p] === b[p]) p++; let q = 0; while (q < Math.min(a.length, b.length) - p && a.at(-1 - q) === b.at(-1 - q)) q++; const cut = a.slice(p, a.length - q), put = b.slice(p, b.length - q); let t = to.t; if (t.startsWith(a.slice(0, p) + cut)) t = t.slice(0, p) + put + t.slice(p + cut.length); else if (t.endsWith(cut + a.slice(a.length - q))) t = t.slice(0, t.length - q - cut.length) + put + t.slice(t.length - q); else return null; return T.write(T.parse(t)) === t ? { ...to, t } : null; }
    /* The doc as somebody else left it. The caret stays with the words it is in. */
    take(blocks, clashes = []) {
      const s = document.activeElement && this.el.contains(document.activeElement) ? this.sel() : null, old = new Map(this.blocks.map((b) => [b.id, b])), top = s && this.els.get(s.a.id)?.getBoundingClientRect().top; this.blocks = blocks.length ? blocks.map((b) => { const o = old.get(b.id); return o && same(o, b) ? o : b; }) : [T.block("p")]; this.patch(); if (!s) return;
      const map = (p) => { const c = clashes.find((x) => x.id === p.id); if (c && this.of(c.also)) return { id: c.also, o: Math.min(p.o, T.textOf(this.of(c.also)).length) }; const o = old.get(p.id), n = this.of(p.id); if (!n) { const i = [...old.keys()].indexOf(p.id), near = [...old.keys()].slice(0, i).reverse().find((x) => this.of(x)); return { id: near || this.blocks[0].id, o: near && T.isText(this.of(near)) ? T.textOf(this.of(near)).length : 0 }; } const get = (b) => p.y === undefined ? (T.isText(b) ? T.textOf(b) : "") : T.plain(b.rows?.[p.y]?.[p.x] || ""), x = get(o), y = get(n); if (x === y) return p; let a = 0; while (a < Math.min(x.length, y.length) && x[a] === y[a]) a++; if (p.o <= a) return p; let z = 0; while (z < Math.min(x.length, y.length) - a && x.at(-1 - z) === y.at(-1 - z)) z++; return { ...p, o: p.o >= x.length - z ? p.o + y.length - x.length : Math.min(p.o, y.length) }; };
      const a = map(s.a); this.set(a, s.flat ? a : map(s.b)); const now = this.els.get(a.id)?.getBoundingClientRect().top, page = this.el.closest(".page"); if (page && top !== undefined && now !== undefined && a.id === s.a.id) page.scrollTop += now - top;
    }

    /* ---- working on a stretch ---- */
    without(s) {
      const list = this.blocks.slice(), i = this.at(s.a.id), j = this.at(s.b.id), A = list[i], B = list[j];
      if (s.a.y !== undefined) { const rows = A.rows.map((r) => r.slice()), t = T.parse(rows[s.a.y][s.a.x]), end = s.b.y === s.a.y && s.b.x === s.a.x ? s.b.o : Infinity; rows[s.a.y][s.a.x] = T.write([...T.slice(t, 0, s.a.o), ...T.slice(t, end)]); list[i] = { ...A, rows }; return { list, at: s.a }; }
      if (i === j) { if (!T.isText(A)) return { list, at: s.a }; const r = T.runsOf(A); list[i] = { ...A, t: T.putRuns(A, [...T.slice(r, 0, s.a.o), ...T.slice(r, s.b.o)]) }; return { list, at: s.a }; }
      const tail = T.isText(B) ? T.slice(T.runsOf(B), s.b.o) : null; if (T.isText(A)) { list[i] = { ...A, t: T.putRuns(A, [...T.slice(T.runsOf(A), 0, s.a.o), ...(tail || [])]) }; list.splice(i + 1, j - i - (tail ? 0 : 1)); return { list, at: s.a }; }
      if (tail) { list[j] = { ...B, t: T.putRuns(B, tail) }; list.splice(i, j - i); return { list, at: { id: B.id, o: 0 } }; } list.splice(i, j - i); return { list, at: { id: B.id, o: 0 } };
    }
    /* Puts words, or runs, where the selection is. */
    put(what, how = "do", s = this.sel()) {
      if (!s) return; const { list, at } = s.flat ? { list: this.blocks.slice(), at: s.a } : this.without(s), i = list.findIndex((b) => b.id === at.id), b = list[i]; if (!b || b.k === "hr" || (b.k === "table" && at.y === undefined)) return; const cur = at.y === undefined ? T.runsOf(b) : T.parse(b.rows[at.y][at.x]), head = T.slice(cur, 0, at.o), l = head.at(-1);
      const runs = typeof what === "string" ? [{ t: what, m: l && l.m !== "c" && !l.to.startsWith("netie:") ? l.m : "", to: l && !l.to.startsWith("netie:") && T.slice(cur, at.o)[0]?.to === l.to ? l.to : "" }] : what, all = [...head, ...runs, ...T.slice(cur, at.o)], o = at.o + runs.reduce((n, r) => n + r.t.length, 0);
      if (at.y === undefined) list[i] = { ...b, t: T.putRuns(b, all) }; else { const rows = b.rows.map((r) => r.slice()); rows[at.y][at.x] = T.write(all); list[i] = { ...b, rows }; } this.commit(list, { a: { ...at, o } }, how);
    }
    turn(k, ids) { const s = this.sel(), on = new Set(ids || this.picked().map((b) => b.id)); if (!on.size) return; const all = this.blocks.filter((b) => on.has(b.id)).every((b) => b.k === k); this.commit(this.blocks.map((b) => { if (!on.has(b.id) || !T.isText(b)) return b; const to = all && k !== "p" ? "p" : k, t = b.k === "code" && to !== "code" ? T.write([{ t: b.t, m: "", to: "" }]) : b.k !== "code" && to === "code" ? T.plain(b.t) : b.t, n = { id: b.id, k: to, t }; if (T.LISTS.includes(to)) n.d = b.d || 0; if (to === "check") n.on = !!b.on; if (b.also) Object.assign(n, { also: b.also }, b.of ? { of: b.of } : {}); return n; }), s); }
    picked() { const s = this.sel(); if (!s) return []; return this.blocks.slice(this.at(s.a.id), this.at(s.b.id) + 1); }
    marks() { const s = this.sel(); if (!s) return ""; if (this.pending !== null) return this.pending; const got = this.parts(s).flatMap((p) => s.flat ? T.slice(p.runs, Math.max(0, p.a - 1), Math.max(1, p.a)) : T.slice(p.runs, p.a, p.b)).filter((r) => /\S/.test(r.t)); return ["b", "i", "s", "c"].filter((m) => got.length && got.every((r) => r.m.includes(m))).join(""); }
    parts(s) { if (s.a.y !== undefined) { const b = this.of(s.a.id); return [{ id: b.id, runs: T.parse(b.rows[s.a.y][s.a.x]), a: s.a.o, b: s.b.o }]; } return this.blocks.slice(this.at(s.a.id), this.at(s.b.id) + 1).filter((b) => T.isText(b) && b.k !== "code").map((b) => ({ id: b.id, runs: T.parse(b.t), a: b.id === s.a.id ? s.a.o : 0, b: b.id === s.b.id ? s.b.o : Infinity })); }
    mark(m) {
      const s = this.sel(); if (!s) return; const now = this.marks(); if (s.flat) { this.pending = now.includes(m) ? now.replace(m, "") : m === "c" ? "c" : ["b", "i", "s"].filter((x) => (now.replace("c", "") + m).includes(x)).join(""); this.on.caret?.(); return; }
      const off = now.includes(m), to = (r) => r.to.startsWith("netie:") ? r : { ...r, m: off ? r.m.replace(m, "") : m === "c" ? "c" : r.m === "c" ? r.m : ["b", "i", "s"].filter((x) => (r.m + m).includes(x)).join("") };
      this.over(s, (runs) => runs.map(to));
    }
    over(s, fn) { const part = (runs, a, b) => T.write([...T.slice(runs, 0, a), ...fn(T.slice(runs, a, b)), ...T.slice(runs, b)]); if (s.a.y !== undefined) { this.commit(this.blocks.map((b) => b.id !== s.a.id ? b : { ...b, rows: b.rows.map((r, y) => r.map((t, x) => y === s.a.y && x === s.a.x ? part(T.parse(t), s.a.o, s.b.o) : t)) }), s); return; } const by = new Map(this.parts(s).map((p) => [p.id, p])); this.commit(this.blocks.map((b) => { const p = by.get(b.id); return p ? { ...b, t: part(p.runs, p.a, p.b) } : b; }), s); }
    linkTo(to, s = this.sel()) { to = to ? T.safe(/^[a-z]+:/i.test(to) ? to : /^[^\s@]+@[^\s@]+$/.test(to) ? "mailto:" + to : "https://" + to) : ""; if (s.flat && to) { this.put([{ t: to.replace(/^(mailto:|https?:\/\/)/, ""), m: "", to }], "do", s); return true; } this.over(s, (runs) => runs.map((r) => r.to.startsWith("netie:") ? r : { ...r, to })); return true; }
    swap(id, more) { this.commit(this.blocks.flatMap((b) => b.id === id ? more : [b]), this.sel()); }
    move(by, id = this.sel()?.a.id) { const s = this.sel(), i = this.at(id), j = i + by; if (i < 0 || j < 0 || j >= this.blocks.length) return; const list = this.blocks.slice(); list.splice(j, 0, ...list.splice(i, 1)); this.commit(list, s); }
    tick(id) { const s = this.sel(); this.commit(this.blocks.map((b) => b.id === id ? { ...b, on: !b.on } : b), s && this.el.contains(document.activeElement) ? s : null); }
    shift(by) { const on = new Set(this.picked().filter((b) => T.LISTS.includes(b.k)).map((b) => b.id)); if (!on.size) return false; let last = -1; this.commit(this.blocks.map((b) => { const d = on.has(b.id) ? Math.max(0, Math.min(5, last + 1, b.d + by)) : b.d; last = T.LISTS.includes(b.k) ? d : -1; return on.has(b.id) && d !== b.d ? { ...b, d } : b; }), this.sel()); return true; }
    /* Puts a block below the one with the caret, or in its place when that one is empty. */
    insert(blocks, id = this.sel()?.a.id) { const i = Math.max(0, this.at(id)), here = this.blocks[i], list = this.blocks.slice(), bare = T.isText(here) && !T.textOf(here).trim(); list.splice(bare ? i : i + 1, bare ? 1 : 0, ...blocks); const l = blocks.at(-1); if (!T.isText(l) && !T.isText(list[list.indexOf(l) + 1])) list.splice(list.indexOf(l) + 1, 0, T.block("p")); const f = blocks[0]; this.commit(list, { a: f.k === "table" ? { id: f.id, y: 0, x: 0, o: 0 } : f.k === "hr" ? { id: list[list.indexOf(f) + 1].id, o: 0 } : { id: l.id, o: T.textOf(l).length } }); }
    grid(id, y, x, what) {
      const b = this.of(id); if (!b) return; let rows = b.rows.map((r) => r.slice()); if (what === "row") rows.splice(++y, 0, rows[0].map(() => "")); if (what === "col") { x++; rows.forEach((r) => r.splice(x, 0, "")); } if (what === "-row") rows.splice(y, 1); if (what === "-col") rows.forEach((r) => r.splice(x, 1));
      if (!rows.length || !rows[0].length || what === "gone") { const i = this.at(id), list = this.blocks.filter((q) => q.id !== id); this.commit(list, list.length ? { a: { id: (list[i] || list[i - 1]).id, o: 0 } } : null); return; } this.commit(this.blocks.map((q) => q.id === id ? { ...q, rows } : q), { a: { id, y: Math.max(0, Math.min(y, rows.length - 1)), x: Math.max(0, Math.min(x, rows[0].length - 1)), o: 0 } });
    }

    /* ---- what the person does ---- */
    before(e) {
      if (e.isComposing || this.composing || e.inputType === "insertCompositionText") return; const s = this.was = this.sel(), type = e.inputType, stop = () => e.preventDefault(); if (!s) return; const one = s.a.id === s.b.id && s.a.y === s.b.y && s.a.x === s.b.x, b = this.of(s.a.id), size = s.a.y !== undefined ? T.plain(b.rows[s.a.y][s.a.x]).length : T.isText(b) ? T.textOf(b).length : 0;
      if (type === "historyUndo" || type === "historyRedo") { stop(); this.undo(type === "historyUndo"); return; } if (/^format/.test(type)) { stop(); const m = { formatBold: "b", formatItalic: "i", formatStrikeThrough: "s" }[type]; if (m) this.mark(m); return; }
      if (type === "insertParagraph") { stop(); this.enter(s); return; } if (type === "insertLineBreak") { stop(); this.put("\n"); return; }
      if (/^insertFrom(Paste|Drop|Yank)/.test(type)) { stop(); return; }
      if (type === "insertText" || type === "insertReplacementText") {
        const data = e.data ?? e.dataTransfer?.getData("text/plain") ?? ""; if (this.pending !== null) { const m = this.pending; this.pending = null; stop(); this.put([{ t: data, m, to: "" }], "type"); return; } if (type === "insertReplacementText") return;
        const n = getSelection().anchorNode, a = s.flat && n?.parentElement?.closest?.("a.dx-a"); if (!one || (!T.isText(b) && s.a.y === undefined)) { stop(); if (!one) this.put(data, "type"); return; } if (a && getSelection().anchorOffset === n.length && !a.contains(n.nextSibling)) { stop(); this.put([{ t: data, m: "", to: "" }], "type"); } return;
      }
      if (/^delete/.test(type)) {
        this.pending = null; if (!s.flat) { if (!one || !T.isText(b) && s.a.y === undefined) { stop(); const w = this.without(s); this.commit(w.list, { a: w.at }); } return; } const back = /Backward/.test(type); if (s.a.y !== undefined) { if (back ? s.a.o === 0 : s.a.o === size) stop(); return; }
        if (back && (s.a.o === 0 || !T.isText(b))) { stop(); this.joinUp(s.a.id); } else if (/Forward/.test(type) && s.a.o >= size) { stop(); const n = this.blocks[this.at(b.id) + 1]; if (!n) return; if (!T.isText(n)) { if (n.k === "hr") this.commit(this.blocks.filter((x) => x !== n), s); return; } this.join(b, n); }
      }
    }
    join(a, b) { const o = T.textOf(a).length, runs = [...T.runsOf(a), ...T.runsOf(b)]; this.commit(this.blocks.flatMap((x) => x === b ? [] : x === a ? [{ ...a, t: T.putRuns(a, runs) }] : [x]), { a: { id: a.id, o } }); }
    joinUp(id) {
      const i = this.at(id), b = this.blocks[i], p = this.blocks[i - 1]; if (!T.isText(b)) { this.commit(this.blocks.filter((x) => x !== b), p ? { a: { id: p.id, o: T.isText(p) ? T.textOf(p).length : 0 } } : null); return; } if (b.d) { this.shift(-1); return; } if (b.k !== "p") { this.turn("p", [id]); return; } if (!p) return;
      if (p.k === "hr") { this.commit(this.blocks.filter((x) => x !== p), { a: { id, o: 0 } }); return; } if (p.k === "table") { const y = p.rows.length - 1, x = p.rows[0].length - 1, a = { id: p.id, y, x, o: T.plain(p.rows[y][x]).length }; if (b.t) this.set(a); else this.commit(this.blocks.filter((q) => q !== b), { a }); return; } if (!T.textOf(p)) { this.commit(this.blocks.filter((x) => x !== p), { a: { id, o: 0 } }); return; } this.join(p, b);
    }
    enter(s) {
      this.pending = null; if (s.a.y !== undefined) { const b = this.of(s.a.id); if (s.a.y === b.rows.length - 1) this.grid(b.id, s.a.y, s.a.x, "row"); else this.set({ id: b.id, y: s.a.y + 1, x: s.a.x, o: 0 }); return; }
      const { list, at } = s.flat ? { list: this.blocks.slice(), at: s.a } : this.without(s), i = list.findIndex((b) => b.id === at.id), b = list[i], text = T.isText(b) ? T.textOf(b) : ""; if (!T.isText(b)) { const n = T.block("p"); list.splice(i + 1, 0, n); this.commit(list, { a: { id: n.id, o: 0 } }); return; }
      if (b.k === "code") { if (at.o === text.length && /\n$/.test(text)) { list[i] = { ...b, t: text.slice(0, -1) }; const n = T.block("p"); list.splice(i + 1, 0, n); this.commit(list, { a: { id: n.id, o: 0 } }); } else this.put("\n"); return; }
      if (!text && b.k !== "p") { if (b.d) this.shift(-1); else this.turn("p", [b.id]); return; } if (b.k === "p" && /^(---|\*\*\*|___)$/.test(text)) { const n = T.block("p"); list.splice(i, 1, { id: b.id, k: "hr" }, n); this.commit(list, { a: { id: n.id, o: 0 } }); return; } if (b.k === "p" && /^```\w*$/.test(text)) { list[i] = { id: b.id, k: "code", t: "" }; this.commit(list, { a: { id: b.id, o: 0 } }); return; }
      const runs = T.runsOf(b), n = T.block(T.LISTS.includes(b.k) ? b.k : b.k === "quote" ? "quote" : "p", "", { d: b.d }); if (at.o === 0 && text) { const top = T.block(T.LISTS.includes(b.k) ? b.k : "p", "", { d: b.d }); list.splice(i, 0, top); this.commit(list, { a: { id: b.id, o: 0 } }); return; }
      n.t = T.write(T.slice(runs, at.o)); list[i] = { ...b, t: T.write(T.slice(runs, 0, at.o)) }; list.splice(i + 1, 0, n); this.commit(list, { a: { id: n.id, o: 0 } });
    }
    after(e) { if (this.composing || e.isComposing) return; if (!this.read("type")) return; if (e.inputType === "insertText") this.auto(e.data); this.on.caret?.(); }
    /* "# " makes a heading, "- " a list, "**words**" bold. Undo gives the signs back. */
    auto(typed) {
      const s = this.sel(); if (!s?.flat || s.a.y !== undefined) return; const b = this.of(s.a.id); if (!b || b.k === "code") return; const text = T.textOf(b), head = text.slice(0, s.a.o);
      if (typed === " " && (b.k === "p" || T.LISTS.includes(b.k))) { const m = /^(#{1,3}|[-*+]|1[.)]|>|\[ ?\]|\[[xX]\]|\u3010\u3011) $/.exec(head); if (m) { const x = m[1], k = x[0] === "#" ? "h" + x.length : x === ">" ? "quote" : x[0] === "1" ? "ol" : /^[[\u3010]/.test(x) ? "check" : "ul"; if (k === b.k) return; const n = { id: b.id, k, t: T.write(T.slice(T.runsOf(b), head.length)) }; if (T.LISTS.includes(k)) n.d = b.d || 0; if (k === "check") n.on = /x/i.test(x); this.commit(this.blocks.map((q) => q === b ? n : q), { a: { id: b.id, o: 0 } }); return; } }
      const m = typed === "*" ? /(?:^|[^*])(\*\*)([^*\s](?:[^*]*[^*\s])?)\*\*$/.exec(head) || /(?:^|[^*])(\*)([^*\s](?:[^*]*[^*\s])?)\*$/.exec(head) : typed === "`" ? /(`)([^`]+)`$/.exec(head) : typed === "~" ? /(~~)([^~\s](?:[^~]*[^~\s])?)~~$/.exec(head) : null; if (!m) return;
      const w = m[1].length, end = s.a.o, start = end - m[2].length - 2 * w, runs = T.runsOf(b), k = { "**": "b", "*": "i", "`": "c", "~~": "s" }[m[1]], mid = T.slice(runs, start + w, end - w).map((r) => ({ ...r, m: k === "c" ? "c" : r.m === "c" ? "c" : ["b", "i", "s"].filter((x) => (r.m + k).includes(x)).join("") }));
      this.commit(this.blocks.map((q) => q === b ? { ...b, t: T.write([...T.slice(runs, 0, start), ...mid, ...T.slice(runs, end)]) } : q), { a: { id: b.id, o: end - 2 * w } }); this.pending = "";
    }
    keys(e) {
      if (e.isComposing || this.composing || e.keyCode === 229) return; this.was = this.sel(); if (this.on.menu?.(e)) { e.preventDefault(); e.stopPropagation(); return; } const cmd = (e.ctrlKey || e.metaKey) && !e.altKey, k = e.key.toLowerCase(), s = this.was, stop = () => { e.preventDefault(); e.stopPropagation(); };
      if (cmd && k === "z") { stop(); this.undo(!e.shiftKey); return; } if (cmd && k === "y") { stop(); this.undo(false); return; } if (cmd && !e.shiftKey && ["b", "i", "e"].includes(k)) { stop(); this.mark(k === "e" ? "c" : k); return; } if (cmd && e.shiftKey && k === "x") { stop(); this.mark("s"); return; } if (cmd && e.shiftKey && k === "k") { stop(); this.on.link?.(); return; }
      if (cmd && e.key === "Enter" && s) { const b = this.of(s.a.id); if (b?.k === "check") { stop(); this.tick(b.id); } return; } if (cmd && k === "s") { stop(); this.on.save?.(); return; } if (cmd && e.altKey === false && /^Digit[0-6]$/.test(e.code) && e.shiftKey) { stop(); this.turn(["p", "h1", "h2", "h3", "ul", "ol", "check"][e.code.at(-1)]); return; }
      if (e.altKey && e.shiftKey && (e.key === "ArrowUp" || e.key === "ArrowDown")) { stop(); this.move(e.key === "ArrowUp" ? -1 : 1); return; }
      if (e.key === "Tab" && s) { if (s.a.y !== undefined) { stop(); const b = this.of(s.a.id), w = b.rows[0].length; let n = s.a.y * w + s.a.x + (e.shiftKey ? -1 : 1); if (n < 0) return; if (n >= w * b.rows.length) { this.grid(b.id, s.a.y, 0, "row"); return; } const a = { id: b.id, y: Math.floor(n / w), x: n % w, o: 0 }; this.set(a, { ...a, o: T.plain(b.rows[a.y][a.x]).length }); } else if (this.of(s.a.id)?.k === "code" && !e.shiftKey) { stop(); this.put("\t"); } else if (this.shift(e.shiftKey ? -1 : 1)) stop(); return; }
      if (s?.flat && s.a.y !== undefined && (e.key === "ArrowUp" || e.key === "ArrowDown") && !e.shiftKey) { const b = this.of(s.a.id), y = s.a.y + (e.key === "ArrowUp" ? -1 : 1), i = this.at(b.id) + (y < 0 ? -1 : 1); if (T.plain(b.rows[s.a.y][s.a.x]).includes("\n")) return; stop(); if (y >= 0 && y < b.rows.length) this.set({ ...s.a, y, o: Math.min(s.a.o, T.plain(b.rows[y][s.a.x]).length) }); else if (this.blocks[i]) this.set({ id: this.blocks[i].id, o: 0 }); }
      else if (s?.flat && s.a.y === undefined && (e.key === "ArrowUp" || e.key === "ArrowDown") && !e.shiftKey && !cmd) { const up = e.key === "ArrowUp", i = this.at(s.a.id), n = this.blocks[i + (up ? -1 : 1)]; if (n?.k !== "table") return; const box = this.els.get(s.a.id).getBoundingClientRect(), r = this.rect(); if (r && (up ? r.top - box.top > 16 : box.bottom - r.bottom > 16)) return; stop(); this.set({ id: n.id, y: up ? n.rows.length - 1 : 0, x: 0, o: 0 }); }
      if (e.key.startsWith("Arrow") || e.key === "Home" || e.key === "End") this.pending = null;
    }
    click(e) {
      const at = e.target.closest?.(".dx-at"); if (at) { e.preventDefault(); this.on.open?.(at.dataset.to, at); return; } const a = e.target.closest?.("a.dx-a"); if (a) { e.preventDefault(); this.on.open?.(a.getAttribute("href"), a, e.ctrlKey || e.metaKey); return; }
      const el = e.target.closest?.(".dx-check"); if (el && e.target === el && this.edit) { const s = getComputedStyle(el), x = e.clientX - el.getBoundingClientRect().left; if (x < parseFloat(s.paddingLeft)) { e.preventDefault(); this.tick(el.dataset.id); } }
      if (e.target === this.el) { const l = this.blocks.at(-1); if (e.clientY > this.els.get(l.id).getBoundingClientRect().bottom) { if (T.isText(l) && !T.textOf(l)) this.set({ id: l.id, o: 0 }); else if (T.isText(l) && l.k === "p") this.set({ id: l.id, o: T.textOf(l).length }); else { const n = T.block("p"); this.commit([...this.blocks, n], { a: { id: n.id, o: 0 } }); } } }
    }

    /* ---- the clipboard ---- */
    taken(s) { if (s.a.y !== undefined) return [{ id: "x", k: "p", t: T.write(T.slice(T.parse(this.of(s.a.id).rows[s.a.y][s.a.x]), s.a.o, s.b.o)) }]; return this.blocks.slice(this.at(s.a.id), this.at(s.b.id) + 1).map((b) => !T.isText(b) ? b : { ...b, t: T.putRuns(b, T.slice(T.runsOf(b), b.id === s.a.id ? s.a.o : 0, b.id === s.b.id ? s.b.o : Infinity)) }); }
    copy(e) {
      const s = this.sel(); if (!s || s.flat) return; e.preventDefault(); const got = this.taken(s), esc = (t) => t.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"), run = (t) => T.parse(t).map((r) => { let x = esc(r.t).replace(/\n/g, "<br>"); for (const m of r.m) x = `<${TAG[m]}>${x}</${TAG[m]}>`; return r.to && !r.to.startsWith("netie:") ? `<a href="${esc(r.to)}">${x}</a>` : x; }).join("");
      const html = got.map((b) => b.k === "table" ? "<table>" + b.rows.map((r, y) => "<tr>" + r.map((c) => y ? `<td>${run(c)}</td>` : `<th>${run(c)}</th>`).join("") + "</tr>").join("") + "</table>" : b.k === "hr" ? "<hr>" : b.k === "code" ? `<pre>${esc(b.t)}</pre>` : T.LISTS.includes(b.k) ? `<${b.k === "ol" ? "ol" : "ul"}><li>${b.k === "check" ? (b.on ? "[x] " : "[ ] ") : ""}${run(b.t)}</li></${b.k === "ol" ? "ol" : "ul"}>` : b.k === "quote" ? `<blockquote>${run(b.t)}</blockquote>` : `<${b.k}>${run(b.t)}</${b.k}>`).join("");
      e.clipboardData.setData("text/plain", got.map((b) => (b.k === "ul" ? "- " : b.k === "check" ? (b.on ? "- [x] " : "- [ ] ") : "") + T.textOf(b)).join("\n")); e.clipboardData.setData("text/html", html); e.clipboardData.setData("application/x-netie-doc", JSON.stringify(got));
      if (e.type === "cut") { const w = this.without(s); this.commit(w.list, { a: w.at }); }
    }
    paste(e) { e.preventDefault(); this.bring(e.clipboardData); }
    drop(e) { e.preventDefault(); if (e.dataTransfer.files?.length) { this.on.files?.(e.dataTransfer.files); return; } const p = document.caretRangeFromPoint?.(e.clientX, e.clientY); if (!p || !this.el.contains(p.startContainer)) return; getSelection().removeAllRanges(); getSelection().addRange(p); this.bring(e.dataTransfer); }
    bring(data) {
      if (data.files?.length && !data.getData("text/plain")) { this.on.files?.(data.files); return; } const s = this.sel(); if (!s) return; const text = data.getData("text/plain"), own = data.getData("application/x-netie-doc"), here = this.of(s.a.id); let got = null;
      if (here?.k === "code") { this.put(text.replace(/\r\n?/g, "\n")); return; } if (s.flat !== false && !own && /^https?:\/\/\S+$/.test(text.trim()) && this.on.address?.(text.trim(), s)) return; if (s.flat === false && /^https?:\/\/\S+$/.test(text.trim()) && s.a.id === s.b.id) { this.linkTo(text.trim(), s); return; }
      if (own) try { got = JSON.parse(own).map((b) => ({ ...b, id: T.id() })); } catch { got = null; } got ||= /^https?:\/\/\S+$/.test(text.trim()) ? [T.block("p", T.write([{ t: text.trim(), m: "", to: T.safe(text.trim()) }]))] : T.fromPaste(data.getData("text/html"), text); if (!got.length) return; this.putBlocks(got, s);
    }
    putBlocks(got, s = this.sel()) {
      if (!s) return; const here = this.of(s.a.id); if (s.a.y !== undefined) { this.put(got.flatMap((b, i) => [...(i ? [{ t: "\n", m: "", to: "" }] : []), ...(T.isText(b) ? T.runsOf(b) : [{ t: T.textOf(b), m: "", to: "" }])])); return; } if (got.length === 1 && (got[0].k === "p" || (T.isText(got[0]) && T.textOf(here)))) { if (T.isText(here)) { this.put(T.runsOf(got[0])); return; } }
      const { list, at } = s.flat ? { list: this.blocks.slice(), at: s.a } : this.without(s), i = list.findIndex((b) => b.id === at.id), b = list[i]; if (!T.isText(b)) { list.splice(i + 1, 0, ...got); } else {
        const runs = T.runsOf(b), head = T.slice(runs, 0, at.o), tail = T.slice(runs, at.o), new_ = got.slice(); if (head.length) { if (new_[0].k === "p") list[i] = { ...b, t: T.write([...head, ...T.runsOf(new_.shift())]) }; else list[i] = { ...b, t: T.write(head) }; } if (tail.length) { const l = new_.at(-1); if (l && l.k !== "code" && T.isText(l)) new_[new_.length - 1] = { ...l, t: T.write([...T.runsOf(l), ...tail]) }; else new_.push({ ...b, id: T.id(), t: T.write(tail) }); } list.splice(head.length ? i + 1 : i, head.length ? 0 : 1, ...new_);
        const l = new_.at(-1) || list[i]; this.commit(list, { a: T.isText(l) ? { id: l.id, o: T.textOf(l).length - tail.reduce((n, r) => n + r.t.length, 0) } : { id: l.id, y: 0, x: 0, o: 0 } }); return;
      }
      this.commit(list, { a: { id: got.at(-1).id, o: 0 } });
    }
  };
})();

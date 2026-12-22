"use strict";
/* Netie, the shell: what floats above the work. Every page and every part uses window.Look.

   Look.face(state, {size, live, label})  the logo tile. state: still, listening, thinking, ready. el.set(state) changes it
   Look.state(state)                      sets every tile made with live: true (rail, title bar, dock)
   Look.icon(name)                        a line icon as an svg element, class "ico"
   Look.menu(at, items, {title})          at: an event, an element or {x, y}. items: {text, key, icon, run, bad, off, on} or "-"
   Look.onMenu(el, fn, sel)               right click and the menu key inside el; fn(match, event) gives the items
   Look.sheet({title, body, actions, wide, side, onclose})  a dialog; gives {el, close}
   Look.toast(text, {text, run})          one line at the foot, with one action if given
   Look.skeleton(rows)                    grey shapes while something loads
   Look.move(box, change, sel)            runs change(), then what is in box glides to its new place. sel: [data-k], or [data-m]
   Look.go(change, way)                   runs change() inside a view transition; way: in, out or nothing
   Look.picks({rows, bar})                many rows at once, see Tasks
   Look.edit(el, {value, type, save})     turns a piece of text into a field, Enter keeps, Escape puts back
   Look.key(keys, text, run, where)       a key for the "?" list. where: "Everywhere" or a page's title. run may be left out
   Look.command(fn)                       fn(words) gives extra lines for the command bar: {name, more, kind, go}
   Look.slot(name, fn)                    fills a place another page left free. Places: today-ready, customer-ask
   Look.ready(cards)                      what Netie has ready, shown first on Today. A card:
     {id, title, why, basis, learned, picture, open(), good(), change(words), not()}
     picture: {kind: "slide", title, points: [{label, value}], note} | {kind: "rows", title, columns, rows, note} | {kind: "text", title, text} | {kind: "image", src, alt}
   Look.tally(el, key, text)              writes a figure; its digits run only when it differs from last time
   Look.context({kind, id, name})         says which record is open, for the dock
   Look.dock.mount(fn)                    fn(root, dock) fills the dock and may give back {field, context(c), opened(), closed(), ask(text)}; field is where the keyboard goes
   Look.dock.open(text), .close(), .toggle(), .isOpen, .now  now is {page, id, title, kind, name}
   Text goes in as text nodes only. This file never writes markup. */
const Look = globalThis.Look = (() => {
  const doc = globalThis.document, $ = (id) => doc.getElementById(id), NS = "http://www.w3.org/2000/svg";
  const h = (...a) => Co.h(...a);
  const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
  const svg = (tag, props, ...kids) => { const el = doc.createElementNS(NS, tag); for (const [k, v] of Object.entries(props || {})) el.setAttribute(k, String(v)); el.append(...kids); return el; };

  /* ---- icons, one line weight, drawn for this app ---- */
  const ICONS = {
    today: "M4 6.5h16v13H4zM4 10.5h16M8 4v4M16 4v4M8 14.5h3", customers: "M12 4.5a3.6 3.6 0 1 0 0 7.2 3.6 3.6 0 0 0 0-7.2M5 19.5c.7-3.4 3.4-4.9 7-4.9s6.3 1.5 7 4.9", deals: "M4 5h4v14H4zM10 5h4v9h-4zM16 5h4v5h-4z",
    plan: "M4 6h7M8 12h8M13 18h7M11 6v3a3 3 0 0 0 1 3M16 12v3a3 3 0 0 0 1 3", tasks: "M4 7l2 2 3.5-4M13 7h7M4 16l2 2 3.5-4M13 16h7", numbers: "M4 20h16M6 16.5V13M11 16.5V9M16 16.5V5", setup: "M12 4v9M8.5 9.5L12 13l3.5-3.5M4 14v5.5h16V14", activity: "M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16M12 8v4.2l3 1.8",
    netie: "M6.5 19V6M6.5 11.2c0-3 2.2-5.2 5.4-5.2s5.6 2.2 5.6 5.6V19",
    care: "M4 12h3.5l2-5 4 10 2-5H20", helpers: "M8.5 6a2.7 2.7 0 1 0 0 5.4a2.7 2.7 0 0 0 0-5.4M3.5 18.5c.4-2.8 2.3-4.2 5-4.2s4.6 1.4 5 4.2M16 7.2a2.3 2.3 0 0 1 0 4.5M16.8 14.6c2 .3 3.3 1.6 3.7 3.9",
    find: "M10.5 4.5a6 6 0 1 0 0 12 6 6 0 0 0 0-12M15 15l4.5 4.5", plus: "M12 5v14M5 12h14", more: "M6 12h.01M12 12h.01M18 12h.01", close: "M6.5 6.5l11 11M17.5 6.5l-11 11", back: "M14.5 5.5L8 12l6.5 6.5", list: "M5 7h14M5 12h14M5 17h14",
    open: "M9 5H5v14h14v-4M13 5h6v6M19 5l-8 8", edit: "M5 19l1-4L16 5l3 3L9 18zM14 7l3 3", bin: "M5 7h14M10 7V4.5h4V7M7 7l.8 12.5h8.4L17 7", check: "M5 12.5l4.5 4.5L19 7.5", mail: "M4 6h16v12H4zM4 7l8 6 8-6", date: "M4 6.5h16v13H4zM4 10.5h16M8 4v4M16 4v4", person: "M12 5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7M5.5 19c.7-3 3-4.3 6.5-4.3s5.8 1.3 6.5 4.3", move: "M5 12h13M13 7l5 5-5 5", send: "M12 19V5M6 11l6-6 6 6", file: "M7 4h7l4 4v12H7zM14 4v4h4", undo: "M8 5L4 9l4 4M4 9h9a6 6 0 0 1 0 11h-3", keys: "M4 7h16v10H4zM8 14h8M7.5 10.5h.01M11 10.5h.01M14.5 10.5h.01",
  };
  const icon = (name) => svg("svg", { viewBox: "0 0 24 24", class: "ico", "aria-hidden": "true" }, svg("path", { d: ICONS[name] || ICONS.list }));

  /* ---- the tile. The n is traced from art/icon-512.png ---- */
  const N = "M176 352V160H220V194.4C235.5 168 263 154 293.4 154C345.8 154 376 188 376 246.1V352H330V252.3C330 214.9 312 196 282.1 196C244.4 196 222 224 222 262V352Z";
  const LIVE = new Set(); let faceN = 0, mood = "still";
  function face(state = "still", { size = 28, live = false, label = "" } = {}) {
    const id = "tile" + ++faceN, cut = svg("clipPath", { id }, svg("path", { d: N }));
    const el = doc.createElement("span"); el.className = "tile"; el.style.width = el.style.height = size + "px";
    el.append(svg("svg", { viewBox: "0 0 512 512", "aria-hidden": "true", focusable: "false" }, svg("defs", {}, cut), svg("rect", { class: "tile__field", width: 512, height: 512 }), svg("path", { class: "tile__n", d: N }),
      svg("g", { "clip-path": `url(#${id})` }, svg("path", { class: "tile__light", d: "M199 352V256C199 205 232 175 288 175C330 175 353 200 353 249V352" })), svg("circle", { class: "tile__dot", cx: 496, cy: 16, r: 66 })));
    if (label) { el.setAttribute("role", "img"); el.setAttribute("aria-label", label); }
    el.set = (s) => { el.dataset.state = s; return el; };
    if (live) LIVE.add(el);
    return el.set(live ? mood : state);
  }
  function state(s) { mood = s; for (const el of LIVE) el.set(s); const b = $("dockBtn"); if (b) b.setAttribute("aria-label", "Netie" + ({ thinking: ", working", ready: ", something is ready", listening: ", listening" }[s] || "")); }

  /* ---- glass: the light on the edge follows the pointer ---- */
  function light() {
    if (!matchMedia("(hover: hover)").matches) return;
    let last = null, wait = 0; addEventListener("pointerdown", (e) => { const s = doc.documentElement.style; s.setProperty("--at-x", e.clientX + "px"); s.setProperty("--at-y", e.clientY + "px"); }, { passive: true, capture: true });
    addEventListener("pointermove", (e) => { last = e; if (wait) return; wait = requestAnimationFrame(() => { wait = 0; const g = last.target.closest?.(".glass"); if (g) g.style.setProperty("--mx", Math.round(last.clientX - g.getBoundingClientRect().left) + "px"); }); }, { passive: true });
  }

  /* ---- menu ---- */
  let shut = null;
  function menu(at, items, { title = "", width } = {}) {
    shut?.(); items = items.filter(Boolean); if (!items.length) return null;
    const back = doc.activeElement, el = h("div", { class: "menu glass", role: "menu", popover: "manual", tabindex: "-1", "aria-label": title || "Actions" }); let gone = false;
    if (width) el.style.minWidth = width + "px";
    const close = (focus = true) => { if (gone) return; gone = true; shut = null; removeEventListener("pointerdown", away, true); removeEventListener("resize", drop); removeEventListener("scroll", scrolled, true); el.classList.remove("is-open"); if (focus && back?.isConnected) back.focus({ preventScroll: true }); setTimeout(() => el.remove(), calm() ? 0 : 130); };
    const drop = () => close(false), away = (e) => { if (!el.contains(e.target)) close(false); }, scrolled = (e) => { if (!el.contains(e.target)) close(false); };
    if (title) el.append(h("p", { class: "menu__t", role: "presentation" }, title));
    const icons = items.some((x) => x.icon);
    for (const it of items) {
      if (it === "-") { el.append(h("hr", { role: "separator" })); continue; }
      el.append(h("button", { type: "button", class: "menu__i" + (it.bad ? " is-bad" : ""), role: it.on === undefined ? "menuitem" : "menuitemradio", tabindex: "-1", "aria-checked": it.on === undefined ? null : String(!!it.on), "aria-disabled": it.off ? "true" : null, onpointerenter: (e) => e.currentTarget.focus({ preventScroll: true }), onclick: () => { if (it.off) return; close(); it.run?.(); } },
        it.icon instanceof Node ? it.icon : it.icon ? icon(it.icon) : icons ? h("i") : null, h("span", {}, it.text), it.on ? icon("check") : null, it.key && h("kbd", {}, it.key)));
    }
    const all = () => [...el.querySelectorAll(".menu__i")], step = (n) => { const a = all(), i = a.indexOf(doc.activeElement); a[(i + n + a.length) % a.length]?.focus(); };
    let typed = "", typedAt = 0;
    el.addEventListener("keydown", (e) => {
      const k = e.key; e.stopPropagation();
      if (k === "ArrowDown") step(1); else if (k === "ArrowUp") step(doc.activeElement === el ? 0 : -1); else if (k === "Home") all()[0].focus(); else if (k === "End") all().at(-1).focus(); else if (k === "Escape" || k === "Tab") close();
      else if (k.length === 1 && k !== " " && !e.ctrlKey && !e.metaKey) { typed = e.timeStamp - typedAt > 700 ? k : typed + k; typedAt = e.timeStamp; all().find((b) => b.textContent.toLowerCase().startsWith(typed.toLowerCase()))?.focus(); } else return;
      e.preventDefault();
    });
    el.addEventListener("contextmenu", (e) => e.preventDefault());
    (doc.querySelector("dialog[open]") || doc.body).append(el); el.showPopover?.();
    const key = at instanceof Event && !at.clientX && !at.clientY, r = at instanceof Element ? at.getBoundingClientRect() : key ? at.target.getBoundingClientRect() : null, W = el.offsetWidth, H = el.offsetHeight;
    let x = r ? r.left : at.clientX ?? at.x, y = r ? r.bottom + 4 : at.clientY ?? at.y; const right = x + W > innerWidth - 8, up = y + H > innerHeight - 8;
    if (right) x = r ? Math.max(8, r.right - W) : Math.max(8, x - W); if (up) y = r ? Math.max(8, r.top - H - 4) : Math.max(8, innerHeight - H - 8);
    el.style.left = x + "px"; el.style.top = y + "px"; el.style.setProperty("--from", (right ? "100%" : "0") + " " + (up ? "100%" : "0"));
    el.getBoundingClientRect(); el.classList.add("is-open");
    const first = el.querySelector('.menu__i[aria-checked="true"]') || (r && all()[0]); (first || el).focus({ preventScroll: true });
    addEventListener("pointerdown", away, true); addEventListener("resize", drop); addEventListener("scroll", scrolled, true); shut = close;
    return { el, close };
  }
  function onMenu(el, fn, sel = "[data-k]") {
    el.addEventListener("contextmenu", (e) => { const m = e.target.closest(sel); if (!m || !el.contains(m) || /^(INPUT|TEXTAREA)$/.test(e.target.tagName) || String(getSelection()).trim()) return; const items = fn(m, e); if (!items?.length) return; e.preventDefault(); menu(e, items); });
  }

  /* ---- sheet and toast ---- */
  function sheet({ title = "", body = [], actions = [], wide, side, onclose } = {}) {
    const el = h("dialog", { class: "box" + (wide ? " box--wide" : "") + (side ? " box--side" : ""), "aria-label": title }, title && h("h2", {}, title), body, actions.length > 0 && h("div", { class: "box__do" }, actions));
    const close = () => el.close(); el.addEventListener("close", () => { onclose?.(); setTimeout(() => el.remove(), 240); }); el.addEventListener("click", (e) => { if (e.target === el) { const r = el.getBoundingClientRect(); if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) close(); } });
    doc.body.append(el); el.showModal(); return { el, close };
  }
  const toast = (text, action) => Co.said(text, action);

  const skeleton = (n = 7) => h("div", { class: "bones", role: "status", "aria-label": "Loading" }, h("div", { class: "bone bone--h" }), Array.from({ length: n }, () => h("div", { class: "bones__r" }, h("div", { class: "bone" }), h("div", { class: "bone" }), h("div", { class: "bone" }))));

  /* ---- motion ---- */
  let springs = null; const spring = () => springs ??= getComputedStyle(doc.documentElement).getPropertyValue("--spring").trim() || "ease-out";
  const named = (e) => e.dataset.m ?? e.dataset.k, places = (box, sel) => new Map([...box.querySelectorAll(sel)].map((e) => [named(e), Object.assign(e.getBoundingClientRect(), { tilt: Number(e.dataset.tilt) || 0 })]));
  async function move(box, change, sel = "[data-k]") {
    const from = calm() ? null : places(box, sel); await change(); if (!from?.size) return; let n = 0;
    for (const e of box.querySelectorAll(sel)) {
      const a = from.get(named(e)), b = e.getBoundingClientRect(); if (b.bottom < -200 || b.top > innerHeight + 200 || n > 80) continue;
      if (!a) { n++; e.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 220 }); continue; }
      const x = a.left - b.left, y = a.top - b.top; if (Math.abs(x) + Math.abs(y) < 1) continue; n++; if (a.tilt) { e.style.zIndex = 5; setTimeout(() => { e.style.zIndex = ""; }, 420); }
      try { e.animate([{ transform: `translate(${x}px, ${y}px) rotate(${a.tilt}deg)` }, { transform: "none" }], { duration: a.tilt ? 460 : 360, easing: spring() }); } catch { e.animate([{ transform: `translate(${x}px, ${y}px)` }, { transform: "none" }], { duration: 300, easing: "ease-out" }); }
    }
  }
  let going = null;
  function go(change, way = "") {
    going?.skipTransition(); if (!doc.startViewTransition || calm() || doc.hidden) { change(); return Promise.resolve(); }
    doc.documentElement.dataset.go = way; const t = going = doc.startViewTransition(change);
    t.ready.catch(() => {}); t.finished.finally(() => { if (going === t) { going = null; delete doc.documentElement.dataset.go; } }).catch(() => {}); return t.updateCallbackDone.catch(() => {});
  }

  /* A figure that changed runs to its new value. The first time, and when nothing changed, it is just there. */
  const SEEN = new Map();
  function tally(el, key, text) {
    const was = SEEN.get(key), part = (t) => /^(\D*?)(-?[\d,]+(?:\.\d+)?)(\D*)$/.exec(t || ""), a = part(was), b = part(text); SEEN.set(key, text); el.textContent = text;
    if (!a || !b || was === text || a[1] !== b[1] || calm() || doc.hidden) return el;
    const n = (t) => Number(t.replace(/,/g, "")), from = n(a[2]), to = n(b[2]), dp = (b[2].split(".")[1] || "").length, t0 = performance.now(), say = (v) => b[1] + v.toLocaleString("en-GB", { minimumFractionDigits: dp, maximumFractionDigits: dp }) + b[3];
    el.setAttribute("aria-label", text); const step = (now) => { const k = Math.min(1, (now - t0) / 480), e = 1 - (1 - k) ** 3; if (k < 1) { el.textContent = say(from + (to - from) * e); requestAnimationFrame(step); } else { el.textContent = text; el.removeAttribute("aria-label"); } }; requestAnimationFrame(step); return el;
  }

  /* ---- what Netie has ready ---- */
  let cards = [], cardAt = 0;
  function ready(list) { cards = (list || []).filter((c) => c && c.title); cardAt = Math.min(cardAt, Math.max(0, cards.length - 1)); if (globalThis.Co?.route?.().page === "today") Co.redraw(); if (cards.length) state("ready"); else if (mood === "ready") state("still"); }
  function slide(p) {
    if (p?.kind === "image") return h("img", { src: p.src, alt: p.alt || "" });
    const el = h("div", { class: "slide" }, p?.title && h("b", {}, p.title));
    if (p?.kind === "slide" && p.points?.length) {
      const top = Math.max(...p.points.map((x) => Number(x.value) || 0), 1), n = p.points.length, w = 300 / n, g = svg("svg", { viewBox: "0 0 300 104", preserveAspectRatio: "none", "aria-hidden": "true" });
      p.points.forEach((x, i) => { const t = Math.max(2, (Number(x.value) || 0) / top * 100); g.append(svg("rect", { x: i * w + w * .14, y: 102 - t, width: w * .72, height: t, fill: i === n - 1 ? "#0d6b5c" : "#9cc4bb" })); }); g.append(svg("rect", { x: 0, y: 102.5, width: 300, height: 1, fill: "#55655f" })); el.append(g);
    } else if (p?.kind === "rows") el.append(h("table", {}, h("thead", {}, h("tr", {}, p.columns.slice(0, 4).map((c) => h("th", {}, c)))), h("tbody", {}, p.rows.slice(0, 5).map((r) => h("tr", {}, r.slice(0, 4).map((v) => h("td", {}, v ?? ""))))))); else if (p?.text) el.append(h("p", {}, String(p.text).slice(0, 420)));
    if (p?.note) el.append(h("small", { style: "margin-top:auto" }, p.note)); return el;
  }
  /* The first piece on Today. Nothing happens to a draft until one of the three answers is pressed. */
  function hero() {
    const c = cards[cardAt]; if (!c) return null; const pic = slide(c.picture), drop = async (run, words) => { await Co.act(async () => { await run?.(); cards = cards.filter((x) => x !== c); cardAt = 0; if (!cards.length) state("still"); if (words) Co.said(words); Co.redraw(); }); };
    const say = h("textarea", { rows: 1, "aria-label": "What to change", "data-k": "hero-say", placeholder: "Such as: shorter titles, RM first", maxlength: 2000, onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); e.target.form.requestSubmit(); } } });
    const form = h("form", { class: "note-in", hidden: true, onsubmit: (e) => { e.preventDefault(); const t = say.value.trim(); if (t) drop(() => c.change?.(t), "Netie is changing it"); } }, say, h("button", { type: "submit", class: "btn btn--main" }, "Send"));
    const turn = (by) => { cardAt = (cardAt + by + cards.length) % cards.length; Co.redraw(); };
    return h("section", { class: "hero" + (cards.length > 1 ? " is-stack" : ""), "aria-label": "Netie has this ready", "data-m": "hero" + c.id },
      c.open ? h("button", { type: "button", class: "hero__pic", "aria-label": "Open " + c.title, onclick: () => Co.act(c.open) }, pic) : h("div", { class: "hero__pic" }, pic),
      h("div", { class: "hero__say" }, h("div", { class: "hero__top" }, face("ready", { size: 24 }), h("h2", {}, "Netie has this ready"), cards.length > 1 && h("div", { class: "hero__n" }, h("button", { type: "button", class: "icon", "aria-label": "The one before", onclick: () => turn(-1) }, icon("back")), `${cardAt + 1} of ${cards.length}`, h("button", { type: "button", class: "icon", "aria-label": "The next one", onclick: () => turn(1), style: "transform:scaleX(-1)" }, icon("back")))),
        h("h3", {}, c.title), c.why && h("p", {}, c.why), (c.basis || c.learned) && h("p", { class: "mute" }, [c.basis && "Based on " + c.basis + ".", c.learned].filter(Boolean).join(" ")),
        h("div", { class: "hero__do" }, h("button", { type: "button", class: "btn btn--main", "data-row": "hero", onclick: () => drop(c.good, "Kept. The next one will be like this.") }, "Good"), h("button", { type: "button", class: "btn", "aria-expanded": "false", onclick: (e) => { form.hidden = !form.hidden; e.currentTarget.setAttribute("aria-expanded", String(!form.hidden)); if (!form.hidden) say.focus(); } }, "Change something"), h("button", { type: "button", class: "btn btn--quiet", onclick: () => drop(c.not, "Put away. Nothing was kept.") }, "Not this")), form));
  }

  /* ---- many at once. rows() gives the ids on screen in order; bar(ids) gives the buttons ---- */
  function picks({ rows, bar, paint }) {
    const on = new Set(); let el = null, last = null;
    const draw = () => { const here = new Set(rows()); for (const id of on) if (!here.has(id)) on.delete(id); paint(on); if (!on.size) { el?.remove(); el = null; return; } const next = h("div", { class: "picked glass", role: "toolbar", "aria-label": "Selected" }, h("b", { role: "status" }, on.size + " selected"), bar([...on]), h("button", { type: "button", class: "icon", "aria-label": "Clear the selection", title: "Clear", onclick: clear }, icon("close"))); if (el?.isConnected) { next.style.animation = "none"; el.replaceWith(next); } else doc.body.append(next); el = next; };
    const clear = () => { on.clear(); draw(); };
    const flip = (id, range) => { const all = rows(); if (range && last !== null) { const [a, b] = [all.indexOf(last), all.indexOf(id)].sort((x, y) => x - y); if (a >= 0) all.slice(a, b + 1).forEach((x) => on.add(x)); } else if (on.has(id)) on.delete(id); else on.add(id); last = id; draw(); };
    return { on, flip, clear, draw, all: () => { rows().forEach((x) => on.add(x)); draw(); }, end: () => { el?.remove(); el = null; } };
  }

  /* ---- write in place ---- */
  function edit(el, { value = "", type = "text", label = "Change", save, max = 300 }) {
    if (el.dataset.editing) return; el.dataset.editing = "1"; const was = [...el.childNodes]; let over = false;
    const input = h("input", { type, value, class: "input edit", "aria-label": label, maxlength: type === "date" ? null : max });
    const end = async (keep) => { if (over) return; over = true; const v = input.value.trim(); delete el.dataset.editing; if (keep && v !== String(value ?? "") && (v || type === "date")) { el.replaceChildren(type === "date" ? Co.due(v).text : v); await save(v); } else el.replaceChildren(...was); };
    input.addEventListener("keydown", (e) => { e.stopPropagation(); if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); end(true); } else if (e.key === "Escape") { e.preventDefault(); end(false); } }); input.addEventListener("blur", () => end(true)); input.addEventListener("click", (e) => e.stopPropagation());
    el.replaceChildren(input); input.focus(); if (type === "text") input.select(); else try { input.showPicker(); } catch { /* the field itself is enough */ }
  }

  /* ---- keys, the command bar and places for other parts ---- */
  const KEYS = [], COMMANDS = [], SLOTS = new Map();
  const key = (keys, text, run, where = "Everywhere") => { KEYS.push({ keys, text, run, where }); };
  const command = (fn) => { COMMANDS.push(fn); };
  const slot = (name, fn) => { if (fn) { SLOTS.set(name, fn); return null; } return SLOTS.get(name); };
  function showKeys() {
    const by = new Map(); for (const k of KEYS) by.set(k.where, [...(by.get(k.where) || []), k]);
    const s = sheet({ title: "Keys", wide: true, body: h("div", { class: "keys" }, [...by].map(([w, ks]) => h("section", {}, h("h3", {}, w), h("dl", {}, ks.map((k) => h("div", {}, h("dt", {}, k.keys.split(" ").map((x) => h("kbd", { class: "cap" }, x))), h("dd", {}, k.text))))))), actions: [Co.btn("Close", () => s.close())] });
  }

  /* ---- the dock ---- */
  const dock = { isOpen: false, now: { page: "", id: "", title: "", kind: "", name: "" } }; let fill = null, part = null, first = "", own = false;
  function build() {
    const root = $("dock"); if (!root || part || !fill) return; root.replaceChildren(); const body = h("div", { class: "dock__in" }); root.append(body); part = fill(body, dock) || {}; part.context?.(dock.now);
  }
  dock.mount = (fn) => { fill = fn; part = null; own = fn !== plainDock; if (dock.isOpen) build(); };
  dock.open = (text) => {
    const root = $("dock"); if (!root) return; if (!dock.isOpen) { dock.isOpen = true; first = doc.activeElement?.id || ""; build(); root.hidden = false; root.getBoundingClientRect(); doc.body.classList.add("has-dock"); }
    $("dockBtn")?.setAttribute("aria-expanded", "true"); remember("1"); part?.opened?.(); if (text !== undefined) part?.ask?.(text); else (part?.field || [...root.querySelectorAll("textarea,input")].find((x) => x.offsetParent))?.focus({ preventScroll: true });
    if (!root.contains(doc.activeElement)) { root.tabIndex = -1; root.focus({ preventScroll: true }); } // so that Escape and Tab start from here
  };
  dock.close = () => { const root = $("dock"); if (!root || !dock.isOpen) return; dock.isOpen = false; const inside = root.contains(doc.activeElement); doc.body.classList.remove("has-dock"); $("dockBtn")?.setAttribute("aria-expanded", "false"); remember("0"); part?.closed?.(); setTimeout(() => { if (!dock.isOpen) root.hidden = true; }, calm() ? 0 : 230); if (inside) ($(first) || $("dockBtn"))?.focus({ preventScroll: true }); };
  dock.toggle = () => dock.isOpen ? dock.close() : dock.open();
  const remember = (v) => { try { localStorage.setItem("netie:dock", v); } catch { /* private window */ } };
  function context(c) { Object.assign(dock.now, { kind: "", name: "" }, c); part?.context?.(dock.now); }
  /* Called by company.js when a page is about to show. */
  function arrive(page, id, title) { shut?.(false); Object.assign(dock.now, { page, id, title, kind: "", name: "" }); part?.context?.(dock.now); }

  /* Until part N mounts its own: the helper chats, and a box that writes to the first one. */
  function plainDock(root) {
    const list = h("div", { class: "dock__list" }), about = h("p", { class: "dock__about mute" }), say = h("textarea", { rows: 1, class: "input", placeholder: "Ask Netie", "aria-label": "Ask Netie", maxlength: 4000, onfocus: () => mood === "still" && state("listening"), onblur: () => mood === "listening" && state("still"), oninput: () => { say.style.height = "auto"; say.style.height = Math.min(say.scrollHeight + 2, 160) + "px"; }, onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); } } });
    const send = () => { const t = say.value.trim(); if (!t) return; say.value = ""; say.style.height = ""; Co.askHelper(t); };
    const draw = async () => { const bots = await Co.helpers(); list.replaceChildren(...(bots.length ? bots.map((b) => h("a", { class: "dock__chat", href: "#/helpers/" + encodeURIComponent(b.id) }, h("b", {}, b.name), h("span", {}, b.busy ? "Working" : b.last_message || b.job || "Ready"), b.needs_you && h("em", {}, "Needs your yes"))) : [h("p", { class: "mute" }, "No helper yet. Ask something below and add your first one.")])); };
    root.append(h("header", { class: "dock__top" }, face("still", { size: 26, live: true }), h("h2", {}, "Netie"), h("button", { type: "button", class: "icon", "aria-label": "Close Netie", title: "Close", onclick: dock.close }, icon("close"))), about, h("h3", {}, "Chats"), list,
      h("form", { class: "dock__write", onsubmit: (e) => { e.preventDefault(); send(); } }, say, h("button", { type: "submit", class: "icon dock__send", "aria-label": "Send" }, icon("send"))));
    return { opened: draw, context(c) { about.textContent = c.name ? "You are looking at " + c.name + "." : ""; }, ask(t) { say.value = t; say.focus(); say.dispatchEvent(new Event("input")); } };
  }

  /* Until another part owns the dock, the tile shows what the helpers are doing. */
  function helpers(bots) { if (!own && mood !== "listening") state(bots.some((b) => b.busy) ? "thinking" : bots.some((b) => b.needs_you) ? "ready" : "still"); }

  /* ---- a first page for a part that is not in this copy yet ---- */
  const ABSENT = { plan: ["Plan", "No plan here yet", "This copy does not have the planning page. Your tasks and their dates are on the Tasks page.", "Open Tasks", "tasks"], care: ["Care", "Nothing to look after yet", "This copy does not have the care page. What people and helpers did is on the Activity page.", "Open Activity", "activity"] };
  function standIn(name) {
    if (name !== "netie") { const [title, head, text, open, to] = ABSENT[name]; return { title, icon: name, render(el) { el.append(Co.head(title), Co.empty(head, text, Co.link(open, "#/" + to, "btn btn--main"))); } }; }
    return { title: "Netie", icon: "netie", async render(el) {
      const bots = await Co.helpers(), say = h("textarea", { rows: 1, class: "input", "data-k": "netie-say", placeholder: "Ask about your customers, sales or work", "aria-label": "Ask Netie", maxlength: 4000, onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); e.target.form.requestSubmit(); } } });
      el.append(h("div", { class: "hello" }, face("still", { size: 72, live: true }), h("h1", {}, "What should Netie do?"), h("p", { class: "mute" }, "It reads your business data, writes drafts and asks before anything leaves the company."),
        h("form", { class: "dock__write", onsubmit: (e) => { e.preventDefault(); if (say.value.trim()) Co.askHelper(say.value.trim()); } }, say, h("button", { type: "submit", class: "icon dock__send", "aria-label": "Send" }, icon("send"))),
        Co.section(["Helpers", bots.length], "", bots.map((b) => h("a", { class: "line up--none", "data-k": "b" + b.id, "data-row": b.id, href: "#/helpers/" + encodeURIComponent(b.id), style: "color:inherit;text-decoration:none" }, h("span", {}, h("b", {}, b.name), h("small", {}, b.job || "No job written yet")), h("small", { class: b.needs_you ? "ask-ink" : "mute" }, b.busy ? "Working" : b.needs_you ? "Needs your yes" : "Ready"))), Co.link(bots.length ? "Open the helpers" : "Add your first helper", "#/helpers", "btn"))));
    } };
  }

  function start() {
    light(); dock.mount(fill || plainDock);
    for (const el of doc.querySelectorAll("[data-tile]")) el.replaceWith(face("still", { size: Number(el.dataset.tile), live: true }));
    for (const el of doc.querySelectorAll("[data-ico]")) el.prepend(icon(el.dataset.ico));
    if ($("dockBtn")) $("dockBtn").onclick = dock.toggle;
    let was = ""; try { was = localStorage.getItem("netie:dock"); } catch { /* private window */ } if (was === "1" && innerWidth >= 1280) { const at = doc.activeElement; dock.open(); at?.focus?.({ preventScroll: true }); if (at === doc.body) doc.activeElement?.blur(); }
  }
  return { face, state, icon, menu, onMenu, sheet, toast, skeleton, move, go, picks, edit, key, command, slot, ready, hero, tally, context, dock, arrive, helpers, standIn, showKeys, calm, start, KEYS, COMMANDS, ICONS, get mood() { return mood; } };
})();

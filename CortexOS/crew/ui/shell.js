"use strict";
/* Netie, the shell: what floats above the work. Every page and every part uses window.Look.

   Look.face(state, {size, live, label})  the logo tile. state: still, listening, thinking, ready. el.set(state) changes it
   Look.state(state)                      sets every tile made with live: true (rail, title bar, dock)
   Look.who(helper, {size, state, look})  a helper's own face, a block of wood with two eyes. helper: {id, name, face}. state: still, working,
                                          waiting, done. look: right, left, up, down. el.set(state), el.gaze(look). Netie is never one of these
   Look.icon(name)                        a line icon as an svg element, class "ico"
   Look.menu(at, items, {title})          at: an event, an element or {x, y}. items: {text, key, icon, run, bad, off, on, href} or "-"
   Look.onMenu(el, fn, sel)               right click and the menu key inside el; fn(match, event) gives the items
   Look.sheet({title, body, actions, wide, side, onclose})  a dialog; gives {el, close}
   Look.toast(text, {text, run})          one line at the foot, with one action if given
   Look.skeleton(rows)                    grey shapes while something loads
   Look.move(box, change, sel)            runs change(), then what is in box glides to its new place. sel: [data-k], or [data-m]
   Look.go(change, way)                   runs change() inside a view transition; way: in, out or nothing. A press while it moves ends it, and counts
   Look.picks({rows, bar})                many rows at once, see Tasks
   Look.edit(el, {value, type, save})     turns a piece of text into a field, Enter keeps, Escape puts back
   Look.key(keys, text, run, where)       a key for the "?" list. where: "Everywhere" or a page's title. run may be left out
   Look.command(fn)                       fn(words) gives extra lines for the command bar: {name, more, kind, go, last?}
   Look.slot(name, fn)                    fills a place another page left free. Places: today-ready, customer-ask, chat-trail (fn(chat id) gives an
                                          element or nothing; it stands at the top of that chat)
   Look.needs(name, fn)                   what waits for the person, for the one list on Home. fn() gives, or promises, a list of
     {id, order, who, title, line, at, late, view(el), done() -> undo or nothing, open, ref}
     order: 1 somebody waits for an answer, 2 a draft is ready, 3 late, 4 today, 5 later. who: a function that draws it, 32 px. open: the page it lives on, such
     as "mail/m1". view(el) draws it beside the list. done: what "e" does; it gives back the way to undo it. Without done, "e" puts it away for today. ref: its name for the page that checks (check.py), such as "card/ab12"
   Look.beside(to)                        opens a page beside this one, on a wide screen. to: "customers/A-1"
   Look.ready(cards)                      what Netie has ready, in the one list on Home. A card:
     {id, title, why, basis, learned, picture, open(), good(), change(words), not()}
     picture: {kind: "slide", title, points: [{label, value}], note} | {kind: "rows", title, columns, rows, note} | {kind: "text", title, text} | {kind: "image", src, alt}
   Look.tally(el, key, text)              writes a figure; its digits run only when it differs from last time
   Look.context({kind, id, name})         says which record is open, for the dock
   Look.dock.mount(fn)                    fn(root, dock) fills the dock and may give back {field, context(c), opened(), closed(), ask(text)}; field is where the keyboard goes. attach(file) puts a file beside it
   Look.dock.open(text), .close(), .toggle(), .isOpen, .now  now is {page, id, title, kind, name}
   Look.finger                            a phone: from the left edge to the right goes back, a pull at the top of a page reads it again.
                                          body.has-next is set on Home and on a job, where the Next button of the bar stands
   Text goes in as text nodes only. This file never writes markup. */
const Look = globalThis.Look = (() => {
  const doc = globalThis.document, $ = (id) => doc.getElementById(id), NS = "http://www.w3.org/2000/svg";
  const h = (...a) => Co.h(...a);
  const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
  const svg = (tag, props, ...kids) => { const el = doc.createElementNS(NS, tag); for (const [k, v] of Object.entries(props || {})) el.setAttribute(k, String(v)); el.append(...kids); return el; };

  /* ---- icons, one line weight, drawn for this app ---- */
  const ICONS = {
    today: "M4.5 11L12 4.5l7.5 6.5M6.5 9.5V19.5h11V9.5M10 19.5v-5h4v5", messages: "M4 5.5h16v11H11l-4 3.5v-3.5H4z", docs: "M6 4h8l4 4v12H6zM14 4v4h4M9 12h6M9 15.5h6", trail: "M6 5.5a1.8 1.8 0 1 0 0 3.6 1.8 1.8 0 0 0 0-3.6M6 9.1V20M6 15h5M13 7.3h7M14 15h6", vault: "M5 10.5h14v9H5zM8 10.5V8a4 4 0 0 1 8 0v2.5M12 14v2.5", calendar: "M4 6.5h16v13H4zM4 10.5h16M8 4v4M16 4v4M8 14.5h3",
    clock: "M12 4.5a7.5 7.5 0 1 0 0 15 7.5 7.5 0 0 0 0-15M12 8v4.2l2.8 1.6", mic: "M12 4a2.6 2.6 0 0 0-2.6 2.6v4.8a2.6 2.6 0 0 0 5.2 0V6.6A2.6 2.6 0 0 0 12 4M6.5 11.5a5.5 5.5 0 0 0 11 0M12 17v3", thumb: "M8 11v8H5v-8zM8 11l3.5-6.5c1.4 0 2.1 1 1.8 2.4L12.6 10H18c1 0 1.7.9 1.5 1.9l-1.2 5.6c-.2.9-.9 1.5-1.8 1.5H8", panel: "M4 5.5h16v13H4zM14.5 5.5v13", down: "M12 5v10M8 11.5l4 4 4-4M5 19.5h14", stop: "M7 7h10v10H7z", cross: "M7 7l10 10M17 7L7 17", split: "M4 5.5h16v13H4zM12 5.5v13", chev: "M9.5 6l6 6-6 6", customers: "M12 4.5a3.6 3.6 0 1 0 0 7.2 3.6 3.6 0 0 0 0-7.2M5 19.5c.7-3.4 3.4-4.9 7-4.9s6.3 1.5 7 4.9", deals: "M4 5h4v14H4zM10 5h4v9h-4zM16 5h4v5h-4z",
    plan: "M4 6h7M8 12h8M13 18h7M11 6v3a3 3 0 0 0 1 3M16 12v3a3 3 0 0 0 1 3", tasks: "M4 7l2 2 3.5-4M13 7h7M4 16l2 2 3.5-4M13 16h7", numbers: "M4 20h16M6 16.5V13M11 16.5V9M16 16.5V5", setup: "M12 4v9M8.5 9.5L12 13l3.5-3.5M4 14v5.5h16V14", activity: "M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16M12 8v4.2l3 1.8",
    netie: "M6.5 19V6M6.5 11.2c0-3 2.2-5.2 5.4-5.2s5.6 2.2 5.6 5.6V19", pin: "M9 4.5h6l-.8 5.2 2.8 3H7l2.8-3zM12 12.7v6.8",
    care: "M4 12h3.5l2-5 4 10 2-5H20", helpers: "M8.5 6a2.7 2.7 0 1 0 0 5.4a2.7 2.7 0 0 0 0-5.4M3.5 18.5c.4-2.8 2.3-4.2 5-4.2s4.6 1.4 5 4.2M16 7.2a2.3 2.3 0 0 1 0 4.5M16.8 14.6c2 .3 3.3 1.6 3.7 3.9",
    find: "M10.5 4.5a6 6 0 1 0 0 12 6 6 0 0 0 0-12M15 15l4.5 4.5", plus: "M12 5v14M5 12h14", more: "M6 12h.01M12 12h.01M18 12h.01", close: "M6.5 6.5l11 11M17.5 6.5l-11 11", back: "M14.5 5.5L8 12l6.5 6.5", list: "M5 7h14M5 12h14M5 17h14",
    open: "M9 5H5v14h14v-4M13 5h6v6M19 5l-8 8", edit: "M5 19l1-4L16 5l3 3L9 18zM14 7l3 3", bin: "M5 7h14M10 7V4.5h4V7M7 7l.8 12.5h8.4L17 7", check: "M5 12.5l4.5 4.5L19 7.5", mail: "M4 6h16v12H4zM4 7l8 6 8-6", date: "M4 6.5h16v13H4zM4 10.5h16M8 4v4M16 4v4", person: "M12 5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7M5.5 19c.7-3 3-4.3 6.5-4.3s5.8 1.3 6.5 4.3", move: "M5 12h13M13 7l5 5-5 5", send: "M12 19V5M6 11l6-6 6 6", file: "M7 4h7l4 4v12H7zM14 4v4h4", undo: "M8 5L4 9l4 4M4 9h9a6 6 0 0 1 0 11h-3", keys: "M4 7h16v10H4zM8 14h8M7.5 10.5h.01M11 10.5h.01M14.5 10.5h.01",
  };
  const icon = (name) => svg("svg", { viewBox: "0 0 24 24", class: "ico", "aria-hidden": "true" }, svg("path", { d: (Object.hasOwn(ICONS, name) && ICONS[name]) || ICONS.list }));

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

  /* ---- helpers: blocks cut from one square, as the logo tile is. They stand on their base, each with its own top
     edge, colour and mark. The names must match characters.py, which chooses a face once and keeps it. ---- */
  const CUT = {
    arch: "M6 43V22a16 16 0 0 1 32 0V43Z", roof: "M6 43V20L22 6L38 20V43Z", ears: "M6 43V8L15 17H29L38 8V43Z", crown: "M6 43V9L14 17L22 7L30 17L38 9V43Z",
    steps: "M6 43V24H17V15.5H28V7H38V43Z", slope: "M6 43V21L38 8V43Z", tab: "M6 43V9H21L26 16H38V43Z", scoop: "M6 43V8A16.5 13 0 0 0 38 8V43Z",
    waves: "M6 43V14a5.34 5.34 0 0 1 10.67 0a5.34 5.34 0 0 1 10.66 0a5.34 5.34 0 0 1 10.67 0V43Z", chimney: "M6 43V17H25V7H33V17H38V43Z", gate: "M6 43V8H15V16H29V8H38V43Z", sail: "M6 43V8A32 27 0 0 1 38 35V43Z",
  };
  const PAINT = ["brick", "ochre", "moss", "sky", "blue", "violet", "rose", "clay", "slate", "jade"], MARK = { "": "", belt: "M5 37.5H39V41.5H5Z", pocket: "M28 36.5H36V43H28Z", sash: "M5 43V37L11 43Z M16 43L5 32" };
  const hash = (text) => { let n = 0x811c9dc5; for (const b of new TextEncoder().encode(String(text))) n = Math.imul(n ^ b, 0x01000193) >>> 0; return n; };
  const faceOf = (x) => { if (x?.face) return x.face; const n = hash(x?.id || x?.name || "?"), cuts = Object.keys(CUT); return { outline: cuts[n % cuts.length], colour: PAINT[(n >>> 8) % PAINT.length], mark: "" }; };
  function who(x, { size = 36, state = "still", look = "right", label = "" } = {}) {
    const f = faceOf(x), d = CUT[f.outline] || CUT.arch, el = doc.createElement("span"); el.className = "mate mate--" + f.colour; el.style.width = el.style.height = size + "px"; el.dataset.cut = f.outline;
    const eye = (cx) => [svg("ellipse", { class: "mate__eye", cx, cy: 30, rx: 3.9, ry: 4.7 }), svg("ellipse", { class: "mate__pupil", cx, cy: 30, rx: 2.2, ry: 2.6 }), svg("path", { class: "mate__smile", d: `M${cx - 3.4} 31.6V30.6a3.4 3.4 0 0 1 6.8 0v1` })];
    el.append(svg("svg", { viewBox: "2 2 46 46", "aria-hidden": "true", focusable: "false" }, svg("g", { class: "mate__side" }, [1.2, 2.4, 3.6, 4.8].map((t) => svg("path", { d, transform: `translate(${t} 0)` })).reduce((g, p) => (g.append(p), g), doc.createDocumentFragment())),
      svg("path", { class: "mate__front", d }), ...(MARK[f.mark] ? [svg("path", { class: "mate__mark", d: MARK[f.mark] })] : []), svg("g", { class: "mate__lids", style: `animation-delay:-${hash(x?.id || "") % 7000}ms` }, ...eye(16.5), ...eye(28)), svg("circle", { class: "mate__dot", cx: 41, cy: 8.5, r: 5.5 })));
    if (label) { el.setAttribute("role", "img"); el.setAttribute("aria-label", label); } el.set = (s) => { el.dataset.state = s; return el; }; el.gaze = (g) => { el.dataset.look = g; return el; };
    return el.gaze(look).set(state);
  }

  /* ---- a dialog grows from where it was pressed ---- */
  function light() {
    if (!matchMedia("(hover: hover)").matches) return;
    addEventListener("pointerdown", (e) => { const s = doc.documentElement.style; s.setProperty("--at-x", e.clientX + "px"); s.setProperty("--at-y", e.clientY + "px"); }, { passive: true, capture: true });
  }

  /* ---- menu ---- */
  let shut = null;
  function menu(at, items, { title = "", width } = {}) {
    if (Co.late()) return null; shut?.(); items = items.filter(Boolean); if (!items.length) return null;   /* what it belongs to is not on the screen any more */
    const back = doc.activeElement, el = h("div", { class: "menu glass", role: "menu", popover: "manual", tabindex: "-1", "aria-label": title || "Actions" }); let gone = false;
    if (width) el.style.minWidth = width + "px";
    const close = (focus = true) => { if (gone) return; gone = true; shut = null; removeEventListener("pointerdown", away, true); removeEventListener("resize", drop); removeEventListener("scroll", scrolled, true); el.classList.remove("is-open"); if (focus && back?.isConnected) back.focus({ preventScroll: true }); setTimeout(() => el.remove(), calm() ? 0 : 130); };
    /* It goes when what it belongs to moves away from it, and stays while something else moves: words that come in beside it, or the last glide
       of the finger that had scrolled to the button. */
    const mark = at instanceof Element ? at : at.target instanceof Element ? at.target : null, stood = mark?.getBoundingClientRect(), moved = () => { const r = mark?.getBoundingClientRect(); return !r || Math.abs(r.top - stood.top) > 2 || Math.abs(r.left - stood.left) > 2; };
    const drop = () => close(false), away = (e) => { if (!el.contains(e.target)) close(false); }, scrolled = (e) => { if (!el.contains(e.target) && moved()) close(false); };
    if (title) el.append(h("p", { class: "menu__t", role: "presentation" }, title));
    const icons = items.some((x) => x.icon);
    for (const it of items) {
      if (it === "-") { el.append(h("hr", { role: "separator" })); continue; }
      el.append(h(it.href ? "a" : "button", { type: it.href ? null : "button", href: it.href, rel: it.href ? "noreferrer" : null, class: "menu__i" + (it.bad ? " is-bad" : ""), role: it.on === undefined ? "menuitem" : "menuitemradio", tabindex: "-1", "aria-checked": it.on === undefined ? null : String(!!it.on), "aria-disabled": it.off ? "true" : null, onpointerenter: (e) => e.currentTarget.focus({ preventScroll: true }), onclick: () => { if (it.off) return; close(); it.run?.(); } },
        it.icon instanceof Node ? it.icon : it.icon ? icon(it.icon) : icons ? h("i") : null, h("span", {}, it.text), it.on ? icon("check") : null, it.key && h("kbd", {}, it.key)));
    }
    const all = () => [...el.querySelectorAll(".menu__i")], step = (n) => { const a = all(), i = a.indexOf(doc.activeElement); a[(i + n + a.length) % a.length]?.focus(); };
    let typed = "", typedAt = 0;
    el.addEventListener("keydown", (e) => {
      const k = e.key; e.stopPropagation();
      if (k === "ArrowDown") step(1); else if (k === "ArrowUp") step(doc.activeElement === el ? 0 : -1); else if (k === "Home") all()[0].focus(); else if (k === "End") all().at(-1).focus(); else if (k === "Escape" || k === "Tab") close(); else if (k === " " && doc.activeElement.href) doc.activeElement.click();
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
    const close = () => el.close(); el.addEventListener("close", () => { onclose?.(); setTimeout(() => el.remove(), 240); }); let typed = false; el.addEventListener("input", (e) => { typed ||= e.target.matches("textarea, input:not([type=checkbox], [type=radio], [type=range])"); });   /* a press beside it does not throw away what was typed */
    el.addEventListener("click", (e) => { if (e.target === el && !typed) { const r = el.getBoundingClientRect(); if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) close(); } });
    doc.body.append(el); el.showModal(); return { el, close };
  }
  const toast = (text, action) => Co.said(text, action);

  const skeleton = (n = 7) => h("div", { class: "bones", role: "status", "aria-label": "Loading" }, h("div", { class: "bone bone--h" }), Array.from({ length: n }, () => h("div", { class: "bones__r" }, h("div", { class: "bone" }), h("div", { class: "bone" }), h("div", { class: "bone" }))));

  /* ---- motion ---- */
  let springs = null; const spring = () => springs ??= getComputedStyle(doc.documentElement).getPropertyValue("--ease").trim() || "ease-out";
  const named = (e) => e.dataset.m ?? e.dataset.k, places = (box, sel) => new Map([...box.querySelectorAll(sel)].map((e) => [named(e), Object.assign(e.getBoundingClientRect(), { tilt: Number(e.dataset.tilt) || 0 })]));
  const EASE = () => spring();
  async function move(box, change, sel = "[data-k]") {
    const from = calm() ? null : places(box, sel), olds = from && [...box.querySelectorAll(sel)]; await change(); if (!from?.size) return; let n = 0, gone = 0;
    const here = new Set([...box.querySelectorAll(sel)].map(named));
    for (const e of olds) {   /* what was taken away fades where it stood */
      const a = from.get(named(e)); if (here.has(named(e)) || !a.width || a.bottom < 0 || a.top > innerHeight || gone++ > 11) continue;
      const ghost = e.cloneNode(true); for (const x of [ghost, ...ghost.querySelectorAll("*")]) for (const k of Object.keys(x.dataset)) delete x.dataset[k];
      Object.assign(ghost.style, { position: "fixed", left: a.left + "px", top: a.top + "px", width: a.width + "px", height: a.height + "px", margin: "0", pointerEvents: "none", zIndex: "4" }); ghost.inert = true; ghost.setAttribute("aria-hidden", "true"); ghost.classList.add("is-gone-ghost");
      doc.body.append(ghost); ghost.animate([{ opacity: 1 }, { opacity: 0, transform: "translateX(24px)" }], { duration: 180, easing: EASE(), fill: "forwards" }).finished.finally(() => ghost.remove());
    }
    for (const e of box.querySelectorAll(sel)) {
      const a = from.get(named(e)), b = e.getBoundingClientRect(); if (b.bottom < -200 || b.top > innerHeight + 200 || n > 80) continue;
      if (!a) { n++; e.animate([{ opacity: 0, transform: "translateY(-6px)" }, { opacity: 1, transform: "none" }], { duration: 180, easing: EASE() }); continue; }
      const x = a.left - b.left, y = a.top - b.top; if (Math.abs(x) + Math.abs(y) < 1) continue; n++; if (a.tilt) { e.style.zIndex = 5; setTimeout(() => { e.style.zIndex = ""; }, 260); }
      e.animate([{ transform: `translate(${x}px, ${y}px) rotate(${a.tilt}deg)` }, { transform: "none" }], { duration: 240, easing: EASE() });
    }
  }
  /* A finger on a row: to the right and to the left each do one thing, and holding it opens its menu. */
  function swipe(list, sel, { right, left, hold }) {
    let s = null;
    const end = () => { if (!s) return; clearTimeout(s.t); s.el.style.transform = ""; delete s.el.dataset.swipe; s = null; };
    const mute = () => { const block = (e) => { e.preventDefault(); e.stopPropagation(); }; list.addEventListener("click", block, { capture: true, once: true }); setTimeout(() => list.removeEventListener("click", block, true), 350); };
    list.addEventListener("pointerdown", (e) => { const el = e.pointerType === "touch" && e.isPrimary && !e.target.closest("input, .more") && e.target.closest(sel); if (!el) return; end(); s = { el, x: e.clientX, y: e.clientY, dx: 0, on: false, held: false }; s.t = setTimeout(() => { if (s && !s.on) { s.held = true; hold?.(s.el); } }, 500); });
    list.addEventListener("pointermove", (e) => {
      if (!s || e.pointerType !== "touch" || s.held) return; const dx = e.clientX - s.x, dy = e.clientY - s.y;
      if (!s.on) { if (Math.abs(dy) > 10) return end(); if (Math.abs(dx) < 12 || Math.abs(dx) < Math.abs(dy) * 1.5) return; s.on = true; clearTimeout(s.t); }
      s.dx = dx; s.el.style.transform = `translateX(${Math.max(-120, Math.min(120, dx))}px)`; s.el.dataset.swipe = dx > 72 ? "right" : dx < -72 ? "left" : dx > 0 ? "r" : "l";
    });
    list.addEventListener("pointerup", () => { if (!s) return; const { el, on, dx, held } = s; end(); if (on || held) mute(); if (on && dx > 72) right?.(el); else if (on && dx < -72) left?.(el); });
    list.addEventListener("pointercancel", end); list.addEventListener("contextmenu", end);
  }
  let going = null, slow = false;   /* slow: a movement did not end in time on this device. From then on pages change without one */
  function go(change, way = "") {
    going?.skipTransition(); if (slow || !doc.startViewTransition || calm() || doc.hidden) { change(); return Promise.resolve(); }
    doc.documentElement.dataset.go = way; const t = going = doc.startViewTransition(change), late = setTimeout(() => { slow = true; t.skipTransition(); }, 900);
    t.ready.then(() => { t.here = true; }, () => {}); t.finished.finally(() => { clearTimeout(late); if (going === t) { going = null; delete doc.documentElement.dataset.go; } }).catch(() => {}); return t.updateCallbackDone.catch(() => {});
  }
  /* While a page moves in, the browser gives a press to nobody. What is seen can be pressed: the movement ends there, and the press goes to what is under it. */
  let meant = null;
  const root = doc.documentElement, under = (e) => { const el = doc.elementFromPoint(e.clientX, e.clientY); return el === root ? null : el; }, whole = (el) => el?.closest("a, button, label, summary, input, select, textarea, [role], [tabindex]") || el;
  addEventListener("pointerdown", (e) => {
    if (!e.isTrusted) return; meant = null; if (!going?.here || e.target !== root) return; going.skipTransition(); if (!(meant = under(e))) return;
    e.stopImmediatePropagation(); meant.dispatchEvent(new PointerEvent("pointerdown", e));
  }, true);
  addEventListener("click", (e) => {
    const el = meant; meant = null; if (!el || e.target !== root || whole(under(e)) !== whole(el)) return;   /* a finger lands right by itself, and somebody may let go elsewhere */
    e.stopImmediatePropagation(); whole(el).focus?.({ preventScroll: true }); el.dispatchEvent(new MouseEvent("click", e));
  }, true);

  /* A figure that changed runs to its new value. The first time, and when nothing changed, it is just there. */
  const SEEN = new Map();
  function tally(el, key, text) {
    const was = SEEN.get(key), part = (t) => /^(\D*?)(-?[\d,]+(?:\.\d+)?)(\D*)$/.exec(t || ""), a = part(was), b = part(text); SEEN.set(key, text); el.textContent = text;
    if (!a || !b || was === text || a[1] !== b[1] || calm() || doc.hidden) return el;
    const n = (t) => Number(t.replace(/,/g, "")), from = n(a[2]), to = n(b[2]), dp = (b[2].split(".")[1] || "").length, t0 = performance.now(), say = (v) => b[1] + v.toLocaleString("en-GB", { minimumFractionDigits: dp, maximumFractionDigits: dp }) + b[3];
    el.setAttribute("aria-label", text); const step = (now) => { const k = Math.min(1, (now - t0) / 480), e = 1 - (1 - k) ** 3; if (k < 1) { el.textContent = say(from + (to - from) * e); requestAnimationFrame(step); } else { el.textContent = text; el.removeAttribute("aria-label"); } }; requestAnimationFrame(step); return el;
  }

  /* ---- what Netie has ready ---- */
  let cards = [];
  /* Home that is on screen is drawn again. Home that is still coming in is waited for, and drawn again only when it came without them. */
  function tellHome(tries = 0) {
    if (typeof Co === "undefined") return; if (Co.route().page !== "today") { Co.count(); return; }   /* the number beside Home counts them too */
    const page = doc.querySelector("#page .page--today");
    if (!page) { if (tries < 60) setTimeout(tellHome, 250, tries + 1); return; }
    if (!tries || cards.some((c) => !page.querySelector(`[data-id="${CSS.escape("n" + c.id)}"]`))) Co.refresh();
  }
  function ready(list) { ready.heard = true; const was = cards.map((c) => c.id + c.title).join(); cards = (list || []).filter((c) => c && c.title); if (was !== cards.map((c) => c.id + c.title).join()) tellHome(); if (cards.length) state("ready"); else if (mood === "ready") state("still"); }
  function slide(p) {
    if (p?.kind === "image") return h("img", { src: p.src, alt: p.alt || "" });
    const el = h("div", { class: "slide" }, p?.title && h("b", {}, p.title));
    if (p?.kind === "slide" && p.points?.length) {
      const top = Math.max(...p.points.map((x) => Number(x.value) || 0), 1), n = p.points.length, w = 300 / n, g = svg("svg", { viewBox: "0 0 300 104", preserveAspectRatio: "none", "aria-hidden": "true" });
      p.points.forEach((x, i) => { const t = Math.max(2, (Number(x.value) || 0) / top * 100); g.append(svg("rect", { x: i * w + w * .14, y: 102 - t, width: w * .72, height: t, fill: i === n - 1 ? "#0d6b5c" : "#9cc4bb" })); }); g.append(svg("rect", { x: 0, y: 102.5, width: 300, height: 1, fill: "#55655f" })); el.append(g);
    } else if (p?.kind === "rows") el.append(h("table", {}, h("thead", {}, h("tr", {}, p.columns.slice(0, 4).map((c) => h("th", {}, c)))), h("tbody", {}, p.rows.slice(0, 5).map((r) => h("tr", {}, r.slice(0, 4).map((v) => h("td", {}, v ?? ""))))))); else if (p?.text) el.append(h("p", {}, String(p.text).slice(0, 420)));
    if (p?.note) el.append(h("small", { style: "margin-top:auto" }, p.note)); return el;
  }
  /* What Netie has ready, as things in the one list on Home. Nothing happens to a draft until one of the three answers is pressed. */
  ready.items = () => cards.map((c) => ({ id: "n" + c.id, ref: "card/" + c.id, order: 2, who: () => face("ready", { size: 30 }), title: c.title, line: "Netie has this ready", open: c.to || "messages/netie", view: (el) => draft(el, c) }));
  function draft(el, c) {
    const drop = async (run, words) => { await Co.act(async () => { await run?.(); cards = cards.filter((x) => x !== c); if (!cards.length) state("still"); if (words) Co.said(words); await Co.refresh(); }); };
    const say = h("textarea", { rows: 1, class: "input", "aria-label": "What to change", "data-k": "hero-say", placeholder: "Such as: shorter titles, RM first", maxlength: 2000, onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); e.target.form.requestSubmit(); } } });
    const form = h("form", { class: "note-in", hidden: true, onsubmit: (e) => { e.preventDefault(); const t = say.value.trim(); if (t) drop(() => c.change?.(t), "Netie is changing it"); } }, say, h("button", { type: "submit", class: "btn btn--main" }, "Send"));
    Co.add(el, [h("div", { class: "hero" }, c.open ? h("button", { type: "button", class: "hero__pic", "aria-label": "Open " + c.title, onclick: () => Co.act(c.open) }, slide(c.picture)) : h("div", { class: "hero__pic" }, slide(c.picture)),
      h("div", { class: "hero__say" }, h("h2", {}, c.title), c.why && h("p", {}, c.why), (c.basis || c.learned) && h("p", { class: "mute" }, [c.basis && "Based on " + c.basis + ".", c.learned].filter(Boolean).join(" ")),
        h("div", { class: "acts" }, h("button", { type: "button", class: "btn btn--main", onclick: () => drop(c.good, "Kept. The next one will be like this.") }, "Good"), h("button", { type: "button", class: "btn", "aria-expanded": "false", onclick: (e) => { form.hidden = !form.hidden; e.currentTarget.setAttribute("aria-expanded", String(!form.hidden)); if (!form.hidden) say.focus(); } }, "Change something"), h("button", { type: "button", class: "btn btn--quiet", onclick: () => drop(c.not, "Put away. Nothing was kept.") }, "Not this")), form))]);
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
    input.addEventListener("keydown", (e) => { e.stopPropagation(); if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); end(true); } else if (e.key === "Escape") { e.preventDefault(); end(false); } }); input.addEventListener("blur", () => end(true)); input.addEventListener("click", (e) => { e.preventDefault(); e.stopPropagation(); });
    el.replaceChildren(input); input.focus(); if (type === "text") input.select(); else try { input.showPicker(); } catch { /* the field itself is enough */ }
  }

  /* ---- keys, the command bar and places for other parts ---- */
  const KEYS = [], COMMANDS = [], SLOTS = new Map();
  /* A later key with the same keys in the same place takes the place of the earlier one, in the list and on the keyboard. */
  const key = (keys, text, run, where = "Everywhere") => { const i = KEYS.findIndex((k) => k.keys === keys && k.where === where), k = { keys, text, run, where }; if (i >= 0) KEYS[i] = k; else KEYS.push(k); };
  const command = (fn) => { COMMANDS.push(fn); };
  const slot = (name, fn) => { if (fn) { SLOTS.set(name, fn); return null; } return SLOTS.get(name); };
  const NEEDS = new Map(), needs = (name, fn) => { NEEDS.set(name, fn); };
  /* A second page beside this one. It is the same app in a frame of its own, so each side keeps its place, its keys and its undo. */
  const inside = globalThis.self !== globalThis.top;
  function beside(to) {
    if (inside) { globalThis.top.Look.beside(to); return true; } if (innerWidth < 1280) return false;
    let el = $("beside"); const src = "/app?beside#/" + to;
    if (el) el.querySelector("iframe").contentWindow.location.replace(src);
    else {
      const frame = h("iframe", { src, title: "The page beside" }), close = () => { doc.body.classList.remove("has-beside"); el.remove(); $("page").focus({ preventScroll: true }); };
      el = h("aside", { id: "beside", class: "beside", "aria-label": "Beside" }, h("header", {}, h("button", { type: "button", class: "icon", title: "Open it in full", "aria-label": "Open it in full", onclick: () => { const at = frame.contentWindow.location.hash; close(); location.hash = at; } }, icon("open")), h("button", { type: "button", class: "icon", title: "Close (Esc)", "aria-label": "Close the page beside", onclick: close }, icon("close"))), frame);
      dock.close(); doc.body.append(el); doc.body.classList.add("has-beside"); el.close = close;
    }
    return true;
  }
  function showKeys() {
    const by = new Map(); for (const k of KEYS) by.set(k.where, [...(by.get(k.where) || []), k]);
    const s = sheet({ title: "Keys", wide: true, body: h("div", { class: "keys" }, [...by].map(([w, ks]) => h("section", {}, h("h3", {}, w), h("dl", {}, ks.map((k) => h("div", {}, h("dt", {}, k.keys.split(" ").map((x) => h("kbd", { class: "cap" }, x))), h("dd", {}, k.text))))))), actions: [Co.btn("Close", () => s.close())] });
  }

  /* ---- the dock ---- */
  const dock = { isOpen: false, now: { page: "", id: "", title: "", kind: "", name: "" } }; let fill = null, part = null, first = "", own = false;
  function build() {
    const root = $("dock"); if (!root || part || !fill) return; root.replaceChildren(); const body = h("div", { class: "dock__in" }); root.append(body); part = fill(body, dock) || {}; part.context?.(dock.now);
  }
  /* Filled anew while it stands open, it goes on where it was: what is in it is read again, and half a sentence stays in the box. */
  dock.mount = (fn) => {
    const was = dock.isOpen ? part : null, words = was?.field?.value || "", held = !!was && doc.activeElement === (was.field || $("dock")); was?.closed?.(); fill = fn; part = null; own = fn !== plainDock; if (!dock.isOpen) return;
    build(); part?.opened?.(); if (words) part?.ask?.(words); else if (held) part?.field?.focus({ preventScroll: true });
  };
  dock.open = (text) => {
    const root = $("dock"); if (!root) return; if (!dock.isOpen) { dock.isOpen = true; first = doc.activeElement?.id || ""; build(); root.hidden = false; root.getBoundingClientRect(); doc.body.classList.add("has-dock"); }
    $("dockBtn")?.setAttribute("aria-expanded", "true"); remember("1"); part?.opened?.(); if (text !== undefined) part?.ask?.(text); else (part?.field || [...root.querySelectorAll("textarea,input")].find((x) => x.offsetParent))?.focus({ preventScroll: true });
    if (!root.contains(doc.activeElement)) { root.tabIndex = -1; root.focus({ preventScroll: true }); } // so that Escape and Tab start from here
  };
  /* A file to go with what is typed next. Only a dock that takes files has it. */
  dock.attach = (file) => part?.attach?.(file);
  dock.close = () => { const root = $("dock"); if (!root || !dock.isOpen) return; dock.isOpen = false; const inside = root.contains(doc.activeElement); doc.body.classList.remove("has-dock"); $("dockBtn")?.setAttribute("aria-expanded", "false"); remember("0"); part?.closed?.(); setTimeout(() => { if (!dock.isOpen) root.hidden = true; }, calm() ? 0 : 230); if (inside) ($(first) || $("page"))?.focus({ preventScroll: true }); };
  dock.toggle = () => dock.isOpen ? dock.close() : dock.open();
  const remember = (v) => { try { localStorage.setItem("netie:dock", v); } catch { /* private window */ } };
  function context(c) { Object.assign(dock.now, { kind: "", name: "" }, c); part?.context?.(dock.now); }
  /* Called by company.js when a page is about to show. */
  function arrive(page, id, title) { shut?.(false); Object.assign(dock.now, { page, id, title, kind: "", name: "" }); part?.context?.(dock.now); doc.body.classList.toggle("has-next", page === "today" || (page === "jobs" && !!id)); }

  /* ---- a finger on a phone. From the left edge to the right is back; down at the top of a page reads it again ---- */
  const finger = { EDGE: 24, BACK: 80, PULL: 72 };
  function fingers() {
    let t = null; const page = $("page"); if (!page) return;
    const pull = h("div", { class: "pull", "aria-hidden": "true" }, icon("down")), edge = h("div", { class: "edge", "aria-hidden": "true" }, icon("back")); doc.body.append(pull, edge);
    const reset = () => { pull.style.transform = edge.style.transform = ""; pull.classList.remove("is-on", "is-far"); edge.classList.remove("is-on", "is-far"); t = null; };
    addEventListener("touchstart", (e) => {
      if (e.touches.length !== 1 || doc.querySelector("dialog[open], .menu")) { t = null; return; } const p = e.touches[0], x = p.clientX, y = p.clientY;
      const top = page.contains(e.target) && page.scrollTop <= 0 && !e.target.closest("textarea, input, .board__lanes, [data-swipe], .r--pick");
      t = { x, y, dx: 0, dy: 0, back: x <= finger.EDGE && !e.target.closest("input, textarea"), top, way: "" };
    }, { passive: true });
    addEventListener("touchmove", (e) => {
      if (!t) return; const p = e.touches[0]; t.dx = p.clientX - t.x; t.dy = p.clientY - t.y;
      if (!t.way) { if (Math.abs(t.dx) < 8 && Math.abs(t.dy) < 8) return; t.way = t.back && t.dx > Math.abs(t.dy) ? "back" : t.top && t.dy > Math.abs(t.dx) && page.scrollTop <= 0 ? "pull" : "none"; }
      if (t.way === "back") { const d = Math.min(t.dx, 120); edge.classList.add("is-on"); edge.classList.toggle("is-far", t.dx > finger.BACK); edge.style.transform = `translateX(${d * .5}px)`; }
      else if (t.way === "pull") { const d = Math.min(t.dy, 120); pull.classList.add("is-on"); pull.classList.toggle("is-far", t.dy > finger.PULL); pull.style.transform = `translateY(${d * .6}px) rotate(${t.dy > finger.PULL ? 180 : 0}deg)`; }
    }, { passive: true });
    addEventListener("touchend", () => {
      if (!t) return; const { way, dx, dy } = t; reset();
      if (way === "back" && dx > finger.BACK) { const up = $("barBack"); if (history.length > 1) history.back(); else if (up && !up.hidden) location.hash = up.getAttribute("href"); }
      else if (way === "pull" && dy > finger.PULL && typeof Co !== "undefined") Co.refresh();
    }, { passive: true });
    addEventListener("touchcancel", reset, { passive: true });
  }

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
  const NEWS = new Set();
  function helpers(bots) { for (const f of NEWS) f(bots); if (!own && mood !== "listening") state(bots.some((b) => b.busy) ? "thinking" : bots.some((b) => b.needs_you) ? "ready" : "still"); }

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
    if ($("dockBtn")) $("dockBtn").onclick = dock.toggle; if (inside) { doc.body.classList.add("is-inside"); return; }
    fingers();
    let was = ""; try { was = localStorage.getItem("netie:dock"); } catch { /* private window */ } if (was === "1" && innerWidth >= 1280) { const at = doc.activeElement; dock.open(); at?.focus?.({ preventScroll: true }); if (at === doc.body) doc.activeElement?.blur(); }
  }
  return { face, who, faceOf, state, icon, needs, NEEDS, beside, inside, news: (fn) => { NEWS.add(fn); return () => NEWS.delete(fn); }, CUT, PAINT, hash, menu, onMenu, sheet, toast, skeleton, move, swipe, go, picks, edit, key, command, slot, ready, tally, context, dock, arrive, helpers, standIn, showKeys, calm, start, finger, KEYS, COMMANDS, ICONS, get mood() { return mood; } };
})();

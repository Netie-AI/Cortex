"use strict";
/* Films: a script with a running clock. Left, one line for each picture. Right, the screen: what the picture in hand
   will look like, then the film itself with what the check found, each fault at its second on the time line.
   The words are saved while they are typed. The server times them, checks them and says what stops them. */
(() => {
  const { h, btn, api } = Co;
  const enc = encodeURIComponent, STATE = { draft: "Not made yet", making: "Being made", done: "Ready", held: "Did not pass its check", failed: "Did not work out", stopped: "Stopped", unknown: "Not known how far it got" };
  const SHAPES = { "16:9": "Wide", "9:16": "Tall", "1:1": "Square" }, WHERE = { "16:9": "Screens and email", "9:16": "Phones", "1:1": "Either" };
  Look.ICONS.films = "M4 6.5h16v11H4zM8 6.5v11M16 6.5v11M4 10h4M4 14h4M16 10h4M16 14h4"; Look.ICONS.play = "M8 5.5v13l10.5-6.5z"; Look.ICONS.pause = "M8.5 6v12M15.5 6v12"; Look.ICONS.sound = "M5 10v4h3l4 3.5v-11L8 10zM15.5 9.5a4 4 0 0 1 0 5M17.8 7.4a7 7 0 0 1 0 9.2"; Look.ICONS.up = "M12 19V6M7 10.5L12 5.5l5 5"; Look.ICONS.low = "M12 5v13M7 13.5l5 5 5-5";
  const t = (s) => { const n = Math.max(0, Math.round(s || 0)); return `${Math.floor(n / 60)}:${String(n % 60).padStart(2, "0")}`; };
  const mb = (n) => (n / 1e6).toFixed(1) + " MB";
  const ratio = (s) => s.replace(":", " / ");
  let known = null; const facts = async () => known ??= await api("/film/shapes");
  let brand = null; const colours = async () => brand ??= await api("/outputs/brand").catch(() => ({ name: "", colors: [], logo: "" }));

  /* ---- one sound at a time, on any button ---- */
  const player = new Audio(); let playing = null;
  function hush() { player.pause(); playing?.(false); playing = null; }
  player.addEventListener("ended", hush);
  function speaker(label, where, text = "") {
    const face = h("span", { class: "fm-say__i" }, Look.icon("play")), b = h("button", { type: "button", class: text ? "btn btn--small" : "icon fm-say", "aria-label": label, title: label, onclick: async () => {
      if (b.classList.contains("is-on")) return hush();
      hush(); b.classList.add("is-wait"); const mark = (on) => { b.classList.toggle("is-on", on); face.replaceChildren(Look.icon(on ? "pause" : "play")); }; playing = mark;
      try { const from = where(), res = await fetch(from); if (!res.ok) { const d = (await res.json().catch(() => ({}))).detail; throw new Error(d?.message || "That could not be read out."); } await res.arrayBuffer(); if (playing !== mark) return; player.src = from;   /* by its address: the page may play nothing else */ await player.play(); mark(true); }
      catch (e) { hush(); Co.said(e.name === "NotAllowedError" ? "This browser did not let the sound start. Press once more." : e.message); } finally { b.classList.remove("is-wait"); }
    } }, face, text); return b;
  }

  /* ---- the pictures of a scene, before the film is made ---- */
  function slideImg(src, none) { const img = h("img", { src, alt: "", loading: "lazy", class: "is-wait" }); img.addEventListener("load", () => img.classList.remove("is-wait")); img.addEventListener("error", () => img.replaceWith(h("b", { class: "fm-pic__n" }, none))); return img; }
  const ground = () => (brand?.colors || [])[0] || "#1D3A46";
  function face(f, s, big) {
    const el = h("div", { class: "fm-pic fm-pic--" + s.kind, style: `aspect-ratio:${ratio(f.shape)}` });
    if (s.kind === "slide") el.append(slideImg(`/crew/outputs/files/${f.deck?.id}/picture?n=${s.slide}`, "Slide " + (s.slide + 1)));
    else if (s.kind === "clip" || s.kind === "picture") { const c = f.clips.find((x) => x.id === s.clip); if (c) el.append(big && s.kind === "clip" ? h("video", { src: `${c.url}#t=${s.start}`, muted: true, playsinline: true, preload: "metadata", poster: c.url + "?small=true" }) : h("img", { src: c.url + "?small=true", alt: "", loading: "lazy" })); if (s.title && big) el.append(h("p", { class: "fm-pic__top" }, s.title)); }
    else { el.style.background = ground(); el.append(h("div", { class: "fm-card" }, s.small && h("small", {}, s.small), h("b", { class: s.large.length > 14 ? "" : "is-big" }, s.large || (big ? "Words for this card" : "")))); }
    return el;
  }

  /* ================= the shelf: every film, in its own shape ================= */
  function print(f) {
    const pic = f.still ? h("img", { src: `/crew/film/${f.id}/still`, alt: "", loading: "lazy" }) : h("span", { class: "fm-print__none" }, Look.icon("films"));
    const [w, high] = f.shape.split(":").map(Number);
    return h("li", { class: "fm-print", "data-k": f.id, "data-s": f.state, style: `--q:${(w / high).toFixed(4)}` }, h("a", { href: "#/films/" + f.id, "data-row": "" }, h("span", { class: "fm-print__pic", }, pic, f.state === "done" && f.kind !== "picture" && h("i", {}, t(f.seconds))), h("b", {}, f.title),
      h("small", { class: ["held", "failed", "unknown"].includes(f.state) ? "is-bad" : f.state === "making" ? "is-on" : null }, f.progress ? f.progress.said : f.kind === "picture" ? "A picture" : STATE[f.state], f.private && ", only you")));
  }
  async function shelf(el) {
    const [got] = await Promise.all([api("/film" + Co.qs({ limit: 60 })), colours()]), list = h("ul", { class: "fm-shelf", role: "list" }, got.items.map(print));
    Co.add(el, [Co.head("Films", "Short, spoken, and checked before anybody sees them", btn("One each weekday", () => Co.act(week)), Co.link("New film", "#/films/new", "btn btn--main"))]);
    if (got.can_draw) el.append(h("p", { class: "fm-note" }, got.can_draw));
    if (!got.voices.ready) el.append(h("p", { class: "fm-novoice" }, `${got.voices.why} Films have their words on the screen, timed to be read, and no sound. `, h("span", {}, got.voices.how)));
    if (!got.items.length) { el.append(Co.empty("No films yet", "Choose slides you made, or drop clips from your phone. Pick a story, write a line for each picture, and hear it read before you make it.", Co.link("New film", "#/films/new", "btn btn--main"))); return; }
    el.append(list);
    if (got.total > got.items.length) { const more = btn("Show more", () => Co.act(async () => { const next = await api("/film" + Co.qs({ limit: 60, offset: list.children.length })); list.append(...next.items.map(print)); if (list.children.length >= next.total) more.remove(); })); el.append(h("p", { class: "fm-more" }, more, h("span", { class: "mute" }, `${got.total.toLocaleString("en-GB")} films`))); }
    if (got.items.some((f) => f.state === "making")) again(el, 2500);
  }
  function again(el, ms) { setTimeout(() => { if (el.isConnected && !document.hidden && Co.route().page === "films" && !Co.route().id) Co.refresh(); else if (el.isConnected) again(el, ms); }, ms); }

  /* one draft for each weekday */
  async function week() {
    const [{ days }, k, { voices }] = await Promise.all([api("/film/series"), facts(), api("/film" + Co.qs({ limit: 1 }))]);
    const pick = (label, value, pairs, on) => h("select", { class: "input", "aria-label": label, onchange: (e) => on(e.target.value) }, pairs.map(([v, n]) => h("option", { value: v, selected: v === value }, n)));
    const rows = days.map((d) => h("li", { class: d.on ? "is-on" : null }, h("input", { type: "checkbox", class: "flip", role: "switch", checked: d.on, "aria-label": `A draft every ${d.name}`, onchange: (e) => { d.on = e.target.checked; e.target.closest("li").classList.toggle("is-on", d.on); } }), h("b", {}, d.name),
      h("input", { class: "input", value: d.theme, maxlength: 90, placeholder: "What this day is about", "aria-label": `What ${d.name} is about`, oninput: (e) => { d.theme = e.target.value; } }), pick(`Story on ${d.name}`, d.story, k.stories.filter((s) => s.from !== "clips").map((s) => [s.id, s.name]), (v) => { d.story = v; }), pick(`Film or picture on ${d.name}`, `${d.kind} ${d.shape}`, [["film 9:16", "Tall film"], ["film 1:1", "Square film"], ["film 16:9", "Wide film"], ["picture 1:1", "Square picture"], ["picture 9:16", "Tall picture"]], (v) => { [d.kind, d.shape] = v.split(" "); })));
    const err = h("p", { class: "err", role: "alert" }), box = Look.sheet({ title: "One each weekday", wide: true, body: [h("p", { class: "mute" }, "From seven in the morning Netie makes one draft for that day, from your newest slides, and only from slides without customers' names or debts. It waits on this page. You look at it and you post it."), h("ul", { class: "fm-week", role: "list" }, rows), !voices.ready && h("p", { class: "mute small" }, voices.why), err],
      actions: [btn("Cancel", () => box.close()), btn("Save", async () => { try { await api("/film/series", { method: "PUT", json: { days } }); box.close(); Co.said("Saved"); } catch (e) { err.textContent = e.message; } }, { class: "btn--main" })] });
  }

  /* ================= a new film: what it is made of, and its story ================= */
  async function fresh(el) {
    const [k, { items: decks }, got] = await Promise.all([facts(), api("/film/decks"), api("/film" + Co.qs({ limit: 1 })), colours()]);
    const N = { from: decks.length ? "slides" : "clips", deck: decks[0], picks: new Set(decks[0]?.picks || []), files: [], story: decks.length ? "question" : "object", shape: "16:9", mine: false };
    const src = h("div", { class: "fm-src" }), tales = h("div", { class: "fm-tales", role: "radiogroup", "aria-label": "Story" }), shapes = h("div", { class: "fm-shapes", role: "radiogroup", "aria-label": "Shape" }), err = h("p", { class: "err", role: "alert" }), go = btn("Write it", make, { class: "btn--main" }), sum = h("p", { class: "mute fm-sum" });
    const radio = (on, press, ...kids) => h("button", { type: "button", role: "radio", "aria-checked": String(on), tabindex: on ? "0" : "-1", onclick: press }, kids);
    const arrows = (e) => { const all = [...e.currentTarget.querySelectorAll('[role="radio"]')], i = all.indexOf(document.activeElement), by = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[e.key]; if (i < 0 || !by) return; e.preventDefault(); const box = e.currentTarget, to = (i + by + all.length) % all.length; all[to].click(); box.querySelectorAll('[role="radio"]')[to]?.focus(); };
    tales.addEventListener("keydown", arrows); shapes.addEventListener("keydown", arrows);
    function drawTales() { tales.replaceChildren(...k.stories.map((s) => { const no = s.from === "slides" && N.from === "clips"; const b = radio(N.story === s.id, () => { N.story = s.id; drawTales(); }, h("b", {}, s.name), h("span", {}, s.about), h("ol", { "aria-hidden": "true" }, s.beats.map((x) => h("li", {}, x)))); b.disabled = no; if (s.from === "clips" && N.from === "slides") b.classList.add("is-less"); return b; })); }
    function drawShapes() { shapes.replaceChildren(...k.shapes.map((s) => radio(N.shape === s, () => { N.shape = s; drawShapes(); }, h("i", { style: `aspect-ratio:${ratio(s)}` }), h("b", {}, SHAPES[s]), h("small", {}, WHERE[s])))); }
    function drawSum() { const n = N.from === "slides" ? N.picks.size : N.files.length; go.disabled = !n; sum.textContent = n ? `${Co.some(n, N.from === "slides" ? "slide" : "clip or picture", N.from === "slides" ? "slides" : "clips and pictures")}, and a card at the end` : N.from === "slides" ? "Choose at least one slide." : "Add at least one clip or picture."; }
    function drawSrc() {
      const kids = [];
      if (N.from === "slides") {
        if (!decks.length) kids.push(h("p", { class: "mute" }, "There are no slides yet. Make slides first, on the Numbers page or by asking Netie. Or use your own clips."));
        else {
          kids.push(h("label", { class: "fm-deck" }, h("span", { class: "sr" }, "Which slides"), h("select", { class: "input", onchange: (e) => { N.deck = decks.find((d) => d.id === e.target.value); N.picks = new Set(N.deck.picks); drawSrc(); } }, decks.map((d) => h("option", { value: d.id, selected: d === N.deck }, d.name.replace(/\.pptx$/, ""))))));
          kids.push(h("ul", { class: "fm-slides", role: "list" }, N.deck.slides.filter((s) => !s.why).map((s) => { const on = N.picks.has(s.n), img = slideImg(`${N.deck.picture}?n=${s.n}`, "No picture");
            return h("li", {}, h("button", { type: "button", "aria-pressed": String(on), onclick: (e) => { if (N.picks.has(s.n)) N.picks.delete(s.n); else N.picks.add(s.n); e.currentTarget.setAttribute("aria-pressed", String(N.picks.has(s.n))); drawSum(); } }, h("span", { class: "fm-slides__pic" }, img, h("i", { class: "fm-tick" }, Look.icon("check"))), h("span", { class: "fm-slides__t" }, s.title), s.inside && h("small", {}, "Names customers, debts or costs. For your own people."))); })));
        }
      } else {
        const inp = h("input", { type: "file", accept: "video/mp4,video/quicktime,video/webm,image/jpeg,image/png", multiple: true, hidden: true, onchange: () => { put(inp.files); inp.value = ""; } });
        const put = (list) => { N.files.push(...[...list].slice(0, 14 - N.files.length)); drawSrc(); };
        const zone = h("div", { class: "drop fm-drop", ondragover: (e) => { e.preventDefault(); zone.classList.add("is-over"); }, ondragleave: () => zone.classList.remove("is-over"), ondrop: (e) => { e.preventDefault(); zone.classList.remove("is-over"); put(e.dataTransfer.files); } }, h("p", {}, h("b", {}, "Drop clips and pictures here")), h("p", { class: "mute small" }, "MP4, MOV, WebM, JPEG or PNG, up to 400 MB each. The first is the first scene. Your own files stay as they are."), btn("Choose files", () => inp.click()), inp);
        kids.push(zone, N.files.length > 0 && h("ol", { class: "fm-files" }, N.files.map((f, i) => h("li", {}, h("span", {}, f.name), h("small", { class: "mute" }, mb(f.size)), h("button", { type: "button", class: "icon", "aria-label": `Take ${f.name} out`, onclick: () => { N.files.splice(i, 1); drawSrc(); } }, Look.icon("close"))))));
      }
      src.replaceChildren(...kids.filter(Boolean)); drawSum();
    }
    const from = h("div", { class: "switch fm-from", role: "group", "aria-label": "What it is made of" }, [["slides", "Slides you made"], ["clips", "Your own clips"]].map(([v, n]) => h("a", { href: "#", role: "button", "aria-current": N.from === v ? "true" : null, onclick: (e) => { e.preventDefault(); N.from = v; from.querySelectorAll("a").forEach((a) => a.toggleAttribute("aria-current", a === e.currentTarget)); from.querySelectorAll("a[aria-current]").forEach((a) => a.setAttribute("aria-current", "true")); if (v === "clips" && N.story === "number") N.story = "object"; N.story = v === "clips" && N.story === "question" ? "object" : v === "slides" && ["object", "customer"].includes(N.story) ? "question" : N.story; drawTales(); drawSrc(); } }, n)));
    async function make() {
      go.disabled = true; err.textContent = ""; let id = "";
      try {
        const f = await api("/film", { json: { story: N.story, shape: N.shape, private: N.mine, ...(N.from === "slides" ? { deck: N.deck.id, slides: [...N.picks].sort((a, b) => a - b) } : {}) } }); id = f.id;
        const bad = [];
        for (const [i, file] of (N.from === "clips" ? N.files : []).entries()) { sum.textContent = `Bringing in ${i + 1} of ${N.files.length}: ${file.name}`; try { await bring(id, file); } catch (e) { bad.push(`${file.name}: ${e.message}`); } }
        if (bad.length && bad.length === N.files.length) { await api("/film/" + id, { method: "DELETE" }).catch(() => {}); throw new Error(bad.join(" ")); }
        if (bad.length) Co.said(bad.join(" "));
        Co.go("films/" + id);
      } catch (e) { err.textContent = e.message; drawSum(); go.disabled = false; }
    }
    drawTales(); drawShapes(); drawSrc();
    Co.add(el, [Co.head("New film", "Three choices, then you write"), h("div", { class: "fm-new" }, h("section", { class: "fm-new__a" }, h("h2", {}, "What it is made of"), from, src), h("section", { class: "fm-new__b" }, h("h2", {}, "The story"), tales, h("h2", {}, "The shape"), shapes)),
      h("div", { class: "fm-go" }, h("div", {}, sum, err), got.many && h("label", { class: "fm-mine" }, h("input", { type: "checkbox", class: "flip", role: "switch", onchange: (e) => { N.mine = e.target.checked; } }), "Only I can see it"), go)]);
  }
  const bring = (id, file) => api(`/film/${id}/clip?filename=${enc(file.name)}`, { method: "POST", headers: { "content-type": "application/octet-stream" }, body: file });

  /* ================= one film ================= */
  let E = null;   /* the film on the page: {f, el, cur, rows, save...} */
  async function open(el, id) {
    const [f] = await Promise.all([api("/film/" + enc(id)), facts(), colours()]);
    if (E) E.over = true; hush();
    E = { f, id, cur: 0, rows: [], over: false, script: h("ol", { class: "fm-script" }), screen: h("div", { class: "fm-screen" }), side: h("div", { class: "fm-side" }), line: h("div", { class: "fm-line" }), clock: h("span", { class: "fm-clock" }), saved: h("span", { class: "fm-saved mute", role: "status" }) };
    const title = h("h1", { class: "fm-title", "data-record": id }, h("button", { type: "button", class: "plain name", title: "Change the name", onclick: (e) => Look.edit(e.currentTarget, { value: E.f.title, save: (v) => push({ title: v }) }) }, f.title));
    const more = h("button", { type: "button", class: "icon", "aria-label": "More", "aria-haspopup": "menu", onclick: (e) => Look.menu(e.currentTarget, [{ text: "Add a card with words", icon: "plus", off: busy(), run: () => addScene({ kind: "title", large: "", small: "", line: "" }) }, E.f.deck && { text: "Add a slide", icon: "docs", off: busy(), run: pickSlide }, { text: "Add clips or pictures", icon: "films", off: busy(), run: pickFiles }, "-", E.f.still && { text: "Save its picture", icon: "down", run: () => { location.href = `/crew/film/${id}/still?save=true`; } }, { text: "Delete this film", icon: "bin", bad: true, off: busy(), run: gone }]) }, Look.icon("more"));
    Co.add(el, [h("header", { class: "head" }, h("div", {}, title, h("p", { class: "lead" }, E.clock, E.saved)), h("div", { class: "acts" }, more)), h("div", { class: "fm-desk" }, h("div", { class: "fm-left" }, E.script), h("aside", { class: "fm-right", "aria-label": "The film" }, E.screen, E.line, E.side))]);
    el.addEventListener("dragover", (e) => { if ([...e.dataTransfer.types].includes("Files") && !busy()) { e.preventDefault(); el.classList.add("is-over"); } }); el.addEventListener("dragleave", (e) => { if (!el.contains(e.relatedTarget)) el.classList.remove("is-over"); }); el.addEventListener("drop", (e) => { if (!e.dataTransfer.files.length) return; e.preventDefault(); el.classList.remove("is-over"); addFiles(e.dataTransfer.files); });
    draw(); if (f.state === "making") watch();
  }
  const busy = () => E.f.state === "making";
  function draw() { drawScript(); drawScreen(); drawSide(); tick(); }

  /* ---- saving while writing ---- */
  let wait = 0, sending = null;
  const body = () => ({ version: E.f.version, scenes: E.f.scene.map(({ id, kind, line, large, small, title, role, hint, slide, clip, start, end, keep, fit }) => ({ id, kind, line, large, small, title, role, hint, slide, clip, start, end, keep, fit })) });
  function soon() { clearTimeout(wait); E.saved.textContent = ""; wait = setTimeout(() => push(), 650); }
  async function push(more = {}, again_ = false) {
    clearTimeout(wait); wait = 0; const me = E; if (sending) { await sending.catch(() => {}); if (me !== E) return false; }
    const words = (s) => [s.line, s.large, s.small, s.title].join("|"), was = E.f.scene.map(words);
    sending = api("/film/" + E.id, { method: "PATCH", json: { ...body(), ...more } });
    try {
      const got = await sending; if (me !== E || E.over) return true; const now = E.f.scene.map(words), typed = now.some((w, i) => w !== was[i]);
      if (typed) { got.scene.forEach((s, i) => { for (const k of ["line", "large", "small", "title"]) if (now[i] !== was[i]) s[k] = E.f.scene[i][k]; }); soon(); }
      const same = got.scene.length === E.f.scene.length && got.scene.every((s, i) => s.id === E.f.scene[i].id || !E.f.scene[i].id); E.f = got; E.saved.textContent = "Saved";
      if (same && !again_) { E.rows.forEach((r) => r.tell()); drawSide(); tick(); if (E.view === "scene") drawScreen(); else drawLine(); } else draw();
      return true;
    } catch (e) {
      if (me !== E) return false;
      if (e.status === 409) { Co.said(e.message); const got = await api("/film/" + E.id); E.f = got; draw(); if (busy()) watch(); } else { E.saved.textContent = "Not saved"; Co.said(e.message); }
      return false;
    } finally { sending = null; }
  }

  /* ---- the script ---- */
  const KIND = { title: "Card", slide: "Slide", clip: "Clip", picture: "Picture", end: "Last card" };
  /* A line is as high as its words. Newer browsers do that by themselves; the others are told, also when the page gets another width. */
  const own = globalThis.CSS?.supports?.("field-sizing", "content"), widths = new Map(), sizes = own ? null : new ResizeObserver((all) => { for (const { target: a, contentRect: b } of all) if (b.width && widths.get(a) !== b.width) { widths.set(a, b.width); grow(a); } });
  function grow(a) { if (own) return; a.style.height = "auto"; a.style.height = a.scrollHeight + 2 + "px"; }
  function choose(i, scroll) { if (E.cur === i && !scroll) return; E.cur = i; E.rows.forEach((r, n) => r.el.classList.toggle("is-cur", n === i)); if (E.view !== "film") drawScreen(); drawLine(); if (scroll) E.rows[i]?.el.scrollIntoView({ block: "nearest", behavior: Look.calm() ? "auto" : "smooth" }); }
  function drawScript() {
    const had = E.script.contains(document.activeElement) ? document.activeElement.dataset.k : ""; E.cur = Math.min(E.cur, Math.max(0, E.f.scene.length - 1));
    E.rows = E.f.scene.map(row); E.script.replaceChildren(...E.rows.map((r) => r.el), h("li", { class: "fm-add" }, btn("Add a scene", (e) => Look.menu(e.currentTarget, [E.f.deck && { text: "A slide", icon: "docs", run: pickSlide }, { text: "Clips or pictures", icon: "films", run: pickFiles }, { text: "A card with words", icon: "plus", run: () => addScene({ kind: "title", large: "", small: "", line: "" }) }]), { class: "btn--small", disabled: busy() }), h("span", { class: "mute small" }, "or drop clips anywhere on this page")));
    widths.clear(); sizes?.disconnect(); E.rows.forEach((r) => { r.tell(); r.el.querySelectorAll("textarea").forEach((a) => sizes?.observe(a)); }); if (had) E.script.querySelector(`[data-k="${CSS.escape(had)}"]`)?.focus();
  }
  function row(s, i) {
    const f = E.f, off = busy(), at = h("time", { class: "fm-row__at" }), len = h("span", { class: "fm-row__len" }), bad = h("div", { class: "fm-row__bad", role: "status" }), now = () => E.f.scene[i];
    const field = (key, label, hint, max) => h("input", { class: "fm-in", value: s[key], maxlength: max, placeholder: hint, "aria-label": label, "data-k": s.id + key, disabled: off, oninput: (e) => { now()[key] = e.target.value; soon(); E.view = "scene"; drawScreen(); } });
    const words = h("textarea", { class: "fm-words", rows: 1, maxlength: 400, placeholder: s.hint || "What is said here", "aria-label": `Scene ${i + 1}, what is said`, "data-k": s.id + "line", disabled: off, oninput: (e) => { now().line = e.target.value.replace(/\n/g, " "); grow(e.target); soon(); E.view = "scene"; drawScreen(); }, onkeydown: (e) => { if (e.key === "Enter") { e.preventDefault(); E.script.querySelectorAll(".fm-words")[i + 1]?.focus(); } if (e.altKey && (e.key === "ArrowUp" || e.key === "ArrowDown")) { e.preventDefault(); move(i, e.key === "ArrowUp" ? -1 : 1); } } }); words.value = s.line;
    const clip = s.clip && f.clips.find((c) => c.id === s.clip), menu = (e) => Look.menu(e.currentTarget, [{ text: "Move up", icon: "up", key: "Alt Up", off: i === 0, run: () => move(i, -1) }, { text: "Move down", icon: "low", key: "Alt Down", off: i === E.f.scene.length - 1, run: () => move(i, 1) }, "-", clip && { text: "Fill the whole picture", on: now().fit === "fill", run: () => { now().fit = now().fit === "fill" ? "" : "fill"; push(); } }, clip && { text: "Show all of it", on: now().fit === "whole", run: () => { now().fit = now().fit === "whole" ? "" : "whole"; push(); } }, clip?.sound && { text: "Keep its own sound", on: !!now().keep, run: () => { now().keep = !now().keep; push(); } }, clip && "-", { text: "Take it out", icon: "bin", bad: true, run: () => takeOut(i) }], { title: `Scene ${i + 1}` });
    const pic = h("button", { type: "button", class: "fm-row__pic", "aria-label": `Show scene ${i + 1}`, onclick: () => { E.view = "scene"; choose(i, true); drawScreen(); } }, face(f, s));
    const say = f.speaks.on ? speaker(`Hear scene ${i + 1}`, () => `/crew/film/${E.id}/hear/${i}?v=${E.f.version}`) : null; if (say) say.addEventListener("click", (e) => { if (wait) push(); }, true);
    const el = h("li", { class: "fm-row" + (i === E.cur ? " is-cur" : ""), "data-m": s.id, onfocusin: () => choose(i) }, h("div", { class: "fm-row__t" }, at, len), pic,
      h("div", { class: "fm-row__b" }, h("p", { class: "fm-row__role" }, h("b", {}, s.role || KIND[s.kind]), clip && h("span", {}, clip.name)), (s.kind === "title" || s.kind === "end") && h("div", { class: "fm-pair" }, field("large", `Scene ${i + 1}, large words on the card`, "Large words on the card", 90), field("small", `Scene ${i + 1}, small words above them`, "Small words above", 60)), clip && field("title", `Scene ${i + 1}, title over it`, "A title over it, if you like", 60), words, s.kind === "clip" && cut(s, i, clip), bad),
      h("div", { class: "fm-row__do" }, say, h("button", { type: "button", class: "icon", "aria-label": `More for scene ${i + 1}`, "aria-haspopup": "menu", disabled: off, onclick: menu }, Look.icon("more"))));
    function tell() {
      const x = now(); at.textContent = t(x.starts); len.textContent = `${x.seconds.toFixed(1)} s`; len.title = x.says ? `The words take ${x.says.toFixed(1)} of ${x.seconds.toFixed(1)} seconds` : ""; if (say) say.hidden = !x.line; el.classList.toggle("is-bad", x.wrong.length > 0);
      const key = JSON.stringify([x.wrong, x.guessed, x.ask, E.f.say, E.f.sources]); if (key === bad.dataset.key || bad.contains(document.activeElement)) return; bad.dataset.key = key;
      const note = (label, value, hint, save) => h("label", { class: "fm-ask" }, h("span", {}, label), h("input", { class: "fm-in", value, maxlength: 120, placeholder: hint, onchange: (e) => save(e.target.value.trim()) }));
      bad.replaceChildren(...x.wrong.map((w) => h("p", { class: "fm-wrong" }, w)), ...(x.ask || []).map((n) => note(`${n} is from`, E.f.sources[n] || "", "our price list, 3 December", (v) => push({ sources: { ...E.f.sources, [n]: v } }))),
        ...x.guessed.map((w) => note(`"${w}" sounds like`, E.f.say[w] || "", "as you say it: tem boo soo", (v) => push({ say: { ...E.f.say, [w]: v } }))), ...Object.keys(E.f.say).filter((w) => x.line.toLowerCase().includes(w.toLowerCase()) && !x.guessed.includes(w)).map((w) => note(`"${w}" sounds like`, E.f.say[w], "", (v) => push({ say: { ...E.f.say, [w]: v } }))));
    }
    return { el, tell };
  }
  /* where a clip begins and ends */
  function cut(s, i, clip) {
    const out = h("output", {}), max = clip?.seconds || 1, bar = h("i"), tell = () => { const x = E.f.scene[i]; out.textContent = `${x.start.toFixed(1)} to ${x.end.toFixed(1)} s`; bar.style.left = 100 * x.start / max + "%"; bar.style.right = 100 - 100 * x.end / max + "%"; };
    const show = (v) => { const film = E.screen.querySelector("video.fm-own"); if (film) film.currentTime = v; };
    const end = (key, label) => h("input", { type: "range", min: 0, max, step: .1, value: s[key], "aria-label": `Scene ${i + 1}, ${label}`, disabled: busy(), oninput: (e) => { const x = E.f.scene[i], v = Number(e.target.value); if (E.cur !== i || E.view === "film") { E.view = "scene"; E.cur = i; drawScreen(); } if (key === "start") x.start = Math.min(v, x.end - .5); else x.end = Math.max(v, x.start + .5); e.target.value = x[key]; tell(); if (E.exact) { E.exact.img.remove(); E.exact = null; } show(x[key]); soon(); } });
    const el = h("div", { class: "fm-cut" }, h("div", { class: "fm-cut__bar" }, bar, end("start", "where it begins"), end("end", "where it ends")), out); tell(); return el;
  }
  async function shuffle(change) { const me = E; await Look.move(E.script, () => { change(); drawScript(); }, "[data-m]"); if (me === E) await push({}, true); }
  function move(i, by) { const to = i + by, a = E.f.scene; if (to < 0 || to >= a.length || busy()) return; shuffle(() => { a.splice(to, 0, a.splice(i, 1)[0]); E.cur = to; }); }
  function takeOut(i) { const a = E.f.scene, was = a[i]; shuffle(() => { a.splice(i, 1); }); Co.said("Scene taken out", { text: "Undo", run: () => shuffle(() => { E.f.scene.splice(i, 0, was); }) }); }
  function addScene(s) { const a = E.f.scene, at = a.at(-1)?.kind === "end" ? a.length - 1 : a.length; a.splice(at, 0, { line: "", large: "", small: "", title: "", role: "", hint: "", start: 0, end: 0, ...s, seconds: 0, starts: 0, says: 0, wrong: [], guessed: [] }); E.cur = at; E.view = "scene"; push({}, true); }
  function pickSlide() {
    const box = Look.sheet({ title: "Add a slide", wide: true, body: h("ul", { class: "fm-slides", role: "list" }, E.f.slides.filter((s) => !s.why).map((s) => h("li", {}, h("button", { type: "button", onclick: () => { box.close(); addScene({ kind: "slide", slide: s.n }); } }, h("span", { class: "fm-slides__pic" }, slideImg(`/crew/outputs/files/${E.f.deck.id}/picture?n=${s.n}`, "No picture")), h("span", { class: "fm-slides__t" }, s.title), s.inside && h("small", {}, "Names customers, debts or costs. For your own people."))))), actions: [btn("Cancel", () => box.close())] });
  }
  function pickFiles() { const inp = h("input", { type: "file", accept: "video/mp4,video/quicktime,video/webm,image/jpeg,image/png", multiple: true, onchange: () => addFiles(inp.files) }); inp.click(); }
  async function addFiles(list) {
    if (busy()) return; if (wait) await push(); const me = E;
    for (const [i, file] of [...list].entries()) { E.saved.textContent = `Bringing in ${i + 1} of ${list.length}: ${file.name}`; try { const got = await bring(E.id, file); if (me !== E) return; E.f = got; E.view = "scene"; } catch (e) { if (me !== E) return; Co.said(`${file.name}: ${e.message}`); } }
    E.saved.textContent = ""; draw();
  }
  function gone() {
    const box = Look.sheet({ title: `Delete "${E.f.title}"?`, body: h("p", { class: "mute" }, `Its words and the clips brought in for it go.${E.f.file ? " The finished film stays with your files." : ""} The clips on your own computer or phone stay as they are.`), actions: [btn("Keep it", () => box.close()), btn("Delete", () => Co.act(async () => { box.close(); await api("/film/" + E.id, { method: "DELETE" }); Co.said("Film deleted"); Co.go("films"); }), { class: "btn--bad" })] });
  }

  /* ---- the screen ---- */
  function drawScreen() {
    const f = E.f, made = f.file ? f.file.url + "?show=1" : f.held; if (E.view === undefined) E.view = made ? "film" : "scene"; if (E.view === "film" && !made) E.view = "scene";
    const frame = h("div", { class: "fm-frame", "data-shape": f.shape, style: `--r:${ratio(f.shape)}` });
    if (busy()) { const p = f.progress || {}, part = p.whole ? p.done / p.whole : 0; frame.append(f.still ? h("img", { src: `/crew/film/${f.id}/still`, alt: "" }) : h("span", { class: "fm-frame__fill", style: `background:${ground()}` }), h("div", { class: "fm-doing", role: "status" }, h("b", {}, p.stopping ? "Stopping" : p.said || "Starting"), h("span", { class: "fm-doing__bar", hidden: !p.whole }, h("i", { style: `width:${(100 * part).toFixed(1)}%` })), h("small", {}, p.whole ? `${Math.floor(100 * part)}%` : "This can take a few minutes. You can leave this page."))); }
    else if (E.view === "film") { const v = h("video", { src: `${made}${made.includes("?") ? "&" : "?"}v=${f.version}`, controls: true, playsinline: true, preload: "metadata", poster: f.still ? `/crew/film/${f.id}/still` : null, "aria-label": f.title, ontimeupdate: () => head(v.currentTime) }); E.video = v; frame.append(v); }
    else {
      const s = f.scene[E.cur]; E.video = null;
      if (s) { const p = face(f, s, true); p.style.aspectRatio = ""; p.classList.add("fm-pic--full"); const v = p.querySelector("video"); if (v) { v.classList.add("fm-own"); v.muted = true; } frame.append(p); const same = (a, b) => a.toLowerCase().replace(/\W+/g, " ").trim() === b.toLowerCase().replace(/\W+/g, " ").trim(); if (s.line && !((s.kind === "title" || s.kind === "end") && same(s.line, s.large))) frame.append(h("p", { class: "fm-sub" + (s.kind === "slide" ? "" : " is-dark") }, h("span", {}, s.line))); exact(frame, s); }
      else frame.append(h("div", { class: "fm-doing" }, h("b", {}, "Nothing in it yet"), h("small", {}, "Add a slide or drop a clip.")));
    }
    const tabs = made && !busy() && h("div", { class: "switch fm-which", role: "group", "aria-label": "What the screen shows" }, [["film", f.state === "held" ? "The film, held back" : "The film"], ["scene", "Scene by scene"]].map(([k, n]) => h("a", { href: "#", role: "button", "aria-current": E.view === k ? "true" : null, onclick: (e) => { e.preventDefault(); E.view = k; drawScreen(); } }, n)));
    E.screen.replaceChildren(...[tabs, frame, E.near = h("p", { class: "mute small fm-near", hidden: true }, "About how it will look. The exact picture could not be drawn just now.")].filter(Boolean)); drawLine();
  }
  /* The scene exactly as the film will have it, drawn by the server. Until it is there, and while words are typed, the last one or a sketch stands in. */
  let asked = 0;
  function exact(frame, s) {
    const me = E, n = E.cur, last = E.exact?.id === s.id && E.exact.shape === E.f.shape ? E.exact.img : null; if (last) frame.append(last);
    if (busy() || wait || s.wrong.some((w) => /may not be on a screen/.test(w)) || (["title", "end"].includes(s.kind) && !s.large)) return;
    const url = `/crew/film/${E.id}/look/${n}?v=${E.f.version}`; if (last?.dataset.v === url) return;
    const img = h("img", { src: url, alt: `Scene ${n + 1} as it will be`, class: "fm-exact", "data-v": url }), turn = ++asked;
    img.addEventListener("load", () => { if (me !== E || turn !== asked || !frame.isConnected) return; last?.remove(); frame.append(img); E.exact = { id: s.id, shape: E.f.shape, img }; });
    img.addEventListener("error", () => { if (me === E && turn === asked && E.near && !last) E.near.hidden = false; });
  }
  /* the time line: every scene as long as it is, the second of a fault marked, the place in the film */
  function drawLine() {
    const f = E.f, all = f.length || 1, marks = (f.check || []).filter((c) => c.ok === false && c.at !== null && !f.accepted.includes(c.key));
    const jump = (s) => { if (E.view !== "film" && (f.file || f.held)) { E.view = "film"; drawScreen(); } if (E.video) { E.video.currentTime = s; E.video.play?.().catch(() => {}); } else { E.view = "scene"; choose(Math.max(0, f.scene.findLastIndex((x) => x.starts <= s + .6)), true); drawScreen(); } }; E.jump = jump;
    E.line.replaceChildren(h("div", { class: "fm-line__bar" }, f.scene.map((s, i) => h("button", { type: "button", style: `flex-grow:${Math.max(.5, s.seconds)}`, class: (i === E.cur ? "is-cur " : "") + (s.wrong.length ? "is-bad" : ""), "aria-label": `Scene ${i + 1}, ${s.seconds.toFixed(1)} seconds`, title: `${s.role || KIND[s.kind]}, ${s.seconds.toFixed(1)} s`, onclick: () => { if (E.view === "film" && E.video) { E.video.currentTime = s.starts + .1; choose(i); } else choose(i, true); } }, h("i", { style: `width:${s.seconds ? 100 * Math.min(1, s.says / s.seconds) : 0}%` }))), !f.changed_since && marks.map((m) => h("button", { type: "button", class: "fm-line__mark", style: `left:${100 * Math.min(1, m.at / all)}%`, "aria-label": `${m.title}, at ${t(m.at)}`, title: m.said, onclick: () => jump(Math.max(0, m.at - .3)) })), E.head = h("span", { class: "fm-line__head", hidden: true })), h("div", { class: "fm-line__t", "aria-hidden": "true" }, h("span", {}, "0:00"), h("span", {}, t(all))));
  }
  function head(at) { if (!E?.head) return; E.head.hidden = false; E.head.style.left = 100 * Math.min(1, at / (E.f.seconds || E.f.length || 1)) + "%"; }

  /* ---- voice, shape, sound; make; the check ---- */
  function tick() {
    const f = E.f, n = f.words; E.clock.replaceChildren(h("b", {}, t(f.length)), ` ${Co.some(f.scene.length, "scene")}, ${Co.some(n, "word")}`, f.private ? ", only you can see it" : ""); E.clock.classList.toggle("is-bad", f.length > known.most_seconds);
  }
  const mark = (ok) => h("span", { class: "fm-mark", "data-ok": String(ok), role: "img", "aria-label": ok ? "Good" : ok === null ? "Not looked at" : "Not good" }, Look.icon(ok ? "check" : ok === null ? "find" : "cross"));
  function drawSide() {
    const f = E.f, off = busy(), v = f.voices.voices.find((x) => x.id === f.voice), kids = [];
    const what = f.speaks.on ? `${v?.name || "A voice"}${f.speed !== 1 ? f.speed > 1 ? ", a little faster" : ", a little slower" : ""}` : "No voice";
    const need = [...f.problems, ...f.scene.flatMap((s, i) => s.wrong.length ? [`Scene ${i + 1} has something to put right.`] : [])], ready = !need.length && f.can_make;
    const main = off ? btn("Stop", () => Co.act(async () => { E.f = await api(`/film/${E.id}/stop`, { method: "POST" }); drawScreen(); drawSide(); }), { class: "fm-make", disabled: f.progress?.stopping }) : btn(f.state === "done" && !f.changed_since ? "Make it again" : "Make the film", start, { class: "fm-make" + (f.state === "done" && !f.changed_since ? "" : " btn--main"), disabled: !ready });
    if (f.state === "done" && f.file && !off) kids.push(h("div", { class: "fm-out" }, h("a", { class: "btn btn--main", href: f.file.url, download: f.file.name }, Look.icon("down"), "Download"), btn("Put it in a mail draft", toDraft), h("span", { class: "mute small" }, mb(f.file.size), f.changed_since && ", before your last changes")));
    if (f.better && !off && f.state === "draft") kids.push(h("p", { class: "fm-note" }, `Netie wrote ${f.better === 1 ? "one sentence" : `${f.better} sentences`} in better words, with your figures. Read them before you make the film.`));
    if (f.for_us.length && !off) kids.push(h("p", { class: "fm-note" }, ours(f)));
    if (!off && f.error && f.state !== "held") kids.push(h("p", { class: "fm-note", role: "alert" }, f.error));
    if (f.state === "stopped" && !off) kids.push(h("p", { class: "mute" }, "You stopped it. Nothing was kept of that try."));
    if (f.check.length && !off) kids.push(checkList(f));
    const set = (label, value, press, dis = off) => h("button", { type: "button", class: "fm-set", disabled: dis, "aria-haspopup": "dialog", onclick: press }, h("span", {}, label), h("b", {}, value), Look.icon("chev"));
    kids.push(h("div", { class: "fm-sets" }, set("Voice", what, voices), set("Shape", `${SHAPES[f.shape]}, ${f.shape}`, (e) => Look.menu(e.currentTarget, Object.keys(SHAPES).map((s) => ({ text: `${SHAPES[s]}, ${s}`, on: s === f.shape, run: () => push({ shape: s }, true) })))), set("Language", known.languages[f.lang], (e) => Look.menu(e.currentTarget, Object.entries(known.languages).map(([k, n]) => ({ text: n, on: k === f.lang, run: () => push({ lang: k }, true) })))), set("Music", f.sound ? f.sound.name : "None", (e) => Look.menu(e.currentTarget, [{ text: "Choose a file of yours", icon: "setup", run: music }, f.sound && { text: "Take it out", icon: "bin", run: () => push({ sound: "" }) }]))));
    if (!f.speaks.on) kids.push(h("p", { class: "mute small fm-why" }, f.speaks.why, f.speaks.how && ` ${f.speaks.how}`));
    if (f.notes.length && !off) kids.push(h("ul", { class: "fm-notes" }, f.notes.filter((n) => n !== f.speaks.why).map((n) => h("li", {}, n))));
    kids.push(h("div", { class: "fm-do" }, main, !off && need.length > 0 && h("p", { class: "fm-need" }, need[0], need.length > 1 && ` And ${need.length - 1} more.`)));
    const had = E.side.contains(document.activeElement); E.side.replaceChildren(...kids); if (had) E.side.querySelector(".fm-make")?.focus({ preventScroll: true });
  }
  function checkList(f) {
    const bad = f.check.filter((c) => c.ok === false && !f.accepted.includes(c.key)), all = f.check, open_ = !!E.wide, first = (c) => c.ok !== true && !f.accepted.includes(c.key);
    const li = (c) => h("li", { hidden: !open_ && !first(c) }, mark(f.accepted.includes(c.key) ? true : c.ok), h("div", {}, h("b", {}, c.title), h("span", {}, c.said, f.accepted.includes(c.key) && " You said that this is meant.")), c.ok === false && c.at !== null && !f.accepted.includes(c.key) && h("div", { class: "fm-check__do" }, btn("Look", () => E.jump(Math.max(0, c.at - .5)), { class: "btn--small" }), ["black", "frozen"].includes(c.key) && f.state === "held" && btn("It is meant so", () => Co.act(async () => { E.f = await api(`/film/${E.id}/accept`, { json: { key: c.key } }); draw(); }), { class: "btn--small btn--quiet" })));
    const list = h("ul", { role: "list" }, [...all].sort((a, b) => (a.ok === false ? 0 : a.ok === null ? 1 : 2) - (b.ok === false ? 0 : b.ok === null ? 1 : 2)).map(li));
    const turn = h("button", { type: "button", class: "fm-check__top", "aria-expanded": String(open_), onclick: () => { E.wide = !E.wide; drawSide(); E.side.querySelector(".fm-check__top")?.focus(); } }, mark(bad.length ? false : true), h("b", {}, bad.length ? `The check says no: ${Co.some(bad.length, "thing")} to put right` : `Checked: ${all.filter((c) => c.ok).length} of ${all.length} things are good`), Look.icon("chev"));
    return h("section", { class: "fm-check" + (bad.length ? " is-bad" : ""), "aria-label": "What the check found" }, turn, f.changed_since && h("p", { class: "mute small" }, "This is about the film before your last changes."), f.mended.length > 0 && h("p", { class: "small fm-mended" }, "Mended by itself: ", f.mended.join(" ")), list);
  }
  async function start() { if (!await push()) return; await Co.act(async () => { hush(); E.f = await api(`/film/${E.id}/make`, { method: "POST" }); E.view = undefined; draw(); watch(); E.screen.scrollIntoView({ block: "nearest" }); }); }
  function watch() {
    const me = E; const look = async () => {
      if (me !== E || me.over || !E.screen.isConnected) return; if (document.hidden) return setTimeout(look, 1500);
      try { const got = await api("/film/" + E.id); if (me !== E) return; const over = got.state !== "making"; E.f = got; if (over) { E.view = undefined; draw(); if (got.state === "done") Co.said("The film is ready, and it passed its check"); return; } drawScreen(); if (got.progress?.stopping) drawSide(); } catch { /* the bar says offline; look again */ }
      setTimeout(look, 1000);
    }; setTimeout(look, 700);
  }
  function voices() {
    const f = E.f, list = h("ul", { class: "fm-voices", role: "list" }), row_ = (id, name, about, extra) => { const on = (E.f.voice || "") === id; return h("li", { class: on ? "is-on" : null }, h("button", { type: "button", class: "fm-voices__pick", "aria-pressed": String(on), onclick: async () => { if (await push({ voice: id })) { drawAll(); drawScript(); } } }, h("i", { class: "fm-dot", "aria-hidden": "true" }), h("b", {}, name), h("span", {}, about)), extra); };
    const speed = h("div", { class: "switch", role: "group", "aria-label": "How fast" });
    const drawAll = () => { list.replaceChildren(...f.voices.voices.map((v) => row_(v.id, v.name, v.about, speaker(`Hear ${v.name}`, () => `/crew/film/voices/${v.id}/sample`, "Hear"))), row_("", "No voice", "Words on the screen, timed to be read")); speed.replaceChildren(...[[.9, "Slower"], [1, "Normal"], [1.1, "Faster"]].map(([v, n]) => h("a", { href: "#", role: "button", "aria-current": E.f.speed === v ? "true" : null, onclick: async (e) => { e.preventDefault(); if (await push({ speed: v })) drawAll(); } }, n))); };
    drawAll();
    const box = Look.sheet({ title: "Who reads it", onclose: hush, body: f.voices.ready ? [list, h("div", { class: "fm-speed" }, speed), h("p", { class: "mute small" }, "Made on this computer, in English. Nothing you write leaves it. The first time takes a little longer.")] : [h("p", {}, f.voices.why), h("p", { class: "mute" }, "Until then a film has its words on the screen, timed to be read, and no sound."), h("p", { class: "mute small" }, f.voices.how)], actions: [btn("Done", () => box.close(), { class: "btn--main" })] });
  }
  function music() { const inp = h("input", { type: "file", accept: ".mp3,.m4a,.wav,audio/*", onchange: () => Co.act(async () => { const file = inp.files[0]; if (!file) return; const got = await api("/outputs/sound" + Co.qs({ filename: file.name }), { method: "POST", headers: { "content-type": "application/octet-stream" }, body: file }); await push({ sound: got.id }); Co.said("It plays quietly under the voice"); }) }); inp.click(); }
  const ours = (f) => `${f.for_us.length === 1 ? `Scene ${f.for_us[0]} shows` : `Scenes ${f.for_us.slice(0, -1).join(", ")} and ${f.for_us.at(-1)} show`} figures for your own people, such as deals, costs or debts. This film is not for customers.`;
  async function toDraft() {
    const put = (all) => Co.act(async () => { const got = await api(`/film/${E.id}/draft`, { json: { seen_by_all: all, goes_out: all } }); if (got.note) Co.said("The film is in a new draft." + " " + got.note); Co.go(got.link.replace(/^#\//, "")); });
    if (!E.f.private && !E.f.for_us.length) return put(false);
    const box = Look.sheet({ title: E.f.for_us.length ? "Is this for outside eyes?" : "Others will see this film", body: h("div", {}, E.f.for_us.length ? h("p", {}, ours(E.f)) : null, E.f.private ? h("p", { class: "mute" }, "It is only yours now. Everybody who works with the mail can open a draft and the film in it.") : null), actions: [btn("Leave it", () => box.close()), btn("Put it in the draft", () => { box.close(); put(true); }, { class: "btn--main" })] });
  }

  Co.page("films", { title: "Films", icon: "films", async render(el, r) {
    if (E && r.id !== E.id) { E.over = true; if (wait) { clearTimeout(wait); } E = null; hush(); }
    if (r.id === "new") return fresh(el); if (r.id) return open(el, r.id); return shelf(el);
  } });
  addEventListener("beforeunload", (e) => { if (E && !E.over && wait && E.saved.textContent !== "Saved" && E.saved.textContent !== "") e.preventDefault(); });

  /* a film of the day that waits for somebody to look at it */
  Look.needs?.("films", async () => {
    const got = await api("/film" + Co.qs({ limit: 20 })).catch((e) => { if (e.status === 403 || e.status === 404) return null; throw e; }); if (!got) return [];
    return got.items.filter((f) => f.day && f.day >= Co.plusDays(-1) && ["done", "held", "draft"].includes(f.state)).map((f) => ({ id: "film-" + f.id, ref: "film/" + f.id, order: 2, who: () => Look.icon("films"), title: f.title, line: f.state === "done" ? "Ready to look at. You post it." : "Written, and needs you", at: f.changed_at, open: "films/" + f.id, view: (el) => el.append(h("div", { class: "hero" }, f.still && h("img", { class: "fm-need__pic", src: `/crew/film/${f.id}/still`, alt: "" }), Co.link("Open it", "#/films/" + f.id, "btn btn--main"))) }));
  });
})();

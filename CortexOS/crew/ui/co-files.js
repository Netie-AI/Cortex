"use strict";
/* Files: every file in one list, what stands in it, and the everyday tools for it.

   #/files                 the list, and the place to drop a file
   #/files/<id>            one file: its pages as pictures beside what was read of them
   #/files/<id>/pages      its pages as cards to turn, take out and put in order, also together with other files (?with=id,id)
   #/files/<id>/cover      what in it points to one person, to tick before a covered copy is made

   A tool never changes the file: it makes a new one, and the page goes there. For other parts: Co.files.open(id), Co.files.add(list). */
(() => {
  const { h, btn, link, api, some } = Co, icon = Look.icon, enc = encodeURIComponent;
  Object.assign(Look.ICONS, { files: "M4 6.5h6l2 2.5h8v9.5H4zM4 11.500h16", camera: "M4 8h3.500L9 5.500h6L16.500 8H20v11H4zM12 10a3.500 3.500 0 1 0 0 7 3.500 3.500 0 0 0 0-7", turn: "M18.500 12a6.500 6.500 0 1 1-2-4.700M17.500 4v4h-4", cover: "M4 6h16M4 18h9M4 10h16v4H4zM6 12h12", stampit: "M9 14c0-3-2-4-2-6.500a5 5 0 0 1 10 0C17 10 15 11 15 14M5.500 14h13v3.500h-13zM5.500 20h13", pages: "M7 4h9v12H7zM10 19h9V8" });
  const KINDS = [["pdf", "PDF"], ["picture", "Pictures"], ["sheet", "Tables"], ["words", "Documents"], ["slides", "Slides"], ["mail", "Mail"], ["else", "Other"]], KNOWN = new Set(KINDS.map(([k]) => k));
  const WHAT = { pdf: "PDF", picture: "Picture", sheet: "Table", words: "Document", slides: "Slides", mail: "Mail", page: "Web page", data: "Data", zip: "Zip", film: "Film", sound: "Sound", other: "File" };
  const ORIGIN = { made: "Made by a helper", added: "Added", setup: "From Set up" }, group = (f) => KNOWN.has(f.kind) ? f.kind : "else";
  const size = (n) => n >= 1048576 ? (n / 1048576).toFixed(1) + " MB" : n >= 1024 ? Math.round(n / 1024) + " KB" : some(n, "byte"), ext = (n) => (/\.([a-z0-9]{1,5})$/i.exec(n) || [0, "file"])[1].toLowerCase();
  const when = (v) => { const d = Co.stamp(v); if (!d) return ""; const day = Co.iso(d); return day === Co.iso() ? Co.clock(d) : day === Co.plusDays(-1) ? "Yesterday" : Co.niceDay(day); }, by = (w) => { const n = Co.who(w); return !n || n === "You" ? "you" : n; };
  const picture = (id, n, side) => `/crew/files/${enc(id)}/page/${n}?side=${side}`, SMALL = 260, LARGE = 1400;
  const from = (f) => f.from?.length ? `Made by ${by(f.who)} from ${f.from[0].name}${f.from.length > 1 ? ` and ${f.from.length - 1} more` : ""}` : f.origin === "setup" ? "From Set up" : `${f.origin === "made" ? "Made" : "Added"} by ${by(f.who)}`;

  /* ---- adding ---- */
  async function add(list) {
    const files = [...list].slice(0, 40), got = [];
    for (const [i, f] of files.entries()) { const end = busy(files.length > 1 ? `Adding ${i + 1} of ${files.length}` : `Adding ${f.name}`); try { got.push(await api("/docs/files" + Co.qs({ filename: f.name }), { method: "POST", body: f })); } catch (e) { Co.said(`${f.name} was not added. ${e.message}`); } finally { end(); } }
    return got;
  }
  async function bring(list, stay) {
    if (!list.length) return []; const got = await add(list); if (!got.length || stay) return got;
    if (got.length === 1) { Co.go("files/" + got[0].id); if (got[0].again) Co.said(`${got[0].name} was here already`); } else { fresh = new Set(got.map((f) => f.id)); Co.said(`${got.length} files added`); await Co.refresh(); }
    return got;
  }
  const chooser = (more, then) => { const i = h("input", { type: "file", hidden: true, ...more, onchange: () => { Co.act(() => then(i.files)); setTimeout(() => i.remove(), 0); } }); document.body.append(i); i.click(); };
  const choose = () => chooser({ multiple: true }, bring), photo = () => chooser({ accept: "image/*", capture: "environment" }, bring);
  function dropper(el, then) {
    const files = (e) => e.dataTransfer?.types.includes("Files");
    el.addEventListener("dragover", (e) => { if (files(e)) { e.preventDefault(); el.classList.add("is-over"); } }); el.addEventListener("dragleave", (e) => { if (!el.contains(e.relatedTarget)) el.classList.remove("is-over"); });
    el.addEventListener("drop", (e) => { if (!files(e)) return; e.preventDefault(); el.classList.remove("is-over"); if (e.dataTransfer.files.length) Co.act(() => then(e.dataTransfer.files)); }); return el;
  }

  /* ---- working: one line that stays until it is done ---- */
  let works = 0;
  function busy(text) {
    works++; let el = document.getElementById("fiBusy"); if (!el) { el = h("div", { id: "fiBusy", class: "fi-busy", role: "status" }); document.body.append(el); }
    const line = h("p", {}, h("i", { "aria-hidden": "true" }), text); el.append(line); return () => { works--; line.remove(); if (!works) el.remove(); };
  }
  let fresh = new Set();
  const undo = (made) => ({ text: made.length > 1 ? "Delete them" : "Delete it", run: async () => { for (const f of made) await api("/files/" + f.id, { method: "DELETE" }); Co.said(made.length > 1 ? "Deleted" : `${made[0].name} deleted`); history.length > 1 && Co.route().id === made[0].id ? history.back() : await Co.refresh(); } });
  /* Runs one tool and goes to what it made. It throws, so a form can show the reason and stay open. */
  async function make(tool, ids, options = {}, words = "Working on it") {
    const end = busy(words); let r; try { r = await api("/files/" + tool, { json: { files: ids, ...options } }); } finally { end(); }
    const made = r.files; fresh = new Set(made.map((f) => f.id)); picked.clear();
    if (made.length === 1) { Co.go("files/" + made[0].id); Co.said(made[0].again ? `${made[0].name} was here already` : `Made ${made[0].name}`, made[0].again ? null : undo(made)); } else { Co.go("files"); Co.said(`${made.length} files made`, undo(made)); }
    return made;
  }
  const run = (...a) => Co.act(() => make(...a));
  /* A form for a tool that asks something first. */
  function ask(spec, tool, ids, change = (f) => f, words) { const box = document.getElementById("coBox"); return Co.form({ ok: "Make a copy", ...spec, submit: async (f, all) => { await make(tool, ids, change(all), words || spec.words); box.close(); return false; } }); }

  /* ---- the tools, by what the file is ---- */
  const yes = [["", "No"], ["1", "Yes"]];
  const T = {
    tables: (f) => ({ text: "Tables as Excel", icon: "tables", run: () => run("tables", [f.id], {}, "Making the Excel file") }),
    text: (f) => ({ text: "Text copy", icon: "text_", run: () => run("text", [f.id], {}, "Making the text copy") }),
    cover: (f) => ({ text: "Cover personal details", icon: "cover", run: () => Co.go(`files/${f.id}/cover`) }),
    pages: (f) => ({ text: f.kind === "picture" ? "Join with others" : "Arrange pages", icon: "pages", run: () => Co.go(`files/${f.id}/pages`) }),
    pdf: (f) => ({ text: "Make a PDF", icon: "file", run: () => run("join", [f.id], {}, "Making the PDF") }),
    split: (f) => ({ text: "Split", icon: "split", run: () => ask({ title: "Split this PDF", words: "Splitting", intro: `It has ${some(f.count, "page")}. Each part becomes a file of its own. More than 20 parts come as one zip.`, ok: "Split", fields: [{ name: "how", label: "How", options: [["parts", "At the pages I write"], ["every", "Every page by itself"]] }, { name: "pages", label: "Pages", hint: "A comma starts a new file: 1-3, 4-6, 7-", placeholder: "1-3, 4-", max: 400 }] }, "split", [f.id], (v) => v.how === "every" ? { every: true } : { pages: v.pages }) }),
    numbers: (f) => ({ text: "Page numbers", icon: "ol_", run: () => ask({ title: "Page numbers", words: "Writing the page numbers", fields: [{ name: "place", label: "Where", options: [["foot", "At the foot"], ["top", "At the top"]], half: true }, { name: "side", label: "Side", options: [["middle", "Middle"], ["right", "Right"], ["left", "Left"]], half: true }, { name: "first", label: "Start with", value: "1", mode: "numeric", max: 5, half: true }, { name: "of", label: "How", options: [["", "3"], ["1", "3 / 12"]], half: true }, { name: "skip", label: "Leave the first page without one", options: yes }] }, "numbers", [f.id], (v) => ({ ...v, of: !!v.of, skip: !!v.skip })) }),
    stamp: (f) => ({ text: "Stamp", icon: "stampit", run: () => ask({ title: "Stamp", words: "Stamping", intro: "Words in a frame, on the pages.", fields: [{ name: "text", label: "Words", value: "PAID", required: true, max: 40 }, { name: "place", label: "Where", options: [["top right", "Top right"], ["top left", "Top left"], ["foot", "At the foot"], ["middle", "Large, across the page"]], half: true }, { name: "colour", label: "Colour", options: [["red", "Red"], ["green", "Green"], ["blue", "Blue"], ["gray", "Gray"]], half: true }, { name: "pages", label: "On", options: [["all", "Every page"], ["first", "Only the first page"]] }] }, "stamp", [f.id]) }),
    smaller: (f) => ({ text: "Make it smaller", icon: "down", run: () => f.kind === "pdf" ? ask({ title: "Make it smaller", words: "Making it smaller", intro: `It takes ${size(f.size)} now. The pictures in it are saved again in a smaller size. The words stay sharp.`, fields: [{ name: "size", label: "For", options: [["mail", "Mail and screens (smallest)"], ["print", "Printing (sharper pictures)"]] }] }, "smaller", [f.id]) : ask({ title: "Make it smaller", words: "Making it smaller", intro: `It takes ${size(f.size)} now${f.sizes?.[0] ? `, ${f.sizes[0].join(" x ")} points` : ""}.`, fields: [{ name: "side", label: "Longer side", options: [["1600", "1600 points, for documents and mail"], ["2400", "2400 points, for print"], ["800", "800 points, for a web page or chat"]] }] }, "smaller", [f.id], (v) => ({ side: Number(v.side) })) }),
    pictures: (f) => ({ text: "Pages as pictures", icon: "camera", run: () => ask({ title: "Pages as pictures", words: "Drawing the pages", intro: f.count > 20 ? "More than 20 pictures come as one zip." : "Each page becomes a picture.", ok: "Make pictures", fields: [{ name: "pages", label: "Pages", hint: "Leave it empty for all of them", placeholder: "1-3, 5", max: 400 }, { name: "to", label: "Kind", options: [["jpg", "JPG"], ["png", "PNG"]], half: true }, { name: "dpi", label: "Size", options: [["200", "Normal"], ["110", "Small"], ["300", "Large"]], half: true }] }, "pictures", [f.id], (v) => ({ ...v, dpi: Number(v.dpi) })) }),
    search: (f) => ({ text: "Make it searchable", icon: "find", run: () => run("search", [f.id], {}, "Reading the pages") }),
    unlock: (f) => ({ text: "Open with its password", icon: "vault", run: () => { const form = ask({ title: "Open with its password", words: "Opening it", intro: "This makes a copy that opens without the password. The password is used once and not kept.", ok: "Make an open copy", fields: [{ name: "password", label: "Password of this PDF", type: "password", required: true, max: 200 }] }, "unlock", [f.id]); form.elements.password.autocomplete = "off"; } }),
    turn: (f) => ({ text: "Turn", icon: "turn", run: () => ask({ title: "Turn this picture", words: "Turning it", ok: "Turn", fields: [{ name: "turn", label: "How", options: [["90", "To the right"], ["270", "To the left"], ["180", "Upside down"]] }] }, "picture", [f.id], (v) => ({ do: "turn", turn: Number(v.turn) })) }),
    convert: (f) => ({ text: "Change the kind", icon: "file", run: () => ask({ title: "Change the kind", words: "Changing the kind", ok: "Change", fields: [{ name: "to", label: "Into", options: [["jpg", "JPG, opens everywhere"], ["png", "PNG, for drawings and logos"], ["webp", "WebP, small, for web pages"]].filter(([k]) => k !== (f.format === "jpeg" ? "jpg" : f.format)) }] }, "picture", [f.id], (v) => ({ do: "convert", to: v.to })) }),
    bare: (f) => ({ text: "Take out the location", icon: "cross", run: () => run("bare", [f.id], {}, "Taking out the location") }),
    inside: (f) => ({ text: "Take the files out", icon: "open", run: () => run("take-out", [f.id], {}, "Taking the files out") }),
    doc: (f) => ({ text: "Make a doc of it", icon: "docs", run: () => Co.act(async () => { const d = await api(`/docs/files/${f.own}/doc`, { method: "POST" }); Co.go("docs/" + d.id); }) }),
  };
  Object.assign(Look.ICONS, { tables: "M4 5.5h16v13H4zM4 10h16M4 14.3h16M10 5.5v13", text_: "M5 7h14M5 11h14M5 15h9", ol_: "M10 7h10M10 12h10M10 17h10M4.500 5.500L6 5v4.500M4.300 14.700c.2-.8.800-1.200 1.500-1.200.9 0 1.500.5 1.500 1.300 0 1.300-3 1.900-3 3.700h3" });
  /* [what stands on the page, what is under More]. read is what was read, once it is there. */
  function fits(f, read) { const [first, more] = suits(f, read); return f.from?.length && f.url ? [[{ text: "Download", icon: "down", run: () => save(f) }, ...first], more] : [first, more]; }   /* what was just made is mostly wanted to send on */
  function suits(f, read) {
    if (!f.can_change) return [[], []]; if (f.locked) return [[T.unlock(f)], []]; const has = read?.tables?.length > 0, words = read && !read.error, scan = read?.pages?.some((p) => p.how === "scan"), tail = f.own && /\.(md|txt|markdown)$/i.test(f.name) ? [T.doc(f)] : [];
    if (f.why) return [[], []];
    if (f.kind === "pdf") return [[has && T.tables(f), T.cover(f), T.pages(f), !has && words && T.text(f)], [has && T.text(f), scan && T.search(f), f.count > 1 && T.split(f), T.numbers(f), T.stamp(f), T.smaller(f), T.pictures(f)]];
    if (f.kind === "picture") return [[f.place && T.bare(f), has && T.tables(f), T.pdf(f), T.cover(f), !has && words && T.text(f)], [has && T.text(f), words && T.search(f), T.pages(f), T.smaller(f), T.turn(f), T.convert(f), !f.place && ["jpeg", "png", "webp"].includes(f.format) && T.bare(f)]];
    if (!words) return [[], tail]; const inside = read.inside?.length > 0;
    if (f.kind === "zip") return [[inside && T.inside(f)], []];
    if (f.kind === "sheet") return [[has && T.tables(f), T.cover(f)], [T.text(f)]];
    return [[inside && T.inside(f), has && T.tables(f), T.text(f), T.cover(f)], tail];
  }

  /* ---- other places a file goes ---- */
  const askAbout = (f) => Co.pages.ask && { text: "Ask about it", icon: "messages", run: () => Co.go("ask?file=" + enc(f.id)) };
  async function give(f) {
    const all = await Co.helpers(); if (!all.length) { Co.said("Add a helper first, then give it the file."); return; }
    const box = document.getElementById("coBox"); Co.form({ title: "Give it to a helper", intro: `${f.name} is copied to the helper's own files, with a text copy it can read.`, ok: "Give it", fields: [{ name: "id", label: "Helper", options: all.map((b) => [b.id, b.name]) }], submit: async (_c, v) => {
      const end = busy(`Giving ${f.name}`); let r; try { const data = await (await fetch(f.url, { headers: NetieCompany.head() })).blob(); r = await api(`/bots/${enc(v.id)}/files` + Co.qs({ name: f.name }), { method: "POST", body: data }); } finally { end(); }
      box.close(); Co.said(r.note ? `${f.name} was given. ${r.note}` : `${f.name} was given to ${all.find((b) => b.id === v.id).name}`, { text: "Open the chat", run: () => Co.go("messages/" + v.id) }); return false; } });
  }
  const save = (f) => { const a = h("a", { href: f.url, download: "" }); document.body.append(a); a.click(); a.remove(); };
  const away = (f) => Co.act(async () => { await api("/files/" + f.id, { method: "DELETE" }); const here = Co.route().id.startsWith(f.id); if (here) Co.go("files"); else await Co.refresh(); Co.said(`${f.name} deleted`, { text: "Undo", run: async () => { await api(`/files/${f.id}/back`, { method: "POST" }); await Co.refresh(); } }); });
  const always = (f, change, made) => [askAbout(f), change && f.url && f.size <= 10485760 && { text: "Give it to a helper", icon: "helpers", run: () => Co.act(() => give(f)) }, f.url && !made && { text: "Download", icon: "down", run: () => save(f) }, f.origin === "setup" && { text: "Open Set up", icon: "setup", run: () => Co.go("setup") }, change && f.own && "-", change && f.own && { text: "Delete", icon: "bin", bad: true, run: () => away(f) }].filter(Boolean);

  /* ---- the list ---- */
  let all = null, cap = 100; const picked = new Set();
  const badge = (f) => h("i", { class: "fi-ext", "data-kind": f.kind, "aria-hidden": "true" }, ext(f.name));
  function drop(el, small) {
    const phone = matchMedia("(pointer: coarse)").matches;
    return h("div", { class: "fi-drop" + (small ? " fi-drop--small" : "") }, icon("files"), h("div", {}, h("b", {}, phone ? "Add a file" : "Drop files here"), h("p", {}, "Read a scan, get its table as Excel, cover personal details, join, split, turn, stamp. The file itself is never changed.")), h("div", { class: "acts" }, phone && btn([icon("camera"), "Take a photo"], photo, { class: "btn--main" }), btn([icon("plus"), "Choose files"], choose, { class: phone ? "" : "btn--main" })));
  }
  function shownNow(r) {
    const q = (r.q.get("q") || "").toLowerCase(), kind = r.q.get("kind") || "", of = r.q.get("from") || "", sort = r.q.get("sort") || "";
    const list = all.files.filter((f) => (!q || f.name.toLowerCase().includes(q)) && (!of || f.origin === of)), kinds = new Map(); for (const f of list) kinds.set(group(f), (kinds.get(group(f)) || 0) + 1);
    const out = list.filter((f) => !kind || group(f) === kind); if (sort === "name") out.sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true })); else if (sort === "size") out.sort((a, b) => b.size - a.size); return { q: r.q.get("q") || "", kind, of, sort, kinds, total: list.length, out };
  }
  const chosen = () => all.files.filter((f) => picked.has(f.id));
  function pickBar() {
    const list = chosen(); if (!list.length) return null; const joins = list.every((f) => f.kind === "pdf" || f.kind === "picture"), readable = list.length <= 10 && list.every((f) => !["film", "sound", "zip", "other"].includes(f.kind)), ids = list.map((f) => f.id);
    const jobs = Co.bills?.tools(readable || list.every((f) => !["film", "sound", "zip", "other"].includes(f.kind)) ? list : []) || [], more = [...jobs, jobs.length > 0 && "-", readable && { text: "Tables as Excel", icon: "tables", run: () => run("tables", ids, {}, "Making the Excel files") }, readable && { text: "Text copies", icon: "text_", run: () => run("text", ids, {}, "Making the text copies") }, { text: "Download", icon: "down", run: () => list.filter((f) => f.url).forEach((f, i) => setTimeout(() => save(f), i * 300)) }, list.every((f) => f.own) && "-", list.every((f) => f.own) && { text: "Delete", icon: "bin", bad: true, run: () => Co.act(async () => { for (const f of list) await api("/files/" + f.id, { method: "DELETE" }); picked.clear(); await Co.refresh(); Co.said(`${some(list.length, "file")} deleted`, { text: "Undo", run: async () => { for (const f of list) await api(`/files/${f.id}/back`, { method: "POST" }); await Co.refresh(); } }); }) }];
    return h("div", { class: "picked glass fi-picked", role: "toolbar", "aria-label": "Chosen files" }, h("b", {}, some(list.length, "file")), joins && btn("Join into one PDF", () => Co.go(`files/${ids[0]}/pages${ids.length > 1 ? "?with=" + ids.slice(1).join(",") : ""}`), { class: "btn--main btn--small" }), jobs.map((j) => btn(j.text, j.run, { class: "btn--quiet btn--small not-phone" })), readable && btn("Tables as Excel", () => run("tables", ids, {}, "Making the Excel files"), { class: "btn--quiet btn--small not-phone" }), h("button", { type: "button", class: "icon more", "aria-label": "More for these files", "aria-haspopup": "menu", onclick: (e) => Look.menu(e.currentTarget, more) }, icon("more")), h("button", { type: "button", class: "icon", "aria-label": "Choose none", onclick: () => { picked.clear(); Co.redraw(); } }, icon("close")));
  }
  function drawList(el, r) {
    const can = all.can_change; el.append(h("header", { class: "head" }, h("div", {}, h("h1", {}, "Files")))); if (can) dropper(el, bring);
    if (!all.files.length) { if (can) el.append(drop(el)); else el.append(Co.empty("No files yet", "Files that are added or made show up here.")); Co.add(el, [Co.bills?.card()]); return; }
    if (can) el.append(drop(el, true)); Co.add(el, [Co.bills?.card()]); const v = shownNow(r), set = (c) => { cap = 100; Co.setQuery(c); Co.redraw(); };
    el.append(h("div", { class: "filters fi-filters" }, h("label", { class: "grow" }, h("span", { class: "sr" }, "Name of the file"), h("input", { type: "search", "data-k": "fiq", placeholder: "Name of the file", value: v.q, oninput: Co.later((q) => set({ q }), 100) })), h("select", { "aria-label": "Where it came from", "data-k": "fio", onchange: (e) => set({ from: e.target.value }) }, [["", "From everywhere"], ...Object.entries(ORIGIN)].map(([k, t]) => h("option", { value: k, selected: k === v.of }, t))), h("select", { "aria-label": "Order", "data-k": "fis", onchange: (e) => set({ sort: e.target.value }) }, [["", "Newest first"], ["name", "By name"], ["size", "Largest first"]].map(([k, t]) => h("option", { value: k, selected: k === v.sort }, t)))),
      h("div", { class: "fi-kinds", role: "group", "aria-label": "Kind" }, [["", "All", v.total], ...KINDS.map(([k, t]) => [k, t, v.kinds.get(k) || 0])].filter(([k, , n]) => !k || n || k === v.kind).map(([k, t, n]) => h("button", { type: "button", "aria-pressed": String(v.kind === k), "data-k": "fik" + k, onclick: () => set({ kind: k }) }, t, h("small", {}, n.toLocaleString("en-GB"))))));
    if (!v.out.length) { el.append(Co.empty("No file fits", v.q ? "The search over everything also looks inside files." : "Choose another kind.", v.q && btn("Search inside files", () => Co.go("docs/find?q=" + enc(v.q) + "&kind=file")))); return; }
    const ul = h("ul", { class: "fi-list" + (picked.size ? " is-picking" : ""), "aria-label": "Files" }, v.out.slice(0, cap).map((f) => h("li", { "data-id": f.id, "data-m": f.id, class: [picked.has(f.id) && "is-on", fresh.has(f.id) && "is-new"].filter(Boolean).join(" ") || null },
      can && h("label", { class: "fi-tick" }, h("input", { type: "checkbox", class: "check", checked: picked.has(f.id), "aria-label": "Choose " + f.name, "data-k": "t" + f.id, onchange: (e) => { if (e.target.checked) picked.add(f.id); else picked.delete(f.id); Co.redraw(); } })),
      h("a", { href: "#/files/" + f.id, "data-row": f.id, "data-k": f.id }, badge(f), h("span", { class: "fi-name" }, h("b", { title: f.name }, f.name), h("small", {}, f.private && h("em", {}, "Only you"), from(f))), h("span", { class: "fi-size" }, size(f.size)), h("span", { class: "fi-when" }, when(f.at))), Co.moreBtn(f.name, () => rowMenu(f)))));
    Look.onMenu(ul, (row) => rowMenu(all.files.find((f) => f.id === row.dataset.id)), "li"); el.append(ul); if (v.out.length > cap) el.append(btn(`Show ${Math.min(200, v.out.length - cap)} more`, () => { cap += 200; Co.redraw(); }, { class: "fi-further" })); const bar = pickBar(); if (bar) el.append(bar);
  }
  const rowMenu = (f) => [{ text: "Open", icon: "open", key: "Enter", run: () => Co.go("files/" + f.id) }, all.can_change && (f.kind === "pdf" || f.kind === "picture") && { text: "Arrange or join pages", icon: "pages", run: () => Co.go(`files/${f.id}/pages`) }, all.can_change && !["film", "sound", "zip", "other"].includes(f.kind) && { text: "Cover personal details", icon: "cover", run: () => Co.go(`files/${f.id}/cover`) }, "-", ...always(f, all.can_change)];

  /* ---- one file ---- */
  const reads = new Map(); /* what was read, by id: a file under an id never changes */
  const reading = (id) => { if (!reads.has(id)) { if (reads.size > 12) reads.delete(reads.keys().next().value); reads.set(id, api(`/files/${enc(id)}/read`).catch((e) => { if (!e.status || e.status >= 500) reads.delete(id); return { error: e.message, tables: [], pages: [], problems: [], inside: [] }; })); } return reads.get(id); };
  /* The words of a page with every piece that is not sure marked. */
  function marked(text, unsure) {
    const out = []; let rest = text; const list = [...new Set(unsure)].filter(Boolean).sort((a, b) => b.length - a.length); if (!list.length) return [text];
    const find = new RegExp(list.map((u) => u.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|"), "g"); let at = 0;
    for (const m of rest.matchAll(find)) { out.push(rest.slice(at, m.index), h("mark", { title: "The picture was not clear here" }, m[0])); at = m.index + m[0].length; } out.push(rest.slice(at)); return out;
  }
  /* Every amount of a column with as many places as the longest one has: 4.5 above 4.50 reads badly. */
  const amount = (c, places) => { const [a, b = ""] = c.split("."); return a.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + (places ? "." + b.padEnd(places, "0") : ""); };
  /* n: only the rows that stand on this page, so they are beside its picture. What is said of the whole table comes under its last page. */
  function tableOf(whole, n) {
    const on = whole.columns.indexOf("Page"), part = n && whole.pages.length > 1 && on >= 0, keep = whole.rows.map((r, i) => [r, i]).filter(([r]) => !part || r[on] === String(n)), cut = (r) => part ? r.filter((_, i) => i !== on) : r, end = !part || n === whole.pages.at(-1);
    const t = { ...whole, columns: cut(whole.columns), types: cut(whole.types), rows: keep.map(([r]) => cut(r)), rules: end ? whole.rules : [], left_out: end ? whole.left_out : [], left_out_total: end ? whole.left_out_total : 0, problems: end ? whole.problems : [] }, places = t.types.map((k, i) => k === "number" ? Math.min(4, Math.max(0, ...whole.rows.map((r) => (cut(r)[i].split(".")[1] || "").length))) : 0);
    if (part && !t.rows.length) return h("p", { class: "fi-note" }, `The rows of ${t.name} on this page are in the Excel copy.`);
    const seen = new Set(whole.check.map(([a, b]) => a + "." + b)), check = { has: (k) => { const [a, b] = k.split("."); return seen.has(keep[a][1] + "." + (part && b >= on ? +b + 1 : b)); } }, num = t.types.map((k) => k === "number"), notes = [...t.problems, ...(end && t.total > whole.rows.length ? [`These are the first ${whole.rows.length.toLocaleString("en-GB")} of ${t.total.toLocaleString("en-GB")} rows. The Excel copy has all of them.`] : [])], did = t.rules.length + t.left_out_total;
    return h("section", { class: "fi-table" }, h("h3", {}, t.name, h("small", {}, part ? `${t.rows.length} of ${some(t.total, "row")}` : some(t.total, "row"))),
      h("div", { class: "scroll", tabindex: "0", role: "region", "aria-label": "Table " + t.name }, h("table", {}, h("thead", {}, h("tr", {}, t.columns.map((c, i) => h("th", { class: num[i] ? "num" : null }, c)))), h("tbody", {}, t.rows.map((r, a) => h("tr", {}, r.map((c, b) => h("td", { class: [num[b] && "num", !num[b] && c.length > 28 && "is-long", check.has(a + "." + b) && "is-unsure"].filter(Boolean).join(" ") || null, title: check.has(a + "." + b) ? "The picture was not clear here" : null }, num[b] && /^-?\d+(\.\d+)?$/.test(c) ? amount(c, places[b]) : c))))))),
      notes.map((n) => h("p", { class: "fi-note" }, n)), did > 0 && h("details", { class: "fi-did" }, h("summary", {}, "How it was read" + (t.left_out_total ? `, ${some(t.left_out_total, "row")} left out` : "")), h("ul", {}, t.rules.map((x) => h("li", {}, Co.sentence(x))), t.left_out.map((x) => h("li", {}, `Left out: row ${x.row}, ${x.why}`, x.text && h("q", {}, x.text))), t.left_out_total > t.left_out.length && h("li", {}, `and ${t.left_out_total - t.left_out.length} more rows`))));
  }
  const words = (p, open) => p.text.trim() ? open ? h("div", { class: "fi-words" }, marked(p.text, p.unsure)) : h("details", { class: "fi-did" }, h("summary", {}, "All words on this page"), h("div", { class: "fi-words" }, marked(p.text, p.unsure))) : h("p", { class: "mute" }, "No words on this page.");
  function pageRead(p, tables) { return [p.how === "scan" && h("p", { class: "fi-how" }, "Read from the picture", p.unsure.length > 0 && [". ", h("mark", {}, some(p.unsure.length, "piece")), " to check"]), tables.map((t) => tableOf(t, p.n)), words(p, !tables.length), p.cut && h("p", { class: "fi-note" }, "The rest of this page is in the text copy.")]; }
  function figure(f, n, side) {
    const [w, t] = f.sizes[n - 1] || [3, 4], img = h("img", { src: picture(f.id, n, LARGE), alt: f.count > 1 ? `Page ${n} of ${f.name}` : f.name, loading: n > 2 ? "lazy" : null, width: Math.round(w), height: Math.round(t), onerror: () => { fig.classList.add("is-lost"); fig.replaceChildren(h("p", { class: "mute" }, "This page could not be drawn.")); } });
    const fig = h("a", { class: "fi-pic", href: picture(f.id, n, LARGE), target: "_blank", rel: "noopener", title: "Open the picture by itself", style: `aspect-ratio:${w}/${t}` }, img); return fig;
  }
  function drawFile(el, f, read) {
    const [fit, more] = fits(f, read).map((l) => l.filter(Boolean)), ask = read && !read.error && askAbout(f), first = [...fit.slice(0, 1), ask, ...fit.slice(1)].filter(Boolean), rest = [...more, more.length && "-", ...always(f, f.can_change, f.from?.length > 0).filter((x) => !ask || x.text !== ask.text)].filter(Boolean), pics = f.count > 0 && f.sizes.length > 0;
    const facts = [WHAT[f.kind] || "File", f.count > 1 && some(f.count, "page"), size(f.size), f.private && "only you see it"].filter(Boolean).join(", "), made = f.from?.length ? ["Made by ", by(f.who), f.at && ` ${say(f.at)}`, " from ", f.from.slice(0, 3).flatMap((x, i) => [i ? ", " : "", link(x.name, "#/files/" + x.id)]), f.from.length > 3 && ` and ${f.from.length - 3} more`, "."] : [from(f), f.at && ` ${say(f.at)}`, "."];
    el.replaceChildren(h("header", { class: "head fi-head" }, h("div", {}, h("h1", { "data-record": f.id }, f.name), h("p", { class: "lead" }, facts, ". ", made)), h("div", { class: "acts" }, first.slice(0, 3).map((t, i) => btn([icon(t.icon), t.text], t.run, { class: i ? "" : "btn--main" })), h("button", { type: "button", class: "btn", "aria-haspopup": "menu", onclick: (e) => Look.menu(e.currentTarget, [...first.slice(3), ...rest]) }, "More", icon("more")))));
    const know = [f.note && !/^Found by its name/.test(f.note) && f.note, f.why, f.place && "This picture says where it was taken. Take the location out before you send it to somebody.", read?.error && read.error !== f.why && read.error, ...(read?.problems || []).filter((t) => !t.startsWith("Read from a picture of the page"))].filter(Boolean);
    if (know.length) el.append(h("ul", { class: "fi-know" + (f.why || read?.error ? " is-bad" : "") }, know.map((k) => h("li", {}, k))));
    if (f.locked) return; if (read?.inside?.length) el.append(h("section", { class: "part" }, h("h2", {}, "Files inside", h("small", {}, read.inside.length)), h("ul", { class: "plainlist" }, read.inside.map((n) => h("li", {}, n)))));
    if (pics) {
      const of = (n) => (read?.tables || []).filter((t) => t.pages.length ? t.pages.includes(n) : n === 1), text = new Map((read?.pages || []).map((p) => [p.n, p])), count = Math.min(f.count, f.sizes.length, shownPages);
      el.append(h("div", { class: "fi-open" }, Array.from({ length: count }, (_, i) => i + 1).map((n) => h("section", { class: "fi-page", "aria-label": f.count > 1 ? "Page " + n : null }, h("div", { class: "fi-side" }, f.count > 1 && h("h2", {}, `Page ${n}`), figure(f, n)), h("div", { class: "fi-read" }, !read ? Look.skeleton(n === 1 ? 5 : 2) : text.has(n) ? pageRead(text.get(n), of(n)) : read.error ? n === 1 && h("p", { class: "mute" }, "Nothing was read, so only the picture is shown.") : [of(n).map((t) => tableOf(t, n)), h("p", { class: "mute" }, "This page was not read.")])))));
      if (f.count > count) el.append(btn(`Show ${Math.min(30, f.count - count)} more pages`, () => { shownPages += 30; drawFile(el, f, read); }, { class: "fi-further" })); return;
    }
    if (!read) { el.append(Look.skeleton()); return; } if (read.error) { if (f.url) el.append(h("div", { class: "acts" }, btn([icon("down"), "Download"], () => save(f)))); return; }
    el.append(h("div", { class: "fi-solo" }, f.picture && h("img", { class: "fi-first", src: f.picture, alt: "The first slide" }), read.tables.map((t) => tableOf(t)), read.pages.map((p) => h("section", {}, read.pages.length > 1 && h("h2", {}, Co.sentence(p.label)), words(p, true)))));
  }
  const say = (v) => { const w = when(v); return w === "Yesterday" ? "yesterday" : /^\d\d:\d\d$/.test(w) ? "today at " + w : "on " + w; }; let shownPages = 30, open = "";

  /* ---- pages as cards ---- */
  let A = null; const LETTER = (i) => String.fromCharCode(65 + i % 26);
  async function arrangeWith(ids) {
    const files = await Promise.all(ids.map((id) => api("/files/" + enc(id)))); const bad = files.find((f) => f.why || !["pdf", "picture"].includes(f.kind)); if (bad) throw new Co.Fail(bad.why ? `${bad.name}: ${bad.why}` : `${bad.name} is no PDF and no picture, so its pages cannot be arranged.`, 422); return files;
  }
  const cards = (f, at) => Array.from({ length: f.count }, (_, i) => ({ k: `${at}.${i + 1}`, f: at, n: i + 1, turn: 0 }));
  function drawArrange(el) {
    const a = A, many = a.files.length > 1, grid = h("ol", { class: "fi-cards", "aria-label": "Pages, in order" }), bar = h("div", { class: "fi-tools" }), foot = h("p", { class: "mute fi-count", role: "status" });
    const keep = () => { a.back.push(JSON.stringify(a.pages)); if (a.back.length > 60) a.back.shift(); }, sel = () => a.pages.filter((p) => a.on.has(p.k));
    const change = (fn, focus) => { keep(); const was = document.activeElement?.closest?.(".fi-card")?.dataset.m; fn(); Look.move(grid, paint, "[data-m]"); const to = focus || was; if (to) grid.querySelector(`[data-m="${CSS.escape(to)}"] .fi-card__b`)?.focus({ preventScroll: !focus }); };
    const turn = (list, by) => change(() => list.forEach((p) => { p.turn = (p.turn + by + 360) % 360; })), out = (list) => { if (list.length === a.pages.length) { Co.said("Keep at least one page."); return; } const i = a.pages.indexOf(list[0]), next = a.pages.filter((p) => !list.includes(p))[Math.max(0, Math.min(i, a.pages.length - list.length - 1))]; change(() => { a.pages = a.pages.filter((p) => !list.includes(p)); list.forEach((p) => a.on.delete(p.k)); }, next?.k); };
    /* Moves the chosen ones together by one place. */
    const shift = (list, by) => { const at = list.map((p) => a.pages.indexOf(p)).sort((x, y) => x - y); if (by < 0 ? at[0] === 0 : at.at(-1) === a.pages.length - 1) return; change(() => { for (const i of by < 0 ? at : at.reverse()) a.pages.splice(i + by, 0, ...a.pages.splice(i, 1)); }); };
    const put = (list, before) => { if (list.some((p) => p.k === before)) return; change(() => { a.pages = a.pages.filter((p) => !list.includes(p)); const i = before ? a.pages.findIndex((p) => p.k === before) : a.pages.length; a.pages.splice(i, 0, ...list); }); };
    const undo_ = () => { a.pages = JSON.parse(a.back.pop()); a.on = new Set([...a.on].filter((k) => a.pages.some((p) => p.k === k))); Look.move(grid, paint, "[data-m]"); };
    let held = null; const clear = () => grid.querySelectorAll(".is-before, .is-after").forEach((x) => x.classList.remove("is-before", "is-after"));
    function paint() {
      grid.replaceChildren(...a.pages.map((p, i) => { const f = a.files[p.f], [w, t] = f.sizes[p.n - 1] || [3, 4], on = a.on.has(p.k), flip = p.turn % 180 !== 0, name = `${many ? f.name + ", " : ""}page ${p.n}`, one = () => a.on.has(p.k) ? sel() : [p];
        const card = h("li", { class: "fi-card" + (on ? " is-on" : ""), "data-m": p.k, draggable: "true" },
          h("button", { type: "button", class: "fi-card__b", "aria-pressed": String(on), "aria-label": `${i + 1}: ${name}${p.turn ? ", turned" : ""}`, onclick: () => { if (on) a.on.delete(p.k); else a.on.add(p.k); paint(); grid.querySelector(`[data-m="${CSS.escape(p.k)}"] .fi-card__b`)?.focus({ preventScroll: true }); }, onkeydown: (e) => key(e, i, p, one) },
            h("span", { class: "fi-card__p" }, h("img", { src: picture(f.id, p.n, SMALL), alt: "", loading: "lazy", draggable: "false", style: `aspect-ratio:${w}/${t};${w / t > (flip ? t / w : 1) ? "width:100%" : "height:100%"};transform:rotate(${p.turn}deg)${flip ? ` scale(${Math.min(w / t, t / w).toFixed(3)})` : ""}` }))),
          h("span", { class: "fi-card__f" }, h("b", {}, i + 1), many && h("i", { "data-f": p.f % 6, title: f.name }, LETTER(p.f)), h("button", { type: "button", class: "icon", tabindex: "-1", "aria-label": `Turn ${name}`, title: "Turn (R)", onclick: () => turn([p], 90) }, icon("turn")), h("button", { type: "button", class: "icon", tabindex: "-1", "aria-label": `Take out ${name}`, title: "Take out (Delete)", onclick: () => out([p]) }, icon("close"))));
        card.addEventListener("dragstart", (e) => { held = one(); e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", name); requestAnimationFrame(() => held?.forEach((x) => grid.querySelector(`[data-m="${CSS.escape(x.k)}"]`)?.classList.add("is-held"))); });
        card.addEventListener("dragover", (e) => { if (!held) return; e.preventDefault(); clear(); const r = card.getBoundingClientRect(); card.classList.add(e.clientX < r.left + r.width / 2 ? "is-before" : "is-after"); });
        card.addEventListener("drop", (e) => { if (!held) return; e.preventDefault(); e.stopPropagation(); const r = card.getBoundingClientRect(), after = e.clientX >= r.left + r.width / 2, list = held; held = null; const next = a.pages.slice(i + 1).find((x) => !list.includes(x)); put(list, after ? next?.k : p.k); });
        card.addEventListener("dragend", () => { held = null; clear(); grid.querySelectorAll(".is-held").forEach((x) => x.classList.remove("is-held")); }); return card; }));
      const s = sel(), n = s.length, tool = (ic, text, fn, off) => btn([icon(ic), h("span", {}, text)], fn, { class: "btn--small fi-do-" + ic, disabled: off });
      bar.replaceChildren(...[btn([icon("plus"), "Add pages"], (e) => addMore(e.currentTarget), { class: "btn--small" }), h("span", { class: "fi-tools__g" }, tool("turn", "Turn", () => turn(n ? s : a.pages, 90)), tool("back", "Earlier", () => shift(s, -1), !n), tool("chev", "Later", () => shift(s, 1), !n), tool("bin", "Take out", () => out(s), !n)), tool("undo", "Undo", undo_, !a.back.length), n > 0 && btn("Choose none", () => { a.on.clear(); paint(); }, { class: "btn--small btn--quiet not-phone" })].filter(Boolean));
      foot.textContent = `${some(a.pages.length, "page")}${n ? `, ${n} chosen` : ""}. Drag a page to its place, or choose it and press Earlier or Later.`;
    }
    function key(e, i, p, one) {
      const all_ = [...grid.querySelectorAll(".fi-card__b")], wide = Math.max(1, Math.round(grid.clientWidth / (grid.firstElementChild.offsetWidth + 16))), step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -wide, ArrowDown: wide }[e.key]; if (e.ctrlKey || e.metaKey) { if (e.key.toLowerCase() === "z" && a.back.length) { e.preventDefault(); undo_(); grid.querySelector(".fi-card__b")?.focus(); } return; }
      if (step && e.shiftKey) { e.preventDefault(); shift(one(), step < 0 ? -1 : 1); } else if (step) { e.preventDefault(); all_[Math.max(0, Math.min(all_.length - 1, i + step))].focus(); } else if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); out(one()); } else if (e.key.toLowerCase() === "r") { e.preventDefault(); turn(one(), 90); }
    }
    const more = async (ids) => { const files = await arrangeWith(ids); keep(); for (const f of files) { a.files.push(f); a.pages.push(...cards(f, a.files.length - 1)); } Co.redraw(); };
    async function addMore(at) {
      const list = (await api("/files")).files.filter((f) => f.kind === "pdf" || f.kind === "picture"); let q = ""; const ul = h("ul", { class: "fi-choose" }), take = async (id) => { sheet.close(); await more([id]); };
      const fill = () => ul.replaceChildren(...list.filter((f) => f.name.toLowerCase().includes(q)).slice(0, 60).map((f) => h("li", {}, h("button", { type: "button", onclick: () => Co.act(() => take(f.id)) }, badge(f), h("span", { class: "fi-name" }, h("b", {}, f.name), h("small", {}, `${size(f.size)}, ${when(f.at)}`)))))); fill();
      const sheet = Look.sheet({ title: "Add pages from", body: [h("input", { type: "search", class: "input", placeholder: "Name of the file", "aria-label": "Name of the file", oninput: (e) => { q = e.target.value.toLowerCase(); fill(); } }), ul], actions: [btn("From this computer", () => chooser({ multiple: true, accept: ".pdf,image/*" }, async (fs) => { sheet.close(); const got = await bring(fs, true); if (got.length) await more(got.map((f) => f.id)); })), btn("Close", () => sheet.close())] });
    }
    const name = h("input", { class: "input", "aria-label": "Name of the new PDF", value: a.name, maxlength: 120, oninput: (e) => { a.name = e.target.value; } }), saveIt = btn("Save as a new PDF", () => Co.act(async () => { saveIt.disabled = true; try { await make("arrange", a.files.map((f) => f.id), { plan: a.pages.map((p) => [p.f, p.n, p.turn]), name: a.name }, "Making the PDF"); A = null; } finally { saveIt.disabled = false; } }), { class: "btn--main" });
    el.append(h("header", { class: "head" }, h("div", {}, h("h1", { "data-record": a.key }, many ? "Join and arrange" : "Arrange pages"), h("p", { class: "lead" }, many ? a.files.map((f, i) => h("span", { class: "fi-of" }, h("i", { "data-f": i % 6 }, LETTER(i)), f.name)) : a.files[0].name))), bar, grid, foot, h("div", { class: "fi-save" }, h("label", {}, h("span", {}, "Name of the new PDF"), name), saveIt)); paint(); dropper(el, async (fs) => { const got = await bring([...fs].filter((f) => /pdf|image/.test(f.type)), true); if (got.length) await more(got.map((f) => f.id)); });
  }

  /* ---- personal details ---- */
  let C = null; const HEADS = { email: "Email addresses", phone: "Phone numbers", id: "ID and passport numbers", card: "Card numbers", bank: "Bank accounts", name: "These may be names. Tick the ones to cover" };
  function drawCover(el) {
    const c = C, f = c.f, on = c.on, box = h("div", { class: "fi-finds" }), count = h("span", {}), go = btn("Make the covered copy", () => Co.act(async () => { go.disabled = true; try { await make("cover", [f.id], { picks: c.found.filter((x, i) => on.has(i)).map((x) => ({ kind: x.kind, text: x.text })), also: c.also, to: c.to }, "Covering, and reading it again to check"); C = null; } finally { tell(); } }), { class: "btn--main" });
    const tell = () => { const n = on.size + c.also.split("\n").filter((x) => x.trim()).length; count.textContent = n ? `${some(n, "thing")} will be covered, everywhere in the file.` : "Nothing is chosen yet."; go.disabled = !n; };
    const wide = new Set(); const paint = () => { box.replaceChildren(...Object.keys(HEADS).map((kind) => { const list = c.found.map((x, i) => [x, i]).filter(([x]) => x.kind === kind); if (!list.length) return null; const some_ = list.filter(([, i]) => on.has(i)).length, head = h("input", { type: "checkbox", class: "check", checked: some_ === list.length, onchange: (e) => { list.forEach(([, i]) => e.target.checked ? on.add(i) : on.delete(i)); paint(); } }); head.indeterminate = some_ > 0 && some_ < list.length;
      return h("fieldset", {}, h("legend", {}, h("label", {}, head, HEADS[kind], h("small", {}, some_ === list.length ? list.length : `${some_} of ${list.length}`))), h("ul", {}, list.slice(0, wide.has(kind) ? 2000 : 24).map(([x, i]) => h("li", {}, h("label", {}, h("input", { type: "checkbox", class: "check", checked: on.has(i), onchange: (e) => { if (e.target.checked) on.add(i); else on.delete(i); paint(); } }), h("span", {}, x.text), h("small", {}, [x.where.slice(0, 3).join(", ") + (x.where.length > 3 ? " and more" : ""), x.places > 1 && `${x.places} times`].filter(Boolean).join(", ")))))), list.length > 24 && !wide.has(kind) && btn(`Show all ${list.length}`, () => { wide.add(kind); paint(); }, { class: "btn--small btn--quiet" })); }).filter(Boolean)); tell(); };
    const pics = f.kind === "pdf" || f.kind === "picture", kinds = pics ? [["same", "The pages with black boxes", "The pages become pictures with the boxes painted in. Nothing stays under them."], ["text", "A text copy", "The words, with [phone 1] and [email 1] in place of what is covered."]] : f.kind === "sheet" ? [["same", "Excel, sheet by sheet", "The same cells with [phone 1] in place of what is covered. No notes, hidden parts or formulas go along."], ["text", "A text copy", "The words, for a mail or a chat."]] : [["same", "A text copy", "The words, with [phone 1] and [email 1] in place of what is covered."]]; if (c.tables && f.kind !== "sheet") kinds.push(["tables", "Excel of its tables", "Only the tables, covered in the same way."]);
    Co.add(el, [h("header", { class: "head" }, h("div", {}, h("h1", { "data-record": f.id }, "Cover personal details"), h("p", { class: "lead" }, link(f.name, "#/files/" + f.id), ". The file itself stays as it is."))), c.told.length > 0 && h("ul", { class: "fi-know" }, c.told.map((t) => h("li", {}, t))),
      h("div", { class: "fi-cover" }, h("div", {}, c.found.length ? box : h("p", { class: "fi-none" }, "No email, phone, ID, card or bank number was found. You can still write words to cover."), h("label", { class: "fi-also" }, h("b", {}, "Cover these words too"), h("small", {}, "One on each line: a name, an address, a price"), h("textarea", { class: "input", rows: 3, maxlength: 4000, "data-k": "fial", oninput: (e) => { c.also = e.target.value; tell(); } }, c.also))),
        h("aside", {}, h("fieldset", { class: "fi-kindof" }, h("legend", {}, "What to make"), kinds.map(([k, t, more]) => h("label", {}, h("input", { type: "radio", name: "to", value: k, checked: c.to === k, onchange: () => { c.to = k; } }), h("span", {}, h("b", {}, t), h("small", {}, more))))), h("p", { class: "mute", role: "status" }, count), go, h("p", { class: "mute small" }, "Look through the copy before you send it. Fixed rules find most details, not every one.")))]); paint();
  }

  /* ---- the page ---- */
  const parts = (id) => { const [f, what = ""] = id.split("/"); return [f, what]; };
  Co.page("files", { title: "Files", icon: "files", up: (r) => { const [f, what] = parts(r.id); return what ? "files/" + f : "files"; }, get draw() { const [id, what] = parts(Co.route().id); return id && !what ? undefined : draw; }, async render(el, r, again) {
    const [id, what] = parts(r.id); if (!id) { [all] = await Promise.all([api("/files"), Co.bills?.load()]); for (const k of picked) if (!all.files.some((f) => f.id === k)) picked.delete(k); return drawList(el, r); }
    if (what === "pages") { const ids = [id, ...(r.q.get("with") || "").split(",").filter(Boolean)], key = ids.join(); if (A?.ids !== key) { const files = await arrangeWith(ids); A = { ids: key, key: id, files, pages: files.flatMap(cards), on: new Set(), back: [], name: files[0].name.replace(/\.[^.]+$/, "") + (files.length > 1 ? " joined" : " arranged") }; } return drawArrange(el); }
    const f = await api("/files/" + enc(id));
    if (what === "cover") { if (C?.f.id !== id) { const [got, read] = await Promise.all([api(`/files/${enc(id)}/private`), reading(id)]); C = { f, found: got.found, told: got.told, on: new Set(got.found.map((x, i) => x.tick ? i : -1).filter((i) => i >= 0)), also: "", to: "same", tables: read.tables.length > 0 }; } return drawCover(el); }
    if (what) throw new Co.Fail("There is nothing at this address.", 404); if (open !== id) { open = id; shownPages = 30; }
    Look.context({ kind: "files", id, name: f.name }); const body = h("div", { class: "fi-file" }); el.append(body); const old = reads.has(id) && await Promise.race([reading(id), new Promise((done) => setTimeout(done, 60, null))]); drawFile(body, f, old || null);
    if (!old && !f.locked && !(f.why && f.kind === "pdf")) reading(id).then((read) => { if (Co.route().id === id && body.isConnected || !body.isConnected && Co.route().id === id) drawFile(body, f, read); });
  } });
  function draw(el, r) { const [id, what] = parts(r.id); if (!id) drawList(el, r); else if (what === "pages") drawArrange(el); else if (what === "cover") drawCover(el); }
  Look.key("Shift Left", "Move a page one place earlier", null, "Files"); Look.key("Shift Right", "Move a page one place later", null, "Files"); Look.key("R", "Turn a page", null, "Files"); Look.key("Delete", "Take a page out", null, "Files");
  Look.command((q) => /^(?:add |new )?(?:file|scan|photo|pdf)/i.test(q) ? [{ name: "Add a file", icon: "files", go: choose }, { name: "Open Files", icon: "files", go: () => Co.go("files") }] : []);
  Co.files = { open: (id) => Co.go("files/" + id), add };
})();

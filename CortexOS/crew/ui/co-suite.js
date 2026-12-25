"use strict";
/* The other Netie apps: their lines in the menu at the top left, the owner's page that lists them (#/suite), and what another app
   hands over (#/jobs?new=...). The contract is docs/SUITE.md. The other apps show the same menu with packages/netie_bar/netie-bar.js.

   Co.suite.menu()           lines for Look.menu, the apps first
   Co.suite.url              (id, path): the address of another app, by the name this person came in by; "" when it is not in the list
   Co.suite.dms(figures)     "Open in DMS" for figures, each {name, question, space}: null when there is no question, or no DMS in the list.
                             Without figures: the same words unseen, to keep their place while the figures are on their way
   Co.suite.care()           a section for the Care page, for an owner */
(() => {
  const { h, btn, api, svg } = Co;
  /* The drawings are the ones of netie-bar.js (tests/test_crew_suite_ui.py compares them). */
  const ICON = {
    crew: "M8.5 6a2.7 2.7 0 1 0 0 5.4a2.7 2.7 0 0 0 0-5.4M3.5 18.5c.4-2.8 2.3-4.2 5-4.2s4.6 1.4 5 4.2M16 7.2a2.3 2.3 0 0 1 0 4.5M16.8 14.6c2 .3 3.3 1.6 3.7 3.9",
    dms: "M4 20h16M6.5 16.5V12M12 16.5V5M17.5 16.5V9",
    airgpt: "M4 5.5h16v11H11l-4 3.5v-3.5H4zM8.5 11h.01M12 11h.01M15.5 11h.01",
    deck: "M3.5 5h17M5 5v10.5h14V5M12 15.500v4M9 19.500h6M8.500 12l2.500-2.500 2 2 2.500-3",
    meet: "M12 4a2.6 2.6 0 0 0-2.6 2.6v4.8a2.6 2.6 0 0 0 5.2 0V6.6A2.6 2.6 0 0 0 12 4M6.5 11.5a5.5 5.5 0 0 0 11 0M12 17v3",
    track: "M6 20.500V4.500M6 5.500h11.500l-2.500 3.500 2.500 3.500H6",
    vault: "M5 10.5h14v9H5zM8 10.5V8a4 4 0 0 1 8 0v2.5M12 14v2.5",
  };
  const tile = (id, cls = "") => h("i", { class: "sw__i" + cls, "aria-hidden": "true" }, svg("svg", { viewBox: "0 0 24 24", class: "ico" }, svg("path", { d: ICON[id] })));

  /* ---- the list ---- */
  const S = { here: "crew", apps: [], can: {} }, LATE = new Set(); let busy = null, known = false;
  const load = () => busy ??= api("/suite").then((got) => { Object.assign(S, got); for (const a of S.apps) fill(a); }, () => { /* what was known stays */ }).finally(() => { busy = null; known = true; for (const show of LATE) show(); LATE.clear(); });
  const other = (id) => S.apps.find((a) => a.id === id && a.id !== S.here);
  /* Somebody who came in by another name of the same machine (its number, a cable) goes on by that name. */
  function way(url) {
    const mine = S.apps.find((a) => a.id === S.here), to = new URL(url), home = mine && new URL(mine.url).hostname;
    if (home && to.hostname === home && home !== location.hostname) { to.protocol = location.protocol; to.hostname = location.hostname; }
    return to.href;
  }

  /* ---- from a figure to its question in DMS: <dms>/#ask=<question>&space=<id>. Only a link: the person presses there to ask ---- */
  const LONGEST = 2000, enc = encodeURIComponent, beside = (href) => ({ href, target: "_blank", rel: "noopener noreferrer" });   /* Crew stays open next to it */
  function asking(f) { const dms = way(other("dms").url), all = new URL(`#ask=${enc(f.question.trim())}${f.space ? "&space=" + enc(f.space) : ""}`, dms).href; return all.length > LONGEST ? dms : all; }
  function dms(figures) {
    if (known && !other("dms")) return null; if (!figures) return h("span", { class: "in-dms", "data-late": "" }, "Open in DMS");
    const some = [...new Map(figures.filter((f) => f.question?.trim()).map((f) => [f.question.trim(), f])).values()]; if (!some.length) return null;
    const one = some.length === 1 && some[0], words = h("span"), ask = () => Look.menu(el, some.map((f) => ({ text: f.name, run: () => h("a", beside(asking(f))).click() })), { title: words.textContent });
    const el = one ? h("a", { class: "in-dms", title: one.question }, words, Look.icon("open")) : h("button", { type: "button", class: "plain in-dms", "aria-haspopup": "menu", onclick: ask }, words, Look.icon("open"));
    /* While the list is on its way the words keep their place and are not seen, so nothing moves when it comes. */
    const show = () => { const there = other("dms"); el.toggleAttribute("data-late", !there); words.textContent = "Open in " + (there?.name || "DMS"); if (one && there) for (const [k, v] of Object.entries({ ...beside(asking(one)), "aria-label": `${words.textContent}: ${one.name}` })) el.setAttribute(k, v); };
    show(); if (!known) LATE.add(show); return el;
  }

  /* ---- the menu ---- */
  const SHOWN = new Map();   /* id: the words and the tile of the menu that was opened last. They change in place when news comes */
  function fill(a) {
    const [words, pic] = SHOWN.get(a.id) || []; if (!words?.isConnected && words?.childElementCount) return;
    const down = a.up === false && a.id !== S.here; words?.classList.toggle("is-down", down); pic?.classList.toggle("is-down", down);
    words?.replaceChildren(h("span", { class: "sw__t" }, a.name), ...(down ? [h("small", {}, "Not answering")] : []), ...(a.needs ? [h("b", { class: "sw__n", "aria-hidden": "true" }, a.needs > 99 ? "99+" : a.needs), h("span", { class: "sr" }, a.needs === 1 ? " 1 needs you" : ` ${a.needs} need you`)] : []));
  }
  function menu() {
    const lines = [], many = S.apps.length > 1; SHOWN.clear();
    if (many) for (const a of S.apps) {
      const here = a.id === S.here, words = h("span", { class: "sw__w", title: a.about }), pic = tile(a.id, here ? " is-here" : ""); SHOWN.set(a.id, [words, pic]); fill(a);
      lines.push({ text: words, icon: pic, ...(here ? { on: true } : { href: way(a.url) }) });
    }
    if (S.can.change) lines.push({ text: many ? "Edit apps" : "Add Netie apps", icon: many ? "edit" : "plus", run: () => Co.go("suite") });
    load(); return lines.length ? [...lines, "-"] : [];
  }

  /* ---- the owner's page ---- */
  let D = null;
  const own = () => location.origin + "/app", plain = (a) => ({ id: a.id, name: a.name, url: a.url || own(), about: a.about, health: a.health, viewers: a.viewers });
  const how = (a) => a.id === D.here ? ["here", "This app"] : a.up ? ["up", "Works"] : a.up === false ? ["down", "Not answering"] : ["", "Not checked"];
  async function keep(apps, said, drop = []) {
    const was = D.apps.map(plain); D = await api("/suite/setup", { method: "PUT", json: { seen: D.seen, apps: apps.map(plain), drop } });
    if (Co.route().page === "suite") Co.redraw(); load(); if (said) Co.said(said, drop.length ? null : { text: "Undo", run: () => keep(was, "Put back as it was") });
  }
  const put = (a, more) => D.apps.map((x) => x.id === a.id ? { ...x, ...more } : x);
  const shift = (a, by) => { const xs = [...D.apps], i = xs.indexOf(a), to = i + by; if (to < 0 || to >= xs.length) return null; xs.splice(to, 0, xs.splice(i, 1)[0]); return Co.act(() => keep(xs, "")); };
  /* What people paste is cut to the front page: a sign-in or a key would stand behind ? or #. */
  const tidy = (v) => { v = v.trim().split(/[?#]/)[0]; return !v || /^[a-z][a-z0-9+.-]*:\/\//i.test(v) ? v : (v.split(/[:/]/)[0] === location.hostname ? location.protocol : "http:") + "//" + v; };
  function edit(a, id = "") {
    const free = D.free.map((f) => [f.id, f.name]);
    return Co.form({
      title: a ? a.name : "Add an app", ok: a ? "Save" : "Add", values: a ? { url: a.url || own(), name: a.name, about: a.about, health: a.health } : null,
      fields: [!a && { name: "id", label: "App", options: free, value: id || free[0][0] }, { name: "url", label: "Address", hint: "Its front page, as people open it", required: true, mode: "url", placeholder: `${location.protocol}//${location.hostname}:8090` },
        { name: "name", label: "Name", max: 40, more: true }, { name: "about", label: "What it is for", max: 80, more: true }, { name: "health", label: "Health address", hint: "Where this computer asks if it runs. Empty: the address above", mode: "url", more: true }].filter(Boolean),
      submit: async (_, now) => {
        const next = { ...now, url: tidy(now.url), health: tidy(now.health) }, name = next.name || a?.name || D.free.find((f) => f.id === now.id).name;
        await keep(a ? put(a, next) : [...D.apps, { viewers: false, ...next }], ""); Co.act(() => test({ ...next, name }, a ? "Saved. " : `${name} is in the menu. `));
      },
    });
  }
  async function test(a, before = "") {
    const got = await api("/suite/try", { json: { url: a.url || own(), health: a.health || "" } }); Co.said(before + (before ? got.say : `${a.name}: ${got.say}`));
    if (Co.route().page === "suite") await Co.refresh();
  }
  /* AirGPT stands on a person's own computer and has a list of its own. It gets this one by its address, shows it, and keeps it when they press. */
  const over = (a) => way(a.url) + "#apps=" + encodeURIComponent(JSON.stringify({ apps: D.apps.map((x) => ({ id: x.id, name: x.name, url: x.url || own(), about: x.about, viewers: x.viewers })) }));
  const takeOut = (a) => Co.act(() => keep(D.apps.filter((x) => x !== a), `${a.name} is out of the menu`));
  const doings = (a) => { const i = D.apps.indexOf(a), here = a.id === D.here; return [!here && { text: "Open", icon: "open", href: way(a.url) }, { text: "Edit", icon: "edit", run: () => edit(a) }, !here && { text: "Test", icon: "care", run: () => Co.act(() => test(a)) }, a.id === "airgpt" && { text: "Give it this list", icon: "suite", href: over(a) }, D.apps.length > 1 && "-", D.apps.length > 1 && { text: "Move up", icon: "up", off: !i, run: () => shift(a, -1) }, D.apps.length > 1 && { text: "Move down", icon: "dn", off: i === D.apps.length - 1, run: () => shift(a, 1) }, !here && "-", !here && { text: "Take out", icon: "bin", bad: true, run: () => takeOut(a) }]; };

  /* A row goes with the hand on its grip, and the others make room. It is they who move in the list: a row that is taken out loses the hand. */
  function lift(e, row, a) {
    if (e.button) return; const grip = e.currentTarget, list = row.parentElement, before = [...list.children]; let from = e.clientY; e.preventDefault(); grip.focus({ preventScroll: true }); grip.setPointerCapture(e.pointerId); row.classList.add("is-held");
    const go = (ev) => {
      const y = ev.clientY - from, next = y > 0 ? row.nextElementSibling : row === list.children[1] ? null : row.previousElementSibling;   /* the heads of the columns stay on top */
      if (next && Math.abs(y) > next.offsetHeight / 2) { const tall = y > 0 ? next.offsetHeight : -next.offsetHeight; if (y > 0) row.before(next); else row.after(next); from += tall; if (!Look.calm()) next.animate([{ transform: `translateY(${tall}px)` }, { transform: "none" }], { duration: 180, easing: "cubic-bezier(.2,.7,.2,1)" }); }
      row.style.transform = `translateY(${ev.clientY - from}px)`;
    };
    const end = (ev) => {
      grip.removeEventListener("pointermove", go); grip.removeEventListener("pointerup", end); grip.removeEventListener("pointercancel", end); row.classList.remove("is-held"); row.style.transform = "";
      const now = [...list.children]; if (ev.type === "pointercancel") return list.replaceChildren(...before); if (now.every((x, i) => x === before[i])) return undefined;
      return Co.act(() => keep(now.slice(1).map((x) => D.apps.find((y) => y.id === x.dataset.id)), ""));
    };
    grip.addEventListener("pointermove", go); grip.addEventListener("pointerup", end); grip.addEventListener("pointercancel", end);
  }
  function row(a) {
    const [mark, word] = how(a), here = a.id === D.here, may = D.can.change;
    const el = h("li", { class: "sw__r", "data-id": a.id, "data-m": "sw" + a.id },
      may && D.apps.length > 1 && h("button", { type: "button", class: "icon sw__grip", "data-k": "swg" + a.id, "aria-label": `Move ${a.name}: up and down keys`, title: "Drag to move", onpointerdown: (e) => lift(e, el, a), onkeydown: (e) => { if (e.key === "ArrowUp" || e.key === "ArrowDown") { e.preventDefault(); e.stopPropagation(); shift(a, e.key === "ArrowUp" ? -1 : 1); } } }, svg("svg", { viewBox: "0 0 24 24", class: "ico" }, svg("path", { d: "M9 7h.01M15 7h.01M9 12h.01M15 12h.01M9 17h.01M15 17h.01" }))),
      tile(a.id, here ? " is-here" : a.up === false ? " is-down" : ""), h("div", { class: "sw__what" }, may ? h("button", { type: "button", class: "plain name", "data-k": "swn" + a.id, "data-row": a.id, onclick: () => edit(a) }, a.name) : h("b", {}, a.name), h("span", { class: "r__m" }, (a.url || own()).replace(/^https?:\/\//, "").replace(/\/$/, ""))),
      h("span", { class: "sw__how", "data-is": mark, title: mark ? null : "Netie cannot see it from here" }, word),
      here ? h("span", { class: "sw__see" }, h("span", { class: "sw__say" }, "Viewers"), "Always") : h("label", { class: "sw__see" }, h("span", { class: "sw__say" }, "Viewers"), h("input", { type: "checkbox", class: "flip", role: "switch", checked: a.viewers, disabled: !may, "aria-label": `Viewers see ${a.name}`, "data-k": "swv" + a.id, onchange: (e) => Co.act(() => keep(put(a, { viewers: e.target.checked }), `${a.name}: ${e.target.checked ? "viewers see it" : "hidden from viewers"}`)) })),
      may && Co.moreBtn(a.name, () => doings(a)));
    return el;
  }
  function draw(el) {
    const may = D.can.change, sick = ["broken", "big", "closed"].includes(D.state), alone = D.apps.length < 2 && !D.left_out.length && !sick;
    const fix = (x) => x.kept ? btn("Edit", () => edit(D.apps.find((a) => a.id === x.id)), { class: "btn--small" }) : [D.free.some((f) => f.id === x.id) && btn("Edit", () => edit(null, x.id), { class: "btn--small" }), btn("Take out", () => Co.act(() => keep(D.apps, "Taken out", [x.line])), { class: "btn--small" })];
    Co.add(el, [Co.head("Netie apps", "", may && !alone && !sick && D.free.length > 0 && btn("Add app", () => edit(null), { class: "btn--main" })),
      sick && h("div", { class: "note note--ask sw__sick", role: "status" }, h("p", {}, D.say), may && btn("Start a new list", () => Co.act(() => keep(D.apps, "A new list. The old file is kept beside it")))),
      !may && !sick && h("p", { class: "mute" }, "Whoever set Netie up keeps this list."),
      alone ? Co.empty("Only Crew so far", "Add DMS, AirGPT or another Netie app. Each one is then a press away in all of them.", may && btn("Add app", () => edit(null), { class: "btn--main" }))
        : !sick && h("ul", { class: "rows sw", role: "list" }, h("li", { class: "sw__top", "aria-hidden": "true" }, h("span", {}, "App"), h("span", {}, "Now"), h("span", {}, "Viewers")), D.apps.map(row)),
      D.left_out.length > 0 && Co.section("Left out", "", h("ul", { class: "rows", role: "list" }, D.left_out.map((x) => h("li", { class: "sw__l" }, h("div", {}, h("b", {}, x.name), h("span", {}, x.why)), may && h("div", { class: "acts" }, fix(x))))))].filter(Boolean));
  }
  Co.page("suite", { title: "Netie apps", icon: "suite", draw, async render(el) { D = await api("/suite/setup"); draw(el); } });
  Object.assign(Look.ICONS, { suite: "M5 5h5.5v5.5H5zM13.5 5H19v5.5h-5.5zM5 13.5h5.5V19H5zM13.5 13.5H19V19h-5.5z", up: "M12 19V6M7 10.5L12 5.500l5 5", dn: "M12 5v13M7 13.500l5 5 5-5" });
  const care = () => S.can.change && Co.section("Netie apps", "One menu for all of them.", h("a", { class: "btn btn--small", href: "#/suite" }, "Open Netie apps"));

  /* Search finds them too. */
  Look.command((q) => { const low = q.trim().toLowerCase(); return low.length < 2 ? [] : S.apps.filter((a) => a.id !== S.here && `${a.name} ${a.about}`.toLowerCase().split(/[\s,]+/).concat(a.name.toLowerCase()).some((w) => w.startsWith(low))).map((a) => ({ name: "Open " + a.name, more: a.about, kind: "App", icon: "open", go: () => location.assign(way(a.url)) })); });

  /* ---- handed over: #/jobs?new=<text>&from=<app>&ref=<their address>. It only fills a box; the person reads it and presses ---- */
  const MOST = 4000;
  /* What a person cannot see is taken out, so that what stands in the box is all there is. */
  const seen = (t) => t.slice(0, MOST * 2).replace(/\r\n?/g, "\n").replace(/[^\P{C}\n\t\u200c\u200d]/gu, "").replace(/\n{3,}/g, "\n\n").trim().slice(0, MOST);
  function back(from, ref) {
    const a = other(from); if (!a || ref.length > 2000) return null;
    try { const to = new URL(ref); return /^https?:$/.test(to.protocol) && !to.username && !to.password && [a.url, way(a.url)].some((u) => new URL(u).origin === to.origin) ? { name: a.name, url: to.href } : null; } catch { return null; }
  }
  async function handed() {
    const r = Co.route(); if (r.page !== "jobs" || !r.q.has("new")) return;
    const text = seen(r.q.get("new")), from = r.q.get("from") || "", ref = r.q.get("ref") || ""; Co.setQuery({ new: "", from: "", ref: "" });   /* a reload or Back does not fill it again */
    if (!text) return; await Promise.all([load(), Co.known]);   /* who this is decides what is said next, and on a slow line that takes its time */
    const here = () => Co.route().page === "jobs"; while (here() && !document.querySelector("#page .page--jobs")) await new Promise((ok) => setTimeout(ok, 100));
    if (!here()) return;   /* somebody who went on meanwhile stays where they are */
    if (Co.access?.role === "viewer") return Co.said("You can read here but not give work");
    if (Co.jobs?.make) Co.jobs.make(text, { way: back(from, ref) }); else Co.askHelper(text);
  }
  addEventListener("hashchange", handed);
  addEventListener("DOMContentLoaded", () => {
    /* On a phone the same tile, the logo, stands at the top left. */
    const ws = document.getElementById("barWs"); ws.replaceChildren(Look.face("still", { size: 26, live: true })); for (const el of [ws, document.getElementById("brand")]) el.setAttribute("aria-label", "Netie apps and workspace");
    load(); handed();
  });

  Co.suite = { menu, load, care, tile, dms, url: (id, path = "") => { const a = other(id); return a ? new URL(path, way(a.url)).href : ""; }, get apps() { return S.apps; } };
})();

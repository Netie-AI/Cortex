"use strict";
/* The menu and the workspace. Two editions of one app, "business" and "personal": the same pages, another short menu and
   other words. Every tool has a line on the More page and a pin that puts it in the menu. Hiding is not a
   permission. Also here: the workspace switcher, the + of a phone, and how to put Netie on a device. */
(() => {
  const { h, btn, api } = Co, $ = (id) => document.getElementById(id), mine = () => Co.edition === "personal";
  const MAIN = { business: ["today", "messages", "jobs", "mail", "tasks", "customers", "stock", "machines", "numbers", "docs"], personal: ["messages", "today", "jobs", "tasks", "calendar", "docs", "meetings", "docs/files"] };
  const TABS = { business: ["today", "messages", "jobs", "mail"], personal: ["messages", "today", "jobs", "tasks"] };
  const NAMED = { personal: { today: "Today", docs: "Notes", "docs/files": "Files" } };
  const FOR_BUSINESS = ["customers", "deals", "numbers", "billing", "bills", "stock", "machines", "constructor", "demo"];
  const ABOUT = {
    today: "Everything that waits for you, in one list", messages: "Talk to Netie and your helpers", mail: "Read mail and send the replies you agree", calendar: "Your days, appointments and booking pages", tasks: "What needs doing, who does it and by when",
    plan: "See the week ahead and accept what is proposed", customers: "Who you sell to and everything said with them", deals: "What may be sold, stage by stage", stock: "What is on the shelves, and what comes and goes", machines: "Which machine stands still, and since when",
    docs: "Write and keep notes, plans and price lists", "docs/files": "Everything that was added or made", tables: "Your own lists with columns, like a spreadsheet", numbers: "Sales, money owed and other figures", flows: "Steps that run by themselves and ask before acting",
    constructor: "The things your company has, and work built on them", apps: "Small pages made for your own work", films: "Short videos made from your slides", web: "Look something up online, with where it was found", computers: "Browsers that helpers may work in",
    laptop: "Let a helper work on this computer, one step you allow at a time", skills: "Written ways of doing a job, for helpers", past: "Old documents, searchable", "north-star": "What matters most now", jobs: "What your helpers work on, from the plan to the result", trail: "Campaigns and videos, step by step", setup: "Bring in your files and get your first figures",
    vault: "Keys and passwords, kept locked", activity: "Who changed what, and when", care: "Health of this copy, backups and support", data: "Where it is kept, what leaves, export and delete", meetings: "Record a meeting and keep what was agreed", billing: "Find work that was done and never invoiced", bills: "Supplier bills against orders and deliveries", demo: "A made-up factory to show an owner in 5 minutes",
  };
  const ws = { pins: [], others: [], space: "" }; let brand = "", prompt_ = null;
  Co.edition = "business";

  const link = (p) => document.querySelector(p === "docs/files" ? '#rail a[data-go="docs/files"]' : `#rail a[data-page="${CSS.escape(p)}"]`);
  const there = (p) => { const a = link(p); return !!a && !a.hidden && !!Co.pages[p.split("/")[0]]; };
  const all = () => [...document.querySelectorAll("#rail a[data-page], #rail a[data-go]")].map((a) => a.dataset.page || a.dataset.go).filter((p) => p !== "tools" && there(p));
  const nameOf = (p) => link(p)?.querySelector("span")?.textContent.trim() || p;
  const kept = { get() { try { return JSON.parse(localStorage.getItem("netie:pins") || "[]"); } catch { return []; } }, set(v) { try { localStorage.setItem("netie:pins", JSON.stringify(v)); } catch { /* a private window */ } } };
  const inMenu = (p) => MAIN[Co.edition].includes(p);
  async function pin(p, on) {
    ws.pins = on ? [...new Set([...ws.pins, p])] : ws.pins.filter((x) => x !== p); kept.set(ws.pins); apply();
    try { await api("/company/pins", { method: "PUT", json: { pins: ws.pins } }); } catch { /* kept in this browser */ }
  }

  /* The menu is the same links in another order. What has no line here is under More. */
  function apply() {
    const rail = $("rail"), rest = rail.querySelector("a.rail__all"); document.body.dataset.edition = Co.edition;
    if (!rail.querySelector('a[data-go="docs/files"]')) { const a = rail.querySelector('a[data-page="docs"]').cloneNode(true); delete a.dataset.page; a.dataset.go = "docs/files"; a.href = "#/docs/files"; a.hidden = false; a.querySelector("span").textContent = "Files"; a.querySelector("path").setAttribute("d", "M4 6.5h5.500l2 2.500H20v10H4z"); rest.before(a); }
    for (const a of rail.querySelectorAll("a[data-page], a[data-go]")) {
      const p = a.dataset.page || a.dataset.go, span = a.querySelector("span"); if (p === "tools") continue;
      span.dataset.name ??= span.textContent; span.textContent = (Object.hasOwn(NAMED[Co.edition] || {}, p) && NAMED[Co.edition][p]) || span.dataset.name; a.classList.add("rail__off"); a.classList.toggle("rail__tab", TABS[Co.edition].includes(p));
    }
    for (const p of [...MAIN[Co.edition], ...ws.pins.filter((x) => !inMenu(x))]) if (there(p)) { const a = link(p); a.classList.remove("rail__off"); rest.before(a); }
    Co.mark(); Co.count();
  }
  const home = () => mine() ? "messages/netie" : "today";

  async function load() {
    try { const got = await api("/company/workspace"); Co.edition = got.edition; ws.pins = got.pins || kept.get(); ws.others = got.others; ws.space = got.space; ws.ask = got.ask; }
    catch { ws.pins = kept.get(); /* a server without editions: business, as it was */ }
    apply(); if (ws.ask) ask(); api("/outputs/brand").then((b) => { brand = b?.name || ""; $("brandName").textContent = brand || "Netie"; }, () => {});
    landing();
  }

  /* The first start of an empty copy asks one thing. It stands at the foot and stops nothing. */
  function ask() {
    const answer = (edition) => Co.act(async () => { el.remove(); await api("/company/workspace", { method: "PUT", json: { edition } }); Co.edition = edition; apply(); await Co.go(home()); });
    const el = h("section", { class: "remind ask-ws", role: "dialog", "aria-label": "For yourself or for a company?" }, h("p", {}, h("b", {}, "For yourself or for a company?"), h("small", {}, "You can change this at any time, at the top.")), h("div", {}, btn("For myself", () => answer("personal"), { class: "btn--main" }), btn("For a company", () => answer("business"))));
    document.body.append(el);
  }
  async function choose(edition) {
    if (edition === Co.edition) return;
    await Co.act(async () => { await api("/company/workspace", { method: "PUT", json: { edition } }); Co.edition = edition; apply(); await Co.go(home()); Co.said(edition === "personal" ? "This is now a personal workspace" : "This is now a business workspace", { text: "Undo", run: () => choose(edition === "personal" ? "business" : "personal") }); });
  }
  const open = (space) => Co.act(async () => { await api("/company/space", { method: "PUT", json: { space_id: space } }); history.replaceState(null, "", "/app"); location.reload(); });

  /* ---- putting it on a device. No app store: every system can do it from the browser ---- */
  const installed = () => matchMedia("(display-mode: standalone), (display-mode: window-controls-overlay)").matches || navigator.standalone === true;
  function steps(ua = navigator.userAgent, touch = navigator.maxTouchPoints) {
    if (/iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && touch > 1)) return ["iPhone or iPad", ["Open this page in Safari.", "Press the Share button.", "Choose Add to Home Screen, then Add."]];
    if (/Android/.test(ua)) return ["Android", ["Open this page in Chrome.", "Open the browser menu, the three dots.", "Choose Add to Home screen, then Install."]];
    if (/Macintosh/.test(ua)) return ["Mac", /Chrome|Edg\//.test(ua) ? ["Press the install icon at the right of the address bar.", "Choose Install."] : ["In Safari, open the File menu.", "Choose Add to Dock."]];
    const name = /Windows/.test(ua) ? "Windows" : "Linux";
    return [name, /Firefox/.test(ua) ? ["Firefox cannot install web apps here.", "Open this page in Chrome or Edge.", "Press the install icon at the right of the address bar."] : ["Press the install icon at the right of the address bar.", "Choose Install. Netie then opens in its own window."]];
  }
  addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); prompt_ = e; });
  function install() {
    const [system, list] = steps(), s = Look.sheet({ title: "Install Netie on " + system, body: h("ol", { class: "install" }, list.map((t) => h("li", {}, t))), actions: [btn("Close", () => s.close()), prompt_ && btn("Install now", async () => { s.close(); await prompt_.prompt(); prompt_ = null; }, { class: "btn--main" })].filter(Boolean) });
  }
  Co.install = { steps, open: install };

  function switcher(at) {
    Look.menu(at, [
      ...Co.suite.menu(),
      { text: "Business", icon: "customers", on: !mine(), run: () => choose("business") }, { text: "Personal", icon: "person", on: mine(), run: () => choose("personal") },
      ws.others.length > 0 && "-", ...ws.others.map((o) => ({ text: `Open ${o.space} (${o.edition})`, icon: "open", run: () => open(o.space) })),
      (!installed() || Co.me) && "-", !installed() && { text: "Install Netie", icon: "down", run: install }, Co.me && { text: "Your account, " + Co.me.name, icon: "person", run: () => location.assign("/signin#account") },
    ], { title: brand || "Workspace", width: 240 });
  }

  /* ---- More: every tool, icon and name on one line. What it does is the tooltip, and the search reads it ---- */
  const about = (p) => (mine() && p === "today" ? "What needs you today" : mine() && p === "messages" ? "Talk to Netie" : ABOUT[p]) || "";
  Co.menu = { load, home, about, nameOf, all, choose, pin, get pins() { return ws.pins; } };
  function draw(el) {
    const rows = [], row = (p) => {
      const inside = inMenu(p), pinned = ws.pins.includes(p), count = link(p).querySelector(".rail__n:not([hidden])")?.textContent;
      const li = h("li", { class: "tool", "data-tool": p }, h("a", { href: "#/" + p, "data-row": p, "data-k": "tool" + p, title: about(p) }, link(p).querySelector("svg").cloneNode(true), h("span", {}, h("b", {}, nameOf(p))), count && h("em", { class: "tool__n" }, count)),
        inside ? h("span", { class: "tool__in mute small" }, "In menu") : h("button", { type: "button", class: "icon tool__pin", "aria-pressed": String(pinned), "aria-label": `Pin ${nameOf(p)} to the menu`, title: pinned ? "Unpin" : "Pin to menu", "data-k": "pin" + p, onclick: async (e) => { const b = e.currentTarget, on = b.getAttribute("aria-pressed") !== "true"; b.setAttribute("aria-pressed", String(on)); b.title = on ? "Unpin" : "Pin to menu"; await pin(p, on); } }, Look.icon("pin")));
      rows.push([li, `${nameOf(p)} ${about(p)}`.toLowerCase()]); return li;
    };
    const list = all(), group = (title, xs) => xs.length > 0 && h("section", { class: "part tools__g" }, title && h("h2", {}, title), h("ul", { class: "tools" }, xs.map(row)));
    const none = h("p", { class: "mute", role: "status", hidden: true }, "No match");
    Co.add(el, [Co.head("More", ""), h("button", { type: "button", class: "btn tools__ws only-phone", onclick: (e) => switcher(e.currentTarget) }, Look.icon(mine() ? "person" : "customers"), `${brand || "Netie"}: ${mine() ? "Personal" : "Business"}`),
      h("input", { type: "search", class: "input tools__find", "data-k": "toolq", "aria-label": "Search tools", placeholder: "Search", autocomplete: "off", oninput: (e) => { const q = e.target.value.trim().toLowerCase(); let n = 0; for (const [li, words] of rows) { li.hidden = !words.includes(q); n += !li.hidden; } const rest = el.querySelector(".tools__rest"); if (rest) rest.open = !!q; for (const g of el.querySelectorAll(".tools__g")) g.hidden = !g.querySelector("li:not([hidden])"); none.hidden = n > 0; } }),
      ...(mine() ? [group("", list.filter((p) => !FOR_BUSINESS.includes(p))), h("details", { class: "tools__rest" }, h("summary", {}, "Business tools"), group("", list.filter((p) => FOR_BUSINESS.includes(p))))] : [group("", list)]), none].filter(Boolean));
  }
  Co.page("tools", { title: "More", icon: "list", draw, async render(el) { await Co.count(); draw(el); } });

  /* ---- the + of a phone: what is new on this page ---- */
  const newNote = () => Co.act(async () => { const d = await api("/docs", { json: { title: "" } }); Co.go("docs/" + d.id); });
  const ADD = { tasks: () => Co.act(() => Co.taskForm(null)), customers: () => Co.accountForm(null), deals: () => Co.act(() => Co.dealForm(null)), docs: () => newNote() };
  $("barAdd").onclick = (e) => {
    const own = ADD[Co.route().page]; if (own) return own();
    Look.menu(e.currentTarget, [{ text: "New task", icon: "tasks", run: ADD.tasks }, Co.pages.docs && { text: "New note", icon: "docs", run: newNote }, !mine() && { text: "New customer", icon: "customers", run: ADD.customers }, !mine() && { text: "New deal", icon: "deals", run: ADD.deals }], { title: "New" });
  };
  $("brand").onclick = () => switcher($("brand"));
  $("barWs").onclick = () => switcher($("barWs"));

  /* ---- the shortcuts of the installed app ---- */
  function landing() {
    const [path, q] = location.hash.replace(/^#\/?/, "").split("?"), query = new URLSearchParams(q || "");
    if (path === "meetings" && !Co.pages.meetings) { history.replaceState(null, "", "#/tools"); Co.said("Recording is not in this copy yet"); }
    if (path === "tasks" && query.has("new")) { history.replaceState(null, "", "#/tasks"); setTimeout(() => Co.act(() => Co.taskForm(null)), 300); }
  }
  addEventListener("hashchange", landing);
  /* ---- a phone's keyboard: the app is as tall as what can be seen, and the tabs step aside ---- */
  const seen = globalThis.visualViewport;
  seen?.addEventListener("resize", () => { if (seen.scale <= 1.01) document.documentElement.style.setProperty("--vvh", Math.round(seen.height) + "px"); });
  const typed = (el) => !!el?.matches?.("textarea, input:not([type=checkbox]):not([type=radio]):not([type=file]):not([type=button])");
  /* The tabs come back a moment after the field is left, never at once: a press on Send would move from under the finger. */
  document.addEventListener("focusin", (e) => { if (typed(e.target)) document.body.classList.add("is-typing"); });
  document.addEventListener("focusout", () => setTimeout(() => { if (!typed(document.activeElement)) document.body.classList.remove("is-typing"); }, 300));
  document.addEventListener("touchstart", () => {}, { passive: true });   /* without this an iPhone shows no press state */
  /* On a screen that is pressed and not pointed at, a hover look would stick to the last thing pressed: the rules are taken out. */
  function noHover(rules, sheet) {
    for (let i = rules.length - 1; i >= 0; i--) {
      const r = rules[i]; if (r.media && /hover:\s*hover/.test(r.media.mediaText)) continue; if (r.cssRules?.length) noHover(r.cssRules, r);
      if (!r.selectorText?.includes(":hover")) continue;
      const keep = r.selectorText.split(/,(?![^()]*\))/).filter((s) => !s.includes(":hover")); if (keep.length) r.selectorText = keep.join(","); else sheet.deleteRule(i);
    }
  }
  if (matchMedia("(hover: none)").matches) for (const s of document.styleSheets) noHover(s.cssRules, s);
  navigator.serviceWorker?.register("/sw.js").catch(() => {});
})();

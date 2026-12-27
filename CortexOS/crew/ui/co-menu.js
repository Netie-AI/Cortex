"use strict";
/* The menu and the workspace. Two editions of one app, "business" and "personal": the same pages, another short menu and
   other words. Every tool has a line on the More page and a pin that puts it in the menu. Hiding is not a
   permission. Also here: the workspace switcher, the + of a phone, and how to put Netie on a device. */
(() => {
  const { h, btn, api } = Co, $ = (id) => document.getElementById(id), mine = () => Co.edition === "personal";
  const MAIN = { business: ["today", "messages", "jobs", "mail", "tasks", "customers", "stock", "machines", "numbers", "docs"], personal: ["messages", "today", "jobs", "tasks", "calendar", "docs", "meetings", "docs/files"] };
  /* A phone has five tabs: four of these, the first that are in this copy, and More. */
  const TABS = { business: ["today", "messages", "jobs", "mail", "tasks", "customers"], personal: ["messages", "today", "jobs", "tasks", "calendar", "docs"] };
  const tabs = () => TABS[Co.edition].filter(there).slice(0, 4);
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
  /* More, in four groups with names people know. A tool that is in none of them goes in the last. */
  const GROUPS = [["Work", ["today", "messages", "jobs", "tasks", "plan", "calendar", "meetings", "mail", "flows", "trail", "north-star"]], ["Business", ["customers", "deals", "stock", "machines", "numbers", "billing", "bills", "constructor", "demo"]], ["Files", ["docs", "docs/files", "tables", "past", "films", "apps", "skills", "web"]], ["Settings", ["setup", "vault", "activity", "care", "data", "computers", "laptop"]]];
  const ws = { pins: [], others: [], space: "" }; let brand = "", prompt_ = null;
  Co.edition = "business"; Co.several = null;   /* whether more than one person can sign in here. Null: not known */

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
      span.dataset.name ??= span.textContent; span.textContent = (Object.hasOwn(NAMED[Co.edition] || {}, p) && NAMED[Co.edition][p]) || span.dataset.name; a.classList.add("rail__off"); a.classList.toggle("rail__tab", false);
    }
    for (const p of [...MAIN[Co.edition], ...ws.pins.filter((x) => !inMenu(x))]) if (there(p)) { const a = link(p); a.classList.remove("rail__off"); rest.before(a); }
    for (const p of tabs()) link(p).classList.add("rail__tab");
    Co.mark(); Co.count();
  }
  const home = () => mine() ? Co.myNetie() : "today";

  async function load() {
    try { const got = await api("/company/workspace"); Co.edition = got.edition; Co.several = !!got.several; ws.pins = got.pins || kept.get(); ws.others = got.others; ws.space = got.space; ws.ask = got.ask; }
    catch { ws.pins = kept.get(); /* a server without editions: business, as it was */ }
    apply(); pushState().then((x) => { ws.push = !!x; }); api("/outputs/brand").then((b) => { brand = b?.name || ""; $("brandName").textContent = brand || "Netie"; }, () => {});
    landing();
  }

  /* The first start of an empty copy asks one thing. It stands on Home, in the page, and covers nothing (co-today.js draws it). */
  async function answer(edition) {
    await Co.act(async () => { await api("/company/workspace", { method: "PUT", json: { edition } }); ws.ask = false; Co.edition = edition; apply(); if (Co.route().page === "today") await Co.refresh(); else await Co.go("today"); });
  }
  async function choose(edition) {
    if (edition === Co.edition) return;
    await Co.act(async () => { await api("/company/workspace", { method: "PUT", json: { edition } }); Co.edition = edition; apply(); await Co.go(home()); Co.said(edition === "personal" ? "This is now a personal workspace" : "This is now a business workspace", { text: "Undo", run: () => choose(edition === "personal" ? "business" : "personal") }); });
  }
  const open = (space) => Co.act(async () => { await api("/company/space", { method: "PUT", json: { space_id: space } }); history.replaceState(null, "", "/app"); location.reload(); });

  /* ---- putting it on a device. No app store: every system can do it from the browser ---- */
  const installed = () => matchMedia("(display-mode: standalone), (display-mode: window-controls-overlay)").matches || navigator.standalone === true;
  function steps(ua = navigator.userAgent, touch = navigator.maxTouchPoints) {
    if (/iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && touch > 1)) return ["iPhone or iPad", ["Open this page in Safari.", "Press the Share button.", "Choose Add to Home Screen, then Add.", "Open it from there. It can then tell you when something needs you: Phone messages, in this menu."]];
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
      (!installed() || Co.me) && "-", !installed() && { text: "Install Netie", icon: "down", run: install }, ws.push && { text: "Phone messages", icon: "mail", run: pushSheet }, Co.me && { text: "Your account, " + Co.me.name, icon: "person", run: () => location.assign("/signin#account") },
      matchMedia("(max-width: 760px)").matches && globalThis.CrewTour && { text: "How Crew works", icon: "guide", run: CrewTour.replay },   /* on a laptop it stands in the menu at the side */
    ], { title: brand || "Workspace", width: 240 });
  }

  /* ---- More: every tool, icon and name on one line. What it does is the tooltip, and the search reads it ---- */
  const about = (p) => (mine() && p === "today" ? "What needs you today" : mine() && p === "messages" ? "Talk to Netie" : ABOUT[p]) || "";
  Co.menu = { load, home, about, nameOf, all, choose, pin, answer, tabs, GROUPS, get asking() { return !!ws.ask; }, get pins() { return ws.pins; }, get narrow() { return narrow.on; }, fold: (on) => narrow.set(on) };
  function draw(el) {
    const rows = [], row = (p) => {
      const inside = inMenu(p), pinned = ws.pins.includes(p), count = link(p).querySelector(".rail__n:not([hidden])")?.textContent;
      const li = h("li", { class: "tool", "data-tool": p }, h("a", { href: "#/" + p, "data-row": p, "data-k": "tool" + p, title: about(p) }, link(p).querySelector("svg").cloneNode(true), h("span", {}, h("b", {}, nameOf(p))), count && h("em", { class: "tool__n" }, count)),
        inside ? h("span", { class: "tool__in mute small" }, "In menu") : h("button", { type: "button", class: "icon tool__pin", "aria-pressed": String(pinned), "aria-label": `Pin ${nameOf(p)} to the menu`, title: pinned ? "Unpin" : "Pin to menu", "data-k": "pin" + p, onclick: async (e) => { const b = e.currentTarget, on = b.getAttribute("aria-pressed") !== "true"; b.setAttribute("aria-pressed", String(on)); b.title = on ? "Unpin" : "Pin to menu"; await pin(p, on); } }, Look.icon("pin")));
      rows.push([li, `${nameOf(p)} ${about(p)}`.toLowerCase()]); return li;
    };
    const list = all(), group = (title, xs) => xs.length > 0 && h("section", { class: "part tools__g" }, title && h("h2", {}, title), h("ul", { class: "tools" }, xs.map(row)));
    const none = h("p", { class: "mute", role: "status", hidden: true }, "No match"), named = new Set(GROUPS.flatMap(([, xs]) => xs));
    const groups = GROUPS.map(([title, xs], i) => [title, list.filter((p) => xs.includes(p) || (i === GROUPS.length - 1 && !named.has(p)))]);
    const find = h("input", { type: "search", class: "input tools__find", "data-k": "toolq", "aria-label": "Search tools", placeholder: "Search", autocomplete: "off", oninput: (e) => { const q = e.target.value.trim().toLowerCase(); let n = 0; for (const [li, words] of rows) { li.hidden = !words.includes(q); n += !li.hidden; } const rest = el.querySelector(".tools__rest"); if (rest) rest.open = !!q; for (const g of el.querySelectorAll(".tools__g")) g.hidden = !g.querySelector("li:not([hidden])"); none.hidden = n > 0; } });
    /* A person on their own sees the business tools folded away. */
    const body = groups.map(([title, xs]) => mine() && title === "Business" ? xs.length > 0 && h("details", { class: "tools__rest" }, h("summary", {}, "Business"), group("", xs)) : group(title, xs));
    Co.add(el, [Co.head("More", ""), find, h("button", { type: "button", class: "btn tools__ws only-phone", onclick: (e) => switcher(e.currentTarget) }, Look.icon(mine() ? "person" : "customers"), `${brand || "Netie"}: ${mine() ? "Personal" : "Business"}`), ...body, none].filter(Boolean));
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
  /* ---- the menu of a laptop can be made narrow, icons only, and wide again. This browser remembers it ---- */
  const narrow = {
    get on() { return document.body.classList.contains("is-narrow"); },
    set(on) { document.body.classList.toggle("is-narrow", on); const b = $("railFold"); if (b) { b.setAttribute("aria-pressed", String(on)); const t = on ? "Wide menu" : "Narrow menu"; b.setAttribute("aria-label", t); b.title = t + " ([)"; b.querySelector("span").textContent = on ? "Wide" : "Narrow"; }
      for (const a of document.querySelectorAll("#rail a, #rail .rail__find")) { const name = a.querySelector("span")?.textContent.trim(); if (on && name) a.setAttribute("title", name); else a.removeAttribute("title"); }
      try { localStorage.setItem("netie:rail", on ? "narrow" : "wide"); } catch { /* a private window */ } dispatchEvent(new Event("resize")); },
  };
  try { if (localStorage.getItem("netie:rail") === "narrow") narrow.set(true); } catch { /* a private window */ }
  if ($("railFold")) $("railFold").onclick = () => narrow.set(!narrow.on);
  Look.key("[", "Narrow or wide menu", () => { if (innerWidth > 760) narrow.set(!narrow.on); });

  /* ---- a tab pressed twice goes to its top; a page that was left keeps its place for when you come back ---- */
  const places = new Map(), at = () => location.hash.split("?")[0] || "#/today";
  let was = at();
  $("page").addEventListener("scroll", () => { if (!$("page").hidden) places.set(was, $("page").scrollTop); }, { passive: true });
  addEventListener("hashchange", () => { was = at(); });
  new MutationObserver(() => { const y = places.get(was); if (y && $("page").querySelector(".page__in") && $("page").scrollTop === 0) requestAnimationFrame(() => { if ($("page").scrollHeight - $("page").clientHeight >= y - 1) $("page").scrollTop = y; }); }).observe($("page"), { childList: true });
  $("rail").addEventListener("click", (e) => {
    const a = e.target.closest("a[href^='#/']"); if (!a || !a.hasAttribute("aria-current")) return;
    const to = a.getAttribute("href").slice(2), now = location.hash.replace(/^#\/?/, "").split("?")[0] || "today";
    if (to !== now) return;   /* from one thing back to its list, or a tool to More */
    e.preventDefault(); places.delete(at()); $("page").scrollTo({ top: 0, behavior: Look.calm() ? "auto" : "smooth" });
  });

  /* ---- messages to a phone while the app is closed. Off until the person switches them on here, one switch for each kind and
     quiet hours. The server sends a push with nothing in it: the phone says "Netie needs you" (sw.js) and the app reads the rest
     with its own session. The keys are made on this machine and kept there. Offered only when the server has the part. ---- */
  const PUSH_KINDS = [["question", "Questions"], ["approval", "Approvals"], ["ready", "Ready jobs"]];
  const b64 = (s) => { const t = (s + "=".repeat((4 - s.length % 4) % 4)).replace(/-/g, "+").replace(/_/g, "/"), r = atob(t); return Uint8Array.from(r, (c) => c.charCodeAt(0)); };
  async function pushState() { if (!("PushManager" in globalThis) || !navigator.serviceWorker) return null; try { const x = await api("/push"); return x.can ? x : null; } catch { return null; } }
  async function pushSheet() {
    const now = await pushState(); if (!now) { Co.said("This browser cannot get messages while the app is closed"); return; }
    const reg = await navigator.serviceWorker.ready, had = await reg.pushManager.getSubscription();   /* what is on is this phone, not the person */
    const kinds = Object.fromEntries(PUSH_KINDS.map(([k]) => [k, h("input", { type: "checkbox", name: k, checked: now.kinds?.[k] !== false })])), on = h("input", { type: "checkbox", name: "on", checked: !!(now.on && had) });
    const from = h("input", { type: "time", class: "input", name: "from", value: now.quiet?.from || "22:00", "aria-label": "Quiet from" }), to = h("input", { type: "time", class: "input", name: "to", value: now.quiet?.to || "07:00", "aria-label": "Quiet until" });
    const save = async () => {
      let sub = had;
      if (on.checked) {
        if (await Notification.requestPermission() !== "granted") { on.checked = false; Co.said("Messages are not allowed for this app in the settings of this phone"); return; }
        /* one made for another copy under the same address does not fit this copy's key: it is made again */
        const mine = (x) => { const k = new Uint8Array(x?.options?.applicationServerKey || []), want = b64(now.key); return k.length === want.length && k.every((c, i) => c === want[i]); };
        if (sub && !mine(sub)) { await sub.unsubscribe(); sub = null; }
        sub ||= await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64(now.key) });
      }
      const got = await api("/push", { method: "PUT", json: { on: on.checked, kinds: Object.fromEntries(PUSH_KINDS.map(([k]) => [k, kinds[k].checked])), quiet: { from: from.value, to: to.value }, tz: Intl.DateTimeFormat().resolvedOptions().timeZone, subscription: sub?.toJSON() || null } });
      if (!on.checked) await had?.unsubscribe();
      s.close(); Co.said(!on.checked ? "Phone messages off" : got.reached ? "On. One is on its way now" : "On, but the message service could not be reached just now");
    };
    const s = Look.sheet({ title: "Phone messages", body: h("div", { class: "push" }, h("label", { class: "push__on" }, on, h("b", {}, "Send to this phone")), h("p", { class: "mute small" }, "It says only: Netie needs you."), h("fieldset", {}, h("legend", {}, "Kinds"), PUSH_KINDS.map(([k, t]) => h("label", {}, kinds[k], t))), h("fieldset", { class: "push__quiet" }, h("legend", {}, "Quiet hours"), from, to)), actions: [btn("Close", () => s.close()), btn("Save", () => Co.act(save), { class: "btn--main" })] });
  }
  Co.push = { open: pushSheet, KINDS: PUSH_KINDS };

  navigator.serviceWorker?.register("/sw.js").catch(() => {});
  /* A phone message was pressed while the app was open: Home is read again with this session. */
  navigator.serviceWorker?.addEventListener("message", (e) => { if (e.data?.netie === "next") Co.go("today"); });
})();

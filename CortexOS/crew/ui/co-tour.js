"use strict";
/* First-time: an interactive walkthrough preview of Crew's three stages, then a walk
   around the real controls. Replay from How Crew works. Kept in this browser. */
(() => {
  const KEY = "netie:tour", $ = (id) => document.getElementById(id);
  Object.assign(Look.ICONS, { guide: "M12 4.5a7.5 7.5 0 1 0 0 15 7.5 7.5 0 0 0 0-15M9.800 10.100a2.200 2.200 0 1 1 3.300 1.900c-.8.450-1.100.9-1.100 1.600M12 15.900h.01" });
  const h = (...a) => Co.h(...a), btn = (t, fn, more) => Co.btn(t, fn, more);
  const calm = () => Look.calm?.() || matchMedia("(prefers-reduced-motion: reduce)").matches;
  const phone = () => innerWidth <= 760;
  const seen = { get() { try { return localStorage.getItem(KEY) || ""; } catch { return ""; } }, set(v) { try { localStorage.setItem(KEY, v); } catch { /* a private window */ } } };
  const STAGES = [
    { k: "0", title: "Chat & Helpers", line: "Helpers take a job, talk, and wait when they need you." },
    { k: "1", title: "Jobs & Runs", line: "A job is planned, run, and checked. Machines and stock feed it." },
    { k: "2", title: "Approvals & Audit Trail", line: "Nothing risky goes out until you say yes. The log cannot be rewritten." },
  ];
  const TICKS = [
    ["Helpers live in Chat", "You open one to work with it", "They wait when they need you"],
    ["A job has a plan first", "Then it runs", "Then it is checked"],
    ["Risky work waits for your yes", "Activity keeps who did what", "The log cannot be rewritten"],
  ];
  const STEPS = [
    { sel: '#rail a[data-page="messages"]', go: "messages", title: "Open your agents", body: "Chat is where company AI agents live. Open one to talk, or add a helper for a job." },
    { sel: ".ms-list, .ms-who, .page--messages", go: "messages", title: "Switch and open an agent", body: "Pick a helper in the list. One that needs you stands first. Their face shows if they are working." },
    { sel: '#rail a[data-page="jobs"]', go: "jobs", title: "Jobs and operations", body: "Jobs is the live board: a goal, who does each step, and what is running on the floor." },
    { sel: ".jb-box, .jb-body, .page--jobs", go: "jobs", title: "Run or inspect a job", body: "Write what needs doing. You see the plan before anything starts. Open a job to watch it." },
    { sel: "#barNext, .brief__next, .brief__check", go: "today", title: "Approvals that need you", body: "Next walks the things that wait for your yes. Nothing risky runs until you allow it." },
    { sel: ".page--activity, #page", go: "activity", title: "Audit trail", body: "Activity is who did what, and proof the log was not changed. On a phone it sits under More." },
    { sel: "#tourHelp, #barFind, #railFind", title: "Replay this guide", body: "How Crew works (and Search) brings this preview back, then this walk, whenever you want it." },
  ];

  let root = null, mode = "", stageAt = 0, stepAt = 0, timer = 0, last = null, paintN = 0;

  function keep(v) { seen.set(v); }
  function ico(name) { return Look.icon(name); }
  function styles() {
    if ($("coTourCss") || document.querySelector('link[href="/co-tour.css"]')) return Promise.resolve();
    return new Promise((ok) => {
      const el = document.createElement("link");
      el.id = "coTourCss"; el.rel = "stylesheet"; el.href = "/co-tour.css";
      el.onload = ok; el.onerror = ok;
      document.head.append(el);
    });
  }

  function faces() {
    return h("div", { class: "co-intro__faces", "aria-hidden": "true" }, [0, 1, 2].map(() => h("i", { class: "co-intro__face" })));
  }
  function ticks(i) {
    return h("ul", { class: "co-intro__ticks" }, TICKS[i].map((t) => h("li", {}, t)));
  }
  function jobScene() {
    return h("div", { class: "co-intro__job", "aria-hidden": "true" }, h("div", { class: "co-intro__bar" }, h("i")), h("div", { class: "co-intro__ops" }, h("b", { class: "is-on" }, "Plan"), h("b", { class: "is-on" }, "Run"), h("b", {}, "Check")));
  }
  function askScene() {
    return h("div", {}, h("div", { class: "co-intro__ask" }, "Needs your yes"), h("div", { class: "co-intro__chain", "aria-hidden": "true" }, [0, 1, 2, 3].map(() => h("i"))));
  }
  function col(s, i, scene) {
    return h("article", { class: "co-intro__col" + (i === 0 ? " is-on" : ""), "data-k": s.k }, h("span", { class: "co-intro__n" }, String(i + 1)), h("h3", {}, s.title), h("div", { class: "co-intro__stage" }, scene, ticks(i)), h("p", {}, s.line));
  }
  function pipe(k) { return h("div", { class: "co-intro__pipe", "data-k": k, "aria-hidden": "true" }, h("i")); }

  function paintStage() {
    if (!root || mode !== "intro") return;
    root.dataset.stage = String(stageAt);
    root.querySelectorAll(".co-intro__col").forEach((el, i) => el.classList.toggle("is-on", i === stageAt || calm()));
  }
  function tick() {
    stageAt = (stageAt + 1) % 3; paintStage();
  }

  function close() {
    clearInterval(timer); timer = 0;
    document.removeEventListener("keydown", onKey, true);
    root?.remove(); root = null; mode = "";
    $("tourHelp")?.setAttribute("aria-expanded", "false");
    (last || $("tourHelp") || $("page"))?.focus?.({ preventScroll: true }); last = null;
  }
  function dismiss(how) { keep(how || "seen"); close(); }

  function onKey(e) {
    if (!root) return;
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); dismiss("skipped"); return; }
    if (mode !== "tour") return;
    if (e.key === "Enter" && document.activeElement?.closest?.("button")) return;
    if (e.key === "ArrowRight" || e.key === "Enter") { e.preventDefault(); e.stopPropagation(); next(); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); e.stopPropagation(); back(); }
  }

  async function intro() {
    close(); mode = "intro"; stageAt = 0; last = document.activeElement;
    await styles(); if (mode !== "intro") return;
    const live = h("p", { class: "co-intro__live", id: "coIntroLive" }, "This is a preview of Crew's three stages, not a live feed.");
    const card = h("div", { class: "co-intro__card", role: "document" },
      h("button", { type: "button", class: "icon co-intro__x", "aria-label": "Close", onclick: () => dismiss("skipped") }, ico("close")),
      h("header", { class: "co-intro__top" }, Look.face("thinking", { size: 36, live: true, label: "Crew" }), h("div", {}, h("h2", { id: "coIntroTitle" }, "Interactive walkthrough preview"), live)),
      h("div", { class: "co-intro__board" },
        col(STAGES[0], 0, faces()), pipe("0"), col(STAGES[1], 1, jobScene()), pipe("1"), col(STAGES[2], 2, askScene())),
      h("div", { class: "co-intro__do" }, btn("Skip", () => dismiss("skipped"), { class: "btn--quiet far" }), btn("Show me around", () => { keep("seen"); close(); tour(); }, { class: "btn--main" })));
    root = h("div", { class: "co-intro", id: "coIntro", role: "dialog", "aria-modal": "true", "aria-labelledby": "coIntroTitle", "aria-describedby": "coIntroLive", "data-stage": "0" }, card);
    document.body.append(root);
    document.addEventListener("keydown", onKey, true);
    paintStage();
    if (!calm()) timer = setInterval(tick, 2200);
    (root.querySelector(".btn--main") || root.querySelector(".co-intro__x"))?.focus({ preventScroll: true });
  }

  function visible(el) {
    if (!el) return false;
    const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    return r.width > 2 && r.height > 2 && cs.visibility !== "hidden" && cs.display !== "none" && el.checkVisibility?.({ opacityProperty: true, visibilityProperty: true }) !== false;
  }
  function pick(sel) {
    return [...document.querySelectorAll(sel)].find((el) => visible(el) && !el.closest(".co-intro, .co-tour")) || document.querySelector(sel);
  }
  async function go(to) {
    if (!to || Co.route?.().page === to.split("/")[0]) return;
    Co.go(to);
    const until = Date.now() + 1800;
    while (Date.now() < until) { if (document.body.dataset.page === to.split("/")[0] && $("page") && !$("page").hidden) break; await new Promise((r) => setTimeout(r, 40)); }
  }
  async function target(step) {
    if (step.go) await go(step.go);
    let el = pick(step.sel);
    if (el && !visible(el)) { el.scrollIntoView({ block: "center", inline: "nearest", behavior: calm() ? "auto" : "smooth" }); await new Promise((r) => setTimeout(r, calm() ? 0 : 220)); }
    el = pick(step.sel);
    return visible(el) ? el : $("page") || document.body;
  }
  function placeTip(tip, r) {
    const w = tip.offsetWidth, ht = tip.offsetHeight, gap = 12, vw = innerWidth, vh = innerHeight;
    let left = Math.min(Math.max(12, r.left + r.width / 2 - w / 2), vw - w - 12);
    let top = r.bottom + gap;
    if (top + ht > vh - 12) top = r.top - ht - gap;
    if (top < 12) top = Math.min(vh - ht - 12, Math.max(12, r.bottom + gap));
    tip.classList.toggle("is-up", phone() && r.top > vh / 2); // the menu of a phone is at the foot, where the words stand
    if (phone()) { tip.style.left = ""; tip.style.top = ""; return; }
    tip.style.left = left + "px"; tip.style.top = top + "px";
  }
  async function paintTour() {
    if (!root || mode !== "tour") return;
    const n = ++paintN, step = STEPS[stepAt], el = await target(step);
    if (n !== paintN || !root || mode !== "tour") return;
    const r = el.getBoundingClientRect(), pad = 6;
    const spot = root.querySelector(".co-tour__spot"), tip = root.querySelector(".co-tour__tip");
    Object.assign(spot.style, { top: Math.max(0, r.top - pad) + "px", left: Math.max(0, r.left - pad) + "px", width: Math.min(innerWidth, r.width + pad * 2) + "px", height: Math.min(innerHeight, r.height + pad * 2) + "px" });
    tip.querySelector("h2").textContent = step.title;
    tip.querySelector("p").textContent = step.body;
    tip.querySelector(".co-tour__steps").textContent = `${stepAt + 1} of ${STEPS.length}`;
    const backB = tip.querySelector('[data-k="back"]'); if (backB) backB.disabled = stepAt === 0;
    const nextB = tip.querySelector('[data-k="next"]'); if (nextB) nextB.textContent = stepAt === STEPS.length - 1 ? "Done" : "Next";
    placeTip(tip, r);
    nextB?.focus({ preventScroll: true });
  }
  function next() { if (stepAt >= STEPS.length - 1) { keep("seen"); close(); return; } stepAt += 1; paintTour(); }
  function back() { if (stepAt === 0) return; stepAt -= 1; paintTour(); }

  async function tour(at) {
    close(); mode = "tour"; stepAt = Math.max(0, at || 0); last = document.activeElement;
    await styles(); if (mode !== "tour") return;
    const tip = h("div", { class: "co-tour__tip", role: "dialog", "aria-modal": "true", "aria-labelledby": "coTourTitle" },
      h("h2", { id: "coTourTitle" }, STEPS[0].title), h("p", {}, STEPS[0].body),
      h("div", { class: "co-tour__nav" }, btn("Skip", () => { keep("seen"); close(); }, { class: "btn--quiet far" }), h("span", { class: "co-tour__steps" }, "1 of " + STEPS.length),
        btn("Back", back, { class: "btn--quiet", "data-k": "back" }), btn("Next", next, { class: "btn--main", "data-k": "next" })));
    root = h("div", { class: "co-tour", id: "coTour" }, h("div", { class: "co-tour__mask" }), h("i", { class: "co-tour__spot", "aria-hidden": "true" }), tip);
    document.body.append(root);
    document.addEventListener("keydown", onKey, true);
    $("tourHelp")?.setAttribute("aria-expanded", "true");
    paintTour();
  }

  function replay() { intro(); }
  let helpWide;
  function placeHelp(el) {
    const wide = matchMedia("(min-width: 761px)").matches, host = $(wide ? "rail" : "bar"), at = $(wide ? "railFold" : "barWs");
    const cls = wide ? "rail__extra" : "icon", label = el.querySelector("span");
    if (!host) return;
    el.className = cls;
    el.style.cssText = wide ? "" : "width:44px;height:44px;overflow:hidden;flex:none;min-width:44px";
    if (wide && !label) el.append(h("span", {}, "How Crew works"));
    if (!wide && label) label.remove();
    host.insertBefore(el, at || null);
    helpWide = wide;
  }
  function helpBtn() {
    let el = $("tourHelp");
    if (!el) el = h("button", { type: "button", id: "tourHelp", "aria-label": "How Crew works", title: "How Crew works", "aria-expanded": "false", onclick: replay }, ico("guide"));
    placeHelp(el);
    return el;
  }
  function syncHelp() {
    const el = $("tourHelp"), wide = matchMedia("(min-width: 761px)").matches;
    if (!el || wide === helpWide) return;
    placeHelp(el);
  }

  function boot() {
    if (Look.inside) return;
    helpBtn();
    Look.command((q) => /^(tour|guide|how (crew|this) works|what'?s happening|show me around)$/i.test(q.trim()) ? [{ name: "How Crew works", icon: "guide", go: replay }] : []);
    const force = Co.route?.().q?.get("tour") === "1";
    if (force || (!navigator.webdriver && !seen.get())) intro();
  }
  function wait() {
    const go = () => { if (document.body.dataset.page && document.body.dataset.page !== "start") { boot(); return; } setTimeout(go, 40); };
    if (document.readyState === "loading") addEventListener("DOMContentLoaded", go, { once: true }); else go();
  }

  globalThis.CrewTour = { intro, tour, replay, close, dismiss };
  wait();
  const onSize = () => { syncHelp(); if (mode === "tour") paintTour(); };
  addEventListener("resize", onSize);
  matchMedia("(min-width: 761px)").addEventListener("change", onSize);
})();

"use strict";
/* What a person without Money or Activity log is not shown. The server refuses these on its own; this only keeps the
   menu and the screen from offering what would be refused. */
(() => {
  const MONEY_PAGES = ["today", "customers", "tasks", "calendar", "machines", "tools", "care", "data"], LOG_PAGES = ["activity", "trail", "check"];
  async function look() {
    const res = await fetch("/crew/signin/me").catch(() => null), said = res?.ok ? await res.json() : null, me = said?.person;
    if (said?.off && !document.getElementById("signinOff")) {
      const bar = Object.assign(document.createElement("p"), { id: "signinOff", textContent: "Sign-in is off. Anyone can open and change everything." });
      bar.setAttribute("role", "alert");
      bar.style.cssText = "position:fixed;left:0;right:0;bottom:0;z-index:1000;margin:0;padding:4px 12px;text-align:center;background:var(--ask-soft);color:var(--ask);font:500 12px/16px var(--sans);pointer-events:none";
      document.body.append(bar);
      document.body.style.height = `calc(100dvh - ${bar.offsetHeight}px)`;   /* the app ends where the line begins, so it covers nothing */
    }
    if (!me) { if (said || res?.status === 404) Co.access = null; return; }   /* sign-in is off. While it is undefined, the page was not told who this is */
    Co.access = me;
    if (me.role === "viewer") { document.body.classList.add("read-only"); document.getElementById("barAdd")?.classList.add("writes"); }
    const hidden = (page) => (!me.money && !MONEY_PAGES.includes(page) && !(page === "activity" && me.activity)) || (!me.activity && LOG_PAGES.includes(page));
    for (const a of document.querySelectorAll("#rail a[data-page], #rail a[data-go]")) { const page = (a.dataset.page || a.dataset.go).split("/")[0]; if (page === "data" ? me.role !== "owner" : hidden(page)) a.hidden = true; }
    if (me.money) return;
    document.body.classList.add("no-money");
    for (const id of ["dockBtn", "dock"]) { const el = document.getElementById(id); if (el) el.style.display = "none"; }
    if (/^#\/?(messages|netie|helpers)\b/.test(location.hash) || !location.hash) location.hash = "#/today";
  }
  Co.lookAccess = look;
})();

"use strict";
/* What a person without Money or Activity log is not shown. The server refuses these on its own; this only keeps the
   menu and the screen from offering what would be refused. */
(() => {
  const MONEY_PAGES = ["today", "customers", "tasks", "calendar", "machines", "tools", "care", "data"], LOG_PAGES = ["activity", "trail", "check"];
  async function look() {
    const res = await fetch("/crew/signin/me").catch(() => null), me = res?.ok ? (await res.json()).person : null;
    if (!me) return;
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

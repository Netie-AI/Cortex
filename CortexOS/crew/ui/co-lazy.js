"use strict";
/* The pages that are not opened every day are fetched when first opened. Here each has a stand-in with its name, so the
   menu and the addresses work before its code has arrived. In the unpacked app every file is already there and this does
   nothing. A new lazy page needs a line in PAGES: tests/test_crew_ui_bundle.py says so when it is missing. */
(() => {
  const note = document.querySelector('meta[name="netie-lazy"]');
  if (!note) return;
  const CHUNKS = JSON.parse(note.content), { api } = Co, loading = new Map();
  /* page: [chunk, title, icon, under] */
  const PAGES = {
    docs: ["docs", "Docs", "docs"], tables: ["tables", "Tables", "tables"], calendar: ["calendar", "Calendar", "calendar"], stock: ["stock", "Warehouse", "stock"],
    mail: ["mail", "Mail", "mail"], past: ["past", "Past work", "past"], "north-star": ["past", "North star", "north-star"], skills: ["skills", "Skills", "skills"],
    flows: ["flows", "Flows", "flows"], constructor: ["flows", "Constructor", "constructor"], machines: ["machines", "Machines", "machines"], computers: ["computers", "Computers", "computers"],
    web: ["web", "Online", "web"], check: ["check", "Check", "check1", "today"], films: ["films", "Films", "films"], meetings: ["meetings", "Meetings", "mic"], apps: ["apps", "Apps", "apps"],
    billing: ["billing", "Billing check", "billing"], bills: ["bills", "Match bills", "bills"], demo: ["demo", "Made-up factory", "demo"], setup: ["setup", "Set up", "setup"], trail: ["trail", "Campaigns", "activity"], vault: ["vault", "Vault"], laptop: ["laptop", "My laptop", "laptop"],
    team: ["team", "Team room", undefined, "messages"], care: ["care", "Care"], plan: ["plan", "Plan", "plan"], data: ["data", "Your data", "list"], jobs: ["jobs", "Jobs", "trail"], messages: ["chat", "Chat", "messages"],
  };

  function script(src) {
    return new Promise((ok, no) => {
      const el = document.createElement("script"); el.src = src; el.async = false;
      el.onload = ok;
      el.onerror = () => { el.remove(); no(new Co.Fail("No connection. Try again.", 0)); stale(); };
      document.body.append(el);
    });
  }
  /* A file that is not there any more means the app was updated under this page. Load it afresh, once. */
  async function stale() {
    const res = await fetch("/app", { cache: "no-store" }).catch(() => null), text = res?.ok ? await res.text() : "";
    // the packed names are plain addresses, so the quote mark is the only thing the page escaped
    const now = /<meta name="netie-lazy" content="([^"]*)"/.exec(text)?.[1].replaceAll("&quot;", '"');
    if (!now || sessionStorage.getItem("netie:fresh") === now) return;
    if (now !== note.content) { sessionStorage.setItem("netie:fresh", now); location.reload(); }
  }
  function load(name) {
    let got = loading.get(name);
    if (!got) {
      const c = CHUNKS[name];
      got = c ? Promise.all([...c.needs.map(load), script(c.js)]) : Promise.resolve();
      got.catch(() => loading.delete(name));
      loading.set(name, got);
    }
    return got;
  }
  Co.load = load;

  for (const [name, [chunk, title, icon, under]] of Object.entries(PAGES)) {
    if (Co.pages[name] || !CHUNKS[chunk]) continue;
    const stand = { title, icon, under, async render(el, r, fresh) { await load(chunk); const real = Co.pages[name]; if (real !== stand) await real.render(el, r, fresh); } };
    Co.page(name, stand);
  }
  /* Pages of the first load that borrow from a later one. */
  for (const [name, needs] of Object.entries({ netie: ["skills"], customers: ["mail", "calendar"] })) {
    const page = Co.pages[name]; if (!page) continue;
    const render = page.render;
    page.render = async function (...a) { await Promise.all(needs.map(load)); return render.apply(this, a); };
  }

  /* ---- what waits on Home: ask a small question first, and fetch the page's code only when the answer is yes ---- */
  const quiet = (path) => api(path).catch((e) => { if (e.status === 403 || e.status === 404) return null; throw e; });
  const some = (list) => (list?.length || 0) > 0;
  function waits(name, chunk, probe) {
    if (!CHUNKS[chunk]) return;
    const stand = async () => {
      if (!(await probe())) return [];
      await load(chunk);
      const real = Look.NEEDS.get(name);
      return real && real !== stand ? real() : [];
    };
    Look.needs(name, stand);
  }
  waits("calendar", "calendar", async () => { const [b, s] = await Promise.all([quiet("/calendar/bookings"), quiet("/calendar/suggestions")]); return some(b?.bookings) || some(s?.suggestions); });
  waits("suggested", "check", async () => { const got = await quiet("/check/more"); return some(got?.items) || got?.total > 0 || some(got?.lost); });
  waits("computers", "computers", async () => { const got = await quiet("/computers/asks"); return !!got?.can_change && some(got.asks); });
  let looks = 0;
  waits("machines", "machines", async () => {
    const got = await quiet("/machines/needs");
    if (got?.looking && looks++ < 3) setTimeout(() => { if (Co.route().page === "today" && !document.hidden) Co.refresh(); }, 5000);   /* not known yet: Home looks again by itself */
    return some(got?.machines);
  });
  waits("stopped", "past", async () => some(await quiet("/past/stopped")));
  waits("web", "web", async () => {
    const [s, got] = await Promise.all([quiet("/web/state"), quiet("/web/research?limit=20")]);
    return some(s?.asks) || !!got?.items.some((x) => x.state === "done" && !x.seen && Date.now() - Co.stamp(x.ended_at) < 3 * 864e5);
  });
  waits("automations", "tables", async () => some((await quiet("/when/notes"))?.notes));
  waits("mail", "mail", async () => {
    const [got, own] = await Promise.all([quiet("/mail/threads?kind=reply&done=false&limit=30"), quiet("/mail/drafts")]);
    return some(got?.items) || some(own?.drafts);
  });
  waits("stock", "stock", async () => { const got = await quiet("/stock/suggestions"); return !!got?.can_change && some(got.suggestions); });
  waits("films", "films", async () => !!(await quiet("/film?limit=20"))?.items.some((f) => f.day && f.day >= Co.plusDays(-1) && ["done", "held", "draft"].includes(f.state)));
  waits("flows", "flows", async () => { const got = await quiet("/flows/waiting"); return !!got?.can_change && some(got.needs_you); });
  if (CHUNKS.check) Co.check ||= { peek: async (el, ref) => { await load("check"); return Co.check.peek(el, ref); } };
  if (CHUNKS.tour) load("tour").catch(() => {});

  /* ---- what other parts reach for ---- */
  document.addEventListener("focusin", (e) => {
    if (e.target.matches?.("textarea[data-links], textarea[data-snips]")) load("docs").catch(() => {});
    if (e.target.matches?.('[data-k="ms-say"], [data-k="room-say"], [data-k="dock-say"], textarea[name="instruction"]')) load("skills").catch(() => {});
  });
  /* The lines that pages add to Find come with their code: typing there fetches them. */
  let all = false;
  document.getElementById("finder")?.addEventListener("input", () => { if (all) return; all = true; for (const name of ["calendar", "docs", "tables", "mail", "flows", "stock", "web", "check", "past", "skills", "meetings", "apps"]) load(name).catch(() => {}); });
  /* A recording that was not sent yet is kept on this device and is sent without the page being opened. */
  (async () => {
    if (!(await indexedDB.databases?.())?.some((d) => d.name === "netie-meetings")) return;
    const open = indexedDB.open("netie-meetings");
    open.onsuccess = () => {
      const db = open.result;
      if (!db.objectStoreNames.contains("recs")) return db.close();
      const count = db.transaction("recs").objectStore("recs").count();
      count.onsuccess = () => { db.close(); if (count.result) load("meetings").catch(() => {}); };
    };
  })().catch(() => {});
})();

"use strict";
/* Factory demo: one made-up factory, set up from the made-up parts this app already has, and a 5-minute script for showing it.

   Nothing is new on the server side: the page asks Machines, Warehouse and Billing check for their own made-up data, so what
   each of them allows a person to do still holds. Every figure here is read from those parts, none is written on this page.
   What somebody added of their own is never set up over and never taken away. Text from the server goes in as text nodes. */
(() => {
  const { h, btn, api, link, section } = Co;
  const STORES = "Pelita Metal Parts (made up)", SITE = "KILANG PELITA", ORDER = 118;
  const get = (path) => api(path).catch((e) => ({ refused: e.message }));

  /* How each part stands: "on" the factory is in it, "off" it can be set up, "other" another made-up one is open,
     "own" it holds your own data and is left alone, "closed" this person or this copy cannot open it. */
  async function look() {
    const [m, s, b] = await Promise.all([get("/machines"), get("/stock"), get("/billing")]);
    const machines = m.refused ? "closed" : m.trying ? "on" : m.state === "none" ? "off" : m.state === "ready" ? "own" : "closed";
    const stock = s.refused ? "closed" : s.made_up ? (s.name === STORES ? "on" : "other") : s.places?.length ? "own" : "off";
    const bills = b.refused ? "closed" : b.made_up ? (b.result?.findings.some((f) => f.site === SITE) ? "on" : "other") : b.files?.length ? "own" : "off";
    return { m, s, b, parts: { machines, stock, bills }, can: [m, s, b].some((x) => x.can_change) };
  }
  const press = (m) => m.machines?.find((c) => c.id === "press-2");

  const START = {
    machines: () => api("/machines/try", { json: {} }),
    stock: () => api("/stock/try", { json: { world: "factory" } }),
    bills: () => api("/billing/try", { json: { kind: "factory" } }),
  };
  const END = { machines: "/machines/try", stock: "/stock/try", bills: "/billing" };

  /* One part that cannot be done does not stop the others. What went wrong is said once, at the end. */
  async function each(parts, one) {
    const wrong = [];
    for (const part of parts) try { await one(part); } catch (e) { wrong.push(e.message); }
    await Co.refresh();
    if (wrong.length) Co.said(wrong.join(" "));
  }
  async function setUp() {
    const now = await look(), stopped = press(now.m)?.state === "stopped";
    await each(Object.keys(START), async (part) => {
      const is = now.parts[part], again = part === "machines" && is === "on" && !stopped;
      if (again || (part === "stock" && is === "other")) await api(END[part], { method: "DELETE" });
      if (is === "off" || is === "other" || again) await START[part]();
    });
  }
  /* Looked at again just before: DELETE /billing takes your own files away when no made-up company is open. */
  async function takeAway() {
    const now = await look();
    await each(Object.keys(END).filter((part) => now.parts[part] === "on"), (part) => api(END[part], { method: "DELETE" }));
  }

  const NOT_SET = "Not set up yet. Press Set up the made-up factory.";
  const unless = (is, part) => is === "off" || is === "other" ? NOT_SET : is === "own" ? `You have ${part} of your own here, so the made-up ones are not shown.` : "This part is not open to you here.";

  /* What the screen says right now, so the person showing it can read it out. */
  function live({ m, s, b, parts }) {
    const p = press(m), order = parts.stock === "on" && s.orders.find((o) => o.n === ORDER), coil = parts.stock === "on" && Object.values(s.items).find((i) => i.code === "STL-12");
    return {
      machines: parts.machines !== "on" || !p ? [unless(parts.machines, "machines")] : p.state !== "stopped" ? ["Press 2 is running again. Press Set up again for a fresh stop."] : [p.headline, p.reason && "The machine says: " + p.reason + ".", p.cost, p.waits[0]?.said],
      stock: !order ? [unless(parts.stock, "a warehouse")] : [...order.lines.filter((l) => l.short).map((l) => `Order ${ORDER} wants ${l.qty.toLocaleString("en-GB")} of ${s.items[l.item].name}. The shelf is ${l.short.toLocaleString("en-GB")} short.`), coil && `${coil.name}: ${coil.there} on the shelf, ${coil.coming} more ordered.`],
      bills: parts.bills !== "on" ? [unless(parts.bills, "bills")] : [b.result.headline, ...b.result.findings.map((f) => f.text)],
    };
  }

  const step = (title, say, now, go) => h("li", { class: "demo__step" }, section(title, say, now && h("ul", { class: "data-list demo__now" }, now.filter(Boolean).map((t) => h("li", {}, t))), go && h("p", {}, link(go[0], go[1], "btn"))));

  Co.page("demo", { title: "Factory demo", icon: "machines", async render(el) {
    const got = await look(), { parts, can } = got, says = live(got), values = Object.values(parts);
    const on = values.includes("on"), todo = values.some((x) => x === "off" || x === "other") || (parts.machines === "on" && press(got.m)?.state !== "stopped");
    Co.add(el, [
      Co.head("Factory demo", "A made-up factory and a 5-minute script", can && todo && btn(on ? "Set up again" : "Set up the made-up factory", () => Co.act(setUp), { class: "btn--main" }), can && on && btn("Take it away", () => Co.act(takeAway), { class: "btn--quiet" })),
      h("div", { class: "mc-made" }, h("span", {}, h("b", {}, "Everything in this demo is made up."), " No factory, supplier, person or figure in it is real. What you added yourself is left as it is.", values.includes("other") ? " The other made-up warehouse or company you have open is swapped for this one." : "")),
      h("ol", { class: "book demo" },
        step("1. The stopped press (1 minute)", "Which machine is stopped, for how long, what it says, what it costs, and who is waiting.", says.machines, parts.machines === "on" && ["Open Press 2", "#/machines/press-2"]),
        step("2. The order that will be late (1 minute)", "An order is due, and the shelf does not hold enough of what that press makes.", says.stock, parts.stock === "on" && ["Open the orders", "#/stock/orders"]),
        step("3. The supplier bill that does not match (1 minute)", "The guard firm billed the full contract, but the attendance sheet shows nobody there on some days. Open the line to see them. This check reads bills for people and hours, not deliveries of material.", says.bills, parts.bills === "on" && ["Open Billing check", "#/billing"]),
        step("4. What is real and what is not (1 minute)", "All of this is made up. Netie only reads machines, it cannot start, stop or set one. It has not yet read a machine in a real factory, and we have no factory customer yet.", ["To try it with your own: the address of one machine or sensor, your stock list as Excel or CSV, and one month of guard or cleaning bills with the attendance sheets."]),
        step("5. The question (1 minute)", "Which of these three would you want first, with your own figures?")),
    ]);
  } });
})();

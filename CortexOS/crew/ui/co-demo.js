"use strict";
/* The made-up factory: one company in the machines, the warehouse and the billing check, and a five minute walk through it.
   The figures in the walk are what those three pages work out from the made-up data; tests/test_crew_factory.py holds them to it. */
(() => {
  const { h, btn, api } = Co;
  Object.assign(Look.ICONS, { demo: "M3.5 19.500V10l5 3v-3l5 3V5h7v14.500zM8 16.500h.01M12.500 16.500h.01M17 16.500h.01" });
  let D = null, at = -1;  // at: the step that was being shown, so that coming back lands on it

  /* when, what, where to press, what to show, what to ask */
  const STEPS = [
    ["0:00", "Say what this is", "", "Everything here is made up: a small maker of rubber parts. It shows the kind of answer you would get about your own factory.", "What do you check first when you walk in?"],
    ["0:30", "The press that stopped", "machines/press-2", "Press 2 has stood since 40 minutes before you started, with the guard open. Order 118 for Harbour Fittings waits for it. The cost counts at RM 1,200 an hour.", "Who tells you today when a press stops, and how long after?"],
    ["1:30", "The order at risk", "stock/orders", "Order 118 is due tomorrow. It needs 1,200 engine mounts and 800 of them are not on the shelf.", "How would you find that out today?"],
    ["2:30", "What runs out", "stock/items", "Rubber compound NR 60: 160 kg are left and it runs out in 2 days. The 600 kg on the way come 2 days after that, so the presses that use it would stand still in between.", "Who watches this, and what happens on the day they are away?"],
    ["3:30", "The supplier bill that does not match", "billing", "The guard firm's bill for November. Do not pay RM 352.80 of it yet: it charges for 36 guard-hours when nobody stood at the gate. The contract pays 30.5 days a month whatever the month, so the hours are counted against that and not against 30. Open the line to see the rows. No AI worked out any figure.", "Who checks a bill like this before it is paid?"],
    ["4:30", "Close", "", "Take the made-up factory away.", "Which one of these would you want on Monday, and who would read it? Write the answer down."],
  ];

  const start = () => Co.act(async () => { await api("/factory", { json: {} }); await Co.refresh(); });
  const end = () => Co.act(async () => { await api("/factory", { method: "DELETE" }); await Co.refresh(); Co.said("The made-up factory is gone"); });

  function top() {
    if (!D.open && D.left.length && D.can_change) return [h("p", { class: "demo__made" }, h("b", {}, `Something made up is still in ${D.left.join(" and ")}. `), D.own.length ? `You also have ${D.own.join(" and ")} of your own here, and those stay.` : "Take it away, or start again to see the whole factory."),
      h("div", { class: "acts" }, btn("Take the made-up part away", () => end(), { class: "btn--main" }), !D.own.length && btn("Start again", () => start()))];
    if (D.own.length) return h("p", { class: "demo__made" }, `You have ${D.own.join(" and ")} of your own here, so the made-up factory is not offered. The walk below is for a fresh copy.`);
    if (!D.can_change) return h("p", { class: "demo__made" }, D.open ? "The made-up factory is open." : "Somebody who may change things here can start the made-up factory.");
    if (!D.open) return h("div", { class: "acts" }, btn("Start the made-up factory", () => start(), { class: "btn--main" }));
    const late = Date.now() >= new Date(D.until);
    return [h("p", { class: "demo__made" }, h("b", {}, "The made-up factory is open. Nothing in it is real. "), late ? "Press 2 has been mended since. Start again before you show it." : `Press 2 stays stopped until ${Co.clock(new Date(D.until))}.`),
      h("div", { class: "acts" }, btn("Start again", () => start(), { class: late ? "btn--main" : "" }), btn("Take it away", () => end()))];
  }

  Co.page("demo", { title: "Made-up factory", icon: "demo", async render(el) {
    D = await api("/factory");
    Co.add(el, [Co.head("Made-up factory", "One made-up company in Machines, Warehouse and Billing check, and a walk through it that takes 5 minutes."), top(),
      h("ol", { class: "demo" }, STEPS.map(([when, title, go, show, ask], i) => h("li", { "data-step": i }, h("span", { class: "demo__at mute" }, when), h("div", {}, h("h2", {}, title), h("p", {}, show), h("p", { class: "mute" }, "Ask: " + ask),
        go && D.open && h("a", { class: "btn btn--small", href: "#/" + go, onclick: () => { at = i; } }, "Show it")))))]);
    if (at < 0 || !D.open) return;
    const step = el.querySelector(`[data-step="${at}"]`);
    // the page is put on the screen after this, at its top: go to the step once it is there
    let tries = 0; const go = () => { if (step.closest("#page")) { step.scrollIntoView({ block: "center" }); at = -1; } else if (tries++ < 60) requestAnimationFrame(go); };
    requestAnimationFrame(go);
  } });
})();

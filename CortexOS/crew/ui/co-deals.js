"use strict";
/* Deals: a board by stage. Each currency has its own total; they are never added together. */
(() => {
  const { h, btn } = Co;
  let all = [];
  const isOpen = (d) => !["won", "lost"].includes(d.stage);
  const worth = (ds) => { const t = Co.totals(ds); return [...t.parts.map((p) => h("span", {}, p)), t.blank ? h("span", { class: "mute" }, `${t.blank} with no amount`) : null]; };
  const change = (d, fields, done) => Co.act(() => Co.quick("deals", d, fields, done));
  async function give(at, d) { const opts = await Co.ownerOptions(all.map((x) => x.owner)); Look.menu(at, opts.map(([v, n]) => ({ text: n, on: (d.owner || "") === v, run: () => (d.owner || "") !== v && Co.givenTo(v, n, (v, n) => change(d, { owner: v }, v ? `Given to ${n}` : "Nobody looks after it now")) })), { title: "Who looks after it" }); }
  function card(d) {
    const n = Co.due(d.next_on);
    return h("article", {}, h("button", { type: "button", class: "plain name", "data-k": "d" + d.id, "data-row": d.id, onclick: (e) => { if (!e.currentTarget.dataset.editing) Co.act(() => Co.dealForm(d)); } }, Co.title(d)), h("button", { type: "button", class: "icon r__edit card__edit", "data-k": "e" + d.id, "aria-label": "Change the name of " + Co.title(d), title: "Change the name", onclick: (e) => Look.edit(e.currentTarget.parentNode.querySelector("[data-row]"), { value: Co.title(d), label: "Name of the deal", save: (v) => change(d, { title: v }, "Name changed") }) }, Look.icon("edit")), h("p", { class: "card__who" }, Co.nameOf(d.account_id) || "No customer", ", ", h("button", { type: "button", class: "r__cell card__owner", "data-k": "o" + d.id, "aria-label": `Who looks after it: ${d.owner ? Co.who(d.owner) : "Nobody yet"}. Change`, onclick: (e) => give(e.currentTarget, d) }, d.owner ? Co.who(d.owner) : "Nobody yet")), h("p", { class: "card__sum" }, Co.money(d.amount, d.currency) || h("span", { class: "mute" }, "No amount yet")),
      isOpen(d) && (d.next_step ? h("p", { class: "card__next" }, d.next_step, h("button", { type: "button", class: "r__cell card__date" + (n.late ? " late" : ""), "data-k": "u" + d.id, "aria-label": `When: ${n.text || "no date"}. Change`, onclick: (e) => { if (!e.currentTarget.dataset.editing) Look.edit(e.currentTarget, { value: d.next_on || "", type: "date", label: "Date of the next step", save: (v) => change(d, { next_on: v || null }, v ? "Date changed" : "No date now") }); } }, n.text || "No date")) : btn("Set next step", () => Co.act(() => Co.nextStep(d)), { class: "btn--ask btn--small" })));
  }
  function draw(el, r) {
    const q = (r.q.get("q") || "").toLowerCase(), owner = r.q.get("owner") || "";
    const deals = all.filter((d) => (!q || `${Co.title(d)} ${Co.nameOf(d.account_id)}`.toLowerCase().includes(q)) && (!owner || d.owner === owner)), open = deals.filter(isOpen);
    Co.add(el, [Co.head("Deals", "", btn("New deal", () => Co.act(() => Co.dealForm(null)), { class: "writes btn--main btn--new" }))]);
    if (!all.length) { el.append(Co.empty("No deals yet", "A deal is anything a customer may buy from you: a quote, an order you are talking about, a repeat job.", btn("Add your first deal", () => Co.act(() => Co.dealForm(null)), { class: "writes btn--main" }))); return; }
    const owners = [...new Set(all.map((d) => d.owner).filter(Boolean))]; Co.owners = owners;
    const sum = Co.totals(open); el.append(h("p", { class: "worth" }, h("span", {}, `${Co.some(open.length, "open deal")} worth`), sum.parts.length ? sum.parts.map((p) => h("b", {}, p)) : h("b", {}, "nothing yet"), sum.parts.length > 1 && h("small", {}, "Each currency is counted on its own.")));
    el.append(h("div", { class: "filters" }, h("label", { class: "grow" }, h("span", { class: "sr" }, "Search deals"), h("input", { type: "search", "data-k": "dq", placeholder: "Search deals or customers", value: r.q.get("q") || "", oninput: Co.later((v) => { Co.setQuery({ q: v }); Co.redraw(); }, 120) })), owners.length > 1 && h("label", {}, h("span", { class: "sr" }, "Who looks after it"), h("select", { "data-k": "do", onchange: (e) => { Co.setQuery({ owner: e.target.value }); Co.redraw(); } }, [["", "Everyone"], ...owners.map((o) => [o, Co.who(o)])].map(([v, t]) => h("option", { value: v, selected: v === owner }, t))))));
    el.append(Co.board({ label: "Deals by stage", cols: Co.STAGES, items: deals, col: (d) => d.stage, top: (_, ds) => h("p", { class: "lane__sum" }, worth(ds)), card, move: Co.moveDeal, menu: Co.dealMenu }));
  }
  Co.page("deals", { title: "Deals", icon: "deals", draw, async render(el, r) { [all] = await Promise.all([Co.list("deals"), Co.accounts()]); draw(el, r); } });
})();

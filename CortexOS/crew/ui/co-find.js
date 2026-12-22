"use strict";
/* Ctrl K or Cmd K: jump to a page, start something, or search customers, people, deals, tasks and helpers. */
(() => {
  const { h } = Co, box = document.getElementById("finder"); let run = 0, all = [], at = 0, timer;
  const actions = () => [["New task", () => Co.act(() => Co.taskForm(null))], ["New deal", () => Co.act(() => Co.dealForm(null))], ["New customer", () => Co.accountForm(null)]].map(([name, go]) => ({ name, kind: "Start", go }));
  const places = () => [["today", "Today"], ["helpers", "Helpers"], ["customers", "Customers"], ["deals", "Deals"], ["tasks", "Tasks"], ["numbers", "Numbers"], ["setup", "Set up"], ["activity", "Activity"]].map(([p, name]) => ({ name, kind: "Page", go: () => Co.go(p) }));
  function draw(list, out, input, note) {
    all = list; at = Math.min(at, Math.max(0, all.length - 1));
    out.replaceChildren(...all.map((x, i) => h("li", { role: "option", id: "fo" + i, "aria-selected": String(i === at), onclick: () => choose(i), onpointermove: () => { if (at !== i) { at = i; paint(out, input); } } }, h("span", {}, x.name, x.more && h("small", {}, x.more)), h("em", {}, x.kind))), ...(note ? [h("li", { class: "mute finder__note", role: "presentation" }, note)] : []));
    paint(out, input);
  }
  function paint(out, input) { [...out.querySelectorAll("[role=option]")].forEach((li, i) => { li.setAttribute("aria-selected", String(i === at)); if (i === at) li.scrollIntoView({ block: "nearest" }); }); if (all.length) input.setAttribute("aria-activedescendant", "fo" + at); else input.removeAttribute("aria-activedescendant"); }
  function choose(i) { const x = all[i]; if (!x) return; box.close(); x.go(); }
  async function search(q, out, input) {
    const me = ++run, low = q.toLowerCase(), hit = (x) => x.name.toLowerCase().includes(low), near = [...places(), ...actions()].filter(hit); at = 0;
    if (!q) return draw([...places(), ...actions()], out, input);
    draw(near, out, input, "Searching");
    const get = (k) => Co.list(k, { q, limit: 6 }).catch((e) => { if (e.status === 0) throw e; return []; });
    try {
      const [acc, people, deals, tasks, helpers] = await Promise.all([get("accounts"), get("people"), get("deals"), get("tasks"), Co.helpers(), Co.accounts().catch(() => [])]); if (me !== run) return;
      const found = [...acc.map((a) => ({ name: a.name, more: a.phone, kind: "Customer", go: () => Co.go("customers/" + encodeURIComponent(a.id)) })), ...people.map((p) => ({ name: p.name, more: Co.nameOf(p.account_id), kind: "Person", go: () => Co.go("customers/" + encodeURIComponent(p.account_id)) })), ...deals.map((d) => ({ name: Co.title(d), more: [Co.nameOf(d.account_id), Co.money(d.amount, d.currency)].filter(Boolean).join(", "), kind: "Deal", go: () => Co.act(() => Co.dealForm(d)) })), ...tasks.map((t) => ({ name: Co.title(t), more: [Co.shortId(t), Co.word(Co.STATUS, t.status)].filter(Boolean).join(", "), kind: "Task", go: () => Co.act(() => Co.taskForm(t)) })), ...helpers.filter(hit).map((b) => ({ name: b.name, kind: "Helper", go: () => Co.go("helpers/" + encodeURIComponent(b.id)) }))];
      const list = [...near, ...found]; draw(list, out, input, list.length ? "" : `Nothing matches "${q}". Try part of a name or a short number such as T-12.`);
    } catch (e) { if (me === run) draw(near, out, input, e.message); }
  }
  Co.find = () => {
    if (box.open) return box.close(); if (document.querySelector("dialog[open]") || document.body.classList.contains("no-company")) return;
    const out = h("ul", { role: "listbox", id: "finderList", "aria-label": "Results" }), input = h("input", { type: "text", role: "combobox", "aria-expanded": "true", "aria-controls": "finderList", "aria-label": "Find or jump to", placeholder: "Find a customer, deal, task or page", autocomplete: "off", oninput: () => { clearTimeout(timer); timer = setTimeout(() => search(input.value.trim(), out, input), 120); },
      onkeydown: (e) => { if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); if (all.length) { at = (at + (e.key === "ArrowDown" ? 1 : -1) + all.length) % all.length; paint(out, input); } } else if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); choose(at); } } });
    box.replaceChildren(h("div", { class: "finder__top" }, input, Co.btn("Close", () => box.close(), { class: "btn--small" })), out); box.showModal(); input.focus(); search("", out, input);
  };
  box.addEventListener("click", (e) => { if (e.target === box) box.close(); });
})();

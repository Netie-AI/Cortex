"use strict";
/* Customers: the list with search, and one customer's page with the full story. */
(() => {
  const { h, btn, link, api, rows, book, entry, section } = Co;
  let timer;
  async function listPage(el, r) {
    const q = r.q.get("q") || "", found = q ? await Co.list("accounts", { q }) : await Co.accounts(true), deals = await Co.list("deals").catch(() => []);
    const open = (a) => deals.filter((d) => String(d.account_id) === String(a.id) && !["won", "lost"].includes(d.stage));
    Co.add(el, [Co.head("Customers", "", btn("Bring in from your files", () => Co.act(bringIn)), btn("New customer", () => Co.accountForm(null), { class: "btn--main" }))]);
    el.append(h("div", { class: "filters" }, h("label", { class: "grow" }, h("span", { class: "sr" }, "Search customers"), h("input", { type: "search", "data-k": "cq", placeholder: "Search by name, phone or email", value: q, oninput: (e) => { clearTimeout(timer); const v = e.target.value.trim(); timer = setTimeout(() => Co.setFilter({ q: v }), 250); } })), h("span", { class: "mute count" }, Co.some(found.length, "customer"))));
    if (!found.length) { el.append(q ? Co.empty(`No customer matches "${q}"`, "Try part of the name, or a phone number.", btn("Clear search", () => Co.setFilter({ q: "" }))) : Co.empty("No customers yet", "Add one by hand, or drop in a customer list on the Set up page.", link("Set up", "#/setup", "btn"))); return; }
    el.append(h("ul", { class: "people" }, found.map((a) => { const mine = open(a), t = Co.totals(mine); return h("li", {}, h("a", { href: "#/customers/" + encodeURIComponent(a.id), "data-k": "c" + a.id }, h("b", {}, a.name || "No name"), h("span", { class: "people__how" }, [a.phone, a.email].filter(Boolean).join(", ") || "No contact details yet"), h("span", { class: "people__deals" }, mine.length ? `${Co.some(mine.length, "open deal")}${t.parts.length ? ", " + t.parts.join(" and ") : ""}` : ""))); })));
  }

  async function onePage(el, r) {
    const id = encodeURIComponent(r.id);
    const [all] = await Promise.all([api(`/company/accounts/${id}/story`), Co.accounts()]), a = all.account, { people = [], deals = [], tasks = [], notes = [], events = [] } = all;
    Co.add(el, [h("a", { href: "#/customers", class: "up" }, "All customers"), Co.head(a.name, "", btn("Draft an email", () => Co.act(() => draft(a))), btn("Edit", () => Co.accountForm(a)))]);
    const facts = [["Phone", a.phone, a.phone && "tel:" + String(a.phone).replace(/[^\d+]/g, "")], ["Email", a.email, a.email && "mailto:" + a.email], ["Website", a.website], ["Address", a.address], ["Relationship", Co.word(Co.RELATION, a.status)], ["Notes", a.about], ["Looked after by", Co.who(a.owner)]].filter(([, v]) => v);
    const side = h("div", { class: "one__facts" },
      section("Facts", "", facts.length ? h("dl", { class: "facts" }, facts.map(([k, v, to]) => [h("dt", {}, k), h("dd", {}, to ? h("a", { href: to }, v) : v)])) : h("p", { class: "mute" }, "No phone, email or address yet."), a.source && h("p", { class: "mute small" }, "From " + a.source)),
      section("People", "", people.map((p) => h("button", { type: "button", class: "line", onclick: () => personForm(a, p) }, h("b", {}, p.name), h("small", {}, [p.role, p.phone, p.email].filter(Boolean).join(", ")))), btn("Add a person", () => personForm(a), { class: "btn--small" })),
      section("Deals", "", deals.map((d) => h("button", { type: "button", class: "line", onclick: () => Co.act(() => Co.dealForm(d)) }, h("b", {}, Co.title(d)), h("small", {}, [Co.word(Co.STAGES, d.stage), Co.money(d.amount, d.currency), d.next_step ? "Next: " + d.next_step : ""].filter(Boolean).join(", ")))), btn("Add a deal", () => Co.act(() => Co.dealForm(null, { account_id: a.id })), { class: "btn--small" })),
      section("Tasks", "", tasks.filter((t) => t.status !== "done").map((t) => h("button", { type: "button", class: "line", onclick: () => Co.act(() => Co.taskForm(t)) }, h("b", {}, Co.title(t)), h("small", {}, [Co.shortId(t), Co.word(Co.STATUS, t.status), Co.due(t.due_on).text].filter(Boolean).join(", ")))), btn("Add a task", () => Co.act(() => Co.taskForm(null, { account_id: a.id })), { class: "btn--small" })));
    const note = h("textarea", { "data-k": "note", rows: "2", "aria-label": "Note", placeholder: "Write down a call, a visit or a promise" });
    const main = h("div", { class: "one__story" }, section("The full story", "", h("form", { class: "note-in", onsubmit: (e) => { e.preventDefault(); const text = note.value.trim(); if (text) Co.act(async () => { await Co.save("notes", null, { account_id: a.id, text }, "Note added"); note.value = ""; await Co.refresh(); }); } }, note, h("button", { type: "submit", class: "btn" }, "Add note")),
      !events.length ? h("p", { class: "mute" }, "Nothing has happened yet. Notes, deals, tasks and emails show here in time order.") : book("The full story", [...events].reverse().map((x) => { const d = Co.at(x); return entry([h("time", { datetime: d ? d.toISOString() : "" }, d ? d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: d.getFullYear() === new Date().getFullYear() ? undefined : "numeric" }) : "No date")], [h("p", { class: "tell" }, tell(x)), h("small", {}, [Co.who(x.who), Co.clock(d)].filter(Boolean).join(", "))], null, x.kind === "notes" ? "entry--note" : ""); })), all.events_left_out > 0 && h("p", { class: "mute" }, `${all.events_left_out} older entries are not shown.`)));
    el.append(h("div", { class: "one" }, main, side));
    function tell(x) { const note = x.kind === "notes" && x.action === "create" && notes.find((n) => n.id === x.id); return note ? note.text : x.kind === "accounts" && x.action !== "update" ? (x.action === "delete" ? "Customer deleted" : "Customer added") : Co.changeText(x); }
  }

  const personForm = (a, p) => Co.form({ title: p ? p.name : "New person at " + a.name, ok: p ? "Save" : "Add person", values: p || null, fields: [{ name: "name", label: "Name", required: true }, { name: "role", label: "Role", placeholder: "Buyer" }, { name: "phone", label: "Phone", type: "tel", half: true }, { name: "email", label: "Email", type: "email", half: true }],
    submit: async (f) => { const v = Co.orNull(f); if (p && !Object.keys(v).length) return; if (!p) { v.account_id = a.id; for (const k of Object.keys(v)) if (v[k] === null) delete v[k]; } await Co.save("people", p, v, p ? "Person saved" : "Person added"); }, remove: p && { run: () => Co.save("people", p, null, "Person deleted") } });

  function draft(a) {
    return Co.form({ title: "Draft an email to " + a.name, intro: "Nothing is sent. You get a draft to read, change and send yourself.", ok: "Write draft", fields: [{ name: "purpose", label: "What is it for", options: [["follow_up", "Follow up after we talked"], ["quote_chaser", "Ask about an open quote"], ["payment_reminder", "Remind them to pay"]] }],
      submit: async (f) => { const d = await api("/outputs/email-draft", { json: { account_id: a.id, purpose: f.purpose } }), box = document.getElementById("coBox"), file = d.file?.id; const text = h("textarea", { rows: "12", "aria-label": "Message", value: d.body || "" }), subject = h("input", { "aria-label": "Subject", value: d.subject || "" });
        box.replaceChildren(h("h2", {}, "Draft, not sent"), d.to ? h("p", {}, "To: " + d.to) : "", h("div", { class: "field" }, h("label", {}, "Subject", subject)), h("div", { class: "field" }, h("label", {}, "Message", text)), h("p", { class: "mute" }, rows(d.notes).join(" ")), h("p", { class: "mute" }, "Read it, then send it yourself. The download holds the text as it was first written; to use your changes, copy it."), h("div", { class: "box__do" }, btn("Close", () => box.close()), btn("Copy", async () => { try { await navigator.clipboard.writeText(`${subject.value}\n\n${text.value}`); Co.said("Copied"); } catch { text.select(); Co.said("Press Ctrl C to copy"); } }), file !== undefined && h("a", { class: "btn btn--main", href: "/crew/outputs/files/" + encodeURIComponent(file), download: "" }, "Download")));
        return false; } });
  }

  async function bringIn() {
    const n = await api("/company/numbers").catch(() => null), space = n?.space_id;
    if (!space) { Co.said("No business data is loaded yet. Start on the Set up page.", { text: "Set up", run: () => Co.go("setup") }); return; }
    const got = await api("/company/import", { json: { space_id: space } }), found = rows(got, "proposals").filter((c) => c.action === "add"), box = document.getElementById("coBox");
    if (!found.length) { Co.said("No new customers were found in your business data."); return; }
    const err = h("p", { class: "err", role: "alert" }), ticks = found.map((c) => h("input", { type: "checkbox", checked: !c.matches?.length, value: c.name }));
    box.replaceChildren(h("form", { onsubmit: async (e) => {
      e.preventDefault(); const ok = e.submitter; ok.disabled = true;
      try { const x = await api(`/company/import/${encodeURIComponent(got.import_id)}/confirm`, { json: { accept: found.filter((_, i) => ticks[i].checked).map((c) => c.key) } }); box.close(); Co.said(`${Co.some(rows(x.added).length, "customer")} added`); await Co.accounts(true); await Co.refresh(); }
      catch (x) { err.textContent = x.message; ok.disabled = false; }
    } }, h("h2", {}, `Add these ${Co.some(found.length, "customer")}?`), h("p", { class: "mute" }, "Found in your business data. Untick any you do not want. " + (got.note || "")), h("div", { class: "ticks" }, found.map((c, i) => h("label", {}, ticks[i], h("span", {}, h("b", {}, c.name), h("small", {}, c.matches?.length ? "Looks like " + c.matches[0].name + ", already in your list" : (c.seen_in || []).map((s) => s.title).join(", ")))))), err, h("div", { class: "box__do" }, btn("Cancel", () => box.close()), h("button", { type: "submit", class: "btn btn--main" }, "Add ticked customers")))); box.showModal();
  }
  Co.bringIn = bringIn;
  Co.page("customers", { title: "Customers", render: (el, r) => r.id ? onePage(el, r) : listPage(el, r) });
})();

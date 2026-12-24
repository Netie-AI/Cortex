"use strict";
/* Customers: the list with search, and one customer's page with the full story. */
(() => {
  const { h, btn, link, api, rows, section } = Co;
  const at = (a) => "#/customers/" + encodeURIComponent(a.id);
  const remove = (a) => Co.act(async () => { await Co.save("accounts", a, null, "Customer deleted"); if (Co.route().id) Co.go("customers"); else await Co.refresh(); });
  const change = (a, fields, done) => Co.act(() => Co.quick("accounts", a, fields, done));
  const relation = (at_, a) => Look.menu(at_, Co.RELATION.map(([v, n]) => ({ text: n, on: a.status === v, run: () => a.status !== v && change(a, { status: v }, `${a.name} is now: ${n.toLowerCase()}`) })), { title: "Relationship" });
  const rename = (el, a) => el && Look.edit(el, { value: a.name, label: "Name of the customer", max: 200, save: (v) => change(a, { name: v }, "Name changed") });
  const menu = (a) => [!Co.route().id && { text: "Open", icon: "open", key: "Enter", run: () => Co.go("customers/" + encodeURIComponent(a.id)) }, { text: "Change the name", icon: "edit", run: () => rename(document.querySelector(`#page [data-record="${CSS.escape(a.id)}"]`), a) }, !Co.route().id && { text: "Change the relationship", icon: "person", run: () => relation(document.querySelector(`#page [data-id="${CSS.escape(a.id)}"] .more`), a) }, { text: "Ask Netie about them", icon: "netie", run: () => Co.askAbout(a.name) }, { text: "Draft an email", icon: "mail", run: () => draft(a) }, "-", { text: "New deal", icon: "deals", run: () => Co.act(() => Co.dealForm(null, { account_id: a.id })) }, { text: "New task", icon: "tasks", run: () => Co.act(() => Co.taskForm(null, { account_id: a.id })) }, "-", { text: "Edit", icon: "edit", run: () => Co.accountForm(a) }, { text: "Delete", icon: "bin", bad: true, run: () => remove(a) }];

  /* ---- the list ---- */
  let all = [], deals = [];
  function draw(el, r) {
    if (r.id) return onePage(el, r);
    const q = r.q.get("q") || "", low = q.toLowerCase(), found = all.filter((a) => !q || [a.name, a.phone, a.email].some((v) => String(v || "").toLowerCase().includes(low)) || (/\d{3}/.test(q) && String(a.phone || "").replace(/\D/g, "").includes(q.replace(/\D/g, ""))));
    const open = new Map(); for (const d of deals) if (!["won", "lost"].includes(d.stage)) open.set(String(d.account_id), [...(open.get(String(d.account_id)) || []), d]);
    Co.add(el, [Co.head("Customers", "", btn("Bring in from your files", () => Co.act(bringIn)), btn("New customer", () => Co.accountForm(null), { class: "btn--main btn--new" }))]);
    if (!all.length) { el.append(Co.empty("No customers yet", "Add one by hand, or drop in a customer list on the Set up page.", link("Set up", "#/setup", "btn"))); return; }
    el.append(h("div", { class: "filters" }, h("label", { class: "grow" }, h("span", { class: "sr" }, "Search customers"), h("input", { type: "search", "data-k": "cq", placeholder: "Search by name, phone or email", value: q, oninput: Co.later((v) => { Co.setQuery({ q: v }); Co.redraw(); }, 120) })), h("span", { class: "mute count" }, Co.some(found.length, "customer"))));
    if (!found.length) { el.append(Co.empty(`No customer matches "${q}"`, "Try part of the name, or a phone number.", btn("Clear search", () => { Co.setQuery({ q: "" }); Co.redraw(); }))); return; }
    const list = h("ul", { class: "people", "aria-label": "Customers" }, found.map((a) => { const mine = open.get(String(a.id)) || [], t = Co.totals(mine); return h("li", { "data-m": "c" + a.id, "data-id": a.id }, h("a", { href: at(a), "data-k": "c" + a.id, "data-row": a.id }, h("b", { "data-record": a.id }, a.name || "No name"), h("span", { class: "people__rel is-editable", title: "Change the relationship", onclick: (e) => { e.preventDefault(); e.stopPropagation(); relation(e.currentTarget, a); } }, Co.word(Co.RELATION, a.status)), h("span", { class: "people__how" }, [a.phone, a.email].filter(Boolean).join(", ") || "No contact details yet"), h("span", { class: "people__deals" }, mine.length ? `${Co.some(mine.length, "deal")}${t.parts.length ? ", " + t.parts.join(" and ") : ""}` : "")), Co.moreBtn(a.name, () => menu(a))); }));
    const split = innerWidth >= 1400 && !document.body.classList.contains("has-dock") && !document.body.classList.contains("has-beside"), side = split && h("section", { class: "pre", "aria-label": "The customer you picked", "aria-live": "polite" });
    if (split) {   /* wide: a press shows them here, Enter or a second press opens the whole page */
      if (!found.some((a) => String(a.id) === near)) near = String(found[0].id);
      list.addEventListener("click", (e) => { const a = e.target.closest("a[data-row]"); if (!a || e.ctrlKey || e.metaKey || e.shiftKey || e.detail === 0 || a.dataset.row === near) return; e.preventDefault(); near = a.dataset.row; mark(list); glance(side, found.find((x) => String(x.id) === near)); });
      mark(list); glance(side, found.find((x) => String(x.id) === near));
    }
    Look.onMenu(list, (row) => menu(found.find((a) => String(a.id) === row.dataset.id)), "li");
    const top = h("div", { class: "people__top", "aria-hidden": "true" }, h("div", {}, h("span", {}, "Name"), h("span", {}, "Relationship"), h("span", {}, "Contact"), h("span", {}, "Open deals"))); if (split) el.append(h("div", { class: "home__q people__two" }, h("div", { class: "q__box" }, top, list), side)); else el.append(top, list);
  }
  let near = "";
  const mark = (list) => list.querySelectorAll("a[data-row]").forEach((a) => a.dataset.row === near ? a.setAttribute("aria-current", "true") : a.removeAttribute("aria-current"));
  async function glance(box, a) {
    const v = await api(`/company/accounts/${encodeURIComponent(a.id)}/story`).catch(() => null); if (!v || near !== String(a.id)) return;
    const open = v.deals.filter((d) => !["won", "lost"].includes(d.stage)), work = v.tasks.filter((t) => t.status !== "done"), t = Co.totals(open), person = v.people[0], past = v.events.slice(-6).reverse();
    box.replaceChildren(h("header", {}, h("span", {}, Co.word(Co.RELATION, a.status)), h("a", { class: "icon", href: at(a), title: "Open the whole page (Enter)", "aria-label": "Open " + a.name }, Look.icon("open"))), h("div", { class: "pre__b" }, h("h2", {}, a.name), h("p", { class: "pre__l" }, [open.length ? `${Co.some(open.length, "open deal")}${t.parts.length ? " worth " + t.parts.join(" and ") : ""}` : "No open deal", work.length ? Co.some(work.length, "task") + " to do" : ""].filter(Boolean).join(", ")),
      h("dl", { class: "facts" }, [["Person", person && [person.name, person.role].filter(Boolean).join(", ")], ["Phone", a.phone], ["Email", a.email], ["Address", a.address], ["Notes", a.about && Co.linked(a.about)]].filter(([, x]) => x).map(([k, x]) => h("div", {}, h("dt", {}, k), h("dd", {}, x)))),
      h("div", { class: "acts" }, link("Open", at(a), "btn btn--main"), btn("New deal", () => Co.act(() => Co.dealForm(null, { account_id: a.id }))), btn("New task", () => Co.act(() => Co.taskForm(null, { account_id: a.id }))), btn("Ask Netie", () => Co.askAbout(a.name), { class: "btn--quiet" })),
      (open.length > 0 || work.length > 0) && h("div", { class: "pre__more" }, h("h3", {}, "Open now"), h("ul", { class: "rows" }, open.map((d) => h("li", { class: "r" }, Look.icon("deals"), h("div", {}, h("button", { type: "button", class: "plain name", onclick: () => Co.act(() => Co.dealForm(d)) }, Co.title(d)), h("span", { class: "r__m" }, d.next_step || "No next step")), h("span", { class: "r__cell" }, Co.money(d.amount, d.currency)))), work.map(Co.taskLine))),
      past.length > 0 && h("div", { class: "pre__more" }, h("h3", {}, "Lately"), h("ul", { class: "since" }, past.map((x) => { const n = x.kind === "notes" && v.notes.find((y) => y.id === x.id); return h("li", {}, n ? Co.linked(n.text) : x.kind === "accounts" && x.action !== "update" ? "Customer added" : Co.changed(x), h("small", {}, `${Co.who(x.who) || "Someone"}, ${Co.niceDay(Co.iso(Co.at(x)))}`)); })))));
  }

  /* ---- one customer: what is open and what happened on the left, who they are on the right ---- */
  let one = null, files = [];
  function onePage(el, r) {
    const { account: a, people = [], deals: ds = [], tasks = [], notes = [], events = [] } = one, open = ds.filter((d) => !["won", "lost"].includes(d.stage)), past = ds.filter((d) => !open.includes(d)), work = tasks.filter((t) => t.status !== "done"), t = Co.totals(open);
    el.append(h("header", { class: "head" }, h("div", {}, h("div", { class: "one__h" }, h("h1", { "data-record": a.id }, a.name || "No name"), h("button", { type: "button", class: "icon", "aria-label": "Change the name", title: "Change the name", onclick: (e) => rename(e.currentTarget.parentNode.querySelector("h1"), a) }, Look.icon("edit")), h("button", { type: "button", class: "chip chip--" + a.status, "aria-label": "Relationship: " + Co.word(Co.RELATION, a.status) + ". Change", onclick: (e) => relation(e.currentTarget, a) }, Co.word(Co.RELATION, a.status))), h("p", { class: "lead" }, [open.length ? `${Co.some(open.length, "open deal")}${t.parts.length ? " worth " + t.parts.join(" and ") : ""}` : "No open deal", work.length ? Co.some(work.length, "task") + " to do" : "", a.owner ? "looked after by " + (Co.who(a.owner) === "You" ? "you" : Co.who(a.owner)) : ""].filter(Boolean).join(", "))),
      h("div", { class: "acts" }, btn([Look.icon("netie"), "Ask Netie about them"], () => Co.askAbout(a.name)), btn("Draft an email", () => Co.act(() => draft(a))), btn("Edit", () => Co.accountForm(a)), (() => { const m = Co.moreBtn(a.name, () => menu(a)); m.className = "icon"; return m; })())));
    const fact = [["Phone", a.phone, a.phone && "tel:" + String(a.phone).replace(/[^\d+]/g, "")], ["Email", a.email, a.email && "mailto:" + a.email], ["Website", a.website], ["Address", a.address], ["Notes", a.about && Co.linked(a.about)]].filter(([, v]) => v);
    const deal = (d) => { const n = Co.due(d.next_on); return h("li", { "data-m": "d" + d.id, "data-id": d.id, "data-deal": "1" }, h("button", { type: "button", class: "line", "data-k": "d" + d.id, "data-row": d.id, onclick: () => Co.act(() => Co.dealForm(d)) }, h("span", {}, h("b", {}, Co.title(d)), h("small", {}, [Co.word(Co.STAGES, d.stage), d.next_step ? "next: " + d.next_step : open.includes(d) ? "no next step" : "", d.next_step && n.text ? n.text.toLowerCase().replace(/^[a-z]+day$/, (w) => w[0].toUpperCase() + w.slice(1)) : ""].filter(Boolean).join(", "))), h("span", { class: "num", style: "flex:none" }, Co.money(d.amount, d.currency)))); };
    const side = h("aside", { class: "one__facts" },
      section("Facts", "", fact.length ? h("dl", { class: "facts" }, fact.map(([k, v, to]) => h("div", {}, h("dt", {}, k), h("dd", {}, to ? h("a", { href: to }, v) : v)))) : h("p", { class: "mute" }, "No phone, email or address yet."), a.source && h("p", { class: "mute small" }, "From " + a.source)),
      section(["People", people.length || ""], "", people.map((p) => h("button", { type: "button", class: "line", "data-k": "p" + p.id, onclick: () => personForm(a, p) }, h("span", {}, h("b", {}, p.name), h("small", {}, [p.role, p.phone, p.email].filter(Boolean).join(", "))))), btn("Add a person", () => personForm(a), { class: "btn--small" })),
      section(["Files", files.length || ""], "", files.length ? h("ul", { class: "plainlist" }, files.slice(0, 12).map((f) => h("li", {}, h("a", { href: "/crew/outputs/files/" + encodeURIComponent(f.id), download: "", class: "file" }, h("i", {}, (/\.([a-z0-9]{1,5})$/i.exec(f.name) || [0, "file"])[1]), h("span", {}, f.name))))) : h("p", { class: "mute" }, "Drafts and files made for them, with their name in the title, show here.")));
    const note = h("textarea", { "data-k": "note", "data-links": true, rows: "1", "aria-label": "Note", placeholder: "Write down a call, a visit or a promise", oninput: () => { note.style.height = "auto"; note.style.height = Math.min(note.scrollHeight + 2, 200) + "px"; }, onkeydown: (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); note.form.requestSubmit(); } } });
    const main = h("div", {}, Look.slot("customer-ask")?.(a), Co.customerMail?.(a.id),
      section(["Open deals", open.length || ""], "", open.length ? h("ul", { class: "rows" }, open.map(deal)) : h("p", { class: "mute" }, "Nothing is being talked about right now."), past.length > 0 && h("details", { class: "steps", style: "margin-top:8px" }, h("summary", {}, `${past.length} won or lost`), h("ul", { class: "rows", style: "color:var(--ink);font-size:14px" }, past.map(deal))), btn("Add a deal", () => Co.act(() => Co.dealForm(null, { account_id: a.id })), { class: "btn--small" })),
      section(["Tasks", work.length || ""], "", work.length ? h("ul", { class: "rows" }, work.map(Co.taskLine)) : h("p", { class: "mute" }, "Nothing to do for them right now."), btn("Add a task", () => Co.act(() => Co.taskForm(null, { account_id: a.id })), { class: "btn--small" })),
      section("Time line", "", h("form", { class: "note-in", onsubmit: (e) => { e.preventDefault(); const text = note.value.trim(); if (text) Co.act(async () => { await Co.save("notes", null, { account_id: a.id, text }, "Note added"); note.value = ""; await Co.refresh(); }); } }, note, h("button", { type: "submit", class: "btn" }, "Add note")),
        !events.length ? h("p", { class: "mute" }, "Nothing has happened yet. Notes, deals, tasks and emails show here in time order.") : h("ol", { class: "story" }, [...events].reverse().map((x) => { const d = Co.at(x); return h("li", { class: x.kind === "notes" ? "is-note" : null, "data-m": "h" + (x.history_id ?? "") }, h("time", { datetime: d ? d.toISOString() : null }, d ? d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: d.getFullYear() === new Date().getFullYear() ? undefined : "2-digit" }) : "No date"), h("div", {}, h("p", {}, tell(x)), h("small", {}, [Co.who(x.who), Co.clock(d)].filter(Boolean).join(", ")))); })), one.events_left_out > 0 && h("p", { class: "mute" }, `${one.events_left_out} older entries are not shown.`)));
    Look.onMenu(main, (row) => row.dataset.deal ? Co.dealMenu(ds.find((d) => String(d.id) === row.dataset.id)) : Co.taskMenu(work.find((x) => String(x.id) === row.dataset.id)), "[data-id]");
    main.append(Co.links.back("accounts/" + a.id, { lists: false })); el.append(h("div", { class: "one" }, main, side));
    function tell(x) { const n = x.kind === "notes" && x.action === "create" && notes.find((y) => y.id === x.id); return n ? Co.linked(n.text) : x.kind === "accounts" && x.action !== "update" ? (x.action === "delete" ? "Customer deleted" : "Customer added") : Co.changed(x); }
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
  Co.page("customers", { title: "Customers", icon: "customers", draw, async render(el, r) {
    if (r.id) {
      const id = encodeURIComponent(r.id), [got, , made] = await Promise.all([api(`/company/accounts/${id}/story`), Co.accounts(), api("/outputs/files").then((x) => rows(x, "files"), () => [])]);
      /* A file belongs here when the customer's name is in its title; that is how drafts are named. */
      one = got; const name = String(got.account.name || "").toLowerCase().replace(/[^\p{L}\p{N} .()-]+/gu, " ").replace(/ +/g, " ").trim(); files = name.length > 2 ? made.filter((f) => String(f.name || "").toLowerCase().includes(name)) : [];
      Look.context({ kind: "accounts", id: r.id, name: got.account.name || "" });
    } else [all, deals] = await Promise.all([Co.accounts(true), Co.list("deals").catch(() => [])]);
    draw(el, r);
  } });
})();

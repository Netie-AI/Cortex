"use strict";
/* The one inbox: mail, WhatsApp and the room of everyone in one list, each with its source, who it is from, what it is about,
   the customer or deal it belongs to, and a suggested owner with the company rule and the record it came from. Nothing is
   given to anybody until a person presses Confirm; that makes a task, and Undo takes it back. Also here: one WhatsApp chat,
   the WhatsApp set-up for an owner, and dropping in an exported chat file. There is no Send: nothing goes to WhatsApp.
   #/inbox, #/inbox/whatsapp/<chat>, #/inbox/setup. Behind CREW_CHANNELS=1: when it is off the server says 404 and the page says so. */
(() => {
  const { h, btn, api } = Co, enc = encodeURIComponent;
  const STYLE = `
    .ib-tools { display: flex; flex-wrap: wrap; gap: 8px; margin: 0 0 12px; }
    .ib-tools button[aria-pressed="true"] { font-weight: 700; text-decoration: underline; }
    .ib-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 10px; }
    .ib-item { border: 1px solid var(--line, #d5dedb); border-radius: 10px; padding: 12px 14px; display: grid; gap: 6px; }
    .ib-top { display: flex; flex-wrap: wrap; gap: 6px 10px; align-items: baseline; }
    .ib-src { font-size: 12px; font-weight: 700; padding: 1px 8px; border-radius: 99px; background: var(--soft, #e9f0ed); }
    .ib-about { overflow-wrap: anywhere; unicode-bidi: plaintext; }
    .ib-owner { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
    .ib-owner select, .ib-owner input { min-height: 36px; max-width: 100%; }
    .ib-rule { font-size: 13px; }
    .ib-msgs { list-style: none; padding: 0; display: grid; gap: 8px; }
    .ib-msg { padding: 8px 12px; border-radius: 8px; background: var(--soft, #e9f0ed); overflow-wrap: anywhere; unicode-bidi: plaintext; white-space: pre-wrap; }
    .ib-code { font-family: ui-monospace, monospace; overflow-wrap: anywhere; user-select: all; }
    .ib-drop { border: 2px dashed var(--line, #c4cfcb); border-radius: 10px; padding: 16px; text-align: center; }
    .ib-drop.is-over { border-style: solid; }
    @media (max-width: 600px) { .ib-item { padding: 10px; } .ib-owner > * { flex: 1 1 100%; } }
    @media (prefers-reduced-motion: reduce) { .ib-item, .ib-drop { transition: none !important; animation: none !important; } }`;
  document.head.append(h("style", {}, STYLE));

  const when = (s) => { const d = Co.stamp(s); return d ? `${Co.niceDay(Co.iso(d))} ${Co.clock(d)}` : ""; };
  const off = (e) => e.status === 404 ? Co.empty("The inbox is not switched on", "An owner turns it on with the setting CREW_CHANNELS=1, then starts Netie again.") : Co.empty("The inbox could not be loaded", e.message, btn("Try again", () => Co.refresh(), { class: "btn--main" }));

  /* ---- the list ---- */
  async function listPage(el, r) {
    let got; try { got = await api("/one-inbox"); } catch (e) { el.append(off(e)); return; }
    const show = r.q.get("from") || "all";
    el.append(Co.head("Inbox", "Mail, WhatsApp and chat in one list. Nothing is given to anybody until you press Confirm.", btn("WhatsApp set-up", () => Co.go("inbox/setup"), { class: "btn--quiet" })));
    const pick = (v, t) => h("button", { type: "button", class: "btn btn--small btn--quiet", "aria-pressed": String(show === v), onclick: () => Co.setFilter({ from: v === "all" ? "" : v }) }, t);
    el.append(h("div", { class: "ib-tools", role: "group", "aria-label": "Show" }, pick("all", "All"), pick("mail", "Mail"), pick("whatsapp", "WhatsApp"), pick("chat", "Chat")));
    for (const n of got.notes) el.append(h("p", { class: "mute" }, n));
    if (got.hidden.length) el.append(h("p", { class: "mute" }, `${got.hidden.join(" and ")} ${got.hidden.length > 1 ? "are" : "is"} not shown: your role may not open ${got.hidden.length > 1 ? "them" : "it"}.`));
    if (!got.signin) el.append(h("p", { class: "mute" }, "Sign-in is off, so there is nobody to give a message to. Turn sign-in on to use Confirm."));
    const items = got.items.filter((i) => show === "all" || i.source === show || (show === "whatsapp" && i.source === "imported"));
    if (!items.length) { el.append(Co.empty("Nothing here", show === "all" ? "No mail, WhatsApp message or chat line is waiting." : "Nothing from here is waiting.")); return; }
    el.append(h("ul", { class: "ib-list", "aria-label": "Inbox" }, items.map((i) => row(i, got.people))));
  }

  function row(i, people) {
    const s = i.suggestion, top = h("div", { class: "ib-top" }, h("span", { class: "ib-src" }, i.source_label), h("b", {}, i.who), h("small", { class: "mute" }, when(i.at)),
      i.imported && h("small", { class: "mute" }, `Imported ${Co.niceDay(String(i.imported.at).slice(0, 10))}, ${Co.some(i.imported.count, "message")}`));
    const facts = [i.customer && `Customer: ${i.customer.name}`, i.deal && `Deal: ${i.deal.title}`, !i.deal && i.open_deals > 1 && `${i.open_deals} open deals`, i.deadline ? `Deadline: ${Co.niceDay(i.deadline.on)} (${i.deadline.from})` : "No deadline on record"].filter(Boolean);
    const about = i.link ? h("a", { href: i.link, class: "ib-about" }, i.about || "(no words)") : h("span", { class: "ib-about" }, i.about);
    return h("li", { class: "ib-item", "data-key": i.key }, top, about, h("small", { class: "mute" }, facts.join(" · ")), i.owner ? owned(i) : choose(i, s, people));
  }

  function owned(i) {
    const o = i.owner;
    return h("div", { class: "ib-owner" }, h("span", {}, `Owner: ${o.name}. Confirmed by ${o.by}, task ${o.task_id}.`),
      btn("Undo", () => Co.act(async () => { await api("/one-inbox/undo", { json: { key: i.key } }); Co.said("Taken back. The task is gone."); await Co.refresh(); }), { class: "btn--small" }));
  }

  function choose(i, s, people) {
    const who = h("select", { "aria-label": "Owner for this message" }, h("option", { value: "" }, "Choose a person"), people.map((p) => h("option", { value: p.id, selected: s.person && s.person.id === p.id }, p.name)));
    const due = h("input", { type: "date", "aria-label": "Deadline (not required)", value: i.deadline ? i.deadline.on : "" });
    const said = s.person ? [h("b", {}, `Suggested: ${s.person.name}`), h("small", { class: "ib-rule" }, `Rule: ${s.rule_line} From: ${s.record}`)] : [h("b", {}, "Needs an owner"), s.why && h("small", { class: "ib-rule mute" }, s.why)];
    const confirm = () => Co.act(async () => {
      if (!who.value) throw new Co.Fail("Choose a person first, then press Confirm.", 422);
      const got = await api("/one-inbox/confirm", { json: { key: i.key, person_id: who.value, due_on: due.value } });
      Co.said(`Given to ${got.owner}. Task ${got.task.id} is made.`, { text: "Undo", run: async () => { await api("/one-inbox/undo", { json: { key: i.key } }); Co.said("Taken back. The task is gone."); await Co.refresh(); } });
      await Co.refresh();
    });
    return h("div", {}, h("div", { class: "ib-owner" }, ...said), h("div", { class: "ib-owner" }, who, due, btn("Confirm", confirm, { class: "btn--main btn--small", disabled: !people.length })));
  }

  /* ---- one WhatsApp chat ---- */
  async function chatPage(el, chat) {
    let got; try { got = await api("/whatsapp/chats/" + enc(chat)); } catch (e) { el.append(off(e)); return; }
    el.append(Co.head(got.name, "WhatsApp. Read only: nothing can be sent from here.", btn("Back to the inbox", () => Co.go("inbox"), { class: "btn--quiet" })));
    el.append(h("ul", { class: "ib-msgs", "aria-label": "Messages" }, got.messages.map((m) => h("li", { class: "ib-msg" },
      h("small", { class: "mute" }, `${m.who}, ${when(m.sent_at)}${m.source === "imported" ? ", imported file" : ""}`), h("br"),
      m.replies_to && h("small", { class: "mute" }, `Answer to ${m.replies_to.who}: ${m.replies_to.shown}`), m.replies_to && h("br"),
      h("span", {}, m.shown), m.reactions.length > 0 && h("small", { class: "mute" }, "  " + m.reactions.map((x) => `${x.emoji} ${x.who}`).join(", ")),
      m.file && file(m)))));
  }
  function file(m) {
    const f = m.file;
    if (f.state === "kept") return h("p", {}, Co.link(`Open ${f.name || "the file"}`, `/crew/whatsapp/messages/${m.id}/file`));
    if (f.state === "waiting") return h("p", { class: "mute" }, "The file is being fetched from Meta.");
    return h("p", {}, h("span", { class: "mute" }, (f.problem || "The file was not fetched.") + " "), f.state === "failed" && btn("Try again", () => Co.act(async () => { await api(`/whatsapp/messages/${m.id}/fetch`, { method: "POST" }); Co.said("The file is here now."); await Co.refresh(); }), { class: "btn--small" }));
  }

  /* ---- set-up, and an exported chat ---- */
  async function setupPage(el) {
    let got; try { got = await api("/whatsapp/setup"); } catch (e) { el.append(off(e)); return; }
    const owner = "verify_token" in got || !got.phone_number_id;
    el.append(Co.head("WhatsApp set-up", "WhatsApp Business through Meta's official Cloud API. Messages come in; nothing is sent from here.", btn("Back to the inbox", () => Co.go("inbox"), { class: "btn--quiet" })));
    el.append(Co.section("Connection", null, h("p", { role: "status" }, h("b", {}, got.status)), got.problem && h("p", { class: "err", role: "alert" }, got.problem),
      got.refused > 0 && h("p", { class: "mute" }, `${Co.some(got.refused, "message")} for another phone number ${got.refused === 1 ? "was" : "were"} refused.`)));
    if (owner) {
      const fld = (name, label, hint, value) => { const id = "ib-" + name; return h("div", { class: "field" }, h("label", { for: id }, label), h("small", { class: "mute" }, hint), h("input", { id, name, class: "input", value: value || "", autocomplete: "off", spellcheck: "false", required: true })); };
      const err = h("p", { class: "err", role: "alert" });
      const form = h("form", { onsubmit: (e) => { e.preventDefault(); const d = Object.fromEntries(new FormData(form)); Co.act(async () => { try { await api("/whatsapp/setup", { json: d }); err.textContent = ""; Co.said("Saved. Now press Test the link."); await Co.refresh(); } catch (x) { err.textContent = x.message; } }); } },
        fld("phone_number_id", "Phone number id", "The long number on Meta's WhatsApp API page. Not the phone number.", got.phone_number_id),
        fld("token_ref", "Access token, by vault reference", "Save the token on the Vault page, then copy its reference here (ov:...).", got.token_ref),
        fld("secret_ref", "App secret, by vault reference", "Save the app secret on the Vault page, then copy its reference here (ov:...).", got.secret_ref),
        err, h("div", { class: "acts" }, h("button", { type: "submit", class: "btn btn--main" }, "Save"), got.phone_number_id && btn("Test the link", () => Co.act(async () => { await api("/whatsapp/setup/test", { method: "POST" }); await Co.refresh(); })), got.phone_number_id && btn("Take it away", () => Co.act(async () => { await api("/whatsapp/setup", { method: "DELETE" }); await Co.refresh(); }), { class: "btn--quiet" })));
      el.append(Co.section("Your number", "Only an owner sees this.", form));
      if (got.verify_token) el.append(Co.section("For Meta", "Paste these two on Meta's app page under WhatsApp, Configuration, Webhook. Then subscribe to messages.",
        h("p", {}, "Callback address: ", h("span", { class: "ib-code" }, got.address)), h("p", {}, "Verify token: ", h("span", { class: "ib-code" }, got.verify_token))));
    }
    el.append(Co.section("An exported chat", "No link yet? Export a chat on the phone (Chat, More, Export chat, without media) and drop the .txt or .zip here. It shows as Imported file.", drop()));
  }
  function drop() {
    const input = h("input", { type: "file", accept: ".txt,.zip,text/plain,application/zip", "aria-label": "Choose an exported WhatsApp chat" });
    const said = h("p", { role: "status" });
    const send = (f) => Co.act(async () => {
      if (!f) return; said.textContent = "Reading " + f.name + "...";
      try {
        const res = await fetch("/crew/whatsapp/import", { method: "POST", body: f, headers: { "content-type": "application/octet-stream", "x-file-name": enc(f.name), ...NetieCompany.head() } });
        const j = await res.json().catch(() => ({}));
        if (!res.ok) { said.textContent = typeof j.detail === "string" ? j.detail : "The file could not be read. Export the chat again, then try again."; return; }
        said.textContent = `${j.name}: ${Co.some(j.count, "message")} read, ${j.added} new, from ${Co.niceDay(j.first_at.slice(0, 10))} to ${Co.niceDay(j.last_at.slice(0, 10))}.${j.note ? " " + j.note : ""}`;
      } catch { said.textContent = "Netie did not answer. Check the connection, then drop the file again."; }
    });
    input.addEventListener("change", () => send(input.files[0]));
    const box = h("div", { class: "ib-drop", tabindex: "0", role: "button", "aria-label": "Drop an exported chat here, or press Enter to choose one", onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } } }, h("p", {}, "Drop the file here, or "), input, said);
    box.addEventListener("dragover", (e) => { e.preventDefault(); box.classList.add("is-over"); });
    box.addEventListener("dragleave", () => box.classList.remove("is-over"));
    box.addEventListener("drop", (e) => { e.preventDefault(); box.classList.remove("is-over"); send(e.dataTransfer.files[0]); });
    return box;
  }

  /* The menu shows Inbox only where it is switched on and this person may open it. */
  fetch("/crew/one-inbox/on", { headers: NetieCompany.head() }).then((r) => { if (r.ok) document.querySelectorAll('#rail a[data-page="inbox"]').forEach((a) => { a.hidden = false; }); }).catch(() => {});

  Co.page("inbox", { title: "Inbox", icon: "mail", async render(el, r) {
    if (r.id === "setup") await setupPage(el);
    else if (r.id.startsWith("whatsapp/")) await chatPage(el, r.id.slice(9));
    else await listPage(el, r);
  } });
})();

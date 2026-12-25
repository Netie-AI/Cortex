"use strict";
/* Your data: where it is, what leaves, who sees it, everything out, and one person out. An owner's page.
   Every text from the server goes in as a text node (Co.h). */
(() => {
  const { h, btn, api, section } = Co;
  const size = (n) => n >= 1e9 ? (n / 1e9).toFixed(1) + " GB" : n >= 1e6 ? (n / 1e6).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1e3)) + " KB";
  const facts = (pairs) => h("dl", { class: "facts" }, pairs.filter(Boolean).map(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]));
  const lines = (xs) => h("ul", { class: "data-list" }, xs.map((x) => h("li", {}, x)));
  const download = (href, text, kind) => h("a", { class: "btn" + (kind ? " " + kind : ""), href, download: "" }, text);

  function where(w) {
    return section("Where it is kept", "In files on the computer or server that runs this app.", facts([["Computer", w.server || "this one"], ["Folder", h("code", { class: "data-path" }, w.folder)], ["Size now", size(w.bytes)], ["Free on that disk", size(w.free_bytes)]]));
  }
  function leaves(d) {
    const p = d.ai.provider;
    const who = !p ? h("p", {}, "No AI provider is set up, so nothing is sent to one.")
      : h("p", {}, "The AI in use is ", h("b", {}, p.name), ` (model ${p.model}). `, p.on_this_machine ? "It runs on this computer, so what it reads does not leave it." : `What is below goes to it over the internet${p.host ? ", at " + p.host : ""}. Its own terms say what it does with that.`);
    return [section("What the AI is sent", "", who, h("div", { class: "data-sent" }, d.ai.sent.map((s) => h("p", {}, h("b", {}, s.when + ": "), s.what + "."))),
      h("p", { class: "mute small" }, d.ai.covered ? "Passwords, keys and card numbers are covered before a message is sent. Names, figures and customer details are not." : "Nothing is covered before a message is sent.")),
    section("Other places it can go", "Only the services that are set up are listed.", lines(d.services.map((s) => [h("b", {}, s.name), ": " + s.what, s.host ? ` (${s.on_this_machine ? "on this computer" : s.host})` : ""])))];
  }
  function sees(who) {
    const yes = (v) => v ? "Yes" : "No";
    return section("Who can see what", "", lines(who.roles.map((r) => [h("b", {}, r.role + ": "), r.sees])), h("p", { class: "mute small" }, who.machine),
      who.people.length > 0 && h("div", { class: "scroll", tabindex: "0", role: "region", "aria-label": "People and what they see" }, h("table", { class: "data-people" }, h("thead", {}, h("tr", {}, ["Name", "Role", "Money", "Activity log", "2-step"].map((t) => h("th", {}, t)))),
        h("tbody", {}, who.people.map((p) => h("tr", {}, [p.name, p.role, yes(p.money), yes(p.activity), yes(p.two_step)].map((t) => h("td", {}, t))))))),
      who.people.length > 0 && h("p", {}, h("a", { href: "/signin#account" }, "Change who sees money, and 2-step sign-in")));
  }
  function all(d) {
    return section("Export everything", "One zip: every record as CSV and JSON, and the original files. No passwords or keys. Other people's own chats with Netie stay out.",
      h("details", { class: "data-more" }, h("summary", {}, "What is not in it"), lines(d.left_out)));
  }
  function person(d) {
    const others = d.people.filter((p) => p.id !== d.me);
    const out = h("div", { class: "data-preview", "aria-live": "polite" });
    const pick = h("select", { id: "dataPerson", class: "input", onchange: () => Co.act(show) }, h("option", { value: "" }, "Choose a person"), d.people.map((p) => h("option", { value: p.id }, `${p.name}${p.removed ? " (removed)" : ""}`)));
    async function show() {
      out.replaceChildren(); const id = pick.value; if (!id) return;
      const got = await api(`/data/people/${encodeURIComponent(id)}`); if (pick.value !== id) return;
      const what = (x) => x.what + (x.count ? `: ${x.count}` : "") + (x.messages ? ` (${x.messages} messages)` : "");
      out.append(h("p", {}, download(`/crew/data/people/${encodeURIComponent(id)}/export`, `Download ${got.name}'s data`)), id !== d.me && h("p", { class: "mute small" }, "Their own chats with Netie are not in your copy of it."),
        h("h3", {}, "If you delete this person"), h("h4", {}, "Goes"), lines(got.goes.map(what)), h("h4", {}, "Stays"), lines(got.stays.map((x) => [what(x), h("small", {}, " Because " + x.why + ".")])), got.notes.map((n) => h("p", { class: "mute small" }, n)));
      if (!others.some((p) => p.id === id)) { out.append(h("p", { class: "mute" }, "You cannot delete yourself. Another owner can do it.")); return; }
      const err = h("p", { class: "err", role: "alert" }), typed = h("input", { id: "dataName", class: "input", autocomplete: "off", oninput: () => { go.disabled = typed.value.trim() !== got.name.trim(); } });
      const go = h("button", { type: "submit", class: "btn btn--bad", disabled: true }, "Delete this person");
      out.append(h("form", { class: "data-delete", onsubmit: async (e) => { e.preventDefault(); go.disabled = true; err.textContent = ""; try { await api(`/data/people/${encodeURIComponent(id)}/delete`, { json: { name: typed.value } }); Co.said(`${got.name} was deleted`); await Co.refresh(); } catch (x) { err.textContent = x.message; go.disabled = false; } } },
        h("p", {}, h("b", {}, "This cannot be undone here.")), h("label", { for: "dataName" }, `Type ${got.name} to confirm`), typed, err, go));
    }
    if (!d.people.length) return section("One person", "", h("p", { class: "mute" }, "Sign-in is off, so this copy keeps no list of people."));
    return section("One person", "Export what is kept on one person, or delete them.", h("label", { for: "dataPerson", class: "data-label" }, "Person"), pick, out);
  }

  Co.page("data", { title: "Your data", icon: "list", async render(el) {
    let d;
    try { d = await api("/data"); } catch (x) { Co.add(el, [Co.head("Your data", ""), Co.empty("Not open here", x.message)]); return; }
    Co.add(el, [Co.head("Your data", "Where it is, what leaves, and how to take it out", download("/crew/data/export", "Download everything", "btn--main"))]);   /* taking it all out is the one thing to press, so it stands on the title line */
    el.append(h("div", { class: "data-page" }, where(d.where), leaves(d), sees(d.who), all(d), person(d),
      section("How long things are kept", "These clean-ups are built in. There is nothing to set.", facts(d.kept.map((k) => [k.what, k.how_long]))),
      section("What does not exist yet", "", lines(d.not_there))));
  } });
})();

"use strict";
/* The vault: keys and sign-ins that helpers use without seeing them. They live in OpenVault, on the computer
   Netie runs on. A secret goes from a box on this page to the server and never comes back: no answer holds one,
   and the box is emptied the moment it is sent. */
(() => {
  const { h, btn, api, section } = Co;
  const GOOD = { ok: ["Works", "vault-ok"], failed: ["Not accepted", "vault-bad"], auth_fail: ["Not accepted", "vault-bad"], off: ["Off", "vault-off"], "": ["Not tested", "vault-off"], unknown: ["Not tested", "vault-off"] };
  const WHAT = { used: "used it", refused: "was refused", added: "Added", replaced: "Replaced", tested: "Tested, it works", "test failed": "Tested, it did not work", "not tested": "Could not be tested", allowed: "may use it now", stopped: "may not use it any more", "taken away": "Taken away" };
  const DAYS = [["0", "Until I stop it"], ["1", "Today and tomorrow"], ["30", "30 days"], ["90", "90 days"], ["365", "1 year"]];
  const ago = (t) => { if (!t) return ""; const s = Math.max(0, Date.now() / 1000 - t); return s < 60 ? "just now" : s < 3600 ? `${Math.floor(s / 60)} min ago` : s < 86400 ? `${Math.floor(s / 3600)} h ago` : Co.niceDay(Co.iso(new Date(t * 1000))); };
  const handed = (x) => x.kind === "key" || x.kind === "signin";
  let page = null, open = "", said = "";
  Look.ICONS.vault = "M5 10.5h14v9H5zM8 10.5V8a4 4 0 0 1 8 0v2.5M12 14v2";

  /* ---- a box with fields; what was typed is gone when it is sent or shut ---- */
  let n = 0;
  function secretField(f, { need = true } = {}) {
    const id = "v" + ++n, input = h("input", { id, name: f.id, type: f.secret ? "password" : "text", required: need && !f.optional, autocomplete: "off", spellcheck: "false", autocapitalize: "none", "data-1p-ignore": "", "data-lpignore": "true", placeholder: f.secret ? "Paste it here" : f.hint });
    return h("div", { class: "field" }, h("label", { for: id }, f.label, f.optional && " (if you have it)"), f.secret && f.hint && h("small", { class: "mute" }, f.hint), input);
  }
  function choose(label, name, pairs) { const id = "v" + ++n; return h("div", { class: "field" }, h("label", { for: id }, label), h("select", { id, name }, pairs.map(([v, t]) => h("option", { value: v }, t)))); }
  function box(title, kids, ok, send) {
    const el = document.getElementById("coBox"), err = h("p", { class: "err", role: "alert" }), go = h("button", { type: "submit", class: "btn btn--main" }, ok);
    const empty = () => { for (const i of el.querySelectorAll("input")) if (i.type === "password") i.value = ""; };
    const form = h("form", { onsubmit: async (e) => {
      e.preventDefault(); const values = Object.fromEntries(new FormData(form)); err.replaceChildren(); go.disabled = true; go.textContent = "Testing";
      try { await send(values, false); el.close(); await Co.refresh(); }
      catch (x) { err.append(x.message); if (/did not answer|stopped answering|slow down|problem just now/.test(x.message)) err.append(" ", h("button", { type: "button", class: "plain", onclick: async () => { try { await send(values, true); el.close(); await Co.refresh(); } catch (y) { err.replaceChildren(y.message); } } }, "Save it without a test")); }
      finally { go.disabled = false; go.textContent = ok; }
    } }, h("h2", {}, title), kids, err, h("div", { class: "box__do" }, btn("Cancel", () => el.close()), go));
    el.addEventListener("close", () => { empty(); el.replaceChildren(); }, { once: true });
    el.replaceChildren(form); if (!el.open) el.showModal(); (form.querySelector("input,select") || go).focus();
  }

  /* ---- add ---- */
  function add() {
    const el = document.getElementById("coBox"), groups = [["Mail, shops and sites", ["signin", "key"]], ["AI", ["ai"]]], list = h("div", { class: "vault-pick" });
    const find = h("input", { class: "input", type: "search", placeholder: "Find a service", "aria-label": "Find a service", oninput: () => draw() });
    function draw() {
      const want = find.value.trim().toLowerCase();
      list.replaceChildren(...groups.flatMap(([title, kinds]) => { const xs = page.services.filter((s) => kinds.includes(s.kind) && s.name.toLowerCase().includes(want)); return xs.length ? [h("h3", {}, title), h("div", { class: "vault-pick__g" }, xs.map((s) => h("button", { type: "button", class: "btn", onclick: () => details(s) }, s.name)))] : []; }));
      if (!list.firstChild) list.append(h("p", { class: "mute" }, "Not on the list. Clear the search and choose Something else."));
    }
    draw(); el.replaceChildren(h("form", { method: "dialog" }, h("h2", {}, "What do you want to add?"), find, list, h("div", { class: "box__do" }, h("button", { type: "submit", class: "btn", formnovalidate: true }, "Cancel")))); el.showModal(); find.focus();
  }
  function details(s) {
    const own = s.id === "mail" ? "mail" : ["hubspot", "stripe", "shopify", "airtable", "github"].includes(s.id) ? "connections" : "";
    const ticks = s.kind !== "ai" && h("fieldset", { class: "ticks vault-who" }, h("legend", {}, "Who may use it"), page.helpers.map((p) => h("label", {}, h("input", { type: "checkbox", name: "who", value: p.id, checked: p.id === own }), h("span", {}, p.name))));
    box(s.name, [s.steps.length > 0 && h("ol", { class: "vault-steps" }, s.steps.map((t) => h("li", {}, t))), s.link && h("p", {}, h("a", { href: s.link, target: "_blank", rel: "noreferrer noopener" }, `Open ${s.name}`)),
      s.fields.map((f) => secretField(f)), h("div", { class: "field" }, h("label", { for: "vName" }, "Name in your list"), h("input", { id: "vName", name: "label", value: s.name, maxlength: "80", autocomplete: "off" })), ticks,
      s.kind === "ai" && h("p", { class: "mute small" }, "The vault pays with this key when a helper asks an AI. Nobody is handed the key.", s.id === "anthropic" && " Claude is used only where the vault's own routing names it.")],
    s.tested ? "Test and save" : "Save", async (v, untested) => {
      const fields = Object.fromEntries(s.fields.map((f) => [f.id, v[f.id]]).filter(([, x]) => x)), who = ticks ? [...ticks.querySelectorAll("input:checked")].map((i) => i.value) : [];
      const made = (await api("/vault/add", { json: { service: s.id, label: v.label || s.name, fields, helpers: who, untested } })).item;
      open = made.id; Co.said(made.tested === "ok" ? `${made.label} is saved, and it works` : `${made.label} is saved. It is not tested`);
    });
  }

  /* ---- one saved thing ---- */
  function replace(x) { const s = page.services.find((y) => y.id === x.service); box(`Replace ${x.label}`, [h("p", { class: "mute" }, "The new one is tested first. If it does not work, the old one stays. Who may use it stays the same."), s.fields.filter((f) => f.secret).map((f) => secretField(f))], "Test and replace", async (v, untested) => { await api(`/vault/${x.id}/replace`, { json: { fields: v, untested } }); Co.said(`${x.label} is replaced`); }); }
  function allow(x) {
    const free = page.helpers.filter((p) => !x.helpers.some((g) => g.helper === p.id && !g.over));
    if (!free.length) { Co.said("Everybody here may use it already"); return; }
    box(`Who else may use ${x.label}?`, [choose("Helper", "helper", free.map((p) => [p.id, p.name])), choose("For how long", "days", [...DAYS.slice(2), DAYS[1], DAYS[0]]), h("p", { class: "mute small" }, `Only for ${x.service_name}. The helper does not see it, and each use is written down.`)], "Allow", async (v) => { await api(`/vault/${x.id}/allow`, { json: { helper: v.helper, until: v.days === "0" ? null : Co.plusDays(Number(v.days)) } }); Co.said("Allowed"); });
  }
  function takeAway(x) {
    const el = document.getElementById("coBox"), err = h("p", { class: "err", role: "alert" });
    el.replaceChildren(h("form", { onsubmit: async (e) => { e.preventDefault(); try { await api("/vault/" + x.id, { method: "DELETE" }); el.close(); Co.said(`${x.label} is taken away`); await Co.refresh(); } catch (y) { err.textContent = y.message; } } }, h("h2", {}, `Take away ${x.label}?`), h("p", {}, "It is deleted from the vault and nobody can use it from now on. This cannot be undone. The list of who used it stays."), err, h("div", { class: "box__do" }, btn("Keep it", () => el.close()), h("button", { type: "submit", class: "btn btn--bad" }, "Take away")))); el.showModal();
  }
  async function test(x, e) { const b = e.target; b.disabled = true; b.textContent = "Testing"; await Co.act(async () => { const got = await api(`/vault/${x.id}/test`, { json: {} }); said = got.ok ? "" : got.said || "It did not work."; if (got.ok) Co.said(`${x.label} works`); await Co.refresh(); }); b.disabled = false; b.textContent = "Test"; }

  function row(x) {
    const [word, cls] = GOOD[x.tested] || ["No answer", "vault-warn"], live = x.helpers.filter((g) => !g.over), known = page.services.find((s) => s.id === x.service);
    const who = x.kind === "ai" ? "Every helper" : !handed(x) ? "Only you" : live.length ? live.slice(0, 2).map((g) => g.name).join(", ") + (live.length > 2 ? ` and ${live.length - 2} more` : "") : "Nobody yet";
    const used = x.last_used ? `Used ${x.last_used.name ? "by " + x.last_used.name + " " : ""}${ago(x.last_used.at)}` : "Not used yet";
    const about = [x.service_name !== x.label && x.service_name, x.account].filter(Boolean).join(", ") || x.service_name;
    const el = h("details", { class: "vault-row", open: open === x.id, ontoggle: (e) => { if (e.target.open) { if (open !== x.id) said = ""; open = x.id; } else if (open === x.id) open = ""; } },
      h("summary", {}, h("span", { class: "vault-row__n" }, h("b", {}, x.label), h("span", { class: "mute" }, about, x.last4 && h("span", { class: "vault-4" }, `, ends in ${x.last4}`))), h("span", { class: "vault-row__w" }, h("span", {}, who), h("span", { class: "mute" }, used)), h("span", { class: "mark " + cls }, word)),
      h("div", { class: "vault-row__in" }, !x.yours && h("p", { class: "mute" }, "This was added in the vault itself. Change it on the vault's own page."),
        x.yours && h("div", { class: "acts" }, known?.tested && btn("Test", (e) => test(x, e), { class: "btn--small" }), known && x.can_replace !== false && btn("Replace", () => replace(x), { class: "btn--small" }), handed(x) && btn("Let a helper use it", () => allow(x), { class: "btn--small" }), btn("Take away", () => takeAway(x), { class: "btn--small btn--bad" })),
        said && open === x.id && h("p", { class: "err", role: "alert" }, said),
        x.kind === "ai" ? h("p", { class: "mute" }, "The vault pays with this key when a helper asks an AI. Nobody is handed the key.") : handed(x) && h("ul", { class: "plainlist vault-who2", role: "list", "aria-label": "Who may use it" }, x.helpers.length ? x.helpers.map((g) => h("li", {}, h("span", {}, h("b", {}, g.name), " ", h("span", { class: "mute" }, g.over ? "ended" : g.until ? "until " + Co.niceDay(g.until) : "until you stop it")), btn("Stop", () => Co.act(async () => { await api(`/vault/${x.id}/allow/${g.id}`, { method: "DELETE" }); Co.said(`${g.name} may not use ${x.label} any more`); await Co.refresh(); }), { class: "btn--small btn--quiet" }))) : h("li", { class: "mute" }, "Nobody may use it yet."))));
    return el;
  }

  /* ---- locked, and joining ---- */
  /* Why it is shut, in the words of the person at the shop, and what to do now. What only a technician can do
     is in a note to copy, so nobody has to understand it to pass it on. */
  const SHUT = {
    off: { title: "The vault is not switched on yet", say: "It keeps your keys and passwords, so that helpers can use them without seeing them. This copy of Netie was set up without it.", steps: ["Ask the person who set up Netie to switch it on.", "Come back to this page and add your first key."],
      note: "Please switch on the vault for Netie. Take CREW_OPENVAULT=0 out of its settings, start OpenVault on the same computer, then start Netie again." },
    down: { title: "The vault is not running", say: "Your keys are safe in it, but it was not started on the computer Netie runs on.", steps: ["Start the vault program on that computer.", "Press Try again."], note: "Please start OpenVault on the computer Netie runs on. Netie looks for it at CREW_OPENVAULT_URL." },
    sealed: { title: "The vault is locked", say: "It locks itself when the computer starts again. Only you can open it.", steps: ["Open the vault program on the computer Netie runs on and unlock it.", "Press Try again."] },
    far: { title: "The vault is on another computer", say: "For safety it has to run on the same computer as Netie.", steps: ["Ask the person who set up Netie to start it there."], note: "Please run OpenVault on the same computer as Netie. CREW_OPENVAULT_URL points to another one." },
    old: { title: "The vault needs an update", say: "The one that runs here is too old for this page.", steps: ["Ask the person who set up Netie to update the vault program."], note: "Please update OpenVault on the computer Netie runs on. It is too old for Netie's Vault page." },
    elsewhere: { title: "Open the vault at the other computer", say: "Nobody signs in to this Netie, so it cannot know who is asking. That is why keys and passwords can only be reached at the computer Netie runs on.", steps: ["Go to that computer, open Netie there and choose Vault.", "Or ask the person who set up Netie to turn sign-in on. Then you open the vault from here too, with your own password."],
      note: "Please turn sign-in on for Netie: set CREW_SIGNIN=1 and start it again. The first owner then signs up with the code in signin-setup-code.txt, in Netie's data folder.", still: "Everything else works from here as before." },
    owner: { title: "Only an owner opens the vault", say: "It holds the keys and passwords of the company.", steps: ["Ask an owner to add or change what you need. Helpers can use it at once."], still: " " },
  };
  function shutFor(why, text) {
    const x = SHUT[why] || { title: "The vault is locked", say: text.replace(/^The vault is locked(: |\. )/, "").replace(/^./, (c) => c.toUpperCase()), steps: [] };
    const copy = x.note && btn("Copy a note for them", async () => { try { await navigator.clipboard.writeText(x.note); Co.said("Copied. Send it to whoever set up Netie."); } catch { words.hidden = false; getSelection().selectAllChildren(words); } }), words = h("p", { class: "vault-note", hidden: true }, x.note);
    return h("div", { class: "vault-shut" }, Look.icon("vault"), h("h2", {}, x.title), h("p", {}, x.say), x.steps.length > 0 && h("ol", { class: "vault-do" }, x.steps.map((t) => h("li", {}, t))),
      h("div", { class: "acts" }, why !== "owner" && why !== "elsewhere" && btn("Try again", () => Co.refresh(), { class: "btn--main" }), copy), words, h("p", { class: "mute small" }, x.still || "Nothing is lost. What needs a saved key waits, and everything else works as before."));
  }
  let waiting = 0;
  function locked(s) {
    if (s.why !== "not_joined") return shutFor(s.why, s.text);
    const where = h("div", {}), start = btn("Join the vault", () => Co.act(async () => {
      const got = await api("/vault/join", { json: {} }); start.hidden = true;
      where.replaceChildren(h("p", {}, "1. Open the page below. It is on the computer Netie runs on."), h("p", {}, h("a", { class: "btn btn--main", href: got.open, target: "_blank", rel: "noreferrer noopener" }, "Open the vault")), h("p", {}, "2. Type this code there and press Approve."), h("p", { class: "vault-code", "aria-label": "Code " + [...got.code].join(" ") }, got.code), h("p", { class: "mute", role: "status" }, "Waiting for your yes. This page goes on by itself."));
      clearInterval(waiting); waiting = setInterval(async () => {
        if (!where.isConnected) { clearInterval(waiting); return; }
        try { const now = await api("/vault/join/check", { json: {} }); if (now.status === "pending") return; clearInterval(waiting); if (now.joined) { Co.said("Joined. The vault is open"); await Co.refresh(); } else { start.hidden = false; where.replaceChildren(h("p", { class: "err" }, "That request was refused or is too old. Ask again.")); } } catch { /* the next look says more */ }
      }, 2500);
    }), { class: "btn--main" });
    return h("div", { class: "vault-shut" }, Look.icon("vault"), h("h2", {}, "Join the vault once"), h("p", {}, "Your keys and sign-ins are kept by the vault on this computer. Say yes there one time, and Netie can use what you allow."), start, where);
  }

  Co.page("vault", { title: "Vault", async render(el) {
    const top = (add) => Co.head("Vault", "Keys and sign-ins, saved once. Helpers use them without seeing them.", add);
    try { page = await api("/vault"); } catch (e) { if (e.status !== 403) throw e; Co.add(el, [top()]); el.append(shutFor(e.why, e.message)); return; }
    const ready = page.state.ready, old = page.old_keys.length;
    Co.add(el, [top(ready && page.items.length > 0 && btn("Add", add, { class: "btn--main" }))]);   /* empty, the one way in is "Add the first one" */
    if (!ready) { el.append(locked(page.state)); return; }
    if (old) el.append(h("div", { class: "note note--ask vault-old" }, h("p", {}, h("b", {}, `${Co.some(old, "key")} from before ${old === 1 ? "is" : "are"} still in a file of this app. `), "Move them, so that only the vault holds them."), btn("Move to the vault", () => Co.act(async () => { const got = await api("/vault/old-keys/move", { json: {} }), left = Object.values(got.refused); Co.said(left.length ? `Moved ${got.moved.length}. ${left[0]}` : `Moved ${Co.some(got.moved.length, "key")}`); await Co.refresh(); }), { class: "btn--small" })));
    const log = page.uses.length ? h("ul", { class: "plainlist vault-log", role: "list" }, page.uses.slice(0, 14).map((u) => h("li", {}, h("span", {}, h("b", {}, u.label), h("span", { class: u.result === "refused" ? "vault-no" : "mute" }, `${u.name ? u.name + " " : ""}${WHAT[u.result] || u.result}${u.why && u.result === "used" ? ", " + u.why : ""}`)), h("time", { class: "mute" }, ago(u.at))))) : h("p", { class: "mute" }, "Nothing yet.");
    el.append(page.items.length ? h("div", { class: "one" }, h("div", { class: "vault-list" }, page.items.map(row)), h("div", { class: "one__facts" }, section("Who used what", "", log)))
      : h("div", { class: "vault-shut" }, Look.icon("vault"), h("h2", {}, "Nothing saved yet"), h("p", {}, "Add your mailbox, a shop or an AI key. You paste it once, it is tested, and after that only its last 4 show."), btn("Add the first one", add, { class: "btn--main" })));
  } });

  /* A secret that was pasted into a chat or a doc was covered by the server. Say so where it was typed. */
  const plain = window.fetch.bind(window);
  window.fetch = async (...a) => { const res = await plain(...a), what = res.headers.get("x-crew-covered"); if (what) tellCovered(what.split(", ")); return res; };
  function tellCovered(all) {
    const inFile = all.filter((w) => w.endsWith(" in a file")).map((w) => w.slice(0, -10)), typed = all.filter((w) => !w.endsWith(" in a file")), words = (l) => `a ${l.join(" and a ")}`;
    const say = [typed.length && `I covered ${words(typed)} in what you wrote. It was not saved or sent to a model.`, inFile.length && `There is ${words(inFile)} in this file. The file stays as it is, and helpers read it with that covered.`, "If it was real, change it and put the new one in the Vault."];
    Look.toast(say.filter(Boolean).join(" "), { text: "Open the Vault", run: () => Co.go("vault") });
  }
})();

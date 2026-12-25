"use strict";
/* The secure box: a card in Crew chat for a sign-in, a key or a code a helper has asked for.
   What a person types here goes straight to the server and nowhere else: it is read from the
   fields once, sent in the one request below, and the fields are emptied at once. Nothing here
   keeps a value in a variable, in storage, in the address bar or in the console. This file never
   posts to the chat message route; the only place it writes to is the box's own answer route.

   Co.secureBox.strip(space)  a self-reading element for one chat: the open requests for that
                              chat's person, drawn as cards, hidden when there are none. It reads
                              GET /crew/secure-box/requests?space=<space> on its own, the same way
                              Co.computers.strip(space) reads the live picture for a chat.

   Wiring note: every chat's own strip is built once, in co-bots.js's `trailOf()`, from a fixed
   list (`Co.computers.strip`, `Co.flows.inChat`, `Co.trail`). That file is not a path this lane
   owns, so `Co.secureBox.strip` could not be added to that list from here. The function below is
   ready and self-contained; wiring it in needs one line in `co-bots.js` (`trailOf`), added by
   whichever lane owns that file.

   "Forget this sign-in" (section 5 of the contract) belongs on the computer view, drawn by
   co-computers.js, which this lane also does not own. It is added here instead, mounted onto
   `.cp-under`, a wrapper the computer page builds once and never rewrites, so the button survives
   that page's own redraws without this file touching co-computers.js. */
(() => {
  const { h, btn, api } = Co;
  const enc = encodeURIComponent;

  const ACTION_LABEL = { save_and_fill: "Save and fill", use_once: "Use once", take_over: "Take over the screen", cancel: "Cancel" };
  const API_KEY_LABEL = { save_and_fill: "Save", take_over: "Take over the screen", cancel: "Cancel" };
  const VAULT_SAY = { locked: "The vault is locked. Unlock it on the Vault page.", down: "The vault is not answering." };
  const RESULT_SAY = { saved: "Saved", filled: "Filled in", taken_over: "You have the screen now", cancelled: "Cancelled" };

  /* ---- one card ---- */
  let n = 0;
  function field(f) {
    const id = "sb" + ++n;
    const input = h("input", { id, name: f.name, type: f.masked ? "password" : "text", required: true, autocomplete: "off", spellcheck: "false", autocapitalize: "none", "data-1p-ignore": "", "data-lpignore": "true" });
    return h("div", { class: "field" }, h("label", { for: id }, f.label), input);
  }

  function card(req, after) {
    const vaultState = req.vault?.state || "ok", vaultBad = vaultState !== "ok";
    const say = h("p", { class: "sb-say", role: "status" }), err = h("p", { class: "sb-err", role: "alert" });
    const form = h("form", {}, req.fields.map(field));
    const labels = req.kind === "api_key" ? API_KEY_LABEL : ACTION_LABEL;
    const empty = () => { for (const i of form.querySelectorAll("input")) i.value = ""; };
    const busy = (on) => { for (const b of acts.querySelectorAll("button")) b.disabled = on; };
    const send = async (action) => {
      const fields = action === "save_and_fill" || action === "use_once" ? Object.fromEntries(new FormData(form)) : undefined;
      empty(); err.textContent = ""; busy(true);
      try {
        const r = await api(`/secure-box/requests/${enc(req.request_id)}/answer`, { json: { action, fields } });
        say.textContent = RESULT_SAY[r.state] || r.state;
        root.remove();
        after?.();
      } catch (e) { err.textContent = e.message; busy(false); }
    };
    const acts = h("div", { class: "acts" });
    for (const name of req.buttons) {
      const disabled = vaultBad && (name === "save_and_fill" || name === "use_once");
      acts.append(h("button", { type: "button", class: "btn" + (name === "save_and_fill" ? " btn--main" : name === "cancel" ? " btn--quiet" : ""), disabled, onclick: () => send(name) }, labels[name] || name));
    }
    const root = h("section", { class: "sb-card", "aria-label": `${req.helper} asks for ${req.kind === "login" ? "a sign-in" : req.kind}`, onkeydown: (e) => { if (e.key === "Escape") { e.preventDefault(); send("cancel"); } } },
      h("h2", {}, req.helper, " asks for a ", req.kind === "login" ? "sign-in" : req.kind),
      h("p", { class: "sb-site" }, h("a", { href: req.site_url, target: "_blank", rel: "noreferrer noopener" }, req.site)),
      h("p", { class: "sb-reason" }, req.reason),
      vaultBad && h("p", { class: "sb-vault", role: "status" }, VAULT_SAY[vaultState] || VAULT_SAY.down),
      form, acts, say, err);
    return root;
  }

  /* ---- a chat's own strip: open requests for this chat, read for themselves ---- */
  function strip(space) {
    const root = h("section", { class: "sb-strip", hidden: true, "aria-label": "What a helper asks for" });
    let seen = "", timer = 0, lost = 0;
    const draw = (got) => {
      const open = got.requests || [], key = JSON.stringify(open.map((r) => [r.request_id, r.vault?.state]));
      if (key === seen) return; seen = key;
      root.hidden = !open.length;
      root.replaceChildren(...open.map((r) => card(r, look)));
    };
    const look = async () => {
      clearTimeout(timer);
      if (!root.isConnected) { if (++lost > 40) return; timer = setTimeout(look, 500); return; }
      lost = 0;
      if (!document.hidden) {
        try { draw(await api(`/secure-box/requests?space=${enc(space)}`)); }
        catch (e) { if (e.status === 403 || e.status === 404) { root.hidden = true; root.replaceChildren(); } }
      }
      timer = setTimeout(look, root.hidden ? 4000 : 2500);
    };
    timer = setTimeout(look, 0);
    return root;
  }

  /* ---- "Forget this sign-in", on the computer view, mounted without editing that file ---- */
  function boxFromHash() { const m = /^#\/computers\/([^/?]+)/.exec(location.hash); return m ? decodeURIComponent(m[1]) : ""; }
  function siteFromBar() { const url = document.querySelector(".cp-url"); if (!(url && url.value)) return ""; try { return new URL(url.value).hostname.toLowerCase(); } catch { return ""; } }
  function forgetRow() {
    const said = h("p", { class: "sb-forget__said", role: "status" });
    const go = btn("Forget this sign-in", async () => {
      const box = boxFromHash(), site = siteFromBar();
      if (!box || !site) { said.textContent = "Open a page on this computer first."; return; }
      go.disabled = true; said.textContent = "";
      try { await api("/secure-box/forget", { json: { box, site } }); said.textContent = `Forgot the sign-in for ${site}`; }
      catch (e) { said.textContent = e.message; }
      finally { go.disabled = false; }
    }, { class: "btn btn--small" });
    return h("div", { class: "sb-forget" }, go, said);
  }
  function mountForget() {
    const done = new WeakSet();
    const scan = () => { for (const host of document.querySelectorAll(".cp-under")) { if (!done.has(host)) { done.add(host); host.append(forgetRow()); } } };
    scan();
    new MutationObserver(scan).observe(document.documentElement, { childList: true, subtree: true });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mountForget, { once: true }); else mountForget();

  Co.secureBox = { strip, card };
})();

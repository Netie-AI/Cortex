"use strict";
/* The door: first owner, sign in, use a link, and your account. Text from the server only goes in as a
   text node. A password, a key or a link is never kept by this page and never put in an address it asks for. */
(() => {
  const $ = (id) => document.getElementById(id), leaf = $("leaf");
  const ROLE = { owner: "Owner", member: "Member", viewer: "Viewer" };
  const CAN = { owner: "Can do everything, and looks after people and the AI key", member: "Works with helpers and records", viewer: "Can read, cannot change anything" };

  function h(tag, props, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k.startsWith("on")) el.addEventListener(k.slice(2), v); else if (k === "class") el.className = v;
      else if (k === "value" || k === "disabled" || k === "selected") el[k] = v; else el.setAttribute(k, v === true ? "" : String(v));
    }
    for (const kid of kids.flat(Infinity)) if (kid !== undefined && kid !== null && kid !== false && kid !== "") el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
    return el;
  }
  const btn = (text, onclick, cls = "") => h("button", { type: "button", class: "btn " + cls, onclick }, text);
  async function api(path, method = "GET", json) {
    let res; try { res = await fetch("/crew/signin" + path, method === "GET" ? {} : { method, headers: { "content-type": "application/json" }, body: JSON.stringify(json || {}) }); }
    catch { throw new Error("Netie Crew did not answer. Check that it is running, then try again."); }
    const body = await res.json().catch(() => ({}));
    if (!res.ok) { const e = new Error(typeof body.detail === "string" ? body.detail : "That did not work (code " + res.status + "). Try again."); e.status = res.status; e.need = res.headers.get("x-crew-need"); throw e; }
    return body;
  }
  let timer; const said = (text) => { $("toast").textContent = text; $("toast").hidden = false; clearTimeout(timer); timer = setTimeout(() => { $("toast").hidden = true; }, 5000); };
  const nice = (iso) => iso ? new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "long" }) : "";
  const since = (iso) => { if (!iso) return "Not signed in now"; const m = Math.round((Date.now() - new Date(iso)) / 6e4); return m < 10 ? "Here now" : "Last here " + (m < 1440 ? new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" }) : nice(iso)); };

  /* One field. The label holds the hint, so a screen reader says both. */
  const field = (name, label, more = {}) => { const { hint, cls, ...props } = more; return h("label", { class: "field " + (cls || "") }, label, hint && h("small", {}, hint), h("input", { name, required: true, maxlength: 200, ...props })); };
  const secret = (name, label, fresh) => field(name, label, { type: "password", autocomplete: fresh ? "new-password" : "current-password", minlength: fresh ? 12 : null, hint: fresh && "At least 12 characters. A few words in a row work well." });
  /* Secrets leave the boxes when they are sent, whether or not it works. */
  function form(kids, ok, submit, cls) {
    const err = h("p", { class: "err", role: "alert" }), go = h("button", { type: "submit", class: "btn btn--main" }, ok);
    return h("form", { class: cls, onsubmit: async (e) => {
      e.preventDefault(); const el = e.currentTarget, values = Object.fromEntries(new FormData(el)); err.textContent = ""; go.disabled = true; go.textContent = "One moment";
      try { await submit(values); } catch (x) { err.textContent = x.message; const p = el.querySelector("[type=password]"); if (p) p.focus(); }
      finally { el.querySelectorAll("[type=password]").forEach((i) => { i.value = ""; }); go.disabled = false; go.textContent = ok; }
    } }, kids, err, go);
  }
  const into = () => {
    if (/^#(account|two-step)$/.test(location.hash)) return open();
    const to = new URLSearchParams(location.search).get("to") || ""; if (/^\/apps\/[a-z0-9-]+\/$/.test(to)) return location.replace(to);
    location.replace((to === "owner" ? "/desk" : to === "desk" ? "/" : "/app") + (location.hash.startsWith("#/") ? location.hash : "")); };

  function door(title, lead, ...kids) {
    const now = new Date(); document.body.classList.add("door--one"); document.title = `${title} - Netie Crew`;
    const plain = !window.isSecureContext && h("p", { class: "note note--ask" }, "This connection is not encrypted, so somebody on the same network could read what you type. Ask for the https address.");
    leaf.replaceChildren(h("div", { class: "leaf__top" }, h("div", { class: "leaf__m" }, h("b", {}, "Netie Crew"), now.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" })), h("div", { class: "leaf__b" }, h("h1", {}, title), lead && h("p", { class: "lead" }, lead), plain, kids)));
    [...leaf.querySelectorAll("input")].find((x) => !x.value && !x.hidden)?.focus();
  }
  const about = () => [field("name", "Your name", { autocomplete: "name", maxlength: 60, hint: "Written beside what you do." }), field("email", "Email", { type: "email", autocomplete: "username", hint: "You sign in with it. Nothing is sent to it." })];
  const setup = (code) => door("Set up this Crew", "You become its owner. After this, nobody gets in without signing in.", form([field("code", "Setup code", { autocomplete: "off", spellcheck: "false", autocapitalize: "off", cls: "code", value: code, hint: code ? "It came with your link." : "It is in the window where Netie Crew runs, and in signin-setup-code.txt in its data folder." }), about(), secret("password", "Password", true)], "Become the owner", async (v) => { await api("/setup", "POST", v); location.hash = "account"; await open(); }));
  /* The password was right. The code goes with it in one request, so there is never a half-made session. */
  const secondStep = (v) => door("One more step", "Write the 6-digit code from your authenticator app.", form([field("code", "Code", { autocomplete: "one-time-code", autocapitalize: "off", spellcheck: "false", cls: "code", maxlength: 40, hint: "No phone? Write one of your recovery codes here. Each works once." })], "Sign in", async (c) => { await api("/enter", "POST", { ...v, code: c.code }); into(); }), h("p", {}, h("a", { href: "/signin", class: "back" }, "Start again")));
  const ssoNote = { refused: "That sign-in did not work. Try again, or use email and password.", missing: "That sign-in is not set up.", host: "This is not a name Netie answers to.", code: "Now write the 6-digit code from your authenticator app, or one of your recovery codes." };
  const ssoCode = () => door("One more step", ssoNote.code, form([field("code", "Code", { autocomplete: "one-time-code", autocapitalize: "off", spellcheck: "false", cls: "code", maxlength: 40 })], "Sign in", async (c) => { await api("/sso/code", "POST", { code: c.code }); into(); }), h("p", {}, h("a", { href: "/signin", class: "back" }, "Start again")));
  function ways(me) {
    const sso = (me && me.sso) || [], guest = !!(me && me.guest_demo);
    if (!sso.length && !guest) return [];
    const goGuest = btn(me?.made_up ? "Open the demo" : "Try Guest Demo", async () => { await api("/guest-demo", "POST"); into(); }, "btn--main");
    const goSso = sso.map((p) => h("a", { class: "btn", href: "/crew/signin/sso/" + p.id }, "Continue with " + p.label));
    return h("div", { class: "ways" }, guest && goGuest, ...goSso);
  }
  /* A copy that holds only a made-up company: its door says so, and the password is for whoever keeps it. */
  const enter = (note, me) => me?.made_up && !note ? door("Tanjung Rubber Parts", "A made-up factory, with a crew of AI helpers at work in it. Look around, change things, say yes or no. No account is needed, and it starts fresh for the next visitor.", ways(me), h("details", {}, h("summary", {}, "I look after this demo"), signIn())) : door("Sign in", note || "", ways(me), signIn(), h("details", {}, h("summary", {}, "I cannot sign in"), h("p", { class: "mute" }, "Ask an owner of this Crew for a new password link. An owner who is locked out can make one on the computer where Netie Crew runs:"), h("p", {}, h("code", {}, "python -m CortexOS.crew.signin owner-link"))));
  const signIn = () => form([field("email", "Email", { type: "email", autocomplete: "username" }), secret("password", "Password")], "Sign in", async (v) => { try { await api("/enter", "POST", v); } catch (e) { if (e.need === "code") return secondStep(v); throw e; } into(); });
  async function join(token) {
    history.replaceState(null, "", "/signin");   /* so the link does not stay in the address bar */
    let link; try { link = await api("/link", "POST", { token }); } catch (e) { return door("This link does not work", e.status === 404 ? "A link works once, for a limited time. Ask for a new one." : e.message, h("p", {}, h("a", { href: "/signin", class: "back" }, "Go to sign in"))); }
    if (link.reset) return door("Choose a new password", `For ${link.name}. You are signed out everywhere else.`, form([field("email", "Email", { value: link.email, readonly: true, autocomplete: "username" }), secret("password", "New password", true)], "Save password", async (v) => { const got = await api("/join", "POST", { token, password: v.password }); if (got.sign_in) return enter("Your new password is saved. Sign in with it and your code."); into(); }));
    door("Join this Crew", `You are invited as ${link.role === "owner" ? "an" : "a"} ${link.role}. ${CAN[link.role]}.`, form([about(), secret("password", "Password", true)], "Join", async (v) => { await api("/join", "POST", { token, ...v }); into(); }));
  }

  /* ---- your account ---- */
  function sure(title, text, ok, run) {
    const box = $("ask"), err = h("p", { class: "err", role: "alert" });
    box.replaceChildren(h("h2", {}, title), h("p", {}, text), err, h("div", { class: "box__do" }, btn("Cancel", () => box.close()), btn(ok, async () => { try { await run(); box.close(); } catch (e) { err.textContent = e.message; } }, "btn--main"))); box.showModal();
  }
  const act = async (run, done) => { try { await run(); if (done) said(done); } catch (e) { said(e.message); } };
  const line = (name, ...kids) => h("section", { class: "line", "aria-label": name }, h("div", { class: "leaf__m" }, name), h("div", { class: "leaf__b" }, kids));
  const roles = (now, more) => h("select", { "aria-label": "Role", ...more }, Object.entries(ROLE).map(([k, t]) => h("option", { value: k, selected: k === now }, t)));

  function linkBox(made, reset) {
    const box = h("input", { readonly: true, "aria-label": "Link", value: `${location.origin}/signin#join=${made.token}`, onfocus: (e) => e.target.select() });
    return h("div", { class: "note note--good" }, h("p", {}, h("b", {}, reset ? `New password link for ${made.note}` : `Invitation${made.note ? " for " + made.note : ""}`)), h("div", { class: "link" }, box, btn("Copy", async () => { try { await navigator.clipboard.writeText(box.value); said("Link copied"); } catch { box.focus(); said("Press Ctrl C to copy"); } })), h("p", { class: "small" }, `Works once, until ${nice(made.expires)}. Send it only to that person. It is not shown again.`));
  }
  /* ---- 2-step sign-in, your own ---- */
  const codeList = (codes, done) => h("div", { class: "note note--good", role: "status" }, h("p", {}, h("b", {}, "Your recovery codes. They are shown only now.")), h("p", { class: "small" }, "Keep them somewhere safe, not only on your phone. Each one signs you in once if you lose the phone."), h("ul", { class: "recovery" }, codes.map((c) => h("li", {}, h("code", {}, c)))), btn("I have saved them", done, "btn--main"));
  const codeField = () => field("code", "Code from your app", { autocomplete: "one-time-code", cls: "code", maxlength: 40 });
  function twoStep(el, me) {
    const again = async () => twoStep(el, (await api("/me")).person), show = (...kids) => el.replaceChildren(...kids.filter(Boolean));
    if (!me.two_step) return show(me.must_enrol && h("p", { class: "note note--ask", role: "status" }, h("b", {}, "The owner requires 2-step sign-in. "), "Set it up now to go on."),
      h("p", {}, "Off. With it on, signing in also asks for a code from an authenticator app on your phone, such as Google Authenticator or Microsoft Authenticator."),
      form([secret("password", "Your password")], "Set up 2-step sign-in", async (v) => {
        const got = await api("/two-step/start", "POST", v), key = got.secret.replace(/(.{4})/g, "$1 ").trim();
        show(h("p", {}, "In your authenticator app choose to add an account with a setup key, and type this key. It is time based."), h("p", { class: "setupkey" }, h("code", {}, key)), h("p", {}, h("a", { href: got.address }, "Or open it in an authenticator app on this device")),
          form([codeField()], "Switch it on", async (c) => { const done = await api("/two-step/confirm", "POST", c); show(codeList(done.codes, () => act(again))); }));
      }));
    return show(h("p", {}, `On. ${me.recovery_left} of 8 recovery codes are left.`),
      h("details", {}, h("summary", {}, "New recovery codes"), h("p", { class: "small mute" }, "The old ones stop working."), form([secret("password", "Your password"), codeField()], "Make new codes", async (v) => { const done = await api("/two-step/codes", "POST", v); show(codeList(done.codes, () => act(again))); })),
      me.two_step_required ? h("p", { class: "small mute" }, "The owner requires it, so it stays on. An owner can reset it if you get a new phone.") : h("details", {}, h("summary", {}, "Switch it off"), form([secret("password", "Your password"), codeField()], "Switch it off", async (v) => { await api("/two-step/off", "POST", v); said("2-step sign-in is off"); await again(); })));
  }

  /* What a person may see beside what the role lets them do. */
  const may = (p, key, label, again) => h("label", { class: "may" }, h("input", { type: "checkbox", checked: p[key] ? "checked" : null, onchange: async (e) => { const on = e.target.checked; try { await api("/people/" + p.id, "PATCH", { [key]: on }); said(`${label} is ${on ? "on" : "off"} for ${p.name}`); } catch (x) { said(x.message); } again(); } }), label);

  async function people(el, me, made) {
    const { people: all, links, two_step_required: required } = await api("/people"), again = (m) => people(el, me, m);
    el.replaceChildren(...[made, h("p", { class: "small mute" }, "Money covers figures, debts, invoices, billing, chats, files, documents and tables. A plain number typed into a task or a note, with no RM beside it, can still be seen. Activity log covers who did what."),
      h("label", { class: "may" }, h("input", { type: "checkbox", checked: required ? "checked" : null, onchange: async (e) => { try { await api("/require-two-step", "PUT", { on: e.target.checked }); said(e.target.checked ? "Everyone has to set up 2-step sign-in" : "2-step sign-in is no longer required"); } catch (x) { said(x.message); } again(); } }), "Require 2-step sign-in from everyone"),
      h("ul", { class: "folk" }, all.map((p) => h("li", {}, h("div", {}, h("b", {}, p.name, p.id === me.id && " (you)"), h("small", {}, `${p.email}, ${since(p.seen).toLowerCase()}, 2-step ${p.two_step ? "on" : "off"}`), p.role !== "owner" && h("div", { class: "mays", role: "group", "aria-label": "What " + p.name + " may see" }, may(p, "money", "Money", again), may(p, "activity", "Activity log", again))),
      roles(p.role, { "aria-label": "Role of " + p.name, onchange: async (e) => { try { await api("/people/" + p.id, "PATCH", { role: e.target.value }); said(`${p.name} is now ${e.target.value}`); if (p.id === me.id) return open(); } catch (x) { said(x.message); } again(); } }),
      p.id !== me.id && h("div", { class: "acts" }, p.two_step && btn("Reset 2-step", () => sure(`Reset 2-step sign-in for ${p.name}?`, "Use this when they lost their phone and recovery codes. They are signed out and can sign in with the password only.", "Reset", async () => { await api(`/people/${p.id}/two-step-reset`, "POST"); said(`2-step sign-in is reset for ${p.name}`); again(); })), btn("New password link", () => act(async () => again(linkBox(await api(`/people/${p.id}/reset`, "POST"), true)))), p.sessions > 0 && btn("Sign out", () => act(async () => { await api(`/people/${p.id}/sign-out`, "POST"); again(); }, `${p.name} is signed out`)), btn("Remove", () => sure(`Remove ${p.name}?`, "They are signed out at once and cannot come back in. What they did stays in the activity list.", "Remove", async () => { await api("/people/" + p.id, "DELETE"); said(`${p.name} was removed`); again(); }), "btn--bad"))))),
      h("h3", {}, "Invite somebody"), form([h("div", { class: "halves" }, field("note", "Who is it for", { required: false, maxlength: 80, placeholder: "Mei, sales", autocomplete: "off" }), h("label", { class: "field" }, "Role", roles("member", { name: "role" }))), h("p", { class: "small mute" }, "Members work with helpers and records. Viewers only read. Owners also look after people and the AI key." + (all.length < 2 ? " Whoever joins can read what you and Netie wrote in Chat until now." : ""))], "Make an invitation link", async (v) => again(linkBox(await api("/links", "POST", v))), "wide"),
      links.length > 0 && [h("h3", {}, "Links not used yet"), h("ul", { class: "folk" }, links.map((l) => h("li", {}, h("div", {}, h("b", {}, l.reset ? `New password for ${l.note}` : l.note || "Invitation"), h("small", {}, `${l.reset ? "" : ROLE[l.role] + ", "}works until ${nice(l.expires)}`)), btn("Cancel link", () => act(async () => { await api("/links/" + l.id, "DELETE"); again(); }, "That link does not work any more")))))]].flat().filter(Boolean));
  }
  async function brain(el) {
    const a = await api("/ai"), go = h("a", { class: "btn", href: "/app#/vault" }, a.keys.length ? "Change it in the Vault" : "Add a key in the Vault");
    el.replaceChildren(...[!a.ready ? h("p", { class: "note note--ask" }, a.text) : a.keys.length ? h("ul", { class: "folk" }, a.keys.map((k) => h("li", {}, h("div", {}, h("b", {}, k.label), h("small", {}, `${k.service_name}${k.last4 ? ", ends in " + k.last4 : ""}`))))) : h("p", { class: "note note--ask" }, h("b", {}, "No AI key is in the vault. "), "Helpers cannot answer until you add one."),
      h("p", { class: "small mute" }, "The key stays in the vault on this computer, which uses it for each question. Helpers never see it."), go].filter(Boolean));
  }
  async function account(me) {
    document.body.classList.remove("door--one"); document.title = "Your account - Netie Crew";
    const folk = h("div", {}, h("p", { class: "mute" }, "Reading")), ai = h("div", {}, h("p", { class: "mute" }, "Reading")), mine = h("div", {}), owner = me.role === "owner" && !me.must_enrol;
    twoStep(mine, me);
    leaf.replaceChildren(h("div", { class: "leaf__top" }, h("div", { class: "leaf__m" }, h("b", {}, "Netie Crew")), h("div", { class: "leaf__b" }, h("a", { class: "back", href: "/app" }, "Back to Crew"), h("h1", {}, me.name), h("p", { class: "lead" }, `${ROLE[me.role]}. ${CAN[me.role]}.`), h("div", { class: "acts" }, btn("Sign out", () => act(async () => { await api("/out", "POST"); location.replace("/signin"); })), btn("Sign out everywhere", () => sure("Sign out everywhere?", "Every browser and phone where you are signed in has to sign in again, this one too.", "Sign out everywhere", async () => { await api("/out-everywhere", "POST"); location.replace("/signin"); }))),
      h("details", {}, h("summary", {}, "Change password"), form([h("input", { type: "email", value: me.email, autocomplete: "username", hidden: true }), secret("old", "Password now"), secret("new", "New password", true)], "Change password", async (v) => { await api("/password", "POST", v); said("Password changed. Your other browsers are signed out."); })))),
      line("2-step sign-in", mine), ...(owner ? [line("People", folk), line("AI for helpers", ai), line("Your data", h("p", {}, "Where it is kept, who sees it, export and delete."), h("a", { class: "btn", href: "/app#/data" }, "Open Your data"))] : []));
    if (owner) await Promise.all([people(folk, me), brain(ai)].map((p) => p.catch((e) => said(e.message))));
  }

  async function open() {
    const token = /^#join=([\w-]+)$/.exec(location.hash)?.[1]; if (token) return join(token);
    let me; try { me = await api("/me"); } catch (e) { return door("Netie Crew is not answering", e.message, btn("Try again", open)); }
    if (me.person) return /^#(account|two-step)$/.test(location.hash) || me.person.must_enrol ? account(me.person) : into();
    const code = /^#setup=([\w-]+)$/.exec(location.hash)?.[1]; if (code) history.replaceState(null, "", "/signin");   /* who puts Crew in place for somebody hands them a link and not a code to copy */
    const sso = new URLSearchParams(location.search).get("sso") || "";
    const note = ssoNote[sso] || "";
    if (sso === "code") { history.replaceState(null, "", "/signin"); return ssoCode(); }
    if (sso) history.replaceState(null, "", "/signin");
    return me.needs_setup ? setup(code) : enter(note, me);
  }
  window.addEventListener("hashchange", () => { if (/^#(join=|setup=|account|two-step)/.test(location.hash)) open(); });
  open();
})();

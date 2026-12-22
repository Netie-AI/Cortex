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
    if (!res.ok) { const e = new Error(typeof body.detail === "string" ? body.detail : "That did not work (code " + res.status + "). Try again."); e.status = res.status; throw e; }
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
  const into = () => { const desk = new URLSearchParams(location.search).get("to") === "desk"; location.replace((desk ? "/" : "/app") + (location.hash.startsWith("#/") ? location.hash : "")); };

  function door(title, lead, ...kids) {
    const now = new Date(); document.body.classList.add("door--one"); document.title = title;
    const plain = !window.isSecureContext && h("p", { class: "note note--ask" }, "This connection is not encrypted, so somebody on the same network could read what you type. Ask for the https address.");
    leaf.replaceChildren(h("div", { class: "leaf__top" }, h("div", { class: "leaf__m" }, h("b", {}, "Netie Crew"), now.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" })), h("div", { class: "leaf__b" }, h("h1", {}, title), lead && h("p", { class: "lead" }, lead), plain, kids)));
    leaf.querySelector("input:not([value])")?.focus();
  }
  const about = () => [field("name", "Your name", { autocomplete: "name", maxlength: 60, hint: "Written beside what you do." }), field("email", "Email", { type: "email", autocomplete: "username", hint: "You sign in with it. Nothing is sent to it." })];
  const setup = () => door("Set up this Crew", "You become its owner. After this, nobody gets in without signing in.", form([field("code", "Setup code", { autocomplete: "off", spellcheck: "false", autocapitalize: "off", cls: "code", hint: "It is in the window where Netie Crew runs, and in signin-setup-code.txt in its data folder." }), about(), secret("password", "Password", true)], "Become the owner", async (v) => { await api("/setup", "POST", v); location.hash = "account"; await open(); }));
  const enter = () => door("Sign in", "", form([field("email", "Email", { type: "email", autocomplete: "username" }), secret("password", "Password")], "Sign in", async (v) => { await api("/enter", "POST", v); into(); }), h("details", {}, h("summary", {}, "I cannot sign in"), h("p", { class: "mute" }, "Ask an owner of this Crew for a new password link. An owner who is locked out can make one on the computer where Netie Crew runs:"), h("p", {}, h("code", {}, "python -m CortexOS.crew.signin owner-link"))));
  async function join(token) {
    history.replaceState(null, "", "/signin");   /* so the link does not stay in the address bar */
    let link; try { link = await api("/link", "POST", { token }); } catch (e) { return door("This link does not work", e.status === 404 ? "A link works once, for a limited time. Ask for a new one." : e.message, h("p", {}, h("a", { href: "/signin", class: "back" }, "Go to sign in"))); }
    if (link.reset) return door("Choose a new password", `For ${link.name}. You are signed out everywhere else.`, form([field("email", "Email", { value: link.email, readonly: true, autocomplete: "username" }), secret("password", "New password", true)], "Save password", async (v) => { await api("/join", "POST", { token, password: v.password }); into(); }));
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
  async function people(el, me, made) {
    const { people: all, links } = await api("/people"), again = (m) => people(el, me, m);
    el.replaceChildren(...[made, h("ul", { class: "folk" }, all.map((p) => h("li", {}, h("div", {}, h("b", {}, p.name, p.id === me.id && " (you)"), h("small", {}, `${p.email}, ${since(p.seen).toLowerCase()}`)),
      roles(p.role, { "aria-label": "Role of " + p.name, onchange: async (e) => { try { await api("/people/" + p.id, "PATCH", { role: e.target.value }); said(`${p.name} is now ${e.target.value}`); if (p.id === me.id) return open(); } catch (x) { said(x.message); } again(); } }),
      p.id !== me.id && h("div", { class: "acts" }, btn("New password link", () => act(async () => again(linkBox(await api(`/people/${p.id}/reset`, "POST"), true)))), p.sessions > 0 && btn("Sign out", () => act(async () => { await api(`/people/${p.id}/sign-out`, "POST"); again(); }, `${p.name} is signed out`)), btn("Remove", () => sure(`Remove ${p.name}?`, "They are signed out at once and cannot come back in. What they did stays in the activity list.", "Remove", async () => { await api("/people/" + p.id, "DELETE"); said(`${p.name} was removed`); again(); }), "btn--bad"))))),
      h("h3", {}, "Invite somebody"), form([h("div", { class: "halves" }, field("note", "Who is it for", { required: false, maxlength: 80, placeholder: "Mei, sales", autocomplete: "off" }), h("label", { class: "field" }, "Role", roles("member", { name: "role" }))), h("p", { class: "small mute" }, "Members work with helpers and records. Viewers only read. Owners also look after people and the AI key.")], "Make an invitation link", async (v) => again(linkBox(await api("/links", "POST", v))), "wide"),
      links.length > 0 && [h("h3", {}, "Links not used yet"), h("ul", { class: "folk" }, links.map((l) => h("li", {}, h("div", {}, h("b", {}, l.reset ? `New password for ${l.note}` : l.note || "Invitation"), h("small", {}, `${l.reset ? "" : ROLE[l.role] + ", "}works until ${nice(l.expires)}`)), btn("Cancel link", () => act(async () => { await api("/links/" + l.id, "DELETE"); again(); }, "That link does not work any more")))))]].flat().filter(Boolean));
  }
  async function brain(el) {
    const a = await api("/ai"), model = (id) => a.models.find((m) => m.id === id)?.name || id;
    const now = { company: () => h("p", { class: "note note--good" }, h("b", {}, "The company's own Claude key is in use. "), a.key && `${model(a.key.model)}, key ending ${a.key.last4}, saved ${nice(a.key.at)}.`),
      shared: () => h("p", { class: "note note--ask" }, h("b", {}, "The helpers use the AI connection set up on this computer. "), "If that is somebody's own Claude plan, it is for that person on their own machine only. Add the company's key before other people use this Crew."),
      other: () => h("p", { class: "note" }, h("b", {}, `The helpers use ${a.without_key.name}, `), "from the settings of this computer."),
      none: () => h("p", { class: "note note--ask" }, h("b", {}, "No AI is connected. "), "Helpers cannot answer until you add a key.") }[a.in_use]();
    const add = form([field("key", a.key ? "New Claude API key" : "Claude API key", { type: "password", autocomplete: "off", placeholder: "sk-ant-", spellcheck: "false", maxlength: 400, hint: "Make one at console.anthropic.com. Anthropic bills the company for what helpers use." }), h("label", { class: "field" }, "Model", h("select", { name: "model" }, a.models.map((m) => h("option", { value: m.id, selected: m.id === (a.key?.model || a.default_model) }, m.name))))], "Test and save key", async (v) => { await api("/ai", "PUT", v); said("The key works and is saved"); await brain(el); });
    const after = { shared: "Helpers go back to the AI connection set up on this computer.", other: `Helpers go back to ${a.without_key.name}.`, none: "Helpers cannot answer until you add another." }[a.without_key.kind];
    el.replaceChildren(...[now, a.problem && h("p", { class: "note note--bad" }, a.problem), a.key ? h("details", {}, h("summary", {}, "Change the key or model"), add) : add, h("p", { class: "small mute" }, "The test is one very small request. The key is kept encrypted on this computer, and only its last 4 characters are ever shown."), a.key && btn("Remove key", () => sure("Remove the company's key?", after + " The key itself keeps working at Anthropic until you switch it off there.", "Remove key", async () => { await api("/ai", "DELETE"); said("The key was removed"); await brain(el); }), "btn--bad")].filter(Boolean));
  }
  async function account(me) {
    document.body.classList.remove("door--one"); document.title = "Your account, Netie Crew";
    const folk = h("div", {}, h("p", { class: "mute" }, "Reading")), ai = h("div", {}, h("p", { class: "mute" }, "Reading")), owner = me.role === "owner";
    leaf.replaceChildren(h("div", { class: "leaf__top" }, h("div", { class: "leaf__m" }, h("b", {}, "Netie Crew")), h("div", { class: "leaf__b" }, h("a", { class: "back", href: "/app" }, "Back to Crew"), h("h1", {}, me.name), h("p", { class: "lead" }, `${ROLE[me.role]}. ${CAN[me.role]}.`), h("div", { class: "acts" }, btn("Sign out", () => act(async () => { await api("/out", "POST"); location.replace("/signin"); })), btn("Sign out everywhere", () => sure("Sign out everywhere?", "Every browser and phone where you are signed in has to sign in again, this one too.", "Sign out everywhere", async () => { await api("/out-everywhere", "POST"); location.replace("/signin"); }))),
      h("details", {}, h("summary", {}, "Change password"), form([h("input", { type: "email", value: me.email, autocomplete: "username", hidden: true }), secret("old", "Password now"), secret("new", "New password", true)], "Change password", async (v) => { await api("/password", "POST", v); said("Password changed. Your other browsers are signed out."); })))),
      ...(owner ? [line("People", folk), line("AI for helpers", ai)] : []));
    if (owner) await Promise.all([people(folk, me), brain(ai)].map((p) => p.catch((e) => said(e.message))));
  }

  async function open() {
    const token = /^#join=([\w-]+)$/.exec(location.hash)?.[1]; if (token) return join(token);
    let me; try { me = await api("/me"); } catch (e) { return door("Netie Crew is not answering", e.message, btn("Try again", open)); }
    if (me.person) return location.hash === "#account" ? account(me.person) : into();
    return me.needs_setup ? setup() : enter();
  }
  window.addEventListener("hashchange", () => { if (/^#(join=|account)/.test(location.hash)) open(); });
  open();
})();

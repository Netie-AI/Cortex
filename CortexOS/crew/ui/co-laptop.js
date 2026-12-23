"use strict";
/* My laptop: link it, see what happens on it, stop it. What a helper may see is ticked at the laptop and nowhere else, so
   a tick made here is a question that is answered there. Text from the server and from the laptop goes in as text nodes. */
(() => {
  const { h, btn, api, section } = Co, enc = encodeURIComponent;
  Look.ICONS.laptop = "M6 5.5h12v9H6zM3.5 18.5h17l-1.5-2.5H5z";
  const HEADS = [["is linking", "Linking"], ["is switched off for helpers", "Switched off"], ["is off, asleep", "Off or asleep"], ["pressed Pause", "Paused at the laptop"], ["is locked", "The screen is locked"], ["can look at a window", "It cannot look at windows"], ["small note", "Its note is not showing"], ["No program is ticked", "Nothing is ticked yet"]];
  const headOf = (l) => (HEADS.find(([w]) => l.why.includes(w)) || [0, "Not ready"])[1];
  const about = (l) => l.why.replace(`The laptop ${l.name}`, "It").replace(`the laptop ${l.name}`, "the laptop"), byYou = (w) => w === "The page My laptop";
  const own = (p) => (p || "") + "/laptop";
  let live = null, code = null, all = false, open = new Set();
  const left = () => code ? Math.max(0, Math.ceil((code.until - Date.now()) / 1000)) : 0;
  const send = (path, json, method) => api(own() + path, json === undefined ? { method: method || "POST" } : { json, method: method || "POST" });

  /* ---- linking ---- */
  const secure = () => location.protocol === "https:" || ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname);
  function codeBox() {
    const box = h("div", { class: "lp-code" });
    const draw = () => {
      if (!code || !left()) { box.replaceChildren(btn(code ? "That code ran out. Make a new one" : "Show me a code", () => Co.act(async () => { const got = await send("/code", {}); code = { text: got.code, until: Date.now() + got.seconds * 1000 }; draw(); }), { class: "btn--main" })); return; }
      const s = left(); box.replaceChildren(h("output", { class: "lp-code__t", "aria-label": "Code " + [...code.text].join(" ") }, code.text), h("small", { class: "mute" }, `Works once, for ${s > 90 ? Math.ceil(s / 60) + " more minutes" : s + " more seconds"}`));
    };
    draw(); const t = setInterval(() => { if (!box.isConnected && box.seen) return clearInterval(t); box.seen = box.isConnected; if (code) draw(); }, 1000); return box;
  }
  function linkSteps(v) {
    if (!secure()) return h("div", { class: "note note--ask" }, h("p", {}, h("b", {}, "This page is open at an address that starts with http://. "), "Anybody on the way could read along, so a laptop does not link over it. Open Netie at its https:// address and come back to this page."));
    const step = (n, title, ...kids) => h("li", {}, h("i", { "aria-hidden": "true" }, n), h("div", {}, h("h3", {}, title), kids));
    return h("ol", { class: "lp-steps" },
      step(1, "Download this small file on the laptop, and open it", h("p", {}, "Windows asks if you want to run it, because it came from a web page. It is plain text, so you can read it first."),
        h("a", { class: "btn btn--main", href: "/crew" + own() + "/Connect-Netie.cmd?at=" + enc(location.origin), download: "Connect-Netie.cmd" }, Look.icon("down"), "Connect-Netie.cmd"),
        h("p", { class: "mute small" }, "It needs Python 3.10 or newer and says so if it is missing. No administrator, no open port.", !v.hands && " Netie Pointer has to run on the laptop too: it does the looking and pressing, on Windows.")),
      step(2, "Type this code in the small window that opens", codeBox()),
      step(3, "Tick there what helpers may see", h("p", {}, "Excel, for example. Everything else stays closed to them, and only you can change it, at the laptop.")));
  }
  const promise = () => h("div", { class: "lp-says" }, h("h2", {}, "What it does, and what it never does"), h("ul", {},
    ["A helper reads the windows you ticked, as text. It gets no picture and no file.", "Before it types or presses anything you see the exact steps, and you say yes once for each list.", "A small note on the laptop shows when something happens. Esc or Stop ends it before the next step.", "It stays out of password managers, the banks it knows, Windows security and Netie itself, and does nothing while the screen is locked."].map((t) => h("li", {}, Look.icon("check"), t))));

  function empty(v) {
    return h("div", { class: "lp-first" }, h("div", {}, linkSteps(v)), promise());
  }
  function linkBox(v) {
    const box = document.getElementById("coBox"); code = null;
    box.replaceChildren(h("form", { method: "dialog" }, h("h2", {}, "Link another laptop"), linkSteps(v), h("div", { class: "box__do" }, h("button", { type: "submit", class: "btn" }, "Close"))));
    box.addEventListener("close", () => { code = null; box.replaceChildren(); Co.refresh(); }, { once: true }); box.showModal();
  }

  /* ---- the laptop, drawn: its screen says what happens there ---- */
  function screen(l) {
    const j = l.job;
    if (j) {
      const doing = j.kind === "do";
      return h("div", { class: "lp-lap is-busy" }, h("div", { class: "lp-lap__s" }, h("div", { class: "lp-win" }, h("header", {}, h("span", {}, doing ? (j.where ? j.where.replace(/^In /, "").replace(/:$/, "") : "A new window") : "Looking"), h("i", { "aria-hidden": "true" })),
        h("p", { class: "lp-win__h", role: "status" }, h("b", {}, j.stopping ? "Stopping" : byYou(j.helper) ? "You are trying it" : `${j.helper} is ${doing ? "working" : "looking"}`), j.waits && h("span", { class: "mute" }, " " + j.waits)),
        doing && h("ol", {}, j.steps.map((s) => h("li", {}, s)))),
        h("button", { type: "button", class: "btn lp-stop", disabled: j.stopping, "data-k": "stop", onclick: () => Co.act(async () => { await send(`/${l.id}/stop`); await look(); }) }, Look.icon("stop"), "Stop")), h("div", { class: "lp-lap__b", "aria-hidden": "true" }));
    }
    const good = !l.why;
    return h("div", { class: "lp-lap" + (l.on && !l.off ? "" : " is-dark") }, h("div", { class: "lp-lap__s" }, h("div", { class: "lp-calm" }, h("p", { class: "lp-calm__h", role: "status" }, h("i", { class: "lp-dot" + (good ? " is-on" : l.on && !l.off ? " is-wait" : ""), "aria-hidden": "true" }), good ? "On. Nobody is using it" : headOf(l)), h("p", {}, good ? "You are asked before every list of steps." : about(l)))), h("div", { class: "lp-lap__b", "aria-hidden": "true" }));
  }

  function name(l) {
    const rename = () => Co.form({ title: "Name of this laptop", ok: "Save", fields: [{ name: "name", label: "Name", required: true, max: 40 }], values: { name: l.name }, submit: async (f) => { if (f.name) await send(`/${l.id}/name`, { name: f.name }); } });
    return h("div", { class: "lp-name" }, h("div", {}, h("h2", {}, l.name), h("p", { class: "mute" }, [l.os, l.on ? "linked now" : "last heard from " + l.seen].filter(Boolean).join(", "))),
      h("label", { class: "lp-flip" }, h("span", {}, l.off ? "Off for helpers" : "On for helpers"), h("input", { type: "checkbox", class: "flip", role: "switch", checked: !l.off, "data-k": "flip", onchange: (e) => { const on = e.target.checked; Co.act(async () => { try { await send(`/${l.id}/${on ? "on" : "off"}`); Co.said(on ? "Helpers may ask to use it again" : "Off. Nothing is seen or done there"); } finally { await look(true); } }); } })),
      h("button", { type: "button", class: "icon more", "aria-label": "Actions for " + l.name, "aria-haspopup": "menu", onclick: (e) => Look.menu(e.currentTarget, [{ text: "Change the name", icon: "edit", run: rename }, !l.chosen && { text: "Let helpers use this one", icon: "check", run: () => Co.act(async () => { await send(`/${l.id}/use`); await Co.refresh(); }) }, "-", { text: "Un-pair", icon: "bin", bad: true, run: () => unpair(l) }].filter(Boolean), { title: l.name }) }, Look.icon("more")));
  }
  function unpair(l) {
    const box = document.getElementById("coBox"), err = h("p", { class: "err", role: "alert" });
    box.replaceChildren(h("form", { onsubmit: async (e) => { e.preventDefault(); try { await api(own() + "/" + l.id, { method: "DELETE" }); box.close(); Co.said(`${l.name} is un-paired`); await Co.refresh(); } catch (x) { err.textContent = x.message; } } }, h("h2", {}, `Un-pair ${l.name}?`), h("p", {}, "What runs there now is stopped, and the laptop throws its key away. To use it again you link it with a new code."), err, h("div", { class: "box__do" }, btn("Keep it", () => box.close()), h("button", { type: "submit", class: "btn btn--bad" }, "Un-pair")))); box.showModal();
  }

  /* ---- what may be seen ---- */
  function programs(l) {
    const ask = (id, label) => Co.act(async () => { await send(`/${l.id}/programs`, { name: id }); Co.said(`Now say yes to ${label} on the laptop`); await look(true); });
    const on = l.programs.filter((p) => p.on), off = l.programs.filter((p) => !p.on), other = h("input", { class: "input", "aria-label": "Another program", placeholder: "Another program, by its name", maxlength: 40 });
    return section("What helpers may see", l.known ? "" : "The laptop has not said yet what is ticked.",
      on.length ? h("ul", { class: "lp-prog", role: "list" }, on.map((p) => h("li", {}, h("span", {}, p.name), btn("Take away", () => Co.act(async () => { await api(`${own()}/${l.id}/programs/${enc(p.id)}`, { method: "DELETE" }); Co.said(`Helpers do not see ${p.name} any more`); await look(true); }), { class: "btn--small btn--quiet", "aria-label": "Take away " + p.name })))) : l.known && h("p", { class: "mute" }, "Nothing. Tick a program at the laptop, or ask for one here."),
      off.some((p) => p.asked) && h("p", { class: "note note--ask" }, `Say yes to ${off.find((p) => p.asked).name} on the laptop. The question stands there for a minute.`),
      off.some((p) => p.refused) && h("p", { class: "mute small" }, `The answer for ${off.find((p) => p.refused).name} was no.`),
      h("details", { class: "lp-add", open: open.has("add"), ontoggle: (e) => e.target.open ? open.add("add") : open.delete("add") }, h("summary", {}, "Ask for one more"), h("p", { class: "mute small" }, "The question comes up on the laptop. Only somebody there can say yes."),
        h("div", { class: "lp-chips" }, off.map((p) => btn(p.name, () => ask(p.id, p.name), { class: "btn--small", disabled: !l.on }))),
        h("form", { class: "lp-other", onsubmit: (e) => { e.preventDefault(); const v = other.value.trim(); if (v) ask(v, v); } }, other, h("button", { type: "submit", class: "btn", disabled: !l.on }, "Ask"))));
  }

  /* ---- try it without a helper ---- */
  function trying(l) {
    const out = h("div", { class: "lp-out", role: "status" });
    const seen = btn("See what a helper sees", (e) => busy(e.target, async () => { const got = await send(`/${l.id}/look`); out.replaceChildren(h("ul", { class: "lp-seen" }, got.lines.map((t) => { const m = /^w\d+ ("(?:[^"\\]|\\.)*") (.*?)( \[front\])?$/.exec(t); return h("li", { class: m ? "" : "mute" }, m ? [h("b", {}, plainText(m[1])), h("span", { class: "mute" }, ` ${m[2]}${m[3] ? ", in front" : ""}`)] : t.replace(/^\((.*)\)$/, "$1").replace(/^./, (c) => c.toUpperCase())); }))); }), { class: "btn--small", disabled: Boolean(l.why) });
    const note = btn("Try it with Notepad", () => Co.act(async () => {
      const got = await api(own() + "/trial"), box = document.getElementById("coBox"), err = h("p", { class: "err", role: "alert" }), ok = h("button", { type: "submit", class: "btn btn--main" }, "Yes, do this");
      box.replaceChildren(h("form", { onsubmit: async (e) => { e.preventDefault(); ok.disabled = true; err.textContent = ""; try { box.close(); Co.said("Look at the laptop"); setTimeout(look, 250); const r = await send(`/${l.id}/trial`, { hash: got.hash }); Co.said(r.ok ? "It worked. Notepad has a line in it" : r.text.split("\n").find((x) => x.startsWith("stopped")) || "It did not work"); } catch (x) { Co.said(x.message); } await look(true); } }, h("h2", {}, `Do this on ${l.name}?`), h("ol", {}, got.plain.map((s) => h("li", {}, s))), h("p", { class: "mute small" }, "Notepad has to be ticked on the laptop. You see the same steps there before they run."), err, h("div", { class: "box__do" }, btn("Cancel", () => box.close()), ok))); box.showModal(); ok.focus();
    }), { class: "btn--small", disabled: Boolean(l.why) });
    return section("Try it", "", h("div", { class: "acts" }, seen, note), out);
  }
  const plainText = (q) => { try { return JSON.parse(q); } catch { return q; } };
  async function busy(b, fn) { const was = b.textContent; b.disabled = true; b.textContent = "Looking"; await Co.act(fn); b.disabled = false; b.textContent = was; }

  /* ---- today ---- */
  function grouped(rows) {
    const out = [];
    for (const r of rows) { const last = out[out.length - 1]; if (last && r.kind === "see" && last.kind === "see" && last.where === r.where && last.helper === r.helper && !r.reason && !last.reason) last.n++; else out.push({ ...r, n: 1 }); }
    return out;
  }
  const time = (r) => h("time", { class: "mute", datetime: r.at }, Co.clock(Co.stamp(r.at)));
  function told(r) {
    const place = (r.where || "").replace(/^In /, "").replace(/:$/, "");
    if (r.kind === "see") return h("li", { class: "lp-row" }, time(r), h("div", {}, h("p", {}, h("b", {}, byYou(r.helper) ? "You" : r.helper), ` looked at ${place || "the list of windows"}`, r.n > 1 && h("span", { class: "mute" }, `, ${r.n} times`)), r.reason && h("p", { class: "mute small" }, r.reason)));
    const done = r.steps.filter((s) => s.ok).length, state = ["waiting", "sent", "taken"].includes(r.state) ? ["Now", "lp-ask"] : r.ok ? ["Done", "lp-good"] : r.state === "off" ? ["Not started", ""] : r.state === "unknown" ? ["Not known", "lp-ask"] : ["Stopped", "lp-bad"];
    return h("li", { class: "lp-row" }, time(r), h("details", { open: open.has(r.id), ontoggle: (e) => e.target.open ? open.add(r.id) : open.delete(r.id) }, h("summary", {}, h("span", {}, h("b", {}, byYou(r.helper) ? "You" : r.helper), r.steps.length === 1 ? `: ${r.steps[0].text}${place ? ", in " + place : ""}` : `: ${Co.some(r.steps.length, "step")}${place ? " in " + place : ""}`), h("span", { class: "mark " + state[1] }, r.ok || !done || state[0] === "Now" ? state[0] : `${state[0]} after ${done}`)),
      h("ol", {}, r.steps.map((s) => h("li", { class: s.ok === true ? "is-ok" : s.ok === false ? "is-bad" : "" }, s.text, s.note && h("small", { class: "mute" }, s.note)))), r.reason && h("p", { class: "mute small" }, r.reason.replace(/^./, (c) => c.toUpperCase()))));
  }
  function today(v) {
    const rows = grouped(v.today), shown = all ? rows : rows.slice(0, 12), looks = v.counts.see || 0, jobs = v.counts.do || 0;
    return section("Today", rows.length ? `${Co.some(jobs, "list")} of steps, ${Co.some(looks, "look")}.${looks + jobs > v.today.length ? ` These are the last ${v.today.length}.` : ""} Only you can see this list.` : "",
      rows.length ? h("ul", { class: "lp-today", role: "list" }, shown.map(told)) : h("p", { class: "mute" }, "Nothing was seen or done on it today."), rows.length > shown.length && btn(`Show ${rows.length - shown.length} more`, () => { all = true; live.v = null; look(true); }, { class: "btn--small" }));
  }

  /* ---- the page keeps itself up to date: only the piece that changed is drawn again ---- */
  function paint(v) {
    const l = v.laptops.find((x) => x.id === live.id) || v.laptops[0];
    if (!l || !live.parts) return Co.refresh();
    const put = (k, data, make) => { const text = JSON.stringify(data); if (live.was[k] === text) return; const el = live.parts[k], key = el.contains(document.activeElement) ? document.activeElement.dataset?.k : ""; if (live.was[k] !== undefined && el.contains(document.activeElement) && /^(INPUT|TEXTAREA)$/.test(document.activeElement.tagName) && document.activeElement.type !== "checkbox") return; live.was[k] = text; el.replaceChildren(...[make()].flat().filter(Boolean)); if (key) el.querySelector(`[data-k="${key}"]`)?.focus(); };
    put("name", [l.name, l.os, l.off, l.on || l.seen, l.chosen], () => name(l));
    put("screen", [l.job, l.why, l.on, l.off], () => [screen(l), l.old && h("p", { class: "note note--ask lp-old" }, "The program on this laptop is older than this Netie. Download Connect-Netie.cmd again and open it.", " ", h("a", { href: "/crew" + own() + "/Connect-Netie.cmd?at=" + enc(location.origin), download: "Connect-Netie.cmd" }, "Download"))]);
    put("programs", [l.programs, l.on, l.known], () => programs(l)); put("trying", [l.why ? 1 : 0, l.id, l.name], () => trying(l)); put("today", [v.today, v.counts, all], () => today(v));
    live.v = v;
  }
  async function look(now) { if (!live) return; try { paint(await api(own())); } catch (e) { if (now) throw e; } }
  function follow(el) {
    const me = live;
    const turn = async () => {
      if (live !== me || !el.isConnected) return;
      if (!document.hidden) try { const v = await api(own()); if (live !== me || !el.isConnected) return; if (me.first ? v.laptops.length : !v.laptops.length) { code = null; if (me.first) Co.said(`${v.laptops[0].name} is linked`); return Co.refresh(); } if (!me.first) paint(v); } catch { /* the bar at the top says that there is no connection */ }
      setTimeout(turn, me.v?.laptops.some((l) => l.job) ? 600 : 1000);   /* Stop has to be there while the laptop still shows the steps */
    };
    setTimeout(turn, 1200);
  }

  Co.page("laptop", { title: "My laptop", icon: "laptop", async render(el, r) {
    const lead = "Helpers use a program on your own laptop while you watch. You say yes to every list of steps first.";
    let v; try { v = await api(own()); } catch (e) { if (e.status !== 403) throw e; live = null; el.append(Co.head("My laptop", lead), h("div", { class: "lp-shut" }, Look.icon("laptop"), h("h2", {}, "Open this page at the computer Netie runs on"), h("p", {}, e.message))); return; }
    const some = v.laptops.length, l = v.laptops.find((x) => x.id === r?.id) || v.laptops[0];
    el.append(Co.head("My laptop", lead, some > 0 && v.may && btn("Link another", () => linkBox(v))));
    if (!v.ready) el.append(h("div", { class: "note note--ask lp-off" }, h("p", {}, h("b", {}, "Computer control is switched off in this copy of Netie. "), "You can link a laptop and try it, but helpers cannot use it yet. Whoever runs Netie sets CORTEX_COMPUTER_CONTROL=1 and starts it again.")));
    live = { id: l?.id, first: !some, was: {}, parts: null, v };
    if (!some) { el.append(v.may ? empty(v) : h("p", { class: "mute" }, "You can read in this Netie. Ask an owner if you should be able to link a laptop.")); follow(el); return; }
    const part = (cls = "") => h("div", { class: cls || null }), parts = live.parts = { name: part(), screen: part("lp-screen"), programs: part(), trying: part(), today: part() };
    if (some > 1) el.append(h("div", { class: "lp-many" }, Co.tabs("Laptops", v.laptops.map((x) => [x.id, x.name + (x.chosen ? " (in use)" : ""), "#/laptop/" + x.id]), l.id)));
    el.append(h("div", { class: "one lp-one" }, h("div", {}, parts.name, parts.screen, parts.today), h("div", { class: "one__facts" }, parts.programs, parts.trying)));
    paint(v); follow(el);
  } });
})();

"use strict";
/* Care: is Netie well, which version, who may come and look, and what our engineer proposes.
   Every text from the server goes in as a text node (Co.h), so a proposal cannot become part of the page. */
(() => {
  const { h, btn, api, rows, section } = Co;
  const STATE = { ok: ["Works", "care-ok"], warn: ["Needs a look", "care-warn"], bad: ["Does not work", "care-bad"], off: ["Not used", "care-off"] };
  const mark = (s) => h("span", { class: "mark " + STATE[s][1] }, STATE[s][0]);
  const when = (s) => { const d = Co.stamp(s); return d ? `${Co.niceDay(Co.iso(d))} at ${Co.clock(d)}` : ""; };
  const DOOR = {
    support: { title: "Netie support", open: "Let Netie support look", shut: "Stop support now",
      what: "Our engineer gets a code and can see the health of Netie, its faults and its version. They cannot see your customers, messages, files or keys, and they cannot change anything." },
    data: { title: "Your own assistant", open: "Let my assistant read", shut: "Stop my assistant now",
      what: "Your own Claude, Grok or other assistant can ask about your figures, customers, deals and tasks. It can read and cannot change anything." },
  };
  const command = (profile, code) => `claude mcp add netie-${profile} -e NETIE_CARE_CODE=${code} -- python -m CortexOS.crew.care_mcp --profile ${profile} --url ${location.origin}`;

  function checks(c) {
    const row = (x) => h("li", { class: "care-check" }, mark(x.state), h("div", {}, h("b", {}, x.title), h("p", {}, x.say), x.do && h("p", { class: "mute small" }, x.do)));
    const list = (xs) => h("ul", { class: "plainlist", role: "list" }, xs.map(row)), wrong = c.checks.filter((x) => x.state === "bad" || x.state === "warn"), fine = c.checks.filter((x) => !wrong.includes(x));
    wrong.sort((a, b) => (a.state === "bad" ? 0 : 1) - (b.state === "bad" ? 0 : 1));
    return section("How Netie is", "", wrong.length > 0 && list(wrong), fine.length > 0 && (wrong.length ? h("details", { class: "care-more" }, h("summary", {}, `${Co.some(fine.length, "other thing")} looked at`), list(fine)) : list(fine)));
  }

  function version(v) {
    const now = [v.now.version, v.now.commit && `build ${v.now.commit}`, v.now.day && `from ${Co.niceDay(v.now.day)}`].filter(Boolean).join(", ");
    const seen = v.available.looked_at, say = v.newer === true ? `A newer version is there${v.available.count ? `, with ${Co.some(v.available.count, "change")}` : ""}. Ask whoever looks after this computer to update.` : v.newer === false ? "This is the newest version." : "Not looked up yet.";
    const look = btn("Look for a newer version", () => Co.act(async () => { look.disabled = true; look.textContent = "Looking"; try { await api("/care/versions/look", { json: {} }); await Co.refresh(); } finally { look.disabled = false; look.textContent = "Look for a newer version"; } }), { class: "btn--small" });
    return section("Version", "", h("p", {}, "You have ", h("b", {}, now), "."), h("p", { class: v.newer ? "" : "mute" }, say, seen ? ` Looked up ${when(seen)}.` : ""), v.now.changed_by_hand && h("p", { class: "mute small" }, "Files of this copy were changed by hand, so an update may undo that."),
      v.newer && rows(v.new).length > 0 && h("details", { class: "care-more" }, h("summary", {}, "What is new"), h("ul", {}, v.new.map((t) => h("li", {}, t)))), look);
  }

  /* The code is shown once, in this box, and is gone when the box shuts. */
  function showCode(made) {
    const box = document.getElementById("coBox"), field = (label, text) => { const el = h("textarea", { readonly: true, rows: label === "Code" ? "2" : "4", class: "care-code", "aria-label": label, onfocus: (e) => e.target.select() }); el.value = text; const b = btn("Copy", async () => { try { await navigator.clipboard.writeText(text); b.textContent = "Copied"; } catch { el.focus(); el.select(); b.textContent = "Press Ctrl C"; } }, { class: "btn--small" }); return h("div", { class: "field" }, h("div", { class: "care-line" }, h("b", {}, label), b), el); };
    box.addEventListener("close", () => box.replaceChildren(), { once: true });
    box.replaceChildren(h("form", { method: "dialog" }, h("h2", {}, "The door is open"), h("p", {}, `This code works until ${when(made.ends_at)}. It is shown only now, so copy it before you close this box.`), field("Code", made.code), field("For Claude Code, on the computer that will look", command(made.profile, made.code)),
      h("p", { class: "mute small" }, made.profile === "support" ? "Send it to your Netie engineer in a private message. You can stop it at any time on this page." : "Keep it to yourself. Whoever has it can read your company's records until it ends."), h("div", { class: "box__do" }, h("button", { type: "submit", class: "btn btn--main" }, "I have copied it"))));
    if (!box.open) box.showModal();   /* the box of the question stays open: its late close event would clear the code */
  }
  function openBox(d, c) {
    const box = document.getElementById("coBox"), t = DOOR[d.profile], err = h("p", { class: "err", role: "alert" }), ok = h("button", { type: "submit", class: "btn btn--main", disabled: d.profile === "data" }, "Open and show the code");
    const hours = [[4, "4 hours"], [24, "1 day"], [72, "3 days"], [168, "7 days"], [720, "30 days"]].filter(([n]) => n <= d.most_hours), pick = h("select", { id: "careHours" }, hours.map(([n, w]) => h("option", { value: n, selected: n === d.hours }, w)));
    const yes = h("input", { type: "checkbox", id: "careYes", onchange: () => { ok.disabled = !yes.checked; } });
    box.replaceChildren(h("form", { onsubmit: async (e) => { e.preventDefault(); ok.disabled = true; err.textContent = ""; try { const made = await api("/care/doors/" + d.profile, { json: { hours: Number(pick.value), ...(d.profile === "data" ? { understood: yes.checked } : {}) } }); showCode(made); await Co.refresh(); } catch (x) { err.textContent = x.message; ok.disabled = false; } } },
      h("h2", {}, t.open), h("p", {}, t.what), d.profile === "data" && h("div", { class: "note note--ask" }, h("p", {}, h("b", {}, "This data leaves your company.")), h("p", {}, c.sends_away.replace(/ Say that you understand this first\.$/, ""))), h("div", { class: "field" }, h("label", { for: "careHours" }, "It ends by itself after"), pick),
      d.profile === "data" && h("div", { class: "ticks" }, h("label", {}, yes, h("span", {}, "I understand, and I may decide this for the company"))), !c.signin && h("p", { class: "mute small" }, "Sign-in is off, so the code works only from the computer Netie runs on."), err, h("div", { class: "box__do" }, btn("Cancel", () => box.close()), ok)));
    box.showModal(); pick.focus();
  }
  function door(d, c) {
    const t = DOOR[d.profile], used = d.calls ? `Used ${Co.some(d.calls, "time")}, last ${when(d.last_call)}.` : "Not used yet.";
    return h("article", { class: "care-door" + (d.open ? " is-open" : "") }, h("h3", {}, t.title), h("p", {}, d.open ? [h("b", {}, `Open until ${when(d.ends_at)}. `), used] : t.what), d.open && h("p", { class: "mute small" }, `Opened by ${d.opened_by || "the person at this computer"} on ${when(d.opened_at)}.`), !d.open && d.why && h("p", { class: "small", role: "status" }, d.why), d.open && d.profile === "data" && h("p", { class: "mute small" }, "What it asks for goes to the AI company behind your assistant."),
      h("div", { class: "acts" }, d.open ? btn(t.shut, () => Co.act(async () => { await api("/care/doors/" + d.profile, { method: "DELETE" }); Co.said("Stopped. The code does not work any more."); await Co.refresh(); }), { class: "btn--bad" }) : btn(t.open, () => openBox(d, c), { class: d.profile === "support" ? "btn--main" : "" })));
  }

  function proposals(xs) {
    if (!xs.length) return null;
    const STATE_ = { agreed: "You agreed", refused: "You refused" };
    const answer = (p, a) => () => Co.act(async () => { await api("/care/proposals/" + p.id, { json: { answer: a } }); Co.said(a === "yes" ? "Your yes is kept. Nothing was changed on this computer." : "Refused"); await Co.refresh(); });
    return section("Proposed by support", "A proposal is only a text to read. Your yes tells the engineer to go on. The fix itself comes with a new version.", xs.map((p) => h("article", { class: "care-prop" }, h("p", { class: "mute small" }, `Proposal ${p.id}, ${when(p.at)}`), h("p", { class: "care-text" }, p.text), p.patch && h("details", { class: "care-more" }, h("summary", {}, "The exact change to the program"), h("pre", { tabindex: "0" }, p.patch)),
      p.state === "waiting" ? h("div", { class: "acts" }, btn("Agree", answer(p, "yes"), { class: "btn--main btn--small" }), btn("Refuse", answer(p, "no"), { class: "btn--small" })) : h("p", { class: "mute" }, STATE_[p.state] || ""))));
  }

  function faults(xs) {
    return section("What went wrong", "Kept without the words of the error, because those can hold a customer's name.", !xs.length ? h("p", { class: "mute" }, "Nothing. A fault inside Netie is listed here.") : xs.map((f) => h("details", { class: "care-fault" }, h("summary", {}, h("b", {}, f.type), h("span", { class: "mute" }, `${Co.some(f.count, "time")}, last ${when(f.last_at)}`)), h("dl", { class: "facts" }, h("dt", {}, "Where"), h("dd", {}, f.place), f.route && [h("dt", {}, "Part"), h("dd", {}, f.route)], h("dt", {}, "First seen"), h("dd", {}, when(f.first_at)), f.version && [h("dt", {}, "Last seen in version"), h("dd", {}, f.version)]), h("pre", { tabindex: "0" }, f.trace.join("\n")))));
  }

  /* The guide is written in a small part of Markdown: headings, tables, lists, commands, bold and code. */
  const inline = (t) => t.split(/(`[^`]+`|\*\*[^*]+\*\*)/).map((x) => x[0] === "`" ? h("code", {}, x.slice(1, -1)) : x.startsWith("**") ? h("b", {}, x.slice(2, -2)) : x);
  function written(text) {
    const out = [], lines = text.split("\n"), kind = (l) => !l.trim() ? "" : /^\s*#+ /.test(l) ? "head" : /^\s*\|/.test(l) ? "table" : /^ {5}/.test(l) ? "code" : /^(\d+\.|-) /.test(l) ? "item" : "text";
    for (let i = 0; i < lines.length;) {
      const k = kind(lines[i]), part = []; if (!k) { i++; continue; }
      if (k === "code") { while (i < lines.length && (kind(lines[i]) === "code" || (!lines[i].trim() && kind(lines[i + 1] || "") === "code"))) part.push(lines[i++].replace(/^ {7}/, "")); out.push(h("pre", { tabindex: "0" }, part.join("\n"))); continue; }
      if (k === "table") { while (i < lines.length && kind(lines[i]) === "table") part.push(lines[i++].trim().slice(1, -1).split("|").map((c) => c.trim())); const [top, , ...body] = part; out.push(h("div", { class: "scroll", tabindex: "0", role: "region", "aria-label": "Table" }, h("table", {}, h("thead", {}, h("tr", {}, top.map((c) => h("th", {}, inline(c))))), h("tbody", {}, body.map((r) => h("tr", {}, r.map((c) => h("td", {}, inline(c))))))))); continue; }
      part.push(lines[i++].trim()); if (k === "head") { out.push(h("h2", {}, part[0].replace(/^#+ /, ""))); continue; }
      while (i < lines.length && kind(lines[i]) === "text") part.push(lines[i++].trim());
      const words = part.join(" "), n = /^(\d+\.|-) /.exec(words); out.push(k === "item" ? h("p", { class: "care-item" }, h("span", { class: "care-n" }, n[1] === "-" ? "" : n[1]), h("span", {}, inline(words.slice(n[0].length)))) : h("p", {}, inline(words)));
    }
    return out;
  }
  async function guide(topic) {
    const box = document.getElementById("coBox"), g = await api("/care/guide/" + encodeURIComponent(topic));
    box.classList.add("box--wide"); box.addEventListener("close", () => box.classList.remove("box--wide"), { once: true });
    box.replaceChildren(h("form", { method: "dialog", class: "care-guide" }, h("div", { class: "care-guide__in", tabindex: "0" }, written(g.text)), h("div", { class: "box__do" }, h("button", { type: "submit", class: "btn btn--main" }, "Close")))); box.showModal(); box.querySelector(".care-guide__in").focus();
  }

  Co.page("care", { title: "Care", async render(el) {
    /* The checks ask other programs and can take seconds, so the page stands before them. */
    const well = api("/care/health"), c = await api("/care?health=false"), top = Co.head("Care", "Looking at every part of Netie"), part = h("div", { role: "status", "aria-label": "Looking" }, section("How Netie is", "", h("div", { class: "bones care-bones" }, [1, 2, 3, 4].map(() => h("div", { class: "bone" })))));
    well.then((x) => { top.replaceWith(Co.head("Care", x.say)); part.replaceWith(checks(x)); }, (x) => { top.replaceWith(Co.head("Care", "")); part.replaceWith(section("How Netie is", "", h("p", { class: "err" }, x.message), btn("Look again", () => Co.refresh(), { class: "btn--small" }))); });
    Co.add(el, [top]);
    el.append(h("div", { class: "one" }, h("div", {}, part, proposals(c.proposals), faults(c.faults)),
      h("div", { class: "one__facts" }, Co.access?.role !== "member" && Co.access?.role !== "viewer" && section("Your data", "Where it is kept, what leaves this computer, export and delete.", h("a", { class: "btn btn--small", href: "#/data" }, "Open Your data")), Co.suite?.care(), section("Who may look", "", c.doors.map((d) => door(d, c))), version(c.versions), section("Guide", "For whoever looks after this computer.", h("ul", { class: "plainlist", role: "list" }, Object.entries(c.topics).map(([k, t]) => h("li", {}, h("button", { type: "button", class: "plain", onclick: () => Co.act(() => guide(k)) }, t))))))));
  } });
})();

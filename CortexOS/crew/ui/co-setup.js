"use strict";
/* Set up: from scattered files to a first answer, one step under the other. */
(() => {
  const { h, btn, api, rows } = Co;
  const TYPES = ".csv,.xlsx,.sqlite,.db,.json,.eml,.mbox,.html,.htm,.pdf,.docx,.txt,.zip";
  const kept = { get: () => { try { return localStorage.getItem("co:setup") || ""; } catch { return ""; } }, set: (v) => { try { localStorage.setItem("co:setup", v); } catch { /* private window */ } } };
  const sending = new Map(), id_ = encodeURIComponent;
  const questions = (s) => (s.sources || []).flatMap((x) => (x.tables || []).flatMap((t) => rows(t.questions).map((q) => ({ source_id: x.id, ...q }))));
  const loadedYet = (s) => s.status === "loaded" || s.status === "partly_loaded";

  const step = (n, title, state, ...kids) => h("li", { class: "step step--" + state }, h("div", { class: "step__n", "aria-hidden": "true" }, state === "done" ? Look.icon("check") : n), h("div", { class: "step__b" }, h("h2", {}, title), kids));

  async function sendFiles(id, files) {
    for (const f of files) sending.set(f.name, "sending"); await Co.refresh();
    for (const f of files) {
      try { const r = await api(`/gather/${id_(id)}/file?filename=${id_(f.name)}`, { method: "POST", body: f, headers: { "content-type": "application/octet-stream" } }); sending.delete(f.name); if (r?.note) Co.said(`${f.name}: ${r.note}`); }
      catch (e) { sending.set(f.name, e.message); }
      if (Co.route().page === "setup") await Co.refresh();
    }
  }
  function drop(id, first) {
    const pick = h("input", { type: "file", multiple: true, accept: TYPES, class: "sr", tabindex: "-1", onchange: () => { const f = [...pick.files]; pick.value = ""; if (f.length) sendFiles(id, f); } });
    const zone = h("div", { class: "drop", ondragover: (e) => { e.preventDefault(); zone.classList.add("is-over"); }, ondragleave: () => zone.classList.remove("is-over"), ondrop: (e) => { e.preventDefault(); zone.classList.remove("is-over"); if (e.dataTransfer.files.length) sendFiles(id, [...e.dataTransfer.files]); } }, h("p", {}, h("b", {}, "Drop files here")), h("p", { class: "mute" }, "Excel, CSV, PDF, Word, email, web pages, databases or a zip of them."), btn("Choose files", () => pick.click(), { class: first ? "btn--main" : "" }), pick);
    const url = h("input", { type: "url", required: true, "data-k": "url", placeholder: "https://", "aria-label": "Web page address" }), err = h("p", { class: "err", role: "alert" });
    return [zone, h("form", { class: "quick", onsubmit: async (e) => { e.preventDefault(); const go = e.submitter; if (go) go.disabled = true; err.textContent = ""; try { await api(`/gather/${id_(id)}/page`, { json: { url: url.value.trim() } }); url.value = ""; await Co.refresh(); } catch (x) { err.textContent = x.message; } finally { if (go) go.disabled = false; } } }, url, h("button", { type: "submit", class: "btn" }, "Add web page")), err, h("p", { class: "mute small" }, "Only pages anyone can open. Never paste a password.")];
  }

  /* An online service: read only. The key goes straight to the server and is wiped from the box, sent or not. */
  function serviceForm(id, s, canKeep) {
    const box = document.getElementById("coBox"), err = h("p", { class: "err", role: "alert" }), ok = h("button", { type: "submit", class: "btn btn--main" }, "Bring it in"), secret = (f) => !!f.secret && f.secret !== "no";
    const inputs = rows(s.fields).map((f, i) => [f, h("input", { id: "svc" + i, name: f.id, type: secret(f) ? "password" : "text", autocomplete: "off", spellcheck: "false", autocapitalize: "off", required: true, maxlength: "500" })]);
    const keep = h("input", { type: "checkbox", onchange: () => { about.textContent = keep.checked ? KEPT : ONCE; } }), ONCE = "The key is used once, for this reading, and is not kept.", KEPT = "The key is kept in the key store of this computer, only to read this service again.", about = h("p", { class: "mute small" }, ONCE);
    const wipe = () => inputs.forEach(([f, el]) => { if (secret(f)) el.value = ""; });
    box.addEventListener("close", wipe, { once: true });
    box.replaceChildren(h("form", { autocomplete: "off", onsubmit: async (e) => {
      e.preventDefault(); const values = Object.fromEntries(inputs.map(([f, el]) => [f.id, el.value.trim()])); wipe(); ok.disabled = true; ok.textContent = "Reading"; err.textContent = "";
      try { const r = await api(`/gather/${id_(id)}/service`, { json: { service: s.id, values, keep: keep.checked } }); box.close(); Co.said(r?.note ? `${s.title}: ${r.note}` : `${s.title} was read${keep.checked ? " and stays connected" : " once"}. Check what was found below.`); await Co.refresh(); }
      catch (x) { err.textContent = x.message + " The key was cleared, so paste it again to retry."; } finally { ok.disabled = false; ok.textContent = "Bring it in"; }
    } }, h("h2", {}, "Bring in from " + s.title), h("p", {}, `This reads ${s.gives}. Nothing in ${s.title} is changed.`), h("ol", { class: "say" }, rows(s.steps).map((x) => h("li", {}, x))),
      inputs.map(([f, el]) => h("div", { class: "field" }, h("label", { for: el.id }, f.label), f.hint && h("small", { class: "mute" }, f.hint), el)), canKeep && h("div", { class: "ticks" }, h("label", {}, keep, h("span", {}, "Keep this connected, so it can be read again"))), about, err, h("div", { class: "box__do" }, btn("Cancel", () => box.close()), ok))); box.showModal(); inputs[0]?.[1].focus();
  }
  const services = (id, all, canKeep) => all.length > 0 && h("div", { class: "services" }, h("h3", {}, "Or bring it in from an online service"), all.map((s) => h("div", { class: "row" }, h("div", {}, h("b", {}, s.title), h("small", {}, Co.sentence(s.gives))), btn("Bring in", () => serviceForm(id, s, canKeep), { class: "btn--small", "aria-label": "Bring in from " + s.title }))));

  /* Services that stay connected. A reading that lost many rows changes nothing until the person says so. */
  const NOW = { same: "Nothing changed.", loaded: "The new rows are loaded.", partly_loaded: "Some tables were not loaded. See below.", read: "The new rows are read. Check them, then load.", not_loaded: "The new rows are read, but they were not loaded." };
  let again = null;
  function connected(id, s, all) {
    if (!rows(s.services).length) return null;
    const name = (x) => (all.find((a) => a.id === x) || {}).title || x, r = again && again.id === id ? again.r : null, moved = r ? rows(r.changes).filter((c) => c.before !== c.after) : [];
    const read = (yes) => (e) => { const b = e.target, was = b.textContent; b.disabled = true; b.textContent = "Reading"; Co.act(async () => { again = { id, r: await api(`/gather/${id_(id)}/refresh`, { json: { accept_smaller: yes } }) }; await Co.refresh(); }).finally(() => { b.disabled = false; b.textContent = was; }); };
    return h("div", { class: "services" }, h("h3", {}, "Connected"), s.services.map((x) => h("p", {}, h("b", {}, name(x.service)), h("span", { class: x.problem ? "late" : "mute" }, x.problem ? ` ${x.problem}` : `, last read ${new Date(x.last_read).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" })}`))),
      r?.status === "ask" ? h("article", { class: "ask" }, h("h2", {}, "Much less data came back"), h("p", {}, r.ask), h("div", { class: "ask__do" }, btn("Use the new data", read(true)), btn("Keep what I have", () => { again = null; Co.refresh(); }))) : btn("Read again", read(false)),
      r && r.status !== "ask" && h("div", { role: "status" }, h("p", {}, NOW[r.status] || ""), moved.length > 0 && Co.table(["Table", "Rows before", "Rows now"], moved.map((c) => [`${c.service}: ${c.table}`, c.before, c.after])), [...rows(r.problems), ...rows(r.notes)].map((t) => h("p", { class: "mute small" }, t))));
  }

  const REASON = { "repeated row": "repeated", "blank row": "blank", "total row": "total", "title row": "above the table" };
  const say = (k, n) => REASON[k] ? `${n} ${REASON[k]}` : `${n} ${k}`;
  function source(id, s) {
    const tables = s.tables || [], asks = new Set(tables.flatMap((t) => rows(t.questions).map((q) => q.ask))), problems = rows(s.problems).filter((p) => !asks.has(p)), skipped = Number(s.rows_skipped) || 0, counts = {};
    for (const t of tables) for (const [k, n] of Object.entries(t.skip_counts || {})) counts[k] = (counts[k] || 0) + n;
    const rules = tables.flatMap((t) => rows(t.rules)), left = tables.flatMap((t) => rows(t.skipped)), many = tables.length > 1;
    return h("article", { class: "src" }, h("header", {}, h("h3", {}, s.name), s.state === "not_read" ? h("span", { class: "late" }, "Could not be read") : tables.length ? h("p", { class: "src__n" }, h("b", {}, Number(s.rows_kept).toLocaleString("en-GB")), " rows kept, ", h("span", { class: skipped ? "ask-ink" : "mute" }, `${skipped.toLocaleString("en-GB")} skipped`)) : h("p", { class: "src__n mute" }, "Text, ready to search")),
      s.rows_in > 0 && h("div", { class: "keep", role: "img", "aria-label": `${s.rows_kept} of ${s.rows_in} rows kept` }, h("i", { style: `width:${Math.min(100, s.rows_kept / s.rows_in * 100)}%` })),
      skipped > 0 && h("p", { class: "src__n" }, "Skipped: ", Object.entries(counts).map(([k, n]) => say(k, n)).join(", ") || "see below"),
      problems.length > 0 && h("ul", { class: "why" }, problems.map((p) => h("li", {}, p))),
      left.length > 0 && h("details", { class: "steps" }, h("summary", {}, "See the skipped rows"), Co.table(["Row", "Why", "What it said"], left.map((r) => [r.row, r.reason, r.text]))),
      rules.length > 0 && h("details", { class: "steps" }, h("summary", {}, "What was tidied up"), h("ul", {}, rules.map((p) => h("li", {}, p)))),
      tables.map((t) => h("details", { class: "steps" }, h("summary", {}, many ? `Look at ${t.name}: ${Co.some(Number(t.rows) || 0, "row")}` : "Look at the first rows"), Co.table(t.columns, rows(t.sample), undefined, (c) => (t.types || [])[t.columns.indexOf(c)] === "number"))),
      h("button", { type: "button", class: "plain small", "aria-label": "Take out " + s.name, onclick: () => Co.act(async () => { await api(`/gather/${id_(id)}/source/${id_(s.id)}`, { method: "DELETE" }); Co.said(`${s.name} was taken out. Your own file is not changed.`); await Co.refresh(); }) }, "Take this out"));
  }

  /* 03/04/2026: say both readings as real dates, so nobody has to know the words "day first". */
  function dateQuestion(id, q) {
    const m = /\b(\d{1,2})\D(\d{1,2})\D(\d{4}|\d{2})\b/.exec(q.ask || ""), y = m && (m[3].length === 2 ? "20" + m[3] : m[3]);
    const name = (mo, d) => new Date(+y, mo - 1, +d).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
    const answer = (day_first) => Co.act(async () => { await api(`/gather/${id_(id)}/answer`, { json: { source_id: q.source_id, table: q.table, column: q.column, day_first } }); Co.said("Thank you. The dates were read that way."); await Co.refresh(); });
    return h("article", { class: "ask" }, h("h2", {}, m ? `"${Co.sentence(q.column)}" in ${Co.sentence(q.table)} says ${m[0]}. Which day is that?` : q.ask), h("p", {}, "Your answer is used for every date in that column."), h("div", { class: "ask__do" }, btn(m ? name(+m[2], m[1]) : "Day first", () => answer(true)), btn(m ? name(+m[1], m[2]) : "Month first", () => answer(false))));
  }
  function receipt(s) {
    const x = s.receipt || {}, got = rows(x.tables).filter((t) => t.taken), lost = rows(x.tables).filter((t) => !t.taken);
    return [h("p", {}, `${Co.some(got.length, "table")} and ${Co.some(got.reduce((n, t) => n + (Number(t.rows_sent) || 0), 0), "row")} loaded.`), lost.length > 0 && h("div", { class: "note note--bad" }, h("p", {}, h("b", {}, "Not loaded")), lost.map((t) => h("p", {}, `${t.name}: ${t.reason}`)))];
  }

  /* Optional: how slides look. The logo is read here and sent as a picture; the page keeps nothing. */
  function brandForm(b, company) {
    const name = h("input", { class: "text", maxlength: "80", value: b.name || company || "" }), one = h("input", { type: "color", value: b.colors?.[0] || "#0d6b5c" }), two = h("input", { type: "color", value: b.colors?.[1] || "#8a5a10" }), logo = h("input", { type: "file", accept: "image/png,image/jpeg" }), err = h("p", { class: "err", role: "alert" });
    const picture = (f) => new Promise((yes, no) => { const r = new FileReader(); r.onload = () => yes(String(r.result)); r.onerror = () => no(new Error("The logo could not be read.")); r.readAsDataURL(f); });
    return h("form", { class: "brandform", onsubmit: async (e) => { e.preventDefault(); err.textContent = ""; const go = e.submitter; if (go) go.disabled = true;
      try { const f = logo.files[0]; if (f && f.size > 2097152) throw new Error("The logo is too large. Use at most 2 MB."); await api("/outputs/brand", { method: "PUT", json: { name: name.value.trim(), colors: [one.value, two.value], ...(f ? { logo: await picture(f) } : {}) } }); Co.said("Look saved. New slides will use it."); await Co.refresh(); }
      catch (x) { err.textContent = x.message; } finally { if (go) go.disabled = false; } } },
      h("label", {}, "Name on slides", name), h("div", { class: "brandform__c" }, h("label", {}, "Main colour", one), h("label", {}, "Second colour", two)), h("label", {}, b.logo ? "Change the logo (PNG or JPEG)" : "Logo (PNG or JPEG)", logo), /^data:image\/(png|jpeg);base64,/.test(b.logo || "") && h("img", { src: b.logo, alt: "Your logo now" }), err, h("button", { type: "submit", class: "btn" }, "Save the look"));
  }

  /* After a load: point the company at this data, then have its numbers worked out. */
  async function use(space) { await api("/company/space", { method: "PUT", json: { space_id: space } }); await api("/company/numbers/build", { json: {} }); }
  const load = (e, id, words) => { const b = e.target; b.disabled = true; b.textContent = "Loading"; Co.act(() => api(`/gather/${id_(id)}/load`, { json: {} }).then(async (x) => { Co.said("Your data is loaded"); try { if (rows(x?.tables).some((t) => t.taken)) await use(x.space_id); } finally { await Co.refresh(); } })).finally(() => { b.disabled = false; b.textContent = words; }); };
  function numbersStep(s, n) {
    if (n?.lost) return ["now", [h("p", { class: "note note--ask" }, "The business data has nothing of your company. Your files are still kept here, so load them once more."), btn("Load my data again", (e) => load(e, s.setup_id, "Load my data again"), { class: "btn--main" })]];
    if (n?.down) return ["now", [h("div", { class: "note note--ask" }, h("p", {}, n.down + " Your files are kept here, so nothing has to be added again.")), btn("Try again", () => Co.refresh())]];
    const mine = n?.space_id === s.space_id, b = n?.building || {}, ready = mine && rows(n.tiles).some((t) => t.status === "ok"), again = mine && !!b.why;
    if (mine && b.running) return ["now", [Co.buildLine(b, Co.refresh), h("p", { class: "mute" }, "This takes a few minutes. You can leave this page or ask a question now.")]];
    if (ready) return ["done", h("div", { class: "acts" }, Co.link("See your numbers", "#/numbers", "btn"), btn("Bring in your customers", () => Co.act(Co.bringIn)))];
    return ["now", [again ? Co.whyNot(b) : h("p", { class: "mute" }, "Sales, money owed, best customers and more, worked out from what you loaded."), btn(again ? "Try again" : "Work out my numbers", () => Co.act(async () => { await use(s.space_id); await Co.refresh(); }), { class: "btn--main" })]];
  }

  Co.page("setup", { title: "Set up", icon: "setup", async render(el, r) {
    const id = r.id || kept.get(); let s = null;
    if (id) { try { s = await api("/gather/" + encodeURIComponent(id)); } catch (e) { if (e.status !== 404) throw e; kept.set(""); } }
    if (s) { kept.set(id); if (!r.id) history.replaceState(null, "", "#/setup/" + encodeURIComponent(id)); }
    Co.add(el, [Co.head("Set up", "From files in different places to your first answer. You can stop and come back at any step.", s && btn("Start another", () => { kept.set(""); sending.clear(); Co.go("setup"); }))]);
    const steps = h("ol", { class: "stepper" }), sources = s?.sources || [], qs = s ? questions(s) : [], working = [...sending.values()].includes("sending"), loaded = !!s && loadedYet(s), some = sources.some((x) => (x.tables || []).some((t) => t.rows > 0)), can = some && !working && !qs.length; el.append(steps);
    if (!s) {
      const old = rows(await api("/gather").catch(() => [])).slice(0, 5);
      const name = h("input", { name: "company", required: true, maxlength: "120", "aria-label": "Company name", placeholder: "Company name", autocomplete: "organization" });
      steps.append(step(1, "What is your company called?", "now", h("form", { class: "quick", onsubmit: (e) => { e.preventDefault(); const b = e.submitter; if (b) b.disabled = true; Co.act(async () => { const x = await api("/gather/start", { json: { company: name.value.trim() } }); kept.set(x.setup_id); Co.go("setup/" + encodeURIComponent(x.setup_id)); }).finally(() => { if (b) b.disabled = false; }); } }, name, h("button", { type: "submit", class: "btn btn--main" }, "Continue")), old.length > 0 && h("p", { class: "mute" }, "Or carry on with ", old.map((o, i) => [i ? ", " : "", Co.link(o.company, "#/setup/" + id_(o.setup_id))]), ".")),
        step(2, "Add what you have", "later"), step(3, "Check what was found", "later"), step(4, "Load it", "later"), step(5, "Work out your numbers", "later"), step(6, "Ask your first question", "later")); return;
    }
    const [online, brand, figures] = await Promise.all([api("/gather/services").then((x) => rows(x, "services"), () => []), api("/outputs/brand").catch(() => null), loaded ? api("/company/numbers").catch((e) => ({ [e.status === 404 ? "lost" : "down"]: e.status === 409 ? "" : e.message })) : null]);
    steps.append(step(1, s.company || "Your company", "done"));
    steps.append(step(2, "Add what you have", sources.length ? "done" : "now", drop(id, !sources.length), connected(id, s, online), services(id, online, s.can_keep), [...sending].map(([n, st]) => h("p", { class: st === "sending" ? "live" : "note note--bad" }, st === "sending" ? `Adding ${n}` : `${n} was not added. ${st}`))));
    steps.append(step(3, "Check what was found", !sources.length ? "later" : can || loaded ? "done" : "now", !sources.length ? h("p", { class: "mute" }, "Each file shows here with how many rows were kept, how many were skipped, and why.") : [qs.map((q) => dateQuestion(id, q)), sources.map((x) => source(id, x)),
      (s.links || []).length > 0 && h("div", { class: "links" }, h("h3", {}, "How your tables fit together"), h("ul", { class: "plainlist" }, s.links.map((l) => h("li", {}, h("b", {}, l.from), " matches ", h("b", {}, l.to), h("span", { class: "mute" }, `, ${Math.round(l.match_pct)}% found`)))) ),
      rows(s.notes).length > 0 && h("div", { class: "links" }, h("h3", {}, "What was put right for you"), h("ul", { class: "plainlist" }, s.notes.map((n) => h("li", {}, n)))),
      rows(s.same_name).length > 0 && h("div", { class: "links" }, h("h3", {}, "These may be the same"), h("p", { class: "mute small" }, "Nothing was joined. If they are one, use the same spelling in your files."), h("ul", { class: "plainlist" }, s.same_name.slice(0, 8).map((x) => h("li", {}, h("b", {}, x.a), " and ", h("b", {}, x.b)))))]));
    steps.append(step(4, "Load it", loaded ? "done" : can ? "now" : "later", loaded ? receipt(s) : [h("p", { class: "mute" }, qs.length ? "Answer the date question above first." : working ? "Wait until every file has been added." : can ? "Skipped rows stay out. Your own files are not changed." : "This opens when at least one file with a table has been read."), can && btn("Load my data", (e) => load(e, id, "Load my data"), { class: "btn--main" })]));
    const [state, body] = loaded ? numbersStep(s, figures) : ["later", null]; steps.append(step(5, "Work out your numbers", state, body));
    const ask = h("input", { "data-k": "ask", "aria-label": "Your question", placeholder: "Your question", maxlength: "500" });
    steps.append(step(6, "Ask your first question", loaded ? "now" : "later", loaded && [h("form", { class: "quick", onsubmit: (e) => { e.preventDefault(); if (ask.value.trim()) Co.askHelper(ask.value.trim()); } }, ask, h("button", { type: "submit", class: "btn btn--main" }, "Ask a helper")), h("div", { class: "acts" }, (figures?.space_id === s.space_id && figures?.template?.id === "service" ? [["work_by_week", "What did we finish last week?"], ["stuck_reviews", "Which reviews are stuck?"], ["open_work", "How much work is open?"], ["spending_by_month", "What did we spend last month?"]].filter(([t]) => (figures.tiles || []).some((x) => x.id === t && x.status === "ok")).map(([, q]) => q) : ["What were sales last month?", "Who are my best customers?", "Who owes me money?"]).map((q) => btn(q, () => Co.askHelper(q), { class: "btn--small" })))]));
    if (brand) { const set = !!(brand.name || brand.logo || brand.colors?.length); steps.append(step(7, "Your look on slides (optional)", set ? "done" : "later", h("details", { class: "steps" }, h("summary", {}, set ? "Change the name, colours or logo" : "Add your name, colours and logo"), brandForm(brand, s.company)))); }
  } });
})();

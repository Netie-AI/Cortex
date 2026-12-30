"use strict";
/* Billing check: the files of a month, what they mean, and then the money with every row behind it.
   The server does all the counting (billing.py); this page shows it. Text from a file only ever goes in as text. */
(() => {
  const { h, btn, api } = Co, enc = encodeURIComponent;
  Object.assign(Look.ICONS, { billing: "M6 3.500h12v17l-2-1.500-2 1.500-2-1.500-2 1.500-2-1.500-2 1.500zM9 8h6M9 11.500h6M9 15h3" });
  const rm = (v) => Co.money(v, "MYR"), many = Co.some;
  let D = null, root = null, month = "", kind = "", most = 50, typing = false, client = "", open = "", editing = false, busy = "", problems = [], rows = {};

  const load = async () => { D = await api("/billing" + Co.qs({ month })); };
  const draw = () => { if (!root?.isConnected) return; const y = document.getElementById("page").scrollTop; const kids = D.files.length === 0 ? empty() : D.result && !editing ? results() : check(); root.replaceChildren(); Co.add(root, kids); document.getElementById("page").scrollTop = y; };
  const redo = async () => { await load(); draw(); };

  /* ---- adding files ---- */
  async function add(files) {
    if (!files.length || busy) return;
    problems = []; let done = 0;
    for (const f of files) {
      busy = `Reading ${f.name}`; done++; draw();
      try { const got = await api("/billing/files?name=" + enc(f.name), { method: "POST", body: f, headers: { "content-type": "application/octet-stream" } }); if (got.note) problems.push(got.note); }
      catch (e) { problems.push(e.message); }
    }
    busy = ""; open = ""; rows = {}; editing = false; await Co.act(redo);
  }
  const picker = () => h("input", { type: "file", id: "bcPick", class: "sr", multiple: true, accept: ".xlsx,.xlsm,.csv", onchange: (e) => add([...e.target.files]) });
  const addButton = (text, cls) => D.can_change && btn(text, () => document.getElementById("bcPick").click(), { class: cls });
  const said = () => [busy && h("p", { class: "bc-busy", role: "status" }, busy + ". A large file takes a little while."), problems.length > 0 && h("ul", { class: "bc-problems", role: "alert" }, problems.map((p) => h("li", {}, p)))];

  const WANTED = [["Attendance", "A monthly grid for each site, or a list of days worked", "needed"], ["Invoices", "Yours to your clients, or the ones you pay. Site, quantity, price, amount", "needed"], ["Contract rates", "Site, guards a shift and hours, or people, and the price", "if you have it"], ["Penalty list", "Date, site, what happened, amount", "if you have one"], ["Subcontractor bills", "Vendor, bill number, site, hours, rate, amount", "if you have them"], ["Pay list", "Worker, period, hours paid", "if you have it"]];
  const empty = () => [Co.head("Billing check"), picker(), h("p", { class: "bc-said" }, "Check a month of guard or cleaning bills against the attendance."),
    h("p", { class: "mute bc-intro" }, "One month of files, Excel or CSV. If you send the bills, you see what was worked and never billed. If you pay them, what not to pay. Every figure shows its rows, and no AI works out any figure."),
    said(), D.can_change && h("section", { class: "bc-side", "aria-label": "Do you send the bills or pay them?" }, Object.entries(D.sides).map(([k, v]) => btn(v, () => setSide(k), { "aria-pressed": String(D.side_said && D.side === k) }))),
    h("div", { class: "bc-drop" }, h("p", {}, h("b", {}, "Drop the month's files here")), h("div", { class: "acts" }, addButton("Choose files", "btn--main"), D.can_change && btn("Try it with a made-up company", () => tryIt("head"))), D.can_change && h("p", { class: "mute bc-other" }, "It is a guard and cleaning firm that sends the bills.", h("button", { type: "button", class: "plain", onclick: () => tryIt("pay") }, "Try a building manager who pays them"), h("button", { type: "button", class: "plain", onclick: () => tryIt("hour") }, "Try a firm charged by the hour"))),
    h("ul", { class: "bc-want" }, WANTED.map(([a, b, c]) => h("li", {}, h("b", {}, a), h("span", { class: "mute" }, b), h("small", { class: c === "needed" ? "bc-need" : "mute" }, c))))];

  const setSide = (side) => Co.act(async () => { D = await api("/billing/setting", { json: { side } }); draw(); });
  const tryIt = (kind_) => Co.act(async () => { busy = "Making a month of files"; draw(); try { D = await api("/billing/try", { json: { kind: kind_ } }); month = client = open = kind = ""; rows = {}; problems = []; } finally { busy = ""; } draw(); });

  /* ---- what was read, and what the person confirms ---- */
  const listed = (names) => names.length > 3 ? `${names.slice(0, 2).join("; ")} and ${names.length - 2} more` : names.join("; ");
  const basisSelect = (value, id, first) => h("select", { class: "input bc-kind", id }, first && h("option", { value: "" }, first), Object.entries(D.bases).map(([k, v]) => h("option", { value: k, selected: value === k }, v)));
  /* One building can have two ways: guards by the shift and cleaners by the month. So the answer is per line, and lines with the same answer stand together. */
  function charging(picked) {
    const groups = [...D.basis].sort((a, b) => (a.sure || a.chosen ? 1 : 0) - (b.sure || b.chosen ? 1 : 0));
    return groups.length > 0 && h("section", { class: "part bc-basis" }, h("h2", {}, "How is it charged?"), groups.map((g, i) => {
      const el = basisSelect(g.chosen || g.guess, "bcBasis" + i), ask = !g.sure && !g.chosen, each = g.lines.length > 1 ? g.lines.slice(0, 80).map((l, n) => ({ key: l.key, name: l.name, el: basisSelect("", `bcBasis${i}x${n}`, "As above") })) : [];
      picked.push({ keys: g.keys, el, each });
      const body = [h("label", { for: "bcBasis" + i, class: "bc-basis__who" }, ask ? g.sites.slice(0, 8).join("; ") + (g.sites.length > 8 ? ` and ${g.sites.length - 8} more` : "") : listed(g.sites)), el, h("p", { class: "mute" }, g.why),
        each.length > 0 && h("details", { class: "bc-cols" }, h("summary", {}, "Not the same for all of them? Choose for each"), each.map((l, n) => h("div", { class: "bc-each" }, h("label", { for: `bcBasis${i}x${n}` }, l.name), l.el)))];
      return ask ? h("div", { class: "bc-question" }, h("p", {}, h("b", {}, `We think it is "${D.bases[g.guess].toLowerCase()}". Is that right?`)), body)
        : h("details", { class: "bc-cols" }, h("summary", {}, `${D.bases[g.chosen || g.guess]}: ${listed(g.sites)}`), body);
    }));
  }
  const unread = (s) => s.unread?.count > 0 && h("div", { class: "bc-problems", "data-unread": "" }, h("p", {}, h("b", {}, `${s.unread.count.toLocaleString("en-GB")} of ${many(s.unread.of, "row")} could not be read.`)), h("ul", {}, s.unread.why.map((w) => h("li", {}, `${w.why}. ${many(w.count, "row")}, such as row ${w.row}: ${w.example}`))));
  function check() {
    const picks = [], names = [], charged = [], marks = []; let all = false;
    const sheetBox = (f, s) => {
      const columns = s.columns.map((c, i) => [i, s.example[i] ? `${c} (such as ${s.example[i]})`.slice(0, 60) : c]), pick = { file: f.id, sheet: s.sheet, kind: s.kind, selects: {} }; picks.push(pick);
      if (s.grid?.people) { pick.fixed = s.map; const g = s.grid, sel = h("select", { class: "input bc-kind", "aria-label": `What ${f.name} ${s.sheet} is`, onchange: (e) => { pick.kind = e.target.value; } }, h("option", { value: "" }, "Do not use this sheet"), h("option", { value: "attendance", selected: s.kind === "attendance" }, D.kinds.attendance.label));
        return h("div", { class: "bc-sheet bc-sheet__top" }, h("span", { class: "mute" }, `${g.site || s.sheet}: ${many(g.people, "person", "people")}, ${g.month || "month not written"}`), sel); }
      if (s.ask) pick.kind = "?";
      const list = h("div", { class: "bc-map" }), open_ = s.ask || s.missing.length > 0 || s.unsure.length > 0;
      const fields = () => { pick.selects = {}; const same = pick.kind === s.kind, map = same ? s.map : s.guesses[pick.kind] || {}, open = same ? s.missing : null; list.replaceChildren(...(D.kinds[pick.kind]?.fields || []).map(([k, label, need]) => { const id = `bc-${f.id}-${picks.indexOf(pick)}-${k}`, ask = same && s.unsure.includes(k), el = h("select", { id, class: "input" }, h("option", { value: "" }, ask ? "Which one? Choose" : need ? "Choose a column" : "Not in this file"), columns.map(([i, t]) => h("option", { value: i, selected: map[k] === i }, t))); pick.selects[k] = el; return h("div", { class: "field" + (ask || (open ? open.includes(k) : need && !(k in map)) ? " bc-ask" : "") }, h("label", { for: id }, label), el); })); };
      const kind = h("select", { class: "input bc-kind", "aria-label": `What ${f.name} ${s.sheet} is`, onchange: (e) => { pick.kind = e.target.value; fields(); more.open = true; } }, s.ask && h("option", { value: "?", selected: true }, "What is this? Choose"), h("option", { value: "" }, "Do not use this sheet"), Object.entries(D.kinds).map(([k, v]) => h("option", { value: k, selected: s.kind === k }, v.label)));
      const more = h("details", { class: "bc-cols", open: open_ }, h("summary", {}, s.ask || s.unsure.length || s.missing.length ? "Some columns need your choice" : "Which column is what"), s.ask && h("p", { class: "mute" }, "These headings are new here. Say what the sheet is, then which column is which."), list); fields();
      return h("div", { class: "bc-sheet" + (s.ask ? " bc-question" : "") }, h("div", { class: "bc-sheet__top" }, h("span", { class: "mute" }, `Sheet ${s.sheet}, ${many(s.rows, "row")}, headings in row ${s.header_row}`), kind), unread(s), more);
    };
    const files = D.files.map((f) => h("section", { class: "bc-file" }, h("div", { class: "bc-file__top" }, h("h3", {}, f.name), D.can_change && btn("Remove", () => Co.act(async () => { D = await api("/billing/files/" + f.id, { method: "DELETE" }); draw(); }), { class: "btn--quiet", "aria-label": "Remove " + f.name })), f.sheets.map((s) => sheetBox(f, s))));
    const asks = D.asks.map((a) => { const box = h("input", { type: "checkbox", class: "check", checked: a.join }); names.push({ ...a, box }); return h("label", { class: "bc-name" }, box, h("span", {}, h("b", {}, a.names.map((n) => `"${n}"`).join(" and ")), h("small", { class: "mute" }, a.join ? `Tick: these are one ${a.word}, called ${a.to}.` : `These look alike. Tick only if they are one ${a.word}.`))); });
    const rule = D.asks_date && h("select", { class: "input bc-kind", id: "bcRule" }, h("option", { value: "before", selected: D.date_rule !== "same" }, "The month before its date (dated up to the 15th)"), h("option", { value: "same", selected: D.date_rule === "same" }, "The month it is dated in"));
    const missing = ["attendance", "invoices"].filter((k) => !D.files.some((f) => f.sheets.some((s) => s.kind === k))).map((k) => D.kinds[k].label.toLowerCase());
    const side = h("select", { class: "input bc-kind", id: "bcSide", onchange: (e) => e.target.value && setSide(e.target.value) }, !D.side && h("option", { value: "" }, "Choose one"), Object.entries(D.sides).map(([k, v]) => h("option", { value: k, selected: D.side === k }, v)));
    const unknown = D.codes.length > 0 && h("section", { class: "part bc-question" }, h("h2", {}, "What do these attendance marks mean?"), D.codes.map((c, i) => { const el = h("select", { class: "input bc-kind", id: "bcCode" + i }, h("option", { value: "" }, "Choose"), Object.entries(D.meanings).map(([k, v]) => h("option", { value: k }, v))); marks.push({ code: c.code, el }); return h("div", { class: "bc-code" }, h("label", { for: "bcCode" + i }, h("b", {}, c.code), h("small", { class: "mute" }, ` ${many(c.count, "time")}, first in ${c.example}`)), el); }));
    const go = () => Co.act(async () => {
      if (!side.value) { problems = ["Say first whether you send these bills or pay them."]; draw(); document.getElementById("bcSide")?.focus(); return; }
      const body = { side: side.value, sheets: picks.map((p) => ({ file: p.file, sheet: p.sheet, kind: p.kind, map: p.fixed || Object.fromEntries(Object.entries(p.selects).filter(([, el]) => el.value !== "").map(([k, el]) => [k, Number(el.value)])) })), basis: Object.fromEntries(charged.flatMap((c) => c.keys.map((k) => [k, c.each.find((l) => l.key === k)?.el.value || c.el.value]))), codes: Object.fromEntries(marks.filter((m) => m.el.value).map((m) => [m.code, m.el.value])), names: names.map((n) => ({ kind: n.kind, names: n.names, to: n.to, near: n.near, join: n.box.checked })), date_rule: rule ? rule.value : undefined, one_place: all || undefined };
      busy = "Checking the month"; problems = []; draw(); try { D = await api("/billing/confirm", { json: body }); editing = false; month = client = open = ""; rows = {}; } catch (e) { problems = [e.message]; await load(); } finally { busy = ""; } draw();
    });
    return [Co.head("Billing check", null, addButton("Add more files"), startAgain()), picker(), h("p", { class: "bc-said" }, "Is this what your files mean?"), said(),
      h("section", { class: "part" }, h("h2", {}, h("label", { for: "bcSide" }, "Do you send these bills, or pay them?")), side, !D.side_said && D.side && h("p", { class: "mute" }, D.side === "pay" ? "We think so, because your files name a contractor. Change it if it is not right." : "We think so, because your files name a client. Change it if it is not right.")),
      charging(charged), unknown, files, asks.length > 0 && h("section", { class: "part" }, h("h2", {}, "Names written differently"), h("p", { class: "mute part__note" }, "Nothing is joined unless it is ticked. Your answer is remembered next month."), asks),
      D.remembered > 0 && h("p", { class: "mute" }, `${many(D.remembered, "name")} remembered from before. `, D.can_change && h("button", { type: "button", class: "plain", onclick: () => Co.act(async () => { D = await api("/billing/names", { method: "DELETE" }); draw(); }) }, "Forget them and ask again")),
      D.can_change && D.files.some((f) => f.sheets.some((s) => s.missing.includes("site"))) && h("section", { class: "part bc-question", "data-one-place": "" }, h("p", {}, h("b", {}, "Some of these files do not say which building they are for.")), h("p", { class: "mute" }, "Choose the column above, or say that all of it is one place."), h("div", { class: "acts" }, btn("It is all one place", () => { all = true; go(); }))),
      rule && h("section", { class: "part" }, h("h2", {}, h("label", { for: "bcRule" }, "A line with only a date is for")), rule),
      D.skipped.length > 0 && h("ul", { class: "mute bc-notes" }, D.skipped.map((t) => h("li", {}, t))),
      missing.length > 0 && h("p", { class: "bc-problems" }, `The ${missing.map((m) => m.startsWith("attendance") ? "attendance" : "invoices").join(" file and the ")} file ${missing.length > 1 ? "are" : "is"} missing. Add ${missing.length > 1 ? "them" : "it"}, then check again.`),
      D.can_change && h("div", { class: "acts bc-go" }, btn("Check the month", go, { class: "btn--main", disabled: !!busy }), D.result && btn("Back to the result", () => { editing = false; draw(); }))];
  }
  const startAgain = () => D.can_change && btn("Start again", () => Co.act(async () => { D = await api("/billing", { method: "DELETE" }); month = client = open = ""; rows = {}; problems = []; editing = false; draw(); }), { class: "btn--quiet" });

  /* ---- the result ---- */
  async function download(path, fallback, opt) {
    const res = await api(path, opt), name = /filename\*=UTF-8''([^;]+)/.exec(res.headers.get("content-disposition") || ""), a = h("a", { href: URL.createObjectURL(await res.blob()), download: name ? decodeURIComponent(name[1]) : fallback });
    document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 30000);
  }
  function results() {
    const R = D.result, all = R.findings, ofClient = client ? all.filter((f) => f.client === client) : all, t = R.totals;
    const kinds = [...new Map(ofClient.map((f) => [f.check, f.title]))].sort((a, b) => a[0] - b[0]); if (kind && !kinds.some(([k]) => k === kind)) kind = "";
    const shown = kind ? ofClient.filter((f) => f.check === kind) : ofClient;
    const chip = (k, label, n) => h("button", { type: "button", class: "bc-chip", "aria-pressed": String(kind === k), onclick: () => { kind = k; most = 50; open = ""; draw(); } }, label, " ", h("b", {}, n.toLocaleString("en-GB")));
    const sums = R.side === "pay" ? [["Do not pay yet, or ask for it back", t.back, "Billed for work or people the attendance does not show, or above the contract", "is-back"], ["Billed below the contract", t.bill, "They may send a further bill for this", "is-bill"], ["Also hold", t.hold, "Charged without work behind it", "is-hold"]]
      : [["You can bill", t.bill, "Work done that is not on an invoice", "is-bill"], ["You may have to give back", t.back, "Billed more than the work or the price", "is-back"], ["Hold from subcontractors", t.hold, "Charged without work or price behind it", "is-hold"]];
    const big = sums.find(([, v]) => Number(v)) || sums[0], none = !sums.some(([, v]) => Number(v)), stopped = R.stops.length > 0 && none && !all.length, unsaid = none && R.checked !== "all"; /* RM 0 is only shown when everything was compared */
    const card = ([label, value, note, cls], large) => h("div", { class: `bc-total ${cls}${large ? " is-big" : ""}` }, h("h2", {}, label), h("p", { class: "bc-total__v" }, rm(value)), large && !R.headline && h("p", { class: "mute" }, note));
    const last = R.last && R.side !== "pay" && `${R.last.month_name}: you could bill ${rm(R.last.totals.bill)}, ${R.month_name}: ${rm(t.bill)}.`;
    return [Co.head("Billing check", null, addButton("Add files"), startAgain()), picker(), said(),
      D.made_up && h("p", { class: "bc-made" }, h("b", {}, "A made-up company. "), "No name or figure here is real. Its names that were written two ways were joined, as you would with a tick."),
      R.months.length > 1 && h("div", { class: "bc-months", role: "group", "aria-label": "Month" }, R.months.map(([m, n]) => btn(n, () => Co.act(async () => { month = m; client = open = ""; await redo(); }), { "aria-pressed": String(m === R.month) }))),
      R.stops.length > 0 && stops(R),
      !stopped && !unsaid && h("div", { class: "bc-hero" }, card(big, true)),
      h("p", { class: "bc-said", "data-headline": "" }, R.headline),
      !none && R.checked !== "all" && h("p", { class: "bc-sub" }, R.no_prices && !R.unplaced.length && !R.unchecked.length ? "No price was checked, because there is no contract price list." : "This is not the whole month: some of it could not be checked. See below what and why."),
      cannot(R),
      !stopped && h("div", { class: "bc-totals" }, sums.filter((s) => s !== big && Number(s[1])).map((s) => card(s))),
      asks_(R),
      unpriced(R),
      Number(R.look_money) > 0 && h("p", { class: "bc-sub" }, `${rm(R.look_money)} of what you can bill is marked "please look". Read those before you send anything.`),
      !stopped && sums.filter(([, v]) => Number(v)).length > 1 && h("p", { class: "mute" }, "These are never set against each other."), !stopped && last && h("p", { class: "mute" }, last),
      R.sst.map((x) => h("p", { class: "bc-sst" }, `SST${x.client ? ", " + x.client : ""}: ${rm(x.amount)}. ${x.inside ? "It was inside the invoice amounts, so it was taken out before comparing." : "It is on its own line and is in no figure here."}`)),
      h("div", { class: "acts bc-do" }, !stopped && btn("Download Excel", () => Co.act(() => download("/billing/excel" + Co.qs({ month: R.month }), "billing check.xlsx")), { class: "btn--main" }), !stopped && D.slides && D.can_change && btn("Make slides", () => Co.act(async () => { Co.said("Making the slides"); await download("/billing/slides" + Co.qs({ month: R.month }), "billing check.pptx", { method: "POST" }); })), D.can_change && btn("Columns and names", () => { editing = true; draw(); })),
      R.clients.length > 1 && h("div", { class: "bc-filter" }, h("label", { for: "bcClient" }, R.side === "pay" ? "Firm" : "Client"), h("select", { id: "bcClient", class: "input", onchange: (e) => { client = e.target.value; open = ""; most = 50; draw(); } }, h("option", { value: "" }, R.side === "pay" ? "All firms" : "All clients"), R.clients.map((c) => h("option", { value: c, selected: c === client }, c)))),
      all.length > 0 && h("h2", { class: "bc-h" }, many(shown.length, "finding"), h("small", { class: "mute" }, " largest first")),
      kinds.length > 1 && h("div", { class: "bc-chips", role: "group", "aria-label": "Kind of finding" }, chip("", "All", ofClient.length), kinds.map(([k, n]) => chip(k, n, ofClient.filter((f) => f.check === k).length))),
      h("ul", { class: "bc-list" }, shown.slice(0, most).map(finding)),
      shown.length > most && btn(`Show more (${(shown.length - most).toLocaleString("en-GB")} left)`, () => { most += 50; draw(); }, { class: "bc-showmore" }),
      R.not_done.length > 0 && h("section", { class: "part" }, h("h2", {}, "Not checked"), h("ul", { class: "bc-notes" }, R.not_done.map((n) => h("li", {}, n)))),
      D.not_read_count > 0 && h("details", { class: "bc-more" }, h("summary", {}, `${many(D.not_read_count, "row")} could not be read`), h("ul", { class: "bc-notes" }, D.not_read.map((b) => h("li", {}, `${b.file}, sheet ${b.sheet}, row ${b.row}: ${b.why}`)))),
      R.outside.length > 0 && h("details", { class: "bc-more" }, h("summary", {}, `${many(R.outside.length, "line")} for another month, not compared`), h("ul", { class: "bc-notes" }, R.outside.map((b) => h("li", {}, `${b.file}, sheet ${b.sheet}, row ${b.row}: ${b.why}`)))),
      D.skipped.length > 0 && h("details", { class: "bc-more" }, h("summary", {}, "Left out of the files"), h("ul", { class: "bc-notes" }, D.skipped.map((n) => h("li", {}, n))))];
  }

  /* What has no place and what was not compared, said before the findings and never as a figure. */
  const cannot = (R) => [R.unplaced.length > 0 && h("section", { class: "bc-cannot", "aria-label": "Could not place" }, h("h2", {}, `Could not place ${many(R.unplaced.length, "line")} of the bills`), h("p", { class: "mute" }, "Nothing is worked out for what stands here, and while it is here this page does not say that a service was not billed. Write the building and the service in the line, or add a column for each, and add the file again."),
      h("ul", {}, R.unplaced.slice(0, 40).map((u) => h("li", {}, h("b", {}, u.text), " ", h("span", { class: "bc-cannot__m" }, rm(u.amount)), h("small", { class: "mute" }, `${u.site ? u.site + ". " : ""}${u.why} ${u.file}, row ${u.row}.`)))), R.unplaced.length > 40 && h("p", { class: "mute" }, `And ${R.unplaced.length - 40} more. The Excel file has all of them.`)),
    R.unchecked.length > 0 && h("section", { class: "bc-cannot", "aria-label": "Could not check" }, h("h2", {}, "Could not check"), h("ul", {}, R.unchecked.slice(0, 40).map((u) => h("li", {}, h("b", {}, u.what), h("small", { class: "mute" }, u.why)))), R.unchecked.length > 40 && h("p", { class: "mute" }, `And ${R.unchecked.length - 40} more. The Excel file has all of them.`))];
  const setting = (body) => Co.act(async () => { D = await api("/billing/setting" + Co.qs({ month: D.result.month }), { json: body }); open = ""; rows = {}; draw(); });
  /* Work and invoices too far apart: no money is shown, the question is. */
  function stops(R) {
    const keys = R.stops.flatMap((s) => s.keys), who = [...new Set(R.stops.map((s) => s.client || s.sites.join(", ")))], why = R.stops.filter((s) => s.why).map((s) => `${s.sites.join(", ")}: ${s.why}`);
    return h("section", { class: "bc-question bc-stop", role: "alert" }, h("p", {}, h("b", {}, "These numbers cannot both be right. Is the price per hour, per shift or per month?")), h("p", { class: "mute" }, why.length ? why.join(" ") : `${listed(who)}: the work and the invoices are more than five times apart, so no money is shown for ${who.length > 1 ? "them" : "it"}.`),
      D.can_change && h("div", { class: "acts" }, Object.entries(D.bases).map(([k, v]) => btn(v, () => setting({ keys, basis: k }), { "aria-pressed": String(R.stops.every((s) => s.basis === k)) }))),
      h("p", { class: "mute" }, "If the price is right, check that the invoice file and the attendance are for the same month and are complete."));
  }
  function asks_(R) {
    if (!D.can_change) return null;
    const value = h("input", { class: "input", id: "bcDeduct", inputmode: "decimal", value: R.no_prices || R.side === "pay" ? "" : R.ask_deduct[0]?.value || "" });
    return [R.no_date.map((n) => { const wanted = R.months.length ? R.months : [[R.month, R.month_name]], none = n.month === "none"; /* a guess about a month is said, and one press puts it right */
      return h("div", { class: "bc-question", "data-no-date": n.place }, h("p", {}, h("b", {}, `${many(n.lines, "bill line")} in ${n.file}, sheet ${n.sheet}, ${n.lines === 1 ? "has" : "have"} no date.`)), h("p", { class: "mute" }, none ? "You said they are for another month, so they were not compared." : `We took ${n.lines === 1 ? "it" : "them"} as ${n.month_name}. If that is not right, say so here.`),
        h("div", { class: "acts" }, wanted.map(([m, name]) => btn(name, () => setting({ undated: { [n.place]: m } }), { "aria-pressed": String(n.month === m) })), btn("Another month", () => setting({ undated: { [n.place]: "none" } }), { "aria-pressed": String(none) }))); }),
      R.ask_deduct.length > 0 && h("form", { class: "bc-question", onsubmit: (e) => { e.preventDefault(); setting({ deduct: value.value }); } }, h("label", { for: "bcDeduct" }, h("b", {}, "What do you take off for one missed shift?")), h("p", { class: "mute" }, R.no_prices || R.side === "pay" ? (R.no_prices ? "There is no contract price list" : "Your contract file does not say") + ", so it is in no figure. Type the amount from your contract, or leave it." : "Your contract file does not say. We assumed the monthly price divided by the days in the month."), h("div", { class: "acts" }, value, h("button", { type: "submit", class: "btn" }, "Use this amount"))),
      R.ask_leave && h("div", { class: "bc-question" }, h("p", {}, h("b", {}, "When someone is on leave or sick and nobody stands in, do you take money off?")), h("div", { class: "acts" }, btn("Yes, take it off", () => setting({ leave: "yes" })), btn("No, only for absent", () => setting({ leave: "no" })))),
      R.ask_days && h("div", { class: "bc-question" }, h("p", {}, h("b", {}, "How many days is a month in your guard contract?")), h("p", { class: "mute" }, "The files do not say. We used the days of this month. That is our assumption."), h("div", { class: "acts" }, btn("30.5 days, the average", () => setting({ days: "30.5" })), btn("The days of each month", () => setting({ days: "real" }))))];
  }

  /* Hours with no agreed rate have no money, so they are said at the top, and the person may type the rate there. */
  function unpriced(R) {
    const u = R.unpriced, typed = D.typed, send = (body) => Co.act(async () => { D = await api("/billing/rate" + Co.qs({ month: R.month }), { json: body }); open = ""; rows = {}; draw(); });
    const hours = u.reduce((n, x) => n + Number(x.hours), 0), sites = new Set(u.map((x) => x.site)).size;
    return [u.length > 0 && h("div", { class: "bc-unpriced" }, h("p", {}, h("b", {}, `Plus ${hours.toLocaleString("en-GB")} hours at ${many(sites, "site")} ${sites === 1 ? "that has" : "that have"} no agreed rate.`), " They are in none of the sums. ", D.can_change && !typing && h("button", { type: "button", class: "plain", onclick: () => { typing = true; draw(); } }, "Type the rate")),
      typing && D.can_change && u.map((x, i) => { const rate = h("input", { class: "input", id: "bcRate" + i, inputmode: "decimal", placeholder: "14.50" }), ot = h("input", { class: "input", id: "bcOt" + i, inputmode: "decimal", placeholder: "1.5" });
        return h("form", { class: "bc-rate", onsubmit: (e) => { e.preventDefault(); send({ site: x.site, role: x.role, rate: rate.value, ot: ot.value }); } }, h("p", {}, `${x.site}, ${x.role}: ${Number(x.hours).toLocaleString("en-GB")} hours`), h("div", { class: "field" }, h("label", { for: "bcRate" + i }, "Rate per hour, RM"), rate), h("div", { class: "field" }, h("label", { for: "bcOt" + i }, "Overtime: rate or times"), ot), h("button", { type: "submit", class: "btn" }, "Price these hours")); })),
      typed.length > 0 && h("ul", { class: "bc-typed" }, typed.map((x) => h("li", {}, `Rate typed by ${x.by}: ${x.site}, ${x.role}, ${rm(x.rate)} an hour${x.ot_rate ? `, overtime ${rm(x.ot_rate)}` : ""}. `, D.can_change && h("button", { type: "button", class: "plain", onclick: () => send({ site: x.site, role: x.role, rate: "", ot: "" }) }, "Take it away"))))];
  }

  const DID = { agree: "Agreed", no: "Not a problem", later: "Later" };
  function finding(f) {
    const is = open === f.id, money = Number(f.money) ? rm(f.money) : f.unpaid ? `${Number(f.unpaid).toLocaleString("en-GB")} ${Number(f.unpaid) === 1 ? "hour" : "hours"}` : "No amount";
    const head = h("button", { type: "button", class: "bc-row", "aria-expanded": String(is), onclick: () => toggle(f.id) },
      h("span", { class: "bc-row__m" + (Number(f.money) || f.unpaid ? "" : " mute") }, money, f.unpaid && h("small", {}, "not paid"), Number(f.money) > 0 && h("small", {}, (D.result.side === "pay" ? { bill: "below contract", back: "do not pay", hold: "to hold" } : { bill: "to bill", back: "to give back", hold: "to hold" })[f.bucket] || "in no total")),
      h("span", { class: "bc-row__t" }, f.text, h("span", { class: "bc-tags" }, h("span", { class: "bc-tag" }, f.title), h("span", { class: "bc-tag " + (f.status === "sure" ? "is-sure" : "is-look") }, f.status === "sure" ? "Sure" : "Please look"), f.pair && h("span", { class: "bc-tag is-look" }, "Wrong client?"), f.typed && h("span", { class: "bc-tag" }, "Rate typed by a person"), f.answer && h("span", { class: "bc-tag is-said" }, DID[f.answer]))));
    return h("li", { class: "bc-item" + (f.answer === "no" ? " is-no" : ""), "data-id": f.id }, head, is && inside(f));
  }
  async function toggle(id) {
    open = open === id ? "" : id; draw();
    if (open && !rows[id]) await Co.act(async () => { rows[id] = await api("/billing/finding" + Co.qs({ id })); draw(); });
    root.querySelector(`[data-id="${CSS.escape(id)}"] .bc-row`)?.focus({ preventScroll: true });
  }
  function inside(f) {
    const d = rows[f.id], why = h("input", { class: "input", id: "bcWhy", maxlength: 300, placeholder: "Why is it not a problem?", "aria-label": "Why is it not a problem?", value: f.reason || "" });
    const no = h("div", { class: "bc-why", hidden: true }, why, btn("Save", () => answer(f, "no", why.value)));
    return h("div", { class: "bc-in" },
      f.why.length > 0 && h("ul", { class: "bc-look" }, f.why.map((w) => h("li", {}, w))),
      f.pair && h("div", { class: "acts bc-pair" }, btn("Show the other one", () => { kind = ""; client = ""; most = Math.max(most, D.result.findings.findIndex((x) => x.id === f.pair) + 1); open = ""; toggle(f.pair).then(() => root.querySelector(`[data-id="${CSS.escape(f.pair)}"]`)?.scrollIntoView({ block: "start" })); })),
      f.before && h("p", { class: "bc-before" }, f.before), f.reason && h("p", { class: "bc-before" }, "You said this is not a problem: " + f.reason),
      !d ? h("p", { class: "mute" }, "Fetching the rows") : [d.lines.length > 0 && f.bucket === "bill" && h("p", { class: "bc-lines" }, h("b", {}, D.result.side === "pay" ? "Below the contract: " : "To invoice: "), d.lines.map((l) => l.hours === null ? `${l.what} ${rm(l.amount)}` : `${Number(l.hours).toLocaleString("en-GB")} ${l.unit ? l.unit + (Math.abs(Number(l.hours)) === 1 ? "" : "s") + " " : ""}${l.what} at ${rm(l.rate)} is ${rm(l.amount)}`).join("; ")),
        h("div", { class: "bc-rows" }, d.rows.map((g) => h("section", { "aria-label": g.title }, h("h3", {}, g.title, h("small", { class: "mute" }, " " + many(g.count, "row"))), h("ol", { tabindex: 0 }, g.rows.map((r, i) => h("li", {}, (!i || r.file !== g.rows[i - 1].file) && h("small", { class: "mute" }, `${r.file}, sheet ${r.sheet}`), h("b", {}, `Row ${r.row}`), h("span", {}, r.cells.filter(([, v]) => ![f.role, f.client].includes(v)).map(([k, v]) => h("span", { class: "bc-cell" }, h("i", {}, k + " "), v)))))), g.count > g.rows.length && h("p", { class: "mute" }, `The first ${g.rows.length} are shown. The Excel file has all of them.`))))],
      D.can_change && [h("div", { class: "acts" }, btn("Agree", () => answer(f, f.answer === "agree" ? "" : "agree", ""), { "aria-pressed": String(f.answer === "agree") }), btn("Not a problem", () => { no.hidden = false; why.focus(); }, { "aria-pressed": String(f.answer === "no") }), btn("Later", () => answer(f, f.answer === "later" ? "" : "later", ""), { "aria-pressed": String(f.answer === "later") }), f.answer === "no" && btn("It is a problem after all", () => answer(f, "", ""), { class: "btn--quiet" })), no]);
  }
  const answer = (f, what, reason) => Co.act(async () => { D = await api("/billing/answer" + Co.qs({ month: D.result.month }), { json: { id: f.id, answer: what, reason } }); draw(); });

  Co.page("billing", { title: "Billing check", icon: "billing", async render(el) {
    root = el; await load(); if (!editing) problems = [];
    el.addEventListener("dragover", (e) => { if (D.can_change) { e.preventDefault(); el.classList.add("is-over"); } });
    el.addEventListener("dragleave", () => el.classList.remove("is-over"));
    el.addEventListener("drop", (e) => { e.preventDefault(); el.classList.remove("is-over"); if (D.can_change) add([...e.dataTransfer.files]); });
    const kids = D.files.length === 0 ? empty() : D.result && !editing ? results() : check(); Co.add(el, kids);
  } });
})();

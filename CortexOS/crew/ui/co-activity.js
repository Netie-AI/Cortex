"use strict";
/* Activity: who did what, what it cost, and proof that the log was not changed. */
(() => {
  const { h, btn, api, rows, entry, section } = Co;
  const VERB = { create: "Added", created: "Added", add: "Added", update: "Changed", updated: "Changed", patch: "Changed", delete: "Deleted", deleted: "Deleted", undo: "Undid", load: "Loaded", import: "Brought in", read: "Read", ask: "Asked", send: "Sent" };
  const KIND = { accounts: "customer", account: "customer", deals: "deal", deal: "deal", tasks: "task", task: "task", people: "person", person: "person", notes: "note", note: "note", projects: "project", project: "project" };
  /* Actions whose subject is an inner number, said in full instead. */
  const SAID = { "outputs.deck": "Made slides", "outputs.workbook": "Made a workbook", "outputs.forecast": "Worked out a forecast", "outputs.email_draft": "Wrote an email draft", "outputs.brand": "Changed the brand", "gather.start": "Started a set up", "gather.file": "Added a file to the set up", "gather.page": "Added a web page to the set up", "gather.service": "Brought in from an online service", "gather.answer": "Answered a date question", "gather.remove": "Took a file out of the set up", "gather.load": "Loaded the business data", "set price": "Set the AI price", "clear price": "Cleared the AI price" };
  const failed = (x) => /^(fail|error|denied|refused|not )/i.test(String(x.result || ""));
  /* "task.update" and "T-12" read as "Changed task T-12". */
  Co.didText = (x) => {
    const said = SAID[x.action]; if (said) return failed(x) ? "Not done: " + said.charAt(0).toLowerCase() + said.slice(1) : said;
    const words = String(x.action || "did something").split(/[._:\s]+/).filter(Boolean), v = words.findIndex((w) => VERB[w.toLowerCase()]), kinds = words.filter((_, i) => i !== v).map((w) => KIND[w] || w);
    const text = v >= 0 && words.length <= 3 ? [VERB[words[v].toLowerCase()], ...kinds].join(" ") : Co.sentence(x.action), subject = typeof x.subject === "string" ? x.subject.replace(/^(\w+):(?=.)/, (m, k) => KIND[k] ? "" : m) : "";
    const bad = failed(x); return [bad ? "Not done: " + text.charAt(0).toLowerCase() + text.slice(1) : text, subject].filter(Boolean).join(" ");
  };
  const DAYS = [["1", "Since yesterday"], ["7", "Last 7 days"], ["30", "Last 30 days"], ["90", "Last 90 days"]];
  const tokens = (r) => Number(r.tokens) || 0;

  function cost(c) {
    const by = rows(c, "by_helper", "helpers"), days = rows(c?.by_day), priced = rows(c?.price?.prices).length > 0, spent = (m) => m?.amount === null || m?.amount === undefined ? "Not known" : (Number(m.amount) < 1 && Number(m.amount) > 0 ? `${Co.SIGN[m.currency] || m.currency} ${Number(m.amount).toFixed(4)}` : Co.money(m.amount, m.currency)) + (m.complete ? "" : " or more"), max = Math.max(...days.map(tokens), 1), sum = by.reduce((n, r) => n + tokens(r), 0);
    return [by.length ? Co.table(["Helper", ...(priced ? [] : ["Requests"]), "Tokens", ...(priced ? ["Cost"] : [])], by.map((r) => [r.name, ...(priced ? [] : [Number(r.calls || 0).toLocaleString("en-GB")]), tokens(r).toLocaleString("en-GB"), ...(priced ? [spent(r.money)] : [])]), undefined, (c_) => c_ !== "Helper") : h("p", { class: "mute" }, "No helper has used the AI model in this time."),
      days.length > 1 && sum > 0 && h("div", { class: "cols" }, h("p", { class: "small mute" }, `Tokens each day, ${sum.toLocaleString("en-GB")} in all`), h("ul", { class: "cols__in", role: "list" }, days.map((d) => { const n = tokens(d), date = d.day ?? d.date, say = `${Co.niceDay(date)}: ${n.toLocaleString("en-GB")} tokens`; return h("li", { title: say, "aria-label": say }, h("i", { style: `height:${n / max * 100}%` })); })), h("p", { class: "cols__ends small mute" }, h("span", {}, Co.niceDay(days[0].day ?? days[0].date)), h("span", {}, Co.niceDay(days.at(-1).day ?? days.at(-1).date)))),
      h("p", { class: "mute small" }, "A token is a piece of a word. AI models are paid for by the token." + (priced ? " Money is an estimate from the price you set, not a bill." : " No price set, so no cost is shown.")), btn(priced ? "Change the price" : "Set a price", () => price(rows(c?.price?.prices).find((p) => p.model === "*") || rows(c?.price?.prices)[0]), { class: "btn--small" })];
  }
  const price = (p) => Co.form({ title: "What the AI model costs you", intro: "From your provider's price list, for one million tokens.", ok: "Save price", fields: [{ name: "in_per_million", label: "Tokens in", mode: "decimal", required: true, half: true, value: p?.in_per_million }, { name: "out_per_million", label: "Tokens out", mode: "decimal", required: true, half: true, value: p?.out_per_million }, { name: "currency", label: "Currency", options: [["USD", "US$ (USD)"], ["MYR", "RM (MYR)"], ["SGD", "S$ (SGD)"], ["EUR", "EUR"]], value: p?.currency || "USD" }],
    submit: async (f) => { if (Co.units(f.in_per_million) === null || Co.units(f.out_per_million) === null) throw new Co.Fail("Write the price in digits, such as 0.50", 422); await api("/activity/price", { method: "PUT", json: f }); Co.said("Price saved"); } });

  async function check(out, b) {
    b.disabled = true; out.className = "note"; out.textContent = "Checking every line";
    try { const v = await api("/activity/verify"), ok = v.ok === true, n = v.lines, first = rows(v.problems)[0]; if (v.checked === false) { out.className = "note note--ask"; out.textContent = v.note || "The log could not be checked just now, so nothing is known about it."; return; } out.className = ok ? "note note--good" : "note note--bad"; out.textContent = ok ? `The log is intact. ${typeof n === "number" ? Co.some(n, "line") + " checked." : ""} ${v.note || "Nothing was changed or removed."}` : `The log is not intact. ${first?.what || v.note || ""}${first?.seq ? ` (line ${first.seq})` : ""} Keep a copy and ask whoever looks after this computer.`; }
    catch (e) { out.className = "note note--bad"; out.textContent = "The check did not run. " + e.message; } finally { b.disabled = false; }
  }

  Co.page("activity", { title: "Activity", icon: "activity", async render(el, r) {
    const who = r.q.get("who") || "", days = r.q.get("days") || "7", since = Co.day(Co.plusDays(-Number(days))).toISOString();
    const [log, spend, history] = await Promise.all([api("/activity" + Co.qs({ who, since, limit: 200 })).then((x) => rows(x, "entries", "activity")), api("/activity/cost" + Co.qs({ days })).catch(() => null), api("/company/history?limit=8").then((x) => rows(x, "history"), () => [])]);
    const names = [...new Set(["person", ...(await Co.helpers()).map((b) => "helper:" + b.name), ...log.map((x) => x.who), who].filter(Boolean))], out = h("p", { role: "status" }), b = btn("Check the log is intact", () => check(out, b));
    Co.add(el, [Co.head("Activity", "Everything people and helpers did. Private messages and file contents are never written here.", b), out]);
    el.append(h("div", { class: "filters" }, h("label", {}, h("span", { class: "sr" }, "Who"), h("select", { "data-k": "aw", onchange: (e) => Co.setFilter({ who: e.target.value }) }, [["", "Everyone"], ...names.map((n) => [n, Co.who(n) + (Co.isHelper(n) ? " (helper)" : "")])].map(([v, t]) => h("option", { value: v, selected: v === who }, t)))), h("label", {}, h("span", { class: "sr" }, "How far back"), h("select", { "data-k": "ad", onchange: (e) => Co.setFilter({ days: e.target.value }) }, DAYS.map(([v, t]) => h("option", { value: v, selected: v === days }, t))))));
    const sorted = [...log].sort((a, b_) => (Co.at(b_) || 0) - (Co.at(a) || 0)), groups = new Map(); for (const x of sorted) { const d = Co.at(x), k = d ? Co.iso(d) : ""; groups.set(k, [...(groups.get(k) || []), x]); }
    const main = h("div", { class: "one__story" }, !sorted.length ? Co.empty("Nothing here yet", who ? "Nothing by this person or helper in this time. Choose everyone, or look further back." : "What you and your helpers do from now on is listed here.") : [...groups].map(([d, xs]) => section(d === Co.iso() ? "Today" : d === Co.plusDays(-1) ? "Yesterday" : Co.niceDay(d, true) || "No date", "", Co.book("Activity", xs.map((x) => entry(Co.clock(Co.at(x)), [h("b", {}, Co.who(x.who) || "Someone"), " ", h("span", { class: failed(x) ? "late" : "" }, Co.didText(x)), typeof x.detail === "string" && x.detail && h("small", {}, x.detail)]))))), log.length >= 200 && h("p", { class: "mute" }, "Only the newest 200 are shown. Choose one helper or fewer days to see the rest."));
    const side = h("div", { class: "one__facts" }, section("Use and cost", "", spend ? cost(spend) : h("p", { class: "mute" }, "Use and cost could not be read just now.")), section("Latest changes", "", history.length ? history.map((c) => h("div", { class: "row" }, h("div", {}, h("b", {}, Co.changeText(c)), h("small", {}, [Co.who(c.who), Co.at(c) ? `${Co.niceDay(Co.iso(Co.at(c)))} ${Co.clock(Co.at(c))}` : ""].filter(Boolean).join(", "))), c.undone_by ? h("span", { class: "mute" }, "Undone") : c.can_undo && btn("Undo", () => Co.act(() => Co.undo(c.id)), { class: "btn--small" }))) : h("p", { class: "mute" }, "No changes yet.")));
    el.append(h("div", { class: "one" }, main, side));
  } });
})();

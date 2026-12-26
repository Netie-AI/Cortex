"use strict";
/* Online: research with a source behind every line, tables collected from a website, and the list of what went out.
   Everything that came from a page goes in as a text node (Co.h), and an address opens only by a press, in a new tab, without telling where it came from.

   For other parts: Co.web.words(research, note) shows the words behind a claim. A report in Docs calls it by itself. */
(() => {
  const { h, btn, link, api } = Co, enc = encodeURIComponent, $ = (id) => document.getElementById(id), icon = Look.icon;
  Object.assign(Look.ICONS, { web: "M12 4.5a7.5 7.5 0 1 0 0 15 7.5 7.5 0 0 0 0-15M4.5 12h15M12 4.5c2.4 2.2 3.4 4.7 3.4 7.5s-1 5.3-3.4 7.5c-2.4-2.2-3.4-4.7-3.4-7.5s1-5.3 3.4-7.5", quote: "M6 7.5h4.5v4.5c0 2.6-1.5 4-4 4.5M14 7.5h4.5v4.5c0 2.6-1.5 4-4 4.5", table: "M4.5 6h15v12h-15zM4.5 10h15M10 6v12" });
  const RUNS = ["running", "needs_you"], WORD = { running: "Working", needs_you: "Needs you", done: "Done", stopped: "Stopped", failed: "Not finished", paused: "Waiting" };
  const DEPTH = { quick: "Quick", normal: "Normal", deep: "Deep" };
  const num = (n) => Number(n || 0).toLocaleString("en-GB"), host = (u) => { try { return new URL(u).hostname.replace(/^www\./, ""); } catch { return ""; } };
  const lasted = (s) => { s = Math.max(0, Math.round(s)); return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min${s % 60 ? ` ${s % 60} s` : ""}`; };
  const when = (v) => { const d = Co.stamp(v); if (!d) return ""; const day = Co.iso(d); return day === Co.iso() ? Co.clock(d) : day === Co.plusDays(-1) ? "Yesterday" : Co.niceDay(day); };
  const readAt = (v) => { const d = Co.stamp(v); return d ? `${Co.niceDay(Co.iso(d))} at ${Co.clock(d)}` : ""; };
  const out = (url, text, cls = "") => h("a", { href: /^https?:\/\//i.test(url) ? url : null, target: "_blank", rel: "noopener noreferrer nofollow", referrerpolicy: "no-referrer", class: cls || null }, text);
  const who = (w) => Co.who(w) || "Netie";
  const fill = (el, ...kids) => { el.replaceChildren(); return Co.add(el, kids); };
  const put = (el, ...kids) => Co.add(el, kids);
  let STATE = null; const state = async () => (STATE = await api("/web/state"));

  /* ---- the top of the three lists ---- */
  const TABS = [["", "Research", "#/web"], ["collect", "Collect", "#/web?tab=collect"], ["out", "What went out", "#/web?tab=out"]];
  const top = (now, ...more) => h("header", { class: "wb-top" }, h("h1", { class: "sr" }, "Online: " + TABS.find(([k]) => k === now)[1]), Co.tabs("Online", TABS, now), more);

  /* ---- may this go out? ---- */
  function lit(text, hits) {
    const low = text.toLowerCase(), spans = [];
    for (const x of hits) for (const w of [x.text, ...x.text.split(/\s+/)].map((s) => s.toLowerCase()).filter((s) => s.length > 2)) { let i = low.indexOf(w); while (i >= 0) { spans.push([i, i + w.length]); i = low.indexOf(w, i + 1); } }
    spans.sort((a, b) => a[0] - b[0]); const res = []; let at = 0; for (const [a, b] of spans) { if (b <= at) continue; res.push(text.slice(at, Math.max(a, at)), h("mark", {}, text.slice(Math.max(a, at), b))); at = b; } return [...res, text.slice(at)];
  }
  const ASKED = { research: "This question", collect: "This address", search: "This search", page: "This address" };
  function askCard(a, kinds, after) {
    const list = a.hits.map((x) => x.kind === "secret" ? `${Co.sentence(x.text)}. It is not sent, whatever you press.` : x.kind === "long" ? "It is long and nobody typed it, so it could carry something away." : `${Co.sentence(kinds[x.kind] || "something of yours")}: ${x.text}`);
    const say = (yes) => Co.act(async () => { await api(`/web/asks/${enc(a.id)}/answer`, { json: { yes } }); Co.said(yes ? "Sent out" : "Nothing was sent"); await after?.(yes); });
    return h("section", { class: "wb-ask", "aria-label": "May this go out?" }, h("h2", {}, "May this go out?"), h("p", { class: "wb-ask__q" }, lit(a.text, a.hits)),
      h("p", {}, `${ASKED[a.kind] || "This"} ${a.who === "person" ? "" : `comes from ${who(a.who)} and `}holds something of the company's own. Outside, others may see it.`), h("ul", {}, list.map((t) => h("li", {}, t))),
      h("div", { class: "acts" }, btn("Let it out", () => say(true), { class: "btn--ask", "data-k": "yes" + a.id }), btn("Keep it here", () => say(false), { "data-k": "no" + a.id })));
  }
  const waiting = (s) => s.asks.filter((a) => !a.job).map((a) => askCard(a, s.kinds, () => Co.refresh()));

  /* ---- research: the question and what was asked before ---- */
  const kept = { q: "", depth: "normal", mine: false, start: "", cols: ["product", "price"], most: 40 };
  function noSearch() {
    return h("section", { class: "wb-none" }, h("div", {}, h("h2", {}, "Search is not switched on yet"), h("p", {}, "Research needs a search service. Netie works with one of these two. Collecting from one website works without it.")),
      h("dl", {}, h("div", {}, h("dt", {}, "A key for Brave Search or Tavily"), h("dd", {}, "Put it in the ", link("Vault", "#/vault"), ": choose Something else, and write Brave search or Tavily search as its name. A helper may use it once you allow that there.")),
        h("div", {}, h("dt", {}, "Your own search server"), h("dd", {}, Co.access && Co.access.role !== "owner" ? "An owner can have one set up." : "Whoever runs this computer sets CREW_SEARCH_URL to its address, and adds json to its list of formats."))),
      btn("Look again", () => Co.act(async () => { const s = await api("/web/look-again", { json: {} }); if (s.search.ready) Co.said("Search works now"); else Co.said("There is still no search service"); await Co.refresh(); })));
  }
  function composer(s) {
    const area = h("textarea", { class: "wb-q", rows: 2, maxlength: 600, "data-k": "wbq", "aria-label": "What do you want to know?", placeholder: "What do you want to know?", value: kept.q, oninput: (e) => { kept.q = e.target.value; fit(); }, onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); go(); } } });
    const fit = () => { area.style.height = "auto"; area.style.height = Math.min(240, area.scrollHeight) + "px"; };
    const say = h("span", { class: "wb-most" }), tell = () => { const d = s.depths[kept.depth]; say.textContent = `At most ${d.pages} pages and ${d.minutes} minutes`; };
    const pick = h("div", { class: "wb-depth", role: "radiogroup", "aria-label": "How deep" }, Object.keys(DEPTH).map((k) => h("label", {}, h("input", { type: "radio", name: "depth", value: k, checked: kept.depth === k, "data-k": "wbd" + k, onchange: () => { kept.depth = k; tell(); } }), h("span", {}, DEPTH[k]))));
    const press = btn("Research", () => go(), { class: "btn--main", "data-k": "wbgo" });
    const go = () => Co.act(async () => { if (!area.value.trim()) { area.focus(); return; } press.disabled = true; try { const v = await api("/web/research", { json: { question: area.value, depth: kept.depth, only_me: kept.mine } }); kept.q = ""; Co.go("web/" + v.id); } finally { press.disabled = false; } });
    tell(); requestAnimationFrame(fit);
    return h("section", { class: "wb-ask-box" }, area, h("div", { class: "wb-ask-box__foot" }, pick, say, s.signin && h("label", { class: "wb-only" }, h("input", { type: "checkbox", class: "check", checked: kept.mine, onchange: (e) => { kept.mine = e.target.checked; } }), "Only for me"), press));
  }
  const mark = (r) => h("span", { class: "wb-state", "data-s": r.state }, WORD[r.state] || r.state);
  function researchRow(r) {
    const live = r.state === "running", line = live ? (r.phase === "split" ? "Splitting the question" : r.phase === "write" ? "Writing the report" : `${Co.some(r.read, "page")} read`) : r.state === "done" ? (r.first || "Nothing was found that stands.") : r.why || "Something of the company's own would go out.";
    return h("li", {}, h("a", { class: "wb-row", href: "#/web/" + r.id, "data-row": "", "data-k": "wr" + r.id }, h("span", { class: "wb-row__t" }, h("b", {}, r.title), r.private && h("small", { class: "wb-mine" }, "Only you")), h("span", { class: "wb-row__l" }, line),
      h("span", { class: "wb-row__m" }, r.state === "done" ? `${Co.some(r.claims, "claim")}, ${Co.some(r.read, "page")}` : mark(r), h("time", {}, when(r.made_at))), live && h("i", { class: "wb-row__bar", style: `--at:${r.parts ? Math.max(6, 100 * r.done_parts / r.parts) : 4}%` })));
  }
  async function researchList(el, s) {
    const got = await api("/web/research?limit=100"), some = got.items.some((r) => r.state === "running");
    put(el, top(""), ...waiting(s), !s.search.ready ? noSearch() : !s.model ? h("p", { class: "note note--ask" }, "No AI model is connected, so nobody can read the pages. Connect one first.") : composer(s));
    if (got.items.length) put(el, h("ul", { class: "wb-list" }, got.items.map(researchRow)), got.total > got.items.length && h("p", { class: "mute small wb-rest" }, `The newest ${got.items.length} of ${num(got.total)}.`));
    else if (s.search.ready) put(el, h("div", { class: "wb-first" }, h("p", {}, "You get a short report. Press any claim in it and you see the exact words, on the page they came from. What cannot be shown that way is left out."), h("div", { class: "acts" }, ["What does cold storage cost per pallet in Malaysia?", "Which rules changed for food labels this year?", "How do other small firms price delivery?"].map((q) => btn(q, () => { kept.q = q; const a = el.querySelector(".wb-q"); a.value = q; a.focus(); a.dispatchEvent(new Event("input")); }, { class: "btn--quiet wb-try" })))));
    if (some) again(el, 2000);
  }
  /* A list with something running reads itself again while it is on the screen. */
  const again = (el, ms) => setTimeout(() => { if (el.isConnected && !document.hidden && !document.querySelector("dialog[open]")) Co.refresh(); else if (el.isConnected) again(el, ms); }, ms);

  /* ---- one page that follows a job: reads again, and draws only when something is different ---- */
  function follow(root, first, path, draw, over) {
    let seen = "", timer = 0; const live = { v: first };
    const paint = (v) => { const now = JSON.stringify({ ...v, used: { ...v.used, seconds: 0 }, changed_at: 0 }); live.v = v; if (now === seen) { root.querySelectorAll("[data-clock]").forEach((x) => { x.textContent = lasted(v.used?.seconds || 0); }); return; } seen = now; const k = document.activeElement?.dataset?.k, had = root.contains(document.activeElement); draw(v); if (had && k) root.querySelector(`[data-k="${CSS.escape(k)}"]`)?.focus({ preventScroll: true }); };
    const look = async () => { if (!root.isConnected) return; if (!document.hidden) try { const v = await api(path), was = live.v.state; paint(v); if (was === "running" && v.state !== "running") over?.(v); } catch (e) { if (e.status === 404) { Co.refresh(); return; } } if (root.isConnected) timer = setTimeout(look, RUNS.includes(live.v.state) ? 1000 : 15000); };
    paint(first); timer = setTimeout(look, 900); live.set = (v) => { clearTimeout(timer); paint(v); timer = setTimeout(look, 700); }; return live;
  }
  const gauge = (name, now, most, say) => h("div", { class: "wb-g" }, h("span", {}, name), h("b", {}, say), h("i", { style: `--at:${Math.min(100, 100 * now / most)}%` }));

  /* ---- one research ---- */
  const DOT = { waiting: "todo", searching: "doing", ready: "doing", reading: "doing", done: "done", nothing: "none", failed: "none", skipped: "none", read: "done", refused: "none", again: "doing" };
  const dot = (s) => h("i", { class: "wb-dot", "data-s": DOT[s] || "todo", "aria-hidden": "true" });
  const PART = { waiting: "Not started", searching: "Searching", ready: "Pages found", reading: "Reading", nothing: "Not found", skipped: "Left out", failed: "Not found" };
  function partsOf(v, open) {
    return h("ol", { class: "wb-parts" }, v.parts.map((p) => {
      const mine = v.pages.filter((x) => x.part === p.n), said = p.state === "done" ? Co.some(p.found, "claim") : PART[p.state];
      const pages = mine.map((x) => h("li", { "data-s": x.state }, dot(x.state), h("span", { class: "wb-page" }, h("b", {}, x.host), " ", x.state === "read" ? out(x.url, x.title) : x.title), h("small", {}, x.state === "read" ? (x.notes ? Co.some(x.notes, "claim") : "nothing for this") : x.state === "reading" || x.state === "again" ? "reading" : x.state === "refused" ? "refused" : "not read"), (x.state === "refused" || x.state === "failed") && h("p", {}, x.why), x.steered > 0 && h("p", { class: "ask-ink" }, "This page holds text written to steer an AI. That text was left out.")));
      return h("li", { "data-s": p.state }, dot(p.state), h("div", {}, h("b", {}, p.ask), h("small", {}, said), p.why && p.state !== "done" && h("p", {}, p.why), pages.length > 0 && (open ? h("ul", {}, pages) : h("details", {}, h("summary", {}, Co.some(mine.length, "page")), h("ul", {}, pages)))));
    }));
  }
  const cost = (u) => [Co.some(u.pages, "page"), Co.some(u.searches, "search", "searches"), lasted(u.seconds), `${u.guessed ? "about " : ""}${num(u.tokens_in + u.tokens_out)} tokens`, u.money ? `${Number(u.money.amount) > 0 && Number(u.money.amount) < .01 ? "under " + (Co.SIGN[u.money.currency] || u.money.currency) + " 0.01" : Co.money(Number(u.money.amount).toFixed(2), u.money.currency)}` : "no price set"].join(", ");

  /* The words behind a claim: what stands on the page, and where. */
  function paper(w) {
    const lines = (t) => t.replace(/^#{1,6} /gm, "").replace(/\*\*|~~|```/g, "").replace(/^\|(?: --- \|)+$/gm, "").replace(/ ?\| ?/g, "  ").replace(/\n{3,}/g, "\n\n");
    return h("div", { class: "wb-paper" }, h("header", {}, h("b", {}, w.title || host(w.url)), h("small", {}, host(w.url))), w.found ? h("div", { class: "wb-paper__t", tabindex: "0", role: "region", "aria-label": "The words on the page" }, lines(w.before), h("mark", {}, lines(w.words)), lines(w.after)) : h("p", { class: "note note--bad" }, "These words cannot be found on the kept page any more."),
      h("footer", {}, h("small", {}, `As it was read on ${readAt(w.last_at)}${w.date ? `. The page is dated ${Co.niceDay(w.date)}` : ""}.`), out(w.url, ["Open the page", icon("open")], "btn btn--small")));
  }
  const cache = new Map(), wordsOf = (id, n) => { const k = id + "." + n; if (!cache.has(k)) { const p = api(`/web/research/${enc(id)}/words/${n}`); cache.set(k, p); p.catch(() => cache.delete(k)); } return cache.get(k); };
  async function wordsSheet(id, notes) {
    const all = await Promise.all([].concat(notes).map((n) => wordsOf(id, n)));
    const box = Look.sheet({ title: all.length > 1 ? `${all.length} places say this` : "The words on the page", wide: true, body: h("div", { class: "wb-papers" }, all.map((w) => [h("p", { class: "wb-claim" }, w.note.claim), paper(w)])), actions: [link("The whole report", "#/web/" + id, "btn"), btn("Close", () => box.close(), { class: "btn--main" })] });
    box.el.querySelector(`a[href="#/web/${id}"]`)?.addEventListener("click", () => box.close()); return box;
  }

  function reportView(root, v, live) {
    const r = v.report, notes = new Map(v.notes.map((n) => [n.n, n])), wide = () => matchMedia("(min-width: 1081px)").matches, side = h("aside", { class: "wb-side", "aria-label": "Behind the report" }); let on = null;
    const all_ = (p) => [...p.notes, ...(p.also || [])];
    const behind = () => { side.replaceChildren(h("div", { class: "wb-behind" }, h("h2", {}, "How it was found"), partsOf(v, false), h("h2", {}, "What it took"), h("p", { class: "mute small" }, cost(v.used)), v.limit && h("p", { class: "mute small" }, `Reading ended at the limit of ${v.limit}.`))); };
    const show = (el, p) => Co.act(async () => {
      if (!wide()) { await wordsSheet(v.id, all_(p)); return; } if (on === el) { choose(null); behind(); return; } choose(el); const all = await Promise.all(all_(p).map((n) => wordsOf(v.id, n))); if (on !== el) return;
      side.replaceChildren(h("div", { class: "wb-behind wb-behind--words" }, h("header", {}, h("h2", {}, all.length > 1 ? `${all.length} places say this` : "The words on the page"), h("button", { type: "button", class: "icon", "aria-label": "Close", onclick: () => { choose(null); behind(); el.focus(); } }, icon("close"))), all.map(paper))); side.querySelectorAll(".wb-paper__t").forEach((t) => { const m = t.querySelector("mark"); if (m) t.scrollTop = Math.max(0, m.offsetTop - t.clientHeight / 3); });
    });
    const choose = (el) => { on?.setAttribute("aria-expanded", "false"); on = el; el?.setAttribute("aria-expanded", "true"); };
    const claim = (p, tag = "li") => { const hosts = [...new Set(all_(p).map((n) => v.pages[notes.get(n)?.at]?.host).filter(Boolean))], b = h("button", { type: "button", class: "wb-c", "data-row": "", "data-k": "c" + p.notes.join("-") + p.text.length, "aria-expanded": "false", onclick: (e) => show(e.currentTarget, p) }, h("span", {}, p.text), " ", p.sum ? h("span", { class: "wb-sum", title: "Worked out by Netie from the price on the page" }, p.sum) : null, " ", h("small", {}, hosts.join(", "), p.figure && p.sources < 2 ? h("em", {}, "one source") : p.sources > 1 && h("em", { class: "is-more" }, `${p.sources} sources`))); return h(tag, {}, b); };
    const missing = v.parts.filter((p) => ["nothing", "failed", "skipped"].includes(p.state)), unsure = v.notes.filter((n) => n.state === "unsure"), gone = v.notes.filter((n) => n.state === "out"), rest = (r.rest || []).map((n) => notes.get(n)).filter(Boolean), one = (n) => ({ text: n.claim, notes: [n.n], also: [], figure: false, sources: 1 });
    behind();
    const body = h("article", { class: "wb-report" }, h("p", { class: "wb-asked" }, v.question), h("h1", { "data-record": v.id }, r.title), r.answer.length > 0 && h("div", { class: "wb-answer" }, r.answer.map((p) => claim(p, "p"))),
      !r.answer.length && !r.sections.length && h("p", { class: "wb-answer" }, "Nothing was found that can be shown with the words of a page. Ask it in another way, or look deeper."),
      r.sections.map((s) => h("section", {}, h("h2", {}, s.title), h("ul", {}, s.points.map((p) => claim(p))))),
      missing.length > 0 && h("section", { class: "wb-open" }, h("h2", {}, "Not found"), h("ul", {}, missing.map((p) => h("li", {}, p.ask, h("small", {}, p.why))))),
      unsure.length > 0 && h("details", {}, h("summary", {}, "Not confirmed ", h("small", {}, unsure.length)), h("p", { class: "mute small" }, "The words are on the page, but they may not say this."), h("ul", {}, unsure.map((n) => [claim(one(n)), h("li", { class: "wb-why" }, n.why)]))),
      rest.length > 0 && h("details", {}, h("summary", {}, "Also on these pages ", h("small", {}, rest.length)), h("ul", {}, rest.map((n) => claim(one(n))))),
      gone.length > 0 && h("details", {}, h("summary", {}, "Taken out ", h("small", {}, gone.length)), h("p", { class: "mute small" }, "The AI wrote these, and the check did not let them stand. Do not use them."), h("ul", { class: "wb-gone" }, gone.map((n) => h("li", {}, h("del", {}, n.claim || "No words"), h("small", {}, n.why))))));
    const doc = btn("Open in Docs", () => Co.act(async () => { if (v.private && !v.doc && !(await sure("Put it in Docs?", "Everybody in the company can read what is in Docs. Until now only you see this.", "Put it in Docs"))) return; const d = await api(`/web/research/${enc(v.id)}/doc`, { json: {} }); Co.go("docs/" + d.doc); }), { "data-k": "doc" });
    fill(root, h("div", { class: "wb-two" }, h("div", {}, h("div", { class: "wb-tools" }, h("span", { class: "mute small" }, `${who(v.who)}, ${when(v.ended_at || v.made_at).replace(/^Y/, "y")}`, v.private && ", only you see it"), Co.pages.docs && doc, Co.moreBtn("this report", () => [{ text: "Ask the same again", icon: "find", run: () => { kept.q = v.question; kept.depth = v.depth; Co.go("web"); } }, v.state !== "done" && { text: "Go on reading", icon: "send", run: () => press(live, "go") }, { text: "Copy the text", icon: "file", run: () => copy(v) }, "-", { text: "Delete", icon: "bin", bad: true, run: () => drop(v, "research", v.question) }].filter(Boolean))), body), side));
    const want = new URLSearchParams(location.hash.split("?")[1] || "").get("n"); if (want && !root.dataset.went) { root.dataset.went = "1"; const at = [...body.querySelectorAll(".wb-c")].find((b) => b.dataset.k.slice(1).split("-").includes(want)); if (at) { at.scrollIntoView({ block: "center" }); at.click(); } else Co.act(() => wordsSheet(v.id, [Number(want)])); }
  }
  const sure = (title, text, ok, bad) => new Promise((done) => { let yes = false; const box = Look.sheet({ title, body: h("p", {}, text), actions: [btn("Not now", () => box.close()), btn(ok, () => { yes = true; box.close(); }, { class: bad ? "btn--bad" : "btn--main" })], onclose: () => done(yes) }); });
  async function drop(v, kind, name) { if (!(await sure("Delete this?", `"${name}" goes for good. What went out for it stays on the list of what went out.`, "Delete", true))) return; await api(`/web/${kind}/${enc(v.id)}`, { method: "DELETE" }); Co.said("Deleted"); Co.go(kind === "collect" ? "web?tab=collect" : "web"); }
  function copy(v) { const r = v.report, say = (p) => `${p.text}${p.sum ? ` (${p.sum}, our own sum)` : ""} (${[...new Set(p.notes.map((n) => v.pages[v.notes.find((x) => x.n === n).at].url))].join(", ")})`, text = [r.title, ...r.answer.map(say), ...r.sections.flatMap((s) => ["", s.title, ...s.points.map((p) => "- " + say(p))])].join("\n"); return Co.act(async () => { await navigator.clipboard.writeText(text); Co.said("Copied, with the addresses"); }); }
  const press = (live, what, json = {}) => Co.act(async () => live.set(await api(`/web/research/${enc(live.v.id)}/${what}`, { json })));

  function workView(root, v, live) {
    const u = v.used, l = v.limits, run = v.state === "running", good = v.notes.filter((n) => n.state === "ok").length;
    const now = v.state === "needs_you" ? "It waits for you" : v.state === "running" ? (v.phase === "split" ? "Splitting the question into smaller ones" : v.phase === "write" ? "Writing the report and checking it" : "Searching and reading") : v.state === "paused" ? "It waits" : v.state === "failed" ? "It did not finish" : "Stopped";
    fill(root, h("div", { class: "wb-work" }, h("p", { class: "wb-asked" }, `${DEPTH[v.depth]} research`, v.private && ", only you see it"), h("h1", { "data-record": v.id }, v.question), h("div", { class: "wb-now", "data-s": v.state }, h("p", { role: "status" }, h("b", {}, now), run && v.parts.length > 0 && h("span", {}, good ? `${Co.some(good, "claim")} so far` : "")),
      run ? btn("Stop", () => press(live, "stop"), { "data-k": "stop" }) : v.state !== "needs_you" && h("div", { class: "acts" }, good > 0 && btn("Write it up from this", () => press(live, "go", { wrap: true }), { class: "btn--main", "data-k": "wrap" }), btn("Go on", () => press(live, "go"), { class: good ? "" : "btn--main", "data-k": "go" }), Co.moreBtn("this research", () => [{ text: "Delete", icon: "bin", bad: true, run: () => drop(v, "research", v.question) }]))),
      !run && v.why && h("p", { class: "note" + (v.state === "failed" ? " note--bad" : "") }, v.why), v.ask && askCard(v.ask, STATE?.kinds || {}, () => Co.refresh()),
      h("div", { class: "wb-gs" }, gauge("Pages", u.pages, l.pages, `${u.pages} of ${l.pages}`), h("div", { class: "wb-g" }, h("span", {}, "Time"), h("b", {}, h("span", { "data-clock": "" }, lasted(u.seconds)), ` of ${l.minutes} min`), h("i", { style: `--at:${Math.min(100, 100 * u.seconds / (l.minutes * 60))}%` })), gauge("Tokens", u.tokens_in + u.tokens_out, l.tokens, `${num(Math.round((u.tokens_in + u.tokens_out) / 1000))}k of ${num(l.tokens / 1000)}k`)),
      v.parts.length ? partsOf(v, true) : run && h("div", { class: "wb-bones", "aria-hidden": "true" }, [72, 58, 66].map((w) => h("i", { style: `width:${w}%` })))));
  }
  async function oneResearch(el, id) {
    const [v] = await Promise.all([api("/web/research/" + enc(id)), STATE ? null : state()]), root = h("div", {}); el.append(root); let live = null;
    live = follow(root, v, "/web/research/" + enc(id), (x) => { const l = live || { v: x, set: (y) => live?.set(y) }; if (x.report && x.state !== "running") reportView(root, x, l); else workView(root, x, l); }, (x) => { if (x.state === "done") Co.said("The report is ready"); });
  }

  /* ---- collecting ---- */
  function chips(at) {
    const list = h("div", { class: "wb-chips", onclick: (e) => { if (e.target === list) field.focus(); } }), draw = () => { list.replaceChildren(...at.cols.map((c, i) => h("span", { class: "wb-chip" }, c, h("button", { type: "button", "aria-label": "Take out " + c, onclick: () => { at.cols.splice(i, 1); draw(); field.focus(); } }, icon("close")))), field); field.placeholder = at.cols.length ? "Another column" : "Product, price, in stock"; };
    const take = () => { for (const t of field.value.split(/[,;\uff0c\u3001]/).map((s) => s.trim()).filter(Boolean)) if (at.cols.length < 10 && !at.cols.some((c) => c.toLowerCase() === t.toLowerCase())) at.cols.push(t.slice(0, 40)); field.value = ""; draw(); };
    const field = h("input", { type: "text", maxlength: 200, "aria-label": "Columns of the table", "data-k": "wbcol", onkeydown: (e) => { if (e.isComposing) return; if (e.key === "Enter" && field.value.trim() || e.key === ",") { e.preventDefault(); take(); field.focus(); } else if (e.key === "Backspace" && !field.value && at.cols.length) { at.cols.pop(); draw(); field.focus(); } }, onblur: () => { if (field.value.trim()) take(); } });
    draw(); return { el: list, take };
  }
  function collectBox(s) {
    const c = chips(kept), url = h("input", { type: "text", inputmode: "url", maxlength: 1900, class: "input", "aria-label": "Begin at this page", "data-k": "wburl", placeholder: "shop.example/chairs", value: kept.start, oninput: (e) => { kept.start = e.target.value; }, onkeydown: (e) => { if (e.key === "Enter" && !e.isComposing) go(); } });
    const say = h("small", {}), tell = () => { say.textContent = `One page every ${s.every_s} seconds, so up to ${lasted(kept.most * s.every_s)}`; }, most = h("select", { class: "input", "aria-label": "Pages at most", onchange: (e) => { kept.most = Number(e.target.value); tell(); } }, [10, 40, 100, 200].map((n) => h("option", { value: n, selected: n === kept.most }, `${n} pages at most`)));
    const press_ = btn("Collect", () => go(), { class: "btn--main" }), go = () => Co.act(async () => { c.take(); if (!url.value.trim()) { url.focus(); return; } press_.disabled = true; try { const v = await api("/web/collect", { json: { start: url.value, what: kept.cols.join(","), most: kept.most, only_me: kept.mine } }); kept.start = ""; Co.go("web/collect/" + v.id); } finally { press_.disabled = false; } });
    tell(); return h("section", { class: "wb-ask-box wb-col" }, h("div", { class: "wb-col__f" }, h("label", {}, h("span", {}, "Begin at"), url), h("div", { class: "wb-col__c" }, h("span", {}, "Columns"), c.el)), h("div", { class: "wb-ask-box__foot" }, most, say, s.signin && h("label", { class: "wb-only" }, h("input", { type: "checkbox", class: "check", checked: kept.mine, onchange: (e) => { kept.mine = e.target.checked; } }), "Only for me"), press_));
  }
  async function collectList(el, s) {
    const got = await api("/web/collect?limit=100"); put(el, top("collect"), ...waiting(s), collectBox(s));
    if (got.items.length) put(el, h("ul", { class: "wb-list" }, got.items.map((r) => h("li", {}, h("a", { class: "wb-row", href: "#/web/collect/" + r.id, "data-row": "", "data-k": "cr" + r.id }, h("span", { class: "wb-row__t" }, h("b", {}, r.host), r.private && h("small", { class: "wb-mine" }, "Only you")), h("span", { class: "wb-row__l" }, r.columns.join(", ")), h("span", { class: "wb-row__m" }, r.state === "done" || r.state === "running" ? `${Co.some(r.rows, "row")}, ${Co.some(r.pages, "page")}` : mark(r), h("time", {}, when(r.made_at))), r.state === "running" && h("i", { class: "wb-row__bar", style: `--at:${Math.max(4, 100 * (r.pages + r.refused) / r.most)}%` }))))), got.total > got.items.length && h("p", { class: "mute small wb-rest" }, `The newest ${got.items.length} of ${num(got.total)}.`));
    else put(el, h("div", { class: "wb-first" }, h("p", {}, "Netie goes through one website, slowly, and fills a table: every product with its price, every branch with its hours. Each cell knows its page, and what a page does not say stays empty."), h("p", { class: "mute" }, "It never signs in, never answers a check for people, and leaves a site alone that asks programs to stay out. It does not collect people's contact details.")));
    if (got.items.some((r) => r.state === "running")) again(el, 2000);
  }
  function tableView(root, v, live) {
    const run = v.state === "running", c = v.count, ch = v.changes, fresh = new Set(ch?.new || []), diff = new Map((ch?.different || []).map((d) => [d.id, d.was])), done = c.done + c.refused + c.failed, whole = done + c.left, no = v.pages.filter((p) => p.state !== "done"); let shown = root.shown || 200;
    const go = (what, said) => Co.act(async () => { live.set(await api(`/web/collect/${enc(v.id)}/${what}`, { json: {} })); if (said) Co.said(said); });
    const cell = (r, k) => { const x = r.cells[k], was = diff.get(r.id)?.[k]; return h("td", { class: was !== undefined ? "is-new" : null }, x ? h("button", { type: "button", onclick: (e) => Look.menu(e.currentTarget, [{ text: "Open its page", icon: "open", run: () => out(x.url, "").click() }, { text: "Copy", icon: "file", run: () => Co.act(async () => { await navigator.clipboard.writeText(x.v); Co.said("Copied"); }) }], { title: `From ${x.url.replace(/^https?:\/\/(www\.)?/, "")}` }) }, x.v) : h("span", { class: "sr" }, "Not on the page"), was !== undefined && h("small", {}, was ? ["was ", h("del", {}, was)] : "was empty")); };
    const rows = v.rows.slice(0, shown);
    fill(root, h("header", { class: "wb-tabtop" }, h("div", {}, h("h1", { "data-record": v.id }, v.host || host(v.start)), h("p", { class: "mute" }, out(v.start, v.start.replace(/^https?:\/\//, "")), v.private && ", only you see it")),
      h("div", { class: "acts" }, run ? btn("Stop", () => go("stop"), { "data-k": "stop" }) : v.state !== "needs_you" && [v.state !== "done" && btn("Go on", () => go("go"), { class: "btn--main", "data-k": "go" }), btn("Run it again", () => go("again"), { "data-k": "again" })], v.rows.length > 0 && h("a", { class: "btn", href: `/crew/web/collect/${enc(v.id)}/csv`, download: "" }, "Download"), Co.moreBtn("this table", () => [{ text: "Delete", icon: "bin", bad: true, run: () => drop(v, "collect", v.title) }]))),
      v.ask && askCard(v.ask, STATE?.kinds || {}, () => Co.refresh()),
      run && h("div", { class: "wb-run" }, h("p", { role: "status" }, h("b", {}, `Page ${done + 1}${c.left ? ` of ${whole}` : ""}`), h("span", {}, v.now ? v.now.replace(/^https?:\/\/[^/]+/, "") || "/" : "Looking at the first page")), h("i", { style: `--at:${whole ? 100 * done / whole : 2}%` }), h("small", {}, `One request every ${v.every_s} seconds, so that the site does not feel it.`)),
      !run && v.why && h("p", { class: "note" + (v.state === "failed" ? " note--bad" : "") }, v.why), v.note && h("p", { class: "note note--ask" }, v.note),
      ch && !run && h("p", { class: "wb-diff" }, h("b", {}, `Since ${when(ch.since).replace(/^Y/, "y")}: `), [[ch.new.length, "new"], [ch.different.length, "changed"], [ch.gone.length, "gone"], [ch.not_seen.length, "not seen this time"]].filter(([n]) => n).map(([n, t]) => `${n} ${t}`).join(", ") || "nothing changed"),
      v.rows.length ? h("div", { class: "wb-tab scroll", tabindex: "0", role: "region", "aria-label": "Table" }, h("table", {}, h("thead", {}, h("tr", {}, h("th", { class: "wb-n" }, h("span", { class: "sr" }, "Row")), v.columns.map((k) => h("th", {}, Co.sentence(k))))), h("tbody", {}, rows.map((r, i) => h("tr", { class: fresh.has(r.id) && !run ? "is-fresh" : null }, h("td", { class: "wb-n" }, i + 1), v.columns.map((k) => cell(r, k))))))) : !run && v.state !== "needs_you" && h("div", { class: "blank" }, h("h2", {}, "No rows"), h("p", { class: "mute" }, "The pages that were read say nothing for these columns. Try other names for the columns, or begin at a page that lists what you want.")),
      v.rows.length > shown && btn(`Show ${Math.min(500, v.rows.length - shown)} more of ${num(v.rows.length)}`, () => { root.shown = shown + 500; tableView(root, v, live); }, { class: "btn--small" }),
      ch && !run && [["Gone", ch.gone], ["Not seen this time", ch.not_seen]].filter(([, l]) => l.length).map(([t, l]) => h("section", { class: "wb-left" }, h("h2", {}, t, " ", h("small", {}, l.length)), t !== "Gone" && h("p", { class: "mute small" }, "Their pages were not read this time, so nobody knows if they are still there."), h("ul", {}, l.slice(0, 50).map((x) => h("li", {}, x.name || "No name"))))),
      h("section", { class: "wb-pages" }, h("h2", {}, "Pages ", h("small", {}, `${num(c.done)} read${c.refused ? `, ${c.refused} refused` : ""}${c.failed ? `, ${c.failed} not read` : ""}`)), no.length > 0 && h("ul", {}, no.map((p) => h("li", {}, dot("refused"), h("span", {}, p.url.replace(/^https?:\/\/[^/]+/, "") || "/"), h("small", {}, p.why)))), c.done > 0 && h("details", {}, h("summary", {}, "Pages that were read"), h("ul", {}, v.pages.filter((p) => p.state === "done").map((p) => h("li", {}, dot("done"), out(p.url, p.title || p.url), h("small", {}, p.url.replace(/^https?:\/\/[^/]+/, ""))))))));
  }
  async function oneCollect(el, id) {
    const [v] = await Promise.all([api("/web/collect/" + enc(id)), STATE ? null : state()]), root = h("div", {}); el.append(root); let live = null;
    live = follow(root, v, "/web/collect/" + enc(id), (x) => tableView(root, x, live || { v: x, set: (y) => live?.set(y) }), (x) => { if (x.state === "done") Co.said(`Done: ${Co.some(x.rows.length, "row")}`); });
  }

  /* ---- what went out ---- */
  const KIND = { search: ["Searched for", "find"], page: ["Opened", "open"], collect: ["Went through", "table"] };
  async function outList(el, s, r) {
    const kind = r.q.get("kind") || "", q = r.q.get("q") || "", list = h("div", {}), more = h("div", { class: "wb-more" }); let last = 0, day = "", box = null;
    const row = (x) => { const [verb, ic] = KIND[x.kind]; return h("li", { "data-row": "", tabindex: "-1" }, h("time", {}, Co.clock(Co.at(x))), icon(ic), x.private ? h("p", { class: "wb-hid" }, x.kind === "search" ? "A private search" : x.kind === "page" ? "A page, opened in private" : "A website, gone through in private") : h("p", {}, h("span", {}, verb, " "), x.kind === "search" ? h("b", {}, x.text) : out(x.text, x.text.replace(/^https?:\/\//, "")), x.mine && h("small", { class: "wb-mine" }, "Only you")),
      !x.private && h("small", {}, [who(x.who), x.kind === "search" ? "to " + x.went_to : "", x.kind === "collect" ? Co.some(x.pages, "page") : x.result].filter(Boolean).join(", "))); };
    const add = (got) => { for (const x of got.items) { const d = Co.iso(Co.at(x)); if (d !== day) { day = d; box = h("ol", { class: "wb-outs" }); list.append(h("h2", {}, d === Co.iso() ? "Today" : d === Co.plusDays(-1) ? "Yesterday" : Co.niceDay(d, true)), box); } box.append(row(x)); last = x.n; } more.replaceChildren(...(got.more ? [btn("Show earlier ones", () => Co.act(async () => add(await load())), { class: "btn--small" })] : [])); };
    const load = () => api("/web/outs" + Co.qs({ kind, q, before: last || "", limit: 80 })), first = await load();
    put(el, top("out"), ...waiting(s), h("p", { class: "lead wb-lead" }, "Every search and every address that went out from here, with who asked. Pages you bring in at Set up, your mail and the calls to the AI model are not on this list."), h("div", { class: "filters" }, h("label", { class: "grow" }, h("span", { class: "sr" }, "Find in the list"), h("input", { type: "search", "data-k": "wo", placeholder: "Find in the list", value: q, oninput: Co.later((t) => Co.setFilter({ tab: "out", q: t })) })), h("label", {}, h("span", { class: "sr" }, "Which"), h("select", { "data-k": "wk", onchange: (e) => Co.setFilter({ tab: "out", kind: e.target.value }) }, [["", "Everything"], ["search", "Searches"], ["page", "Pages"], ["collect", "Websites gone through"]].map(([k, t]) => h("option", { value: k, selected: k === kind }, t))))), list, more);
    if (!first.items.length) list.append(h("div", { class: "blank" }, h("h2", {}, q || kind ? "Nothing like that went out" : "Nothing went out yet"), h("p", { class: "mute" }, q || kind ? "Private searches of others are on the list, but cannot be looked for." : "Each search and each page that is opened will be listed here, with who asked for it."))); add(first);
  }

  Co.page("web", { title: "Online", icon: "web", async render(el, r) {
    const tab = r.q.get("tab"), id = r.id;
    if (/^collect\/[0-9a-f]{12}$/.test(id)) return oneCollect(el, id.slice(8)); if (/^[0-9a-f]{12}$/.test(id)) return oneResearch(el, id);
    if (id) throw new Co.Fail("There is nothing with that address.", 404);
    const s = await state(); return tab === "collect" ? collectList(el, s) : tab === "out" ? outList(el, s, r) : researchList(el, s);
  } });

  /* ---- a report that was put in Docs still opens the words behind a claim ---- */
  document.addEventListener("click", (e) => { const at = e.target.closest?.('.dx-at[data-kind="web"]'), m = /^netie:web\/([0-9a-f]{12})\.(\d+)$/.exec(at?.dataset.to || ""); if (!m) return; e.preventDefault(); e.stopImmediatePropagation(); Co.act(() => wordsSheet(m[1], [Number(m[2])])); }, true);

  /* ---- Home: what waits for a yes, and reports nobody has looked at ---- */
  Look.needs("web", async () => {
    const [s, got] = await Promise.all([state(), api("/web/research?limit=20")]), glyph = () => h("span", { class: "q__i" }, icon("web"));
    return [...s.asks.map((a) => ({ id: "web-ask-" + a.id, ref: "web/" + a.id, order: 1, who: glyph, title: "May this go out?", line: a.text, at: a.at, open: a.job ? (a.kind === "collect" ? "web/collect/" : "web/") + a.job : "web", view: (el) => el.append(askCard(a, s.kinds, () => Co.refresh())) })),
      ...got.items.filter((x) => x.state === "done" && !x.seen && Date.now() - Co.stamp(x.ended_at) < 3 * 864e5).map((x) => ({ id: "web-" + x.id, ref: "report/" + x.id, order: 2, who: glyph, title: "Report ready", line: x.title, at: x.ended_at, open: "web/" + x.id, view: (el) => el.append(h("h2", {}, x.title), h("p", {}, x.first || "Nothing was found that stands."), link("Read the report", "#/web/" + x.id, "btn btn--main")), done: async () => { await api("/web/research/" + enc(x.id)); } }))];
  });
  Look.command?.((q) => q.trim().length > 7 && STATE?.search.ready ? [{ name: `Research online: ${q.trim()}`, icon: "web", last: true, go: () => { kept.q = q.trim(); Co.go("web"); } }] : []);
  Co.web = { words: wordsSheet };
})();

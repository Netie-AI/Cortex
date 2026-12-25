"use strict";
/* Machines. First what an owner asks: what stands still, for how long, why, and what waits for it. Then the readings behind that.

   The server works out how each machine stands (machines.py) and this page only shows it. It asks again every ten seconds. Between two
   answers the age of a reading goes on counting here, and when no answer comes at all a machine stops looking alive on its own: what is
   old is drawn hollow. There is no button on this page that goes to a machine. Text from the server only goes in as text nodes.
   For other parts: Co.machines.card(id) gives the small card of a machine, Co.machines.places() what stands where in the warehouse. */
(() => {
  const { h, svg, btn, api, link, some } = Co, icon = Look.icon, enc = encodeURIComponent, EVERY = 10000;
  const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
  Object.assign(Look.ICONS, { machines: "M4 19.500V11l5 3V11l5 3V5h5.500v14.500zM8 16.500h.01M12 16.500h.01M16 16.500h.01", eye: "M3.500 12s3-5.500 8.500-5.500S20.500 12 20.500 12s-3 5.500-8.500 5.500S3.500 12 3.500 12M12 9.500a2.500 2.500 0 1 0 0 5 2.500 2.500 0 0 0 0-5" });
  const fill = (el, ...kids) => { el.replaceChildren(); return Co.add(el, kids); };
  const long = (s) => { s = Math.max(0, Math.floor(s)); const n = (v, w) => `${v.toLocaleString("en-GB")} ${w}${v === 1 ? "" : "s"}`; if (s < 60) return n(s, "second"); if (s < 5400) return n(Math.floor(s / 60), "minute"); if (s < 172800) { const m = Math.floor(s / 60) % 60; return n(Math.floor(s / 3600), "hour") + (s < 43200 && m ? " " + n(m, "minute") : ""); } return n(Math.floor(s / 86400), "day"); };
  const short = (s) => s < 60 ? "under 1 min" : s < 3600 ? Math.round(s / 60) + " min" : `${Math.floor(s / 3600)} h${Math.round(s / 60) % 60 ? " " + Math.floor(s / 60) % 60 + " min" : ""}`;

  let D = null, got = 0, timer = 0, tick = 0, draw = null, seen = "";   /* the last answer, when it came, and how the open page draws it */
  const since = () => (performance.now() - got) / 1000, ageOf = (c) => c.age === null ? null : c.age + since(), oldNow = (c) => c.age === null || ageOf(c) > c.quiet;
  const stateOf = (c) => ["runs", "stopped", "sensor"].includes(c.state) && oldNow(c) ? "quiet" : c.state, toneOf = (c) => oldNow(c) && c.tone !== "old" ? "old" : c.tone;
  const newsOf = (c) => c.age === null ? "No reading yet" : `Read ${long(ageOf(c))} ago`, shortOf = (c) => oldNow(c) && c.state !== "quiet" && c.state !== "never" ? `No news, ${short(ageOf(c))}` : c.short;

  /* ---- a machine as a small painted block. Its lamp says how it stands; without news it is only an outline ---- */
  const SHAPES = {
    press: [["a", "M14 58V12h50v14H34v18h34v14z"], ["b", "M64 12l8-6v14l-8 6zM68 44l8-6v14l-8 6z"], ["c", "M14 12l8-6h50l-8 6z"], ["d", "M44 26h12v9H44z"]],
    packer: [["a", "M8 40h64v8H8zM14 48h6v10h-6zM60 48h6v10h-6z"], ["b", "M72 40l6-5v8l-6 5z"], ["c", "M8 40l6-5h64l-6 5z"], ["d", "M18 24h15v13H18zM42 24h15v13H42z"]],
    compressor: [["a", "M12 34a8 8 0 0 1 8-8h42a8 8 0 0 1 8 8v8a8 8 0 0 1-8 8H20a8 8 0 0 1-8-8zM20 50h6v8h-6zM56 50h6v8h-6z"], ["c", "M20 26l6-5h42l-6 5z"], ["d", "M26 10h16v13H26z"], ["b", "M42 10l5-4v13l-5 4z"]],
    oven: [["a", "M10 16h52v42H10z"], ["b", "M62 16l12-7v42l-12 7z"], ["c", "M10 16l12-7h52l-12 7z"], ["d", "M18 28h36v18H18z"]],
    sensor: [["a", "M8 20h48v38H8z"], ["b", "M56 20l18-10v38L56 58z"], ["c", "M8 20l18-10h48L56 20z"], ["d", "M34 30h14v28H34z"]],
    machine: [["a", "M16 14h36v44H16z"], ["b", "M52 14l12-7v44l-12 7z"], ["c", "M16 14l12-7h36l-12 7z"], ["d", "M22 22h24v12H22z"]],
  };
  const picture = (c, size = 84) => svg("svg", { viewBox: "0 0 84 62", width: size, height: size * 62 / 84, class: "mc-pic", "aria-hidden": "true" }, (SHAPES[c.kind] || SHAPES.machine).map(([k, d]) => svg("path", { class: "mc-" + k, d })), svg("circle", { class: "mc-lamp", cx: 76, cy: 8, r: 5.5 }));
  const lamp = (tone) => h("i", { class: "mc-dot", "data-tone": tone, "aria-hidden": "true" });

  /* ---- keeping up ---- */
  function take(d) { D = d; got = performance.now(); }
  function stay(el, path, paint) {
    clearInterval(timer); clearInterval(tick); draw = paint; seen = "";
    const here = () => el.isConnected || !seen, off = () => { clearInterval(timer); clearInterval(tick); };
    timer = setInterval(async () => { if (seen && !el.isConnected) return off(); if (document.hidden || document.querySelector("dialog[open]")) return; try { take(await api(path)); paint(); } catch { ages(el); } }, EVERY);
    tick = setInterval(() => { if (el.isConnected) seen = "on"; else if (seen) return off(); if (here()) ages(el); }, 1000); paint();
  }
  /* Every second: the ages go on, and what got old while no answer came stops looking alive. */
  function ages(el) {
    for (const n of el.querySelectorAll("[data-machine]")) { const c = (D.machines || [D.machine]).find((x) => x && x.id === n.dataset.machine); if (!c) continue; n.dataset.tone = toneOf(c); n.dataset.state = stateOf(c); const a = n.querySelector("[data-news]"), b = n.querySelector("[data-short]"); if (a) a.textContent = newsOf(c); if (b) b.textContent = shortOf(c); }
    const gone = el.querySelector(".mc-gone"); if (gone) { gone.hidden = since() < 45; gone.textContent = `This page has had no answer for ${long(since())}. What stands here is from then.`; }
  }
  const lines = () => [h("p", { class: "mc-feed mc-gone", role: "status", hidden: true }), D.feed?.said && h("p", { class: "mc-feed", "data-feed": D.feed.state, role: "status" }, D.feed.said),
    D.made_up && h("div", { class: "mc-made" }, h("span", {}, h("b", {}, "These machines are made up."), D.trying ? " So you can see how it looks. Nothing here is real, and nothing is written down." : " They come from the simulator."), D.trying && D.can_change && btn("Take them away", endTry, { class: "btn--small" }))];
  const endTry = () => Co.act(async () => { await api("/machines/try", { method: "DELETE" }); if (Co.route().id) Co.go("machines"); else await Co.refresh(); Co.said("The made-up machines are gone"); });

  /* ---- the floor ---- */
  let find = "", all = false;
  function floor(el) {
    const at = document.activeElement?.id === "mcFind" ? document.activeElement.selectionStart : null, top = D.machines.filter((c) => c.order < 2), shown = all ? top : top.slice(0, 6), many = D.machines.length > 24, low = find.trim().toLowerCase();
    const lanes = new Map(); for (const c of D.machines) { if (low && !`${c.name} ${c.line} ${c.area} ${c.id}`.toLowerCase().includes(low)) continue; const k = (D.sites > 1 ? c.site + ", " : "") + (c.line || c.area || "The floor"); if (!lanes.has(k)) lanes.set(k, []); lanes.get(k).push(c); }
    const name = new Intl.Collator("en", { numeric: true }).compare;
    fill(el, Co.head("Machines", null, D.can_change && btn("Add a sensor", () => Co.act(newSensor)), btn("Ask about the machines", () => Co.askAbout("the machines"), { class: "btn--quiet only-wide money-only" })), lines(), top.length === 1 ? hero(top[0]) : h("p", { class: "mc-said" }, D.said),
      top.length > 1 && h("ul", { class: "mc-need", "aria-label": "What needs somebody" }, shown.map(needs), top.length > shown.length && h("li", { class: "mc-more" }, btn(`Show all ${top.length}`, () => { all = true; floor(el); }, { class: "btn--small btn--quiet" }))),
      many && h("input", { id: "mcFind", class: "input mc-find", type: "search", placeholder: "Find a machine or a line", "aria-label": "Find a machine or a line", value: find, oninput: (e) => { find = e.target.value; floor(el); } }),
      h("div", { class: "mc-floor" }, [...lanes].sort((a, b) => name(a[0], b[0])).map(([k, cs]) => h("section", { class: "mc-lane", "aria-label": k }, h("h2", {}, k, cs[0].area && cs[0].area !== k && cs.every((c) => c.area === cs[0].area) && h("small", {}, cs[0].area)), h("div", { class: "mc-row" }, cs.sort((a, b) => name(a.name, b.name)).map(tile)))), low && !lanes.size && h("p", { class: "mute" }, `Nothing here is called ${find.trim()}.`)),
      D.more && h("p", { class: "mute" }, "There are more machines than this page can show. These are the first 500."), h("p", { class: "mc-foot" }, "Netie only reads the machines. Nothing here can start, stop or set one."));
    if (at !== null) { const f = el.querySelector("#mcFind"); f?.focus(); f?.setSelectionRange(at, at); } ages(el);
  }
  const tile = (c) => h("a", { class: "mc-tile", href: "#/machines/" + enc(c.id), "data-machine": c.id, "data-tone": toneOf(c), "data-state": stateOf(c), "data-row": c.id, title: c.headline }, picture(c), h("b", {}, c.name), h("span", { "data-short": "" }, shortOf(c)), h("small", { "data-news": "" }, newsOf(c)));
  const why = (c) => [c.reason && `The machine says: ${c.reason}.`, ...c.waits.slice(0, 2).map((w) => w.said), c.waits.length > 2 && `${some(c.waits.length - 2, "more thing")} wait for it.`, c.cost, ...c.warns.filter((w) => w !== c.headline)].filter(Boolean).join(" ");
  const needs = (c) => h("li", { "data-machine": c.id, "data-tone": toneOf(c) }, lamp(), h("div", {}, h("a", { href: "#/machines/" + enc(c.id) }, c.state === "sensor" ? `${c.name}: ${c.headline.charAt(0).toLowerCase() + c.headline.slice(1)}` : c.headline), h("p", {}, why(c) || (c.state === "stopped" ? "The machine gave no reason." : ""), " ", h("small", { "data-news": "" }, newsOf(c)))), D.can_change && !D.trying && h("div", { class: "acts" }, btn("Make a task", () => task(c), { class: "btn--small" })));
  /* One machine that needs somebody: the whole story in one place, and not twice. */
  const hero = (c) => h("section", { class: "mc-hero", "data-machine": c.id, "data-tone": toneOf(c) }, lamp(), h("div", {}, h("p", { class: "mc-said" }, h("a", { href: "#/machines/" + enc(c.id), "data-row": c.id }, c.state === "sensor" ? `${c.name}: ${c.headline.charAt(0).toLowerCase() + c.headline.slice(1)}` : c.headline), rest(c)), h("p", { class: "mc-why" }, why(c) || (c.state === "stopped" ? "The machine gave no reason." : ""), " ", h("small", { class: "mute", "data-news": "" }, newsOf(c))), D.can_change && !D.trying && h("div", { class: "acts" }, btn("Make a task", () => task(c)), btn("When it stops", () => Co.act(() => whenIt(c)), { class: "btn--quiet" }))));
  const rest = (c) => { const n = D.machines.filter((x) => x.id !== c.id && ["quiet", "never"].includes(x.state)); return n.length ? ` There is no news from ${n.length === 1 ? n[0].name : n.length + " others"}.` : ""; };
  const task = (c) => Co.act(() => Co.taskForm(null, { title: (c.state === "stopped" ? `${c.name} stands still${c.reason ? ": " + c.reason : ""}` : `Look at ${c.name}`).slice(0, 200), due_on: Co.iso() }));

  /* ---- a new sensor: its part number in, the wiring and the program for the board out. A person wires it; nothing goes to a board from here ---- */
  async function newSensor() {
    const { parts } = await api("/machines/sensors"), list = h("datalist", { id: "mcParts" }, parts.map((p) => h("option", { value: p.part }, p.what)));
    const form = Co.form({
      title: "Add a sensor", intro: "Type the part number printed on it. You get the wiring, the program for a small ESP32 board, and the line that Netie reads it with.", ok: "Show me how",
      fields: [{ name: "part", label: "Part number", hint: "Such as DHT22, HX711 or 4-20 mA", max: 80 }, { name: "name", label: "What you call it", hint: "Such as Cold room 1", max: 60 }, { name: "address", label: "Its address in your network", hint: "Such as 192.168.1.50. Keep this address for the board in your router", max: 120 }],
      submit: async (_, now) => { const k = await api("/machines/sensors/kit" + Co.qs(now)); document.getElementById("coBox").close(); sensorKit(k); return false; },
    });
    form.append(list); form.elements.part.setAttribute("list", "mcParts");
  }
  function sensorKit(k) {
    const copy = (text, what) => btn("Copy", () => Co.act(async () => { await navigator.clipboard.writeText(text); Co.said(`${what} copied`); }), { class: "btn--small" });
    const save = (name, text) => btn(`Save ${name}`, () => { const a = h("a", { href: URL.createObjectURL(new Blob([text], { type: "text/plain" })), download: name }); document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 5000); }, { class: "btn--small" });
    const block = (label, text) => h("pre", { class: "mc-code", tabindex: 0, "aria-label": label }, text);
    const s = Look.sheet({ wide: true, title: `${k.name}: ${k.part}`, body: h("div", { class: "mc-kit" }, h("p", { class: "mute" }, `${k.what}. Netie will read ${k.reads.map((r) => r.label.toLowerCase() + (r.unit ? ` in ${r.unit}` : "")).join(", ")}.`),
      h("h3", {}, "1. Wire it to the ESP32"), h("table", { class: "grid" }, h("tbody", {}, k.wires.map(([a, b]) => h("tr", {}, h("th", { scope: "row" }, a), h("td", {}, b))))), k.note && h("p", { class: "mc-note" }, k.note),
      h("h3", {}, "2. Put the program on the board"), h("p", { class: "mute" }, "Save it in a folder of the same name. Beside it make a file secrets.h with your Wi-Fi name and password. They stay on your computer and never come here."), block("The program", k.sketch), h("div", { class: "acts" }, copy(k.sketch, "The program"), save(k.file, k.sketch)),
      h("p", { class: "mute" }, "Then, with the board on a USB cable. COM3 is the port, look up yours:"), block("What to type", k.send.join("\n")), h("div", { class: "acts" }, copy(k.send.join("\n"), "The lines")),
      h("h3", {}, "3. Add it to the sheet of the plant"), block("The lines of the sheet", k.sheet), h("div", { class: "acts" }, copy(k.sheet, "The lines"), save(`${k.id}.csv`, k.sheet)), h("p", { class: "mute" }, "After that it stands on this page with its readings. Compare the first one with something you trust.")),
      actions: [btn("Close", () => s.close())] });
  }

  function nothing(el) {
    const away = D.state === "away";
    fill(el, Co.head("Machines"), h("div", { class: "blank mc-hello" }, h("div", { class: "mc-row mc-row--hello" }, ["press", "packer", "compressor", "oven"].map((kind) => h("span", { class: "mc-tile", "data-tone": "old" }, picture({ kind }, 72)))), h("h2", {}, away ? "Nobody knows how the machines stand" : "See what stands still, and what it holds up"),
      h("p", { class: "mute" }, away ? D.said : "Netie reads your machines and says in plain words what stopped, for how long, and what waits for it. It only reads: it can never start, stop or set a machine."),
      h("div", { class: "acts" }, away ? btn("Try again", () => Co.refresh(), { class: "btn--main" }) : D.can_change && btn("Look at made-up machines", () => Co.act(async () => { await api("/machines/try", { json: {} }); await Co.refresh(); }), { class: "btn--main" }), !away && D.can_change && btn("Add a sensor", () => Co.act(newSensor)))),
      !away && Co.section("To see your own", null, h("ol", { class: "mc-steps" }, h("li", {}, h("b", {}, "At the plant. "), "Whoever looks after the machines fills in one sheet: each machine, where its values are read, and in which unit. A small program beside the machines then reads them and keeps the readings in a database of yours."), h("li", {}, h("b", {}, "In your business data. "), "Connect that database there, to read only and live. Nothing else has to be set here."), h("li", {}, h("b", {}, "Here. "), "Say what an hour of standing still costs, when a machine is meant to run, and which order or task waits for it.")), h("p", { class: "mute" }, "The steps for the plant are in plant/README.md of this program.")));
  }

  /* ---- one machine ---- */
  function clock(tz) { const f = (o) => { try { return new Intl.DateTimeFormat("en-GB", { timeZone: tz || undefined, ...o }); } catch { return new Intl.DateTimeFormat("en-GB", o); } }, t = f({ hour: "2-digit", minute: "2-digit" }), d = f({ weekday: "short", day: "numeric", month: "short" }); return { time: (x) => t.format(new Date(x)), day: (x) => d.format(new Date(x)), both: (x) => `${d.format(new Date(x))}, ${t.format(new Date(x))}` }; }
  function one(el) {
    const c = D.machine, T = clock(c.time_zone), other = c.time_zone && Intl.DateTimeFormat().resolvedOptions().timeZone !== c.time_zone, today = c.today, plain = c.signals.filter((s) => s.role === ""), open = new Set([...el.querySelectorAll("details[open]")].map((d) => d.dataset.k));
    fill(el, h("header", { class: "head mc-head", "data-machine": c.id, "data-tone": toneOf(c), "data-state": stateOf(c) }, picture(c, 96), h("div", {}, h("h1", { "data-record": c.id }, c.name), h("p", { class: "lead" }, [c.line, c.area, D.renamed && `called ${D.renamed.from} before`].filter(Boolean).join(", ") || c.site), h("p", { class: "mc-news" }, h("small", { "data-news": "" }, newsOf(c)))), D.can_change && !D.trying && h("div", { class: "acts" }, btn("Make a task", () => task(c)), btn("When it stops", () => Co.act(() => whenIt(c))))),
      h("p", { class: "mc-said" }, c.headline), why(c) && h("p", { class: "mc-why" }, why(c)), lines(), D.missing && h("p", { class: "mc-feed", "data-feed": "away" }, D.missing),
      h("div", { class: "mc-week" }, week(), today && Co.section("Today", null, facts([["Ran", short(today.running_s)], ["Stood still", today.stopped_s ? `${short(today.stopped_s)}, ${some(today.stops, "stop")}` : "not at all"], today.unknown_s > 59 && ["Not known", short(today.unknown_s)], today.made !== null && ["Made", today.made.toLocaleString("en-GB")]])),
        D.days.length > 1 && Co.section("By day", null, days(D.days.slice(1, 7)))),
      D.stretches.length > 0 && Co.section("The last 24 hours", other ? `Times are at the plant (${c.time_zone.replace(/_/g, " ")}).` : null, strip(c, T)),
      h("div", { class: "mc-cols" }, h("div", {},
        D.charts.filter((s) => s.points.some((p) => p[0] >= D.span[0])).map((s) => Co.section(s.label + (s.unit ? `, ${s.unit}` : ""), s.note ? `The last one is ${s.note}.` : s.warns || `Now ${s.said}.${limits(s)}`, chart(s, T))),
        plain.filter((s) => !D.charts.some((x) => x.metric === s.metric)).map((s) => Co.section(s.label, null, h("p", { class: "mute" }, s.note ? s.note[0].toUpperCase() + s.note.slice(1) + "." : `Now ${s.said}. There is no reading from the last 24 hours to draw.`))),
        c.state !== "sensor" && Co.section(["Stops", D.stops_total], null, D.stops.length ? h("div", { class: "scroll", tabindex: 0, role: "region", "aria-label": "Stops" }, h("table", { class: "grid" }, h("thead", {}, h("tr", {}, ["When", "How long", "Why"].map((x) => h("th", {}, x)))), h("tbody", {}, D.stops.map((s) => h("tr", {}, h("td", {}, T.both(s.from)), h("td", {}, s.to ? s.lasted : `${s.lasted}, not over`), h("td", { class: s.known ? null : "mute" }, s.reason, s.after && h("small", { class: "mute" }, " " + s.after))))))) : h("p", { class: "mute" }, "It has not stopped in the time that is kept."), D.stops_total > D.stops.length && h("div", { class: "mc-rest" }, h("p", { class: "mute" }, `${D.stops.length} of ${D.stops_total} stops are shown.`), h("a", { class: "btn btn--small", href: `#/machines/${enc(c.id)}?stops=all` }, `Show the other ${D.stops_total - D.stops.length}`)))),
      h("aside", {}, Co.section("What you say about it", null, ours(c)),
        h("details", { class: "steps", "data-k": "how", open: open.has("how") }, h("summary", {}, "How it is read"), h("dl", { class: "facts mc-tech" }, c.signals.map((s) => h("div", {}, h("dt", {}, s.label), h("dd", {}, h("b", {}, s.said || "nothing"), s.note && h("span", { class: "mc-warn" }, " " + s.note), h("small", {}, [s.source, s.scaling, s.every && `every ${s.every} s`, s.read_at && `read ${T.both(s.read_at)}`].filter(Boolean).join(", "))))))))));
    ages(el);
  }
  /* Today and the six days before: hours, and money when the server says it (a person said what an hour costs, and Money is on). */
  const week = () => { const w = D.week; return w && Co.section("Last 7 days", `${Co.niceDay(w.from)} to ${Co.niceDay(w.to)}`, h("p", { class: "mc-total" }, w.stopped_s ? `Stood still ${w.lasted}` : "It did not stop"), w.stops > 0 && h("p", { class: "mute" }, some(w.stops, "stop")), w.cost && h("p", { class: "mc-money" }, w.cost)); };
  const limits = (s) => s.warn_above !== null && s.warn_below !== null ? ` It should be from ${s.warn_below} to ${s.warn_above}.` : s.warn_above !== null ? ` It should not go above ${s.warn_above}.` : s.warn_below !== null ? ` It should not go below ${s.warn_below}.` : "";
  const facts = (rows) => h("dl", { class: "facts" }, rows.filter(Boolean).map(([a, b]) => h("div", {}, h("dt", {}, a), h("dd", {}, b))));
  const days = (list) => { const most = Math.max(...list.map((d) => d.stopped_s), 1); return h("table", { class: "mc-days" }, h("caption", { class: "sr" }, "How long it stood still each day"), h("tbody", {}, list.map((d) => h("tr", {}, h("th", { scope: "row" }, Co.niceDay(d.day)), h("td", {}, h("i", { style: `width:${Math.max(d.stopped_s ? 2 : 0, 100 * d.stopped_s / most)}%` })), h("td", {}, d.stopped_s ? short(d.stopped_s) : "no stop"))))); };

  /* How it stood, as one band. What nobody knows is hatched, also from the last reading to now. */
  function strip(c, T) {
    const [a, b] = D.span, at = (x) => 100 * (Math.max(a, Math.min(b, x)) - a) / (b - a), secs = (x) => new Date(x).getTime() / 1000, WORD = { runs: "Running", stopped: "Stopped", unknown: "Not known" };
    const parts = D.stretches.map((s) => ({ state: s.state, from: secs(s.from), to: secs(s.to) })).sort((x, y) => x.from - y.from), end = parts.at(-1), gap = end && b - end.to; if (end && gap > 0) { if (gap <= c.quiet) end.to = b; else parts.push({ state: "unknown", from: end.to, to: b }); }
    const say = h("p", { class: "mute mc-say", "aria-live": "off" }), rest = () => fill(say, ["runs", "stopped", "unknown"].filter((k) => parts.some((p) => p.state === k)).map((k) => h("span", {}, h("i", { class: "mc-key", "data-s": k }), WORD[k]))); rest();
    const told = (p) => () => { say.textContent = `${WORD[p.state]} from ${T.time(p.from * 1000)} to ${p.to >= b ? "now" : T.time(p.to * 1000)}, ${long(p.to - p.from)}`; }, hours = []; for (let x = Math.ceil(a / 14400) * 14400; x < b; x += 14400) if (at(x) > 3 && at(x) < 97) hours.push(x);
    return h("div", { class: "mc-strip" }, h("div", { class: "mc-band", role: "img", "aria-label": `Stopped ${some(parts.filter((p) => p.state === "stopped").length, "time")} in the last 24 hours. The table of stops below says when.`, onpointerleave: rest }, parts.map((p) => h("i", { "data-s": p.state, style: `left:${at(p.from)}%;width:${Math.max(.25, at(p.to) - at(p.from))}%`, onpointerenter: told(p), onpointerdown: told(p) }))),
      h("div", { class: "mc-hours", "aria-hidden": "true" }, hours.map((x) => h("span", { style: `left:${at(x)}%` }, T.time(x * 1000)))), say);
  }

  /* One signal over 24 hours. A step without a reading is a gap in the line, never a straight line across. */
  function chart(s, T) {
    const box = h("div", { class: "chart mc-chart" }), tip = h("div", { class: "tip", hidden: true }), [a, b] = D.span, P = s.points.filter((p) => p[0] >= a); let width = 0, i = -1; const said = (v) => `${v.toLocaleString("en-GB", { maximumFractionDigits: Math.abs(v) < 10 ? 2 : 1 })}${s.unit ? " " + s.unit : ""}`;
    function paint() {
      const W = width, H = 176, L = 46, R = 12, Tp = 10, B = 24; let lo = Math.min(...P.map((p) => p[2] ?? p[1])), hi = Math.max(...P.map((p) => p[3] ?? p[1])); const wide = Math.max(hi - lo, Math.abs(hi) * .02, .1);
      for (const w of [s.warn_below, s.warn_above]) if (w !== null && w > lo - wide * 1.5 && w < hi + wide * 1.5) { lo = Math.min(lo, w); hi = Math.max(hi, w); }
      const raw = Math.max(hi - lo, wide) / 3, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((k) => k >= raw), bot = Math.floor(lo / step) * step, top = Math.max(bot + step, Math.ceil(hi / step) * step);
      const x = (t) => L + (t - a) * (W - L - R) / (b - a), y = (v) => Tp + (top - v) * (H - Tp - B) / (top - bot), run = []; P.forEach((p, k) => { if (!k || p[0] - P[k - 1][0] > 900) run.push([]); run.at(-1).push(p); });
      const el = svg("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: "img", tabindex: 0, "aria-label": `${s.label} over the last 24 hours, from ${said(Math.min(...P.map((p) => p[2] ?? p[1])))} to ${said(Math.max(...P.map((p) => p[3] ?? p[1])))}, last ${said(P.at(-1)[1])} at ${T.time(P.at(-1)[0] * 1000)}. Use the arrow keys to read it.` });
      for (let v = bot; v <= top + step / 2; v += step) el.append(svg("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), class: "grid" }), svg("text", { x: L - 8, y: y(v) + 4, "text-anchor": "end" }, Number(v.toFixed(6)).toLocaleString("en-GB")));
      const every = W < 480 ? 21600 : 14400; for (let t = Math.ceil(a / every) * every; t < b; t += every) if (x(t) > L + 14 && x(t) < W - R - 14) el.append(svg("text", { x: x(t), y: H - 6, "text-anchor": "middle" }, T.time(t * 1000)));
      for (const [w, word] of [[s.warn_above, "not above"], [s.warn_below, "not below"]]) if (w !== null && w >= bot && w <= top) el.append(svg("line", { class: "mc-limit", x1: L, x2: W - R, y1: y(w), y2: y(w) }), svg("text", { x: W - R, y: y(w) + (word === "not above" ? -5 : 14), "text-anchor": "end" }, `${word} ${w}`));
      for (const r of run) el.append(svg("path", { class: "past", d: r.length > 1 ? "M" + r.map((p) => `${x(p[0]).toFixed(1)} ${y(p[1]).toFixed(1)}`).join("L") : `M${x(r[0][0]) - 1} ${y(r[0][1])}h2` }));
      const last = P.at(-1); el.append(svg("circle", { class: "dot" + (s.old ? " dot--old" : ""), cx: x(last[0]), cy: y(last[1]), r: 4.5 }));
      const hair = svg("line", { class: "hair", y1: Tp, y2: H - B, visibility: "hidden" }), spot = svg("circle", { class: "dot", r: 4.5, visibility: "hidden" }); el.append(hair, spot);
      const show = (k) => { i = k; const on = k >= 0 ? "visible" : "hidden"; hair.setAttribute("visibility", on); spot.setAttribute("visibility", on); tip.hidden = k < 0; if (k < 0) return; const p = P[k]; hair.setAttribute("x1", x(p[0])); hair.setAttribute("x2", x(p[0])); spot.setAttribute("cx", x(p[0])); spot.setAttribute("cy", y(p[1])); tip.replaceChildren(h("b", {}, said(p[1])), h("span", {}, `${T.time(p[0] * 1000)}, ${said(p[2])} to ${said(p[3])}`)); tip.style.left = Math.max(0, Math.min(W - tip.offsetWidth, x(p[0]) - tip.offsetWidth / 2)) + "px"; };
      const near = (e) => { const t = a + (e.clientX - el.getBoundingClientRect().left - L) * (b - a) / (W - L - R); let k = 0; P.forEach((p, n) => { if (Math.abs(p[0] - t) < Math.abs(P[k][0] - t)) k = n; }); show(k); };
      el.addEventListener("pointermove", near); el.addEventListener("pointerdown", near); el.addEventListener("pointerleave", () => show(-1)); el.addEventListener("blur", () => show(-1)); el.addEventListener("keydown", (e) => { const by = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (by) { e.preventDefault(); show(Math.max(0, Math.min(P.length - 1, (i < 0 ? P.length : i) + by))); } });
      box.replaceChildren(el, tip);
    }
    new ResizeObserver(([e]) => { const w = Math.floor(e.contentRect.width); if (w && w !== width) { width = w; paint(); } }).observe(box); return box;
  }

  /* ---- what a person says about it: cost, hours, place, what waits ---- */
  function ours(c) {
    const a = D.about, can = D.can_change && !D.trying, hours = a.from_at && `${a.from_at} to ${a.to_at}` + (a.days.length ? ", " + a.days.map((d) => DAYS[d].slice(0, 3)).join(", ") : ", every day");
    return h("div", {}, facts([a.cost !== undefined && ["An hour costs", a.cost ? Co.money(a.cost, a.currency) : "not said"], ["Meant to run", hours || "day and night"], a.place_code && ["Stands at", h("a", { href: "#/stock?at=" + enc(a.place) }, a.place_code)], ["Waits for it", c.all_waits.length ? h("ul", { class: "mc-waits" }, c.all_waits.map((w) => h("li", {}, w.go ? link(w.name, "#/" + w.go) : w.name, h("small", { class: w.late ? "mc-warn" : "mute" }, " " + w.said.replace(w.name, "").trim()), can && w.ref && Co.moreBtn(w.name, () => [{ text: "It does not wait for this", icon: "close", run: () => wait(c, w, false) }])))) : "nothing"]]),
      can && h("div", { class: "acts" }, btn("Change", () => Co.act(() => change(c)), { class: "btn--small" }), btn("Add what waits", () => Co.act(() => pick(c)), { class: "btn--small" })), !can && D.trying && h("p", { class: "mute small" }, "With machines of your own you fill this in here."));
  }
  const again = (d) => { take({ ...d, can_change: D.can_change }); draw?.(); };
  const wait = (c, w, on) => Co.act(async () => { again(await api(`/machines/${enc(c.id)}/waits`, { json: { kind: w.kind, ref: w.ref, on } })); Co.said(on ? `${w.name} waits for ${c.name}` : "Taken off", { text: "Undo", run: () => wait(c, w, !on) }); });
  async function pick(c) {
    const got_ = (await api("/machines/choices")).waits.filter((w) => !c.all_waits.some((x) => x.kind === w.kind && x.ref === w.ref)), list = h("div", { class: "mc-pick" }), box = h("input", { class: "input", type: "search", placeholder: "Find an order, a task or a deal", "aria-label": "Find an order, a task or a deal", oninput: () => paint() });
    const paint = () => { const low = box.value.trim().toLowerCase(), hit = got_.filter((w) => w.name.toLowerCase().includes(low)).slice(0, 40); fill(list, hit.length ? hit.map((w) => h("button", { type: "button", class: "menu__i", onclick: () => { s.close(); wait(c, w, true); } }, h("span", {}, w.name), h("small", { class: "mute" }, w.said.replace(w.name, "").trim().replace(/\.$/, "")))) : h("p", { class: "mute" }, got_.length ? "Nothing open is called that." : "There is no open order, task or deal.")); };
    const s = Look.sheet({ title: `What waits for ${c.name}?`, body: [box, list], actions: [btn("Close", () => s.close())] }); paint(); box.focus();
  }
  async function change(c) {
    const a = D.about, { places } = await api("/machines/choices"); return Co.form({
      title: c.name, intro: "This is what you say about the machine. Nothing of it goes to the machine.", ok: "Save", values: { ...a, days: a.days.length ? a.days.join(",") : "" },
      fields: [{ name: "cost", label: "What an hour of standing still costs", hint: "Leave it empty, and no cost is spoken of", mode: "decimal", half: true, max: 20 }, { name: "currency", label: "Currency", options: [["", "Choose"], ...["MYR", "SGD", "USD", "EUR", "GBP", "IDR", "THB", "CNY"].map((x) => [x, x])], half: true },
        { name: "from_at", label: "Meant to run from", hint: "Outside these hours a stop is no alarm. Both empty: day and night", type: "time", half: true }, { name: "to_at", label: "To", type: "time", half: true }, { name: "days", label: "On", options: [["", "Every day"], ["0,1,2,3,4", "Monday to Friday"], ["0,1,2,3,4,5", "Monday to Saturday"], ...(a.days.length && !["0,1,2,3,4", "0,1,2,3,4,5"].includes(a.days.join(",")) ? [[a.days.join(","), a.days.map((d) => DAYS[d].slice(0, 3)).join(", ")]] : [])], half: true },
        ...(places.length ? [{ name: "place", label: "Stands in the warehouse at", options: [["", "Not in the warehouse"], ...places.map((p) => [p.id, p.code])], half: true }] : [])],
      submit: async (f, now) => { again(await api("/machines/" + enc(c.id), { method: "PUT", json: { cost: now.cost, currency: now.currency, from_at: now.from_at, to_at: now.to_at, days: now.days ? now.days.split(",").map(Number) : [], ...(places.length ? { place: now.place } : {}), version: a.version } })); Co.said("Saved"); },
    });
  }

  /* ---- when it stops: one automation, set in one box ---- */
  async function whenIt(c) {
    const [opt, kept] = await Promise.all([api("/when/options"), api("/when")]), mine = kept.whens.filter((w) => w.machine === c.id || w.machine === ""), people = opt.people.length ? opt.people.map((p) => [p, Co.who(p)]) : [["person", "You"]];
    const tickBox = (on) => h("input", { type: "checkbox", class: "check", checked: on, onchange: () => paint() }), sel = (label, items) => h("select", { class: "input", "aria-label": label }, items.map(([v, t]) => h("option", { value: v }, t)));
    const min = h("input", { class: "input mc-min", type: "number", min: 1, max: 1440, value: 15, "aria-label": "Minutes" }), what = sel("What happens", [["stops", "stands still"], ["quiet", "gives no news"]]), err = h("p", { class: "err", role: "alert" });
    const tell = tickBox(true), who = sel("Who is told", people), make = tickBox(true), owner = sel("Who does the task", [["", "nobody yet"], ...people]), help = tickBox(opt.helpers.length > 0), helper = sel("Which helper", opt.helpers.map((x) => [x.id, x.name])), job = h("input", { class: "input", value: "Find out what is known about this and tell me what to do first", maxlength: 300, "aria-label": "What the helper should do" }), start = tickBox(false), flow = sel("Which work", opt.flows.map((x) => [x.id, x.name]));
    const row = (t, ...x) => h("div", { class: "mc-do" }, h("label", {}, t, x[0]), x.slice(1)), rows = [row(tell, "Tell", who), row(make, "Make a task for", owner), opt.helpers.length > 0 && row(help, "Give it to the helper", helper, job), opt.flows.length > 0 && row(start, "Start the work", flow)], paint = () => rows.filter(Boolean).forEach((r) => r.classList.toggle("is-off", !r.querySelector(".check").checked));
    const words = () => what.value === "stops" ? "{Machine} has stood still for {Minutes} minutes: {Reason}. {Waits}" : "There is no news from {Machine} for {Minutes} minutes";
    const save = async () => { try { const do_ = [tell.checked && { kind: "tell", person: who.value, text: words() }, make.checked && { kind: "task", text: what.value === "stops" ? "Get {Machine} running again: {Reason}" : "Find out why {Machine} gives no news", person: owner.value === "person" ? "" : owner.value, days: 0 }, help.checked && opt.helpers.length && { kind: "helper", helper: helper.value, text: job.value }, start.checked && opt.flows.length && { kind: "flow", flow: flow.value }].filter(Boolean); if (!do_.length) throw new Error("Choose at least one thing to do."); const made = await api("/when", { json: { when: { kind: "machine", machine: c.id, what: what.value, minutes: Math.round(Number(min.value)) }, do: do_ } }), id = made.id || made.when?.id; await api(`/when/${id}/switch`, { json: { on: true } }); s.close(); Co.said("Netie keeps an eye on it", { text: "Look at it", run: () => Co.go("tables/when/" + id) }); } catch (e) { err.textContent = e.message; } };
    const s = Look.sheet({ title: `When ${c.name} stops`, body: [h("div", { class: "mc-when" }, h("p", { class: "mc-line" }, "When it ", what, " for ", min, " minutes:"), rows, err, h("p", { class: "mute small" }, "Netie looks about every 20 seconds and does this once for each stop. A stop outside the hours it is meant to run counts for nothing."), mine.length > 0 && h("div", {}, h("h3", {}, "Already set"), h("ul", { class: "mc-set" }, mine.map((w) => h("li", {}, h("a", { href: "#/tables/when/" + w.id, onclick: () => s.close() }, w.sentence), h("small", { class: "mute" }, w.on ? "" : " Off")))))) ], actions: [btn("Cancel", () => s.close()), btn("Turn it on", save, { class: "btn--main" })] }); paint();
  }

  Co.page("machines", { title: "Machines", icon: "machines", async render(el, r) {
    const path = r.id ? "/machines/" + enc(r.id) + (r.q.get("stops") === "all" ? "?stops=all" : "") : "/machines";
    take(await api(path)); if (!r.id) { find = ""; all = false; }
    if (r.id) { el.classList.add("page--machine"); stay(el, path, () => one(el)); } else stay(el, "/machines", () => D.state === "ready" ? floor(el) : nothing(el));
  } });
  Co.machines = {
    places: () => api("/machines/places").then((x) => x.places, () => ({})),
    async card(id) { const d = await api("/machines"), c = d.machines.find((x) => x.id === id); return c ? h("a", { class: "mc-small", href: "#/machines/" + enc(id), "data-tone": c.tone }, picture(c, 44), h("span", {}, h("b", {}, c.headline), h("small", {}, [c.reason, c.waits[0]?.said, c.news].filter(Boolean).join(". ")))) : null; },
  };
  Look.needs("machines", async () => { const d = await api("/machines/needs").catch(() => ({ machines: [] })); return d.machines.map((c) => ({ id: "machine" + c.id, order: 2, late: true, who: () => h("span", { class: "mc-need__i", "data-tone": c.tone }, picture(c, 34)), title: c.headline, line: [c.reason, c.waits[0]?.said].filter(Boolean).join(". "), open: "machines/" + c.id, view: (el) => el.append(h("h2", {}, c.headline), h("p", { class: "pre__l" }, why(c) || "The machine gave no reason."), h("div", { class: "acts" }, btn("Open the machine", () => Co.go("machines/" + c.id), { class: "btn--main" }), btn("Make a task", () => task(c), { class: "writes" }))) })); });
})();

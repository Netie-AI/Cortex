"use strict";
/* Netie, the chat with one helper, on the customer screen. Everything from a model, a file or a
   person goes in through esc() or textContent. */
const $ = (id) => document.getElementById(id);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const S = { bots: [], cur: null, msgs: [], agents: [], asks: [], files: [], routines: [], templates: [], status: null, busy: false, draft: "", tab: "files", pending: [], stream: null, runId: null, tick: 0 };

/* The company this page was drawn for. The server refuses a change meant for another one. */
const Company = globalThis.NetieCompany = {
  now: null, switching: false,
  head: () => Company.now === null ? {} : { "x-netie-company": Company.now },
  seen(res, path, method) {
    const at = res.headers?.get?.("x-netie-company"); if (at === null || at === undefined) return;
    if (Company.now === null || (method === "PUT" && path === "/company/space")) { Company.now = at; return; }
    if (at !== Company.now && !Company.switching) { Company.switching = true; location.reload(); }
  },
};
async function api(path, opt = {}) {
  let res;
  try {
    res = await fetch("/crew" + path, opt.json === undefined ? { ...opt, headers: { ...opt.headers, ...Company.head() } } : { ...opt, method: opt.method || "POST", headers: { "content-type": "application/json", ...Company.head() }, body: JSON.stringify(opt.json) });
    Company.seen(res, path, opt.method);
  } catch { throw new Error("Netie did not answer. Check that it is running, then try again."); }
  if (!res.ok) {
    let why = "";
    try { const d = (await res.json()).detail; why = typeof d === "string" ? d : ""; } catch { /* no reason given */ }
    throw new Error(why || "That did not work (code " + res.status + "). Try again.");
  }
  return res.status === 204 ? null : res.json();
}
let toastTimer;
function toast(text) { $("toast").textContent = text; $("toast").hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => { $("toast").hidden = true; }, 5000); }
const safe = (fn) => async (...a) => { try { return await fn(...a); } catch (e) { toast(e.message); } };

/* ---- words ---- */
const bot = () => S.bots.find((b) => b.id === S.cur);
const initials = (n) => { const w = String(n || "?").trim().split(/\s+/); return ((w[0] || "?")[0] + (w[1] ? w[1][0] : "")).toUpperCase(); };
const FACES = ["#0d6b5c", "#2f5d8a", "#7a4a86", "#9a5a1a", "#4d6b1f", "#9b3b4a", "#3d5a63", "#5a4fa0"];
const faceColor = (b) => FACES[[...String(b.id || b.name)].reduce((n, c) => n + c.charCodeAt(0), 0) % FACES.length];
const face = (b, sm) => `<span class="face${sm ? " face--sm" : ""}${b.busy ? " is-busy" : ""}" style="--face:${faceColor(b)}" aria-hidden="true">${esc(initials(b.name))}</span>`;
function when(iso, long) {
  const d = new Date(iso); if (!iso || isNaN(d)) return "";
  const time = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if (d.toDateString() === new Date().toDateString()) return time;
  const day = d.toLocaleDateString([], { weekday: long ? "long" : undefined, day: "numeric", month: "short" });
  return long ? day + ", " + time : day;
}
const size = (n) => n < 1024 ? n + " bytes" : n < 1048576 ? Math.round(n / 1024) + " KB" : (n / 1048576).toFixed(1) + " MB";
const ext = (p) => (/\.([a-z0-9]{1,5})$/i.exec(p) || [, "file"])[1];
const fileChip = (p) => `<button class="file" type="button" data-file="${esc(p)}"><i>${esc(ext(p))}</i><span>${esc(p)}</span></button>`;

function md(src) {
  const inline = (s) => esc(s)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
  const cells = (l) => l.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
  const numeric = (c) => /^[A-Z]{0,3}\s?-?[\d,.]+%?$/.test(c) && /\d/.test(c);
  const L = String(src || "").replace(/\r/g, "").split("\n"), out = [];
  for (let i = 0; i < L.length;) {
    const l = L[i];
    if (/^\s*```/.test(l)) { const b = []; i++; while (i < L.length && !/^\s*```/.test(L[i])) b.push(L[i++]); i++; out.push(`<pre><code>${esc(b.join("\n"))}</code></pre>`); continue; }
    if (/^\s*\|.*\|\s*$/.test(l) && /^\s*\|[\s:|-]+\|\s*$/.test(L[i + 1] || "")) {
      const head = cells(l), rows = []; i += 2; while (i < L.length && /^\s*\|.*\|\s*$/.test(L[i])) rows.push(cells(L[i++]));
      out.push(table(head, rows, inline, numeric)); continue;
    }
    if (/^#{1,6}\s/.test(l)) { out.push(`<h3>${inline(l.replace(/^#+\s*/, ""))}</h3>`); i++; continue; }
    const m = /^\s*([-*]|\d+[.)])\s+/.exec(l);
    if (m) { const tag = /\d/.test(m[1]) ? "ol" : "ul", it = []; const start = parseInt(m[1], 10); while (i < L.length && /^\s*([-*]|\d+[.)])\s+/.test(L[i])) it.push("<li>" + inline(L[i++].replace(/^\s*([-*]|\d+[.)])\s+/, "")) + "</li>"); out.push(`<${tag}${tag === "ol" && start > 1 ? ` start="${start}"` : ""}>${it.join("")}</${tag}>`); continue; }
    if (!l.trim()) { i++; continue; }
    const p = [inline(l)]; i++;
    while (i < L.length && L[i].trim() && !/^\s*(```|\||#{1,6}\s|[-*]\s|\d+[.)]\s)/.test(L[i])) p.push(inline(L[i++]));
    out.push("<p>" + p.join("<br>") + "</p>");
  }
  return out.join("");
}
function table(head, rows, cell = esc, numeric = (c) => /^-?[\d,.]+$/.test(c)) {
  const isNum = head.map((_, i) => rows.length > 0 && rows.every((r) => !String(r[i] ?? "").trim() || numeric(String(r[i]).trim())));
  const row = (r, t) => "<tr>" + head.map((_, i) => `<${t}${isNum[i] ? ' class="num"' : ""}>${cell(String(r[i] ?? ""))}</${t}>`).join("") + "</tr>";
  return `<div class="scroll"><table><thead>${row(head, "th")}</thead><tbody>${rows.map((r) => row(r, "td")).join("")}</tbody></table></div>`;
}

/* ---- what the helper did, in plain words ---- */
const tail = (t) => String(t || "").split(".").pop();
function stepText(m) {
  const meta = m.meta || {}, a = meta.args || {}, t = tail(meta.tool), at = a.path || a.rel || a.pattern || "";
  if (m.role === "agent") { const w = meta.a2a || {}; const nice = (n) => n === "Manager" ? bot()?.name || "Manager" : String(n).replace(/_/g, " "); return { text: `${nice(w.from || "Helper")} to ${nice(w.to || "team")}`, more: m.content }; }
  const said = {
    ws_ls: "Looked through the files", ws_glob: "Looked through the files", ws_read: "Read " + at, ws_write: "Saved " + at, ws_edit: "Changed " + at,
    table_calc: "Worked out numbers from the tables", spawn_agent: "Brought in " + (a.name || "a teammate"), run_waves: "Split the work across the team",
    ask_agent: "Asked " + (a.to || a.name || "a teammate"), send_to_agent: "Sent work to " + (a.to || a.name || "a teammate"), broadcast: "Told the whole team", wait_for_replies: "Waited for the team",
    remember: "Remembered " + (a.name || "something"), recall: "Checked its notes", forget: "Forgot " + (a.name || "a note"),
    ask_business: "Asked your business data", cortex_insights: "Asked your business data", cortex_ask: "Asked your business data", web_fetch: "Opened " + (a.url || "a web page"),
    pointer_status: "Checked the computer", pointer_observe: "Looked at the screen", pointer_act: "Used the computer", desktop_see: "Looked at the screen", desktop_do: "Used the computer", finish: "Finished",
  }[t] || "Used " + t.replace(/_/g, " ");
  const bad = /^(denied|tool error|error|refused)/i.test(m.content || "");
  if (bad && (t === "pointer_act" || t === "desktop_do")) return { text: "The computer steps did not all run", bad, more: m.content };
  return { text: bad ? "Not done: " + said.charAt(0).toLowerCase() + said.slice(1) : said, bad, more: bad ? m.content : t === "table_calc" ? a.sql || a.query || "" : t === "ask_business" ? a.question || "" : "" };
}
function notice(m) {
  const raw = m.content || "", own = /^Run failed: (The AI [^\n]+)\n/.exec(raw); // model_words.py: one sentence, then the technical line
  const rule = own ? [0, own[1]] : [[/no model provider|not configured|not armed|unarmed/i, "No AI model is connected yet, so your helper cannot answer."], [/budget exhausted|step budget/i, "Your helper reached its work limit for one message. Tell it to carry on, or ask for something smaller."], [/cut off after/i, "A teammate ran out of time. Its part is missing from the answer above."], [/timed? ?out|timeout/i, "The AI model took too long to answer."], [/run (failed|crashed)|model call failed/i, "Something went wrong before your helper could finish."]].find(([r]) => r.test(raw));
  const retry = rule && /failed|crashed|time|budget/i.test(raw);
  return `<div class="note${rule ? " note--bad" : ""}"><p>${esc(rule ? rule[1] : raw)}</p>${rule ? `<details><summary>Details</summary>${esc(raw)}</details>` : ""}${retry ? `<button class="btn" type="button" data-retry>Try again</button>` : ""}</div>`;
}

/* ---- approvals: every step in full, never shortened ---- */
function stepLine(s) {
  const { type, safety, ...r } = s || {}, val = r.value ?? r.text;
  const rest = (skip) => { const left = Object.fromEntries(Object.entries(r).filter(([k]) => !skip.includes(k))); return Object.keys(left).length ? ` <span class="mute">${esc(JSON.stringify(left))}</span>` : ""; };
  if (/click$/.test(type || "") && r.x != null) return `${type === "click" ? "Click" : type === "doubleclick" ? "Double-click" : type === "rightclick" ? "Right-click" : esc(type)} at ${esc(r.x)}, ${esc(r.y)}${rest(["x", "y"])}`;
  if (type === "type" && val != null) return `Type <q>${esc(val)}</q>${rest(["value", "text"])}`;
  if ((type === "key" || type === "hotkey" || type === "press") && val != null) return `Press ${esc(val)}${rest(["value", "text"])}`;
  if (type === "open" && (r.target ?? r.value) != null) { const k = r.target != null ? "target" : "value"; return `Open ${esc(r[k])}${rest([k])}`; }
  if (type === "wait" && Number(r.ms ?? r.value) > 0) { const k = r.ms != null ? "ms" : "value"; return `Wait ${esc(Number(r[k]) / 1000)} seconds${rest([k])}`; }
  return `${esc(type || "Step")}${rest([])}`;
}
function askCard(c) {
  const a = c.args || {}, t = tail(c.tool), steps = Array.isArray(a.actions) ? a.actions : null;
  const login = /password|passwd|otp|2fa|totp|login|sign-?in/i.test(JSON.stringify(a));
  let title = `Allow "${esc(t.replace(/_/g, " "))}"?`, body = `<pre>${esc(JSON.stringify(a, null, 2))}</pre>`, yes = "Allow", no = "Don't allow";
  if (t === "pointer_act" && steps) { title = `Do ${steps.length === 1 ? "this" : "these " + steps.length + " steps"} on your computer?`; body = `<ol>${steps.map((s) => `<li>${stepLine(s)}</li>`).join("")}</ol>`; yes = steps.length === 1 ? "Allow this step" : `Allow these ${steps.length} steps`; }
  else if (t === "pointer_act") { title = "Plan this on your computer?"; body = `<p><q>${esc(a.instruction)}</q></p><p class="mute">Low-risk steps run now. Clicks and opening apps come back to you first.</p>`; }
  else if (t === "job_tokens") { title = `This job has used ${esc(Number(a.used).toLocaleString())} tokens. Go on?`; body = `<p class="mute">The whole team is paused until you answer. If you stop, saved files stay.</p>`; yes = `Go on, up to ${esc(Number(a.more).toLocaleString())} more`; no = "Stop the job here"; }
  else if (t === "desktop_do" && Array.isArray(a.plain)) { title = `Do ${a.plain.length === 1 ? "this" : "these " + a.plain.length + " steps"} on your computer?`; body = `${a.where ? `<p><b>${esc(a.where)}</b></p>` : ""}<ol>${a.plain.map((s) => `<li>${esc(s)}</li>`).join("")}</ol>`; yes = a.plain.length === 1 ? "Allow this step" : `Allow these ${a.plain.length} steps`; }
  else if (t === "coding_job_start") { title = "Start this coding job at Cursor?"; body = `<p><b>${esc(a.repository)}</b>, from the branch ${esc(a.from_branch)}</p><pre>${esc(a.task)}</pre><p class="mute">${esc(a.good_to_know)}</p>`; yes = "Start the job"; no = "Don't start"; }
  else if (t === "web_fetch") { title = "Open this web page?"; body = `<p>${esc(a.url)}</p>`; }
  return `<article class="ask"><h2>${title}</h2>${body}<div class="ask__do"><button class="btn btn--main" type="button" data-ask="${esc(c.id)}" data-do="yes">${yes}</button><button class="btn" type="button" data-ask="${esc(c.id)}" data-do="no">${no}</button>${login ? `<button class="btn" type="button" data-ask="${esc(c.id)}" data-do="me">I'll do it myself</button>` : ""}</div></article>`;
}
function drawAsks() { const list = S.asks.filter((c) => c.status === "pending"); $("asks").innerHTML = list.map(askCard).join(""); }

/* ---- drawing ---- */
const seen = { get: (id) => { try { return localStorage.getItem("seen:" + id) || ""; } catch { return ""; } }, set: (id, v) => { try { localStorage.setItem("seen:" + id, v || ""); } catch { /* private window */ } } };
function drawBots() {
  const q = $("find").value.trim().toLowerCase(), list = S.bots.filter((b) => !q || (b.name + " " + b.job).toLowerCase().includes(q));
  $("bots").innerHTML = list.map((b) => {
    const isNew = b.id !== S.cur && b.last_message && b.last_at && b.last_at > seen.get(b.id);
    return `<button class="bot${isNew ? " is-new" : ""}" type="button" data-bot="${esc(b.id)}" aria-current="${b.id === S.cur}">${face(b)}<span class="bot__name">${esc(b.name)}</span><span class="bot__time">${esc(when(b.last_at))}</span><span class="bot__last">${esc(b.busy ? "Working" : (b.last_message || b.job || "Ready").replace(/\*\*|`|^#+ /g, ""))}</span>${b.needs_you ? `<span class="pill">Needs you</span>` : isNew ? `<span class="pill pill--new"><span class="sr">New message</span></span>` : ""}</button>`;
  }).join("") || `<p class="mute" style="padding:8px 10px">${q ? "No helper with that name." : "No helpers yet. Add your first one."}</p>`;
}
function drawTop() {
  const b = bot(); $("who").innerHTML = b ? `${face({ ...b, busy: S.busy }, true)}<span><b>${esc(b.name)}</b><small>${esc(S.busy ? "Working" : b.job || "Add a job description")}</small></span>` : "";
  $("stop").hidden = !S.busy; $("panelBtn").hidden = !b; $("write").hidden = !b;
  const team = S.agents.filter((a) => a.name !== "Manager" && a.status !== "stopped"), on = S.busy ? team.filter((a) => a.status === "active" || a.status === "waiting").length : 0;
  $("teamBar").hidden = !b || !team.length; $("teamLink").href = "#/team/" + encodeURIComponent(S.cur || ""); $("teamSay").textContent = on ? `${on} ${on === 1 ? "helper is" : "helpers are"} working on this together` : `${team.length} ${team.length === 1 ? "helper" : "helpers"} on the team`;
}
function drawStatus() {
  const s = S.status; if (!s) return;
  $("status").innerHTML = s.model_ok ? `${s.simulated ? `<b>${esc(s.model_detail)}</b>` : "AI model connected"}<br>${s.pointer?.available ? "Computer control ready" : "Computer control off"}` : `<b>AI model not connected</b><br>${esc(s.model_detail || "")}`;
}
function near() { const l = $("log"); return l.scrollHeight - l.scrollTop - l.clientHeight < 120; }
function drawLog(stick) {
  const log = $("log"), b = bot(), down = stick || near(), open = new Set([...log.querySelectorAll("details[open][data-k]")].map((d) => d.dataset.k));
  if (!b) { log.innerHTML = `<div class="empty"><h1>Give your first helper a job</h1><p class="mute">Each helper has one job, its own chat, its own files and its own memory.</p><button class="btn btn--main" type="button" data-new>New helper</button></div>`; return; }
  if (!S.msgs.length && !S.busy) {
    const t = S.templates.find((x) => x.job && x.job === b.job) || S.templates.find((x) => x.name === b.name);
    log.innerHTML = `<div class="empty">${face(b)}<h1>What should ${esc(b.name)} do first?</h1><p class="mute">${esc(b.job || "Write a message below, or add a file to work on.")}</p>${(t?.starters || []).map((s) => `<button class="starter" type="button" data-starter="${esc(s)}">${esc(s)}</button>`).join("")}</div>`; return;
  }
  const out = []; let steps = [], made = [], day = "";
  const flush = (live) => {
    steps = steps.filter((m, i) => !i || stepText(m).bad || stepText(m).text !== stepText(steps[i - 1]).text || stepText(m).more);
    if (steps.length) { const k = steps[0].id, last = stepText(steps.at(-1)), bad = steps.filter((m) => stepText(m).bad).length;
      out.push(`<details class="steps" data-k="${esc(k)}"${open.has(k) ? " open" : ""}><summary>${live ? esc(last.text) : steps.length === 1 ? esc(last.text) : `${steps.length} steps${bad ? `, ${bad} not done` : ""}`}</summary><ol>${steps.map((m) => { const s = stepText(m); return `<li class="${s.bad ? "bad" : ""}">${esc(s.text)}${s.more ? `<small>${esc(s.more)}</small>` : ""}</li>`; }).join("")}</ol></details>`); }
    steps = [];
  };
  for (const m of S.msgs) {
    if (m.role === "tool" || m.role === "agent") { steps.push(m); const t = tail(m.meta?.tool); if ((t === "ws_write" || t === "ws_edit") && /^(wrote|edited)/i.test(m.content || "")) made.push(m.meta.args?.path || m.meta.args?.rel); continue; }
    flush();
    const d = new Date(m.created_at), key = isNaN(d) ? "" : d.toDateString();
    if (key && key !== day && m.role === "user") { day = key; out.push(`<div class="day">${esc(when(m.created_at, true))}</div>`); }
    if (m.role === "user") { made = []; out.push(`<div class="mine${m.sending ? " is-sending" : ""}">${esc(m.content)}</div>`); }
    else if (m.role === "assistant") { out.push(`<div class="theirs">${md(m.content)}</div>`); const f = [...new Set(made.filter(Boolean))]; if (f.length) out.push(`<div class="chips">${f.map(fileChip).join("")}</div>`); made = []; }
    else out.push(notice(m));
  }
  flush(S.busy);
  if (S.busy) out.push(S.draft ? `<div class="theirs">${md(S.draft)}</div>` : `<div class="live">${S.asks.some((c) => c.status === "pending") ? "Waiting for your answer" : "Working"}</div>`);
  log.innerHTML = out.join("");
  if (down) log.scrollTop = log.scrollHeight; $("jump").hidden = near();
}
let queued = false;
function draw() { if (queued) return; queued = true; requestAnimationFrame(() => { queued = false; const down = near(); drawTop(); drawAsks(); drawLog(down); if (!$("panel").hidden) drawPanel(); }); }

const DAYS = [["mon", "Mon"], ["tue", "Tue"], ["wed", "Wed"], ["thu", "Thu"], ["fri", "Fri"], ["sat", "Sat"], ["sun", "Sun"]];
function drawPanel() {
  document.querySelectorAll("[data-tab]").forEach((t) => t.setAttribute("aria-selected", String(t.dataset.tab === S.tab)));
  const box = $("panelBody"); if (box.contains(document.activeElement) && box.querySelector("form")) return;
  if (S.tab === "files") box.innerHTML = `<p class="mute">Files you add and files your helper makes.</p><button class="btn" type="button" data-add>Add files</button>${S.files.map((f) => `<div class="row">${fileChip(f.path)}<small class="mute">${size(f.size)}</small></div>`).join("") || `<p class="mute" style="margin-top:14px">Nothing here yet.</p>`}`;
  if (S.tab === "team") { const team = S.agents.filter((a) => a.name !== "Manager"); box.innerHTML = `<p class="mute">For bigger jobs your helper brings in teammates and checks their work.</p><button class="btn toteam" type="button" data-team>Open the team room</button>${team.map((a) => `<div class="row">${face({ id: a.id, name: a.name, busy: S.busy && a.status === "active" }, true)}<div><b>${esc(a.name.replace(/_/g, " "))}</b><small>${esc({ active: S.busy ? "Working" : "Done", waiting: "Waiting for a reply", failed: "Failed", stopped: "Stopped" }[a.status] || "Done")}${a.last_error ? ": " + esc(a.last_error) : ""}</small></div></div>`).join("") || `<p class="mute">No teammates in this chat yet.</p>`}`; }
  if (S.tab === "routines") box.innerHTML = `<p class="mute">Jobs your helper starts by itself. It still asks before anything risky.</p>${S.status && !S.status.routines_on ? `<div class="note">Routines are switched off on this server, so nothing starts by itself. Run now still works.</div>` : ""}<button class="btn" type="button" data-routine-new>New routine</button>${S.routines.map((r) => `<div class="row"><div><b>${esc(r.name)}</b><small>${esc(r.at)}, ${r.days?.length ? esc(r.days.map((d) => (DAYS.find((x) => x[0] === d) || [0, d])[1]).join(", ")) : "every day"}. ${r.enabled ? "On" : "Off"}${r.last_status ? `. Last time: ${esc(r.last_status)}` : ""}</small><div class="do"><button class="btn" type="button" data-routine="${esc(r.id)}" data-do="run">Run now</button><button class="btn" type="button" data-routine="${esc(r.id)}" data-do="flip">${r.enabled ? "Turn off" : "Turn on"}</button><button class="btn btn--bad" type="button" data-routine="${esc(r.id)}" data-do="del">Delete</button></div></div></div>`).join("")}`;
  if (S.tab === "computer") {
    const p = S.status?.pointer || {}, used = S.msgs.filter((m) => /^(pointer|desktop)_/.test(tail(m.meta?.tool)));
    box.innerHTML = `<h2>${p.available ? "Computer control is ready" : "Computer control is off"}</h2><p class="mute">${esc(p.detail || "")}</p><p>Your helper shows you every step first. Nothing is clicked until you allow it.</p>${used.length ? `<div class="steps"><ol>${used.map((m) => { const s = stepText(m); return `<li class="${s.bad ? "bad" : ""}">${esc(when(m.created_at))} ${esc(s.text)}</li>`; }).join("")}</ol></div>` : ""}`;
  }
}

/* ---- loading ---- */
async function loadBots() { S.bots = await api("/bots"); if (S.cur && bot()) seen.set(S.cur, bot().last_at); drawBots(); globalThis.Look?.helpers?.(S.bots); }
async function loadStatus() { S.status = await api("/bots/status"); drawStatus(); }
const loadFiles = async (id = S.cur) => { const f = await api(`/bots/${id}/files`); if (id === S.cur) { S.files = f; draw(); } };
const loadRoutines = async (id = S.cur) => { const r = await api(`/bots/${id}/routines`); if (id === S.cur) { S.routines = r; draw(); } };
async function openBot(id, view = true) {
  if (view) document.body.dataset.view = "chat";
  if (S.cur !== id) { S.pending = []; drawPending(); }
  S.cur = id; S.msgs = []; S.agents = []; S.asks = []; S.files = []; S.routines = []; S.draft = ""; S.runId = null; S.busy = !!bot()?.busy;
  history.replaceState(null, "", "#/helpers/" + id); drawBots(); drawTop(); $("log").innerHTML = "";
  const [msgs, agents, asks, files, routines] = await Promise.all([api(`/spaces/${id}/messages`), api(`/spaces/${id}/agents`), api(`/confirms?space_id=${id}`), api(`/bots/${id}/files`), api(`/bots/${id}/routines`)]);
  if (S.cur !== id) return;
  Object.assign(S, { msgs, agents, asks, files, routines }); seen.set(id, bot()?.last_at); drawBots(); drawTop(); drawAsks(); drawLog(true); if (!$("panel").hidden) drawPanel(); listen();
}
const lastSeq = () => S.msgs.reduce((n, m) => Math.max(n, m.seq || 0), 0);
function addMsg(m) { if (S.msgs.some((x) => x.id === m.id)) return; if (m.role === "user") S.msgs = S.msgs.filter((x) => !x.sending); S.msgs.push(m); if (m.role === "assistant") S.draft = ""; }
let retryTimer, wait = 1000;
function listen() {
  S.stream?.close(); clearTimeout(retryTimer); if (!S.cur) return;
  const id = S.cur, es = new EventSource(`/crew/spaces/${id}/events?after=${lastSeq()}`); S.stream = es;
  const on = (name, fn) => es.addEventListener(name, (e) => { if (S.cur !== id) return; fn(JSON.parse(e.data)); draw(); });
  es.onopen = () => { $("offline").hidden = true; wait = 1000; };
  es.onerror = () => { if (S.stream !== es) return; es.close(); $("offline").hidden = false; retryTimer = setTimeout(async () => { try { await loadBots(); S.busy = !!bot()?.busy; S.asks = await api(`/confirms?space_id=${id}`); if (S.cur === id) { listen(); draw(); } } catch { wait = Math.min(wait * 2, 15000); es.onerror(); } }, wait); };
  on("message", ({ message }) => { if (!message) return; addMsg(message); const t = tail(message.meta?.tool); if (t === "ws_write" || t === "ws_edit") loadFiles(id).catch(() => {}); });
  on("delta", ({ text }) => { S.draft += text || ""; });
  on("agent", ({ agent }) => { const i = S.agents.findIndex((a) => a.id === agent.id); if (i < 0) S.agents.push(agent); else S.agents[i] = agent; });
  on("confirm", ({ confirm }) => { const i = S.asks.findIndex((c) => c.id === confirm.id); if (i < 0) S.asks.push(confirm); else S.asks[i] = confirm; loadBots().catch(() => {}); });
  on("run", ({ run_id, status }) => { S.runId = run_id; const was = S.busy; S.busy = status === "running"; if (!S.busy) { S.draft = ""; if (was) { loadBots().catch(() => {}); loadFiles(id).catch(() => {}); } } });
  on("resync", async () => { S.msgs = await api(`/spaces/${id}/messages`); draw(); });
}

/* ---- sending ---- */
function grow() { const t = $("text"); t.style.height = "auto"; t.style.height = Math.min(t.scrollHeight, 180) + "px"; t.style.overflowY = t.scrollHeight > 180 ? "auto" : "hidden"; }
function drawPending() { $("pending").innerHTML = S.pending.map((f, i) => `<button class="file" type="button" data-unpick="${i}" title="Remove"><i>${esc(ext(f.name))}</i><span>${esc(f.name)}</span><span aria-hidden="true">&times;</span><span class="sr">Remove</span></button>`).join(""); }
async function upload(id, f) {
  const res = await fetch(`/crew/bots/${id}/files?name=${encodeURIComponent(f.name)}`, { method: "POST", body: f, headers: Company.head() });
  if (!res.ok) { let d = ""; try { d = (await res.json()).detail; } catch { /* no reason */ } throw new Error(typeof d === "string" && d ? d : `${f.name} could not be added.`); }
  const r = await res.json(); if (r.note) toast(`${f.name}: ${r.note}`); return r.tell || r.path;
}
let sending = false;
async function sendText(text) {
  const id = S.cur, files = S.pending.slice(); if (!id || sending || (!text && !files.length)) return; sending = true; $("send").disabled = true;
  try {
    const names = []; for (const f of files) names.push(await upload(id, f));
    const body = names.length ? `${text || "Please look at this."}\n\nFiles added: ${names.join(", ")}` : text;
    S.msgs.push({ id: "s" + Date.now(), role: "user", content: body, sending: true, created_at: new Date().toISOString() }); S.busy = true; S.pending = []; $("text").value = ""; grow(); drawPending(); drawTop(); drawLog(true);
    try { const r = await api(`/spaces/${id}/messages`, { json: { text: body } }); if (S.cur === id && (r.error || !r.run_id)) S.busy = false; if (r.run_id) S.runId = r.run_id; }
    catch (e) { if (S.cur === id) { S.msgs = S.msgs.filter((m) => !m.sending); S.busy = false; $("text").value = text; grow(); } throw e; }
    if (names.length) loadFiles(id).catch(() => {}); draw();
  } finally { sending = false; $("send").disabled = false; }
}

/* ---- boxes ---- */
function botForm(b) {
  const box = $("botBox"), first = S.templates[0] || {};
  box.innerHTML = `<form method="dialog"><h2>${b ? "Edit helper" : "New helper"}</h2>${b ? "" : `<fieldset class="pick"><legend>Start from</legend>${S.templates.map((t, i) => `<label><input type="radio" name="t" value="${esc(t.id)}"${i ? "" : " checked"} /><span>${esc(t.name)}</span></label>`).join("")}</fieldset>`}<label class="field">Name<input name="name" maxlength="60" required value="${esc(b ? b.name : first.name || "")}" /></label><label class="field">Its job<textarea name="job" maxlength="2000" placeholder="What it does, for whom, and what it should never do">${esc(b ? b.job : first.job || "")}</textarea></label><p class="err" role="alert"></p><div class="box__do">${b ? `<button class="btn btn--bad far" type="button" data-x="del">Remove helper</button>` : ""}<button class="btn" type="button" data-x="no">Cancel</button><button class="btn btn--main" type="submit">${b ? "Save" : "Add helper"}</button></div></form>`;
  const f = box.querySelector("form");
  f.addEventListener("change", (e) => { if (e.target.name !== "t") return; const t = S.templates.find((x) => x.id === e.target.value); f.name.value = t.id === "blank" ? "" : t.name; f.job.value = t.job || ""; });
  f.addEventListener("submit", async (e) => {
    e.preventDefault(); const json = { name: f.elements.name.value.trim(), job: f.elements.job.value.trim() }; if (!b) json.template = f.elements.t?.value;
    try { const r = await api(b ? "/bots/" + b.id : "/bots", { method: b ? "PATCH" : "POST", json }); box.close(); await loadBots(); if (b) drawTop(); else await openBot(r.id); $("text").focus(); } catch (err) { box.querySelector(".err").textContent = err.message; }
  });
  f.addEventListener("click", async (e) => {
    const x = e.target.dataset?.x; if (x === "no") box.close();
    if (x === "del") { if (!e.target.dataset.sure) { e.target.dataset.sure = "1"; e.target.textContent = "Remove for good?"; return; } try { await api("/bots/" + b.id, { method: "DELETE" }); box.close(); S.cur = null; S.stream?.close(); await loadBots(); if (S.bots[0] && innerWidth > 760) await openBot(S.bots[0].id); else { document.body.dataset.view = "list"; drawTop(); drawLog(); } } catch (err) { box.querySelector(".err").textContent = err.message; } }
  });
  box.showModal(); f.elements.name.select();
}
function routineForm() {
  const box = $("botBox"), id = S.cur;
  box.innerHTML = `<form method="dialog"><h2>New routine</h2><label class="field">Name<input name="name" maxlength="60" required placeholder="Morning sales summary" /></label><label class="field">What to do<textarea name="instruction" maxlength="2000" required></textarea></label><label class="field">Time<input name="at" type="time" value="08:30" required /></label><fieldset class="pick"><legend>Days (none ticked means every day)</legend>${DAYS.map(([v, n]) => `<label><input type="checkbox" name="d" value="${v}" /><span>${n}</span></label>`).join("")}</fieldset><p class="err" role="alert"></p><div class="box__do"><button class="btn" type="button" data-x="no">Cancel</button><button class="btn btn--main" type="submit">Add routine</button></div></form>`;
  const f = box.querySelector("form"); f.addEventListener("click", (e) => { if (e.target.dataset?.x) box.close(); });
  f.addEventListener("submit", async (e) => { e.preventDefault(); try { await api(`/bots/${id}/routines`, { json: { name: f.elements.name.value.trim(), instruction: f.elements.instruction.value.trim(), at: f.elements.at.value, days: [...f.querySelectorAll("[name=d]:checked")].map((x) => x.value), tz: Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Singapore" } }); box.close(); await loadRoutines(id); } catch (err) { box.querySelector(".err").textContent = err.message; } });
  box.showModal();
}
async function showFile(path, space = S.cur) {
  const box = $("fileBox"), base = `/bots/${encodeURIComponent(space)}/`, q = "?path=" + encodeURIComponent(path); let body, img = /\.(svg|png|jpe?g|gif|webp)$/i.exec(path);
  if (img) { const r = await fetch("/crew" + base + "file" + q); if (!r.ok) throw new Error("That file could not be opened."); const type = { svg: "svg+xml", jpg: "jpeg" }[img[1].toLowerCase()] || img[1].toLowerCase(); body = `<img alt="${esc(path)}" src="${URL.createObjectURL(new Blob([await r.arrayBuffer()], { type: "image/" + type }))}" />`; }
  else { const p = await api(base + "preview" + q); body = p.kind === "table" ? table(p.columns || [], p.rows || []) : p.kind === "text" ? (/\.md$/i.test(path) ? `<div class="theirs">${md(p.text)}</div>` : `<pre>${esc(p.text)}</pre>`) : `<p class="mute">This kind of file has no preview. Download it to open it.</p>`; if (p.truncated) body += `<p class="mute">Only the first part is shown. Download it for everything.</p>`; }
  box.innerHTML = `<h2>${esc(path)}</h2>${body}<div class="box__do"><button class="btn" type="button" data-x>Close</button><a class="btn btn--main" style="display:inline-grid;place-items:center;text-decoration:none" href="/crew${base}file${q}" download>Download</a></div>`;
  box.querySelector("[data-x]").onclick = () => box.close(); box.showModal();
}

/* ---- work map: learn someone's work, with their agreement ---- */
const MAP = "/work-map/people", iso = (d) => new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
const words = (v) => String(v || "").split(/[,\n]/).map((x) => x.trim()).filter(Boolean);
async function mapHome() {
  const box = $("mapBox"), people = await api(MAP);
  box.innerHTML = `<h2>Find work to hand over</h2><p>With someone's agreement, see which jobs they repeat, then give them to a helper one at a time.</p><ul class="say"><li><b>Kept:</b> known work apps and websites, file names in the work folders, and minutes. Any other app or site is left out until the person ticks it.</li><li><b>Never kept:</b> passwords, typing, messages, screenshots, personal chat, banking or health.</li><li>The person can pause it, see every row, or delete everything.</li></ul>${people.map((p) => `<div class="row"><div><b>${esc(p.name)}</b><small>${esc(p.start)} to ${esc(p.end)}${p.paused ? ". Paused" : ""}</small></div><button class="btn" type="button" data-person="${esc(p.id)}">Open</button></div>`).join("")}<div class="box__do"><button class="btn" type="button" data-map="close">Close</button><button class="btn btn--main" type="button" data-map="new">Start with a person</button></div>`;
  if (!box.open) box.showModal();
}
function mapForm() {
  const box = $("mapBox"), now = new Date();
  box.innerHTML = `<form><h2>Agreement</h2><p class="mute">Fill this in together with the person.</p><label class="field">Their name<input name="name" required maxlength="80" /></label><label class="field">Why<input name="purpose" required maxlength="300" value="Find repeat jobs a helper can do" /></label><label class="field">Who else can see it<input name="seen_by" required maxlength="200" placeholder="Nobody, or names" /></label><div class="two"><label class="field">From<input name="start" type="date" required value="${iso(now)}" /></label><label class="field">Until (31 days at most)<input name="end" type="date" required value="${iso(new Date(now.getTime() + 29 * 864e5))}" /></label></div><label class="field">Work folders, one per line<textarea name="folders" required placeholder="C:\\Work\\Reports"></textarea></label><label class="field">Words to leave out<input name="excluded" placeholder="salary, family" /></label><label class="agree"><input type="checkbox" name="agreed" required /><span>The person has read this and agrees. If the files belong to a company, that company has agreed in writing.</span></label><p class="err" role="alert"></p><div class="box__do"><button class="btn" type="button" data-map="home">Back</button><button class="btn btn--main" type="submit">Save agreement</button></div></form>`;
  const f = box.querySelector("form"), v = (n) => f.elements[n].value.trim();
  f.onsubmit = async (e) => { e.preventDefault(); try { const p = await api(MAP, { json: { name: v("name"), purpose: v("purpose"), seen_by: v("seen_by"), start: v("start"), end: v("end"), folders: v("folders").split("\n").map((x) => x.trim()).filter(Boolean), excluded: words(v("excluded")), agreed: f.elements.agreed.checked, tz: Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Singapore" } }); await mapPerson(p.id); } catch (err) { box.querySelector(".err").textContent = err.message; } };
}
async function mapPerson(id, said = "") {
  const box = $("mapBox"), [people, found] = await Promise.all([api(MAP), api(`${MAP}/${id}/jobs`)]), p = people.find((x) => x.id === id) || { name: "" };
  const empty = !found.days_observed;
  box.innerHTML = `<h2>${esc(p.name)}</h2>${said ? `<div class="note">${esc(said)}</div>` : ""}${empty ? `<ol class="say"><li>On their computer, install <a href="https://activitywatch.net/" target="_blank" rel="noopener noreferrer">ActivityWatch</a>. It is free and keeps everything on that computer.</li><li>Work as normal until ${esc(p.end)}.</li><li>In ActivityWatch, open Raw data and choose Export all buckets as JSON.</li><li>Add that file here.</li></ol>` : `<p class="mute">${esc(found.days_observed)} days seen. ${esc(found.note || "")}</p>`}${(found.jobs || []).map((j) => `<div class="job"><h3>${esc(j.title)}</h3><p class="mute">${esc(j.confidence.charAt(0).toUpperCase() + j.confidence.slice(1))}, about ${Math.round(j.minutes_each)} minutes each time</p><ul class="flow">${j.steps.map((s) => `<li>${esc(typeof s === "string" ? s : s.text || s.app || JSON.stringify(s))}</li>`).join("")}</ul>${j.blocked_by?.length ? `<p class="mute">Still needs:</p><ul class="say">${j.blocked_by.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}<button class="btn btn--main" type="button" data-hand="${esc(j.id)}" data-who="${esc(id)}">Make a helper for this</button></div>`).join("")}<input type="file" id="mapPick" accept=".json" hidden /><div class="box__do"><button class="btn btn--bad far" type="button" data-map="wipe" data-who="${esc(id)}">Delete everything</button><button class="btn" type="button" data-map="home">Back</button><button class="btn" type="button" data-map="pause" data-who="${esc(id)}" data-now="${p.paused ? 1 : ""}">${p.paused ? "Resume" : "Pause"}</button><button class="btn${empty ? " btn--main" : ""}" type="button" data-map="add">Add the file</button></div>`;
  $("mapPick").onchange = safe(async () => {
    const f = $("mapPick").files[0]; if (!f) return; const text = await f.text(), kind = /"buckets"/.test(text.slice(0, 4000)) ? "activitywatch" : "files";
    const r = await api(`${MAP}/${id}/import?kind=${kind}`, { method: "POST", body: text }), out = Object.values(r.dropped_by_rule || {}).reduce((a, b) => a + b, 0);
    const told = `${r.kept.toLocaleString()} rows kept. ${out.toLocaleString()} left out by the privacy rules.`;
    if (r.to_tick?.apps?.length || r.to_tick?.sites?.length) return mapTick(id, r.to_tick, kind, text, told);
    await mapPerson(id, told);
  });
}
/* Names shown here come from the file and are not stored. Only what the person ticks is kept. */
function mapTick(id, found, kind, text, told) {
  const box = $("mapBox"), list = (key, title) => (found[key]?.length ? `<fieldset><legend>${title}</legend>${found[key].map((x) => `<label class="agree"><input type="checkbox" name="${key}" value="${esc(x.name)}" /><span>${esc(x.name)}, ${esc(x.minutes)} minutes</span></label>`).join("")}</fieldset>` : "");
  box.innerHTML = `<form><h2>Which of these are for work?</h2><p>${esc(told)}</p><p class="mute">Let the person tick these. Anything not ticked is not saved.</p>${list("apps", "Apps")}${list("sites", "Websites")}<p class="err" role="alert"></p><div class="box__do"><button class="btn" type="button" data-person="${esc(id)}">None of them</button><button class="btn btn--main" type="submit">Keep the ticked ones</button></div></form>`;
  const f = box.querySelector("form"), ticked = (key) => [...f.querySelectorAll(`[name=${key}]:checked`)].map((x) => x.value);
  f.onsubmit = async (e) => {
    e.preventDefault();
    try {
      const p = (await api(MAP)).find((x) => x.id === id) || {};
      await api(`${MAP}/${id}`, { method: "PATCH", json: { work_apps: [...(p.work_apps || []), ...ticked("apps")], work_sites: [...(p.work_sites || []), ...ticked("sites")] } });
      const r = await api(`${MAP}/${id}/import?kind=${kind}`, { method: "POST", body: text });
      await mapPerson(id, `${r.kept.toLocaleString()} rows kept after your ticks.`);
    } catch (err) { box.querySelector(".err").textContent = err.message; }
  };
}
async function mapClick(d, t) {
  if (d.person) return mapPerson(d.person);
  if (d.hand) {
    const x = await api(`${MAP}/${d.who}/jobs/${encodeURIComponent(d.hand)}/hand-over`, { json: {} }), b = await api("/bots", { json: { name: x.name, job: x.job } }); let off = false;
    if (x.routine) { const r = await api(`/bots/${b.id}/routines`, { json: x.routine }); await api(`/bots/${b.id}/routines/${r.id}`, { method: "PATCH", json: { enabled: false } }); off = true; }
    $("mapBox").close(); await loadBots(); await openBot(b.id); if (off) { S.tab = "routines"; panel(true); toast("The routine is ready but switched off. Try the job once, then turn it on."); } return;
  }
  if (d.map === "close") return $("mapBox").close(); if (d.map === "home") return mapHome(); if (d.map === "new") return mapForm(); if (d.map === "add") return $("mapPick").click();
  if (d.map === "pause") { await api(`${MAP}/${d.who}`, { method: "PATCH", json: { paused: !d.now } }); return mapPerson(d.who); }
  if (d.map === "wipe") { if (!d.sure) { d.sure = "1"; t.textContent = "Delete for good?"; return; } await api(`${MAP}/${d.who}`, { method: "DELETE" }); return mapHome(); }
}

/* ---- wiring ---- */
function panel(open) { $("panel").hidden = !open; document.body.classList.toggle("has-panel", open); $("panelBtn").setAttribute("aria-expanded", String(open)); if (open) { drawPanel(); if (S.tab === "computer") loadStatus().then(drawPanel).catch(() => {}); } }
document.addEventListener("click", safe(async (e) => {
  const t = e.target.closest("[data-bot],[data-file],[data-starter],[data-new],[data-ask],[data-retry],[data-tab],[data-add],[data-unpick],[data-routine],[data-routine-new],[data-map],[data-person],[data-hand],[data-team]"); if (!t) return; const d = t.dataset;
  if ("team" in d) { location.hash = "#/team/" + encodeURIComponent(S.cur); return; }
  if (d.map || d.person || d.hand) return mapClick(d, t); if (d.bot) return openBot(d.bot); if (d.file) return showFile(d.file); if ("new" in d) return botForm(); if (d.starter) { $("text").value = d.starter; grow(); return $("text").focus(); }
  if (d.ask) { t.closest(".ask").querySelectorAll("button").forEach((b) => { b.disabled = true; }); try { const r = await api("/confirms/" + d.ask, { json: { approved: d.do === "yes", takeover: d.do === "me" } }); const i = S.asks.findIndex((c) => c.id === d.ask); if (i >= 0) S.asks[i] = r.confirm; await loadBots(); } finally { draw(); drawAsks(); } return; }
  if ("retry" in d) { const u = S.msgs.filter((m) => m.role === "user").at(-1); return u && sendText(u.content); }
  if (d.tab) { S.tab = d.tab; if (d.tab === "computer" || d.tab === "routines") loadStatus().then(drawPanel).catch(() => {}); return drawPanel(); }
  if ("add" in d) return $("picker").click(); if (d.unpick) { S.pending.splice(+d.unpick, 1); return drawPending(); } if ("routineNew" in d) return routineForm();
  if (d.routine) { const p = `/bots/${S.cur}/routines/${d.routine}`, r = S.routines.find((x) => x.id === d.routine); if (d.do === "del" && !d.sure) { d.sure = "1"; t.textContent = "Delete for good?"; return; } if (d.do === "run") { await api(p + "/run", { json: {} }); S.busy = true; } if (d.do === "flip") await api(p, { method: "PATCH", json: { enabled: !r.enabled } }); if (d.do === "del") await api(p, { method: "DELETE" }); return loadRoutines(); }
}));
document.addEventListener("click", (e) => { if (e.target.closest("[data-reload]")) location.reload(); });
$("learn").onclick = safe(mapHome); $("newBot").onclick = () => botForm(); $("who").onclick = () => bot() && botForm(bot()); $("find").oninput = drawBots;
$("back").onclick = () => { document.body.dataset.view = "list"; history.replaceState(null, "", "#/helpers"); loadBots().catch(() => {}); };
$("panelBtn").onclick = () => panel($("panel").hidden); $("panelClose").onclick = () => { panel(false); $("panelBtn").focus(); };
$("stop").onclick = safe(async () => { if (S.runId) await api(`/runs/${S.runId}/cancel`, { json: {} }); else toast("It is just starting. Try again in a second."); });
$("write").onsubmit = safe(async (e) => { e.preventDefault(); await sendText($("text").value.trim()); });
$("text").oninput = grow; $("text").onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !matchMedia("(pointer: coarse)").matches) { e.preventDefault(); $("write").requestSubmit(); } };
const pick = (files) => { S.pending.push(...files); drawPending(); $("text").focus(); };
$("attach").onclick = () => $("picker").click(); $("picker").onchange = () => { pick($("picker").files); $("picker").value = ""; };
addEventListener("dragover", (e) => e.preventDefault()); addEventListener("drop", (e) => { e.preventDefault(); if (S.cur && document.body.dataset.page === "helpers" && e.dataTransfer?.files.length) pick(e.dataTransfer.files); });
addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("panel").hidden && !document.querySelector("dialog[open]")) panel(false); });
$("log").onscroll = () => { $("jump").hidden = near(); }; $("jump").onclick = () => { $("log").scrollTop = $("log").scrollHeight; };
setInterval(() => { if (document.hidden) return; loadBots().catch(() => {}); if (++S.tick % 6 === 0 || !S.status?.model_ok) loadStatus().catch(() => {}); }, 10000);
(async () => {
  drawTop(); drawLog();
  try { [S.templates] = await Promise.all([api("/bots/templates"), loadBots(), loadStatus()]); } catch (e) { $("log").innerHTML = `<div class="empty"><h1>Netie is not answering</h1><p class="mute">${esc(e.message)}</p><button class="btn btn--main" type="button" data-reload>Try again</button></div>`; return; }
  S.ready = true; await showHelpers();
})();
/* The helpers page opens a chat only when it is on screen, so nothing is marked read behind another page.
   An address is #/helpers/<id>; the older #<id> still works. */
async function showHelpers() {
  if (!S.ready || (document.body.dataset.page || "helpers") !== "helpers") return;
  const want = decodeURIComponent(location.hash.replace(/^#(\/helpers\/?)?/, "")), known = S.bots.some((b) => b.id === want);
  if (known && want === S.cur) { document.body.dataset.view = "chat"; return; }
  if (!known && S.cur && bot()) { if (innerWidth > 760) history.replaceState(null, "", "#/helpers/" + S.cur); else document.body.dataset.view = "list"; return; }
  const id = known ? want : S.bots[0]?.id;
  if (id && (innerWidth > 760 || known)) await safe(openBot)(id); else drawLog();
}

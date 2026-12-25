"use strict";
/* Meetings: one big button to record, and what came of it.

   A recording is cut into pieces of two seconds. Each piece is kept in this browser (IndexedDB) until the meeting is closed on the
   server, so a lost connection or a reload costs nothing. Nothing says "saved" before the server has all of it. A new self-contained
   segment starts every five minutes and after every break (locked phone, lost microphone, reload), as the Meetings server expects. */
(() => {
  const { h, btn, api } = Co, $ = (id) => document.getElementById(id), enc = encodeURIComponent;
  Look.ICONS.meetings = Look.ICONS.mic;
  const AGREE = "Say that the meeting is recorded and what it is for. The words are written down by your company's own server, and the text goes to an AI model to write minutes. Record only if everyone agrees.";
  const PIECE = 2000, SEGMENT = 5 * 60 * 1000;
  const clock = (s) => { s = Math.max(0, Math.floor(s || 0)); const m = Math.floor(s / 60) % 60, hh = Math.floor(s / 3600); return (hh ? hh + ":" + String(m).padStart(2, "0") : m) + ":" + String(s % 60).padStart(2, "0"); };

  /* ---- what is kept on this device ---- */
  let opening;
  const open_ = () => opening ||= new Promise((ok, no) => { const r = indexedDB.open("netie-meetings", 1); r.onupgradeneeded = () => { r.result.createObjectStore("recs", { keyPath: "mid" }); r.result.createObjectStore("chunks", { keyPath: ["mid", "seg", "n"] }); }; r.onsuccess = () => ok(r.result); r.onerror = () => { opening = null; no(r.error); }; });
  async function tx(store, mode, fn) { const db = await open_(); return new Promise((ok, no) => { const t = db.transaction(store, mode), req = fn(t.objectStore(store)); t.oncomplete = () => ok(req?.result); t.onerror = t.onabort = () => no(t.error); }); }
  const recs = () => tx("recs", "readonly", (s) => s.getAll());
  const rec_ = (mid) => tx("recs", "readonly", (s) => s.get(mid));
  const patch = (mid, fn) => tx("recs", "readwrite", (s) => { const g = s.get(mid); g.onsuccess = () => { if (g.result) { fn(g.result); s.put(g.result); } }; });
  const drop = async (mid) => { await tx("chunks", "readwrite", (s) => s.delete(IDBKeyRange.bound([mid], [mid, []]))); await tx("recs", "readwrite", (s) => s.delete(mid)); };

  /* ---- sending ---- */
  let me = "", sending = false, again = false, trouble = "", retry = 0;
  const raw = (path, body, json) => fetch("/crew" + path, { method: "POST", body: json ? JSON.stringify(body) : body, headers: { "content-type": json ? "application/json" : "application/octet-stream", ...NetieCompany.head() } });
  async function step(rec) {
    for (let seg = 0; seg < rec.segs; seg++) {
      const n = rec.sent[seg] || 0, c = await tx("chunks", "readonly", (s) => s.get([rec.mid, seg, n]));
      if (!c) continue;
      const res = await raw(`/meetings/${enc(rec.mid)}/chunk?seg=${seg}&n=${n}&ext=${c.ext}`, c.blob);
      if (res.status === 409) { const j = await res.json(); await patch(rec.mid, (r) => { if (j.closed) r.closed = true; else r.sent[seg] = j.next; }); return true; }
      if (res.status === 404) { await patch(rec.mid, (r) => { r.closed = true; }); return true; }
      if (!res.ok) throw new Error(res.status);
      await patch(rec.mid, (r) => { r.sent[seg] = n + 1; }); return true;
    }
    if (!rec.stopped) return false;
    const res = await raw(`/meetings/${enc(rec.mid)}/done`, { parts: rec.sent }, true);
    if (res.ok) { await drop(rec.mid); Co.said("Saved. The server has the whole recording."); changed(rec.mid); return true; }
    if (res.status === 409) { const d = (await res.json()).detail || {}; if (d.have) { await patch(rec.mid, (r) => { r.sent = { ...d.have }; }); if (!Object.keys(d.have).length && !Object.keys(rec.sent).length) { await drop(rec.mid); changed(rec.mid); } return true; } }
    if (res.status === 404) { await patch(rec.mid, (r) => { r.closed = true; }); return true; }
    throw new Error(res.status);
  }
  async function send() {
    if (sending) { again = true; return; }
    sending = true; clearTimeout(retry);
    try {
      await navigator.locks.request("netie-meetings-send", { ifAvailable: true }, async (lock) => {
        if (!lock) return;
        for (let more = true; more;) { more = false; again = false; for (const rec of await recs()) if (rec.who === me && !rec.closed && await step(rec)) more = true; if (again) more = true; if (more) trouble = ""; paintRec(); }
      });
    } catch { trouble = "No connection to the server. It goes on being kept on this device and is sent when the server is back."; retry = setTimeout(send, 3000); paintRec(); } finally { sending = false; }
  }
  addEventListener("online", () => send());
  function changed(mid) { const r = Co.route(); if (r.page === "meetings" && (!r.id || r.id === mid)) Co.refresh(); paintPill(); }

  /* ---- recording ---- */
  let R = null;
  const mime = () => ["audio/webm;codecs=opus", "audio/mp4", "audio/webm"].find((t) => MediaRecorder.isTypeSupported(t)) || "";
  async function microphone() {
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder || !navigator.locks) throw new Co.Fail("This browser cannot record. Open Netie over https in Safari or Chrome, or upload a recording.", 422);
    try { return await navigator.mediaDevices.getUserMedia({ audio: { noiseSuppression: true, autoGainControl: true, channelCount: 1 } }); }
    catch { throw new Co.Fail("The microphone is not allowed. Allow it for this page in the browser settings, then try again.", 422); }
  }
  async function begin(mid, stream) {
    if (!await rec_(mid)) await tx("recs", "readwrite", (s) => s.put({ mid, who: me, segs: 0, sent: {}, wrote: {}, ms: 0, stopped: false }));
    const kept = await rec_(mid);
    R = { mid, stream, base: kept.ms, writes: Promise.resolve(), from: Date.now(), coming: true };
    navigator.locks.request("netie-meetings-live-" + mid, () => new Promise((free) => { if (R?.mid === mid) R.free = free; else free(); }));
    try { R.wake = await navigator.wakeLock?.request("screen"); } catch { /* the screen may sleep; a break starts a new segment */ }
    try { const ac = new AudioContext(), an = ac.createAnalyser(); an.fftSize = 256; ac.createMediaStreamSource(stream).connect(an); R.ac = ac; R.an = an; } catch { /* no level bar, then */ }
    const r = R; try { await segment(); } finally { r.coming = false; }
  }
  /* One beginning at a time. The clock looks every second whether a recorder runs, also while one is about to begin, and two at once
     would write their pieces over each other. A microphone that nobody grants does not hold it for ever: after half a minute it is
     asked for again. The first that comes is taken, any other is shut at once, and so is one that comes after Stop. */
  const AGAIN = 30000, runs = (r) => !!r.rec && r.rec.state !== "inactive" && r.stream.getAudioTracks().some((t) => t.readyState !== "ended"), waits = (r) => !!r.begins && Date.now() - r.asked < AGAIN;
  function segment() {
    const r = R; if (!r || r.stopping) return;
    if (waits(r)) return r.begins;
    r.asked = Date.now(); const mine = r.begins = segment_(r).finally(() => { if (r.begins === mine) r.begins = null; }); return mine;
  }
  async function segment_(r) {
    const fresh = r.stream.getAudioTracks().every((t) => t.readyState === "ended") ? await microphone() : null;
    if (r.stopping || r.taken || runs(r)) { fresh?.getTracks().forEach((t) => t.stop()); return false; }
    r.taken = true; if (fresh) r.stream = fresh;
    try { return await record_(r); } finally { r.taken = false; }
  }
  async function record_(r) {
    r.stream.getAudioTracks().forEach((t) => { t.onended = () => breakOff(); });
    const kept = await rec_(r.mid), type = mime(), ext = type.includes("mp4") ? "m4a" : "webm"; if (r.stopping || !kept) return false;
    const seg = kept.segs; await patch(r.mid, (x) => { x.segs = seg + 1; });
    if (r.stopping) return false;
    const rec = new MediaRecorder(r.stream, type ? { mimeType: type, audioBitsPerSecond: 48000 } : {});
    let n = 0, last = Date.now();
    rec.ondataavailable = (e) => {
      if (!e.data?.size) return;
      const at = n++, now = Date.now(), took = now - last; last = now;
      r.writes = r.writes.then(async () => { await tx("chunks", "readwrite", (s) => s.put({ mid: r.mid, seg, n: at, ext, blob: e.data })); await patch(r.mid, (x) => { x.wrote[seg] = at + 1; x.ms += took; }); send(); })
        .catch(() => { Co.said("This device has no room to keep more of the recording, so it stopped."); stop(); });
    };
    rec.onerror = () => breakOff();
    rec.start(PIECE); r.rec = rec;
    clearTimeout(r.turn); r.turn = setTimeout(() => { if (R === r && rec.state === "recording") { rec.stop(); segment(); } }, SEGMENT);
    return true;
  }
  function breakOff() { if (R && !R.stopping && R.rec?.state !== "inactive") try { R.rec.stop(); } catch { /* already over */ } }
  async function resume() {
    if (!R || R.stopping || R.coming || document.hidden || waits(R) || runs(R)) return;
    try { if (await segment()) Co.said("The recording was interrupted and has gone on."); } catch (e) { Co.said(e.message); }
  }
  document.addEventListener("visibilitychange", async () => { if (R && !document.hidden) { try { R.wake = await navigator.wakeLock?.request("screen"); } catch { /* see above */ } setTimeout(resume, 300); } });
  async function stop() {
    const r = R; if (!r || r.stopping) return;
    r.stopping = true; clearTimeout(r.turn); paintRec();
    if (r.rec && r.rec.state !== "inactive") await new Promise((ok) => { r.rec.onstop = ok; r.rec.stop(); });
    await r.writes.catch(() => {});
    await patch(r.mid, (x) => { x.stopped = true; });
    r.stream.getTracks().forEach((t) => t.stop()); r.ac?.close(); r.wake?.release().catch(() => {}); r.free?.();
    R = null; await send(); Co.refresh(); paintPill();
  }
  addEventListener("beforeunload", (e) => { if (R) { e.preventDefault(); e.returnValue = ""; } });

  /* ---- what shows while it records ---- */
  async function paintRec() {
    const box = $("mtLive"); if (!box) return;
    const x = await rec_(box.dataset.mid); if (!x || !box.isConnected) return;
    const pieces = (o) => Object.values(o).reduce((a, b) => a + b, 0), behind = Math.max(0, pieces(x.wrote) - pieces(x.sent)) * PIECE / 1000;
    const say = x.closed ? "The server closed this recording. What did not arrive is still on this device." : trouble || (x.stopped ? (behind ? `Sending. About ${clock(behind)} is still only on this device. Keep this page open.` : "Sent. Closing the recording.") : behind > 6 ? `About ${clock(behind)} is only on this device so far.` : "The server has it up to a few seconds ago.");
    const el = $("mtSays"); if (el && el.textContent !== say) el.textContent = say;
  }
  function paintPill() {
    let pill = $("mtPill"); const show = R && Co.route().page !== "meetings";
    if (!show) return pill?.remove();
    if (!pill) { pill = h("a", { id: "mtPill", class: "mt-pill", href: "#/meetings" }); document.body.append(pill); }
    pill.textContent = "Recording " + clock((Date.now() - R.from + R.base) / 1000);
  }
  setInterval(() => {
    paintPill(); if (!R) return;
    if (!R.stopping) resume();
    const t = $("mtClock"); if (t) t.textContent = clock((Date.now() - R.from + R.base) / 1000);
    paintRec();
  }, 1000);
  (function level() { const bar = $("mtLevel"); if (bar && R?.an) { const d = new Uint8Array(R.an.fftSize); R.an.getByteTimeDomainData(d); bar.style.width = Math.min(100, Math.max(...d.map((v) => Math.abs(v - 128))) * 1.6) + "%"; } requestAnimationFrame(() => setTimeout(level, 80)); })();
  addEventListener("hashchange", () => setTimeout(paintPill, 0));

  /* ---- starting ---- */
  function agreeBox(title, ok, extra, then) {
    const box = $("coBox"), err = h("p", { class: "err", role: "alert" }), go = h("button", { type: "submit", class: "btn btn--main", disabled: true }, ok), name = h("input", { class: "input", name: "title", maxlength: "120", autocomplete: "off", "aria-label": "Name of the meeting", placeholder: "Name of the meeting (optional)" });
    const tick = h("input", { type: "checkbox", class: "check", name: "agreed", onchange: (e) => { go.disabled = !e.target.checked; } });
    box.replaceChildren(h("form", { method: "dialog", onsubmit: async (e) => { e.preventDefault(); if (!tick.checked) return; go.disabled = true; err.textContent = ""; try { await then(name.value.trim()); box.close(); await Co.refresh(); } catch (x) { err.textContent = x.message; go.disabled = false; } } },
      h("h2", {}, title), h("p", {}, AGREE), h("div", { class: "field" }, name), extra, h("label", { class: "mt-agree" }, tick, h("span", {}, "Everyone here agreed")), err, h("div", { class: "box__do" }, btn("Cancel", () => box.close()), go)));
    box.showModal();
  }
  const record = () => agreeBox("Record a meeting", "Start recording", null, async (title) => {
    const stream = await microphone();
    try { const m = await api("/meetings", { json: { source: "record", agreed: true, title } }); await begin(m.id, stream); }
    catch (e) { stream.getTracks().forEach((t) => t.stop()); throw e; }
  });
  function upload() {
    const file = h("input", { type: "file", class: "input", name: "file", accept: "audio/*,.m4a,.mp3,.wav,.webm,.ogg,.aac,.mp4,.amr,.opus,.flac,.3gp", "aria-label": "The recording" });
    agreeBox("Upload a recording", "Upload", h("div", { class: "field" }, file), async (title) => {
      const f = file.files[0]; if (!f) throw new Co.Fail("Choose the file first.", 422);
      const m = await api("/meetings", { json: { source: "upload", agreed: true, title: title || f.name.replace(/\.[^.]+$/, "") } });
      try { await api(`/meetings/${m.id}/audio?name=${enc(f.name)}`, { method: "PUT", body: f, headers: { "content-type": "application/octet-stream" } }); }
      catch (e) { await api("/meetings/" + m.id, { method: "DELETE" }).catch(() => {}); throw e; }
      location.hash = "#/meetings/" + m.id;
    });
  }
  const typed = (source, head, label, hint) => Co.form({ title: head, ok: "Keep it", fields: [{ name: "title", label: "Name", max: 120 }, { name: "text", label, type: "area", max: 200000, required: true, hint }], submit: async (f) => { const m = await api("/meetings", { json: { source, title: f.title, text: f.text } }); Co.go("meetings/" + m.id); } });
  const paste = () => typed("paste", "Paste a transcript", "The words", "One line for each thing said. Write the name first, as in \u201cMei: I will send it on Friday\u201d.");
  const notes = () => typed("notes", "Type notes", "Your notes");

  /* ---- the list ---- */
  const SERVER = { off: "Recording needs the Meetings server, and it is not set up in this copy. You can still type notes or paste a transcript.", down: "The Meetings server is not answering, so recording and uploading wait. You can still type notes or paste a transcript.", refused: "The Meetings server refused Netie's key, so recording and uploading wait. You can still type notes or paste a transcript." };
  const STATE = { recording: "Not finished", working: "Being written down", failed: "Could not be read", ready: "" };
  function panel(x, live) {
    return h("section", { class: "mt-live" + (live ? " is-on" : ""), id: "mtLive", "data-mid": x.mid, "aria-label": "Recording" },
      h("p", { class: "mt-live__top" }, live && h("i", { class: "mt-dot", "aria-hidden": "true" }), h("b", { id: "mtClock" }, clock(x.ms / 1000)), h("span", {}, live ? "Recording" : x.stopped ? "Stopped" : "A recording was interrupted")),
      live && h("div", { class: "mt-level", "aria-hidden": "true" }, h("i", { id: "mtLevel" })), h("p", { id: "mtSays", role: "status", class: "mute" }, ""),
      h("div", { class: "acts" }, live && btn("Stop and save", () => Co.act(stop), { class: "btn--main mt-stop" }),
        !live && !x.stopped && !x.closed && btn("Go on recording", () => Co.act(async () => { const stream = await microphone(); await begin(x.mid, stream); await Co.refresh(); }), { class: "btn--main" }),
        !live && !x.stopped && !x.closed && btn("Stop and save", () => Co.act(async () => { await patch(x.mid, (r) => { r.stopped = true; }); await send(); await Co.refresh(); })),
        x.closed && btn("Download what is here", () => Co.act(() => download(x))),
        !live && btn("Throw away", () => Co.act(async () => { if (!confirm("Throw away the audio that is kept on this device?")) return; await drop(x.mid); await Co.refresh(); }), { class: "btn--quiet btn--bad" })));
  }
  async function download(x) {
    for (let seg = 0; seg < x.segs; seg++) {
      const all = await tx("chunks", "readonly", (s) => s.getAll(IDBKeyRange.bound([x.mid, seg], [x.mid, seg, []])));
      if (!all.length) continue;
      const a = h("a", { href: URL.createObjectURL(new Blob(all.map((c) => c.blob))), download: `meeting-part-${seg + 1}.${all[0].ext}` }); document.body.append(a); a.click(); a.remove();
    }
  }
  async function listPage(el) {
    const got = await api("/meetings"); me = got.me; const can = got.can_change, ok = got.server === "ok";
    let local = []; try { local = (await recs()).filter((x) => x.who === me); } catch { /* a private window keeps nothing */ }
    const busy = R || local.length, here = R && local.find((x) => x.mid === R.mid);
    el.append(Co.head("Meetings"));
    if (got.server !== "ok") el.append(h("p", { class: "mt-note", role: "status" }, SERVER[got.server]));
    if (can) el.append(h("div", { class: "mt-start" }, !busy && ok && h("button", { type: "button", class: "mt-rec", onclick: record }, h("span", { "aria-hidden": "true" }, Look.icon("mic")), h("b", {}, "Record")),
      h("div", { class: "acts" }, ok && btn("Upload a recording", upload), btn("Paste a transcript", () => paste()), btn("Type notes", () => notes(), { class: "btn--quiet" }))));
    if (here) el.append(panel(here, true));
    for (const x of local) if (!R || x.mid !== R.mid) { const held = (await navigator.locks.query()).held.some((l) => l.name === "netie-meetings-live-" + x.mid); if (!held) el.append(panel(x, false)); }
    if (!got.meetings.length) el.append(Co.empty("No meetings yet", "Record one, or paste what was said. A meeting is private to you until you share it."));
    else el.append(h("ul", { class: "rows mt-list", "aria-label": "Meetings" }, got.meetings.map((m) => h("li", { "data-m": m.id }, h("a", { href: "#/meetings/" + m.id, "data-row": m.id, "data-k": "m" + m.id }, h("b", {}, m.title), h("small", {}, [Co.niceDay(m.day), m.duration > 0 && clock(m.duration), m.mine ? (m.shared ? "Shared" : "Only you") : "From " + m.owner_name].filter(Boolean).join(", ")), STATE[m.state] && h("em", {}, STATE[m.state]))))));
    paintRec(); send();
    if (got.meetings.some((m) => m.state === "working")) later(el, () => Co.refresh(), 5000);
  }
  function later(el, fn, ms) { setTimeout(() => { if (el.isConnected && !document.hidden && !document.querySelector("dialog[open]")) fn(); else if (el.isConnected) later(el, fn, ms); }, ms); }

  /* ---- one meeting ---- */
  let player = null;
  function hear(i) {
    const line = document.querySelector(`#page [data-line="${i}"]`); if (!line) return;
    document.querySelectorAll("#page .mt-line.is-on").forEach((x) => x.classList.remove("is-on")); line.classList.add("is-on"); line.scrollIntoView({ block: "center", behavior: Look.calm() ? "auto" : "smooth" });
    const at = line.dataset.start; if (!player || at === undefined) return;
    const go = () => { player.currentTime = Number(at); player.play().catch(() => Co.said("Press play to hear it.")); };
    if (player.readyState) go(); else { player.addEventListener("loadedmetadata", go, { once: true }); player.load(); }
  }
  async function onePage(el, id) {
    const got = await api("/meetings/" + enc(id)), m = got, mine = m.mine, path = "/meetings/" + enc(id);
    if (!me) me = (await api("/meetings")).me;
    const [acc, projects] = mine ? await Promise.all([Co.accounts(), Co.list("projects")]) : [[], []];
    const change = (body, said) => Co.act(async () => { await api(path, { method: "PATCH", json: body }); if (said) Co.said(said); await Co.refresh(); });
    const post = (to, body = {}) => Co.act(async () => { await api(`${path}/${to}`, { json: body }); await Co.refresh(); });
    const makeTasks = (keys) => Co.act(async () => {
      const res = await api(path + "/tasks", { json: keys ? { keys } : {} }); await Co.refresh(); const n = res.made.length;
      Co.said(n ? Co.some(n, "task") + " made" : "Already a task", n ? { text: "Undo", run: async () => { for (const c of [...res.history_ids].reverse()) await api(`/company/history/${enc(c)}/undo`, { json: {} }); await Co.refresh(); } } : null);
    });
    const more = () => [{ text: "Change the name", icon: "edit", run: () => Co.form({ title: "Name of the meeting", values: { title: m.title }, fields: [{ name: "title", label: "Name", max: 120 }], submit: async (f) => { if ("title" in f) await api(path, { method: "PATCH", json: { title: f.title } }); } }) },
      m.minutes && { text: "Make an editable Doc", icon: "docs", run: () => Co.act(async () => { if (!m.doc_id && !confirm("Everyone in the company can open a Doc. The summary, decisions and to-dos go in it, not the transcript. Make it?")) return; const d = await api(path + "/doc", { json: {} }); Co.go("docs/" + d.doc_id); }) },
      m.state === "ready" && (m.turns.length || m.notes) && { text: "Write the minutes again", icon: "netie", run: () => post("minutes") },
      "-", { text: "Delete", icon: "bin", bad: true, run: () => Co.act(async () => { const kept = m.source === "record" || m.source === "upload" ? " The recording is moved to the trash on the Meetings server, not erased." : ""; if (!confirm("Delete this meeting?" + kept + " Tasks you made from it stay.")) return; await api(path, { method: "DELETE" }); await drop(id).catch(() => {}); Co.go("meetings"); }) }].filter(Boolean);
    el.append(h("header", { class: "head" }, h("div", {}, h("h1", { "data-record": id }, m.title), h("p", { class: "lead" }, [Co.niceDay(m.day, true), m.duration > 0 && clock(m.duration), !mine && "from " + m.owner_name].filter(Boolean).join(", "))),
      mine && h("div", { class: "acts" }, btn(m.shared ? "Make private" : "Share with the company", () => change({ shared: !m.shared }, m.shared ? "Only you can open it now" : "Everyone in the company can open it now")), Co.moreBtn(m.title, more))));
    el.append(h("p", { class: "mt-who mute" }, m.shared ? "Shared: everyone in the company can open it." : "Private to you until you share it.", m.agreed_at && ` ${m.agreed_by} ticked \u201cEveryone here agreed\u201d on ${Co.stamp(m.agreed_at).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" })}.`));
    if (mine) {
      const pick = (field, label, list, name) => h("label", {}, h("span", {}, label), h("select", { class: "input", "data-k": field, onchange: (e) => change({ [field]: e.target.value }) }, [["", "None"], ...list.map((x) => [x.id, x[name]])].map(([v, t]) => h("option", { value: v, selected: v === m[field] }, t))));
      el.append(h("div", { class: "mt-links" }, pick("account_id", "Customer", acc, "name"), pick("project_id", "Project", projects, "title")));
    }
    if (m.state === "recording") {
      let local; try { local = await rec_(id); } catch { local = null; }
      el.append(h("div", { class: "mt-note" }, local || R?.mid === id ? h("p", {}, "This recording is not finished. ", Co.link("Go to it", "#/meetings")) : h("p", {}, "This recording is not finished. If the device that recorded it is gone, save what reached the server."), mine && !local && m.has_audio && btn("Save what arrived", () => post("done"))));
      later(el, () => Co.refresh(), 5000); return;
    }
    if (m.state === "working") { el.append(h("p", { class: "mt-note", role: "status" }, "Writing down what was said. A long meeting takes a while. You can leave this page.")); later(el, () => Co.refresh(), 3000); }
    if (m.state === "failed") el.append(h("div", { class: "mt-note", role: "alert" }, h("p", {}, m.error), mine && m.has_audio && btn("Try again", () => post("redo"))));
    player = m.has_audio && m.state === "ready" ? h("audio", { controls: true, preload: "none", class: "mt-player", src: `/crew${path}/audio` }) : null;
    const mi = m.minutes, hearBtn = (i) => m.turns.length > 0 && btn(m.has_audio && m.turns[i]?.start !== null ? "Hear it" : "See the words", () => hear(i), { class: "btn--small btn--quiet" });
    if (m.minutes_state === "writing") { el.append(h("p", { class: "mt-note", role: "status" }, "Writing the minutes.")); later(el, () => Co.refresh(), 2000); }
    else if (m.minutes_why) el.append(h("div", { class: "mt-note", role: "status" }, h("p", {}, m.minutes_why), mine && btn("Write the minutes", () => post("minutes"))));
    else if (!mi && mine && m.state === "ready" && !m.turns.length && m.notes) el.append(h("div", { class: "mt-note" }, btn("Write minutes from my notes", () => post("minutes"))));
    if (mi && m.minutes_state !== "writing") {
      el.append(Co.section("Summary", null, h("p", { class: "mt-text" }, mi.summary || "No summary."), h("p", { class: "mute small" }, "Written by an AI model. Each decision and to-do was checked against the words it came from. Read the summary against the transcript.")));
      el.append(Co.section(["Decisions", mi.decisions.length], null, mi.decisions.length ? h("ul", { class: "mt-items" }, mi.decisions.map((d) => h("li", {}, h("span", {}, d.text), hearBtn(d.line)))) : h("p", { class: "mute" }, "No decision was said.")));
      const left = mi.todos.filter((t) => !t.made);
      el.append(Co.section(["To-dos", mi.todos.length], mine && mi.todos.length ? "A task is seen by everyone in the company. The recording and the transcript stay as they are." : null,
        mi.todos.length ? h("ul", { class: "mt-items" }, mi.todos.map((t) => h("li", { "data-todo": t.key }, h("span", {}, t.task, h("small", { class: "mute" }, [t.owner || "Nobody yet", t.due ? "by " + Co.niceDay(t.due) : "no date"].join(", "))), hearBtn(t.line), t.made ? Co.chip("tasks/" + t.made, { label: t.made }) : mine && btn("Make it a task", () => makeTasks([t.key]), { class: "btn--small" })))) : h("p", { class: "mute" }, "No to-do was said."),
        mine && left.length > 1 && btn("Make them all tasks", () => makeTasks(null), { class: "btn--main" }),
        mi.left_out.length > 0 && h("details", { class: "mt-out" }, h("summary", {}, `Left out, because the transcript does not say it (${mi.left_out.length})`), h("ul", {}, mi.left_out.map((x) => h("li", {}, x))))));
    }
    if (player) el.append(player);
    if (m.turns.length) {
      const rename = (who) => Co.form({ title: "Who is " + who + "?", ok: "Change the name", fields: [{ name: "to", label: "Name", required: true, max: 40 }], submit: async (f) => { await api(path, { method: "PATCH", json: { speaker: { from: who, to: f.to } } }); } });
      el.append(Co.section("Transcript", m.has_audio ? "Press a line to hear that second." : null, h("ol", { class: "mt-lines" }, m.turns.map((t, i) => h("li", { class: "mt-line", "data-line": i, "data-start": t.start ?? undefined },
        t.who && h("button", { type: "button", class: "plain mt-name", disabled: !mine, title: mine ? "Change the name" : null, onclick: () => rename(t.who) }, t.who),
        h("button", { type: "button", class: "plain mt-words", onclick: () => hear(i) }, t.start !== null && h("time", {}, clock(t.start)), t.text))))));
    }
    if (mine) el.append(Co.section("Your notes", null, h("textarea", { class: "input mt-notes", "aria-label": "Your notes", maxlength: "200000", rows: "4", "data-k": "notes", value: m.notes, onchange: (e) => Co.act(async () => { await api(path, { method: "PATCH", json: { notes: e.target.value } }); Co.said("Notes kept"); }) })));
    else if (m.notes) el.append(Co.section("Notes", null, h("p", { class: "mt-text" }, m.notes)));
    send();
  }

  Co.page("meetings", { title: "Meetings", icon: "mic", async render(el, r) { if (r.id) await onePage(el, r.id); else await listPage(el); } });
  Look.command((q) => /^(record|meeting)/i.test(q) ? [{ name: "Record a meeting", icon: "mic", go: () => Co.go("meetings") }] : []);
  /* What a reload or a lost connection left behind is sent from whichever page is open. */
  const resend = () => setTimeout(async () => { try { if (!(await recs()).length) return; me = (await api("/meetings")).me; send(); } catch { /* nothing kept, or no company app */ } }, 500);
  if (document.readyState === "loading") addEventListener("DOMContentLoaded", resend); else resend();
})();

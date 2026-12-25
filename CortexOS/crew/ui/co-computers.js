"use strict";
/* Computers: what a helper does on a computer of its own, live, and a person's hand in it.
   What came from a page goes in as a text node (Co.h) or as a picture, never as markup. The picture is asked for only
   while somebody looks. Keys typed after "Take over" go straight to that computer; nothing here keeps them.

   For other parts: Co.computers.strip(chatId) gives the small live view for a chat; it reads for itself and hides when there is no job. */
(() => {
  const { h, btn, link, api } = Co, enc = encodeURIComponent, icon = Look.icon;
  Object.assign(Look.ICONS, { computers: "M4 5.5h16v10.5H4zM9 19.5h6M12 16v3.500", hand: "M8.500 12V6.800a1.500 1.500 0 0 1 3 0V11M11.500 11V5.600a1.500 1.500 0 0 1 3 0V11M14.500 11V7.200a1.500 1.500 0 0 1 3 0V14c0 3.300-2.200 5.500-5.300 5.500-2.700 0-4-1.200-5.200-3.400L5.300 13a1.500 1.500 0 0 1 2.600-1.500l.6 1", copy: "M8.500 8.500h10v10h-10zM5.500 15.500v-10h10", reload: "M18.500 12a6.500 6.500 0 1 1-2-4.700M18.500 4.500v3.500H15", backward: "M14.500 6.500L9 12l5.500 5.500" });
  const fill = (el, ...kids) => { el.replaceChildren(); return Co.add(el, kids); };
  const phone = () => matchMedia("(pointer: coarse) and (max-width: 900px)").matches;
  const who = (w) => Co.who(w) || "A helper", ago = (s) => { const n = Math.max(0, Math.round(Date.now() / 1000 - s)); return n < 60 ? "just now" : n < 3600 ? `${Math.floor(n / 60)} min ago` : n < 86400 ? `${Math.floor(n / 3600)} h ago` : Co.niceDay(Co.iso(new Date(s * 1000))); };
  const size = (n) => n < 1024 ? `${n} bytes` : n < 1048576 ? `${Math.round(n / 1024)} KB` : `${(n / 1048576).toFixed(1)} MB`, host = (u) => { try { return new URL(u).hostname.replace(/^www\./, ""); } catch { return ""; } };
  const ENDED = { done: "Done", stopped: "Stopped", lost: "Broken off" };
  const sure = (title, text, ok) => new Promise((done) => { let yes = false; const box = Look.sheet({ title, body: h("p", {}, text), actions: [btn("Not now", () => box.close()), btn(ok, () => { yes = true; box.close(); }, { class: "btn--bad" })], onclose: () => done(yes) }); });

  /* ---- the live picture. One request at a time, and none while nobody looks ---- */
  function live(box, { every = () => 1000, alt = "The screen of this computer", onstate } = {}) {
    const img = h("img", { class: "cp-pic", alt, draggable: "false" }), root = h("div", { class: "cp-live" }, img); let mark = "", url = "", timer = 0, busy = false, over = false, on = true;
    const look = async () => {
      clearTimeout(timer); if (over) return; if (!root.isConnected) { timer = setTimeout(look, 400); if (++root.lost > 20) stop(); return; } root.lost = 0;
      if (on && !busy && !document.hidden && root.checkVisibility?.() !== false) {
        busy = true;
        try {
          const res = await fetch(`/crew/computers/${enc(box)}/picture`, { headers: { ...NetieCompany.head(), ...(mark ? { "if-none-match": mark } : {}) } });
          if (res.status === 200) { const next = URL.createObjectURL(await res.blob()), was = url; mark = res.headers.get("etag") || ""; img.src = url = next; await img.decode().catch(() => {}); if (was) URL.revokeObjectURL(was); root.classList.add("has-pic"); onstate?.(""); }
          else if (res.status !== 304) { let why = ""; try { why = (await res.json()).detail; } catch { /* no reason */ } onstate?.(String(why || "There is no picture just now.")); }
          else onstate?.("");
        } catch { onstate?.("No connection."); }
        busy = false;
      }
      timer = setTimeout(look, every());
    };
    const stop = () => { over = true; clearTimeout(timer); if (url) URL.revokeObjectURL(url); };
    root.lost = 0; timer = setTimeout(look, 0);
    return Object.assign(root, { img, now: () => { clearTimeout(timer); timer = setTimeout(look, 30); }, stop, switch: (v) => { on = v; if (v) root.now(); }, forget: () => { mark = ""; root.classList.remove("has-pic"); } });
  }

  /* ---- what waits for a yes: the very request, field by field ---- */
  function askCard(a, after, { small = false, can = true } = {}) {
    const other = a.host !== a.page_host, said = h("p", { class: "cp-ask__said", role: "status" }), acts = h("div", { class: "acts" });
    const say = (yes) => Co.act(async () => { acts.querySelectorAll("button").forEach((b) => { b.disabled = true; }); try { const r = await api("/computers/asks/" + enc(a.id), { json: { yes } }); said.textContent = r.text; Co.said(r.text); acts.remove(); } finally { acts.querySelectorAll("button").forEach((b) => { b.disabled = false; }); await after?.(yes); } });
    if (can) acts.append(btn("Yes, send it", () => say(true), { class: "btn--main", "data-k": "yes" + a.id }), btn("No", () => say(false), { "data-k": "no" + a.id }));
    const value = (f) => f.secret ? h("em", {}, "typed by a person, not shown") : f.value === "" ? h("em", {}, "empty") : h("span", {}, f.value, f.cut && h("em", {}, " and more"));
    return h("section", { class: "cp-ask" + (small ? " cp-ask--small" : ""), "aria-label": "May this be sent?" },
      h("h2", {}, a.pressed ? "May this be sent?" : "The page wants to send this by itself"),
      h("p", {}, a.button ? [h("b", {}, a.button), " on "] : "From ", h("b", {}, a.page_host || "this page"), " sends ", a.fields.length ? (a.fields.length + a.more === 1 ? "this one field" : `these ${a.fields.length + a.more} fields`) : "a request", " to ", other ? ["another website: ", h("b", { class: "cp-other" }, a.host)] : "the same website", ".", a.why && " " + a.why),
      a.fields.length > 0 && h("dl", { tabindex: "0", role: "region", "aria-label": "What would be sent" }, a.fields.map((f) => h("div", {}, h("dt", {}, f.name || "Text", f.unseen && h("small", {}, "not shown on the page")), h("dd", {}, value(f)))), a.more > 0 && h("div", {}, h("dt", {}, ""), h("dd", {}, `and ${a.more} more`))),
      !a.fields.length && h("p", { class: "mute" }, "It takes no fields along."), a.note && h("p", { class: "ask-ink" }, a.note),
      h("p", { class: "cp-ask__to" }, `${a.method} ${a.to}`), acts, said);
  }

  /* ---- steps, in plain words ---- */
  const stepLine = (s) => h("li", { "data-ok": s.ok ? null : "no", "data-by": s.by === "helper" ? null : "person" }, h("span", {}, s.by === "helper" ? null : h("b", {}, who(s.by), " "), s.by === "helper" ? s.words : s.words.charAt(0).toLowerCase() + s.words.slice(1), s.host && !s.words.includes(s.host) && h("small", {}, s.host)), s.note && h("small", { class: "cp-note" }, s.note));
  const fileRow = (job, f) => h("li", {}, h("a", { href: `/crew/computers/kept/${job}/${enc(f.name)}`, download: f.name }, icon("file"), h("span", {}, f.name)), h("small", {}, size(f.size)));

  /* ---- the big view of one computer ---- */
  function stage(box, first, can) {
    let v = first, seen = "", timer = 0, mine = false, hot = 0, W = 1280, H = 800;
    const veil = h("div", { class: "cp-veil", hidden: true }), pic = live(box, { every: () => mine ? (Date.now() - hot < 4000 ? 160 : 700) : 1000, onstate: (why) => { trouble = why; cover(); } }); let trouble = "", making = false;
    const keys = h("textarea", { class: "cp-keys", "aria-label": "Keys typed here go to the computer", autocomplete: "off", autocapitalize: "off", spellcheck: "false", rows: 1, tabindex: "-1" }), ripple = h("i", { class: "cp-ripple", "aria-hidden": "true" });
    const screen = h("div", { class: "cp-screen" }, pic, ripple, keys, veil), bar = h("div", { class: "cp-bar" }), side = h("div", { class: "cp-side" }), asks = h("div", { class: "cp-asks" }), hands = h("div", { class: "cp-hands", hidden: true }), win = h("div", { class: "cp-win" }, bar, screen, hands), root = h("div", { class: "cp-stage" }, h("div", { class: "cp-main" }, asks, win, h("div", { class: "cp-under" })), side);

    /* the person's hand: in order, one after the other */
    let line = Promise.resolve(), text = "";
    const send = (what) => { hot = Date.now(); if ("x" in what) what = { ...what, w: W, h: H }; line = line.then(() => api(`/computers/${enc(box)}/input`, { json: what })).then((r) => { pic.now(); if (r?.dialog) look(); return r; }).catch((e) => { Co.said(e.message); if (e.status === 409) look(); }); return line; };
    const flush = () => { const t = text; text = ""; if (t) send({ do: "text", text: t }); };
    const at = (e) => { const r = pic.getBoundingClientRect(); return { x: Math.max(0, Math.min(W, Math.round((e.clientX - r.left) / r.width * W))), y: Math.max(0, Math.min(H, Math.round((e.clientY - r.top) / r.height * H))) }; };
    let down = null, moved = 0, spot = 0;
    screen.addEventListener("pointerdown", (e) => { if (!mine || v.job?.dialog || e.button || e.target.closest("button")) return; const touch = e.pointerType !== "mouse"; e.preventDefault(); if (!touch) keys.focus({ preventScroll: true }); flush(); const p = at(e); down = { ...p, n: e.detail, pulled: false, touch, slid: false, last: p, timer: setTimeout(() => pull(), touch ? 550 : 350) }; screen.setPointerCapture(e.pointerId); const r = screen.getBoundingClientRect(); ripple.style.cssText = `left:${e.clientX - r.left}px;top:${e.clientY - r.top}px`; ripple.classList.remove("is-on"); void ripple.offsetWidth; ripple.classList.add("is-on"); });
    const pull = () => { if (down && !down.pulled && !down.slid) { clearTimeout(down.timer); down.pulled = true; send({ do: "down", x: down.x, y: down.y }); } };
    screen.addEventListener("pointermove", (e) => { if (!mine || !down) return; const p = at(e); if (down.touch && !down.pulled) { if (!down.slid && Math.hypot(p.x - down.x, p.y - down.y) < 8) return; clearTimeout(down.timer); down.slid = true; if (Date.now() - moved > 60) { moved = Date.now(); send({ do: "wheel", x: down.x, y: down.y, dx: down.last.x - p.x, dy: down.last.y - p.y }); down.last = p; } return; } if (Math.hypot(p.x - down.x, p.y - down.y) > 8) pull(); if (down.pulled && Date.now() - moved > 50) { moved = Date.now(); send({ do: "move", ...p, held: true }); } });
    screen.addEventListener("pointerup", async (e) => {
      if (!down) return; const was = down, p = at(e); down = null; clearTimeout(was.timer); if (was.slid) { if (p.y !== was.last.y || p.x !== was.last.x) send({ do: "wheel", x: was.x, y: was.y, dx: was.last.x - p.x, dy: was.last.y - p.y }); return; } if (was.pulled) { send({ do: "move", ...p, held: true }); send({ do: "up", ...p }); return; }
      const got = await send({ do: "press", x: was.x, y: was.y, times: Math.min(3, Math.max(1, was.n)) }); if (was.touch) { spot = was.y; aim(got?.typing || ""); }
      if (got?.select) Look.menu({ x: e.clientX, y: e.clientY }, got.select.options.map((o, n) => ({ text: o || "(empty)", on: n === got.select.at || undefined, run: () => send({ do: "choose", x: was.x, y: was.y, n }) })), { title: "Choose" });
    });
    screen.addEventListener("wheel", (e) => { if (!mine) return; e.preventDefault(); if (Date.now() - moved < 60) return; moved = Date.now(); send({ do: "wheel", ...at(e), dx: e.deltaX, dy: e.deltaMode ? e.deltaY * 40 : e.deltaY * 2 }); }, { passive: false });
    const NAMED = ["Enter", "Escape", "Tab", "Backspace", "Delete", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "PageUp", "PageDown", "Home", "End"];
    keys.addEventListener("keydown", (e) => { e.stopPropagation(); if (!mine || e.isComposing) return; if (e.key === "Escape" && e.shiftKey) { e.preventDefault(); root.querySelector("[data-k=give]")?.focus(); return; } const ctrl = e.ctrlKey || e.metaKey; if (NAMED.includes(e.key) || ctrl && /^[az]$/i.test(e.key)) { e.preventDefault(); flush(); send({ do: "key", key: e.key, shift: e.shiftKey, ctrl }); } });
    let wait = 0; const typed = () => { text += keys.value; keys.value = ""; clearTimeout(wait); wait = setTimeout(flush, 40); };
    keys.addEventListener("input", (e) => { if (!e.isComposing) typed(); }); keys.addEventListener("compositionend", typed);
    screen.addEventListener("focusin", () => screen.classList.toggle("is-hot", mine)); screen.addEventListener("focusout", () => screen.classList.remove("is-hot"));

    screen.addEventListener("pointercancel", () => { if (!down) return; const was = down; down = null; clearTimeout(was.timer); if (was.pulled) send({ do: "up", x: was.last.x, y: was.last.y }); });

    /* on a phone: a field one sees, for what goes to the page, and the keys a phone does not have */
    const word = h("input", { class: "input", type: "text", "aria-label": "What to type on the page", placeholder: "Type here for the page", autocomplete: "off", autocapitalize: "off", spellcheck: "false", enterkeyhint: "send", "data-k": "word", onkeydown: (e) => { e.stopPropagation(); if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); put().then(() => send({ do: "key", key: "Enter" })).then(look); } } });
    const eye = h("button", { type: "button", class: "btn btn--small", "aria-pressed": "false", onclick: () => veiled(word.type === "text") }, "Hide");
    const veiled = (on) => { word.type = on ? "password" : "text"; eye.setAttribute("aria-pressed", String(on)); eye.textContent = on ? "Show" : "Hide"; };
    const put = () => { const t = word.value; word.value = ""; return t ? send({ do: "text", text: t }) : Promise.resolve(); };
    const aim = (kind) => { hands.dataset.aim = kind; if (kind) { veiled(kind === "secret"); word.focus({ preventScroll: true }); } else word.blur(); };
    const key = (name, text, label) => h("button", { type: "button", class: "btn btn--small", "aria-label": label || null, onclick: () => send({ do: "key", key: name }).then(look) }, text);
    hands.append(h("form", { onsubmit: (e) => { e.preventDefault(); put().then(look); } }, word, eye, h("button", { type: "submit", class: "btn btn--small btn--main" }, "Put in")),
      h("div", { class: "cp-keyrow", role: "group", "aria-label": "Keys" }, key("Enter", "Enter"), key("Tab", "Next field"), key("Backspace", "Delete", "Delete one letter"), key("Escape", "Esc"), key("ArrowUp", "\u2191", "Up"), key("ArrowDown", "\u2193", "Down")));
    const fit = () => { const v = window.visualViewport, on = mine && phone(); root.classList.toggle("is-hand", on); document.documentElement.classList.toggle("cp-held", on); hands.hidden = !on; if (on) { win.style.setProperty("--top", `${v?.offsetTop || 0}px`); win.style.setProperty("--high", `${v?.height || innerHeight}px`); if (hands.contains(document.activeElement)) screen.scrollTop = spot / H * pic.offsetHeight - screen.clientHeight / 2; } else { win.style.removeProperty("--top"); win.style.removeProperty("--high"); } };
    const refit = () => { if (!root.isConnected) { window.visualViewport?.removeEventListener("resize", refit); window.visualViewport?.removeEventListener("scroll", refit); document.documentElement.classList.remove("cp-held"); return; } fit(); };
    window.visualViewport?.addEventListener("resize", refit); window.visualViewport?.addEventListener("scroll", refit);
    /* the page is drawn as wide as this phone, so it can be read and pressed */
    const shape = () => { if (mine && phone() && v.job?.size) { fit(); const w = Math.round(innerWidth), tall = Math.round(innerHeight - bar.offsetHeight - hands.offsetHeight); if (v.job.size[0] !== w) return send({ do: "shape", w, h: tall }).then((r) => { if (r?.size && v.job) { v = { ...v, job: { ...v.job, size: r.size } }; paint(true); } }); } return null; };

    const act = (what, body) => Co.act(async () => { v = await api(`/computers/${enc(box)}/${what}`, { json: body || {} }); paint(true); });
    const take = () => act("take").then(() => { if (mine) { pic.forget(); pic.now(); if (!phone()) keys.focus({ preventScroll: true }); shape(); } });
    const use = () => { making = true; cover(); return act("use").finally(() => { making = false; cover(); }).then(() => { if (mine) { pic.forget(); pic.now(); shape(); bar.querySelector(".cp-url")?.focus(); } }); };
    const pass = () => { const say = h("textarea", { class: "input", rows: 3, "aria-label": "What Netie should do", placeholder: "Download this month's invoices and list them" }), box_ = Look.sheet({ title: "What should Netie do from here?", body: h("div", {}, h("p", {}, "Netie goes on at the page that is open, signed in as you are now. Whatever it wants to send still waits for your yes."), say), actions: [btn("Not now", () => box_.close()), btn("Let Netie go on", () => { const text = say.value.trim(); if (!text) { say.focus(); return; } box_.close(); Co.act(async () => { const got = await api(`/computers/${enc(box)}/pass`, { json: {} }); await api("/netie/room", { json: { thread: got.thread, text: `Go on at your own computer, on the page that is open there now: ${text}` } }); location.hash = "#/netie/t/" + enc(got.thread); }); }, { class: "btn--main" })] }); };
    const drop = (files) => Co.act(async () => { for (const f of files) { const r = await api(`/computers/${enc(box)}/files/${enc(f.name)}`, { method: "PUT", body: f, headers: { "content-type": "application/octet-stream" } }); Co.said(`${r.name} is on this computer now`); } await look(); });
    const pickFile = () => { const i = h("input", { type: "file", multiple: true }); i.onchange = () => drop([...i.files]); i.click(); };
    if (can) { root.addEventListener("dragover", (e) => { if (v.job && e.dataTransfer?.types.includes("Files")) { e.preventDefault(); root.classList.add("is-over"); } }); root.addEventListener("dragleave", (e) => { if (!root.contains(e.relatedTarget)) root.classList.remove("is-over"); }); root.addEventListener("drop", (e) => { root.classList.remove("is-over"); if (v.job && e.dataTransfer?.files.length) { e.preventDefault(); drop([...e.dataTransfer.files]); } }); }

    /* what lies over the picture when there is none, or when the page asks something */
    function cover() {
      const j = v.job; let words = null;
      if (making) words = h("p", { role: "status" }, h("b", {}, "It is being made ready"), "A few seconds.");
      else if (mine && j.dialog) { const field = j.dialog.kind === "prompt" && h("input", { class: "input", value: j.dialog.value || "", "aria-label": "Your answer" }), say = (yes) => send({ do: "answer", yes, text: field ? field.value : "" }).then(look); words = h("div", { class: "cp-dialog", role: "alertdialog", "aria-label": "The page asks" }, h("p", {}, j.dialog.text || "The page asks something."), field, h("div", { class: "acts" }, j.dialog.kind !== "alert" && btn("No", () => say(false)), btn(j.dialog.kind === "alert" ? "OK" : "Yes", () => say(true), { class: "btn--main" }))); }
      else if (!v.there) words = h("p", {}, h("b", {}, "It does not answer"), v.why || "Look whether it is running.");
      else if (!v.able) words = h("p", {}, h("b", {}, "It cannot be used yet"), v.why);
      else if (v.private) words = h("p", {}, h("b", {}, "In use"), "Somebody uses it privately.");
      else if (!j) words = h("p", {}, h("b", {}, v.shut ? "Out of use" : "Free"), v.shut ? "No helper gets it until you put it back in use." : "The next helper that needs a computer gets this one. You can also use it yourself, from a phone too.");
      else if (j.taken && !mine) words = h("p", {}, h("b", {}, `${who(j.taken_name)} has it now`), "Nobody else sees the screen while a person types.");
      else if (trouble && !pic.classList.contains("has-pic")) words = h("p", {}, trouble);
      else if (trouble) words = null;
      const key = words ? words.textContent : ""; if (veil.dataset.key === key && !veil.hidden === !!words) return; veil.dataset.key = key; veil.hidden = !words; fill(veil, words); pic.hidden = !!words && !(mine && j?.dialog);
    }

    function paint(force) {
      const j = v.job; mine = !!j?.mine; [W, H] = (mine && j.size) || [1280, 800]; screen.style.setProperty("--shape", `${W} / ${H}`); fit(); const now = JSON.stringify([v, can]); if (!force && now === seen) return; seen = now;
      const keep = document.activeElement?.dataset?.k, had = root.contains(document.activeElement);
      root.dataset.mine = mine ? "yes" : ""; root.dataset.job = j ? "yes" : ""; pic.switch(!!j && !(j.taken && !mine)); cover();
      /* the strip above the picture: an address, and with your hands on it a real one */
      if (mine) { if (!bar.querySelector("form") || !bar.contains(document.activeElement)) { const url = h("input", { class: "input cp-url", value: j.url || "", "aria-label": "Address", inputmode: "url", spellcheck: "false", "data-k": "url", onkeydown: (e) => e.stopPropagation() });
        fill(bar, h("button", { type: "button", class: "icon", "aria-label": "Back", title: "Back", onclick: () => send({ do: "back" }).then(look) }, icon("backward")), h("button", { type: "button", class: "icon", "aria-label": "Open the page again", title: "Open the page again", onclick: () => send({ do: "reload" }).then(look) }, icon("reload")), h("form", { onsubmit: (e) => { e.preventDefault(); const to = url.value.trim(); if (to) { url.blur(); send({ do: "open", url: to }).then(look); } } }, url),
          j.tabs.length > 1 && h("button", { type: "button", class: "btn btn--small", "aria-haspopup": "menu", onclick: (e) => Look.menu(e.currentTarget, j.tabs.map((t) => ({ text: t.title || t.host || "Empty page", on: t.here || undefined, run: () => send({ do: "tab", n: t.n }).then(look) })), { title: "Open pages" }) }, `${j.tabs.length} tabs`), h("button", { type: "button", class: "btn btn--small btn--main cp-done", onclick: () => j.own ? Look.menu(bar.querySelector(".cp-done"), [{ text: "Let Netie go on from here", run: pass }, { text: "Give it back", run: () => act("give") }], { title: "Done here?" }) : act("give") }, "Done")); } }
      else fill(bar, h("span", { class: "cp-dots", "aria-hidden": "true" }, h("i"), h("i"), h("i")), h("span", { class: "cp-at" }, j && !(j.taken && !mine) ? (j.url && j.url !== "about:blank" ? [h("b", {}, host(j.url)), j.title && ` ${j.title}`] : "No page is open yet") : v.name));
      const cards = j ? j.asks : []; if (asks.dataset.ids !== cards.map((a) => a.id).join()) { asks.dataset.ids = cards.map((a) => a.id).join(); fill(asks, cards.map((a) => askCard(a, () => look(), { can }))); }
      drawSide(j); if (had && keep) root.querySelector(`[data-k="${CSS.escape(keep)}"]`)?.focus({ preventScroll: true });
    }

    function drawSide(j) {
      const old = side.querySelector(".cp-steps"), end = !old || old.scrollHeight - old.scrollTop - old.clientHeight < 40, top = old?.scrollTop || 0;
      if (!j) { fill(side, h("section", { class: "cp-who" }, h("div", {}, h("h2", {}, v.name), h("p", { class: "mute" }, !v.there ? "Does not answer" : v.private ? "In use" : v.shut ? "Out of use" : v.able ? "Free" : "Not ready"))),
        can && v.there && v.able && !v.private && !v.shut && h("div", { class: "acts cp-acts" }, btn("Use it myself", use, { class: "btn--main", "data-k": "use" })),
        can && v.there && !v.private && h("div", { class: "acts cp-acts" }, v.used_by_us && btn("Start clean", async () => { if (await sure("Start clean?", `Everything on ${v.name} goes: websites it is signed in to, its history and the files in its folder. The files of finished jobs stay in the list below.`, "Start clean")) { Co.said("It is being wiped"); await act("wipe"); Co.said(`${v.name} is as new`); } }, { "data-k": "wipe" }), btn(v.shut ? "Put it back in use" : "Take it out of use", () => act("shut", { on: !v.shut }), { "data-k": "shut" })),
        v.there && v.able && h("p", { class: "cp-small" }, v.used_by_us ? "The helper who had it last finds its websites and files again. Anybody else gets it wiped." : "It is wiped and ready.", !v.walls && " The browser's own walls are off here, so only the container holds it.", !v.python && " Programs cannot run on it.")); return; }
      const left = Math.max(0, j.most - j.used), state = j.taken ? (mine ? (j.own ? "Yours. Nobody else sees it." : "Yours. The helper sees nothing.") : `${who(j.taken_name)} has it`) : j.paused ? "Paused" : j.asks.length ? "Waits for your yes" : left === 0 ? "Waits for a word from you" : j.doing || "Thinking";
      const face = Look.who({ id: j.space, name: j.who }, { size: 40, state: j.asks.length || left === 0 ? "waiting" : j.paused || j.taken ? "still" : "working" });
      fill(side, h("section", { class: "cp-who" }, !j.own && face, h("div", {}, h("h2", {}, j.own ? v.name : who(j.who), j.private && h("small", {}, "only you see this")), h("p", { class: j.asks.length || left === 0 ? "ask-ink" : "mute", role: "status" }, state))),
        can && h("div", { class: "acts cp-acts" }, mine ? [j.own && btn("Let Netie go on", pass, { class: "btn--main", "data-k": "pass" }), btn("Give back", () => act("give"), { class: j.own ? null : "btn--main", "data-k": "give" })] : !j.taken && btn("Take over", take, { "data-k": "take" }), !j.taken && (j.paused || left === 0 ? btn("Go on", () => act("go"), { class: "btn--main", "data-k": "go" }) : btn("Pause", () => act("pause"), { "data-k": "pause" })), !mine && btn("Stop", () => act("stop"), { class: "btn--bad", "data-k": "stop" })),
        mine && h("p", { class: "cp-small" }, "Press into the picture and type. Passwords, cards and codes are yours to type; the helper never gets them. What you press here is sent at once. Shift and Esc brings you back out."),
        !j.own && h("div", { class: "cp-count", title: "Then it asks whether to go on" }, h("span", {}, `${j.used} of ${j.most} steps`), h("i", { style: `--at:${Math.min(100, 100 * j.used / j.most)}%` })),
        !j.own && h("ol", { class: "cp-steps", tabindex: "0", role: "log", "aria-label": "What it did" }, j.steps.length ? j.steps.map(stepLine) : h("li", { class: "mute" }, "Nothing yet.")),
        h("section", { class: "cp-files" }, h("h3", {}, "Files", can && h("button", { type: "button", class: "plain", "data-k": "put", onclick: pickFile }, "Put one on it")), j.files.length ? h("ul", {}, j.files.map((f) => fileRow(j.id, f))) : h("p", { class: "cp-small" }, "What it saves is here when it is done."), h("button", { type: "button", class: "plain", "data-k": "fetch", onclick: () => Co.act(async () => { const r = await api(`/computers/${enc(box)}/fetch`, { json: {} }); await look(); Co.said(r.files.length ? Co.some(r.files.length, "file") + " here" : "Its folder is empty"); }) }, "Get them now")));
      const list = side.querySelector(".cp-steps"); if (list) list.scrollTop = end ? list.scrollHeight : top;
    }
    const look = async () => { clearTimeout(timer); if (!root.isConnected) { pic.stop(); return; } if (!document.hidden) try { const was = v.job?.id; v = await api("/computers/" + enc(box)); paint(); if (was && !v.job) Co.refresh(); } catch (e) { if (e.status === 404) { Co.refresh(); return; } } timer = setTimeout(look, v.job ? 1200 : 4000); };
    paint(true); timer = setTimeout(look, 900); return root;
  }

  /* ---- jobs that are over ---- */
  function before(list) {
    return h("section", { class: "part cp-before" }, h("h2", {}, "Before"), h("ul", {}, list.map((j) => { const body = h("div", { class: "cp-old" }), d = h("details", { ontoggle: () => { if (d.open && !body.childElementCount) Co.act(async () => { const r = await api("/computers/before/" + j.id); fill(body, h("ol", { class: "cp-steps" }, r.steps.map(stepLine)), r.files.length > 0 && h("ul", { class: "cp-kept" }, r.files.map((f) => fileRow(j.id, f)))); }); } },
      h("summary", {}, h("b", {}, j.own ? "You" : who(j.who)), h("span", {}, j.own ? "Used it yourself" : j.state === "done" ? Co.some(j.count, "step") : `${ENDED[j.state] || j.state}. ${j.why}`), h("small", {}, [j.files.length > 0 && Co.some(j.files.length, "file"), j.box, ago(j.ended)].filter(Boolean).join(", "))), body); return h("li", {}, d); })));
  }

  /* ---- where a computer can stand ---- */
  const lineBox = (text) => { const pre = h("pre", { tabindex: "0" }, text); return h("div", { class: "cp-line" }, pre, h("button", { type: "button", class: "icon", "aria-label": "Copy this line", title: "Copy", onclick: () => Co.act(async () => { await navigator.clipboard.writeText(text); Co.said("Copied"); }) }, icon("copy"))); };
  async function where(el, r, top) {
    const day = (d) => new Date(d + "T00:00:00").toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
    Co.add(el, [top, h("div", { class: "cp-where" },
      h("section", { class: "part" }, h("h2", {}, "On your own server"), h("p", {}, r.own.text), h("p", {}, "Whoever looks after the server pastes this there, as root:"), lineBox(r.own.line)),
      h("section", { class: "part" }, h("h2", {}, "On a rented one"), h("p", {}, `It needs ${r.needs.memory}, ${r.needs.disk}, and ${r.needs.system}. These are examples, with what they cost on the day we looked. You order it there yourself, in your own name; nothing is ordered from here, and we never ask for the password.`),
        h("div", { class: "cp-offers" }, r.offers.map((o) => h("div", {}, h("span", {}, h("b", {}, o.name), h("small", {}, `${o.where}. ${o.size}. ${o.fits > 1 ? `Room for ${o.fits} computers` : "Room for one computer"}`)), h("span", { class: "cp-price" }, h("b", {}, o.price), h("small", {}, "a month")), h("small", { class: "cp-from" }, h("a", { href: /^https:\/\//.test(o.source) ? o.source : null, target: "_blank", rel: "noopener noreferrer nofollow", referrerpolicy: "no-referrer" }, o.said_by), `, looked up ${day(o.looked)}`)))),
        h("p", {}, "When it runs, paste this there, as root:"), lineBox(r.rented.line)),
      (!Co.access || Co.access.role === "owner") && h("section", { class: "part" }, h("h2", {}, "Then tell Netie"), h("p", {}, "At its end it prints two settings, CREW_COMPUTERS and CREW_COMPUTERS_TOKEN_FILE. Put them with the settings of Netie and start Netie again. The computer is then on this page.")))]);
  }

  Co.page("computers", { title: "Computers", icon: "computers", async render(el, r) {
    if (r.id === "rent") { await where(el, await api("/computers/rent"), h("header", { class: "head" }, h("div", {}, link("Computers", "#/computers", "up"), h("h1", {}, "Add a computer")))); return; }
    const got = await api("/computers"), list = got.computers, wrong = got.wrong.length > 0 && h("p", { class: "note note--ask" }, got.wrong.join(". "));
    if (!list.length) { await where(el, await api("/computers/rent"), [h("header", { class: "head" }, h("div", {}, h("h1", {}, "Computers"), h("p", { class: "lead" }, "A helper can have a computer of its own: a browser, a folder and Python, somewhere apart from yours. You watch it work, take over when you like, and nothing is sent or bought without your yes."))), wrong]); if (got.before.length) el.append(before(got.before)); return; }
    const on = list.find((c) => c.id === r.id) || list.find((c) => c.job?.asks.length) || list.find((c) => c.job) || list[0];
    const say = (c) => !c.there ? "Does not answer" : c.private ? "In use" : c.job ? (c.job.asks.length ? "Waits for you" : c.job.own ? "Yours now" : c.job.taken ? `${who(c.job.taken_name)} has it` : who(c.job.who)) : c.shut ? "Out of use" : c.able ? "Free" : "Not ready";
    Co.add(el, [h("header", { class: "head" }, h("div", {}, h("h1", { class: "sr" }, "Computers"), list.length > 1 ? h("nav", { class: "cp-pick", "aria-label": "Computers" }, list.map((c) => h("a", { href: "#/computers/" + enc(c.id), "aria-current": c === on ? "true" : null, "data-s": c.job?.asks.length ? "ask" : c.job ? "busy" : c.there && c.able && !c.shut ? "free" : "off", "data-k": "c" + c.id }, h("i", { "aria-hidden": "true" }), h("b", {}, c.name), h("small", {}, say(c))))) : h("b", { class: "cp-one" }, on.name)), h("div", { class: "acts" }, link("Add a computer", "#/computers/rent", "btn"))),
      wrong, got.line.length > 0 && h("p", { class: "cp-queue" }, `Waiting for a computer: ${got.line.map((x) => x.who ? who(x.who) : "a private thread").join(", ")}.`),
      got.can_change && got.stopped.map((s) => h("p", { class: "cp-queue" }, `You stopped ${who(s.who)}. It gets no computer for half an hour. `, h("button", { type: "button", class: "plain", onclick: () => Co.act(async () => { await api(`/computers/chat/${enc(s.space)}/again`, { json: {} }); Co.said(`${who(s.who)} may have a computer again`); await Co.refresh(); }) }, "Let it in again"))),
      stage(on.id, on, got.can_change), got.before.length > 0 && before(got.before), h("p", { class: "cp-more" }, link("Add a computer", "#/computers/rent"))]);
  } });

  /* ---- the small view in a chat ---- */
  function strip(space) {
    const root = h("section", { class: "cp-strip", hidden: true, "aria-label": "The computer of this helper" }); let seen = "", pic = null, box = "";
    const draw = (got) => {
      const n = got.now, key = JSON.stringify(got); if (key === seen) return; seen = key; if (!n) { root.hidden = true; pic?.stop(); pic = null; box = ""; root.replaceChildren(); return; }
      const j = n.job, over = !!j.ended, last = j.steps.at(-1), view = !over && n.there && !(j.taken && !j.mine);
      if (!view || box !== n.box) { pic?.stop(); pic = view ? live(n.box, { alt: "What the helper sees now" }) : null; box = view ? n.box : ""; }
      const words = over ? (j.state === "done" ? "Worked on a computer" : j.why || ENDED[j.state]) : j.taken ? (j.mine ? "You have its computer" : `${who(j.taken_name)} has its computer`) : j.paused ? "Paused on its computer" : j.asks.length ? "Waits for your yes" : j.used >= j.most ? "Waits for a word from you" : j.doing || "Works on its computer";
      root.hidden = false; root.dataset.over = over ? "yes" : ""; fill(root, h("div", { class: "cp-strip__top" }, pic && h("a", { href: "#/computers/" + enc(n.box), class: "cp-strip__pic", "aria-label": "Open the computer" }, pic), h("div", {}, h("b", { class: j.asks.length || !over && j.used >= j.most ? "ask-ink" : null, role: "status" }, words), h("small", {}, over ? [Co.some(j.used || j.steps.length, "step"), j.files.length ? `, ${Co.some(j.files.length, "file")}` : ""] : last ? last.words + (last.host && !last.words.includes(last.host) ? `, ${last.host}` : "") : "Getting ready"), over && j.files.length > 0 && h("ul", { class: "cp-kept" }, j.files.slice(0, 5).map((f) => fileRow(j.id, f)))),
        !over && h("div", { class: "acts" }, got.can_change && !j.taken && j.used >= j.most && btn("Go on", () => Co.act(async () => { await api(`/computers/${enc(n.box)}/go`, { json: {} }); await look(); }), { class: "btn--small btn--main" }), link(j.taken || !got.can_change ? "Look" : "Look and take over", "#/computers/" + enc(n.box), "btn btn--small"))), j.asks.map((a) => askCard(a, look, { small: true, can: got.can_change })));
    };
    let timer = 0, lost = 0; const look = async () => { clearTimeout(timer); if (!root.isConnected) { if (++lost > 40) { pic?.stop(); return; } timer = setTimeout(look, 500); return; } lost = 0; if (!document.hidden) try { draw(await api("/computers/chat/" + enc(space))); } catch (e) { if (e.status === 404 || e.status === 403) { root.hidden = true; return; } } timer = setTimeout(look, root.hidden || root.dataset.over ? 5000 : 1500); };
    timer = setTimeout(look, 0); return root;
  }

  Look.needs("computers", async () => { const got = await api("/computers/asks").catch(() => ({ asks: [] })); return (got.can_change ? got.asks : []).map((a) => ({ id: "computer-" + a.id, ref: "computer/" + a.id, order: 1, who: () => h("span", { class: "q__i" }, icon("computers")), title: `${who(a.helper)} wants to send something`, line: `${a.button ? `"${a.button}" on ` : ""}${a.page_host}`, at: a.at * 1000, open: "computers/" + a.box, view: (el) => el.append(askCard(a, () => Co.refresh(), { can: got.can_change })) })); });
  Co.computers = { strip, askCard };
})();

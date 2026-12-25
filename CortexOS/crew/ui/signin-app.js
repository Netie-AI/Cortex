"use strict";
/* Loaded into the app pages only when sign-in is on: who is here, and back to the door when the session ends. */
(() => {
  const ask = window.fetch.bind(window), out = () => { if (!leaving) { leaving = true; location.assign("/signin" + ({ "/": "?to=desk", "/desk": "?to=owner" }[location.pathname] || "") + (location.hash.startsWith("#/") ? location.hash : "")); } };
  let leaving = false;
  window.fetch = async (...a) => { const res = await ask(...a); if (res.status === 401) out(); return res; };
  async function look() { const res = await window.fetch("/crew/signin/me"); if (!res.ok) return null; const me = (await res.json()).person; if (!me) out(); return me; }
  /* A closed event stream gives no reason, so this asks now and then. */
  setInterval(() => { if (!document.hidden) look().catch(() => {}); }, 60000);
  /* Chats and files from before sign-in belong to nobody until the first owner takes them. */
  async function offer() {
    const got = await window.fetch("/crew/signin/before");
    if (!got.ok) return;
    const n = await got.json();
    const some = [[n.chats, "private chat"], [n.files, "file"], [n.more, "other thing"]].filter(([k]) => k).map(([k, w]) => `${k} ${w}${k === 1 ? "" : "s"}`); if (!some.length) return;
    const bar = document.createElement("div"), words = document.createElement("span"), take = document.createElement("button");
    bar.setAttribute("role", "status");
    bar.style.cssText = "position:fixed;left:12px;right:12px;bottom:12px;z-index:60;display:flex;gap:12px;align-items:center;justify-content:space-between;flex-wrap:wrap;padding:12px 16px;border-radius:10px;background:#1f2933;color:#fff";
    words.textContent = `Made before sign-in: ${some.length > 1 ? some.slice(0, -1).join(", ") + " and " + some.at(-1) : some[0]}.`;
    take.type = "button"; take.textContent = "Make them mine"; take.style.cssText = "padding:8px 14px;border-radius:8px;border:0;cursor:pointer";
    take.addEventListener("click", async () => {
      take.disabled = true;
      const res = await window.fetch("/crew/signin/before", { method: "POST" });
      if (res.ok) { location.reload(); return; }
      words.textContent = (await res.json().catch(() => ({}))).detail || "That did not work. Try again.";
      take.disabled = false;
    });
    bar.append(words, take); document.body.append(bar);
  }
  look().then((me) => {
    if (!me || !document.getElementById("rail")) return;
    const plain = Co.who; Co.who = (w) => w === me.name ? "You" : w === "person" ? "Before sign-in" : plain(w);
    Co.me = me;   /* the workspace switcher shows who is signed in, and leads to the account */
    if (me.role !== "owner") document.getElementById("learn").hidden = true;
    if (me.role === "viewer") { document.getElementById("write").style.display = "none"; document.getElementById("newBot").hidden = true; const note = document.createElement("p"); note.className = "note"; note.style.margin = "10px 14px 14px"; note.textContent = "You can read here but not write. An owner can change that."; document.getElementById("write").after(note); }
    if (Co.route().page !== "helpers") Co.refresh();
    if (me.role === "owner") offer().catch(() => {});
  }).catch(() => {});
})();

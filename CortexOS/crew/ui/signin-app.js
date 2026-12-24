"use strict";
/* Loaded into the app pages only when sign-in is on: who is here, and back to the door when the session ends. */
(() => {
  const ask = window.fetch.bind(window), out = () => { if (!leaving) { leaving = true; location.assign("/signin" + (["/", "/desk"].includes(location.pathname) ? "?to=desk" : "") + (location.hash.startsWith("#/") ? location.hash : "")); } };
  let leaving = false;
  window.fetch = async (...a) => { const res = await ask(...a); if (res.status === 401) out(); return res; };
  async function look() { const res = await window.fetch("/crew/signin/me"); if (!res.ok) return null; const me = (await res.json()).person; if (!me) out(); return me; }
  /* A closed event stream gives no reason, so this asks now and then. */
  setInterval(() => { if (!document.hidden) look().catch(() => {}); }, 60000);
  look().then((me) => {
    const rail = document.getElementById("rail"); if (!me || !rail) return;
    const plain = Co.who; Co.who = (w) => w === me.name ? "You" : w === "person" ? "Before sign-in" : plain(w);
    const link = document.querySelector('#rail a[data-page="activity"]').cloneNode(true); link.href = "/signin#account"; delete link.dataset.page; link.removeAttribute("aria-current");
    link.querySelector("path").setAttribute("d", "M12 5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7M5 20c.6-3.4 3.3-5 7-5s6.4 1.6 7 5"); const name = link.querySelector("span"); name.textContent = me.name; name.style.cssText = "overflow:hidden;text-overflow:ellipsis;white-space:nowrap"; link.title = "Your account"; link.setAttribute("aria-label", "Your account, " + me.name);
    document.getElementById("railMore").before(link);
    if (me.role !== "owner") document.getElementById("learn").hidden = true;
    if (me.role === "viewer") { document.getElementById("write").style.display = "none"; document.getElementById("newBot").hidden = true; const note = document.createElement("p"); note.className = "note"; note.style.margin = "10px 14px 14px"; note.textContent = "You can read here but not write. An owner can change that."; document.getElementById("write").after(note); }
    if (Co.route().page !== "helpers") Co.refresh();
  }).catch(() => {});
})();

"use strict";
/* Reads asked for at the same moment go to the server as one request, so a slow line pays one wait and not twenty.
   Only in the packed app: the server says so with the netie-lazy note in the page. Writes are never held back. */
(() => {
  if (!document.querySelector('meta[name="netie-lazy"]')) return;
  const ask = window.fetch.bind(window), MOST = 24, LONG = 6000;
  const SKIP = /\/(events|export|audio|picture|still|raw|download|zip|pack)(\/|\?|$)/;
  let waiting = [], timer = 0;
  const plain = (opt) => !opt || (!opt.signal && !opt.body && !opt.keepalive && !opt.cache && (!opt.method || opt.method === "GET") && Object.keys(opt.headers || {}).every((k) => k === "x-netie-company"));
  const alone = (job) => ask(job.url, job.opt).then(job.ok, job.no);

  async function send(urls, byUrl) {
    const all = urls.flatMap((u) => byUrl.get(u));
    if (urls.length === 1) return ask(all[0].url, all[0].opt).then((res) => all.map((j, i) => [j, i ? res.clone() : res]).forEach(([j, r]) => j.ok(r)), (e) => all.forEach((j) => j.no(e)));
    const open = new Set(urls), give = (i, item) => {
      const u = urls[i]; if (!open.delete(u)) return;
      for (const job of byUrl.get(u)) {
        if (!item || item.alone) alone(job);
        else job.ok(new Response([204, 304].includes(item.status) ? null : item.body, { status: item.status, headers: item.headers }));
      }
    };
    let res;
    try { res = await ask("/crew/pack?" + urls.map((u) => "p=" + encodeURIComponent(u)).join("&"), all[0].opt); } catch (e) { return all.forEach((j) => j.no(e)); }
    if (res.status === 401) return all.forEach((j) => j.ok(new Response('{"detail":"Please sign in."}', { status: 401 })));
    try {
      if (res.ok) {   /* a line for each answer, as soon as the server has it */
        const from = res.body.pipeThrough(new TextDecoderStream()).getReader(); let rest = "";
        for (let got = await from.read(); !got.done; got = await from.read()) {
          const lines = (rest + got.value).split("\n"); rest = lines.pop();
          for (const line of lines) if (line) give(...JSON.parse(line));
        }
      }
    } catch { /* cut off half way: what is still open is asked for by itself */ }
    urls.forEach((_, i) => give(i, null));
  }
  function flush() {
    const jobs = waiting; waiting = []; timer = 0;
    const byUrl = new Map(); for (const j of jobs) byUrl.set(j.url, [...(byUrl.get(j.url) || []), j]);
    let urls = [], length = 0;
    for (const u of byUrl.keys()) {
      const more = encodeURIComponent(u).length + 3;
      if (urls.length && (urls.length >= MOST || length + more > LONG)) { send(urls, byUrl); urls = []; length = 0; }
      urls.push(u); length += more;
    }
    if (urls.length) send(urls, byUrl);
  }
  const later = (url, opt) => new Promise((ok, no) => { waiting.push({ url, opt, ok, no }); timer ||= setTimeout(flush, 30); });

  /* What this page asked for when it was last opened here is asked for at once, while the rest of the app is still
     starting. Each answer is from now, is used only during this start, and is dropped at the first write. */
  const KEY = "netie:start", page = () => location.hash.replace(/^#\/?/, "").split(/[/?]/)[0] || "home";
  const early = new Map(), noted = new Set(), first = page();
  let starting = true;
  const kept = () => { try { return JSON.parse(localStorage.getItem(KEY) || "{}"); } catch { return {}; } };
  const forget = () => early.clear();
  const list = kept()[first];
  if (Array.isArray(list)) for (const url of list.slice(0, 60)) if (typeof url === "string" && url.startsWith("/crew/") && !SKIP.test(url)) { const got = later(url); got.catch(() => {}); early.set(url, got); }
  const save = () => { if (starting && noted.size) try { localStorage.setItem(KEY, JSON.stringify({ ...kept(), [first]: [...noted].slice(0, 60) })); } catch { /* a private window */ } };
  const started = () => { save(); starting = false; forget(); };
  addEventListener("pagehide", save);
  addEventListener("DOMContentLoaded", () => setTimeout(started, 8000));

  window.fetch = (url, opt) => {
    if (opt?.method && opt.method !== "GET" && !String(url).startsWith("/crew/bells/")) forget();
    if (typeof url !== "string" || !url.startsWith("/crew/") || url.length > 1500 || SKIP.test(url) || !plain(opt)) return ask(url, opt);
    if (starting) noted.add(url);
    const got = early.get(url);
    return got ? got.then((res) => res.clone(), () => later(url, opt)) : later(url, opt);
  };
})();

"use strict";
/* Only so that no connection shows a page of ours instead of the browser's error. Nothing is kept: every page and every
   figure still comes from the server. */
const PAGE = `<!DOCTYPE html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"><title>Netie is not connected</title>
<style>:root{color-scheme:light dark}body{margin:0;min-height:100vh;display:grid;place-content:center;justify-items:center;gap:8px;padding:24px;text-align:center;font:16px/1.5 system-ui,sans-serif}
i{width:56px;height:56px;border-radius:14px;background:#0d6b5c;margin-bottom:12px}h1{margin:0;font-size:20px}p{margin:0 0 12px;max-width:34ch}
a{display:inline-flex;align-items:center;min-height:44px;padding:0 20px;border-radius:10px;background:#0d6b5c;color:#fff;font-weight:600;text-decoration:none}</style>
<i></i><h1>No connection</h1><p>Netie could not be reached. Check that you are online, then try again. Nothing you saved is lost.</p><a href="/app">Try again</a></html>`;
addEventListener("install", () => skipWaiting());
addEventListener("activate", (e) => e.waitUntil(clients.claim()));
addEventListener("fetch", (e) => {
  if (e.request.mode !== "navigate") return;
  e.respondWith(fetch(e.request).catch(() => new Response(PAGE, { headers: { "content-type": "text/html; charset=utf-8" } })));
});

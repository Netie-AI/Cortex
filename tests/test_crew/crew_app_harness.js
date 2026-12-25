"use strict";
/* Runs CortexOS/crew/ui/app.js under node with a stub page, feeds it the
   server replies in process.argv[3] (JSON: {path: body}), then the steps in
   process.argv[4], and prints every innerHTML the screen wrote, by element id.
   Used by test_crew_for_customers_attack.py. No browser, no network. */
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
const replies = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
const steps = fs.readFileSync(process.argv[4], "utf8");
const written = {};

const any = new Proxy(function () {}, {
  get: (_t, k) => (k === "then" ? undefined : k === Symbol.toPrimitive ? () => "" : any),
  apply: () => any,
  set: () => true,
});
const els = {};
function el(id) {
  if (els[id]) return els[id];
  const own = { innerHTML: "", value: "", hidden: id !== "panel", dataset: {}, scrollHeight: 0, scrollTop: 0, clientHeight: 0, open: false, style: {}, files: [] };
  els[id] = new Proxy(function () {}, {
    get: (_t, k) => {
      if (k in own) return own[k];
      if (k === "then") return undefined;
      if (k === "querySelectorAll") return () => [];
      if (k === "contains") return () => false;
      return any;
    },
    set: (_t, k, v) => {
      own[k] = v;
      if (k === "innerHTML" || k === "textContent") (written[id] = written[id] || []).push(String(v));
      return true;
    },
  });
  return els[id];
}
globalThis.document = {
  getElementById: el, addEventListener() {}, querySelector: () => null, querySelectorAll: () => [],
  body: { dataset: {}, classList: { toggle() {} } }, activeElement: null, hidden: false,
};
globalThis.localStorage = { getItem: () => "", setItem() {} };
globalThis.history = { replaceState() {} };
globalThis.location = { hash: "", reload() {} };
globalThis.innerWidth = 1200;
globalThis.matchMedia = () => ({ matches: false });
globalThis.addEventListener = () => {};
globalThis.setInterval = () => 0;
globalThis.requestAnimationFrame = (fn) => fn();
globalThis.EventSource = class { addEventListener() {} close() {} };
globalThis.URL.createObjectURL = () => "blob:stub";
globalThis.fetch = async (url) => {
  const path = String(url).replace(/^\/crew/, "").split("?")[0];
  const hit = Object.keys(replies).find((k) => k === path) ?? Object.keys(replies).find((k) => path.startsWith(k));
  if (hit === undefined) return new Promise(() => {});
  const body = replies[hit];
  return { ok: true, status: 200, json: async () => body, arrayBuffer: async () => new ArrayBuffer(0) };
};

const run = new Function(src + "\n;return (async () => {\n" + steps + "\n})();");
run().then(
  () => setTimeout(() => process.stdout.write(JSON.stringify(written)), 50),
  (e) => { process.stderr.write(String(e && e.stack || e)); process.exit(2); },
);

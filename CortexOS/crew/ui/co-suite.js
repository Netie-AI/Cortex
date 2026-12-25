"use strict";
/* The other Netie apps, in the menu at the top left, and what they hand over to Crew. The contract is docs/SUITE.md. */
(() => {
  Co.suite = { apps: [], async load() { try { Co.suite.apps = (await Co.api("/suite")).apps; } catch { Co.suite.apps = []; } } };
})();

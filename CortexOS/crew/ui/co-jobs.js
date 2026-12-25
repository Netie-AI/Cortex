"use strict";
/* Jobs: one goal, done by a few helpers, seen in one place. The contract is docs/JOBS.md.
   Pages: #/jobs, #/jobs/<id>. Shared with other pages: Co.jobCard, Co.jobs. */
(() => {
  const { api } = Co;
  Co.page("jobs", { title: "Jobs", icon: "trail", async render(el) {
    const got = await api("/jobs");
    Co.add(el, [Co.head("Jobs", ""), !got.jobs.length && Co.empty("No jobs yet", "Say what needs doing. You see the plan before anything starts.")]);
  } });
})();

"use strict";
/* Only for tests.crew_company_fake: two made-up drafts, so the first piece on Today can be looked at. */
addEventListener("DOMContentLoaded", () => {
  const said = (globalThis.readyAnswers = []), on = (id) => ({ good: () => said.push([id, "good"]), change: (t) => said.push([id, "change", t]), not: () => said.push([id, "not"]), open: () => said.push([id, "open"]) });
  const cards = [
    { id: "r1", title: "Friday business review, December", why: "You make this deck every Friday morning. This week's figures are in it.", basis: "invoices.xlsx, as of 20 December", learned: "Titles are short, as you asked last week.", picture: { kind: "slide", title: "November sales were the best this year", points: [["Jul", 80.2], ["Aug", 88.8], ["Sep", 93.5], ["Oct", 99.4], ["Nov", 108.7]].map(([label, value]) => ({ label, value })), note: "Sales in RM thousand, July to November. From invoices.xlsx" }, ...on("r1") },
    { id: "r2", title: "Who to chase this week", why: "Two invoices passed 30 days late since Monday.", basis: "invoices.xlsx, as of 20 December", picture: { kind: "rows", title: "Late invoices", columns: ["Customer", "Owed", "Days late"], rows: [["Northgate Cold Storage", "RM 8,400", "41"], ["Little Oak Preschool", "RM 4,505", "33"]], note: "2 of 14 open invoices" }, ...on("r2") }];
  if (!new URLSearchParams(location.search).has("noready")) Look.ready(cards);
});

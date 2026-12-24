// What the browser version of the origin file (core.js) answers, for tests/test_crew_origin.py to compare with origin.py.
//   node scripts/origin_fixture.mjs <folder with core.js and example.js> tests/fixtures/origin_core.json
// Every name, price and invoice in example.js is invented. The cases are the example itself, the cases of its own tests, and
// 200 examples with a few cells changed by a fixed row of random numbers, so the file comes out the same each time.
import { createRequire } from "node:module";
import { writeFileSync } from "node:fs";
import { resolve } from "node:path";

const [, , folder, out] = process.argv;
if (!folder || !out) { console.error("folder with core.js and example.js, then the file to write"); process.exit(2); }
const load = createRequire(import.meta.url);
load(resolve(folder, "core.js")); load(resolve(folder, "example.js"));
const O = globalThis.Origin, TABLES = globalThis.OriginExample, DAY = "2026-12-25";

const ADD = "add";   // [sheet, "add", row] puts a row at the end; [sheet, row, column, value] changes a cell; [sheet, "empty"] keeps the header alone
function changed(edits) {
  const t = structuredClone(TABLES);
  for (const [sheet, a, b, c] of edits) { if (a === ADD) t[sheet].push(b); else if (a === "empty") t[sheet].length = 1; else if (a === "gone") delete t[sheet]; else t[sheet][a][b] = c; }
  return t;
}
const plain = (x) => typeof x === "number" && !Number.isFinite(x) ? null : x;
function answer(edits, today) {
  const l = O.load(changed(edits)); if (l.errors.length) return { errors: l.errors.map((e) => [e.code, e.sheet, e.row ?? null]) };
  return { products: O.evaluate(l.data, today).map((r) => ({ code: r.code, state: r.state, mat: plain(r.mat), built: plain(r.built), values: r.lines.map((x) => plain(x.value)), rvc: r.test ? r.test.rvc : null, vnm: r.test ? r.test.vnm : null, ctc: r.test ? r.test.ctc : null, same: r.test ? r.test.samePct : null, could: r.test ? plain(r.test.could) : null, pass: r.test ? r.test.pass : null, todo: r.todo.map((x) => [x.code, x.part ?? x.field ?? ""]), changes: r.changes.map((x) => [x.kind, x.part]) })) };
}

const row = (sheet, col, value) => TABLES[sheet].findIndex((r) => r[col] === value), inv = (part) => row("Invoices", 3, part);
const one = (v) => [["Products", "empty"], ["Products", ADD, ["A", "a", "8414.51", "Thailand", 0, 0, 0, 100 - v, 100, "2026-01-01", "", ""]], ["BOM", "empty"], ["BOM", ADD, ["A", "P", "p", "8414.90", 1, "pc"]], ["Invoices", "empty"], ["Invoices", ADD, ["I", "2026-01-01", "S", "P", "", "CN", v, "RM", "", ""]], ["Approved", "empty"]];
const cases = [
  ["the example", [], DAY], ["before the jar moved", [], "2026-12-01"], ["after the approval ended", [], "2028-03-01"], ["no paper", [["Invoices", inv("GRL-16"), 9, ""]], DAY],
  ["exactly 40", one(60), DAY], ["just under 40", one(60.01), DAY], ["no country", [["Invoices", inv("MOT-16"), 5, ""]], DAY], ["no price", [["Invoices", inv("MOT-16"), 6, ""]], DAY], ["no rate", [["Invoices", inv("MOT-16"), 8, ""]], DAY],
  ["an invoice of tomorrow", [["Invoices", ADD, ["F", "2027-01-05", "S", "MOT-16", "", "CN", 99, "CNY", 0.6, ""]]], DAY], ["and later", [["Invoices", ADD, ["F", "2027-01-05", "S", "MOT-16", "", "CN", 99, "CNY", 0.6, ""]]], "2027-01-06"],
  ["does not add up", [["Products", 1, 8, 63]], DAY], ["outside ASEAN", [["Products", 1, 3, "China"]], DAY], ["textile", [["Products", 1, 2, "6109.10"], ["BOM", 2, 3, "6109.90"]], DAY],
  ["no BOM sheet", [["BOM", "gone"]], DAY], ["other heading", [["BOM", 0, 3, "Tariff"]], DAY], ["no date", [["Invoices", 1, 1, "soon"]], DAY], ["product twice", [["Products", ADD, TABLES.Products[1]]], DAY], ["part of nothing", [["BOM", ADD, ["X", "a", "b", "1234.56", 1, "pc"]]], DAY],
  ["day first", [["Invoices", 1, 1, "18/11/2026"]], DAY], ["numbers as words", [["Products", 1, 8, "62.00"], ["Invoices", 1, 6, "28"], ["Products", 2, 8, "1,059.50"]], DAY],
];
let seed = 20261225; const random = () => { seed = (Math.imul(seed, 1103515245) + 12345) & 0x7fffffff; return seed / 0x7fffffff; }, pick = (a) => a[Math.floor(random() * a.length)];
const VALUES = { Products: { 2: ["8414.51", "8509", "", "6203.42", "8516.60"], 3: ["Thailand", "vietnam", "Malaysia", "Japan", ""], 4: [0, 1.005, 7.77, "", "2.10"], 7: [0, 3.335, 12], 8: [62, 41.115, 0, "", 80], 9: ["", "2026-01-31", "1/2/2026"], 10: ["", "2026-02-16"], 11: ["", "2026-12-24", "2028-01-01"] },
  BOM: { 3: ["8414.90", "85", "", "8516.80", "9405.10"], 4: [0, 1, 0.333, 2.5, "", -1] }, Invoices: { 1: ["2026-12-25", "2026-12-26", "24.12.2026", "2025-01-01"], 2: ["Another supplier (invented)"], 5: ["CN", "MY", "SG", "", "JP"], 6: [0, 1.005, 19.995, "", 7.125, "1,200"], 7: ["RM", "CNY", "MYR", "USD", ""], 8: ["", 0.6, 4.415, "0.61"], 9: ["", "Form D", "Supplier declaration"] }, Approved: { 2: ["Another supplier (invented)"], 3: ["CN", "MY"], 4: [1, 2.5] } };
for (let n = 1; n <= 200; n++) {
  const edits = []; for (let k = 0; k < 1 + Math.floor(random() * 4); k++) { const sheet = pick(Object.keys(VALUES)), col = pick(Object.keys(VALUES[sheet])); edits.push([sheet, 1 + Math.floor(random() * (TABLES[sheet].length - 1)), Number(col), pick(VALUES[sheet][col])]); }
  cases.push([`changed ${n}`, edits, pick([DAY, "2026-12-01", "2027-07-01"])]);
}
const kept = { about: "Invented factory. Made by scripts/origin_fixture.mjs from core.js and example.js. Do not edit.", tables: TABLES, cases: cases.map(([name, edits, today]) => ({ name, today, edits, answer: answer(edits, today) })) };
writeFileSync(out, JSON.stringify(kept).replace(/\{"name"/g, '\n{"name"') + "\n"); console.log(`${kept.cases.length} cases`);

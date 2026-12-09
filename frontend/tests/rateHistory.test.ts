/**
 * Rate History (Phase 3, item 2): src/features/metal-rates/rateHistoryRules.ts.
 * Run with: npm test
 */
import { test } from "node:test";
import { strFromU8, unzipSync } from "fflate";
import assert from "node:assert/strict";
import {
  HISTORY_EXPORT_COLUMNS, defaultPurityId, newestFirst, purityOptions,
} from "../src/features/metal-rates/rateHistoryRules.ts";
import { workbookBytes } from "../src/core/listExport.ts";
import { dateRangeError } from "../src/core/listFilters.ts";

const GROUPS = [
  { name: "Silver", purities: [
    { id: 4, value: "92.5", label: "92.5" },
    { id: 7, value: "99.90", label: "99.9" },
  ] },
  { name: "Silver Articles", purities: [{ id: 9, value: "90", label: "90" }] },
];

test("purity options are the configured purities, labelled with their group", () => {
  assert.deepEqual(purityOptions(GROUPS), [
    { value: 4, label: "Silver 92.5" },
    { value: 7, label: "Silver 99.9" },
    { value: 9, label: "Silver Articles 90" },
  ]);
});

test("the default purity is 99.9 (compared as a number), else the first, else none", () => {
  assert.equal(defaultPurityId(GROUPS), 7);
  assert.equal(defaultPurityId([{ name: "G", purities: [{ id: 3, value: "80", label: "80" }] }]), 3);
  assert.equal(defaultPurityId([]), null);
});

test("history rows are shown newest date first", () => {
  const rows = [
    { rate_date: "2026-12-01", rate_per_gram: "160.00" },
    { rate_date: "2026-12-09", rate_per_gram: "166.00" },
    { rate_date: "2026-11-30", rate_per_gram: "158.50" },
  ];
  assert.deepEqual(newestFirst(rows).map((r) => r.rate_date), ["2026-12-09", "2026-12-01", "2026-11-30"]);
  assert.equal(rows[0].rate_date, "2026-12-01", "the input is not changed");
});

test("the history filters reuse the list date-range check", () => {
  assert.equal(dateRangeError("2026-12-09", "2026-12-01"), "From date must be on or before To date.");
  assert.equal(dateRangeError("2026-12-01", ""), null);
});

test("the Excel download holds Date and Rate per gram as typed cells", () => {
  assert.deepEqual(HISTORY_EXPORT_COLUMNS.map((c) => [c.title, c.kind]), [["Date", "date"], ["Rate per gram", "money"]]);
  const bytes = workbookBytes("Rate History", HISTORY_EXPORT_COLUMNS, [{ rate_date: "2026-12-09", rate_per_gram: "166.00" }]);
  assert.ok(bytes.length > 0 && bytes[0] === 0x50 && bytes[1] === 0x4b, "a zip (xlsx) file");
});

test("the Rate History download is a real workbook of the rows shown, newest first", () => {
  const cols = HISTORY_EXPORT_COLUMNS;
  const order = newestFirst;
  const rows = order([
    { rate_date: "2026-12-07", rate_per_gram: "251.75" },
    { rate_date: "2026-12-09", rate_per_gram: "253.00" },
  ]);
  const files = unzipSync(workbookBytes("Rate History 99.9", cols, rows));
  const sheet = strFromU8(files["xl/worksheets/sheet1.xml"]);
  assert.match(strFromU8(files["xl/workbook.xml"]), /<sheet name="Rate History 99.9"/);
  assert.match(sheet, /Date/);
  assert.match(sheet, /Rate per gram/);
  assert.match(sheet, /<autoFilter ref="A1:B3"\/>/);
  // Typed cells: money as a number, newest date first (Excel serials 46365 = 2026-12-09).
  assert.ok(sheet.indexOf("253") < sheet.indexOf("251.75"), "newest first");
  assert.match(sheet, /<v>253<\/v>|<v>253\.00?<\/v>/);
});

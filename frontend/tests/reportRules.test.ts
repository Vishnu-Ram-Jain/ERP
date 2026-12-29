/** Report periods (owner 2026-12-18): presets and the backend's period check, mirrored. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { PRESETS, barPct, excelHeading, periodError, presetOf, reportTitle, seriesMax } from "../src/features/reports/reportRules.ts";

test("presets", () => {
  assert.deepEqual(PRESETS.thisMonth("2026-12-18"), { date_from: "2026-12-01", date_to: "2026-12-18" });
  assert.deepEqual(PRESETS.lastMonth("2026-12-18"), { date_from: "2026-11-01", date_to: "2026-11-30" });
  assert.deepEqual(PRESETS.lastMonth("2027-01-05"), { date_from: "2026-12-01", date_to: "2026-12-31" });
  assert.deepEqual(PRESETS.lastMonth("2028-03-10"), { date_from: "2028-02-01", date_to: "2028-02-29" });
  assert.deepEqual(PRESETS.thisFy("2026-12-18"), { date_from: "2026-04-01", date_to: "2026-12-18" });
  assert.deepEqual(PRESETS.thisFy("2027-03-31"), { date_from: "2026-04-01", date_to: "2027-03-31" });
  assert.deepEqual(PRESETS.thisFy("2027-04-01"), { date_from: "2027-04-01", date_to: "2027-04-01" });
});

test("period check mirrors the server", () => {
  const T = "2026-12-18";
  assert.equal(periodError({ date_from: "2026-12-01", date_to: T }, T), null);
  assert.equal(periodError({ date_from: "2026-12-19", date_to: "2026-12-18" }, T), "From date must be on or before To date.");
  assert.equal(periodError({ date_from: "2026-12-01", date_to: "2026-12-19" }, T), "To date cannot be after today.");
  assert.equal(periodError({ date_from: "2025-12-18", date_to: T }, T), null);                 // 366 days
  assert.equal(periodError({ date_from: "2025-12-17", date_to: T }, T), "Choose a period of at most 366 days.");
});

test("yesterday, this week and custom", () => {
  assert.deepEqual(PRESETS.yesterday("2026-12-01"), { date_from: "2026-11-30", date_to: "2026-11-30" });
  // 2026-12-19 is a Saturday: the week starts on Monday 2026-12-14 (the dashboard's week).
  assert.deepEqual(PRESETS.thisWeek("2026-12-19"), { date_from: "2026-12-14", date_to: "2026-12-19" });
  assert.deepEqual(PRESETS.thisWeek("2026-12-14"), { date_from: "2026-12-14", date_to: "2026-12-14" });
  assert.equal(presetOf({ date_from: "2026-12-01", date_to: "2026-12-19" }, "2026-12-19"), "thisMonth");
  assert.equal(presetOf({ date_from: "2026-12-02", date_to: "2026-12-19" }, "2026-12-19"), "custom");
});

test("chart bars", () => {
  assert.equal(seriesMax(["100.00", "-250.50", "0"]), 250.5);
  assert.equal(barPct("-250.50", 250.5), 100);
  assert.equal(barPct("100", 250.5), 39.9);
  assert.equal(barPct("5", 0), 0);                                    // no division by zero
  assert.equal(barPct("abc", 10), 0);
  assert.equal(seriesMax([]), 0);
});

test("the title and the Excel file say whose figures they are, only when there are several branches", () => {
  assert.equal(reportTitle("Day Book", ""), "Day Book");
  assert.equal(reportTitle("Day Book", undefined), "Day Book");
  assert.equal(reportTitle("Day Book", "All branches"), "Day Book · All branches");
  assert.equal(excelHeading("Day Book", "Period 01-12-2026 to 28-12-2026", ""), undefined);
  assert.deepEqual(excelHeading("Day Book", "Period 01-12-2026 to 28-12-2026", "Second"), ["Day Book · Second, Period 01-12-2026 to 28-12-2026"]);
  assert.deepEqual(excelHeading("Stock Report", "", "Second", ["As of today"]), ["Stock Report · Second", "As of today"]);
});

/** Report periods (owner 2026-12-18): presets and the backend's period check, mirrored. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { PRESETS, periodError } from "../src/features/reports/reportRules.ts";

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

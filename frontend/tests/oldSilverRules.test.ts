/** Old Silver Process rules (ERP-DEV-087): the frontend mirror of the backend melting figures. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { meltingCalc, pendingWeight, signedGrams, tagWeightError } from "../src/features/oldSilver/oldSilverRules.ts";

test("melting % gives pure on the Gross basis, half up", () => {
  assert.deepEqual(meltingCalc("15", { pct: "77.5" }), { ok: true, pure: "11.625", pct: "77.500", loss: "3.375" });
  // 10.001 x 33.333 % = 3.33363... -> 3.334
  assert.equal(meltingCalc("10.001", { pct: "33.333" }).pure, "3.334");
});

test("an entered recovered pure is authoritative and recalculates the %", () => {
  assert.deepEqual(meltingCalc("12", { pure: "9.25", pct: "10" }), { ok: true, pure: "9.250", pct: "77.083", loss: "2.750" });
  assert.equal(meltingCalc("12", { pure: "12" }).pct, "100.000");
});

test("refusals", () => {
  assert.match(meltingCalc("12", { pure: "12.001" }).error ?? "", /cannot be more than the Gross Wt/);
  assert.match(meltingCalc("12", {}).error ?? "", /Enter the recovered/);
  assert.match(meltingCalc("12", { pct: "100.001" }).error ?? "", /at most 100/);
  assert.equal(meltingCalc("12", { pure: "0" }).ok, false);
});

test("receipt line pending weight and tag check", () => {
  assert.equal(pendingWeight("10", "3.333", false), "6.667");
  assert.equal(pendingWeight("10", "7", true), "0.000");
  assert.equal(tagWeightError("6.667", ["6.667"]), null);
  assert.match(tagWeightError("6.667", ["6.668"]) ?? "", /Only 6.667 g/);
  assert.match(tagWeightError("6.667", ["0"]) ?? "", /greater than 0/);
  assert.equal(signedGrams("11.625"), "+11.625");
  assert.equal(signedGrams("-2"), "-2.000");
});

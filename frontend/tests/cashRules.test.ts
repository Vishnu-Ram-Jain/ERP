import { test } from "node:test";
import assert from "node:assert/strict";
import { flattenNav, visibleNav } from "../src/components/navigation/navConfig.tsx";
import { cashActions, countDifference, differenceText, ENTRY_LABEL, type CashStatus } from "../src/features/cashbook/cashRules.ts";

const all = () => true;
const t = (status: CashStatus, difference = "0.00") => ({ status, from_branch_id: 1, to_branch_id: 2, difference });
const may = (x: ReturnType<typeof t>, here: number, can: (c: string) => boolean = all) =>
  Object.entries(cashActions(x, here, can)).filter(([, v]) => v).map(([k]) => k);

test("each branch does its own steps", () => {
  assert.deepEqual(may(t("in_transit"), 1), ["call_back", "difference"]);
  assert.deepEqual(may(t("in_transit"), 2), ["receive", "difference"]);
  assert.deepEqual(may(t("coming_back"), 1), ["take_back", "difference"]);
  assert.deepEqual(may(t("coming_back"), 2), ["difference"]);
  assert.deepEqual(may(t("completed"), 1), []);
  assert.deepEqual(may(t("completed", "50.00"), 1), ["found"]);
  assert.deepEqual(may(t("in_transit"), 3), []);
});

test("nobody sees a button without its permission", () => {
  for (const s of ["in_transit", "coming_back", "completed"] as const) {
    for (const here of [1, 2]) assert.deepEqual(may(t(s, "5.00"), here, () => false), []);
  }
  assert.deepEqual(may(t("in_transit"), 2, (c) => c === "cash_transfer:receive"), ["receive"]);
});

test("the difference of a count", () => {
  assert.equal(countDifference(16450, "16500.00"), -50);
  assert.equal(countDifference(0.3, "0.10"), 0.2);
  assert.equal(countDifference(0, "0.00"), 0);
  assert.equal(countDifference(null, "5.00"), null);
  assert.equal(countDifference(5, null), null);
  const rs = (v: number) => `₹${v.toFixed(2)}`;
  assert.deepEqual(["-50.00", 20, "0.00"].map((v) => differenceText(v, rs)), ["₹50.00 short", "₹20.00 more", "No difference"]);
});

test("every kind of entry has a name", () => {
  for (const k of ["opening", "bank_deposit", "bank_withdrawal", "owner_in", "owner_out", "count_difference"]) assert.ok(ENTRY_LABEL[k], k);
});

test("the Cash Book needs its permission, Cash Transfer also a second branch", () => {
  const cash = (codes: string[], several: boolean) => flattenNav(visibleNav((...c) => c.some((x) => codes.includes(x)), several)).map((l) => l.path).filter((p) => p.startsWith("/cash"));
  assert.deepEqual(cash(["cash_book:read", "cash_transfer:read"], true), ["/cash-book", "/cash-transfers"]);
  assert.deepEqual(cash(["cash_book:read", "cash_transfer:read"], false), ["/cash-book"]);
  assert.deepEqual(cash(["sale:read"], true), []);
});

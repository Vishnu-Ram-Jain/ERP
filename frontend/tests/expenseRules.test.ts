/** Expense rules (owner 2026-12-18): the frontend mirror of the backend fully-paid check. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { checkExpense, fillFor, nextMode, paise, reasonError } from "../src/features/expenses/expenseRules.ts";

const T = "2026-12-18";

test("money is read to the paisa, half up", () => {
  assert.equal(paise("1000"), 100000);
  assert.equal(paise("0.045"), 5);
  assert.equal(paise(""), null);
  assert.equal(paise("abc"), null);
});

test("a split payment must equal the amount exactly", () => {
  const ok = checkExpense("1000", [{ mode: "Cash", amount: "250.50" }, { mode: "UPI", amount: "749.50" }], T, T);
  assert.deepEqual(ok, { ok: true, paid: "1000.00", remaining: "0.00", errors: {} });
  const short = checkExpense("1000", [{ mode: "Cash", amount: "600" }, { mode: "UPI", amount: "399.99" }], T, T);
  assert.equal(short.ok, false);
  assert.equal(short.remaining, "0.01");
  assert.match(short.errors.payments!, /add up to 999.99 but the amount is 1000.00/);
  const over = checkExpense("10", [{ mode: "Cash", amount: "11" }], T, T);
  assert.equal(over.remaining, "-1.00");
});

test("refusals mirror the server", () => {
  assert.equal(checkExpense("0", [{ mode: "Cash", amount: "0" }], T, T).errors.amount, "The amount must be greater than 0.");
  assert.equal(checkExpense("-1", [{ mode: "Cash", amount: "1" }], T, T).errors.amount, "The amount must be greater than 0.");
  assert.equal(checkExpense("10", [], T, T).errors.payments, "Enter how the expense was paid.");
  assert.equal(checkExpense("10", [{ mode: "Cash", amount: "5" }, { mode: "Cash", amount: "5" }], T, T).errors.payments,
    "Enter each payment mode once.");
  assert.equal(checkExpense("10", [{ mode: "Gold", amount: "10" }], T, T).errors.payments, "Choose a payment mode for each payment.");
  assert.equal(checkExpense("10", [{ mode: "Cash", amount: "10" }, { mode: "UPI", amount: "0" }], T, T).errors.payments,
    "Each payment must be greater than 0.");
  assert.equal(checkExpense("10", [{ mode: "Cash", amount: "10" }], "2026-12-19", T).errors.expense_date,
    "The expense date cannot be in the future.");
});

test("fill, next mode and reason helpers", () => {
  const rows = [{ mode: "Cash", amount: "300" }, { mode: "UPI", amount: "" }];
  assert.equal(fillFor("1000", rows, 1), "700.00");
  assert.equal(fillFor("100", [{ mode: "Cash", amount: "300" }, { mode: "UPI", amount: "" }], 1), "0.00");
  assert.equal(nextMode(rows), "Debit Card");
  assert.equal(reasonError(" abc "), "Enter the reason (at least 5 characters).");
  assert.equal(reasonError("Bill corrected"), null);
});

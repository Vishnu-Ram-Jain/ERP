/** Dealer Current Balance display (ERP-DEV-011). Run with: npm test */
import { test } from "node:test";
import assert from "node:assert/strict";
import { balanceColor, balanceText } from "../src/features/dealers/balance.ts";
import { differentTransactionDate, documentLink, drCr, isInfoRow, isReversal, revisionText } from "../src/features/dealers/ledgerHistory.ts";

test("value balances show Cr / Dr with Indian grouping; zero has neither", () => {
  assert.equal(balanceText("105000.5", "value"), "₹1,05,000.50 Cr");
  assert.equal(balanceText("-1200.4", "value"), "₹1,200.40 Dr");
  assert.equal(balanceText("0.00", "value"), "₹0.00");
  assert.equal(balanceText("-0.001", "value"), "₹0.00");          // rounds to zero: no Dr
  assert.equal(balanceText(null, "value"), "₹0.00");
});

test("metal balances keep 3 decimals in grams", () => {
  assert.equal(balanceText("9.25", "metal"), "9.250 gm Cr");
  assert.equal(balanceText("-100.5", "metal"), "100.500 gm Dr");
  assert.equal(balanceText("0", "metal"), "0.000 gm");
});

test("balance colour follows the sign", () => {
  assert.equal(balanceColor("1"), "#b45309");
  assert.equal(balanceColor("-1"), "#047857");
  assert.equal(balanceColor("0"), undefined);
});

// ------------------------------------------------------------------ Transactions tab (ledger history)

test("ledger movements split into Dr and Cr columns with their precision", () => {
  assert.deepEqual(drCr("-1200", 2), { dr: "1,200.00", cr: "" });
  assert.deepEqual(drCr("940.5", 2), { dr: "", cr: "940.50" });
  assert.deepEqual(drCr("-10.175", 3), { dr: "10.175", cr: "" });
  assert.deepEqual(drCr("0.000", 3), { dr: "", cr: "" });
});

test("document links follow module permissions; the transaction date shows only when it differs", () => {
  const only = (perm: string) => (p: string) => p === perm;
  assert.equal(documentLink("purchase_return", 7, only("purchase_return:read")), "/purchase-returns/7");
  assert.equal(documentLink("purchase_return", 7, only("purchase:read")), null);
  assert.equal(documentLink("purchase", 3, only("purchase:read")), "/dealers-purchase/3/edit");
  assert.equal(documentLink("dealer_txn", 4, only("dealer_transaction:read")), "/dealers-transaction/4");
  assert.equal(documentLink("sale", 5, only("sale:read")), "/sales/5");
  assert.equal(documentLink("journal", 5, () => true), null);
  assert.equal(differentTransactionDate("2026-12-17", "2026-12-15"), "2026-12-15");
  assert.equal(differentTransactionDate("2026-12-17", "2026-12-17"), null);
  assert.equal(differentTransactionDate("2026-12-17", null), null);
  assert.equal(isReversal({ reverses_id: 12 }), true);
  assert.equal(isReversal({ reverses_id: null }), false);
});

test("revision: a purchase's amendment number, or a later version of a transaction or return", () => {
  assert.equal(revisionText("purchase", 2), "Amendment 2");
  assert.equal(revisionText("purchase", null), null);
  assert.equal(revisionText("purchase_return", 1), null);
  assert.equal(revisionText("purchase_return", 2), "Version 2");
  assert.equal(revisionText("dealer_txn", 3), "Version 3");
});

test("purchases with no ledger posting are information rows (owner 2026-12-17)", () => {
  assert.equal(isInfoRow({ kind: "info" }), true);
  assert.equal(isInfoRow({ kind: "ledger" }), false);
  // An information row has no movement, so it shows no Dr / Cr.
  assert.deepEqual(drCr("0.00", 2), { dr: "", cr: "" });
});

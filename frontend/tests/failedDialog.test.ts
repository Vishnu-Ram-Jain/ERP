/**
 * The owner-approved "Failed" dialog (src/components/failedDialogState.ts): which API
 * refusals open it, with which message, and how pages reach the single dialog host.
 * Run with:  npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  FAILED_DIALOG_CODES, failedDialogMessage, setFailedListener, showFailed,
} from "../src/components/failedDialogState.ts";

const apiError = (status: number, data: unknown) => ({ response: { status, data } });

test("a duplicate dealer invoice (PUR-029) shows the server message with the invoice number", () => {
  const msg = "1234568 - Invoice Already Generated. Try Another";
  assert.equal(failedDialogMessage(apiError(409, {
    code: "duplicate_invoice", message: msg, details: { invoice_no: "1234568", dealer_id: 3 },
  })), msg);
});

test("an overweight tagging refusal (GM-012) shows the attempted and available weights", () => {
  const msg = "Cannot tag 5.000 g. Only 4.500 g is available for tagging against this purchase.";
  assert.equal(failedDialogMessage(apiError(409, {
    code: "tag_weight_exceeded", message: msg, details: { attempted_g: "5.000", available_g: "4.500" },
  })), msg);
});

test("every other error keeps its usual handling", () => {
  for (const e of [
    apiError(409, { code: "conflict", message: "Only 2 piece(s) pending", details: {} }),
    apiError(422, { code: "validation_error", message: "Dealer is required", details: {} }),
    apiError(503, { code: "database_busy", message: "busy", details: {} }),
    apiError(409, { detail: "duplicate_invoice" }),
    apiError(409, { code: "duplicate_invoice", message: "" }),
    apiError(409, "<html>Conflict</html>"),
    new Error("Network Error"),
    null,
    undefined,
  ]) assert.equal(failedDialogMessage(e), null);
  assert.deepEqual([...FAILED_DIALOG_CODES].sort(), ["duplicate_invoice", "tag_weight_exceeded"]);
});

test("showFailed reaches the mounted host; without a host the caller falls back", () => {
  assert.equal(showFailed("no host yet"), false);
  const seen: string[] = [];
  const off = setFailedListener((m) => seen.push(m));
  assert.equal(showFailed("INV-1 - Invoice Already Generated. Try Another"), true);
  assert.deepEqual(seen, ["INV-1 - Invoice Already Generated. Try Another"]);
  off();
  assert.equal(showFailed("after unmount"), false);
});

test("unregistering an old host never removes a newer one", () => {
  const a: string[] = [];
  const b: string[] = [];
  const offA = setFailedListener((m) => a.push(m));
  const offB = setFailedListener((m) => b.push(m));
  offA();
  assert.equal(showFailed("x"), true);
  assert.deepEqual([a, b], [[], ["x"]]);
  offB();
});

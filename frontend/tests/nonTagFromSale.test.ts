import { test } from "node:test";
import assert from "node:assert/strict";
import { nonTagState } from "../src/features/sales/saleRules.ts";

// Owner 2026-12-24 (Batch 2): Add Sale's Non-Tag Entry button follows Settings → Sales Configuration and the user's
// permission to add stock; the server refuses both cases again.
test("the Non-Tag Entry button is enabled only when allowed and the user may add stock", () => {
  assert.equal(nonTagState(false, true).enabled, false);
  assert.match(nonTagState(false, true).reason, /Sales Configuration/);
  assert.equal(nonTagState(false, false).enabled, false);
  assert.equal(nonTagState(true, false).enabled, false);
  assert.match(nonTagState(true, false).reason, /inventory:create/);
  assert.equal(nonTagState(true, true).enabled, true);
});

/**
 * Post-login return destinations (src/core/safeNavigation.ts, ERP-DEV-016, CVE-2026-53669).
 * Run with:  npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { MAX_PATH_LENGTH, routablePath, safeInternalPath } from "../src/core/safeNavigation.ts";

test("pages of the app are kept, including deep links with ids and queries", () => {
  for (const p of ["/", "/sales", "/sales/86", "/sales/86/print", "/dealers-transaction/35/edit",
    "/products/products/inventory/12/view", "/sales/86?edit=1", "/customers/4#ledger", "/sales/%5Cnot-a-backslash"]) {
    assert.equal(safeInternalPath(p), p);
  }
});

test("backslash, control-character and protocol-relative paths never leave the app", () => {
  for (const p of ["/\\evil.com", "\\\\evil.com", "/\\/evil.com", "//evil.com", "///evil.com", "/\t/evil.com",
    "/\n/evil.com", "/\r\n/evil.com", "/sales\\..\\evil", "/\u0000"]) {
    assert.equal(safeInternalPath(p), "/", JSON.stringify(p));
  }
});

test("absolute, scripted, relative and malformed destinations give the fallback", () => {
  for (const p of ["https://evil.com", "http:/evil.com", "javascript:alert(1)", "data:text/html,x", "evil.com",
    "sales", "", " /sales", "/" + "a".repeat(2048)]) {
    assert.equal(safeInternalPath(p), "/", JSON.stringify(p));
  }
  for (const v of [undefined, null, 42, { pathname: "/sales" }]) assert.equal(safeInternalPath(v), "/");
  assert.equal(safeInternalPath("//evil.com", "/sales"), "/sales");
});

test("the address-bar path keeps valid pages and loses slash runs and oversized paths", () => {
  for (const p of ["/", "/sales", "/sales/86/print", "/products/products/inventory/12/view", "/sales/"]) {
    assert.equal(routablePath(p), null, p);
  }
  assert.equal(routablePath("//sales"), "/sales");
  assert.equal(routablePath("/sales//86///print"), "/sales/86/print");
  assert.equal(routablePath("/" + "/".repeat(100_000) + "a"), "/");               // over the length cap
  assert.equal(routablePath("/sales" + "/".repeat(500) + "x"), "/sales/x");
  assert.equal(routablePath("/" + "a".repeat(MAX_PATH_LENGTH - 1)), null);
});

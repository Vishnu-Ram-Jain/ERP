/**
 * The shared Back button (owner 2026-12-22, item 2): back to the ERP screen the user came
 * from, skipping the forms of the flow just finished; the module's list when opened directly.
 * Run with:  npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { backSteps, isTransient, recordNav, type NavEntry } from "../src/core/navHistory.ts";

const walk = (steps: [string, string, "PUSH" | "REPLACE" | "POP"][]) =>
  steps.reduce<NavEntry[]>((s, [key, path, action]) => recordNav(s, { key, path }, action), []);

test("opened directly (no earlier ERP screen): the module's list is used", () => {
  assert.equal(backSteps(walk([["default", "/sales/12", "POP"]])), null);
});

test("back to the screen the user came from, with its filters in the address", () => {
  const s = walk([["a", "/customers?x=1", "POP"], ["b", "/customers/4", "PUSH"], ["c", "/sales/12", "PUSH"]]);
  assert.equal(backSteps(s), -1);
});

test("the edit form of a finished flow is skipped", () => {
  const s = walk([["a", "/sales", "POP"], ["b", "/sales/12", "PUSH"], ["c", "/sales/12/edit", "PUSH"], ["d", "/sales/12", "PUSH"]]);
  assert.equal(backSteps(s), -3);
});

test("browser back moves the history back; a replace swaps the last entry", () => {
  let s = walk([["a", "/dealers", "POP"], ["b", "/dealers/2", "PUSH"], ["c", "/dealers/2/edit", "PUSH"]]);
  s = recordNav(s, { key: "b", path: "/dealers/2" }, "POP");
  assert.deepEqual(s.map((e) => e.key), ["a", "b"]);
  s = recordNav(s, { key: "z", path: "/dealers/3" }, "REPLACE");
  assert.deepEqual(s.map((e) => e.path), ["/dealers", "/dealers/3"]);
});

test("forms and print pages are never a Back target", () => {
  for (const p of ["/sales/1/edit", "/products/orders/new", "/dealers-transaction/3/print", "/sales/4/receipt/2"]) assert.ok(isTransient(p), p);
  for (const p of ["/sales/1", "/products/products/inventory?page=2", "/customers"]) assert.ok(!isTransient(p), p);
});

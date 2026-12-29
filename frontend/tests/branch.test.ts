import assert from "node:assert/strict";
import { test } from "node:test";
import {
  branchHeaders, branchRefused, canShowTogether, chooseBranch, forgetBranch, isEntryPage, pageAfterChange, requestBranch,
  showTogether, startBranch, type Branch,
} from "../src/core/branch.ts";

const branch = (id: number, is_default = false): Branch =>
  ({ id, code: `0${id}`, name: `B${id}`, is_active: true, status: "open", is_default });

test("nothing is sent until a branch is chosen", () => {
  forgetBranch();
  assert.deepEqual(branchHeaders(), {});
  chooseBranch(2);
  assert.deepEqual(branchHeaders(), { "X-Branch": "2" });
});

test("all branches together goes back to the chosen branch", () => {
  chooseBranch(2);
  showTogether(true);
  assert.equal(requestBranch(), "all");
  showTogether(false);
  assert.equal(requestBranch(), "2");
});

test("a refused branch is dropped once, so the page never loops", () => {
  chooseBranch(3);
  assert.equal(branchRefused(403, { branch: "not_allowed" }), true);
  assert.equal(branchRefused(403, {}), false);
  assert.equal(branchRefused(404, { branch: "not_allowed" }), false);
  forgetBranch();
  assert.equal(branchRefused(403, { branch: "not_allowed" }), false);
});

test("the chosen branch, else the person's own, else the first", () => {
  assert.equal(startBranch([branch(1), branch(2, true)], 1)?.id, 1);
  assert.equal(startBranch([branch(1), branch(2, true)], 9)?.id, 2);
  assert.equal(startBranch([branch(1), branch(2)], null)?.id, 1);
  assert.equal(startBranch([], 1), undefined);
});

test("only the dashboard and the reports show all branches", () => {
  assert.ok(canShowTogether("/") && canShowTogether("/reports/day-book"));
  assert.ok(!canShowTogether("/sales") && !canShowTogether("/gst"));
});

test("a page about one record goes back to its list", () => {
  assert.equal(pageAfterChange("/sales/12", "/sales"), "/sales");
  assert.equal(pageAfterChange("/dealers-purchase/4/edit", "/dealers-purchase"), "/dealers-purchase");
  assert.equal(pageAfterChange("/sales/12", undefined), "/");
  assert.equal(pageAfterChange("/reports/day-book", "/reports/day-book"), "/reports/day-book");
});

test("forms ask before the change", () => {
  assert.ok(isEntryPage("/sales/add") && isEntryPage("/employees/new") && isEntryPage("/dealers-purchase/4/edit"));
  assert.ok(!isEntryPage("/sales") && !isEntryPage("/sales/12"));
});

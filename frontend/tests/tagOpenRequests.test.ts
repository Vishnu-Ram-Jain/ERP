/** Print requests whose outcome is not known: what they block, what must be answered, and how secrets are kept out. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { allOf, endsPilot, inTheWay, outcomeBody, type OpenRequest } from "../src/features/tagPrint/openRequests.ts";
import { connectionIsPrivate } from "../src/features/tagPrint/physicalForms.ts";

const open = (over: Partial<OpenRequest> = {}): OpenRequest => ({
  request_id: 1, kind: "labels", requested_at: "2026-12-20T10:00:00Z", user_id: 3, user_name: "Someone", config_version: 9,
  state: "awaiting_outcome", handed_over_at: "2026-12-20T10:00:01Z", pilot: false, mine: false, can_report: true,
  labels: [{ position: 1, product_id: 11, tag_number: "T-11" }, { position: 2, product_id: 12, tag_number: "T-12" }], ...over });

test("an open request blocks its own tags, whoever made it; in a pilot it blocks every tag", () => {
  const other = open();
  assert.deepEqual(inTheWay([other], "labels", [12, 99], false), [other]);
  assert.deepEqual(inTheWay([open({ state: "not_opened" })], "labels", [11], false).length, 1);
  assert.deepEqual(inTheWay([other], "labels", [99], false), []);
  assert.deepEqual(inTheWay([other], "labels", [99], true), []);                                  // not a pilot request
  assert.equal(inTheWay([open({ pilot: true })], "labels", [99], true).length, 1);
  assert.equal(inTheWay([open({ pilot: true })], "labels", [99], false).length, 0);               // that pilot is over
});

test("a TEST ONLY label and a real tag do not block each other", () => {
  const t = open({ kind: "test", labels: [{ position: 1, product_id: null, tag_number: "TEST ONLY" }] });
  assert.deepEqual(inTheWay([t], "test", [], false), [t]);
  assert.deepEqual(inTheWay([t], "labels", [11], true), []);
  assert.deepEqual(inTheWay([open()], "test", [], false), []);
});

test("every label needs an answer, and a missing or unknown label needs a reason", () => {
  const r = open();
  assert.equal(outcomeBody(r, {}, ""), "2 labels have no answer yet.");
  assert.equal(outcomeBody(r, { 1: "printed" }, ""), "1 label has no answer yet.");
  assert.deepEqual(outcomeBody(r, allOf(r, "printed"), " ignored "), {
    results: [{ position: 1, result: "printed" }, { position: 2, result: "printed" }], reason: null });
  for (const lost of ["not_printed", "unknown"] as const) {
    assert.match(String(outcomeBody(r, { 1: "printed", 2: lost }, "short")), /Say what happened/);
    assert.deepEqual(outcomeBody(r, { 1: "printed", 2: lost }, " The paper ran out "), {
      results: [{ position: 1, result: "printed" }, { position: 2, result: lost }], reason: "The paper ran out" });
  }
});

test("the page warns before an answer that ends the pilot", () => {
  const pilot = open({ pilot: true });
  assert.equal(endsPilot(pilot, allOf(pilot, "printed")), false);
  assert.equal(endsPilot(pilot, { 1: "printed", 2: "unknown" }), true);
  assert.equal(endsPilot(open(), { 1: "not_printed" }), false);
});

const DIR = new URL("../../src/features/tagPrint/", import.meta.url)      /* from .test-build */;
const source = (f: string) => readFileSync(new URL(f, DIR), "utf8");

test("the print dialog opens in one place only, after the handover was recorded", () => {
  const callers = readdirSync(DIR).filter((f) => /window\.print\(|\bprint\(\)\s*;/.test(source(f)) && /window\.print\(/.test(source(f)));
  assert.deepEqual(callers, ["TagPrintPreviewPage.tsx"]);
  const page = source("TagPrintPreviewPage.tsx").replace(/\/\*[\s\S]*?\*\//g, "");
  assert.equal(page.split("window.print()").length, 2);
  const body = page.slice(page.indexOf("async function openDialog"), page.indexOf("async function resume"));
  const handover = body.indexOf("await recordHandover("), stop = body.indexOf("return;", handover), dialog = body.indexOf("window.print()");
  assert.ok(handover > 0 && stop > handover && dialog > stop);
});

test("the owner passphrase needs a secure page and is never written to the browser's storage", () => {
  assert.equal(connectionIsPrivate({ isSecureContext: true }), true);
  for (const scope of [{ isSecureContext: false }, {}]) assert.equal(connectionIsPrivate(scope), false);
  for (const f of readdirSync(DIR)) {
    const text = source(f);
    assert.doesNotMatch(text, /console\.|sessionStorage|document\.cookie|indexedDB/, f);
    for (const line of text.split("\n")) {
      if (/localStorage|useStoredDraft|setItem/.test(line)) assert.doesNotMatch(line, /pass(phrase)?\b|ownerPassphrase|given/i, `${f}: ${line}`);
    }
  }
});

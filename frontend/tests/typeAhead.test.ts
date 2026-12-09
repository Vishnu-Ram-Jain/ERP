/**
 * Type-ahead suggestions (Phase 3, item 8): src/core/typeAhead.ts.
 * Run with: npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  TYPE_AHEAD_LIMIT, TYPE_AHEAD_MIN_CHARS, suggestionLabel, typeAheadQuery, uniqueSuggestions,
} from "../src/core/typeAhead.ts";

test("suggestions start after 5 characters (spaces around do not count)", () => {
  assert.equal(TYPE_AHEAD_MIN_CHARS, 5);
  assert.equal(typeAheadQuery("Y262"), null);
  assert.equal(typeAheadQuery("  Y262  "), null);
  assert.equal(typeAheadQuery("Y2627"), "Y2627");
  assert.equal(typeAheadQuery(" Y2627map "), "Y2627map");
  assert.equal(typeAheadQuery(""), null);
  assert.equal(typeAheadQuery(undefined), null);
});

test("at most 10 suggestions, one per value, first one wins, order kept", () => {
  assert.equal(TYPE_AHEAD_LIMIT, 10);
  const many = Array.from({ length: 15 }, (_, i) => ({ value: `V${i}`, label: `L${i}` }));
  assert.deepEqual(uniqueSuggestions(many).map((s) => s.value), many.slice(0, 10).map((s) => s.value));
  const dup = [
    { value: "9848012345", label: "9848012345, Ravi" },
    { value: "9848012345 ", label: "9848012345, Ravi (again)" },
    { value: "", label: "blank" },
    { value: "Y2627AMA0001", label: "Y2627AMA0001, Amar" },
  ];
  assert.deepEqual(uniqueSuggestions(dup), [dup[0], dup[3]]);
});

test("labels join the parts that have a value", () => {
  assert.equal(suggestionLabel("Y2627AMA0001", null, "Amar", "09-12-2026", "3 pieces to tag"),
    "Y2627AMA0001, Amar, 09-12-2026, 3 pieces to tag");
  assert.equal(suggestionLabel("9848012345", "  "), "9848012345");
  assert.equal(suggestionLabel(0, undefined), "0");
});

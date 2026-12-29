/** The State of an address (src/core/states.ts).  Run with:  npm test */
import { test } from "node:test";
import assert from "node:assert/strict";
import { codeOfState, isIndia } from "../src/core/states.ts";

test("the State is chosen from the list for an address in India, and typed for another country", () => {
  for (const c of ["India", " india ", "LOCAL", "", null, undefined]) assert.equal(isIndia(c), true, String(c));
  for (const c of ["USA", "United Kingdom"]) assert.equal(isIndia(c), false, c);
});

test("State for GST follows the chosen name; another spelling is never guessed", () => {
  const states = { "36": "Telangana", "37": "Andhra Pradesh" };
  assert.equal(codeOfState(states, "Telangana"), "36");
  for (const s of ["Telengana", "", null, undefined]) assert.equal(codeOfState(states, s), undefined);
});

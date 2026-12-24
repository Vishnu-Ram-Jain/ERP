import { test } from "node:test";
import assert from "node:assert/strict";
import { belowCost, priceEditBody, priceLine, repriceLine } from "../src/features/sales/saleRules.ts";

// Owner 2026-12-24 (Batch 3): the mirror of backend pricing.reprice, with the figures of
// backend/tests/test_sales_price_edit.py. Design piece: net 6 g, purity 92.5, Sale Wastage 0.3 g /pcs, Sale MC 15 /gm,
// Silver Rate 185: metal 1,078.12, MC 90.00, Sale Value 1,168.12.
const piece = (mc_type = "/gm") => ({
  tag_number: "M1", transaction_type: "weight", sale_price: "0", purity: "92.5", net_wt: "6", wastage: "0.3",
  wastage_type: "/pcs", sale_mc: "15", mc_type,
});
const base = (mc_type = "/gm") => priceLine(piece(mc_type), "185");

function price(r: ReturnType<typeof repriceLine>) {
  assert.ok(r.ok, r.ok ? "" : r.error);
  return r.price;
}

test("the design piece is priced as on the server", () => {
  const p = price(base());
  assert.deepEqual([p.metal, p.mc, p.saleValue], [107812, 9000, 116812]);
});

test("a new Sale MC keeps the metal value, for every MC type", () => {
  for (const [type, mc, value] of [["/gm", "20", 12000], ["/pcs", "75.50", 7550], ["%", "10", 10781], ["/gm", "0", 0]] as const) {
    const p = price(repriceLine(base(type), piece(type), { field: "mc", value: mc }));
    assert.deepEqual([p.metal, p.mc, p.saleValue, p.edited], [107812, value, 107812 + value, true], type);
  }
});

test("a new Sale Value works the MC back exactly", () => {
  for (const [type, saleMc] of [["/gm", 2031], ["/pcs", 12188], ["%", 1130]] as const) {
    const p = price(repriceLine(base(type), piece(type), { field: "value", value: "1200" }));
    assert.deepEqual([p.saleValue, p.mc, p.saleMc], [120000, 12188, saleMc], type);
  }
  const atMetal = price(repriceLine(base(), piece(), { field: "value", value: "1078.12" }));
  assert.deepEqual([atMetal.mc, atMetal.saleMc], [0, 0]);
});

test("refused edits, and an empty edit is none", () => {
  const no = (r: ReturnType<typeof repriceLine>, words: RegExp) => { assert.equal(r.ok, false); assert.match(r.ok ? "" : r.error, words); };
  no(repriceLine(base(), piece(), { field: "mc", value: "-1" }), /cannot be negative/);
  no(repriceLine(base(), piece(), { field: "value", value: "1078.11" }), /below its metal value/);
  no(repriceLine(base(), piece(), { field: "value", value: "abc" }), /valid amount/);
  const b = base();
  assert.equal(repriceLine(b, piece(), { field: "mc", value: " " }), b);          // no edit: the piece's own price
  const fixed = { ...piece(), sale_price: "500" };
  no(repriceLine(priceLine(fixed, "185"), fixed, { field: "mc", value: "5" }), /fixed Sale Value/);
  no(repriceLine(priceLine(fixed, "185"), fixed, { field: "value", value: "0" }), /greater than 0/);
  const f = price(repriceLine(priceLine(fixed, "185"), fixed, { field: "value", value: "420" }));
  assert.deepEqual([f.pricing, f.metal, f.mc, f.saleValue], ["fixed", 0, 0, 42000]);
});

test("request fields and the below-cost warning", () => {
  assert.deepEqual(priceEditBody({ field: "mc", value: " 20 " }), { sale_mc: "20" });
  assert.deepEqual(priceEditBody({ field: "value", value: "1200" }), { sale_value: "1200" });
  assert.deepEqual(priceEditBody({ field: "value", value: "" }), {});
  assert.deepEqual(priceEditBody(undefined), {});
  assert.equal(belowCost(30000, "350"), true);
  assert.equal(belowCost(35000, "350"), false);
  assert.equal(belowCost(30000, null), false);      // no cost sent (no sale:view_cost): no warning
});

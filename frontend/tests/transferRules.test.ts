import { test } from "node:test";
import assert from "node:assert/strict";
import {
  actionsFor, arrival, arrivedBody, CALL_BACK, checkedToday, draftTotals, goodsText, lineBody, lineOf, lineProblem, purchaseText, scanned, statusOf, steps,
  TAKE_BACK, type DraftLine, type OnTheWay,
} from "../src/features/transfers/transferRules.ts";

const goods = { kind: "untagged" as const, tag_number: "", purchase_item_id: 7, old_silver_item_id: null, order_id: null, item_name: "Anklet (line 1)",
  purchase_ref: "Y1", note: "", pieces: 6, weight: "60", by_weight: true, needs_value: false };
const line = (kw: Partial<DraftLine> = {}): DraftLine => ({ ...lineOf(goods), ...kw });

test("a new line sends everything that is here", () => {
  const x = line();
  assert.deepEqual([x.send_pieces, x.send_weight, x.key, lineProblem(x)], [6, "60.000", "untagged:7", ""]);
  assert.deepEqual(lineBody(x), { kind: "untagged", purchase_item_id: 7, pieces: 6, weight: "60.000" });
});

test("pieces never stay without weight, nor weight without pieces", () => {
  assert.equal(lineProblem(line({ send_pieces: 4, send_weight: "40" })), "");
  assert.match(lineProblem(line({ send_pieces: 7 })), /Only 6 pieces/);
  assert.match(lineProblem(line({ send_pieces: 4 })), /2 pieces would stay here with no weight/);
  assert.match(lineProblem(line({ send_weight: "50" })), /10\.000 g would stay here with no piece/);
  assert.match(lineProblem(line({ send_weight: "60.001" })), /Only 60\.000 g/);
  assert.match(lineProblem(line({ send_pieces: null })), /Enter the pieces/);
  assert.match(lineProblem(line({ send_pieces: 3, send_weight: "" })), /gross weight/);
});

test("goods without weight need the value of one piece for the challan", () => {
  const x = line({ by_weight: false, needs_value: true, weight: "0", send_weight: "", send_pieces: 3 });
  assert.match(lineProblem(x), /value of one piece/);
  assert.equal(lineProblem({ ...x, value: "400" }), "");
  assert.deepEqual(lineBody({ ...x, value: "400" }), { kind: "untagged", purchase_item_id: 7, pieces: 3, weight: "0", value: "400" });
});

test("a tagged piece is named by its tag only, silver by its grams", () => {
  const p = line({ kind: "piece", tag_number: "10000014", purchase_item_id: null, pieces: 1, weight: "10" });
  assert.deepEqual(lineBody(p), { kind: "piece", tag_number: "10000014" });
  const m = line({ kind: "metal", purchase_item_id: null, pieces: 0, weight: "500", send_weight: "100" });
  assert.deepEqual([lineProblem(m), lineBody(m)], ["", { kind: "metal", weight: "100" }]);
  assert.match(lineProblem({ ...m, send_weight: "500.001" }), /Only 500\.000 g/);
  assert.deepEqual(draftTotals([p, m, line()]), { pieces: 7, weight: "170.000" });
});

const way = (kw: Partial<OnTheWay> = {}): OnTheWay => ({ id: 1, kind: "untagged", tag_number: "", item_name: "Anklet", sent_wt: "40", left_pcs: 4, left_wt: "40",
  difference_allowed: "0.050", ...kw });
const saw = (pieces: number | null, weight: string) => ({ seen: true, pieces, weight });

test("what the scale shows decides what is stock (S1)", () => {
  assert.deepEqual(arrival(way(), saw(4, "40")), {});
  assert.match(arrival(way(), saw(4, "39.960")).note!, /0\.040 g stays on the way/);
  assert.match(arrival(way(), saw(3, "30")).note!, /1 piece stays on the way\. 10\.000 g stays/);
  assert.match(arrival(way(), saw(4, "40.050")).note!, /0\.050 g more than sent.*does not become stock/);
  assert.match(arrival(way(), saw(4, "40.051")).stop!, /call the goods back/);
  assert.match(arrival(way(), saw(5, "40")).stop!, /Only 4 pieces/);
  assert.match(arrival(way(), saw(3, "40")).stop!, /without any weight/);
  assert.match(arrival(way(), saw(null, "40")).stop!, /how many pieces/);
  assert.match(arrival(way(), saw(4, "")).stop!, /scale/);
  assert.deepEqual(arrival(way(), undefined), {});
});

test("the rest of a weight without pieces can still be received", () => {
  assert.deepEqual(arrival(way({ left_pcs: 0, left_wt: "0.100" }), saw(0, "0.100")), {});
});

test("a piece is received once, and only from its own transfer", () => {
  const lines = [way({ id: 5, kind: "piece", tag_number: "10000014", left_pcs: 1 }), way({ id: 6, kind: "piece", tag_number: "10000022", left_pcs: 0, left_wt: "0" })];
  assert.deepEqual(scanned(lines, {}, " 10000014 "), { id: 5 });
  assert.match((scanned(lines, { 5: saw(1, "") }, "10000014") as { error: string }).error, /scanned already/);
  assert.match((scanned(lines, {}, "10000022") as { error: string }).error, /received already/);
  assert.match((scanned(lines, {}, "999") as { error: string }).error, /not on this transfer/);
  assert.deepEqual(arrivedBody([...lines, way()], { 5: saw(null, ""), 1: saw(4, "40") }), [
    { line_id: 5, pieces: 0, weight: null }, { line_id: 1, pieces: 4, weight: "40" }]);
});

test("goods move only at the branch where they are", () => {
  const all = () => true, none = () => false;
  const t = { status: "in_transit" as const, from_branch_id: 1, to_branch_id: 2 };
  const worker = (c: string) => c !== "stock_transfer:settle";
  assert.deepEqual([actionsFor(t, 2, worker).receive, actionsFor(t, 1, worker).receive, actionsFor(t, 1, worker).call_back], [true, false, true]);
  assert.equal(actionsFor(t, 1, worker).take_back, false);                    // call them back first
  assert.equal(actionsFor({ ...t, status: "coming_back" }, 1, worker).take_back, true);
  assert.equal(actionsFor({ ...t, status: "coming_back" }, 2, worker).receive, false);
  assert.equal(actionsFor(t, 1, all).settle && actionsFor(t, 2, all).settle, true);
  assert.equal(actionsFor(t, 3, all).settle, false);
  assert.ok(Object.values(actionsFor(t, 1, none)).every((x) => !x));
  const asked = { ...t, status: "requested" as const };
  assert.deepEqual([actionsFor(asked, 1, all).edit, actionsFor(asked, 1, all).send, actionsFor(asked, 2, all).cancel], [true, false, true]);
  assert.ok(Object.values(actionsFor({ ...t, status: "completed" }, 1, all)).every((x) => !x));
});

test("the lines of one save are one step of the history", () => {
  const e = (event_no: number, kind: string, weight: string) => ({ event_no, kind, reason: "", pieces: 1, weight });
  const out = steps([e(1, "sent", "10.1"), e(1, "sent", "10.2"), e(2, "received", "10.1"), e(2, "surplus", "0.01"), e(3, "received", "10.2")]);
  assert.deepEqual(out.map((s) => [s.first.kind, s.rows.length, s.pieces, s.weight]), [
    ["sent", 2, 2, "20.300"], ["received", 1, 1, "10.100"], ["surplus", 1, 1, "0.010"], ["received", 1, 1, "10.200"]]);
});

test("goods without a weight are said without grams", () => {
  assert.deepEqual([goodsText(1, "10"), goodsText(3, "0"), goodsText(0, "5.5"), goodsText(0, "0")], ["1 piece, 10.000 g", "3 pieces", "5.500 g", "Nothing yet"]);
});

test("a clean comparison of the branches is not repeated on the same day", () => {
  const now = new Date(2026, 11, 28, 9);
  assert.equal(checkedToday(null, now), false);
  assert.equal(checkedToday(new Date(2026, 11, 27, 23).toDateString(), now), false);
  assert.equal(checkedToday(new Date(2026, 11, 28, 1).toDateString(), now), true);
});

test("goods a branch asked for are 'Being prepared' there and a draft at the branch that sends", () => {
  const t = { status: "draft" as const, to_branch_id: 1 };
  assert.equal(statusOf(t, 1).text, "Being prepared");
  assert.equal(statusOf(t, 2).text, "Draft");
  assert.equal(statusOf({ status: "requested", to_branch_id: 1 }, 1).text, "Asked for");
  assert.equal(statusOf({ status: "in_transit", to_branch_id: 1 }, 1).text, "On the way");
  // The branch that asked may cancel the request, never the goods being prepared, and receives only what was sent.
  const all = () => true;
  const at = (status: "requested" | "draft" | "in_transit") => actionsFor({ status, from_branch_id: 2, to_branch_id: 1 }, 1, all);
  assert.deepEqual([at("requested").cancel, at("requested").receive, at("draft").cancel, at("draft").receive, at("in_transit").receive],
    [true, false, false, false, true]);
});

test("the two steps back are numbered", () => assert.deepEqual([CALL_BACK, TAKE_BACK], ["1. Call back", "2. Take back"]));

test("a suggested purchase says its ID, day, dealer and what is still untagged", () => {
  const p = { receipt_no: "A-2627-00012", original_receipt_no: "A-2627-00012", transaction_date: "2026-12-05", dealer_name: "Test Dealer", pieces: 12, weight: "240.000" };
  assert.equal(purchaseText(p), "A-2627-00012 · 05-12-2026 · Test Dealer · 12 pieces, 240.000 g");
  assert.equal(purchaseText({ ...p, original_receipt_no: "OLD-1", transaction_date: null, pieces: 1, weight: "0.000" }),
    "A-2627-00012 (earlier OLD-1) · Test Dealer · 1 piece");
});

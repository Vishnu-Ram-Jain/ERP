/**
 * Purchase amendment notices (src/features/purchases/amendNotices.ts, ERP-DEV-033 3d).
 * Run with:  npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { pieceRateNotices, pieceRateNoticeText } from "../src/features/purchases/amendNotices.ts";

const original = [{ id: 1, line_no: 1, piece_rate: "250.00" }, { id: 2, line_no: 2, piece_rate: "0.00" }];

test("a Piece Rate change on a Piece line with tagged pieces is announced", () => {
  const n = pieceRateNotices([{ id: 1, transaction_type: "piece", tagged_qty: 2, piece_rate: 275 }], original);
  assert.deepEqual(n, [{ lineNo: 1, tagged: 2, from: 250, to: 275 }]);
  assert.match(pieceRateNoticeText(n[0]), /250\.00 → 275\.00.*2 tagged piece/);
});

test("no notice without a change, without tagged pieces, on gm or new lines", () => {
  assert.deepEqual(pieceRateNotices([{ id: 1, transaction_type: "piece", tagged_qty: 2, piece_rate: 250 }], original), []);
  assert.deepEqual(pieceRateNotices([{ id: 1, transaction_type: "piece", tagged_qty: 0, piece_rate: 275 }], original), []);
  assert.deepEqual(pieceRateNotices([{ id: 2, transaction_type: "gm", tagged_qty: 3, piece_rate: 5 }], original), []);
  assert.deepEqual(pieceRateNotices([{ id: null, transaction_type: "piece", tagged_qty: 0, piece_rate: 5 }], original), []);
});

/**
 * Printed reports and lists (owner 2026-12-20): the shared document with the shop header.
 * Run with:  npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { alignOf, exportDoc, formatCell, printedAt, reportHtml, shopHeadHtml } from "../src/core/printDocument.ts";

const SHOP = { name: "Silver House", address: "Manikonda\nHyderabad", gstin: "36ABCDE1234F1Z5" };

test("cells print like the Excel cells: money 2 dp, weights 3 dp, dates dd-mm-yyyy", () => {
  assert.equal(formatCell("money", "18954"), "18,954.00");
  assert.equal(formatCell("money", "123456.5"), "1,23,456.50");
  assert.equal(formatCell("weight", "87.75"), "87.750");
  assert.equal(formatCell("int", 1500), "1,500");
  assert.equal(formatCell("date", "2026-12-17"), "17-12-2026");
  assert.equal(formatCell("text", "PR2627KAL0001"), "PR2627KAL0001");
  assert.equal(formatCell("money", null), "");
  assert.equal(alignOf("money"), "right");
  assert.equal(alignOf("text"), "left");
  assert.equal(printedAt(new Date(2026, 11, 20, 9, 5)), "20-12-2026 09:05");
});

test("the document carries the shop header, title, period and every row, escaped", () => {
  const doc = exportDoc("Expenses", "Period 01-12-2026 to 20-12-2026",
    [{ title: "Expense No", kind: "text", value: (r: { no: string; amt: string }) => r.no },
      { title: "Amount", kind: "money", value: (r: { no: string; amt: string }) => r.amt }],
    [{ no: "EXP-1", amt: "100" }, { no: "<script>", amt: "2.5" }]);
  const html = reportHtml(doc, SHOP, "20-12-2026 09:05");
  for (const part of ["Silver House", "Manikonda\nHyderabad", "GSTIN: <b>36ABCDE1234F1Z5</b>", "<title>Expenses</title>",
    "Period 01-12-2026 to 20-12-2026", "Printed 20-12-2026 09:05", "EXP-1", "100.00", "2 rows", "counter(page)"]) {
    assert.ok(html.includes(part), part);
  }
  assert.ok(!html.includes("<script>") && html.includes("&lt;script&gt;"));
  assert.ok(html.includes('<th style="text-align:right">Amount</th>'));
});

test("without print settings the shop name falls back and the document still prints", () => {
  const html = reportHtml({ title: "Stock", columns: [{ title: "Tag" }], rows: [] }, null, "x");
  assert.ok(html.includes(">Mayuri 360<") && html.includes("No records."));
  assert.ok(!html.includes("GSTIN"));
});

test("the shop header carries the invoice logo and only ever an image data: URL (owner 2026-12-22)", () => {
  const logo = "data:image/png;base64,iVBORw0KGgo=";
  const html = reportHtml({ title: "Stock", columns: [{ title: "Tag" }], rows: [] }, { ...SHOP, logo }, "x");
  assert.ok(html.includes(`<img src="${logo}"`) && html.includes('class="sh-name">Silver House<'));
  const bad = reportHtml({ title: "Stock", columns: [{ title: "Tag" }], rows: [] },
    { ...SHOP, logo: 'javascript:alert(1)" onerror="x' }, "x");
  assert.ok(!bad.includes("<img") && !bad.includes("javascript:"));
  assert.ok(shopHeadHtml(null).includes(">Mayuri 360<"));
});

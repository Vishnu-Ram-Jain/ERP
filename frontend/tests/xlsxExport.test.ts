/**
 * Excel downloads (ERP-DEV-015): the .xlsx writer (src/core/xlsx.ts) and the list export
 * helpers (src/core/listExport.ts). The workbook is unzipped and its XML inspected.
 * Run with: npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { strFromU8, unzipSync } from "fflate";
import {
  FORMULA_START, buildXlsx, cellXml, columnName, excelSerial, safeSheetName, xmlEscape,
} from "../src/core/xlsx.ts";
import {
  ExportError, exportFileName, fetchAllRows, parseIsoDate, toCell, workbookBytes, type ExportColumn,
} from "../src/core/listExport.ts";

const unzip = (bytes: Uint8Array) => {
  const files = unzipSync(bytes);
  return Object.fromEntries(Object.entries(files).map(([k, v]) => [k, strFromU8(v)]));
};

interface Row { id: number; receipt: string; contact: string; amount: string; wt: string; date: string; name: string }
const COLS: ExportColumn<Row>[] = [
  { key: "sno", title: "S.No", kind: "int", value: (_r, i) => i + 1 },
  { key: "receipt", title: "Receipt No", kind: "text", value: (r) => r.receipt },
  { key: "contact", title: "Contact", kind: "text", value: (r) => r.contact },
  { key: "amount", title: "Net Payable", kind: "money", value: (r) => r.amount },
  { key: "wt", title: "Pure Wt", kind: "weight", value: (r) => r.wt },
  { key: "date", title: "Txn Date", kind: "date", value: (r) => r.date },
  { key: "name", title: "Dealer", kind: "text", value: (r) => r.name },
];
const ROWS: Row[] = [
  { id: 1, receipt: "Y2627AMA0001", contact: "0987654321", amount: "15000.43", wt: "9.250", date: "2026-12-09", name: "శ్రీ & Sons <A>" },
  { id: 2, receipt: "0007", contact: "+91 98765", amount: "", wt: "0", date: "", name: "=HYPERLINK(\"x\")" },
];

test("a genuine workbook: parts, sheet name, frozen bold header, widths, AutoFilter", () => {
  const files = unzip(workbookBytes("Purchases", COLS, ROWS));
  assert.deepEqual(Object.keys(files).sort(), [
    "[Content_Types].xml", "_rels/.rels", "xl/_rels/workbook.xml.rels", "xl/styles.xml", "xl/workbook.xml",
    "xl/worksheets/sheet1.xml"]);
  const sheet = files["xl/worksheets/sheet1.xml"];
  assert.match(files["xl/workbook.xml"], /<sheet name="Purchases" sheetId="1" r:id="rId1"\/>/);
  assert.match(files["xl/workbook.xml"], /_xlnm\._FilterDatabase" localSheetId="0" hidden="1">'Purchases'!\$A\$1:\$G\$3</);
  assert.match(sheet, /<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"\/>/);
  assert.match(sheet, /<autoFilter ref="A1:G3"\/>/);
  assert.match(sheet, /<dimension ref="A1:G3"\/>/);
  assert.equal((sheet.match(/<col /g) ?? []).length, 7);
  assert.match(sheet, /<c r="B1" s="1" t="inlineStr"><is><t xml:space="preserve">Receipt No<\/t>/);   // header style 1
  assert.match(files["xl/styles.xml"], /<font><b\/>/);
  // the XML parts are well-formed enough to have one root each
  for (const [name, xml] of Object.entries(files)) assert.ok(xml.startsWith("<?xml"), name);
});

test("cell types: numbers, money, weights, dates; text keeps leading zeros", () => {
  const sheet = unzip(workbookBytes("P", COLS, ROWS))["xl/worksheets/sheet1.xml"];
  assert.match(sheet, /<c r="A2" s="4"><v>1<\/v><\/c>/);                           // S.No integer
  assert.match(sheet, /<c r="B2" s="7" t="inlineStr"><is><t xml:space="preserve">Y2627AMA0001</);
  assert.match(sheet, /<c r="C2" s="7" t="inlineStr"><is><t xml:space="preserve">0987654321</);   // not a number
  assert.match(sheet, /<c r="B3" s="7" t="inlineStr"><is><t xml:space="preserve">0007</);
  assert.match(sheet, /<c r="D2" s="2"><v>15000.43<\/v><\/c>/);                    // money #,##0.00
  assert.match(sheet, /<c r="E2" s="3"><v>9.25<\/v><\/c>/);                        // weight 0.000
  assert.match(sheet, /<c r="E3" s="3"><v>0<\/v><\/c>/);                           // zero is a value
  assert.doesNotMatch(sheet, /r="D3"/);                                            // blank money: empty cell
  assert.match(sheet, /<c r="F2" s="5"><v>46365<\/v><\/c>/);                       // 09-12-2026
  assert.doesNotMatch(sheet, /r="F3"/);
});

test("Unicode and XML characters survive; formulas are never written", () => {
  const sheet = unzip(workbookBytes("P", COLS, ROWS))["xl/worksheets/sheet1.xml"];
  assert.match(sheet, /శ్రీ &amp; Sons &lt;A&gt;/);
  assert.doesNotMatch(sheet, /<f>/);
  // text that looks like a formula is an inline string with the quote-prefix style (8)
  assert.match(sheet, /<c r="G3" s="8" t="inlineStr"><is><t xml:space="preserve">=HYPERLINK\(&quot;x&quot;\)</);
  assert.match(sheet, /<c r="C3" s="8" t="inlineStr"><is><t xml:space="preserve">\+91 98765</);
  for (const s of ["=1+1", "+1", "-1", "@SUM(A1)", "\tx", "\rx"]) assert.ok(FORMULA_START.test(s), s);
  for (const s of ["1-2", "a=b", " =1", "Y2627AMA0001"]) assert.ok(!FORMULA_START.test(s), s);
  assert.equal(xmlEscape("a\u0001b\u000Bc\td"), "abc\td");                       // invalid XML characters dropped
});

test("a value that does not fit its column's kind is kept as text", () => {
  assert.match(cellXml("A1", "money", "N/A"), /t="inlineStr".*N\/A/);
  assert.match(cellXml("A1", "date", "someday"), /t="inlineStr".*someday/);
  assert.equal(cellXml("A1", "money", null), "");
  assert.equal(cellXml("A1", "text", ""), "");
});

test("helpers: column names, sheet names, date serials, ISO dates", () => {
  assert.deepEqual([0, 25, 26, 51, 52, 701, 702].map(columnName), ["A", "Z", "AA", "AZ", "BA", "ZZ", "AAA"]);
  assert.equal(safeSheetName("Purchases [All]: 2026/12?"), "Purchases  All   2026 12");
  assert.equal(safeSheetName("A very long module name that exceeds the limit"), "A very long module name that ex");
  assert.equal(safeSheetName("''"), "Sheet1");
  assert.equal(excelSerial(new Date(1900, 0, 1)), 2);                             // Excel's 1900 system
  assert.equal(excelSerial(new Date(2026, 11, 9, 12, 0)), 46365.5);
  assert.deepEqual(parseIsoDate("2026-12-09"), new Date(2026, 11, 9));
  assert.deepEqual(parseIsoDate("2026-12-09T10:30:00"), new Date(2026, 11, 9, 10, 30));
  assert.equal(parseIsoDate("09-12-2026"), null);
  assert.equal(toCell("money", " 12.50 "), 12.5);
  assert.equal(toCell("money", "abc"), "abc");
  assert.equal(toCell("text", 7), "7");
  assert.equal(toCell("weight", ""), null);
});

test("file name: Module_ExportType_YYYY-MM-DD_HHmm.xlsx", () => {
  const at = new Date(2026, 11, 9, 7, 5);
  assert.equal(exportFileName("Purchases", "Page", at), "Purchases_Page_2026-12-09_0705.xlsx");
  assert.equal(exportFileName("Dealer List", "All", at), "Dealer_List_All_2026-12-09_0705.xlsx");
});

test("an empty list still gives a valid workbook with its header", () => {
  const sheet = unzip(buildXlsx({ sheetName: "Empty", columns: [{ title: "A", kind: "text" }], rows: [] }))["xl/worksheets/sheet1.xml"];
  assert.match(sheet, /<sheetData><row r="1">.*<\/row><\/sheetData>/);
  assert.match(sheet, /<autoFilter ref="A1:A1"\/>/);
});

// ------------------------------------------------------------------ Download All
function pager(total: number, opts: { changeAt?: number; duplicateAt?: number } = {}) {
  const calls: [number, number][] = [];
  return {
    calls,
    fetch: async (page: number, size: number) => {
      calls.push([page, size]);
      const start = (page - 1) * size;
      const ids = Array.from({ length: Math.max(0, Math.min(size, total - start)) }, (_v, i) => ({ id: start + i + 1 }));
      if (opts.duplicateAt === page) ids[0] = { id: 1 };
      return { items: ids, total: opts.changeAt === page ? total + 1 : total };
    },
  };
}

test("Download All reads every page once, in order, one request at a time", async () => {
  for (const total of [0, 1, 1999, 2000, 2001, 4500]) {
    const p = pager(total);
    const progress: number[] = [];
    const rows = await fetchAllRows(p.fetch, (r) => r.id, { onProgress: (n) => progress.push(n) });
    assert.equal(rows.length, total);
    assert.deepEqual(rows.map((r) => r.id), Array.from({ length: total }, (_v, i) => i + 1));
    assert.deepEqual(p.calls.map(([page]) => page), Array.from({ length: Math.max(1, Math.ceil(total / 2000)) }, (_v, i) => i + 1));
    assert.ok(p.calls.every(([, size]) => size === 2000));
    assert.equal(progress.at(-1), total);
  }
});

test("Download All refuses an incomplete or inconsistent result", async () => {
  await assert.rejects(fetchAllRows(pager(4500, { changeAt: 2 }).fetch, (r) => r.id), ExportError);
  await assert.rejects(fetchAllRows(pager(4500, { duplicateAt: 3 }).fetch, (r) => r.id), /Expected 4500 records/);
  await assert.rejects(fetchAllRows(pager(100_001).fetch, (r) => r.id), /more than 1,00,000 cannot be downloaded/);
});

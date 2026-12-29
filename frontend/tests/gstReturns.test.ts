/** The GST menu (Phase 1B, batch 3): months, returns, links, who sees it, and the Accountant pack file. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { strFromU8, unzipSync } from "fflate";
import { flattenNav, visibleNav } from "../src/components/navigation/navConfig.tsx";
import { packWorkbook } from "../src/features/gst/pack.ts";
import { POINT_HELP } from "../src/features/gst/pointHelp.ts";
import { arnProblem, isZero, minus, monthName, nextForms, POINT_TYPE, recordPath, same, shortMonth, taxOf, textAfterRef } from "../src/features/gst/returnRules.ts";

const f = (taxable: string, cgst = "0", sgst = "0", igst = "0") => ({ taxable, cgst, sgst, igst });

test("months are named and figures add up in whole paise", () => {
  assert.equal(monthName("2026-11"), "November 2026");
  assert.equal(shortMonth("2027-01"), "Jan 2027");
  assert.equal(taxOf(f("0", "0.10", "0.20", "1.05")), "1.35");
  assert.deepEqual(minus(f("4000", "60", "60"), f("40000", "600", "600")), f("-36000.00", "-540.00", "-540.00", "0.00"));
  assert.ok(isZero(minus(f("0.3"), f("0.30"))) && same(f("1.1"), f("1.10")) && !same(f("1.10"), f("1.11")));
});

test("the returns that can be recorded next follow what is filed", () => {
  assert.deepEqual(nextForms("open", [], false), []);
  assert.deepEqual(nextForms("ended", [], false), ["GSTR1"]);
  assert.deepEqual(nextForms("reviewed", [], false), ["GSTR1"]);
  assert.deepEqual(nextForms("gstr1_filed", ["GSTR1"], false), ["GSTR3B"]);
  assert.deepEqual(nextForms("gstr1_filed", ["GSTR1"], true), ["GSTR1A"]);
  assert.deepEqual(nextForms("gstr1_filed", ["GSTR1", "GSTR1A"], true), ["GSTR3B"]);
  assert.deepEqual(nextForms("gstr3b_filed", ["GSTR1", "GSTR3B"], false), []);
});

test("the ARN is 10 to 20 letters and digits", () => {
  assert.equal(arnProblem("AA3611260000001"), null);
  for (const v of ["", "AA36", "AA36-1126-0001", "A".repeat(21)]) assert.ok(arnProblem(v), v);
});

test("a record opens only for who may see it", () => {
  const all = () => true, none = () => false;
  assert.equal(recordPath("sale", 5, all), "/sales/5");
  assert.equal(recordPath("dealer_transaction", 5, all), "/dealers-transaction/5");
  assert.equal(recordPath("purchase", 5, all), "/dealers-purchase/5/edit");
  assert.equal(recordPath("sale", 5, none), null);
  assert.equal(recordPath("sale", null, all), null);
  assert.equal(recordPath("check", 5, all), null);
});

test("the accountant sees the GST menu and its settings; an employee does not see GST", () => {
  const nav = (codes: string[]) => flattenNav(visibleNav((...c) => c.some((x) => codes.includes(x)))).filter((l) => !l.soon).map((l) => l.path);
  assert.deepEqual(nav(["gst:read", "gst:export"]).filter((p) => p !== "/"),
    ["/gst", "/gst/registers", "/gst/returns", "/gst/reconciliation", "/gst/periods", "/settings/gst"]);
  assert.ok(!nav(["sale:read", "sale:create", "inventory:read"]).some((p) => p.includes("gst")));
});

test("every line of the month and of the GSTR-3B is explained, and nothing asks for the accountant's position", () => {
  const read = (path: string) => readFileSync(`../backend/app/modules/${path}`, "utf8");
  const month = read("gst/reconcile.py"), three = read("gst/gstr3b.py");
  const codes = new Set([...month.matchAll(/add\("(\w+)", [A-Z]/g), ...month.matchAll(/code="(\w+)"/g), ...month.matchAll(/NO_INVOICE = "(\w+)"/g)].map((m) => m[1]));
  for (const m of [...three.matchAll(/ add\("(\w+)", [A-Z]/g), ...read("itc/filing.py").matchAll(/Problem\(code="(\w+)"/g)]) codes.add(`r3_${m[1]}`);
  for (const c of ["purchase_gstin", "purchase_number", "purchase_split", "r3_filed_differs"]) codes.add(c);        // put together from parts
  assert.ok(codes.size > 45);
  assert.deepEqual([...codes].filter((c) => !POINT_HELP[c]), []);
  assert.deepEqual(Object.keys(POINT_HELP).filter((c) => !codes.has(c)), []);
  assert.deepEqual(Object.keys(POINT_TYPE), ["blocking", "to_explain", "information"]);
  assert.ok(Object.values(POINT_HELP).every((t) => t.endsWith(".") && t.length < 330 && !/point \d|written position/i.test(t)));
});

test("the number a line begins with becomes its link and is not shown twice", () => {
  assert.equal(textAfterRef("DT2627-1", "DT2627-1: 134.000 g."), "134.000 g.");
  assert.equal(textAfterRef("S2627-00001", "S2627-00001, Rama."), "Rama.");
  assert.equal(textAfterRef("S2627-00001", "S2627-000012, Rama."), null);
  assert.equal(textAfterRef("", "36-Telangana at 3%."), null);
});

test("the pack is one workbook with the month above every table", () => {
  const heading = ["GST month 2026-11", "Status: Reviewed", "Made on 05-12-2026 10:00", "Working paper from the ERP. Not a filed return."];
  const files = unzipSync(packWorkbook({ period: "2026-11", status: "Reviewed", heading, sheets: [
    { name: "Sales", columns: [["Number", "text"], ["Date", "date"], ["Taxable", "money"]], rows: [["S2627-00001", "2026-11-05", "1000.10"], ["=1+1", null, "-5.00"]] },
    { name: "Credit Notes", columns: [["Number", "text"]], rows: [] },
  ] }));
  const read = (n: string) => strFromU8(files[n]);
  assert.match(read("xl/workbook.xml"), /<sheet name="Sales" sheetId="1" r:id="rId1"\/><sheet name="Credit Notes" sheetId="2" r:id="rId2"\/>/);
  assert.match(read("xl/workbook.xml"), /'Sales'!\$A\$6:\$C\$8/);
  assert.match(read("xl/_rels/workbook.xml.rels"), /rId2" [^>]*worksheets\/sheet2\.xml.*rId3" [^>]*styles\.xml/s);
  const sales = read("xl/worksheets/sheet1.xml");
  for (const t of heading) assert.ok(sales.includes(t));
  assert.match(sales, /<row r="6"><c r="A6" s="1"/);
  assert.match(sales, /<c r="C7" s="2"><v>1000.1<\/v>/);
  assert.ok(!sales.includes("<f>") && sales.includes('s="8"'));          // never a formula
  assert.match(read("[Content_Types].xml"), /sheet1\.xml.*sheet2\.xml/s);
});

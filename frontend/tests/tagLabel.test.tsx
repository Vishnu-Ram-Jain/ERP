/**
 * The Tag Print label renderer (src/features/tagPrint/TagLabel.tsx), rendered to static HTML.
 * It draws only the strings it is given: never a price, never a value of its own.
 * Run with:  npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { renderToStaticMarkup } from "react-dom/server";
import { TagLabel, drawnFields, fieldText } from "../src/features/tagPrint/TagLabel.tsx";
import type { LabelValues, Template } from "../src/features/tagPrint/types.ts";
import { defaultTemplate } from "./tagPrintFixtures.ts";

const VALUES: LabelValues = {
  qr_code: "10000008", shop_code: "SMJ", product: "BANGLES", pcs: "2", tag_number: "10000008",
  subproduct: "Nakas Bangles", mrp: "₹12,34,567.50", gross_wt: "12.345 g",
};
const render = (template: Template, values: LabelValues, marking?: string) =>
  renderToStaticMarkup(<TagLabel template={template} values={values} marking={marking} />);
const fieldsIn = (html: string) => [...html.matchAll(/data-field="([a-z_]+)"/g)].map((m) => m[1]);

test("the default template draws exactly the eight default-on fields, on their flags", () => {
  const html = render(defaultTemplate(), VALUES);
  assert.deepEqual(fieldsIn(html), ["qr_code", "shop_code", "product", "pcs", "tag_number", "subproduct", "mrp", "gross_wt"]);
  assert.equal((html.match(/data-flag="/g) ?? []).length, 2);
  const left = html.slice(html.indexOf('data-flag="left"'), html.indexOf('data-flag="right"'));
  assert.deepEqual(fieldsIn(left), ["qr_code", "shop_code", "product", "pcs"]);
});

test("captions: 'caption value', caption omitted when blank", () => {
  assert.equal(fieldText("MRP", "₹10.00"), "MRP ₹10.00");
  assert.equal(fieldText("  ", "BANGLES"), "BANGLES");
  const html = render(defaultTemplate(), VALUES);
  assert.ok(html.includes(">MRP ₹12,34,567.50</span>"), "MRP is exactly the backend string");
  assert.ok(html.includes(">G.Wt 12.345 g</span>"));
  assert.ok(html.includes(">Pcs 2</span>"));
  assert.ok(html.includes(">BANGLES</span>"));
});

test("a field missing from values draws nothing: no box and no caption", () => {
  const { mrp: _mrp, shop_code: _shop, ...rest } = VALUES;
  const html = render(defaultTemplate(), rest);
  assert.ok(!fieldsIn(html).includes("mrp"));
  assert.ok(!fieldsIn(html).includes("shop_code"));
  assert.ok(!html.includes("MRP"), "no orphan MRP caption");
});

test("switched-off fields draw nothing even when a value is present", () => {
  const t = defaultTemplate();
  t.fields.mrp.enabled = false;
  const html = render(t, { ...VALUES, net_wt: "11.000 g" });
  assert.ok(!fieldsIn(html).includes("mrp"));
  assert.ok(!fieldsIn(html).includes("net_wt"), "net_wt is off in the default template");
  assert.deepEqual(drawnFields(t, VALUES), ["qr_code", "shop_code", "product", "pcs", "tag_number", "subproduct", "gross_wt"]);
});

test("optional fields draw when switched on and given a value", () => {
  const t = defaultTemplate();
  t.fields.huid.enabled = true;
  t.fields.huid.y = 0; t.fields.huid.h = 3;
  const html = render(t, { ...VALUES, huid: "AB12CD" });
  assert.ok(fieldsIn(html).includes("huid"));
  assert.ok(html.includes(">HUID AB12CD</span>"));
});

test("QR is an SVG; the payload is the given string only (8-digit, pre-P1 and hand-typed tags)", () => {
  for (const tag of ["10000008", "PRE-925-000123", "old tag 7"]) {
    const t = defaultTemplate();
    t.fields.tag_number.enabled = false;
    const html = render(t, { qr_code: tag });
    assert.deepEqual(fieldsIn(html), ["qr_code"]);
    assert.match(html, /<svg[^>]*>/);
  }
});

test("the TEST ONLY marking is drawn on each flag even with every text field off", () => {
  const t = defaultTemplate();
  for (const k of Object.keys(t.fields) as (keyof Template["fields"])[]) if (k !== "qr_code") t.fields[k].enabled = false;
  const html = render(t, { qr_code: "TEST ONLY" }, "TEST ONLY");
  assert.equal((html.match(/data-marking="true"/g) ?? []).length, 2);
  assert.equal((html.match(/>TEST ONLY<\/div>/g) ?? []).length, 2);
});

test("an inventory label has no marking", () => {
  assert.ok(!render(defaultTemplate(), VALUES).includes("data-marking"));
});

test("text is one line and clipped to its box (no wrap, no ellipsis)", () => {
  const html = render(defaultTemplate(), VALUES);
  assert.ok(!html.includes("text-overflow"));
  assert.match(html, /white-space:pre/);
  assert.match(html, /overflow:hidden/);
});

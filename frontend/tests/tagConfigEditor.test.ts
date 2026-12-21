/**
 * Tag Print Configuration editor (P5): dirty check, Discard, Restore Defaults (template only),
 * the client mirrors of the server's validation and warnings, field-error mapping, and the
 * preview values (sample and real item). Run with:  npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  canonical, discard, isDirty, isPrintableText, labelsOf, mapFieldErrors, restoreDefaults, setField, setShopCode,
  validate, warnings, withServerWarnings,
} from "../src/features/tagPrint/configEditor.ts";
import { itemLabel, reasonText, sampleLabel, SAMPLE_BADGE, SAMPLE_ITEM } from "../src/features/tagPrint/previewValues.ts";
import { FIELD_KEYS, type PreviewOut } from "../src/features/tagPrint/types.ts";
import { CATALOG, LABELS, defaultConfig, defaultTemplate } from "./tagPrintFixtures.ts";

/** Arbitrary test values (not the shop's measurements): only their presence matters here. */
const measured = () => {
  const c = defaultConfig();
  const mm = (v: number) => ({ value_mm: v, value_range_mm: null, unit: "mm" as const, status: "measured" as const,
    method: { instrument: "digital_calliper", accuracy_mm: 0.02, samples_mm: null, span_mm: null, intervals: null, note: null },
    recorded_by_user_id: null, recorded_at: null });
  c.physical.geometry.tag_width_mm = mm(50);
  c.physical.geometry.gap_mm = mm(3);
  c.physical.printer.offset_x_mm = 0.5;
  return c;
};

test("a freshly loaded configuration is not dirty; key order does not matter", () => {
  const saved = defaultConfig();
  const reordered = JSON.parse(JSON.stringify({ physical: saved.physical, shop: saved.shop, template: saved.template, schema: 2 }));
  assert.equal(isDirty(reordered, saved), false);
  assert.equal(canonical({ b: 1, a: [1, { d: 2, c: 3 }] }), '{"a":[1,{"c":3,"d":2}],"b":1}');
});

test("any edit makes it dirty; Discard returns an independent copy of the saved configuration", () => {
  const saved = defaultConfig();
  const edited = setField(saved, "mrp", { size_pt: 7.5 });
  assert.equal(isDirty(edited, saved), true);
  assert.equal(saved.template.fields.mrp.size_pt, 6, "editing never mutates the saved configuration");
  const back = discard(saved);
  assert.equal(isDirty(back, saved), false);
  back.template.fields.mrp.caption = "X";
  assert.equal(saved.template.fields.mrp.caption, "MRP", "Discard returns a copy, not the saved object");
});

test("Restore Defaults replaces the template only and keeps the editor's Shop Code and physical settings", () => {
  let editor = setShopCode(measured(), "SMJ");
  editor = setField(editor, "net_wt", { enabled: true });
  editor = setField(editor, "qr_code", { x: 10, error_level: "H" });
  const restored = restoreDefaults(editor, defaultTemplate());
  assert.deepEqual(restored.template, defaultTemplate());
  assert.equal(restored.shop.shop_code, "SMJ");
  assert.deepEqual(restored.physical, editor.physical);
  assert.equal(restored.schema, 2, "the page only ever saves schema 2");
  const enabled = FIELD_KEYS.filter((k) => restored.template.fields[k].enabled);
  assert.deepEqual(enabled, ["qr_code", "shop_code", "product", "pcs", "tag_number", "subproduct", "mrp", "gross_wt"]);
});

test("the default configuration passes client validation", () => {
  assert.deepEqual(validate(defaultConfig(), LABELS), {});
});

test("C-2: QR Code and Tag No. cannot both be off; either one alone is fine", () => {
  const both = setField(setField(defaultConfig(), "qr_code", { enabled: false }), "tag_number", { enabled: false });
  assert.match(validate(both, LABELS)["template.fields"], /QR Code and Tag No\. cannot both be switched off/);
  assert.equal(validate(setField(defaultConfig(), "qr_code", { enabled: false }), LABELS)["template.fields"], undefined);
  assert.equal(validate(setField(defaultConfig(), "tag_number", { enabled: false }), LABELS)["template.fields"], undefined);
});

test("positions and sizes: range, one decimal, and the box inside its flag", () => {
  const e1 = validate(setField(defaultConfig(), "mrp", { x: 101 }), LABELS);
  assert.ok(e1["template.fields.mrp.x"]);
  const e2 = validate(setField(defaultConfig(), "mrp", { w: 0 }), LABELS);
  assert.ok(e2["template.fields.mrp.w"]);
  const e3 = validate(setField(defaultConfig(), "mrp", { y: 1.25 }), LABELS);
  assert.match(e3["template.fields.mrp.y"], /1 decimal place/);
  const e4 = validate(setField(defaultConfig(), "mrp", { x: 10, w: 95 }), LABELS);
  assert.match(e4["template.fields.mrp"], /must fit inside its flag/);
  assert.deepEqual(validate(setField(defaultConfig(), "mrp", { x: 6, w: 94 }), LABELS), {}, "x + w = 100 is allowed");
});

test("text properties: caption length and characters, font size range and one decimal; Shop Code", () => {
  assert.ok(validate(setField(defaultConfig(), "pcs", { caption: "x".repeat(21) }), LABELS)["template.fields.pcs.caption"]);
  assert.ok(validate(setField(defaultConfig(), "pcs", { caption: "a\tb" }), LABELS)["template.fields.pcs.caption"]);
  assert.ok(validate(setField(defaultConfig(), "pcs", { size_pt: 3.5 }), LABELS)["template.fields.pcs.size_pt"]);
  assert.ok(validate(setField(defaultConfig(), "pcs", { size_pt: 24.5 }), LABELS)["template.fields.pcs.size_pt"]);
  assert.ok(validate(setField(defaultConfig(), "pcs", { size_pt: 6.25 }), LABELS)["template.fields.pcs.size_pt"]);
  assert.deepEqual(validate(setField(defaultConfig(), "pcs", { size_pt: 24 }), LABELS), {});
  assert.ok(validate(setShopCode(defaultConfig(), "ABCDEFGHIJKLM"), LABELS)["shop.shop_code"]);
  assert.deepEqual(validate(setShopCode(defaultConfig(), "  SMJ  "), LABELS), {}, "surrounding spaces are trimmed, as on the server");
  assert.equal(isPrintableText("₹ MRP 92.5"), true);
  assert.equal(isPrintableText("a​b"), false);
  assert.equal(isPrintableText("a b"), false);
});

test("warnings mirror the server's template and shop codes, order and wording", () => {
  const labels = labelsOf(CATALOG);
  const w = warnings(defaultConfig(), labels);
  assert.deepEqual(w.map((x) => x.code), ["shop_code_blank"]);
  assert.equal(w[0].message, "Shop Code is switched on but has not been set, so it will not print.");
  const off = setField(setField(setShopCode(measured(), "SMJ"), "qr_code", { enabled: false }), "pcs", { y: 0, h: 1 });
  const w2 = warnings(off, labels);
  assert.deepEqual(w2.map((x) => x.code), ["qr_code_off"]);
  assert.equal(w2[0].message, "QR Code is off: scanners will not be able to read these tags.");
  const w3 = warnings(setField(setShopCode(measured(), "SMJ"), "tag_number", { enabled: false }), labels);
  assert.deepEqual(w3.map((x) => x.code), ["tag_number_off"]);
  assert.equal(w3[0].message, "Tag No. is off: staff will have to rely on the QR Code.");
});

test("the eight default-on boxes do not overlap; switching on Net Wt. reports the overlap", () => {
  const labels = labelsOf(CATALOG);
  const w = warnings(setShopCode(measured(), "SMJ"), labels);
  assert.deepEqual(w, []);
  const overlapping = warnings(setField(setShopCode(measured(), "SMJ"), "net_wt", { enabled: true }), labels);
  assert.deepEqual(overlapping.map((x) => x.message), ["Gross Wt. and Net Wt. overlap on the right flag."]);
});

test("physical warnings come from the server only, after the client's own", () => {
  const server = [
    { code: "shop_code_blank", message: "Shop Code is switched on but has not been set, so it will not print." },
    { code: "label_size_not_set", message: "The tag's physical measurements are incomplete: printing is disabled until they are saved and confirmed." },
    { code: "pitch_mismatch", message: "Pitch differs.", fields: ["physical.geometry.pitch_mm"] },
  ];
  const merged = withServerWarnings(warnings(setShopCode(defaultConfig(), "SMJ"), labelsOf(CATALOG)), server);
  assert.deepEqual(merged.map((x) => x.code), ["label_size_not_set", "pitch_mismatch"],
    "a client-mirrored code is never taken from the (saved) server list: the editor's own state wins");
});

test("field_errors from the server map onto fields, Shop Code and general messages", () => {
  const m = mapFieldErrors({
    "template.fields.mrp.size_pt": "MRP font size: must be at most 24.",
    "template.fields.qr_code": "QR Code: the box must fit inside its flag.",
    "template.fields": "QR Code and Tag No. cannot both be switched off.",
    "shop.shop_code": "Shop Code: too long.",
    "physical.geometry.gap_mm": "The gap must be at least 2 mm for gap detection (TVS LP 46 NEO).",
  });
  assert.equal(m.byField.mrp?.size_pt, "MRP font size: must be at most 24.");
  assert.equal(m.byField.qr_code?._, "QR Code: the box must fit inside its flag.");
  assert.equal(m.shop, "Shop Code: too long.");
  assert.deepEqual(m.general, ["QR Code and Tag No. cannot both be switched off.",
    "The gap must be at least 2 mm for gap detection (TVS LP 46 NEO)."]);
  assert.deepEqual(mapFieldErrors(undefined), { byField: {}, general: [] });
});

test("sample preview: badged, every switched-on field visible, Shop Code from the editor", () => {
  assert.match(SAMPLE_BADGE, /not a real item/);
  const blank = sampleLabel(defaultTemplate(), "");
  assert.equal(blank.values.shop_code, undefined);
  assert.equal(blank.suppressed.shop_code, "blank");
  const s = sampleLabel(defaultTemplate(), " SMJ ");
  assert.equal(s.values.shop_code, "SMJ");
  assert.deepEqual(Object.keys(s.values), ["qr_code", "shop_code", "product", "pcs", "tag_number", "subproduct", "mrp", "gross_wt"]);
  assert.equal(s.values.mrp, SAMPLE_ITEM.mrp);
  assert.notEqual(s.values.qr_code, "10000008", "the sample never looks like a stored Tag Number");
});

const preview = (over: Partial<PreviewOut["fields"]> = {}): PreviewOut => ({
  product_id: 7, tag_number: "10000008", status: "in_stock", printable: true, reason: null, config_version: 3,
  fields: {
    qr_code: { value: "10000008", reason: null }, shop_code: { value: "SAVED", reason: null },
    product: { value: "BANGLES", reason: null }, pcs: { value: "2", reason: null },
    tag_number: { value: "10000008", reason: null }, subproduct: { value: "Nakas Bangles", reason: null },
    mrp: { value: "₹0.00", reason: null }, gross_wt: { value: "12.345 g", reason: null },
    net_wt: { value: "0.000 g", reason: null }, purity: { value: null, reason: "missing" },
    item_name: { value: "Ring", reason: null }, section: { value: null, reason: "missing" }, huid: { value: null, reason: "missing" },
    ...over,
  },
  label: { values: {}, suppressed: {} },
});

test("real-item preview uses the server's strings as is, under the editor's template", () => {
  const t = setField({ schema: 2, template: defaultTemplate(), shop: { shop_code: "" }, physical: defaultConfig().physical }, "purity", { enabled: true }).template;
  const out = itemLabel(t, "EDIT", preview());
  assert.equal(out.values.mrp, "₹0.00", "zero Sale Rate prints exactly as the server formats it");
  assert.equal(out.values.shop_code, "EDIT", "Shop Code comes from the editor, not the saved configuration");
  assert.equal(out.values.pcs, "2");
  assert.equal(out.suppressed.purity, "missing");
  assert.equal(out.values.net_wt, undefined, "switched-off fields are not part of the label");
  const noRate = itemLabel(defaultTemplate(), "", preview({ mrp: { value: null, reason: "not_set" } }));
  assert.equal(noRate.values.mrp, undefined);
  assert.equal(noRate.suppressed.mrp, "not_set");
  assert.equal(reasonText("not_set"), "Sale Rate not set");
  assert.equal(reasonText("no_weight"), "no weight recorded");
});

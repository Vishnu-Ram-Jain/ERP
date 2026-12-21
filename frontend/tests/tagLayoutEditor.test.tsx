/**
 * P5 layout editor: numbered positions (layoutPositions.ts) and the editor drawing (LayoutEditor.tsx).
 *
 * POSITIONS below are the backend's own `slots.out(...)` for the ARBITRARY test geometry
 * (`tests/_tag_physical.measured_physical`: not the shop's measurements, not the D8 baseline), pasted
 * verbatim so the browser logic is tested against exactly what the server sends. The fit tests use
 * a SYNTHETIC width table (every glyph 0.5 em): they exercise the algorithm only and prove nothing
 * about real text fit, which the server measures with the bundled font. Run with:  npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { renderToStaticMarkup } from "react-dom/server";
import { LayoutEditor } from "../src/features/tagPrint/LayoutEditor.tsx";
import {
  assignToPosition, defaultsInPositions, fillPosition, labelIssues, occupants, positionErrors, textWidthMm,
} from "../src/features/tagPrint/layoutPositions.ts";
import { derive } from "../src/features/tagPrint/labelGeometry.ts";
import { labelFrame, markingAreas, PhysicalLabel } from "../src/features/tagPrint/PhysicalLabel.tsx";
import { openTagPrintPreview, openTestLabelPreview } from "../src/features/tagPrint/openPreview.ts";
import type { ManifestFont, RendererManifest } from "../src/features/tagPrint/printTypes.ts";
import type { FieldKey, LabelValues, Measurement, Physical, PositionsOut, TagPrintConfig } from "../src/features/tagPrint/types.ts";
import { defaultConfig, defaultPhysical, defaultTemplate } from "./tagPrintFixtures.ts";

const m = (v: number): Measurement => ({ value_mm: v, value_range_mm: null, unit: "mm", status: "measured",
  method: { instrument: "digital_calliper", accuracy_mm: 0.02, samples_mm: null, span_mm: null, intervals: null, note: null },
  recorded_by_user_id: null, recorded_at: null });
const choice = (v: number) => ({ value_mm: v, unit: "mm" as const, kind: "layout_input" as const, rationale: "test layout choice",
  selected_by_user_id: null, selected_at: null });

/** The backend's `measured_physical()` (arbitrary test geometry). */
function measuredPhysical(): Physical {
  const p = defaultPhysical();
  Object.assign(p.geometry, {
    tail_direction: "+x", liner_width_mm: m(108), body_offset_x_mm: m(5), tag_width_mm: m(98), tag_height_mm: m(18),
    body_width_mm: m(68), body_height_mm: m(18), tail_length_mm: m(30), tail_width_mm: m(3), tail_alignment: "centred",
    flag_split_mm: m(34), split_kind: "fold", gap_mm: m(3), pitch_mm: m(21),
  });
  Object.assign(p.layout, { margin_left_mm: choice(1), margin_right_mm: choice(1), margin_top_mm: choice(1),
    margin_bottom_mm: choice(1), keepout_width_mm: choice(2) });
  return p;
}
const labelFrameOf = (p: Physical) => labelFrame(p)!;

const POSITIONS: PositionsOut = {
  slot_model: "reference_two_flag_rows.1",
  default_slots: { qr_code: 1, shop_code: 2, product: 3, pcs: 4, tag_number: 6, subproduct: 7, mrp: 8, gross_wt: 9,
    net_wt: 9, purity: 4, item_name: 7, section: 8, huid: 8 },
  slots: [
    { number: 1, flag: "left", kind: "qr", rect: { x0: 1.0, x1: 17.0, y0: 1.0, y1: 17.0 }, box: { x: 0.0, y: 0.0, w: 50.0, h: 100.0 } },
    { number: 2, flag: "left", kind: "text", rect: { x0: 17.0, x1: 33.0, y0: 1.0, y1: 5.0 }, box: { x: 50.0, y: 0.0, w: 50.0, h: 25.0 } },
    { number: 3, flag: "left", kind: "text", rect: { x0: 17.0, x1: 33.0, y0: 5.0, y1: 9.0 }, box: { x: 50.0, y: 25.0, w: 50.0, h: 25.0 } },
    { number: 4, flag: "left", kind: "text", rect: { x0: 17.0, x1: 33.0, y0: 9.0, y1: 13.0 }, box: { x: 50.0, y: 50.0, w: 50.0, h: 25.0 } },
    { number: 5, flag: "left", kind: "text", rect: { x0: 17.0, x1: 33.0, y0: 13.0, y1: 17.0 }, box: { x: 50.0, y: 75.0, w: 50.0, h: 25.0 } },
    { number: 6, flag: "right", kind: "text", rect: { x0: 35.0, x1: 67.0, y0: 1.0, y1: 6.0909 }, box: { x: 0.0, y: 0.0, w: 100.0, h: 31.8 } },
    { number: 7, flag: "right", kind: "text", rect: { x0: 35.0, x1: 67.0, y0: 6.0909, y1: 9.7273 }, box: { x: 0.0, y: 31.9, w: 100.0, h: 22.6 } },
    { number: 8, flag: "right", kind: "text", rect: { x0: 35.0, x1: 67.0, y0: 9.7273, y1: 13.3636 }, box: { x: 0.0, y: 54.6, w: 100.0, h: 22.6 } },
    { number: 9, flag: "right", kind: "text", rect: { x0: 35.0, x1: 67.0, y0: 13.3636, y1: 17.0 }, box: { x: 0.0, y: 77.3, w: 100.0, h: 22.7 } },
  ],
};
const LABELS: Partial<Record<FieldKey, string>> = { qr_code: "QR Code", shop_code: "Shop Code", product: "Product", pcs: "Pcs",
  tag_number: "Tag No.", subproduct: "Subproduct", mrp: "MRP", gross_wt: "Gross Wt.", net_wt: "Net Wt." };

function slotted(): TagPrintConfig {
  const base = defaultConfig();
  base.physical = measuredPhysical();
  return defaultsInPositions(base, defaultTemplate(), POSITIONS);
}

const synthetic = (bold: boolean): ManifestFont => ({
  family_key: "sans", bold, italic: false, file: "synthetic.ttf", format: "truetype", sha256: "x", font_version: "synthetic",
  font_name: "", license: "", copyright: "", source: "", css_family: "SilvixLabelSans", css_weight: bold ? 700 : 400,
  css_style: "normal", url: "", units_per_em: 1000, ascender: 935, descender: -265, line_gap: 0,
  advances: Object.fromEntries([..."ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 .:,-/₹"].map((c) => [c, 500])),
});
const MANIFEST = {
  renderer_version: 3, fonts: [synthetic(false), synthetic(true)], metrics_sha256: "m", repertoire: "r",
  fit: { safety_margin: 0.05, line_factor: 1.2, disabled_features: [] }, qr: { quiet_zone_modules: 4, module_rounding: "whole_dots" },
  page: { default_basis: "tag", dpi: 203 }, bundled_families: ["sans"], font_errors: [], text_fit_validated: true,
} as RendererManifest;
const VALUES: LabelValues = { qr_code: "SAMPLE", shop_code: "SMJ", product: "SILVER", pcs: "1", tag_number: "SAMPLE",
  subproduct: "BANGLES", mrp: "₹1,500.00", gross_wt: "12.345 g" };

// --- positions -----------------------------------------------------------------------------------

test("Restore Defaults places the Design v5 fields in their numbered positions, keeping Shop Code and physical", () => {
  const editor = slotted();
  editor.shop.shop_code = "KEEP";
  const restored = defaultsInPositions(editor, defaultTemplate(), POSITIONS);
  const on = Object.fromEntries([...occupants(restored.template)].map(([n, k]) => [k, n]));
  assert.deepEqual(on, { qr_code: 1, shop_code: 2, product: 3, pcs: 4, tag_number: 6, subproduct: 7, mrp: 8, gross_wt: 9 });
  assert.equal(occupants(restored.template).has(5), false);                    // position 5 is free
  assert.deepEqual(restored.template.fields.mrp, { ...defaultTemplate().fields.mrp, flag: "right", x: 0, y: 54.6, w: 100, h: 22.6, slot: 8 });
  assert.equal(restored.shop.shop_code, "KEEP");
  assert.deepEqual(restored.physical, editor.physical);
  assert.deepEqual(positionErrors(restored.template, POSITIONS, LABELS), {});
  // Without positions (no safe regions yet) the provisional template is restored unchanged
  assert.deepEqual(defaultsInPositions(editor, defaultTemplate(), null).template, defaultTemplate());
});

test("dropping a field on a free position moves it there; nothing else changes", () => {
  const cfg = slotted();
  const r = assignToPosition(cfg, "pcs", 5, POSITIONS, LABELS);
  assert.equal(r.error, null);
  const f = r.cfg!.template.fields.pcs;
  assert.deepEqual([f.slot, f.flag, f.x, f.y, f.w, f.h], [5, "left", 50, 75, 50, 25]);
  assert.deepEqual({ ...f, slot: 4, x: 50, y: 50, w: 50, h: 25 }, cfg.template.fields.pcs);   // caption, font, style kept
  assert.equal(cfg.template.fields.pcs.slot, 4);                                             // pure
});

test("dropping on an occupied position swaps the two fields, across flags too", () => {
  const r = assignToPosition(slotted(), "mrp", 3, POSITIONS, LABELS);
  assert.equal(r.error, null);
  assert.equal(r.swapped, "product");
  const t = r.cfg!.template.fields;
  assert.deepEqual([t.mrp.slot, t.mrp.flag, t.product.slot, t.product.flag], [3, "left", 8, "right"]);
  assert.deepEqual(positionErrors(r.cfg!.template, POSITIONS, LABELS), {});
});

test("the QR Code and text positions are not interchangeable; a field placed freely cannot displace another", () => {
  const cfg = slotted();
  assert.equal(assignToPosition(cfg, "product", 1, POSITIONS, LABELS).error, "Position 1 is for the QR Code only.");
  assert.equal(assignToPosition(cfg, "qr_code", 2, POSITIONS, LABELS).error, "The QR Code can only be in position 1.");
  const free = { ...cfg, template: { fields: { ...cfg.template.fields, net_wt: { ...cfg.template.fields.net_wt, slot: undefined, enabled: true } } } };
  assert.equal(assignToPosition(free, "net_wt", 9, POSITIONS, LABELS).error, "Position 9 holds Gross Wt.. Move it to a free position first.");
  assert.match(assignToPosition(cfg, "pcs", 4, null, LABELS).error!, /not available until the safe margins/);
});

test("placement errors mirror the server's save-time messages", () => {
  const cases: [(c: TagPrintConfig) => void, string, string][] = [
    [(c) => { c.template.fields.product.slot = 1; }, "product", "Product: position 1 is for the QR Code only."],
    [(c) => { c.template.fields.product.slot = 6; }, "product", "Product: position 6 is on the right flag, but the field is on the left flag."],
    [(c) => { Object.assign(c.template.fields.product, { slot: 2, x: 50, y: 0, w: 50, h: 25 }); }, "product", "Product and Shop Code are both in position 2."],
    [(c) => { c.template.fields.product.h = 30; }, "product", "Product: the box must stay inside position 3."],
    [(c) => { c.template.fields.mrp.y = 52.6; }, "mrp", "MRP: the box must stay inside position 8."],
    [(c) => { c.template.fields.product.slot = 12; }, "product", "Product: position 12 does not exist (positions 1 to 9)."],
  ];
  for (const [mutate, key, msg] of cases) {
    const c = slotted();
    mutate(c);
    assert.equal(positionErrors(c.template, POSITIONS, LABELS)[`template.fields.${key}.slot`], msg);
  }
  const off = slotted();                                       // switched-off fields may share a position
  assert.equal(off.template.fields.net_wt.slot, 9);
  assert.deepEqual(positionErrors(off.template, POSITIONS, LABELS), {});
});

test("a field can be moved and resized within its position, and filled again", () => {
  const c = slotted();
  c.template.fields.mrp = { ...c.template.fields.mrp, x: 10, w: 80 };
  assert.deepEqual(positionErrors(c.template, POSITIONS, LABELS), {});
  const filled = fillPosition(c, "mrp", POSITIONS).template.fields.mrp;
  assert.deepEqual([filled.x, filled.w], [0, 100]);
});

// --- red problems: never shrunk, cut or hidden ---------------------------------------------------

test("text width is the sum of the face's advances; a glyph the face lacks makes it unmeasurable", () => {
  assert.equal(textWidthMm("AB", synthetic(false), 6), (1000 * 6 * 25.4) / 72 / 1000);
  assert.equal(textWidthMm("Aé", synthetic(false), 6), null);
  assert.equal(textWidthMm("A", { ...synthetic(false), advances: null }, 6), null);
});

test("overflow, text taller than the box, collisions and QR problems are reported per field", () => {
  const derived = derive(measuredPhysical())!;
  const c = slotted();
  assert.deepEqual(labelIssues(c.template, derived, VALUES, MANIFEST, 21, POSITIONS, LABELS), []);

  const long = { ...VALUES, subproduct: "A VERY LONG SUBPRODUCT NAME THAT CANNOT FIT" };
  const over = labelIssues(c.template, derived, long, MANIFEST, 21, POSITIONS, LABELS);
  assert.deepEqual(over.map((i) => [i.field, i.code]), [["subproduct", "label_content_overflow"]]);
  assert.match(over[0].message, /It is not shrunk or cut/);

  c.template.fields.mrp.size_pt = 12;
  assert.ok(labelIssues(c.template, derived, VALUES, MANIFEST, 21, POSITIONS, LABELS).some((i) => i.field === "mrp" && i.code === "text_box_too_small"));

  const free = slotted();
  Object.assign(free.template.fields.mrp, { slot: undefined, x: 0, y: 40, w: 100, h: 30 });          // over Subproduct
  const clash = labelIssues(free.template, derived, VALUES, MANIFEST, 21, POSITIONS, LABELS);
  assert.deepEqual(clash.filter((i) => i.code === "fields_overlap").map((i) => i.field).sort(), ["mrp", "subproduct"]);

  const tiny = slotted();
  Object.assign(tiny.template.fields.qr_code, { w: 5, h: 10 });                // 1.6 x 1.6 mm on the 32 x 16 mm flag
  assert.deepEqual(labelIssues(tiny.template, derived, VALUES, MANIFEST, 21, POSITIONS, LABELS).map((i) => [i.field, i.code]),
    [["qr_code", "qr_module_too_small"]]);                                     // 1.6 mm cannot hold 29 modules of 1 dot
  const wide = slotted();
  Object.assign(wide.template.fields.qr_code, { w: 40 });
  assert.ok(labelIssues(wide.template, derived, VALUES, MANIFEST, 21, POSITIONS, LABELS).some((i) => i.code === "qr_not_square"));
});

test("an overflowing field is drawn in full and in red on screen; the printed page has no highlight", () => {
  const frame = labelFrameOf(measuredPhysical());
  const long = { ...VALUES, subproduct: "A VERY LONG SUBPRODUCT NAME THAT CANNOT FIT" };
  const screen = renderToStaticMarkup(<PhysicalLabel frame={frame} template={slotted().template} values={long} fonts={MANIFEST.fonts}
    fontsReady mode="screen" issueFields={new Set<FieldKey>(["subproduct"])} />);
  assert.match(screen, />A VERY LONG SUBPRODUCT NAME THAT CANNOT FIT</);
  assert.match(screen, /data-problem="true"/);
  assert.match(screen, /fill="#b91c1c"/);
  const print = renderToStaticMarkup(<PhysicalLabel frame={frame} template={slotted().template} values={long} fonts={MANIFEST.fonts}
    fontsReady mode="print" issueFields={new Set<FieldKey>(["subproduct"])} overlay={<g data-x="overlay" />} />);
  assert.match(print, />A VERY LONG SUBPRODUCT NAME THAT CANNOT FIT</);
  assert.doesNotMatch(print, /data-problem|#b91c1c|data-overlay/);
});

// --- the editor drawing --------------------------------------------------------------------------

test("editing view: every position numbered, occupied and free distinguished, a drag handle per field", () => {
  const frame = labelFrameOf(measuredPhysical());
  const html = renderToStaticMarkup(<LayoutEditor frame={frame} template={slotted().template} values={VALUES} fonts={MANIFEST.fonts}
    fontsReady positions={POSITIONS} labels={LABELS} issues={[]} view="edit" selected="mrp" onSelect={() => {}} onAssign={() => {}} />);
  for (let n = 1; n <= 9; n += 1) assert.match(html, new RegExp(`data-position-badge="${n}"`));
  assert.match(html, /data-position="5" data-occupied="free"/);
  assert.match(html, /data-position="8" data-occupied="mrp"/);
  for (const k of ["qr_code", "shop_code", "product", "pcs", "tag_number", "subproduct", "mrp", "gross_wt"]) {
    assert.match(html, new RegExp(`data-drag-field="${k}"`));
  }
  assert.doesNotMatch(html, /data-drag-field="net_wt"/);                      // switched off: nothing to drag
  assert.match(html, /width="100%"/);                                         // scaled to the page width
  assert.match(html, /data-qr-modules="21"/);                                  // a real QR code is drawn
});

test("final render: the shared renderer without numbers, handles or position guides", () => {
  const frame = labelFrameOf(measuredPhysical());
  const html = renderToStaticMarkup(<LayoutEditor frame={frame} template={slotted().template} values={VALUES} fonts={MANIFEST.fonts}
    fontsReady positions={POSITIONS} labels={LABELS} issues={[]} view="final" selected={null} onSelect={() => {}} onAssign={() => {}} />);
  assert.doesNotMatch(html, /data-position-badge|data-drag-field|data-position=/);
  assert.match(html, />MRP ₹1,500\.00</);
  assert.match(html, /data-part="band"/);
});

// --- the one opener every entry point uses -----------------------------------------------------

test("every entry point opens ONE new tab with all its ids in order (Inventory, Asset Detail, Receipt Tagging, Non-Tag Entry)", () => {
  const calls: [string, string | undefined][] = [];
  const g = globalThis as unknown as { window?: unknown };
  const before = g.window;
  g.window = { open: (u: string, t?: string) => { calls.push([u, t]); return null; } };
  try {
    openTagPrintPreview([12, 7, 12, 30], "/products/products/inventory/add");              // Receipt Tagging: the tagged ids
    openTagPrintPreview([41], "/products/products/non-tag-entry");                          // Non-Tag Entry: the created id
    openTestLabelPreview("/settings/tag-print");
  } finally {
    g.window = before;
  }
  assert.deepEqual(calls, [
    ["/tag-print/preview?ids=12%2C7%2C30&from=%2Fproducts%2Fproducts%2Finventory%2Fadd", "_blank"],
    ["/tag-print/preview?ids=41&from=%2Fproducts%2Fproducts%2Fnon-tag-entry", "_blank"],
    ["/tag-print/preview?test=1&from=%2Fsettings%2Ftag-print", "_blank"],
  ]);
});

// --- TEST ONLY marking ---------------------------------------------------------------------------

test("the TEST ONLY marking fills only the text positions that print nothing, never a field or the QR", () => {
  const cfg = slotted();
  const derived = derive(cfg.physical)!;
  // A test label: Shop Code blank and MRP not printed -> positions 2 and 8 print nothing; 5 is free.
  const values: LabelValues = { ...VALUES, shop_code: undefined, mrp: undefined };
  const areas = markingAreas(derived, cfg.template, values, POSITIONS);
  const byNumber = Object.fromEntries((POSITIONS.slots ?? []).map((sl) => [sl.number, sl]));
  const expected = [2, 5, 8].map((n) => byNumber[n]);
  assert.equal(areas.length, 3);
  expected.forEach((sl, i) => {
    const fl = derived.flags[sl.flag];
    assert.ok(Math.abs(areas[i].x0 - (fl.x0 + (fl.x1 - fl.x0) * sl.box.x / 100)) < 1e-9);
  });
  // Every enabled field is printing: no area remains free for the marking -> none drawn over content.
  const full = markingAreas(derived, cfg.template, { ...VALUES }, POSITIONS);
  assert.deepEqual(full.length, 1);   // only the free position 5
  // Free placement (no positions): the legacy bottom bar on each flag.
  assert.equal(markingAreas(derived, cfg.template, values, null).length, 2);
});

/**
 * P5: the physical label renderer (labelGeometry.ts, PhysicalLabel.tsx), the Tag Print Preview
 * decisions (printFlow.ts). The layout editor's logic is tested in tagLayoutEditor.test.tsx.
 *
 * The geometry is ARBITRARY test data (the backend's `tests/_tag_physical.measured_physical`), not
 * the shop's measurements; the expected regions are the backend's own `geometry.derive` /
 * `box_rect` output for it. Run with:  npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { renderToStaticMarkup } from "react-dom/server";
import {
  boxRect, derive, DOT_MM, pageLayout, qrPlacement, runText, tagShape, baselineOffsetMm, missingShapeKeys,
} from "../src/features/tagPrint/labelGeometry.ts";
import { labelFrame, PhysicalLabel, qrModules } from "../src/features/tagPrint/PhysicalLabel.tsx";
import {
  actionCounts, openPilot, parseSelection, previewCaption, previewUrl, printEnvHeader, printQuestion, printReadiness, snapshotStale, CLIENT_RENDERER_VERSION,
} from "../src/features/tagPrint/printFlow.ts";
import { problemText, toleranceMm, widthProblems, type DrawnLabel } from "../src/features/tagPrint/widthCheck.ts";
import { textWidthMm } from "../src/features/tagPrint/layoutPositions.ts";
import type { ManifestFont, PrintPreviewOut } from "../src/features/tagPrint/printTypes.ts";
import type { LabelValues, Measurement, Physical, PilotOut } from "../src/features/tagPrint/types.ts";
import { defaultPhysical, defaultTemplate } from "./tagPrintFixtures.ts";

const m = (v: number): Measurement => ({ value_mm: v, value_range_mm: null, unit: "mm", status: "measured",
  method: { instrument: "digital_calliper", accuracy_mm: 0.02, samples_mm: null, span_mm: null, intervals: null, note: null },
  recorded_by_user_id: null, recorded_at: null });
const choice = (v: number) => ({ value_mm: v, unit: "mm" as const, kind: "layout_input" as const, rationale: "test layout choice",
  selected_by_user_id: null, selected_at: null });

function measured(): Physical {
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

const near = (a: number, b: number) => assert.ok(Math.abs(a - b) < 1e-9, `${a} != ${b}`);
const nearRect = (r: { x0: number; x1: number; y0: number; y1: number }, e: [number, number, number, number]) =>
  [r.x0, r.x1, r.y0, r.y1].forEach((v, i) => near(v, e[i]));

test("derive and boxRect mirror the server (geometry.derive / box_rect)", () => {
  const d = derive(measured())!;
  nearRect(d.body, [0, 68, 0, 18]);
  nearRect(d.band!, [33, 35, 0, 18]);
  nearRect(d.flags.left, [1, 33, 1, 17]);
  nearRect(d.flags.right, [35, 67, 1, 17]);
  const t = defaultTemplate();
  nearRect(boxRect(d.flags.left, t.fields.qr_code), [1.96, 16.36, 1.8, 16.2]);
  nearRect(boxRect(d.flags.right, t.fields.tag_number), [35.96, 66.04, 1.64, 5.48]);
  nearRect(boxRect(d.flags.right, t.fields.mrp), [35.96, 66.04, 9.32, 12.52]);
});

test("nothing is guessed: a missing measurement or layout choice gives no shape / no regions", () => {
  assert.equal(tagShape(defaultPhysical().geometry), null);
  assert.deepEqual(missingShapeKeys(defaultPhysical().geometry),
    ["tag_width_mm", "tag_height_mm", "body_width_mm", "body_height_mm", "flag_split_mm", "split_kind", "tail_direction"]);
  const p = measured();
  p.layout.keepout_width_mm = null;                      // a fold/unknown line needs its keep-out band
  assert.equal(derive(p), null);
  assert.ok(tagShape(p.geometry));                       // the stock can still be drawn
  const q = measured();
  q.layout.margin_top_mm = null;
  assert.equal(derive(q), null);
});

test("the tag is drawn with its recorded dimensions: body, centred tail, line, corner range upper bound", () => {
  const p = measured();
  p.geometry.corner_radius_mm = { ...m(0), value_mm: null, value_range_mm: [1, 1.5], status: "estimated",
    method: { instrument: "photo_estimate", accuracy_mm: null, samples_mm: null, span_mm: null, intervals: null, note: null } };
  const s = tagShape(p.geometry)!;
  assert.deepEqual([s.tagW, s.tagH, s.bodyW, s.bodyH, s.splitX, s.cornerR], [98, 18, 68, 18, 34, 1.5]);
  nearRect(s.tail!, [68, 98, 7.5, 10.5]);                // 30 long, 3 wide, centred on the 18 mm body
});

test("page: the die-cut tag by default; the liner basis is the full liner width; offsets and rotation apply", () => {
  const p = measured();
  const s = tagShape(p.geometry)!;
  const tagPage = pageLayout(p, s)!;
  assert.deepEqual([tagPage.basis, tagPage.basisDefaulted, tagPage.pageW, tagPage.pageH, tagPage.tagX], ["tag", true, 98, 18, 0]);
  p.printer.page_basis = "liner";
  p.printer.offset_x_mm = 0.5;
  p.printer.print_rotation_deg = 180;
  const liner = pageLayout(p, s)!;
  assert.deepEqual([liner.basis, liner.basisDefaulted, liner.pageW, liner.pageH, liner.tagX, liner.rotation], ["liner", false, 108, 18, 5.5, 180]);
});

test("QR modules are whole printer dots with a 4-module quiet zone", () => {
  const box = { x0: 0, x1: 14.4, y0: 0, y1: 14.4 };
  const q = qrPlacement(box, 21)!;
  assert.equal(q.dots, Math.floor(14.4 / 29 / DOT_MM));
  near(q.moduleMm, q.dots * DOT_MM);
  assert.ok(q.sideMm + 8 * q.moduleMm <= 14.4 + 1e-9);
  assert.equal(qrPlacement({ x0: 0, x1: 3, y0: 0, y1: 3 }, 21), null);       // not even one dot per module
  assert.equal(qrModules("54644179", "M").length, 21);                       // an 8-digit Tag Number: version 1
});

test("text: caption rule and the vertical centring of the face's ascender-descender extent", () => {
  assert.equal(runText("MRP", "1500.00"), "MRP 1500.00");
  assert.equal(runText("  ", "SMJ"), "SMJ");
  near(baselineOffsetMm(6, 932, -189, 1000), ((932 - 189) / 2 / 1000) * 6 * (25.4 / 72));
});

const FONTS: ManifestFont[] = [false, true].map((bold) => ({
  family_key: "sans", bold, italic: false, file: bold ? "FiraSansCondensed-Bold.ttf" : "FiraSansCondensed-Regular.ttf",
  format: "truetype", sha256: "x", font_version: "Version 4.203", font_name: "", license: "", copyright: "", source: "",
  css_family: "SilvixLabelSans", css_weight: bold ? 700 : 400, css_style: "normal", url: "", units_per_em: 1000, ascender: 935,
  descender: -265, line_gap: 0,
}));
const VALUES: LabelValues = { qr_code: "54644179", shop_code: "SMJ", product: "SILVER", pcs: "1", tag_number: "54644179",
  subproduct: "Photo Frames", mrp: "1500.00", gross_wt: "0.000 g" };

test("print mode draws only the label content at physical size, each value once", () => {
  const frame = labelFrame(measured())!;
  const html = renderToStaticMarkup(<PhysicalLabel frame={frame} template={defaultTemplate()} values={VALUES} fonts={FONTS}
    fontsReady mode="print" />);
  assert.match(html, /width="98mm" height="18mm"/);
  assert.match(html, /viewBox="0 0 98 18"/);
  assert.doesNotMatch(html, /data-guides|data-part=/);                         // no outline, line, band or regions
  assert.match(html, />MRP 1500\.00</);
  assert.match(html, />Pcs 1</);
  assert.match(html, /font-family="&quot;SilvixLabelSans&quot;"/);
  assert.doesNotMatch(html, /Arial|Helvetica|sans-serif/);                     // no generic fallback
  assert.match(html, /font-kerning:none/);
  assert.equal((html.match(/data-qr-modules="21"/g) ?? []).length, 1);
});

test("width check: the print window opens only when every text is drawn as wide as the font file says", () => {
  const fonts = FONTS.map((f) => ({ ...f, advances: Object.fromEntries([..."ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 ."].map((c) => [c, 500])) }));
  const t = defaultTemplate(), d = derive(measured())!, labels = [{ tag_number: "54644179", values: VALUES }];
  const exact = (template = t): DrawnLabel => Object.fromEntries((["shop_code", "product", "pcs", "tag_number", "subproduct", "mrp", "gross_wt"] as const).map((k) => {
    const f = template.fields[k], text = runText(f.caption, VALUES[k]!), w = textWidthMm(text, fonts[0], f.size_pt)!;
    return [k, { text, across_mm: f.rotation % 180 ? 2 : w, down_mm: f.rotation % 180 ? w : 2, length_mm: w, lines: 1 }];
  }));
  const check = (change: (x: DrawnLabel) => void, template = t) => {
    const x = exact(template);
    change(x);
    return widthProblems(template, d, fonts, labels, [x]).map((p) => `${p.field}: ${p.problem}`);
  };
  const widen = (k: "product" | "mrp", by: number) => (x: DrawnLabel) => { x[k]!.across_mm += by; x[k]!.length_mm += by; };
  assert.deepEqual(check(() => {}), []);
  near(toleranceMm(5), 0.1);                                                   // 0.1 mm, or 1 % when that is more
  near(toleranceMm(20), 0.2);
  assert.deepEqual(check(widen("product", 0.099)), []);
  for (const by of [0.11, -0.11, NaN]) assert.equal(check(widen("product", by)).length, 1, String(by));
  assert.deepEqual(check(widen("mrp", -0.5)), ["mrp: wrong width"]);
  assert.deepEqual(check((x) => { x.mrp!.lines = 2; }), ["mrp: drawn on 2 lines"]);
  assert.deepEqual(check((x) => { x.mrp!.length_mm += 0.2; }), ["mrp: measured differently in two ways"]);
  assert.deepEqual(check((x) => { delete x.pcs; x.shop_code!.text = "SM"; }), ["shop_code: not drawn as expected", "pcs: not drawn as expected"]);
  // A text set sideways is measured along its own direction, and compared with its own box
  const turned = defaultTemplate();
  Object.assign(turned.fields.product, { rotation: 90, y: 0, h: 100 });
  assert.deepEqual(check(() => {}, turned), []);
  const small = defaultTemplate();
  small.fields.product.w = 1;
  assert.deepEqual(check(() => {}, small), ["product: wider than its box"]);
  // Nothing measured, no regions, or a font without its measurements: never treated as right
  assert.equal(widthProblems(t, d, fonts, labels, []).length, 7);
  assert.equal(widthProblems(t, null, fonts, labels, [exact()]).length, 7);
  assert.equal(widthProblems(t, d, FONTS, labels, [exact()]).length, 7);
  // Every label of a batch is checked, not only the one shown
  const two = [...labels, { tag_number: "54644180", values: VALUES }], bad = exact();
  widen("product", 0.5)(bad);
  const [p, ...rest] = widthProblems(t, d, fonts, two, [exact(), bad]);
  assert.equal(rest.length, 0);
  assert.match(problemText(p), /^54644180, product: wrong width \(expected \d+\.\d\d mm, drawn \d+\.\d\d mm\)$/);
});

test("screen mode adds the stock guides and the zoom; without verified fonts no text is drawn", () => {
  const frame = labelFrame(measured())!;
  const html = renderToStaticMarkup(<PhysicalLabel frame={frame} template={defaultTemplate()} values={VALUES} fonts={FONTS}
    fontsReady={false} mode="screen" zoom={3} />);
  assert.match(html, /width="294mm" height="54mm"/);
  for (const part of ["body", "tail", "line", "band", "region-left", "region-right"]) assert.match(html, new RegExp(`data-part="${part}"`));
  assert.doesNotMatch(html, /<text/);
  assert.match(html, /data-font="unavailable"/);
});

test("an italic field has no bundled face: refused on screen, never substituted", () => {
  const t = defaultTemplate();
  t.fields.mrp.italic = true;
  const html = renderToStaticMarkup(<PhysicalLabel frame={labelFrame(measured())!} template={t} values={VALUES} fonts={FONTS}
    fontsReady mode="print" />);
  assert.doesNotMatch(html, /MRP 1500/);
});

// --- workflow ----------------------------------------------------------------------------------

test("preview URLs keep the selection order and parse back; bad selections are refused", () => {
  const url = previewUrl("labels", [7, 3, 7, 9], "/products/products/inventory");
  assert.equal(url, "/tag-print/preview?ids=7%2C3%2C9&from=%2Fproducts%2Fproducts%2Finventory");
  const sel = parseSelection(url.slice(url.indexOf("?")));
  assert.deepEqual([sel.kind, sel.ids, sel.from, sel.error], ["labels", [7, 3, 9], "/products/products/inventory", null]);
  assert.equal(parseSelection("?test=1").kind, "test");
  for (const bad of ["", "?ids=", "?ids=1,x", "?ids=1,1", "?ids=0"]) assert.ok(parseSelection(bad).error, bad);
  assert.ok(parseSelection(`?ids=${Array.from({ length: 201 }, (_, i) => i + 1).join(",")}`).error);
});

test("the environment signal comes from userAgentData; without it the server will refuse", () => {
  assert.deepEqual(JSON.parse(printEnvHeader({ userAgentData: { brands: [{ brand: "Google Chrome", version: "131" }], mobile: false } })),
    { brands: [{ brand: "Google Chrome", version: "131" }], mobile: false });
  assert.deepEqual(JSON.parse(printEnvHeader({})), { brands: [], mobile: null });
});

function prepared(over: Partial<PrintPreviewOut> = {}, readiness: Partial<PrintPreviewOut["readiness"]> = {}): PrintPreviewOut {
  return {
    kind: "labels", config_version: 4, config_sha256: "s", saved_at: "2026-12-18T00:00:00Z", config_schema: 2,
    shop: { shop_code: "SMJ" }, template: defaultTemplate(), physical: measured(), derived: null,
    readiness: { state: "REAL_PRINT_ALLOWED", configured: true, not_configured_reason: null, missing_fields: [], blockers: [],
      layout_issues: [], test_only_allowed: true, real_print_allowed: true, ...readiness },
    renderer: { renderer_version: CLIENT_RENDERER_VERSION, fonts: FONTS, metrics_sha256: "m", repertoire: "r",
      fit: { safety_margin: 0.05, line_factor: 1.2, disabled_features: [] }, qr: { quiet_zone_modules: 4, module_rounding: "whole_dots" },
      page: { default_basis: "tag", dpi: 203 }, bundled_families: ["sans"], font_errors: [], text_fit_validated: true },
    marking: null,
    items: [{ product_id: 3, tag_number: "1", printable: true, reason: null, would_be: "print", last_requested_at: null },
      { product_id: 9, tag_number: "2", printable: true, reason: null, would_be: "reprint", last_requested_at: null }],
    selected_count: 2, printable_count: 2,
    representative: { position: 1, product_id: 3, tag_number: "1", action: "print", values: VALUES, suppressed: {} },
    representative_fit: [], ...over,
  };
}
const OK = { fontsReady: true, framed: true, placed: true };

test("Print is offered only when the server's state, every item, the shape and the fonts allow it", () => {
  assert.deepEqual(printReadiness(prepared(), OK), { allowed: true, reasons: [] });
  const blocked = printReadiness(prepared({}, { state: "TEST_ONLY_ALLOWED", real_print_allowed: false,
    blockers: [{ code: "tag_print_physical_unaccepted", message: "P6 pending", real_print_only: true }] }), OK);
  assert.equal(blocked.allowed, false);
  assert.deepEqual(blocked.reasons, ["P6 pending"]);
  const test = printReadiness(prepared({ kind: "test", items: [] }, { state: "TEST_ONLY_ALLOWED", real_print_allowed: false,
    blockers: [{ code: "tag_print_physical_unaccepted", message: "P6 pending", real_print_only: true }] }), OK);
  assert.equal(test.allowed, true);                                       // TEST ONLY stays separate
  const refused = prepared();
  refused.items[1] = { ...refused.items[1], printable: false, reason: "sold" };
  assert.equal(printReadiness(refused, OK).allowed, false);                // no partial batch from here
  assert.equal(printReadiness(prepared(), { ...OK, fontsReady: false }).allowed, false);
  assert.equal(printReadiness(prepared(), { ...OK, placed: false }).allowed, false);
  const old = prepared();
  old.renderer = { ...old.renderer, renderer_version: CLIENT_RENDERER_VERSION + 1 };
  assert.equal(printReadiness(old, OK).allowed, false);
  assert.equal(printReadiness(prepared({}, { configured: false, not_configured_reason: "schema_1" }), OK).allowed, false);
});

test("a limited acceptance: pilot labels are announced, counted and never exceeded", () => {
  const pilot = (requested: number, status: PilotOut["status"] = "open"): PilotOut =>
    ({ acceptance_id: 1, limit: 20, requested, remaining: 20 - requested, status, unresolved_requests: [] });
  const page = (p: PilotOut | null) => prepared({}, { pilot: p, acceptance_scope: "limited" });
  assert.equal(printReadiness(page(pilot(18)), OK).allowed, true);              // 2 selected, 2 left
  const over = printReadiness(page(pilot(19)), OK);
  assert.equal(over.allowed, false);
  assert.match(over.reasons[0], /Only 1 of the 20 pilot labels is left/);
  const used = prepared({}, { pilot: pilot(20, "awaiting_inspection"), real_print_allowed: false,
    blockers: [{ code: "pilot_verification_pending", message: "Pilot used", real_print_only: true }] });
  assert.deepEqual(printReadiness(used, OK), { allowed: false, reasons: ["Pilot used"] });
  assert.equal(openPilot(page(pilot(20, "passed"))), null);
  assert.equal(printReadiness(page(pilot(20, "passed")), OK).allowed, true);
  assert.equal(openPilot({ ...page(pilot(20, "awaiting_inspection")), kind: "test" }), null);       // TEST ONLY never limited
  assert.equal(openPilot(prepared()), null);
});

test("captions and counts: one representative, N tags", () => {
  assert.equal(previewCaption(prepared()), "Previewing 1 of 2 tags");
  assert.equal(previewCaption(prepared({ selected_count: 1 })), "Previewing 1 of 1 tag");
  assert.equal(previewCaption(prepared({ representative: null })), "No printable tag among the 2 selected");
  assert.equal(previewCaption(prepared({ kind: "test" })), "Previewing the TEST ONLY label");
  assert.deepEqual(actionCounts(prepared()), { print: 1, reprint: 1, refused: 0 });
});

test("a preview of an older saved version or readiness state is flagged before Print", () => {
  const p = prepared();
  assert.equal(snapshotStale(p, undefined), null);                                     // not known yet: no claim
  assert.equal(snapshotStale(p, { config_version: 4, state: "REAL_PRINT_ALLOWED" }), null);
  assert.match(snapshotStale(p, { config_version: 5, state: "REAL_PRINT_ALLOWED" })!, /now version 5; this preview shows version 4/);
  assert.match(snapshotStale(p, { config_version: 4, state: "BLOCKED" })!, /now BLOCKED/);
});

test("after tagging: one question for all the new tags, in groups the preview accepts", () => {
  assert.deepEqual(printQuestion([7]), {
    title: "1 item is tagged", question: "Do you want to print this tag?", groups: [{ ids: [7], label: "Print tag" }],
  });
  const six = printQuestion([9, 4, 5, 6, 7, 8]);
  assert.equal(`${six.title}. ${six.question}`, "6 items are tagged. Do you want to print these 6 tags?");
  assert.deepEqual(six.groups, [{ ids: [9, 4, 5, 6, 7, 8], label: "Print 6 tags" }]);
  const ids = Array.from({ length: 450 }, (_, i) => i + 1);
  const many = printQuestion(ids);
  assert.deepEqual(many.groups.map((g) => g.label), ["Print tags 1 to 200", "Print tags 201 to 400", "Print tags 401 to 450"]);
  assert.deepEqual(many.groups.flatMap((g) => g.ids), ids);
  for (const g of many.groups) assert.equal(parseSelection(previewUrl("labels", g.ids).split("?")[1]).error, null);
});

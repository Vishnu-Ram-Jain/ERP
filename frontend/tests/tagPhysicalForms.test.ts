/** B2 / B3: the margins and printer forms change only their own block of the saved configuration. */
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  layoutChanged, layoutDraft, layoutProblems, printerMissing, printerProblems, refit, withLayout, withPrinter,
} from "../src/features/tagPrint/physicalForms.ts";
import { LAYOUT_KEYS, type PositionsOut, type TagPrintConfig } from "../src/features/tagPrint/types.ts";
import { defaultConfig } from "./tagPrintFixtures.ts";

const REASON = "keeps the print off the edge";
function saved(): TagPrintConfig {
  const cfg = defaultConfig();
  for (const k of LAYOUT_KEYS) {
    cfg.physical.layout[k] = { value_mm: 1, unit: "mm", kind: "layout_input", rationale: REASON, approval: "owner_approved",
      selected_by_user_id: 1, selected_at: "2026-12-20T00:00:00Z" };
  }
  return cfg;
}

test("margins: only the five choices change, and a changed one is a candidate again", () => {
  const cfg = saved();
  const before = JSON.stringify(cfg);
  const d = layoutDraft(cfg.physical);
  assert.deepEqual(layoutChanged(cfg.physical, d), []);
  d.margin_top_mm.value = 1.5;
  assert.deepEqual(layoutChanged(cfg.physical, d), ["margin_top_mm"]);
  const next = withLayout(cfg, d, false);
  assert.equal(next.physical.layout.margin_top_mm?.value_mm, 1.5);
  assert.equal(next.physical.layout.margin_top_mm?.approval, "candidate");
  assert.equal(next.physical.layout.margin_left_mm?.approval, "owner_approved");
  assert.deepEqual([next.template, next.shop, next.physical.geometry, next.physical.printer],
    [cfg.template, cfg.shop, cfg.physical.geometry, cfg.physical.printer]);
  assert.ok(LAYOUT_KEYS.every((k) => withLayout(cfg, d, true).physical.layout[k]?.approval === "owner_approved"));
  assert.equal(JSON.stringify(cfg), before);
});

test("margins: what cannot be saved is said before sending", () => {
  const d = layoutDraft(saved().physical);
  assert.deepEqual(layoutProblems(d), {});
  d.margin_left_mm.value = null;
  d.margin_right_mm.value = -1;
  d.margin_top_mm.value = 1.234;
  d.margin_bottom_mm.rationale = "  short  ";
  d.keepout_width_mm.value = 0;
  assert.deepEqual(Object.keys(layoutProblems(d)).sort(), [...LAYOUT_KEYS].sort());
  assert.equal(layoutProblems({ ...layoutDraft(saved().physical), margin_left_mm: { value: 0, rationale: REASON } }).margin_left_mm, undefined);
  assert.equal(Object.keys(layoutProblems(layoutDraft(defaultConfig().physical))).length, 5);       // nothing is guessed
});

test("new positions: a field that filled its position, or would stick out of it, fills the new one", () => {
  const box = { flag: "left" as const, x: 10, y: 10, w: 40, h: 40, rotation: 0 as const };
  const positions = (b: typeof box) => ({ slots: [{ number: 1, ...b, box: b }, { number: 2, ...b, box: { ...b, y: 55 } }] }) as unknown as PositionsOut;
  const cfg = saved();
  Object.assign(cfg.template.fields.shop_code, { slot: 1, ...box });                               // fills position 1
  Object.assign(cfg.template.fields.product, { slot: 2, ...box, y: 60, h: 20 });                   // smaller, inside position 2
  const moved = refit(cfg, positions(box), positions({ ...box, x: 12, w: 36 }));
  const f = moved.template.fields.shop_code;
  assert.deepEqual([f.x, f.y, f.w, f.h], [12, 10, 36, 40]);
  assert.deepEqual([cfg.template.fields.shop_code.x, cfg.template.fields.shop_code.w], [10, 40]);   // the saved one is untouched
});

test("printer: ranges, empty texts and what P6 still needs", () => {
  const cfg = saved();
  const p = { ...cfg.physical.printer };
  assert.deepEqual(printerProblems(p), {});
  assert.equal(printerMissing(p).length, 7);
  assert.deepEqual(Object.keys(printerProblems({ ...p, offset_x_mm: 5.01, offset_y_mm: 0.123, min_legible_pt: 0.5, min_qr_module_dots: 2.5,
    printer_serial: "x".repeat(65) })).sort(), ["min_legible_pt", "min_qr_module_dots", "offset_x_mm", "offset_y_mm", "printer_serial"]);
  const next = withPrinter(cfg, { ...p, printer_serial: "  SN-1 ", printer_firmware: "  " });
  assert.deepEqual([next.physical.printer.printer_serial, next.physical.printer.printer_firmware], ["SN-1", null]);
  assert.deepEqual([next.template, next.physical.geometry, next.physical.layout], [cfg.template, cfg.physical.geometry, cfg.physical.layout]);
  assert.deepEqual(printerMissing({ ...p, printer_model: "TVS LP 46 NEO", printer_serial: "S", printer_firmware: "F", media_detection: "gap",
    print_method: "direct_thermal", min_legible_pt: 5, min_qr_module_dots: 2 }), []);
});

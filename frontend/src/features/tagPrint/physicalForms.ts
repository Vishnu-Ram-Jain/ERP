/**
 * The margins (B2) and printer settings (B3) forms: pure functions, no React, no network.
 *
 * Both save a NEW configuration version made from the latest SAVED one with only their own block changed. The
 * tag's physical dimensions are never part of either form. The checks here mirror `physical_schema.py` for quick
 * feedback; the server validates again and decides.
 */
import { fillPosition, positionErrors, slotTable } from "./layoutPositions.ts";
import {
  FIELD_KEYS, LAYOUT_KEYS, type BoxField, type LayoutKey, type Physical, type PositionsOut, type PrinterSettings,
  type TagPrintConfig,
} from "./types.ts";

export const PRINTER_MODEL = "TVS LP 46 NEO";
export const RATIONALE_MIN = 10;
export const RATIONALE_MAX = 500;
export const OFFSET_MAX_MM = 5;
export const OWNER_PASSPHRASE_HEADER = "X-Tag-Owner-Passphrase";
export const OWNER_PASSPHRASE_MIN = 12;

/** Whether this page may send the owner passphrase: over HTTPS, or on the server computer itself. On plain HTTP anyone
 *  on the shop's network could read it. The server refuses it too, but by then it has already travelled. */
export const connectionIsPrivate = (scope: { isSecureContext?: boolean } = globalThis) => scope.isSecureContext === true;

const places = (v: number, n: number) => Math.abs(v * 10 ** n - Math.round(v * 10 ** n)) <= 1e-6;

// --- margins -------------------------------------------------------------------------------------
export interface LayoutRow { value: number | null; rationale: string }
export type LayoutDraft = Record<LayoutKey, LayoutRow>;

export function layoutDraft(p: Physical): LayoutDraft {
  return Object.fromEntries(LAYOUT_KEYS.map((k) => [k, { value: p.layout[k]?.value_mm ?? null, rationale: p.layout[k]?.rationale ?? "" }])) as LayoutDraft;
}

export function layoutProblems(d: LayoutDraft): Partial<Record<LayoutKey, string>> {
  const out: Partial<Record<LayoutKey, string>> = {};
  for (const k of LAYOUT_KEYS) {
    const { value, rationale } = d[k];
    const reason = rationale.trim().length;
    if (value === null || !Number.isFinite(value)) out[k] = "Enter a value in mm.";
    else if (value < 0 || (k === "keepout_width_mm" && value === 0)) out[k] = k === "keepout_width_mm" ? "Must be more than 0 mm." : "Cannot be negative.";
    else if (!places(value, 2)) out[k] = "At most 2 decimal places.";
    else if (reason < RATIONALE_MIN || reason > RATIONALE_MAX) out[k] = `Give a reason of ${RATIONALE_MIN} to ${RATIONALE_MAX} characters.`;
  }
  return out;
}

export function layoutChanged(p: Physical, d: LayoutDraft): LayoutKey[] {
  return LAYOUT_KEYS.filter((k) => d[k].value !== (p.layout[k]?.value_mm ?? null) || d[k].rationale.trim() !== (p.layout[k]?.rationale ?? ""));
}

/** `approve`: every choice becomes owner approved (the server asks for the owner's passphrase). Otherwise a
 *  changed choice is a candidate again and an unchanged one keeps its approval. */
export function withLayout(cfg: TagPrintConfig, d: LayoutDraft, approve: boolean): TagPrintConfig {
  const changed = new Set(layoutChanged(cfg.physical, d));
  const layout = Object.fromEntries(LAYOUT_KEYS.map((k) => {
    const approval = approve ? "owner_approved" : changed.has(k) ? "candidate" : cfg.physical.layout[k]?.approval ?? "candidate";
    return [k, { value_mm: d[k].value, unit: "mm", kind: "layout_input", rationale: d[k].rationale.trim(), approval,
      selected_by_user_id: null, selected_at: null }];
  })) as Physical["layout"];
  return { ...cfg, physical: { ...cfg.physical, layout } };
}

/** New margins move and resize the numbered positions. A field that filled its old position fills the new one,
 *  and a field that would now stick out of its position is made to fill it; others stay as they are. */
export function refit(cfg: TagPrintConfig, before: PositionsOut | null, after: PositionsOut): TagPrintConfig {
  const old = slotTable(before);
  const out = positionErrors(cfg.template, after);
  let next = cfg;
  for (const k of FIELD_KEYS) {
    const f = cfg.template.fields[k] as BoxField;
    const s = typeof f.slot === "number" ? old?.get(f.slot) : undefined;
    const filled = s !== undefined && (["x", "y", "w", "h"] as const).every((p) => f[p] === s.box[p]);
    if (filled || out[`template.fields.${k}.slot`]) next = fillPosition(next, k, after);
  }
  return next;
}

// --- printer -------------------------------------------------------------------------------------
export const MEDIA_DETECTION = { gap: "Labels with gaps", black_mark: "Black mark", continuous: "Continuous" } as const;
export const PRINT_METHOD = { direct_thermal: "Direct thermal (no ribbon)", thermal_transfer: "Thermal transfer (ribbon)" } as const;
export const PAGE_BASIS = { tag: "The tag", liner: "The full liner width" } as const;

const TEXTS = { printer_serial: "Serial number", printer_firmware: "Firmware version" } as const;

export function printerProblems(p: PrinterSettings): Partial<Record<keyof PrinterSettings, string>> {
  const out: Partial<Record<keyof PrinterSettings, string>> = {};
  for (const k of ["printer_serial", "printer_firmware"] as const) {
    if ((p[k] ?? "").trim().length > 64) out[k] = `${TEXTS[k]} can have at most 64 characters.`;
  }
  for (const k of ["offset_x_mm", "offset_y_mm"] as const) {
    const v = p[k] as number | null;
    if (v === null || !Number.isFinite(v)) out[k] = "Enter 0 for no offset.";
    else if (Math.abs(v) > OFFSET_MAX_MM) out[k] = `Must be between -${OFFSET_MAX_MM} and ${OFFSET_MAX_MM} mm.`;
    else if (!places(v, 2)) out[k] = "At most 2 decimal places.";
  }
  if (p.min_legible_pt !== null && !(p.min_legible_pt >= 1 && p.min_legible_pt <= 24 && places(p.min_legible_pt, 1))) {
    out.min_legible_pt = "Between 1 and 24 pt, at most 1 decimal place.";
  }
  if (p.min_qr_module_dots !== null && !(Number.isInteger(p.min_qr_module_dots) && p.min_qr_module_dots >= 1 && p.min_qr_module_dots <= 20)) {
    out.min_qr_module_dots = "A whole number from 1 to 20.";
  }
  return out;
}

export function withPrinter(cfg: TagPrintConfig, p: PrinterSettings): TagPrintConfig {
  const text = (v: string | null) => v?.trim() || null;
  return { ...cfg, physical: { ...cfg.physical,
    printer: { ...p, printer_serial: text(p.printer_serial), printer_firmware: text(p.printer_firmware) } } };
}

/** What P6 needs from the printer settings and is not saved yet (`p6._missing_evidence`, PT7 and PT8). */
export function printerMissing(p: PrinterSettings): string[] {
  const need: [keyof PrinterSettings, string][] = [
    ["printer_model", "model"], ["printer_serial", "serial number"], ["printer_firmware", "firmware version"],
    ["media_detection", "tag detection"], ["print_method", "print method"],
    ["min_legible_pt", "smallest readable text (test PT7)"], ["min_qr_module_dots", "smallest readable QR (test PT8)"]];
  return need.filter(([k]) => p[k] === null).map(([, label]) => label);
}

/**
 * The numbered field positions of the layout editor (P5). Pure: no React, no network.
 *
 * The positions themselves are computed by the SERVER from the saved safe regions
 * (`backend/app/modules/tag_print/slots.py`) and arrive as `positions.slots`; the browser never
 * derives them. Because the physical settings cannot be changed in the editor, the saved safe
 * regions are always the editor's.
 *
 * This module:
 * - assigns a field to a position (drag and drop or the position menu), swapping with the field
 *   already there when that field can take the vacated position;
 * - fills a position or moves and resizes a field within it;
 * - validates placement exactly as the server does at save time (same messages);
 * - checks what the editor shows in red, with the REAL advance widths of the bundled faces (the
 *   renderer manifest's `advances`, read on the server from the same pinned files): text overflow,
 *   text taller than its box, a QR Code too small for one printer dot per module, boxes in the
 *   keep-out band, and fields that overlap. Nothing is shrunk, clipped or hidden: a problem is
 *   shown, and the server refuses an overflowing print.
 */
import { boxRect, DOT_MM, PT_MM, QR_QUIET_ZONE_MODULES, rectH, rectW, runText, textAxes, type Derived, type Rect } from "./labelGeometry.ts";
import type { ManifestFont, RendererManifest } from "./printTypes.ts";
import {
  FIELD_KEYS, type BoxField, type FieldKey, type LabelValues, type PositionsOut, type SlotOut, type TagPrintConfig,
  type Template, type TextField,
} from "./types.ts";

const EPS = 1e-9;
export const QR_SLOT = 1;

export type Labels = Partial<Record<FieldKey, string>>;
const nameOf = (labels: Labels, k: FieldKey) => labels[k] ?? k;
const kindOf = (k: FieldKey): "qr" | "text" => (k === "qr_code" ? "qr" : "text");

export function slotTable(positions: PositionsOut | null | undefined): Map<number, SlotOut> | null {
  if (!positions?.slots) return null;
  return new Map(positions.slots.map((s) => [s.number, s]));
}

/** The switched-on field in each position (the first in catalogue order when several claim it). */
export function occupants(template: Template): Map<number, FieldKey> {
  const out = new Map<number, FieldKey>();
  for (const k of FIELD_KEYS) {
    const f = template.fields[k] as BoxField;
    if (f.enabled && typeof f.slot === "number" && !out.has(f.slot)) out.set(f.slot, k);
  }
  return out;
}

function place(cfg: TagPrintConfig, key: FieldKey, slot: SlotOut): TagPrintConfig {
  const field = { ...cfg.template.fields[key], flag: slot.flag, ...slot.box, slot: slot.number };
  return { ...cfg, template: { ...cfg.template, fields: { ...cfg.template.fields, [key]: field } } };
}

export type AssignResult = { cfg: TagPrintConfig; error: null; swapped: FieldKey | null } | { cfg: null; error: string; swapped: null };

/**
 * Put `key` in position `number`, filling it. A switched-on field already there moves to the
 * position `key` leaves (a swap) when it can; otherwise nothing changes and the reason is returned.
 * Captions, fonts, styles and visibility are never changed.
 */
export function assignToPosition(cfg: TagPrintConfig, key: FieldKey, number: number, positions: PositionsOut | null, labels: Labels = {}): AssignResult {
  const table = slotTable(positions);
  if (!table) return { cfg: null, error: "The numbered positions are not available until the safe margins and the keep-out are set.", swapped: null };
  const target = table.get(number);
  if (!target) return { cfg: null, error: `Position ${number} does not exist.`, swapped: null };
  if (target.kind !== kindOf(key)) {
    return { cfg: null, error: number === QR_SLOT ? `Position ${QR_SLOT} is for the QR Code only.` : `The QR Code can only be in position ${QR_SLOT}.`, swapped: null };
  }
  const current = (cfg.template.fields[key] as BoxField).slot;
  if (current === number) return { cfg: place(cfg, key, target), error: null, swapped: null };
  const other = occupants(cfg.template).get(number);
  let next = place(cfg, key, target);
  if (other && other !== key) {
    const back = typeof current === "number" ? table.get(current) : undefined;
    if (!back || back.kind !== kindOf(other)) {
      return { cfg: null, error: `Position ${number} holds ${nameOf(labels, other)}. Move it to a free position first.`, swapped: null };
    }
    next = place(next, other, back);
    return { cfg: next, error: null, swapped: other };
  }
  return { cfg: next, error: null, swapped: null };
}

/** Make the field fill its position again (after moving or resizing it within the position). */
export function fillPosition(cfg: TagPrintConfig, key: FieldKey, positions: PositionsOut | null): TagPrintConfig {
  const slot = (cfg.template.fields[key] as BoxField).slot;
  const s = typeof slot === "number" ? slotTable(positions)?.get(slot) : undefined;
  return s ? place(cfg, key, s) : cfg;
}

/** Restore Defaults (D4) in the numbered positions: the approved template with each field in its
 *  default position (`positions.default_slots`). Shop Code and the physical block are kept. */
export function defaultsInPositions(editor: TagPrintConfig, defaultTemplate: Template, positions: PositionsOut | null): TagPrintConfig {
  let cfg: TagPrintConfig = {
    schema: 2, template: JSON.parse(JSON.stringify(defaultTemplate)) as Template,
    shop: { ...editor.shop }, physical: JSON.parse(JSON.stringify(editor.physical)),
  };
  const table = slotTable(positions);
  if (!table || !positions) return cfg;
  for (const k of FIELD_KEYS) {
    const s = table.get(positions.default_slots[k]);
    if (s) cfg = place(cfg, k, s);
  }
  return cfg;
}

const inside = (b: BoxField, s: SlotOut) =>
  b.x >= s.box.x - EPS && b.y >= s.box.y - EPS && b.x + b.w <= s.box.x + s.box.w + EPS && b.y + b.h <= s.box.y + s.box.h + EPS;

/** Client mirror of the server's save-time placement errors (`slots.check`), same paths and words. */
export function positionErrors(template: Template, positions: PositionsOut | null, labels: Labels = {}): Record<string, string> {
  const errors: Record<string, string> = {};
  const table = slotTable(positions);
  const count = positions?.slots?.length ?? 9;
  const taken = new Map<number, FieldKey>();
  for (const k of FIELD_KEYS) {
    const b = template.fields[k] as BoxField;
    const n = b.slot;
    if (typeof n !== "number") continue;
    const path = `template.fields.${k}.slot`;
    const label = nameOf(labels, k);
    if (!(Number.isInteger(n) && n >= 1 && n <= count)) { errors[path] = `${label}: position ${n} does not exist (positions 1 to ${count}).`; continue; }
    const s = table?.get(n);
    const slotKind = n === QR_SLOT ? "qr" : "text";
    if (slotKind !== kindOf(k)) {
      errors[path] = n === QR_SLOT ? `${label}: position ${n} is for the QR Code only.` : `${label}: the QR Code can only be in position ${QR_SLOT}.`;
      continue;
    }
    if (s && b.flag !== s.flag) { errors[path] = `${label}: position ${n} is on the ${s.flag} flag, but the field is on the ${b.flag} flag.`; continue; }
    if (b.enabled) {
      const first = taken.get(n);
      if (first) { errors[path] = `${label} and ${nameOf(labels, first)} are both in position ${n}.`; continue; }
      taken.set(n, k);
    }
    if (s && !inside(b, s)) errors[path] = `${label}: the box must stay inside position ${n}.`;
  }
  return errors;
}

// ---------------------------------------------------------------------------------------------
// What the editor shows in red
// ---------------------------------------------------------------------------------------------
export interface FieldIssue {
  field: FieldKey;
  code: "label_content_overflow" | "text_box_too_small" | "qr_module_too_small" | "qr_not_square" | "box_in_keepout" | "fields_overlap"
    | "label_font_unavailable" | "label_unsupported_character" | "position_invalid";
  message: string;
  needed_mm?: number;
  available_mm?: number;
}

export function faceOf(fonts: ManifestFont[], f: Pick<TextField, "font" | "bold" | "italic">): ManifestFont | null {
  return fonts.find((x) => x.family_key === f.font && x.bold === f.bold && x.italic === f.italic) ?? null;
}

/** `renderer.width_mm`: the sum of the face's advances (no kerning), or null when the face or a
 *  glyph is not available. */
export function textWidthMm(text: string, face: ManifestFont | null, sizePt: number): number | null {
  if (!face?.advances) return null;
  let units = 0;
  for (const ch of text) {
    const a = face.advances[ch];
    if (a === undefined) return null;
    units += a;
  }
  return (units * sizePt * PT_MM) / face.units_per_em;
}

const overlaps = (a: Rect, b: Rect) => a.x0 < b.x1 - EPS && b.x0 < a.x1 - EPS && a.y0 < b.y1 - EPS && b.y0 < a.y1 - EPS;
const mm = (v: number) => `${Number(v.toFixed(2))} mm`;

/** Every problem of the drawn label, per field (empty = nothing found here; the server decides).
 *  `qrModules` is the module count of the QR symbol drawn for this label. */
export function labelIssues(
  template: Template, derived: Derived | null, values: LabelValues, manifest: RendererManifest | null | undefined,
  qrModules: number | null, positions: PositionsOut | null, labels: Labels = {},
): FieldIssue[] {
  if (!derived) return [];
  const out: FieldIssue[] = [];
  const margin = manifest?.fit.safety_margin ?? 0;
  const lineFactor = manifest?.fit.line_factor ?? 1;
  const fonts = manifest?.fonts ?? [];
  const drawn: { k: FieldKey; r: Rect }[] = [];
  for (const [path, message] of Object.entries(positionErrors(template, positions, labels))) {
    out.push({ field: path.split(".")[2] as FieldKey, code: "position_invalid", message });
  }
  for (const k of FIELD_KEYS) {
    const f = template.fields[k];
    if (!f.enabled) continue;
    const r = boxRect(derived.flags[f.flag], f);
    drawn.push({ k, r });                       // collisions: every switched-on field, as the server's gate
    if (typeof values[k] !== "string") continue;
    const label = nameOf(labels, k);
    if (derived.band && overlaps(r, derived.band)) {
      out.push({ field: k, code: "box_in_keepout", message: `${label} reaches into the keep-out band around the line.` });
    }
    if (k === "qr_code") {
      if (Math.abs(rectW(r) - rectH(r)) > DOT_MM + 1e-6) {
        out.push({ field: k, code: "qr_not_square", message: `${label}: the box (${mm(rectW(r))} x ${mm(rectH(r))}) is not square within one printer dot.` });
      }
      const side = Math.min(rectW(r), rectH(r));
      const n = qrModules ?? 21;
      if (Math.floor(side / (n + 2 * QR_QUIET_ZONE_MODULES) / DOT_MM + 1e-6) < 1) {
        out.push({ field: k, code: "qr_module_too_small", message: `${label}: the box is too small for one printer dot per QR module with the quiet zone.` });
      }
      continue;
    }
    const t = f as TextField;
    const text = runText(t.caption, values[k] as string);
    const face = faceOf(fonts, t);
    const { along, across } = textAxes(r, t.rotation);
    const height = t.size_pt * PT_MM * lineFactor;
    if (height > across + 1e-9) {
      out.push({ field: k, code: "text_box_too_small", needed_mm: height, available_mm: across,
        message: `${label}: ${t.size_pt} pt text needs ${mm(height)} of height; the box has ${mm(across)}.` });
    }
    if (!face?.advances) {
      out.push({ field: k, code: "label_font_unavailable", message: `${label}: the ${t.bold ? "bold " : ""}${t.italic ? "italic " : ""}${t.font} face is not bundled, so the text cannot be measured or printed.` });
      continue;
    }
    const raw = textWidthMm(text, face, t.size_pt);
    if (raw === null) {
      out.push({ field: k, code: "label_unsupported_character", message: `${label}: "${text}" has a character the label font does not have.` });
      continue;
    }
    const needed = raw * (1 + margin);
    if (needed > along + 1e-9) {
      out.push({ field: k, code: "label_content_overflow", needed_mm: needed, available_mm: along,
        message: `${label}: "${text}" needs ${mm(needed)}; the box is ${mm(along)} long. It is not shrunk or cut: change the field, its size or its position.` });
    }
  }
  drawn.forEach((a, i) => {
    for (const b of drawn.slice(i + 1)) {
      if (template.fields[a.k].flag === template.fields[b.k].flag && overlaps(a.r, b.r)) {
        const message = `${nameOf(labels, a.k)} and ${nameOf(labels, b.k)} overlap.`;
        out.push({ field: a.k, code: "fields_overlap", message }, { field: b.k, code: "fields_overlap", message });
      }
    }
  });
  return out;
}

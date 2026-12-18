/**
 * Physical label geometry in millimetres (P5, renderer version 2). Pure: no DOM, no React.
 *
 * Mirrors the server (`backend/app/modules/tag_print/geometry.py`): `derive` is `geometry.derive`
 * and `boxRect` is `geometry.box_rect`, so a field box drawn here is the box the server checks.
 * Every number comes from the SAVED configuration (`physical.geometry` measurements and the
 * owner-selected `physical.layout` inputs). Nothing is defaulted: a missing value gives `null`,
 * and the caller shows what is missing instead of drawing a guessed shape.
 *
 * Coordinates: x across the print head, y in the feed direction, origin at the top-left of the
 * page. Body coordinates (as on the server) have their origin at the body's top-left corner.
 */
import type { BoxField, Geometry, LayoutKey, Measurement, Physical, Rotation } from "./types.ts";

export const DOT_MM = 25.4 / 203;            // one printer dot at 203 dpi (TVS LP 46 NEO)
export const PT_MM = 25.4 / 72;
export const QR_QUIET_ZONE_MODULES = 4;     // renderer manifest `qr.quiet_zone_modules`
const EPS = 1e-6;

export interface Rect { x0: number; x1: number; y0: number; y1: number }
export const rectW = (r: Rect) => r.x1 - r.x0;
export const rectH = (r: Rect) => r.y1 - r.y0;

/** `geometry.val`: a value, or a range's upper bound (`upper`) / lower bound. */
export function val(m: Measurement | null | undefined, upper = true): number | null {
  if (!m) return null;
  if (m.value_mm !== null && m.value_mm !== undefined) return m.value_mm;
  if (m.value_range_mm) return upper ? m.value_range_mm[1] : m.value_range_mm[0];
  return null;
}

export function lay(p: Physical, key: LayoutKey): number | null {
  const v = p.layout[key];
  return v ? v.value_mm : null;
}

export interface Derived {
  body: Rect;
  band: Rect | null;
  flags: { left: Rect; right: Rect };
}

function bandWidth(p: Physical): number | null {
  const k = lay(p, "keepout_width_mm");
  if (p.geometry.split_kind === "fold" || p.geometry.split_kind === "unknown_line") return k;
  return k ?? 0;
}

/** `geometry.derive` (body coordinates). `null` when a measurement or a layout input is missing. */
export function derive(p: Physical): Derived | null {
  const g = p.geometry;
  const bw = val(g.body_width_mm), bh = val(g.body_height_mm), split = val(g.flag_split_mm);
  if (bw === null || bh === null || split === null || g.split_kind === null) return null;
  const ml = lay(p, "margin_left_mm"), mr = lay(p, "margin_right_mm");
  const mt = lay(p, "margin_top_mm"), mb = lay(p, "margin_bottom_mm");
  const band = bandWidth(p);
  if (ml === null || mr === null || mt === null || mb === null || band === null) return null;
  const y0 = mt, y1 = bh - mb;
  return {
    body: { x0: 0, x1: bw, y0: 0, y1: bh },
    band: band > 0 ? { x0: split - band / 2, x1: split + band / 2, y0: 0, y1: bh } : null,
    flags: {
      left: { x0: ml, x1: split - band / 2, y0, y1 },
      right: { x0: split + band / 2, x1: bw - mr, y0, y1 },
    },
  };
}

/** `geometry.box_rect`: a field box (percent of its flag) in body coordinates. */
export function boxRect(flag: Rect, box: Pick<BoxField, "x" | "y" | "w" | "h">): Rect {
  const fw = rectW(flag), fh = rectH(flag);
  return {
    x0: flag.x0 + (fw * box.x) / 100, x1: flag.x0 + (fw * (box.x + box.w)) / 100,
    y0: flag.y0 + (fh * box.y) / 100, y1: flag.y0 + (fh * (box.y + box.h)) / 100,
  };
}

/** (length along the text run, height across it) for a rotation: `geometry.text_length_mm`. */
export function textAxes(r: Rect, rotation: Rotation): { along: number; across: number } {
  return rotation === 0 || rotation === 180 ? { along: rectW(r), across: rectH(r) } : { along: rectH(r), across: rectW(r) };
}

// ---------------------------------------------------------------------------------------------
// The die-cut tag: body, tail and the unidentified line, placed on the page
// ---------------------------------------------------------------------------------------------
export interface TagShape {
  /** The complete die-cut tag's extent (tag width across the head x tag height in the feed). */
  tagW: number;
  tagH: number;
  /** The body's top-left corner, relative to the tag's top-left corner. */
  bodyX: number;
  bodyY: number;
  bodyW: number;
  bodyH: number;
  /** The tail rectangle relative to the tag's top-left corner, or null when there is no tail. */
  tail: Rect | null;
  /** Corner radius drawn (a range's upper bound, as the server's fit check uses). */
  cornerR: number;
  /** The line's position from the body's left edge (the flag split), and what it is recorded as. */
  splitX: number;
  splitKind: string;
  linerW: number | null;
  bodyOffsetX: number | null;
}

/** Keys the drawing needs, in the order they are reported when missing. */
export const SHAPE_KEYS = ["tag_width_mm", "tag_height_mm", "body_width_mm", "body_height_mm", "flag_split_mm",
  "split_kind", "tail_direction"] as const;

export function missingShapeKeys(g: Geometry): string[] {
  const out: string[] = SHAPE_KEYS.filter((k) => (k === "split_kind" || k === "tail_direction" ? g[k] === null : val(g[k]) === null));
  if (g.tail_direction && g.tail_direction !== "none") {
    if (val(g.tail_length_mm) === null) out.push("tail_length_mm");
    if (val(g.tail_width_mm) === null) out.push("tail_width_mm");
    if (g.tail_alignment === null) out.push("tail_alignment");
    else if (g.tail_alignment !== "centred" && val(g.tail_offset_mm) === null) out.push("tail_offset_mm");
  }
  return out;
}

export function tagShape(g: Geometry): TagShape | null {
  if (missingShapeKeys(g).length) return null;
  const tagW = val(g.tag_width_mm)!, tagH = val(g.tag_height_mm)!;
  const bodyW = val(g.body_width_mm)!, bodyH = val(g.body_height_mm)!;
  const dir = g.tail_direction!;
  let bodyX = 0, bodyY = 0, tail: Rect | null = null;
  if (dir !== "none") {
    const tl = val(g.tail_length_mm)!, tw = val(g.tail_width_mm)!;
    const horizontal = dir === "+x" || dir === "-x";
    const cross = horizontal ? bodyH : bodyW;
    const off = g.tail_alignment === "centred" ? (cross - tw) / 2 : val(g.tail_offset_mm)!;
    if (dir === "+x") tail = { x0: bodyW, x1: bodyW + tl, y0: off, y1: off + tw };
    if (dir === "-x") { bodyX = tagW - bodyW; tail = { x0: bodyX - tl, x1: bodyX, y0: off, y1: off + tw }; }
    if (dir === "+y") tail = { x0: off, x1: off + tw, y0: bodyH, y1: bodyH + tl };
    if (dir === "-y") { bodyY = tagH - bodyH; tail = { x0: off, x1: off + tw, y0: bodyY - tl, y1: bodyY }; }
  }
  return {
    tagW, tagH, bodyX, bodyY, bodyW, bodyH, tail, cornerR: val(g.corner_radius_mm) ?? 0,
    splitX: val(g.flag_split_mm)!, splitKind: g.split_kind!, linerW: val(g.liner_width_mm),
    bodyOffsetX: val(g.body_offset_x_mm),
  };
}

// ---------------------------------------------------------------------------------------------
// The printed page
// ---------------------------------------------------------------------------------------------
export interface PageLayout {
  basis: "tag" | "liner";
  /** True when the printer block leaves page_basis unset and the renderer's default applies. */
  basisDefaulted: boolean;
  pageW: number;
  pageH: number;
  /** Where the tag's top-left corner sits on the page, printer offsets included. */
  tagX: number;
  tagY: number;
  rotation: 0 | 180;
}

/** One page per label: the tag (default) or the full liner width across the head; the feed
 *  height is the tag height. Printer offsets shift the content; 180 deg turns it. `null` when the
 *  liner basis is chosen but the liner width or body offset is missing. */
export function pageLayout(p: Physical, shape: TagShape, defaultBasis: "tag" | "liner" = "tag"): PageLayout | null {
  const chosen = p.printer.page_basis as "tag" | "liner" | null;
  const basis = chosen ?? defaultBasis;
  const ox = p.printer.offset_x_mm ?? 0, oy = p.printer.offset_y_mm ?? 0;
  const rotation = p.printer.print_rotation_deg === 180 ? 180 : 0;
  if (basis === "liner") {
    if (shape.linerW === null || shape.bodyOffsetX === null) return null;
    return { basis, basisDefaulted: chosen === null, pageW: shape.linerW, pageH: shape.tagH,
      tagX: shape.bodyOffsetX + ox, tagY: oy, rotation };
  }
  return { basis, basisDefaulted: chosen === null, pageW: shape.tagW, pageH: shape.tagH, tagX: ox, tagY: oy, rotation };
}

// ---------------------------------------------------------------------------------------------
// QR modules
// ---------------------------------------------------------------------------------------------
export interface QrPlacement {
  /** Module size rounded DOWN to whole printer dots (manifest `module_rounding: whole_dots`). */
  moduleMm: number;
  dots: number;
  /** Side of the drawn symbol (modules only; the quiet zone is the space around it). */
  sideMm: number;
  x0: number;
  y0: number;
}

/** Centre an N-module symbol in a square box with a 4-module quiet zone. `null` when even one dot
 *  per module does not fit (the server refuses that layout as `qr_module_too_small` when set). */
export function qrPlacement(box: Rect, modules: number): QrPlacement | null {
  const side = Math.min(rectW(box), rectH(box));
  const raw = side / (modules + 2 * QR_QUIET_ZONE_MODULES);
  const dots = Math.floor(raw / DOT_MM + EPS);
  if (dots < 1) return null;
  const moduleMm = dots * DOT_MM;
  const sideMm = modules * moduleMm;
  return { moduleMm, dots, sideMm, x0: (box.x0 + box.x1 - sideMm) / 2, y0: (box.y0 + box.y1 - sideMm) / 2 };
}

/** The text a text field draws: `"{caption} {value}"`, caption omitted when blank (`renderer.run_text`). */
export function runText(caption: string, value: string): string {
  const c = caption.trim();
  return c ? `${c} ${value}` : value;
}

/** Baseline offset from the box centre, in mm, that centres the face's ascender-to-descender
 *  extent vertically (font units from the manifest). */
export function baselineOffsetMm(sizePt: number, ascender: number, descender: number, unitsPerEm: number): number {
  return ((ascender + descender) / 2 / unitsPerEm) * sizePt * PT_MM;
}

export function fmtMm(v: number): string {
  return `${Number(v.toFixed(2))} mm`;
}

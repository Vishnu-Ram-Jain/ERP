/**
 * The one Tag Print label renderer (P5). Draws the two flags and, for every switched-on field
 * that has a value in `values`, its box. It renders ONLY the strings it is given: it never
 * reads a price, formats MRP or builds a value; a field absent from `values` draws nothing
 * (no caption, no box), exactly like a suppressed field on a printed label.
 *
 * Increment 1 renders the SCHEMATIC used by the configuration preview: two equal flags at a
 * fixed aspect, not to scale. The physical tag layout (P0) is not confirmed, so no millimetre
 * geometry is drawn or implied, and the schematic is never evidence of physical fit (D7).
 * Text is one line, clipped to its box: no wrap, no ellipsis, no automatic shrinking.
 */
import type { CSSProperties } from "react";
import { QRCode } from "antd";
import { FIELD_KEYS, type BoxField, type FieldKey, type LabelValues, type QrField, type Template, type TextField } from "./types.ts";

/** Generic families for the schematic only. The printed font is the bundled font chosen
 *  under O-2 (an implementation prerequisite for printing, B-10), not these. */
export const SCHEMATIC_FONT: Record<TextField["font"], string> = {
  sans: "Arial, Helvetica, sans-serif",
  serif: "\"Times New Roman\", Times, serif",
  mono: "\"Courier New\", Courier, monospace",
};

/** Schematic text scale: font sizes are drawn relative to the flag height as if the flag were
 *  this many points tall. A drawing convention only, not a label dimension. */
export const SCHEMATIC_FLAG_HEIGHT_PT = 40;
/** Schematic flag aspect (width / height). A drawing convention only, not a label dimension. */
export const SCHEMATIC_FLAG_ASPECT = 2;

export interface TagLabelProps {
  template: Template;
  values: LabelValues;
  /** The TEST ONLY marking from a test-label response; drawn on each flag, independent of the
   *  fields. Never passed for an inventory label. */
  marking?: string | null;
  /** Schematic width of one flag in CSS pixels. */
  flagWidthPx?: number;
  selected?: FieldKey | null;
  onSelect?: (key: FieldKey) => void;
}

/** The text a text field shows: `"{caption} {value}"`, caption omitted when blank. */
export function fieldText(caption: string, value: string): string {
  const c = caption.trim();
  return c ? `${c} ${value}` : value;
}

/** The fields that draw a box: switched on in the template AND present in `values`. */
export function drawnFields(template: Template, values: LabelValues): FieldKey[] {
  return FIELD_KEYS.filter((k) => template.fields[k].enabled && typeof values[k] === "string");
}

function boxStyle(f: BoxField): CSSProperties {
  return { position: "absolute", left: `${f.x}%`, top: `${f.y}%`, width: `${f.w}%`, height: `${f.h}%`, overflow: "hidden" };
}

/** Width and height of the content box after rotation (90/270 swap the axes). */
function rotatedSize(f: BoxField, flagW: number, flagH: number) {
  const w = (f.w / 100) * flagW;
  const h = (f.h / 100) * flagH;
  return f.rotation === 90 || f.rotation === 270 ? { w: h, h: w, boxW: w, boxH: h } : { w, h, boxW: w, boxH: h };
}

function Field({ k, f, value, flagW, flagH, selected, onSelect }: {
  k: FieldKey; f: BoxField; value: string; flagW: number; flagH: number;
  selected: boolean; onSelect?: (key: FieldKey) => void;
}) {
  const { w, h, boxW, boxH } = rotatedSize(f, flagW, flagH);
  const inner: CSSProperties = {
    position: "absolute", left: (boxW - w) / 2, top: (boxH - h) / 2, width: w, height: h,
    transform: f.rotation ? `rotate(${f.rotation}deg)` : undefined, transformOrigin: "50% 50%",
    display: "flex", alignItems: "center", overflow: "hidden",
  };
  let content;
  if (k === "qr_code") {
    const q = f as QrField;
    const side = Math.max(8, Math.floor(Math.min(w, h)));
    content = (
      <div style={{ ...inner, justifyContent: "center" }}>
        <QRCode value={value} type="svg" size={side} errorLevel={q.error_level} bordered={false} style={{ padding: 0 }} />
      </div>
    );
  } else {
    const t = f as TextField;
    const pxPerPt = flagH / SCHEMATIC_FLAG_HEIGHT_PT;
    content = (
      <div style={{ ...inner, justifyContent: t.align === "center" ? "center" : t.align === "right" ? "flex-end" : "flex-start" }}>
        <span
          className="tl-run"
          style={{
            fontFamily: SCHEMATIC_FONT[t.font], fontSize: t.size_pt * pxPerPt, lineHeight: 1,
            fontWeight: t.bold ? 700 : 400, fontStyle: t.italic ? "italic" : "normal",
            whiteSpace: "pre", color: "#000",
          }}
        >
          {fieldText(t.caption, value)}
        </span>
      </div>
    );
  }
  return (
    <div
      data-field={k}
      role={onSelect ? "button" : undefined}
      tabIndex={onSelect ? 0 : undefined}
      onClick={onSelect ? () => onSelect(k) : undefined}
      onKeyDown={onSelect ? (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSelect(k); } } : undefined}
      style={{
        ...boxStyle(f), cursor: onSelect ? "pointer" : undefined,
        outline: selected ? "2px solid #1677ff" : onSelect ? "1px dashed rgba(22,119,255,0.35)" : undefined,
        outlineOffset: -1,
      }}
    >
      {content}
    </div>
  );
}

export function TagLabel({ template, values, marking, flagWidthPx = 260, selected, onSelect }: TagLabelProps) {
  const flagW = flagWidthPx;
  const flagH = flagWidthPx / SCHEMATIC_FLAG_ASPECT;
  const drawn = drawnFields(template, values);
  const flag = (side: "left" | "right") => (
    <div
      data-flag={side}
      style={{ position: "relative", width: flagW, height: flagH, background: "#fff", border: "1px solid #94a3b8", flex: "0 0 auto" }}
    >
      {drawn.filter((k) => template.fields[k].flag === side).map((k) => (
        <Field key={k} k={k} f={template.fields[k]} value={values[k] as string} flagW={flagW} flagH={flagH}
          selected={selected === k} onSelect={onSelect} />
      ))}
      {marking ? (
        <div
          data-marking="true"
          style={{
            position: "absolute", left: 0, right: 0, bottom: 0, height: "22%", display: "flex", alignItems: "center",
            justifyContent: "center", background: "rgba(0,0,0,0.85)", color: "#fff", fontWeight: 700,
            fontFamily: SCHEMATIC_FONT.sans, fontSize: flagH * 0.14, letterSpacing: 1, pointerEvents: "none",
          }}
        >
          {marking}
        </div>
      ) : null}
    </div>
  );
  return (
    <div className="tag-label" style={{ display: "inline-flex", gap: 6, alignItems: "flex-start" }}>
      {flag("left")}
      {flag("right")}
    </div>
  );
}

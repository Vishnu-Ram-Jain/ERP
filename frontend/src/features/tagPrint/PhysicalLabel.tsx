/**
 * The ONE physical label renderer (P5, renderer version 3): used by the configuration preview and
 * its layout editor, the Tag Print Preview, TEST ONLY labels and the printed pages alike.
 *
 * Draws one label page as SVG in millimetres (user unit = 1 mm) from the SAVED configuration:
 * the die-cut body and tail with their recorded dimensions, the unidentified line at the flag
 * split and its no-print band, the owner-selected safe regions, and every switched-on field that
 * has a value. Text uses only the bundled label font (`SilvixLabel*`, no generic fallback), with
 * kerning, ligatures and contextual features switched off, at the configured point size: no
 * wrapping, no shrinking, no ellipsis. Overflow is not hidden: the server's content-fit result is
 * shown on screen, and the server refuses an overflowing batch.
 *
 * `mode="print"` draws the printed content only (text, QR, TEST ONLY marking) on a page of the
 * physical size; `mode="screen"` adds the stock outline, liner, line, band and regions as guides,
 * shows problems in red (`failures` / `issueFields`: overflowing text is drawn in full, never
 * shrunk or cut) and can carry an editing overlay in body coordinates (the layout editor's
 * numbered positions). Overlays and highlights are never part of the printed page.
 */
import type { ReactNode, Ref, SVGProps } from "react";
import { QrCode, QrSegment, Ecc } from "@rc-component/qrcode/es/libs/qrcodegen.js";
import {
  baselineOffsetMm, boxRect, derive, pageLayout, PT_MM, qrPlacement, rectH, rectW, runText, tagShape,
  textAxes, type Derived, type PageLayout, type Rect, type TagShape,
} from "./labelGeometry.ts";
import type { FitFailure, ManifestFont } from "./printTypes.ts";
import {
  FIELD_KEYS, type FieldKey, type LabelValues, type Physical, type PositionsOut, type QrField, type Template, type TextField,
} from "./types.ts";

const ECC = { L: Ecc.LOW, M: Ecc.MEDIUM, Q: Ecc.QUARTILE, H: Ecc.HIGH } as const;
export const LABEL_TEXT_STYLE = {
  fontKerning: "none",
  fontVariantLigatures: "none",
  fontFeatureSettings: '"kern" 0, "liga" 0, "clig" 0, "calt" 0, "dlig" 0',
  letterSpacing: 0,
  wordSpacing: 0,
  textRendering: "optimizeSpeed",
  whiteSpace: "pre",
} as const;

export function faceFor(fonts: ManifestFont[], f: Pick<TextField, "font" | "bold" | "italic">): ManifestFont | null {
  return fonts.find((x) => x.family_key === f.font && x.bold === f.bold && x.italic === f.italic) ?? null;
}

export function qrModules(value: string, level: QrField["error_level"]): boolean[][] {
  return QrCode.encodeSegments(QrSegment.makeSegments(value), ECC[level]).getModules();
}

/** Everything the label needs that does not depend on the item: computed once per batch. */
export interface LabelFrame {
  shape: TagShape;
  page: PageLayout;
  derived: Derived | null;
}

export function labelFrame(physical: Physical, defaultBasis: "tag" | "liner" = "tag"): LabelFrame | null {
  const shape = tagShape(physical.geometry);
  if (!shape) return null;
  const page = pageLayout(physical, shape, defaultBasis);
  if (!page) return null;
  return { shape, page, derived: derive(physical) };
}

export interface PhysicalLabelProps {
  frame: LabelFrame;
  template: Template;
  values: LabelValues;
  fonts: ManifestFont[];
  /** Draw text only when the bundled fonts are verified and loaded. */
  fontsReady: boolean;
  marking?: string | null;
  mode: "screen" | "print";
  /** Screen only: uniform magnification of the physical size (1 = true size). */
  zoom?: number;
  /** Screen only: fields the server reported as not fitting, highlighted. */
  failures?: FitFailure[] | null;
  /** Screen only: further fields to highlight in red (the editor's own checks). */
  issueFields?: ReadonlySet<FieldKey> | null;
  /** Screen only: drawn above the fields, in body coordinates (mm). */
  overlay?: ReactNode;
  /** Screen only: scale to the container's width instead of the physical size times `zoom`. */
  fitWidth?: boolean;
  svgRef?: Ref<SVGSVGElement>;
  /** The saved version's numbered positions: the TEST ONLY marking goes in the positions that
   *  print nothing, so it never covers the QR Code or a field. */
  positions?: PositionsOut | null;
  svgProps?: Omit<SVGProps<SVGSVGElement>, "ref" | "viewBox" | "width" | "height">;
}

/** The body's top-left corner on the page (mm), and whether the content is turned 180 degrees. */
export function bodyOrigin(frame: LabelFrame): { x: number; y: number; rotated: boolean; pageW: number; pageH: number } {
  const { page, shape } = frame;
  return { x: page.tagX + shape.bodyX, y: page.tagY + shape.bodyY, rotated: page.rotation === 180, pageW: page.pageW, pageH: page.pageH };
}

/** A point in the SVG's page coordinates -> body coordinates (undoing a 180 degree turn). */
export function pageToBody(frame: LabelFrame, px: number, py: number): { x: number; y: number } {
  const o = bodyOrigin(frame);
  const x = o.rotated ? o.pageW - px : px, y = o.rotated ? o.pageH - py : py;
  return { x: x - o.x, y: y - o.y };
}

function QrBox({ rect, value, level, screen }: { rect: Rect; value: string; level: QrField["error_level"]; screen: boolean }) {
  const modules = qrModules(value, level);
  const place = qrPlacement(rect, modules.length);
  if (!place) {
    return screen ? <rect x={rect.x0} y={rect.y0} width={rectW(rect)} height={rectH(rect)} fill="rgba(220,38,38,0.15)" stroke="#dc2626" strokeWidth={0.15} data-qr="too-small" /> : null;
  }
  let d = "";
  modules.forEach((row, y) => row.forEach((on, x) => {
    if (on) d += `M${place.x0 + x * place.moduleMm} ${place.y0 + y * place.moduleMm}h${place.moduleMm}v${place.moduleMm}h${-place.moduleMm}z`;
  }));
  return <path d={d} fill="#000" shapeRendering="crispEdges" data-qr-modules={modules.length} data-qr-dots={place.dots} />;
}

function TextBox({ k, rect, f, value, face, fontsReady, screen, failed }: {
  k: FieldKey; rect: Rect; f: TextField; value: string; face: ManifestFont | null; fontsReady: boolean;
  screen: boolean; failed: boolean;
}) {
  const { along } = textAxes(rect, f.rotation);
  const cx = (rect.x0 + rect.x1) / 2, cy = (rect.y0 + rect.y1) / 2;
  const guide = screen ? (
    <rect x={rect.x0} y={rect.y0} width={rectW(rect)} height={rectH(rect)} fill={failed ? "rgba(220,38,38,0.12)" : "none"}
      stroke={failed ? "#dc2626" : "rgba(22,119,255,0.45)"} strokeWidth={failed ? 0.2 : 0.08} strokeDasharray={failed ? undefined : "0.6 0.4"}
      data-problem={failed ? "true" : undefined} />
  ) : null;
  if (!face || !fontsReady) {
    return <g data-field={k} data-font="unavailable">{screen ? <rect x={rect.x0} y={rect.y0} width={rectW(rect)} height={rectH(rect)} fill="rgba(220,38,38,0.12)" stroke="#dc2626" strokeWidth={0.2} /> : null}</g>;
  }
  const size = f.size_pt * PT_MM;
  const x = f.align === "center" ? 0 : f.align === "right" ? along / 2 : -along / 2;
  const anchor = f.align === "center" ? "middle" : f.align === "right" ? "end" : "start";
  return (
    <g data-field={k}>
      {guide}
      <g transform={`translate(${cx} ${cy}) rotate(${f.rotation})`}>
        <text x={x} y={baselineOffsetMm(f.size_pt, face.ascender, face.descender, face.units_per_em)} textAnchor={anchor}
          fontFamily={`"${face.css_family}"`} fontSize={size} fontWeight={face.css_weight} fontStyle={face.css_style}
          fill={screen && failed ? "#b91c1c" : "#000"} xmlSpace="preserve" style={LABEL_TEXT_STYLE}>
          {runText(f.caption, value)}
        </text>
      </g>
    </g>
  );
}

/** Where the TEST ONLY marking is drawn (body coordinates). With numbered positions: every text
 *  position that prints nothing on this label (every field of a test label already reads TEST ONLY).
 *  Without positions (a layout placed freely, before the editor): a bar along the bottom of each flag. */
export function markingAreas(derived: Derived, template: Template, values: LabelValues, positions?: PositionsOut | null): Rect[] {
  if (positions?.slots) {
    return positions.slots.filter((s) => s.kind === "text" && !FIELD_KEYS.some((k) =>
      template.fields[k].enabled && template.fields[k].slot === s.number && typeof values[k] === "string"))
      .map((s) => boxRect(derived.flags[s.flag], s.box));
  }
  return (["left", "right"] as const).map((side) => {
    const fl = derived.flags[side];
    const h = rectH(fl) * 0.22;
    return { x0: fl.x0, x1: fl.x1, y0: fl.y1 - h, y1: fl.y1 };
  });
}

/** One label page. Width and height are physical: `${mm * zoom}mm`. */
export function PhysicalLabel({
  frame, template, values, fonts, fontsReady, marking, mode, zoom = 1, failures, issueFields, overlay, fitWidth, svgRef, svgProps, positions,
}: PhysicalLabelProps) {
  const { shape, page, derived } = frame;
  const screen = mode === "screen";
  const failedFields = new Set<FieldKey>([...(failures ?? []).map((x) => x.field), ...(screen && issueFields ? issueFields : [])]);
  const bx = page.tagX + shape.bodyX, by = page.tagY + shape.bodyY;          // body origin on the page
  const r = Math.min(shape.cornerR, shape.bodyW / 2, shape.bodyH / 2);
  const markFace = fonts.find((x) => x.family_key === "sans" && x.bold && !x.italic) ?? null;
  const content = (
    <g transform={page.rotation === 180 ? `rotate(180 ${page.pageW / 2} ${page.pageH / 2})` : undefined}>
      {screen ? (
        <g data-guides="stock">
          {shape.tail ? (
            <rect x={page.tagX + shape.tail.x0} y={page.tagY + shape.tail.y0} width={rectW(shape.tail)} height={rectH(shape.tail)}
              rx={Math.min(rectW(shape.tail), rectH(shape.tail)) / 2} fill="#fff" stroke="#64748b" strokeWidth={0.12} data-part="tail" />
          ) : null}
          <rect x={bx} y={by} width={shape.bodyW} height={shape.bodyH} rx={r} fill="#fff" stroke="#64748b" strokeWidth={0.12} data-part="body" />
          {derived?.band ? (
            <rect x={bx + derived.band.x0} y={by} width={rectW(derived.band)} height={shape.bodyH}
              fill="url(#tp-hatch)" stroke="none" data-part="band" />
          ) : null}
          <line x1={bx + shape.splitX} x2={bx + shape.splitX} y1={by} y2={by + shape.bodyH} stroke="#dc2626"
            strokeWidth={0.12} strokeDasharray="0.8 0.5" data-part="line" />
          {derived ? (["left", "right"] as const).map((s) => (
            <rect key={s} x={bx + derived.flags[s].x0} y={by + derived.flags[s].y0} width={rectW(derived.flags[s])}
              height={rectH(derived.flags[s])} fill="none" stroke="#16a34a" strokeWidth={0.08} strokeDasharray="0.3 0.3" data-part={`region-${s}`} />
          )) : null}
        </g>
      ) : null}
      {derived ? (
        <g transform={`translate(${bx} ${by})`} lang="en">
          {FIELD_KEYS.filter((k) => template.fields[k].enabled && typeof values[k] === "string").map((k) => {
            const f = template.fields[k];
            const rect = boxRect(derived.flags[f.flag], f);
            if (k === "qr_code") {
              return (
                <g key={k} data-field={k}>
                  <QrBox rect={rect} value={values[k] as string} level={(f as QrField).error_level} screen={screen} />
                  {screen && failedFields.has(k) ? <rect x={rect.x0} y={rect.y0} width={rectW(rect)} height={rectH(rect)} fill="rgba(220,38,38,0.12)" stroke="#dc2626" strokeWidth={0.2} data-problem="true" /> : null}
                </g>
              );
            }
            const t = f as TextField;
            return <TextBox key={k} k={k} rect={rect} f={t} value={values[k] as string} face={faceFor(fonts, t)}
              fontsReady={fontsReady} screen={screen} failed={failedFields.has(k)} />;
          })}
          {marking ? markingAreas(derived, template, values, positions).map((a) => {
            const h = rectH(a);
            return (
              <g key={`${a.x0}-${a.y0}`} data-marking="true">
                <rect x={a.x0} y={a.y0} width={rectW(a)} height={h} fill="#000" />
                {markFace && fontsReady ? (
                  <text x={(a.x0 + a.x1) / 2} y={a.y1 - h / 2 + baselineOffsetMm(h * 0.7 / PT_MM, markFace.ascender, markFace.descender, markFace.units_per_em)}
                    textAnchor="middle" fontFamily={`"${markFace.css_family}"`} fontWeight={markFace.css_weight}
                    fontSize={h * 0.7} fill="#fff" style={LABEL_TEXT_STYLE}>{marking}</text>
                ) : null}
              </g>
            );
          }) : null}
          {screen && overlay ? <g data-overlay="editor">{overlay}</g> : null}
        </g>
      ) : null}
    </g>
  );
  return (
    <svg className="tp-label" xmlns="http://www.w3.org/2000/svg" viewBox={`0 0 ${page.pageW} ${page.pageH}`} ref={svgRef} {...(screen ? svgProps : {})}
      width={screen && fitWidth ? "100%" : `${page.pageW * (screen ? zoom : 1)}mm`}
      height={screen && fitWidth ? undefined : `${page.pageH * (screen ? zoom : 1)}mm`}
      style={{ display: "block", background: screen ? (page.basis === "liner" ? "#e5e7eb" : "transparent") : "#fff", overflow: "visible",
        ...(screen && fitWidth ? { aspectRatio: `${page.pageW} / ${page.pageH}` } : {}), ...(screen ? svgProps?.style : {}) }}
      data-page={`${page.pageW}x${page.pageH}`} lang="en">
      {screen ? (
        <defs>
          <pattern id="tp-hatch" width={0.8} height={0.8} patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <rect width={0.8} height={0.8} fill="rgba(220,38,38,0.08)" />
            <line x1={0} y1={0} x2={0} y2={0.8} stroke="rgba(220,38,38,0.45)" strokeWidth={0.15} />
          </pattern>
        </defs>
      ) : null}
      {content}
    </svg>
  );
}

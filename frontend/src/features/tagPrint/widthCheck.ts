/**
 * The last check before the print window opens (P0 V2 15.2, B5): did this browser really draw every text as wide as
 * the font file says? A replaced font, a browser change or a wrapped line shows up here, before a label is used.
 *
 * It measures the labels that are about to be printed, at their true size, and draws nothing itself. It is detection
 * only: the server's content-fit check (`renderer.content_fit`) stays the rule that refuses a batch.
 */
import { boxRect, runText, textAxes, type Derived } from "./labelGeometry.ts";
import { faceOf, textWidthMm } from "./layoutPositions.ts";
import type { ManifestFont } from "./printTypes.ts";
import { FIELD_KEYS, type FieldKey, type LabelValues, type Template, type TextField } from "./types.ts";

const PX_MM = 25.4 / 96;                       // CSS px, whatever the browser zoom
const AGREE_MM = 0.5 * PX_MM;                  // the two ways of measuring one text
export const toleranceMm = (predicted: number) => Math.max(0.1, predicted * 0.01);

export interface DrawnRun {
  text: string;
  /** The text's own rectangle across and down the page, not its box. */
  across_mm: number;
  down_mm: number;
  /** The browser's own text length: a cross-check. */
  length_mm: number;
  lines: number;
}
/** One entry per printed page. */
export type DrawnLabel = Partial<Record<FieldKey, DrawnRun>>;

export interface WidthProblem {
  tag_number: string;
  field: FieldKey;
  problem: string;
  predicted_mm: number | null;
  drawn_mm: number | null;
}

/** Measures the hidden print pages. They are laid out, still invisible, only while this runs. */
export function measureDrawn(root: HTMLElement | null): DrawnLabel[] {
  if (!root) return [];
  const before = root.style.cssText;
  root.style.cssText = "display: block; position: fixed; left: 0; top: 0; visibility: hidden;";
  try {
    return [...root.querySelectorAll(".tp-print-page")].map((page) => {
      const out: DrawnLabel = {};
      page.querySelectorAll<SVGGElement>("g[data-field]").forEach((g) => {
        const text = g.querySelector("text"), node = text?.firstChild;
        if (!text || !node) return;
        const range = document.createRange();
        range.selectNodeContents(node);
        const box = range.getBoundingClientRect();
        out[g.dataset.field as FieldKey] = { text: text.textContent ?? "", across_mm: box.width * PX_MM, down_mm: box.height * PX_MM,
          length_mm: text.getComputedTextLength(), lines: range.getClientRects().length };     // SVG unit = 1 mm
      });
      return out;
    });
  } finally {
    root.style.cssText = before;
  }
}

/** Every text that was not drawn as predicted (empty = the print window may open). Anything unknown is a problem. */
export function widthProblems(
  template: Template, derived: Derived | null, fonts: ManifestFont[],
  labels: { tag_number: string; values: LabelValues }[], drawn: DrawnLabel[],
): WidthProblem[] {
  return labels.flatMap(({ tag_number, values }, i) => FIELD_KEYS.flatMap((field): WidthProblem[] => {
    const value = values[field];
    if (field === "qr_code" || !template.fields[field].enabled || typeof value !== "string") return [];
    const f = template.fields[field] as TextField;
    const text = runText(f.caption, value);
    const predicted = textWidthMm(text, faceOf(fonts, f), f.size_pt);
    const run = drawn[i]?.[field];
    const sideways = f.rotation === 90 || f.rotation === 270;
    const width = run ? (sideways ? run.down_mm : run.across_mm) : null;
    const fail = (problem: string) => [{ tag_number, field, problem, predicted_mm: predicted, drawn_mm: width }];
    if (!run || width === null || run.text !== text) return fail("not drawn as expected");
    if (predicted === null || !derived) return fail("cannot be checked");
    if (run.lines !== 1) return fail(`drawn on ${run.lines} lines`);
    if (!(Math.abs(width - run.length_mm) <= AGREE_MM)) return fail("measured differently in two ways");
    if (!(Math.abs(width - predicted) <= toleranceMm(predicted))) return fail("wrong width");
    if (width > textAxes(boxRect(derived.flags[f.flag], f), f.rotation).along + 1e-6) return fail("wider than its box");
    return [];
  }));
}

const mm = (v: number | null) => (v === null ? "unknown" : `${v.toFixed(2)} mm`);

export function problemText(p: WidthProblem): string {
  return `${p.tag_number}, ${p.field.replace(/_/g, " ")}: ${p.problem} (expected ${mm(p.predicted_mm)}, drawn ${mm(p.drawn_mm)})`;
}

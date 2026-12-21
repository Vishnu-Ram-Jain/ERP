/**
 * The numbered, draggable field-position editor (P5). Draws the EDITOR's template on the saved tag
 * stock with the one shared renderer (`PhysicalLabel`), and on top, in editing view only:
 *
 * - every numbered position (server: `slots.py`) with its number always visible: occupied
 *   positions in blue, free positions dashed green;
 * - a drag handle over every switched-on field: drag it onto another position to move it there
 *   (the field already there swaps into the vacated position when it can); a click selects it;
 * - fields with a problem (overflow, text taller than its box, collisions, keep-out, placement) in
 *   red. Text is drawn in full: never shrunk, cut or hidden.
 *
 * The final render view shows the tag exactly as the shared renderer draws it for printing, with
 * the stock outline only. Nothing here can change the tag's physical geometry.
 */
import { useRef, useState, type CSSProperties, type PointerEvent as ReactPointerEvent, type ReactNode } from "react";
import type { LabelFrame } from "./PhysicalLabel.tsx";
import { pageToBody, PhysicalLabel } from "./PhysicalLabel.tsx";
import { boxRect, rectH, rectW, type Rect } from "./labelGeometry.ts";
import { occupants, type FieldIssue, type Labels } from "./layoutPositions.ts";
import type { ManifestFont } from "./printTypes.ts";
import { FIELD_KEYS, type FieldKey, type LabelValues, type PositionsOut, type SlotOut, type Template } from "./types.ts";

export type EditorView = "edit" | "final";

export interface LayoutEditorProps {
  frame: LabelFrame;
  template: Template;
  values: LabelValues;
  fonts: ManifestFont[];
  fontsReady: boolean;
  positions: PositionsOut | null;
  labels: Labels;
  issues: FieldIssue[];
  view: EditorView;
  selected: FieldKey | null;
  onSelect: (k: FieldKey | null) => void;
  /** A field was dropped on a position. */
  onAssign: (k: FieldKey, position: number) => void;
}

const BLUE = "#1d4ed8", GREEN = "#15803d", ORANGE = "#ea580c", PURPLE = "#7c3aed";

function Badge({ s, occupied }: { s: SlotOut; occupied: boolean }) {
  const size = Math.min(1.7, rectH(s.rect) * 0.6);
  const x = s.rect.x1 - size - 0.12, y = s.rect.y0 + 0.12;
  return (
    <g data-position-badge={s.number} pointerEvents="none">
      <rect x={x} y={y} width={size} height={size} rx={size * 0.25} fill={occupied ? BLUE : "#fff"} stroke={occupied ? BLUE : GREEN} strokeWidth={0.1} />
      <text x={x + size / 2} y={y + size * 0.74} textAnchor="middle" fontSize={size * 0.72} fontWeight={700}
        fontFamily="Arial, sans-serif" fill={occupied ? "#fff" : GREEN}>{s.number}</text>
    </g>
  );
}

interface Drag { key: FieldKey; startX: number; startY: number; dx: number; dy: number; moved: boolean; box: Rect; target: number | null; pointerId: number }

export function LayoutEditor({
  frame, template, values, fonts, fontsReady, positions, labels, issues, view, selected, onSelect, onAssign,
}: LayoutEditorProps) {
  const svg = useRef<SVGSVGElement | null>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
  const derived = frame.derived;
  const slots = positions?.slots ?? null;
  const occ = occupants(template);
  const problem = new Set(issues.map((i) => i.field));
  const editing = view === "edit";

  function bodyPoint(e: ReactPointerEvent): { x: number; y: number } | null {
    const el = svg.current;
    const m = el?.getScreenCTM();
    if (!el || !m) return null;
    const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(m.inverse());
    return pageToBody(frame, p.x, p.y);
  }
  const slotAt = (x: number, y: number) =>
    slots?.find((s) => x >= s.rect.x0 && x <= s.rect.x1 && y >= s.rect.y0 && y <= s.rect.y1) ?? null;

  function down(e: ReactPointerEvent<SVGSVGElement>) {
    if (!editing || !derived) return;
    const handle = (e.target as Element).closest("[data-drag-field]");
    if (!handle) { onSelect(null); return; }
    const key = handle.getAttribute("data-drag-field") as FieldKey;
    const p = bodyPoint(e);
    if (!p) return;
    e.currentTarget.setPointerCapture?.(e.pointerId);
    const f = template.fields[key];
    setDrag({ key, startX: p.x, startY: p.y, dx: 0, dy: 0, moved: false, box: boxRect(derived.flags[f.flag], f), target: f.slot ?? null, pointerId: e.pointerId });
  }
  function move(e: ReactPointerEvent<SVGSVGElement>) {
    if (!drag) return;
    const p = bodyPoint(e);
    if (!p) return;
    const dx = p.x - drag.startX, dy = p.y - drag.startY;
    const moved = drag.moved || Math.hypot(dx, dy) > 0.6;
    setDrag({ ...drag, dx, dy, moved, target: slotAt(p.x, p.y)?.number ?? null });
  }
  function up(e: ReactPointerEvent<SVGSVGElement>) {
    if (!drag) return;
    e.currentTarget.releasePointerCapture?.(drag.pointerId);
    const d = drag;
    setDrag(null);
    if (!d.moved) { onSelect(d.key); return; }
    onSelect(d.key);
    if (d.target !== null && d.target !== template.fields[d.key].slot) onAssign(d.key, d.target);
  }

  const kindOk = (k: FieldKey, s: SlotOut) => s.kind === (k === "qr_code" ? "qr" : "text");

  const overlay = editing && derived ? (
    <>
      {slots?.map((s) => {
        const occupied = occ.has(s.number);
        const isTarget = drag?.moved && drag.target === s.number;
        const bad = isTarget && !kindOk(drag.key, s);
        return (
          <rect key={`slot-${s.number}`} x={s.rect.x0} y={s.rect.y0} width={rectW(s.rect)} height={rectH(s.rect)}
            fill={isTarget ? (bad ? "rgba(220,38,38,0.15)" : "rgba(234,88,12,0.12)") : occupied ? "none" : "rgba(21,128,61,0.06)"}
            stroke={isTarget ? (bad ? "#dc2626" : ORANGE) : occupied ? BLUE : GREEN}
            strokeWidth={isTarget ? 0.22 : 0.07} strokeDasharray={occupied || isTarget ? undefined : "0.5 0.35"}
            pointerEvents="none" data-position={s.number} data-occupied={occupied ? occ.get(s.number) : "free"} />
        );
      })}
      {FIELD_KEYS.filter((k) => template.fields[k].enabled).map((k) => {
        const f = template.fields[k];
        const r = boxRect(derived.flags[f.flag], f);
        const sel = selected === k;
        return (
          <rect key={`h-${k}`} x={r.x0} y={r.y0} width={rectW(r)} height={rectH(r)} data-drag-field={k}
            fill="rgba(0,0,0,0.001)" stroke={problem.has(k) ? "#dc2626" : sel ? PURPLE : "none"} strokeWidth={sel ? 0.22 : 0.18}
            style={{ cursor: drag?.key === k ? "grabbing" : "grab" }}>
            <title>{`${labels[k] ?? k}${typeof f.slot === "number" ? ` (position ${f.slot})` : " (placed freely)"}: drag to another position`}</title>
          </rect>
        );
      })}
      {slots?.map((s) => <Badge key={`b-${s.number}`} s={s} occupied={occ.has(s.number)} />)}
      {drag?.moved ? (
        <rect x={drag.box.x0 + drag.dx} y={drag.box.y0 + drag.dy} width={rectW(drag.box)} height={rectH(drag.box)}
          fill="rgba(124,58,237,0.18)" stroke={PURPLE} strokeWidth={0.15} strokeDasharray="0.4 0.25" pointerEvents="none" data-drag-ghost={drag.key} />
      ) : null}
    </>
  ) : null;

  return (
    <div style={{ touchAction: "none", userSelect: "none" }} data-layout-editor={view}>
      <PhysicalLabel frame={frame} template={template} values={values} fonts={fonts} fontsReady={fontsReady}
        mode="screen" fitWidth issueFields={problem} overlay={overlay} svgRef={svg}
        svgProps={editing ? { onPointerDown: down, onPointerMove: move, onPointerUp: up, onPointerCancel: () => setDrag(null) } : undefined} />
    </div>
  );
}

/** Read-only numbered positions (the Tag Print Preview's "Show numbered positions"): the same
 *  outlines and numbers as the editor, without drag handles. Body coordinates. */
export function PositionsOverlay({ positions, template }: { positions: PositionsOut | null; template: Template }) {
  const occ = occupants(template);
  return (
    <>
      {positions?.slots?.map((s) => (
        <rect key={`slot-${s.number}`} x={s.rect.x0} y={s.rect.y0} width={rectW(s.rect)} height={rectH(s.rect)}
          fill={occ.has(s.number) ? "none" : "rgba(21,128,61,0.06)"} stroke={occ.has(s.number) ? BLUE : GREEN}
          strokeWidth={0.07} strokeDasharray={occ.has(s.number) ? undefined : "0.5 0.35"} pointerEvents="none"
          data-position={s.number} data-occupied={occ.get(s.number) ?? "free"} />
      ))}
      {positions?.slots?.map((s) => <Badge key={`b-${s.number}`} s={s} occupied={occ.has(s.number)} />)}
    </>
  );
}

/** The legend under the editor. */
export function LayoutLegend({ view }: { view: EditorView }) {
  const item = (swatch: ReactNode, text: string) => (
    <span style={{ display: "inline-flex", alignItems: "center", gap: 6, marginRight: 16, fontSize: 12, color: "#475569" }}>{swatch}{text}</span>
  );
  const box = (style: CSSProperties) => <span style={{ width: 16, height: 11, display: "inline-block", ...style }} />;
  return (
    <div style={{ marginTop: 6 }}>
      {view === "edit" ? (
        <>
          {item(box({ border: `2px solid ${BLUE}` }), "occupied position (number in blue)")}
          {item(box({ border: `1px dashed ${GREEN}`, background: "rgba(21,128,61,0.08)" }), "free position")}
          {item(box({ border: "2px solid #dc2626", background: "rgba(220,38,38,0.12)" }), "problem: overflow, collision, placement")}
          {item(box({ border: `2px solid ${PURPLE}` }), "selected field")}
        </>
      ) : null}
      {item(box({ background: "repeating-linear-gradient(45deg, rgba(220,38,38,0.45) 0 1px, rgba(220,38,38,0.08) 1px 4px)" }), "keep-out band: no printing near the line")}
      {item(box({ borderLeft: "2px dashed #dc2626" }), "unidentified line (nature not assumed)")}
      {item(box({ border: "1px dashed #16a34a" }), "safe printable region")}
    </div>
  );
}

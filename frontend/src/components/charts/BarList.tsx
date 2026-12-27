/**
 * Horizontal bars with a label and a figure (ERP-DEV-098): for comparing a few groups. A negative
 * value (an adjustment) is drawn in gold, so a list can add up to its total.
 */
import type { ReactNode } from "react";
import { BRAND } from "@/theme";

export interface BarRow { key: string; label: string; value: number; figure: ReactNode; note?: ReactNode }

export function BarList({ rows, empty = "Nothing in this period" }: { rows: BarRow[]; empty?: string }) {
  if (rows.length === 0) return <div style={{ color: "#64748b", fontSize: 13 }}>{empty}</div>;
  const max = Math.max(...rows.map((r) => Math.abs(r.value)), 1);
  return (
    <div role="list">
      {rows.map((r) => (
        <div role="listitem" key={r.key}
          style={{ display: "grid", gridTemplateColumns: "minmax(90px, 160px) minmax(0, 1fr) auto", gap: 8, alignItems: "center", margin: "6px 0", fontSize: 13 }}>
          <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={r.label}>{r.label}</span>
          <span style={{ background: "rgba(14,122,86,0.10)", borderRadius: 6, height: 14, overflow: "hidden" }} aria-hidden>
            <span style={{ display: "block", height: "100%", borderRadius: 6, width: `${(Math.abs(r.value) / max) * 100}%`,
              background: r.value < 0 ? BRAND.gold : BRAND.primary }} />
          </span>
          <span style={{ textAlign: "right", whiteSpace: "nowrap" }}>{r.figure}{r.note && <> {r.note}</>}</span>
        </div>
      ))}
    </div>
  );
}

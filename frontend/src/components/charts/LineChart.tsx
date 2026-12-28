/**
 * A small line chart (ERP-DEV-098), drawn as SVG like the Dashboard's rate line: no chart library.
 * A null point is a gap (no record), never a zero. Series share the x axis by index.
 */
import { useState } from "react";
import { BRAND } from "@/theme";

const W = 600;
const MUTED = "#64748b";
const GRID = "#E2E8F0";

export interface LineSeries { points: (number | null)[]; color?: string; dashed?: boolean; label: string }

export function LineChart({ series, firstLabel, lastLabel, describe, ariaLabel, height = 180 }: {
  series: LineSeries[];
  firstLabel: string;
  lastLabel: string;
  /** The readout under the chart for the pointed-at index. */
  describe: (i: number) => string;
  ariaLabel: string;
  height?: number;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const n = Math.max(...series.map((s) => s.points.length), 1);
  const values = series.flatMap((s) => s.points.filter((v): v is number => v !== null));
  const hi = Math.max(...values, 1);
  const top = 12, bottom = height - 22, left = 8, right = W - 8;
  const x = (i: number) => (n === 1 ? (left + right) / 2 : left + ((right - left) * i) / (n - 1));
  const y = (v: number) => bottom - ((bottom - top) * v) / hi;
  const runs = (pts: (number | null)[]) => {
    const out: string[][] = [];
    let cur: string[] = [];
    pts.forEach((v, i) => {
      if (v === null) { if (cur.length) out.push(cur); cur = []; } else cur.push(`${x(i)},${y(v)}`);
    });
    if (cur.length) out.push(cur);
    return out;
  };
  const main = series[series.length - 1];
  return (
    <div>
      <svg viewBox={`0 0 ${W} ${height}`} width="100%" role="img" aria-label={ariaLabel}>
        <line x1={left} x2={right} y1={bottom} y2={bottom} stroke={GRID} />
        {series.map((s) => runs(s.points).map((run, k) => run.length === 1
          ? <circle key={`${s.label}-${k}`} cx={run[0].split(",")[0]} cy={run[0].split(",")[1]} r={3} fill={s.color ?? BRAND.primary} />
          : <polyline key={`${s.label}-${k}`} points={run.join(" ")} fill="none" stroke={s.color ?? BRAND.primary}
            strokeWidth={2} strokeLinejoin="round" strokeDasharray={s.dashed ? "5 4" : undefined} />))}
        {Array.from({ length: n }, (_, i) => (
          <rect key={i} x={x(i) - (right - left) / n / 2} y={top} width={(right - left) / n} height={bottom - top}
            fill="transparent" onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)} />
        ))}
        {hover !== null && main.points[hover] != null && (
          <circle cx={x(hover)} cy={y(main.points[hover]!)} r={4} fill={main.color ?? BRAND.primary} stroke="#fff" strokeWidth={2} pointerEvents="none" />
        )}
        <text x={left} y={height - 6} fontSize={11} fill={MUTED}>{firstLabel}</text>
        <text x={right} y={height - 6} fontSize={11} fill={MUTED} textAnchor="end">{lastLabel}</text>
      </svg>
      <div style={{ fontSize: 12, color: MUTED, minHeight: 18 }}>
        {hover !== null ? describe(hover) : "Point at the chart for a day's figures."}
      </div>
    </div>
  );
}

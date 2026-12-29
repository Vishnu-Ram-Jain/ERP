import type { ReactNode } from "react";
import { BRAND } from "@/theme";

export interface SummaryItem {
  label: string;
  /** After the label, for example a tooltip. */
  extra?: ReactNode;
  value: ReactNode;
  tone?: "default" | "gold" | "emerald";
}

/**
 * Compact premium summary strip used across list pages (Purchase, Inventory, Stock…).
 * Ivory surface, emerald title accent, restrained gold divider — dense, not decorative.
 */
export function SummaryStrip({ title, items }: { title?: string; items: SummaryItem[] }) {
  return (
    <div
      style={{
        marginTop: 12,
        display: "flex",
        alignItems: "stretch",
        flexWrap: "wrap",
        gap: 0,
        background: BRAND.surface,
        border: `1px solid ${BRAND.border}`,
        borderLeft: `3px solid ${BRAND.primary}`,
        borderRadius: 10,
        overflow: "hidden",
      }}
    >
      {title && (
        <div
          style={{
            display: "flex",
            alignItems: "center",
            padding: "10px 16px",
            fontWeight: 600,
            color: BRAND.ink,
            borderRight: `1px solid ${BRAND.border}`,
            whiteSpace: "nowrap",
          }}
        >
          {title}
        </div>
      )}
      <div style={{ display: "flex", flexWrap: "wrap", flex: 1 }}>
        {items.map((it, i) => (
          <div
            key={it.label}
            style={{
              padding: "8px 18px",
              minWidth: 120,
              borderRight: i < items.length - 1 ? `1px solid ${BRAND.border}` : "none",
            }}
          >
            <div style={{ fontSize: 11, letterSpacing: 0.3, textTransform: "uppercase", color: "#7C8A83" }}>
              {it.label} {it.extra}
            </div>
            <div
              style={{
                fontSize: 16,
                fontWeight: 700,
                lineHeight: 1.3,
                color: it.tone === "gold" ? "#A9822F" : it.tone === "emerald" ? BRAND.primary : BRAND.ink,
              }}
            >
              {it.value}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

import { Badge, Skeleton, Tooltip } from "antd";
import { useLiveRates } from "@/features/metal-rates/api";

/**
 * Compact "live silver rate" chip for the header.
 * Shows the highest-fineness Silver rate set for today (or a hint if unset).
 */
export function LiveRateWidget() {
  const { data, isLoading } = useLiveRates();

  if (isLoading) {
    return <Skeleton.Button active size="small" style={{ width: 150 }} />;
  }

  const priced = (data ?? []).filter((r) => r.rate_per_gram !== null);
  const silver =
    priced.find((r) => r.group_name === "Silver") ?? priced[0] ?? null;

  const today = new Date().toLocaleDateString("en-IN", {
    day: "numeric",
    month: "short",
  });

  if (!silver) {
    return (
      <Tooltip title="No rate set for today yet">
        <span
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 8,
            padding: "4px 12px",
            borderRadius: 999,
            background: "#fff7ed",
            border: "1px solid #fed7aa",
            color: "#c2410c",
            fontSize: 13,
            fontWeight: 500,
          }}
        >
          Rate not set · {today}
        </span>
      </Tooltip>
    );
  }

  return (
    <Tooltip
      title={`${silver.group_name} ${silver.purity_label} — per gram, today`}
    >
      <span
        style={{
          display: "inline-flex",
          alignItems: "center",
          gap: 10,
          padding: "4px 14px",
          borderRadius: 999,
          background: "#f0fdfa",
          border: "1px solid #99f6e4",
          fontSize: 13,
        }}
      >
        <Badge status="processing" color="#0d9488" />
        <span style={{ fontWeight: 600, color: "#0f766e" }}>LIVE</span>
        <span style={{ color: "#475569" }}>
          {silver.group_name} {silver.purity_label}
        </span>
        <span style={{ fontWeight: 700, color: "#0f172a" }}>
          ₹{Number(silver.rate_per_gram).toLocaleString("en-IN")}
        </span>
        <span style={{ color: "#94a3b8" }}>/gm</span>
      </span>
    </Tooltip>
  );
}

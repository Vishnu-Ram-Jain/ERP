import { Badge, Skeleton, Tooltip } from "antd";
import { Link } from "react-router-dom";
import { useAuth } from "@/core/auth";
import { RATE_READ_PERMS, SILVER_RATE_PATH, useLiveRates } from "@/features/metal-rates/api";

/**
 * Compact "live silver rate" chip for the header.
 * Shows today's entered 99.9 silver rate (all other purities are calculated from it),
 * or a hint if it is not set yet. Not shown to a user without rate access.
 * "Rate not set" links to the Silver Rate screen (Phase 3, item 1).
 */
export function LiveRateWidget({ compact = false }: { compact?: boolean }) {
  const { can } = useAuth();
  const canReadRates = can(...RATE_READ_PERMS);
  const { data, isLoading } = useLiveRates({ enabled: canReadRates });

  if (!canReadRates) return null;

  if (isLoading) {
    return <Skeleton.Button active size="small" style={{ width: compact ? 90 : 150 }} />;
  }

  const silver = (data ?? []).find((r) => r.is_base && r.rate_per_gram !== null) ?? null;

  const today = new Date().toLocaleDateString("en-IN", {
    day: "numeric",
    month: "short",
  });

  if (!silver) {
    return (
      <Tooltip title="Today's 99.9 silver rate is not set yet. Click to open Silver Rate.">
        <Link
          to={SILVER_RATE_PATH}
          aria-label="Rate not set. Open Silver Rate"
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
          {compact ? "Rate not set" : `Rate not set · ${today}`}
        </Link>
      </Tooltip>
    );
  }

  return (
    <Tooltip
      title={`${silver.group_name} ${silver.purity_label} — entered rate per gram, today. Other purities are calculated from it.`}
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
        {!compact && <span style={{ fontWeight: 600, color: "#0f766e" }}>LIVE</span>}
        {!compact && (
          <span style={{ color: "#475569" }}>
            {silver.group_name} {silver.purity_label}
          </span>
        )}
        <span style={{ fontWeight: 700, color: "#0f172a" }}>
          ₹{Number(silver.rate_per_gram).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
        </span>
        <span style={{ color: "#94a3b8" }}>/gm</span>
      </span>
    </Tooltip>
  );
}

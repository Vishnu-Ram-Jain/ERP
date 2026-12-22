/**
 * The typed Purity box (owner 2026-12-22, item 5), shared by Product Orders, Order Tagging and
 * Non-Tag Entry: a number box, matched to the active purity of the product type
 * (features/products/purityMatch.ts). It reports the matched purity id, or null.
 */
import { useEffect, useMemo, useState } from "react";
import { Input, Typography } from "antd";
import { usePurities } from "@/features/products/api";
import { matchPurity, purityText } from "@/features/products/purityMatch";

export function PurityInput({ value, onChange, productTypeId, disabled, style, onError, ariaLabel = "Purity" }: {
  value?: number | null;
  onChange?: (id: number | null) => void;
  productTypeId: number | null | undefined;
  disabled?: boolean;
  style?: React.CSSProperties;
  /** Told the current problem ("" when none), so a form can refuse to save. */
  onError?: (msg: string) => void;
  ariaLabel?: string;
}) {
  const rows = usePurities().data ?? [];
  const [text, setText] = useState("");
  const [keepId] = useState<number | null | undefined>(value);
  // Show the stored purity once the list is loaded (and when the value changes from outside).
  useEffect(() => {
    if (!rows.length) return;
    const shown = matchPurity(rows, productTypeId, text, keepId);
    const shownId = shown && "row" in shown ? shown.row.id : null;
    if ((value ?? null) !== shownId) setText(purityText(rows, value));
  }, [rows.length, value]); // eslint-disable-line react-hooks/exhaustive-deps
  const m = useMemo(() => matchPurity(rows, productTypeId, text, keepId), [rows, productTypeId, text, keepId]);
  const error = m && "error" in m ? m.error : "";
  useEffect(() => {
    const id = m && "row" in m ? m.row.id : null;
    if ((value ?? null) !== id && rows.length) onChange?.(id);
    onError?.(error);
  }, [m]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div style={style}>
      <Input inputMode="decimal" aria-label={ariaLabel} disabled={disabled} placeholder="e.g. 92.5" suffix="%"
        status={error ? "error" : undefined} value={text} onChange={(e) => setText(e.target.value)} />
      {error && <Typography.Text type="danger" style={{ fontSize: 12 }}>{error}</Typography.Text>}
    </div>
  );
}

import { Alert, Button, Checkbox, Input, Select, Space, Spin, Tag, Typography } from "antd";
import { errorMessage } from "@/core/api";
import { fmtMoney } from "@/features/sales/SalesListPage";
import type { OpenDisbursement, SchemeQuote } from "./api";
import { ADJUSTMENT_LABEL } from "./schemeRules";

export interface ChitChoice { id: number; cover: number[] | null; amount: string }

/** What the disbursement still holds, in its own unit. */
export function disbLeft(d: OpenDisbursement): string {
  return d.basis === "WEIGHT"
    ? `${d.available_grams} g${d.value_today ? ` (₹${fmtMoney(d.value_today)} today)` : ""}`
    : `₹${fmtMoney(d.available_inr ?? "0")}`;
}

/**
 * Savings Scheme (Batch C) in the Payments card of a new bill: pick the customer's disbursement; the server quotes the
 * waiver (before GST, as line discounts) and the Chit payment (after GST). Saving checks the same figures again.
 */
export function ChitEntry({ options, loading, choice, onChange, quote, quoting, quoteError, problem, amountProblem, tags }: {
  options: OpenDisbursement[]; loading: boolean; choice: ChitChoice | null; onChange: (c: ChitChoice | null) => void;
  quote: SchemeQuote | null; quoting: boolean; quoteError: unknown; problem: string | null; amountProblem: string | null;
  /** The bill's lines, for "covered by the scheme" (waiver types). */
  tags: string[];
}) {
  const d = choice ? options.find((o) => o.id === choice.id) : undefined;
  if (!choice) {
    if (loading || !options.length) return null;
    return (
      <div style={{ marginBottom: 12, paddingBottom: 12, borderBottom: "1px solid #f1f5f9" }}>
        <Select style={{ width: 420 }} placeholder="Pay from a savings scheme (Chit)" aria-label="Savings scheme"
          options={options.map((o) => ({ value: o.id, label: `${o.disb_no} · ${o.chit_no} · ${o.adjustment_type} · ${disbLeft(o)}` }))}
          onChange={(id: number) => onChange({ id, cover: null, amount: "" })} />
      </div>
    );
  }
  const covered = new Set(quote?.lines.map((l) => l.index) ?? []);
  return (
    <div style={{ marginBottom: 12, paddingBottom: 12, borderBottom: "1px solid #f1f5f9" }}>
      <Space wrap>
        <Tag color="green" style={{ fontFamily: "Consolas, monospace", fontSize: 13 }}>Chit {d?.disb_no ?? choice.id}</Tag>
        {d && <span><span title={ADJUSTMENT_LABEL[d.adjustment_type]}>{d.chit_no} · {d.adjustment_type}</span> · left {disbLeft(d)}</span>}
        <Button size="small" onClick={() => onChange(null)}>Remove</Button>
        {quoting && <Spin size="small" />}
      </Space>
      {d?.waives && tags.length > 0 && (
        <div style={{ marginTop: 6 }}>
          <Typography.Text type="secondary">Lines covered by the scheme (wastage and making charges waived on the covered grams): </Typography.Text>
          {tags.map((t, i) => (
            <Checkbox key={`${t}-${i}`} checked={choice.cover ? choice.cover.includes(i) : covered.has(i) || !quote}
              onChange={(e) => {
                const now = choice.cover ?? tags.map((_t, j) => j).filter((j) => covered.has(j) || !quote);
                onChange({ ...choice, cover: e.target.checked ? [...new Set([...now, i])].sort() : now.filter((j) => j !== i) });
              }}>{t}</Checkbox>
          ))}
        </div>
      )}
      {d && !d.waives && (
        <Space style={{ marginTop: 6 }}>
          <Input style={{ width: 170 }} prefix="₹" aria-label="Scheme amount" placeholder={quote ? `max ${fmtMoney(quote.max_amount)}` : "Amount"}
            value={choice.amount} status={amountProblem ? "error" : undefined}
            onChange={(e) => onChange({ ...choice, amount: e.target.value })} />
          <Typography.Text type="secondary">Blank: the most it can pay.</Typography.Text>
        </Space>
      )}
      {quote && (
        <div style={{ marginTop: 6, fontSize: 13 }}>
          Pays <b>₹{fmtMoney(quote.amount)}</b>
          {quote.grams && <> ({quote.grams} g{quote.rate ? ` at ₹${fmtMoney(quote.rate)}/g` : ""}{Number(quote.rounding) !== 0 ? `; rounding ₹${quote.rounding}` : ""})</>}
          {Number(quote.waiver) > 0 && <> · waiver <b>₹{fmtMoney(quote.waiver)}</b> on {quote.covered_grams} fine g</>}
          {quote.left_after != null && <> · left after: {d?.basis === "WEIGHT" ? `${quote.left_after} g` : `₹${fmtMoney(quote.left_after)}`}</>}
        </div>
      )}
      {quoteError != null && <Alert type="error" showIcon message={errorMessage(quoteError)} style={{ marginTop: 6 }} />}
      {(problem || amountProblem) && <Alert type="warning" showIcon message={problem ?? amountProblem} style={{ marginTop: 6 }} />}
    </div>
  );
}

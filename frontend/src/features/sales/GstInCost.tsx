import { fmtMoney } from "./SalesListPage";

/** GST that can never be claimed and so belongs to the cost, under a Purchase Value (sent only with sale:view_cost). */
export function GstInCost({ value }: { value: string | null | undefined }) {
  return Number(value ?? 0) ? <div style={{ fontSize: 11, color: "#94a3b8" }}>+ {fmtMoney(value)} GST in cost</div> : null;
}

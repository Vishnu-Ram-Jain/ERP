/**
 * Non-Tag Entry purchase side (owner 2026-12-22, item 9) — the mirror of the server's
 * inventory/charges.non_tag_cost and non_tag_sale_wastage, used to show the figures while the
 * user types. The server calculates and stores the Purchase Value; this never sends it.
 */
import { roundMoney } from "../../core/money.ts";
import { roundWeight } from "../purchases/purchaseRules.ts";

export const NON_TAG_MC_TYPES = ["/gm", "/pcs", "%"] as const;
export type NonTagMcType = (typeof NON_TAG_MC_TYPES)[number];

export interface NonTagCost {
  netWt: number;
  chargeableWt: number;
  metalValue: number;
  mcAmount: number;
  /** The whole entry (all its pieces). */
  purchaseValue: number;
  /** purchaseValue / pieces, to the paisa (display only). */
  perPiece: number;
}

const n = (v: unknown) => Number(v ?? 0) || 0;

/** Chargeable Wt = Net Wt x (Purity + Wastage) / 100 (3 dp half up); Metal Value = x Rate; + MC by type. */
export function nonTagCost(i: { gross: unknown; purity: unknown; wastage: unknown; rate: unknown; mc: unknown; mcType: string; pcs: unknown }): NonTagCost {
  const netWt = roundWeight(n(i.gross));
  const chargeableWt = roundWeight((netWt * (n(i.purity) + n(i.wastage))) / 100);
  const metalValue = roundMoney(chargeableWt * n(i.rate));
  const mc = n(i.mc);
  const mcAmount = i.mcType === "/gm" ? roundMoney(mc * netWt)
    : i.mcType === "/pcs" ? roundMoney(mc * n(i.pcs))
    : i.mcType === "%" ? roundMoney((metalValue * mc) / 100) : 0;
  const purchaseValue = roundMoney(metalValue + mcAmount);
  const pcs = Math.max(1, Math.trunc(n(i.pcs)));
  return { netWt, chargeableWt, metalValue, mcAmount, purchaseValue, perPiece: roundMoney(purchaseValue / pcs) };
}

/** Default Sale Wastage: 100 - (Purity + Purchase Wastage), 3 dp; null above 100 % (no default: the user enters it). */
export function nonTagSaleWastage(purity: unknown, wastage: unknown): number | null {
  const left = 100 - n(purity) - n(wastage);
  return left < 0 ? null : roundWeight(left);
}

/** Non-Tag Entry pricing (owner 2026-12-24): Weight (default) or Piece Rate. */
export const NON_TAG_PRICING = [{ value: "weight", label: "Weight" }, { value: "piece", label: "Piece Rate" }] as const;

/** A Piece Rate entry's per-piece figure: total / Pcs, to the paisa (display only; the totals are stored exactly). */
export function perPiece(total: unknown, pcs: unknown): number {
  return roundMoney(n(total) / Math.max(1, Math.trunc(n(pcs))));
}

/** The server's charges.non_tag_piece_errors: Purchase Value > 0, Sale Value > 0 (each the total of the entry), Pcs >= 1. */
export function nonTagPieceProblems(i: { purchaseValue: unknown; saleValue: unknown; pcs: unknown }): Record<string, string> {
  const out: Record<string, string> = {};
  const set = (v: unknown) => v !== null && v !== undefined && v !== "";
  if (!set(i.purchaseValue) || !(Number(i.purchaseValue) > 0)) {
    out.purchase_value = "Purchase Value is required and must be greater than 0 (the total of the entry).";
  }
  if (!set(i.saleValue) || !(Number(i.saleValue) > 0)) {
    out.sale_price = "Sale Value is required and must be greater than 0 (the total of the entry).";
  }
  if (!set(i.pcs) || !(Number(i.pcs) >= 1)) out.pcs = "Pcs must be at least 1.";
  return out;
}

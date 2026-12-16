/**
 * Purchase Return settlement rules (owner-approved 2026-12-16). Pure; mirrors
 * backend/app/modules/purchase_returns/settlement.py and lots.py (untagged limits) for instant
 * figures and early warnings. The backend decides: the review step shows its preview.
 * Amounts are whole paise and milligrams, never floats.
 *
 * Methods (one per dealer):
 * * Gross Weight: metal = gross (treated as pure), no amount.
 * * Pure Weight: metal = pure, no amount (MC is not recovered).
 * * Value: amount = Purchase Value (default, editable with a reason), no metal.
 * * Metal + Value: metal by the chosen basis (gross / pure) plus an amount whose default is the
 *   MC of weighed items plus the Purchase Value of weightless (piece-priced) items.
 * Gross and Pure cannot settle weightless items. The agreed amount is shared over the items in
 * proportion to their defaults (exact: the remainder goes to the largest, the first of equals).
 */
import { formatMg, formatPaise, mg, paise } from "../dealerTransactions/settlementRules.ts";

export type Method = "gross" | "pure" | "value" | "metal_value";
export type Basis = "gross" | "pure";

export const METHOD_LABELS: Record<Method, string> = {
  gross: "Gross Weight", pure: "Pure Weight", value: "Value", metal_value: "Metal + Value",
};
export const BASIS_LABELS: Record<Basis, string> = { gross: "Gross Weight", pure: "Pure Weight" };

export function methodLabel(method: string, basis?: string | null): string {
  if (method === "metal_value" && basis && basis in BASIS_LABELS) return `${BASIS_LABELS[basis as Basis]} + Value`;
  return METHOD_LABELS[method as Method] ?? method;
}

/** What one item brings to its dealer's settlement (decimal strings as the API sends them). */
export interface ItemFigures {
  weighted: boolean;
  gross_wt: string;
  pure_wt: string;
  mc_amount: string;
  purchase_value: string | null;
}

/** Metal (ledger mg) one item settles. */
export function itemMetal(item: ItemFigures, method: Method, basis: Basis | null | undefined): number {
  if (!item.weighted) return 0;
  const use = method === "gross" || method === "pure" ? method : method === "metal_value" ? basis : null;
  if (use === "gross") return mg(item.gross_wt);
  if (use === "pure") return mg(item.pure_wt);
  return 0;
}

/** Default amount (paise) of one item. */
export function itemDefaultAmount(item: ItemFigures, method: Method): number {
  const pv = paise(item.purchase_value ?? "0") || 0;
  if (method === "value") return pv;
  if (method === "metal_value") return item.weighted ? paise(item.mc_amount) || 0 : pv;
  return 0;
}

/** Why ``method`` cannot settle these items, or null. */
export function methodProblem(items: ItemFigures[], method: string, basis: string | null | undefined): string | null {
  if (!(method in METHOD_LABELS)) return "Choose a settlement method: Gross Weight, Pure Weight, Value or Metal + Value.";
  if (method === "metal_value" && !(basis && basis in BASIS_LABELS)) {
    return "Metal + Value: choose Gross Weight or Pure Weight as the metal basis.";
  }
  if ((method === "gross" || method === "pure") && items.some((i) => !i.weighted)) {
    return `${METHOD_LABELS[method as Method]} cannot be used: some items are priced per piece and have no recorded weight. `
      + "Use Value or Metal + Value.";
  }
  return null;
}

/** Share ``total`` paise exactly over ``weights`` (paise): proportional, rounded half up, the
 * remainder to the largest weight (the first of equal ones); equal split when all are zero. */
export function share(total: number, weights: number[]): number[] {
  if (!weights.length) return [];
  let w = weights.map((x) => BigInt(Math.max(0, x)));
  let base = w.reduce((a, b) => a + b, 0n);
  if (base <= 0n) {
    w = weights.map(() => 1n);
    base = BigInt(weights.length);
  }
  const t = BigInt(total);
  const half = (a: bigint, b: bigint) => (2n * a + b) / (2n * b);       // half up, a >= 0
  const out = w.map((x) => Number(half(t * x, base)));
  const rest = total - out.reduce((a, b) => a + b, 0);
  if (rest) {
    let largest = 0;
    w.forEach((x, i) => { if (x > w[largest]) largest = i; });
    out[largest] += rest;
  }
  return out;
}

export interface BlockFigures {
  problem: string | null;
  defaultAmount: number;   // paise
  settleAmount: number;    // paise (the agreed amount)
  metal: number;           // mg
  shares: number[];        // paise per item
  metals: number[];        // mg per item
  needsReason: boolean;    // the agreed amount differs from the default
  amountProblem: string | null;
}

/** One dealer's figures. ``agreed``: the entered amount ("" = the default). */
export function blockFigures(items: ItemFigures[], method: Method, basis: Basis | null | undefined,
  agreed: string, reason: string): BlockFigures {
  const problem = methodProblem(items, method, basis);
  const defaults = items.map((i) => itemDefaultAmount(i, method));
  const defaultAmount = defaults.reduce((a, b) => a + b, 0);
  const metals = items.map((i) => itemMetal(i, method, method === "metal_value" ? basis : null));
  const metal = metals.reduce((a, b) => a + b, 0);
  const metalOnly = method === "gross" || method === "pure";
  const entered = String(agreed ?? "").trim();
  const value = metalOnly || entered === "" ? defaultAmount : paise(entered);
  let amountProblem: string | null = null;
  if (metalOnly && entered !== "" && paise(entered) !== 0) {
    amountProblem = "Gross Weight and Pure Weight settle metal only: no financial amount is recovered.";
  } else if (Number.isNaN(value) || value < 0) {
    amountProblem = "Enter a valid agreed amount (₹, up to 2 decimals).";
  }
  const settleAmount = amountProblem ? defaultAmount : value;
  const needsReason = !metalOnly && settleAmount !== defaultAmount;
  if (!amountProblem && needsReason && reason.trim().length < 5) {
    amountProblem = `The agreed amount ${formatPaise(settleAmount)} differs from the default ${formatPaise(defaultAmount)}: `
      + "enter the reason (at least 5 characters).";
  }
  if (!problem && !amountProblem && settleAmount === 0 && metal === 0 && items.length) {
    amountProblem = "Nothing to settle: the items have no Purchase Value and no metal under this method.";
  }
  return { problem, defaultAmount, settleAmount, metal, shares: share(settleAmount, defaults), metals, needsReason, amountProblem };
}

/** Why ``qty`` pieces / ``gross`` g cannot be returned untagged from a line (mirrors lots.py). */
export function untaggedProblem(
  line: { line_no: number; weighted: boolean; pending_qty: number; pending_g_wt: string },
  qty: number, gross: string,
): string | null {
  const g = mg(gross || "0");
  if (!Number.isInteger(qty) || qty < 1) return "Enter how many untagged pieces are returned (at least 1).";
  if (qty > line.pending_qty) {
    return `Line ${line.line_no}: only ${Math.max(line.pending_qty, 0)} untagged piece(s) are left to return; ${qty} entered.`;
  }
  if (Number.isNaN(g)) return `Line ${line.line_no}: enter a valid gross weight (g, up to 3 decimals).`;
  if (!line.weighted) {
    return g ? `Line ${line.line_no} is priced per piece and has no weight: enter only the quantity.` : null;
  }
  const pending = mg(line.pending_g_wt);
  if (g <= 0) return `Line ${line.line_no}: enter the gross weight of the untagged pieces returned.`;
  if (g > pending) {
    return `Line ${line.line_no}: only ${formatMg(Math.max(pending, 0))} g of untagged weight is left to return; `
      + `${formatMg(g)} g entered.`;
  }
  const leftQty = line.pending_qty - qty;
  const leftG = pending - g;
  if (leftQty === 0 && leftG > 0) {
    return `Line ${line.line_no}: returning all ${qty} untagged piece(s) would leave ${formatMg(leftG)} g with no piece. `
      + `Return the remaining ${formatMg(pending)} g with them, or keep at least one piece.`;
  }
  if (leftQty > 0 && leftG <= 0) {
    return `Line ${line.line_no}: returning ${formatMg(g)} g would leave ${leftQty} untagged piece(s) with no weight. `
      + "Return all of them, or less weight.";
  }
  return null;
}

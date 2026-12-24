/**
 * Display rules for inventory assets shared by the inventory list and the asset details
 * page. Pure (no React, no app imports) so it can be unit-tested with Node's test runner.
 */

/** The asset fields the purchase-rate display depends on. */
export interface PurchaseRateSource {
  transaction_type?: string | null;
  /** The purchase line the asset was tagged from; null/absent for a Non-Tag entry. */
  purchase_item_id?: number | null;
  /** null: a Piece item's cost, hidden without sale:view_cost (owner 2026-12-24). */
  pcs_rate: string | null;
  purchase_rate: string;
}

/** Shown in place of a cost the user may not see. */
export const HIDDEN = "Hidden";

/** "piece": the line's Piece Rate. "g_pure": the line's Rate/Grm, per gram of pure
 *  (fine) weight. null: a Non-Tag entry's own Purchase Rate, which has no unit. */
export type PurchaseRateUnit = "piece" | "g_pure" | null;

export interface PurchaseRateDisplay {
  /** The amount to show (string as the API returns it); null when it is hidden. */
  amount: string | null;
  unit: PurchaseRateUnit;
}

export const PURCHASE_RATE_UNIT_LABEL: Readonly<Record<Exclude<PurchaseRateUnit, null>, string>> = {
  piece: "/ piece",
  g_pure: "/ g (pure)",
};

/**
 * Purchase rate of an asset (INV-015, owner-confirmed 2026-12-01):
 * - Piece asset: its Piece Rate, per piece (its ``purchase_rate`` field is unused).
 * - gm asset, and an asset of a legacy line (no Transaction Type but tagged from a
 *   purchase line): ``purchase_rate`` = the line's Rate/Grm, per gram of pure weight.
 * - Non-Tag entry (no purchase line): ``purchase_rate`` as typed on its form, no unit.
 */
export function purchaseRateDisplay(p: PurchaseRateSource): PurchaseRateDisplay {
  if (p.transaction_type === "piece") return { amount: p.pcs_rate, unit: "piece" };
  if (p.purchase_item_id != null) return { amount: p.purchase_rate, unit: "g_pure" };
  return { amount: p.purchase_rate, unit: null };
}

const twoDecimals = (v: string) =>
  Number(v || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** The text shown in the Inventory List, Asset Details and the printed asset sheet:
 *  "₹250.00 / piece", "₹800.00 / g (pure)" — identical everywhere. A Non-Tag entry keeps
 *  each view's existing plain number (``formatNonTag``), with no unit. */
export function purchaseRateText(p: PurchaseRateSource, formatNonTag: (v: string) => string = twoDecimals): string {
  const d = purchaseRateDisplay(p);
  if (d.amount === null) return HIDDEN;
  return d.unit ? `₹${twoDecimals(d.amount)} ${PURCHASE_RATE_UNIT_LABEL[d.unit]}` : formatNonTag(d.amount);
}

/** Shown in place of a dealer on a piece retagged from old silver taken in exchange (owner 2026-12-20);
 *  the piece itself keeps no dealer. A returned shop piece (own-product exchange) goes back to stock as the
 *  same piece and keeps its own dealer. Mirrors backend reports/stock.py. */
export const EXCHANGE = "Exchange";

export function dealerLabel(p: { dealer?: { name: string } | null; old_silver_line_id?: number | null }): string {
  return p.dealer?.name || (p.old_silver_line_id ? EXCHANGE : "");
}

/**
 * Display rules for inventory assets shared by the inventory list and the asset details
 * page. Pure (no React, no app imports) so it can be unit-tested with Node's test runner.
 */

/** The asset fields the purchase-rate display depends on. */
export interface PurchaseRateSource {
  transaction_type?: string | null;
  pcs_rate: string;
  purchase_rate: string;
}

export interface PurchaseRateDisplay {
  /** The amount to show (string as the API returns it). */
  amount: string;
  /** True when the amount is a per-piece rate (Piece assets). */
  perPiece: boolean;
}

/**
 * Purchase rate of an asset. A Piece asset's purchase cost IS its Piece Rate (its
 * separate ``purchase_rate`` field is not used and stays 0), so that rate is shown,
 * marked per piece. Every other asset — gm, and legacy / Non-Tag Entry items with no
 * Transaction Type — keeps showing ``purchase_rate`` exactly as before.
 */
export function purchaseRateDisplay(p: PurchaseRateSource): PurchaseRateDisplay {
  return p.transaction_type === "piece"
    ? { amount: p.pcs_rate, perPiece: true }
    : { amount: p.purchase_rate, perPiece: false };
}

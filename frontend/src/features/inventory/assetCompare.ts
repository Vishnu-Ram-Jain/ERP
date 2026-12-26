// "Purchase vs Sale" of an inventory asset, side by side (owner 2026-12-12). Used by the
// asset view and its print. Cost rows (Purchase Value, Markup) only for sale:view_cost.
import { roundMoney } from "../../core/money.ts";
import { saleMcAmount, wastageGrams } from "./pieceCharges.ts";

export interface ComparableAsset {
  transaction_type?: string | null;
  /** A Piece Rate Non-Tag Entry may hold several pieces under one Tag Number (owner 2026-12-24). */
  pcs?: number;
  net_wt: string;
  /** null: a Piece item's cost, hidden without sale:view_cost (owner 2026-12-24). */
  pcs_rate: string | null;
  purchase_rate: string;
  mc: string;
  mc_type: string;
  net_mc: string;
  wastage: string;
  wastage_type: string;
  sale_mc: string;
  sale_mc_type?: string;
  sale_wastage?: string;
  sale_wastage_type?: string;
  sale_price?: string | null;
  purchase_value?: string | null;
  /** GST that can never be claimed, on top of the Purchase Value. */
  gst_cost?: string | null;
}

export interface CompareRow { field: string; purchase: string; sale: string }

const m2 = (v: unknown) => Number(v ?? 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const w3 = (v: unknown) => Number(v ?? 0).toFixed(3);
const rupees = (v: unknown) => `₹${m2(v)}`;

export function purchaseVsSale(p: ComparableAsset, showCost: boolean): CompareRow[] {
  const sale = p.sale_price === null || p.sale_price === undefined ? null : Number(p.sale_price);
  const cost = p.purchase_value === null || p.purchase_value === undefined ? null : Number(p.purchase_value);
  const rows: CompareRow[] = [];
  if (p.transaction_type === "piece") {
    // Per piece on both sides: the Sale Value of a Piece Rate entry is the total of its Pcs (display only).
    const pcs = Math.max(1, Math.trunc(Number(p.pcs ?? 1)) || 1);
    rows.push({ field: "Piece Price", purchase: p.pcs_rate === null ? "Hidden" : rupees(p.pcs_rate), sale: sale === null ? "Not Set" : rupees(roundMoney(sale / pcs)) });
  } else {
    const saleType = p.sale_mc_type || "/gm";
    const saleWstType = p.sale_wastage_type || "%";
    const saleMc = saleMcAmount(p.sale_mc, saleType, p.net_wt);
    rows.push(
      { field: "MC", purchase: m2(p.mc), sale: saleType === "%" ? `${Number(p.sale_mc)}` : m2(p.sale_mc) },
      { field: "MC Type", purchase: p.mc_type, sale: saleType },
      { field: "Total MC", purchase: rupees(p.net_mc), sale: saleMc === null ? "% of the metal value, at sale" : rupees(saleMc) },
      { field: "Wastage", purchase: `${Number(p.wastage)}`, sale: `${Number(p.sale_wastage ?? 0)}` },
      { field: "Wst Type", purchase: p.wastage_type, sale: saleWstType },
      { field: "Wastage (g)", purchase: w3(wastageGrams(p.wastage, p.wastage_type, p.net_wt)),
        sale: w3(wastageGrams(p.sale_wastage, saleWstType, p.net_wt)) },
      { field: "Rate", purchase: Number(p.purchase_rate) > 0 ? `${rupees(p.purchase_rate)} /g pure` : "—",
        sale: sale !== null && sale > 0 ? `${rupees(sale)} (fixed)` : "Priced at sale" },
    );
  }
  if (showCost) {
    const saleValue = sale !== null && sale > 0 ? sale : null;
    rows.push({ field: "Value", purchase: cost === null ? "Not Available" : rupees(cost),
      sale: saleValue === null ? (p.transaction_type === "piece" ? "Not Set" : "At sale") : rupees(saleValue) });
    const gst = cost === null ? 0 : Number(p.gst_cost ?? 0);
    if (gst) rows.push({ field: "GST in cost", purchase: rupees(gst), sale: "" });
    if (cost !== null && saleValue !== null) {
      const markup = Math.round(saleValue * 100) - Math.round(cost * 100) - Math.round(gst * 100);
      rows.push({ field: "Markup", purchase: "", sale: rupees(markup / 100) });
    }
  }
  return rows;
}

// Purchase and sale charges of an inventory piece (owner 2026-12-12, decisions D and E).
// Mirrors backend/app/modules/inventory/charges.py for display; the server's figures are saved.
//
// Purchase side: a piece tagged from a purchase line takes its making charge and wastage from
// the line; they are shown, never typed. G = the piece's Gross Wt, L = the line's Gross Wt:
//   line MC per gram:        P.MC = line MC, type /gm, Total P.MC = round2(P.MC x G)
//   line MC for the line:    P.MC = round2(line MC amount x G / L), type /pcs, Total P.MC = P.MC
//   line wastage %,/gm,/pcs: P.Wst = line wastage, same type
//   line wastage for the line (flat): P.Wst = round3(line Tot Wst x G / L), type /pcs
// P.Wst (g) = G x % / 100 | G x value (/gm) | value (/pcs), 3 dp.
// Integer arithmetic in paise and milligrams, half-up, so the browser matches the server.

export const SALE_MC_TYPES = ["/gm", "/pcs", "%"] as const;
export const SALE_WASTAGE_TYPES = ["%", "/gm", "/pcs"] as const;

/** Half-up division of non-negative integers. */
function divRound(a: number, b: number): number {
  return Math.floor((2 * a + b) / (2 * b));
}
const toInt = (v: unknown, scale: number): number => {
  const n = Number(v ?? 0);
  return Number.isFinite(n) ? Math.round(n * scale) : 0;
};

export interface LineCharges {
  total_g_wt: string | number;
  mc_units: string;
  mc_value: string | number;
  /** The line's MC amount (Mc Amt). */
  mc: string | number;
  wst_type: string;
  wastage: string | number;
  /** The line's Tot Wst (g). */
  wst: string | number;
}

export interface PieceCharges {
  mc: number;
  mcType: "/gm" | "/pcs";
  netMc: number;
  wastage: number;
  wastageType: string;
  wastageGrams: number;
}

export function wastageGrams(wastage: unknown, type: string, net: unknown): number {
  const w = Number(wastage ?? 0);
  const nMg = toInt(net, 1000);
  if (type === "/pcs") return toInt(w, 1000) / 1000;
  if (type === "/gm") return divRound(nMg * toInt(w, 1000), 1000) / 1000;
  return divRound(nMg * toInt(w, 1000), 100_000) / 1000;
}

export function purchaseCharges(line: LineCharges, gross: unknown): PieceCharges {
  const gMg = toInt(gross, 1000);
  const lMg = toInt(line.total_g_wt, 1000);
  let mc: number;
  let mcType: "/gm" | "/pcs";
  let netMc: number;
  if ((line.mc_units || "flat") === "gm") {
    mc = toInt(line.mc_value, 100) / 100;
    mcType = "/gm";
    netMc = divRound(toInt(line.mc_value, 100) * gMg, 1000) / 100;
  } else {
    mc = lMg > 0 ? divRound(toInt(line.mc, 100) * gMg, lMg) / 100 : 0;
    mcType = "/pcs";
    netMc = mc;
  }
  let wastage: number;
  let wastageType = line.wst_type || "%";
  if (wastageType === "%" || wastageType === "/gm" || wastageType === "/pcs") {
    wastage = Number(line.wastage ?? 0);
  } else {
    wastage = lMg > 0 ? divRound(toInt(line.wst, 1000) * gMg, lMg) / 1000 : 0;
    wastageType = "/pcs";
  }
  return { mc, mcType, netMc, wastage, wastageType, wastageGrams: wastageGrams(wastage, wastageType, gross) };
}

export const SILVER_ARTICLES = "Silver Articles";

/** ERP-DEV-066, mirror of backend charges.default_sale_wastage: the Sale Wastage a piece starts
 *  with at tagging. Silver Articles: Sale Wst Type = the purchase Wst Type (a flat line
 *  wastage is /pcs per piece), and with a % purchase wastage above 0, Sale Wastage =
 *  max(0, 100 − purity − purchase wastage). Otherwise 0 % . Always editable. */
export function defaultSaleWastage(productType: string | null | undefined, purity: unknown,
                                   line: Pick<LineCharges, "wst_type" | "wastage">): { wastage: number; type: string } {
  if ((productType ?? "").trim().toLowerCase() !== SILVER_ARTICLES.toLowerCase()) return { wastage: 0, type: "%" };
  const raw = line.wst_type || "%";
  const type = raw === "%" || raw === "/gm" || raw === "/pcs" ? raw : "/pcs";
  const w = toInt(line.wastage, 1000);
  if (type === "%" && w > 0) return { wastage: Math.max(0, 100_000 - toInt(purity, 1000) - w) / 1000, type };
  return { wastage: 0, type };
}

/** Sale MC amount known before the sale; a % Sale MC depends on the metal value at sale: null. */
export function saleMcAmount(saleMc: unknown, type: string, net: unknown): number | null {
  if (type === "%") return null;
  if (type === "/pcs") return toInt(saleMc, 100) / 100;
  return divRound(toInt(saleMc, 100) * toInt(net, 1000), 1000) / 100;
}

/** "Sale MC" with its unit for display: 15 /gm, 120.00 /pcs, 10 %. */
export function chargeText(value: unknown, type: string, digits = 2): string {
  const n = Number(value ?? 0);
  const v = type === "%" ? `${n}` : n.toFixed(digits);
  return `${v} ${type}`;
}

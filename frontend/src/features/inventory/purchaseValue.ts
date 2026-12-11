/**
 * Purchase Value of tagged pieces (Sales Stage 2, owner 2026-12-11). Pure; unit-tested.
 * Mirrors backend/app/modules/inventory/costing.py, which is authoritative (the tagging
 * screen only previews it).
 *
 * A piece's Purchase Value is its share of its purchase line's Sub Total (no GST), in
 * tagging order: PV_i = round2(S x W<=i / L) - round2(S x W<i / L), with S = line Sub
 * Total, L = line Gross Wt (Pcs on a Piece line) and W = the cumulative gross weight (piece
 * count) of the line's tagged pieces. A fully tagged line adds up exactly to S. When S or L
 * is not positive the cost is unknown: null ("Not Available"), never 0.
 * Amounts are handled as whole paise and milligrams, never floats; rounding is half up.
 */

/** A non-negative decimal string as whole 10^-dp units (half up); NaN when invalid. */
function units(text: string | number | null | undefined, dp: number): number {
  const s = String(text ?? "").trim();
  if (s === "") return 0;
  const m = /^(\d*)(?:\.(\d*))?$/.exec(s);
  if (!m || (m[1] === "" && (m[2] ?? "") === "")) return Number.NaN;
  const frac = (m[2] ?? "").padEnd(dp + 1, "0");
  let n = Number(m[1] || "0") * 10 ** dp + Number(frac.slice(0, dp) || "0");
  if (Number(frac[dp]) >= 5) n += 1;
  return n;
}

const divHalfUp = (a: number, b: number) => Math.floor((2 * a + b) / (2 * b));

function rupees(paise: number): string {
  return `${Math.floor(paise / 100)}.${String(paise % 100).padStart(2, "0")}`;
}

/**
 * Purchase Values (as "1135.32" strings) of pieces with ``weights`` (grams, or 1 per piece
 * on a Piece line), tagged after ``before`` of the basis was already tagged.
 */
export function allocatePurchaseValue(
  subTotal: string | number | null | undefined,
  basis: string | number | null | undefined,
  weights: (string | number)[],
  before: string | number = 0,
): (string | null)[] {
  const s = units(subTotal, 2);
  const l = units(basis, 3);
  if (!(s > 0) || !(l > 0) || weights.some((w) => Number.isNaN(units(w, 3)))) return weights.map(() => null);
  let w = units(before, 3);
  if (Number.isNaN(w)) return weights.map(() => null);
  let prev = divHalfUp(s * w, l);
  return weights.map((g) => {
    w += units(g, 3);
    const cur = divHalfUp(s * w, l);
    const value = cur - prev;
    prev = cur;
    return rupees(value);
  });
}

/** Display text of a stored or previewed Purchase Value. */
export const purchaseValueText = (v: string | null | undefined) =>
  v === null || v === undefined ? "Not Available" : v;

/** Display text of a stored selling price: a Piece-line piece without one is "Not Set". */
export const salePriceText = (v: string | null | undefined) =>
  v === null || v === undefined ? "Not Set" : v;

export const SALE_RATE_HELP =
  "0 = priced at sale from the silver rate, wastage and Sale MC; above 0 = this is the piece's full sale value.";

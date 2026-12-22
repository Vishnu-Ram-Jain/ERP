/**
 * Typed Purity (owner 2026-12-22, item 5): the user types the purity (e.g. 92.5) and it is matched
 * to the ACTIVE purity of the item's product type with that value. 92.5 and 92.50 are the same;
 * a purity of another product type with the same percentage never matches. Pure (unit-tested).
 */
export interface PurityRow {
  id: number;
  value: string;
  label: string;
  is_active: boolean;
  product_type: { id: number; label?: string } | null;
}

/** "92.50" -> "92.5"; null for anything that is not a plain non-negative number. */
export function normalisePurity(text: string | number | null | undefined): string | null {
  const t = String(text ?? "").trim();
  if (!/^\d+(\.\d+)?$|^\.\d+$/.test(t)) return null;
  const [int, frac = ""] = (t.startsWith(".") ? `0${t}` : t).split(".");
  const f = frac.replace(/0+$/, "");
  return `${String(Number(int))}${f ? `.${f}` : ""}`;
}

export type PurityMatch = { row: PurityRow } | { error: string } | null;

/**
 * The purity a typed value means for a product type. null when nothing was typed.
 * `keepId`: the record's current purity, accepted even when it is no longer active (an
 * existing record is never forced to change its purity).
 */
export function matchPurity(rows: PurityRow[], productTypeId: number | null | undefined, typed: string,
  keepId?: number | null): PurityMatch {
  if (!String(typed ?? "").trim()) return null;
  const v = normalisePurity(typed);
  if (v === null) return { error: "Enter the purity as a number, e.g. 92.5" };
  if (!productTypeId) return { error: "Choose the Category (or Product Type) first" };
  const same = (r: PurityRow) => r.product_type?.id === productTypeId && normalisePurity(r.value) === v;
  const row = rows.find((r) => r.is_active && same(r)) ?? rows.find((r) => r.id === keepId && same(r));
  if (row) return { row };
  return { error: `Purity ${v} is not set up for this product type (add it in Settings → Rates → Purity)` };
}

/** The value to show in the box for a stored purity id. */
export function purityText(rows: PurityRow[], id: number | null | undefined): string {
  const r = rows.find((x) => x.id === id);
  return r ? normalisePurity(r.value) ?? r.value : "";
}

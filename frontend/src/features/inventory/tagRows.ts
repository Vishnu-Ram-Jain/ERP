/**
 * Tagging dialog rules of Phase 3 (pure; unit-tested). The server checks every one of them
 * again and is authoritative; these only avoid sending a request certain to be refused.
 *
 * - Item 9: Sale MC is required and must be more than 0 (no rule against Purchase MC).
 * - Item 10: each piece has a Category, a Subcategory belonging to it (or tied to no
 *   Category) and a Section, defaulting to the purchase line's.
 * - Item 11: Multi-tag = one row of details + Number of pieces + Weight per piece, sent as
 *   ONE request with one item per piece.
 */
import { checkTagQuantity } from "./tagQuantity.ts";
import { checkTagWeight, toMilligrams } from "./tagWeight.ts";

export interface PieceClass {
  category_id: number | null;
  subcategory_id: number | null;
  section_id: number | null;
}

export interface SubcategoryOption { id: number; category: { id: number } | null }

/** The Subcategories offered for a Category: its own and those tied to no Category. */
export function subcategoriesFor<T extends SubcategoryOption>(subs: readonly T[], categoryId: number | null): T[] {
  if (categoryId === null) return [];
  return subs.filter((s) => s.category === null || s.category.id === categoryId);
}

/** A new Category; the Subcategory is kept only if it still belongs to it. */
export function withCategory(cls: PieceClass, categoryId: number | null, subs: readonly SubcategoryOption[]): PieceClass {
  const keep = cls.subcategory_id !== null
    && subcategoriesFor(subs, categoryId).some((s) => s.id === cls.subcategory_id);
  return { ...cls, category_id: categoryId, subcategory_id: keep ? cls.subcategory_id : null };
}

/** Why a piece's classification cannot be tagged, or null. ``where``: e.g. "Piece 2: ". */
export function classProblem(cls: PieceClass, subs: readonly SubcategoryOption[], where = ""): string | null {
  if (cls.category_id === null) return `${where}Category is required.`;
  if (cls.subcategory_id === null) return `${where}Subcategory is required.`;
  if (cls.section_id === null) return `${where}Section is required.`;
  const sub = subs.find((s) => s.id === cls.subcategory_id);
  if (sub && sub.category !== null && sub.category.id !== cls.category_id) {
    return `${where}the Subcategory does not belong to the selected Category.`;
  }
  return null;
}

/** Sale MC must be more than 0 (Phase 3, item 9). */
export function saleMcProblem(value: number | null | undefined, where = ""): string | null {
  return typeof value === "number" && Number.isFinite(value) && value > 0 ? null : `${where}Sale MC must be more than 0.`;
}

export type MultiTagCheck = { ok: true; count: number; weights: string[] } | { ok: false; message: string };

/**
 * Multi-tag: ``count`` pieces of ``weight`` grams each, within the line's pending pieces
 * and pending gross weight (zero tolerance), as the weights to send (one per piece).
 */
export function checkMultiTag(count: number | null | undefined, weight: number | null | undefined,
  pending: number, pendingG: unknown): MultiTagCheck {
  const q = checkTagQuantity(count, pending);
  if (!q.ok) return { ok: false, message: q.message.replace("Pieces to tag", "Number of Pieces") };
  const mg = toMilligrams(weight);
  if (weight === null || weight === undefined || mg === null || mg <= 0) {
    return { ok: false, message: "Weight per Piece must be more than 0 g." };
  }
  const weights = Array.from({ length: q.quantity }, () => String(weight));
  const w = checkTagWeight(weights, pendingG);
  if (!w.ok) return { ok: false, message: `${q.quantity} pieces × ${String(weight)} g: ${w.message}` };
  return { ok: true, count: q.quantity, weights };
}

/** How a piece's Sale MC is shown: pieces tagged before Phase 3 (and direct entries) have
 *  none, stored as 0, and show "Not Set" rather than a figure that was never entered. */
export function saleMcText(saleMc: unknown, mcType: string | null | undefined): string {
  const n = Number(saleMc);
  if (!Number.isFinite(n) || n <= 0) return "Not Set";
  return `${n.toFixed(2)}${mcType ? ` ${mcType}` : ""}`;
}

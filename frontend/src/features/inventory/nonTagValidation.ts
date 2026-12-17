/**
 * Non-Tag Entry rules (approved), mirrored from the backend
 * (inventory.service.validate_non_tag_entry). Pure; unit-tested.
 *
 *  * Product Type, Category, Subcategory, Purity and Section are required.
 *  * Gross Wt is required and must be greater than 0.
 *  * Less Wt may not be negative or more than Gross Wt (Net Wt = Gross - Less stays
 *    between 0 and Gross Wt).
 *  * Dealer and Product Label are optional.
 *  * Sale MC: never negative; > 0, or 0 when a Sale Value > 0 is set (tagRows.saleMcProblem).
 */
import { saleMcProblem } from "./tagRows.ts";

export const NON_TAG_REQUIRED: ReadonlyArray<readonly [field: string, label: string]> = [
  ["product_type_id", "Product Type"],
  ["category_id", "Category"],
  ["subcategory_id", "Subcategory"],
  ["purity_id", "Purity"],
  ["section_id", "Section"],
];

const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

export function grossWtError(gross: unknown): string | null {
  return isNum(gross) && gross > 0 ? null : "Gross Wt is required and must be greater than 0.";
}

export function lessWtError(less: unknown, gross: unknown): string | null {
  if (less === null || less === undefined || less === "") return null; // blank = 0
  if (!isNum(less)) return "Enter a valid Less Wt.";
  if (less < 0) return "Less Wt cannot be negative (Net Wt cannot be more than Gross Wt).";
  if (isNum(gross) && gross > 0 && less > gross) return "Less Wt cannot be more than Gross Wt (Net Wt cannot be negative).";
  return null;
}

/** Every problem of a Non-Tag Entry as {field: message} (empty when valid). */
export function nonTagErrors(values: Record<string, unknown>): Record<string, string> {
  const errors: Record<string, string> = {};
  for (const [field, label] of NON_TAG_REQUIRED) {
    const v = values[field];
    if (v === null || v === undefined || v === "") errors[field] = `${label} is required.`;
  }
  const g = grossWtError(values.gross_wt);
  if (g) errors.gross_wt = g;
  const l = lessWtError(values.less_wt, values.gross_wt);
  if (l) errors.less_wt = l;
  // Phase 3 (2026-12-09) and owner 2026-12-17 (item 6): Sale MC is never negative and is > 0,
  // except 0 when a Sale Value > 0 is set (server: charges.sale_mc_error).
  const blank = values.sale_mc === null || values.sale_mc === undefined || values.sale_mc === "";
  const mcProblem = saleMcProblem(blank ? null : Number(values.sale_mc), values.sale_price as number | string | null | undefined);
  if (mcProblem) errors.sale_mc = mcProblem;
  return errors;
}

/** The server's field errors (422 details.field_errors), if the error carries them. */
export function serverFieldErrors(error: unknown): Record<string, string> {
  const fe = (error as { response?: { data?: { details?: { field_errors?: unknown } } } } | null)
    ?.response?.data?.details?.field_errors;
  if (!fe || typeof fe !== "object") return {};
  return Object.fromEntries(Object.entries(fe as Record<string, unknown>).filter(([, v]) => typeof v === "string")) as Record<string, string>;
}

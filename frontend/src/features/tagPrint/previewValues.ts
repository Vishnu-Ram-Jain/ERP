/**
 * Values for the configuration preview (P5). Pure.
 *
 * - Sample values: a fixed, clearly badged set ("Sample values - not a real item") so every
 *   switched-on field is visible. They are not a real item and are never printed or sent.
 * - Real item: the values come from `GET /tag-print/preview` (P4a), the same mapping a print
 *   request uses; the browser never formats or derives a value. Only the Shop Code comes from
 *   the editor, because it is configuration, not item data.
 *
 * The template applied is the EDITOR's (unsaved changes are previewed); printing always uses
 * the saved version.
 */
import { FIELD_KEYS, type FieldKey, type LabelValues, type PreviewOut, type Template } from "./types.ts";

export const SAMPLE_BADGE = "Sample values - not a real item";

/** Sample item data (no Shop Code: that comes from the editor). Obviously not a stored item. */
export const SAMPLE_ITEM: Readonly<Record<Exclude<FieldKey, "shop_code">, string>> = Object.freeze({
  qr_code: "SAMPLE",
  product: "Sample Product",
  pcs: "1",
  tag_number: "SAMPLE",
  subproduct: "Sample Subproduct",
  mrp: "₹1,234.50",
  gross_wt: "12.345 g",
  net_wt: "11.900 g",
  purity: "92.5",
  item_name: "Sample Item",
  section: "Sample Section",
  huid: "SAMPLE",
});

/** Reasons a switched-on field prints nothing, in words. */
export const REASON_TEXT: Record<string, string> = {
  blank: "Shop Code not set",
  missing: "no value for this item",
  not_set: "Sale Rate not set",
  no_weight: "no weight recorded",
  no_source: "no data source (recorded before MRP printing was added)",
  test_label: "not printed on a test label",
};

export function reasonText(reason: string | null | undefined): string {
  return reason ? REASON_TEXT[reason] ?? reason : "";
}

/** Apply the editor's template to per-field data: switched-on fields with a value print;
 *  switched-on fields without one are listed with their reason. Mirrors `labels._assemble`. */
function assemble(
  template: Template,
  valueOf: (k: FieldKey) => { value: string | null; reason: string | null },
): { values: LabelValues; suppressed: Partial<Record<FieldKey, string>> } {
  const values: LabelValues = {};
  const suppressed: Partial<Record<FieldKey, string>> = {};
  for (const k of FIELD_KEYS) {
    if (!template.fields[k].enabled) continue;
    const { value, reason } = valueOf(k);
    if (value === null) suppressed[k] = reason ?? "missing";
    else values[k] = value;
  }
  return { values, suppressed };
}

function shopValue(shopCode: string) {
  const v = shopCode.trim();
  return v ? { value: v, reason: null } : { value: null, reason: "blank" };
}

export function sampleLabel(template: Template, shopCode: string) {
  return assemble(template, (k) => (k === "shop_code" ? shopValue(shopCode) : { value: SAMPLE_ITEM[k], reason: null }));
}

/** A real item's preview under the editor's template. Values are the server's strings, as is. */
export function itemLabel(template: Template, shopCode: string, preview: PreviewOut) {
  return assemble(template, (k) => {
    if (k === "shop_code") return shopValue(shopCode);
    const f = preview.fields[k];
    return f ? { value: f.value, reason: f.reason } : { value: null, reason: "missing" };
  });
}

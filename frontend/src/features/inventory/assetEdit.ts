/**
 * Editing an inventory asset (ERP-DEV-033, owner 2026-12-09). Pure; unit-tested. Mirrors
 * the backend (inventory/editing.py), which is authoritative:
 *
 *  * Never editable: Tag Number, Purchase ID, purchase line, Dealer, status, Inward Date.
 *  * A piece tagged from a purchase takes its Product Type, Invoice No, Purchase Rate and
 *    Piece Rate (Purchase Piece Price) from the purchase; Pcs, Less Wt, Net MC and Total
 *    Amount are calculated. Purchase Value is never typed (Sales Stage 2).
 *  * Sale Rate (weight piece / direct entry; 0 = priced at sale) or Sale Piece Price
 *    (Piece-line piece; required, > 0) is editable.
 *  * A Piece-Rate piece has no weight, purity or making charges.
 *  * A Piece Rate Non-Tag Entry ("direct_piece", owner 2026-12-24) edits its Pcs, Purchase Value (with
 *    sale:view_cost) and Sale Value, each the total of the entry; its Purchase Piece Price and Total
 *    Amount are recalculated.
 *  * Only the fields that changed are sent, with the reason.
 */

type Ref = { id: number } | null | undefined;
/** The asset fields this module reads (a Product from ./api fits; kept structural so the
 *  module has no dependency on the API client). */
export interface EditableAsset {
  purchase_item_id?: number | null;
  /** Acquired directly for a Product Order (its source): edited like a piece from a purchase. */
  order_item_id?: number | null;
  transaction_type?: string | null;
  status: string;
  product_type: Ref; category: Ref; subcategory: Ref; purity: Ref; floor: Ref; section: Ref;
  weight_range: Ref; inward_type: Ref; order_type: Ref; product_label: Ref; dealer: Ref;
  specifications: { name: string; value: string }[];
  additional_charges: { charge_type: string; units: string; pieces: number | string; value: number | string }[];
}

export type AssetKind = "direct" | "direct_piece" | "piece" | "weight";

/** A piece priced by the piece (no weight, purity or making charges): a Piece line's, or a Piece Rate Non-Tag Entry. */
export const byPiece = (kind: AssetKind) => kind === "piece" || kind === "direct_piece";

/** direct = Non-Tag Entry (no purchase); piece = Piece line; weight = gm / legacy line. A piece acquired
 *  directly for a Product Order is edited like one from a purchase (backend editing.kind_of). */
export function assetKind(p: Pick<EditableAsset, "purchase_item_id" | "order_item_id" | "transaction_type">): AssetKind {
  if ((p.purchase_item_id === null || p.purchase_item_id === undefined) && !p.order_item_id) {
    return p.transaction_type === "piece" ? "direct_piece" : "direct";
  }
  return p.transaction_type === "piece" ? "piece" : "weight";
}

/** Only assets in stock can be edited (not voided, not reversed). */
export const canEditAsset = (p: Pick<EditableAsset, "status">) => p.status === "in_stock";

const ALWAYS_LOCKED = ["inward_date", "dealer_id"];
// Owner 2026-12-12 (decision D): a tagged piece's Purchase MC, MC Type, Wastage and Wst Type
// come from its purchase line, like the rest of its purchase details.
const FROM_PURCHASE = ["product_type_id", "purchase_order_number", "purchase_rate", "pcs_rate", "pcs", "less_wt", "net_mc",
  "total_amount", "mc", "mc_type", "wastage", "wastage_type"];
const NO_WEIGHT = ["purity_id", "gross_wt", "mc", "mc_type", "sale_mc", "sale_mc_type", "wastage", "wastage_type",
  "sale_wastage", "sale_wastage_type"];

// A Piece Rate Non-Tag Entry: not used, or derived (Purchase Piece Price = Purchase Value / Pcs; Total Amount = Sale Value).
const DIRECT_PIECE = ["purchase_rate", "less_wt", "net_mc", "pcs_rate", "total_amount"];

/** Form fields shown disabled for this kind of asset. The Purchase Value is typed only on a Piece Rate
 *  Non-Tag Entry, by a holder of sale:view_cost (``cost``). */
export function lockedFields(kind: AssetKind, cost = true): Set<string> {
  const s = new Set(ALWAYS_LOCKED);
  if (kind !== "direct" && kind !== "direct_piece") FROM_PURCHASE.forEach((f) => s.add(f));
  if (byPiece(kind)) NO_WEIGHT.forEach((f) => s.add(f));
  if (kind === "direct_piece") DIRECT_PIECE.forEach((f) => s.add(f));
  if (kind !== "direct_piece" || !cost) s.add("purchase_value");
  return s;
}

/** MC Types offered: a tagged piece keeps the tagging types; a direct entry also has %. */
export const mcTypesFor = (kind: AssetKind) => (kind === "direct" ? ["/gm", "%", "/pcs"] : ["/gm", "/pcs"]);

const IDS = ["product_type_id", "category_id", "subcategory_id", "purity_id", "section_id",
  "weight_range_id", "inward_type_id", "order_type_id", "product_label_id"] as const;
// H/M Charge and H/M Tax are no longer entered or edited (owner 2026-12-12, decision G).
const NUMBERS = ["pcs", "pcs_rate", "purchase_rate", "sale_price", "purchase_value", "gross_wt", "less_wt", "net_mc", "mc", "sale_mc", "wastage",
  "sale_wastage", "total_amount", "stone_pcs", "stone_wt", "stone_cost"] as const;
const TEXTS = ["name", "purchase_order_number", "rfid_tag_number", "tray_no", "huid", "product_video", "mc_type", "wastage_type",
  "sale_mc_type", "sale_wastage_type"] as const;
const FLAGS = ["allow_ecatalogue", "is_stone_product"] as const;
const LISTS = ["specifications", "additional_charges"] as const;

/** Every field the edit form sends (when changed). */
export const FORM_FIELDS: readonly string[] = [...IDS, ...NUMBERS, ...TEXTS, ...FLAGS, ...LISTS];

/** The form's values for an asset (ids from the nested references, numbers as numbers). */
export function formValues(p: EditableAsset): Record<string, unknown> {
  const ref = (r: Ref) => r?.id ?? null;
  return {
    product_type_id: ref(p.product_type), category_id: ref(p.category), subcategory_id: ref(p.subcategory),
    purity_id: ref(p.purity), section_id: ref(p.section),
    weight_range_id: ref(p.weight_range), inward_type_id: ref(p.inward_type), order_type_id: ref(p.order_type),
    product_label_id: ref(p.product_label), dealer_id: ref(p.dealer),
    ...Object.fromEntries(NUMBERS.map((f) => [f, Number((p as unknown as Record<string, unknown>)[f] ?? 0)])),
    // A Piece-line piece tagged before Stage 2 has no Sale Piece Price yet: shown empty.
    sale_price: (p as { sale_price?: string | null }).sale_price == null ? null : Number((p as { sale_price?: string | null }).sale_price),
    // Not sent to users without sale:view_cost: shown empty, never taken as 0.
    purchase_value: (p as { purchase_value?: string | null }).purchase_value == null ? null : Number((p as { purchase_value?: string | null }).purchase_value),
    ...Object.fromEntries(TEXTS.map((f) => [f, String((p as unknown as Record<string, unknown>)[f] ?? "")])),
    ...Object.fromEntries(FLAGS.map((f) => [f, Boolean((p as unknown as Record<string, unknown>)[f])])),
    specifications: (p.specifications ?? []).map((s) => ({ name: s.name, value: s.value })),
    additional_charges: (p.additional_charges ?? []).map((c) => ({ ...c, pieces: Number(c.pieces ?? 0), value: Number(c.value ?? 0) })),
  };
}

const blank = (v: unknown) => v === null || v === undefined || v === "";

function norm(field: string, v: unknown): unknown {
  if ((IDS as readonly string[]).includes(field)) return blank(v) ? null : Number(v);
  if ((NUMBERS as readonly string[]).includes(field)) return blank(v) ? null : Number(v);
  if ((FLAGS as readonly string[]).includes(field)) return Boolean(v);
  if ((LISTS as readonly string[]).includes(field)) return JSON.stringify(v ?? []);
  return blank(v) ? "" : String(v);
}

/** The changed, editable fields as the API expects them (numbers as strings). */
export function editPayload(kind: AssetKind, values: Record<string, unknown>, original: Record<string, unknown>,
  cost = true): Record<string, unknown> {
  const locked = lockedFields(kind, cost);
  const out: Record<string, unknown> = {};
  for (const f of FORM_FIELDS) {
    if (locked.has(f) || !(f in values)) continue;
    const now = norm(f, values[f]);
    if (now === norm(f, original[f])) continue;
    if ((NUMBERS as readonly string[]).includes(f)) out[f] = now === null ? null : String(now);
    else if ((LISTS as readonly string[]).includes(f)) out[f] = values[f] ?? [];
    else out[f] = now;
  }
  return out;
}

/** The selling price's label for this kind of asset. */
export const salePriceLabel = (kind: AssetKind) => (kind === "piece" ? "Sale Piece Price" : "Sale Value");

/** A Piece-line piece needs a Sale Piece Price > 0, a Piece Rate Non-Tag Entry a Sale Value > 0; elsewhere a
 *  Sale Rate >= 0 (0 = priced at sale). */
export function salePriceProblem(kind: AssetKind, v: unknown): string | null {
  const n = blank(v) ? null : Number(v);
  if (kind === "piece") return n !== null && n > 0 ? null : "Sale Piece Price must be greater than 0.";
  if (kind === "direct_piece") {
    return n !== null && n > 0 ? null : "Sale Value is required and must be greater than 0 (the total of the entry).";
  }
  if (n === null) return "Enter a Sale Value (0 = priced at sale).";
  return n >= 0 ? null : "Sale Value cannot be negative.";
}

export const EDIT_REASON_MIN = 5;
export const editReasonProblem = (reason: unknown) =>
  String(reason ?? "").trim().length >= EDIT_REASON_MIN ? null : "Enter the reason for this edit (min 5 characters).";

// ---------- Change History ----------

export interface HistoryEntry {
  id: number;
  action: string;
  created_at: string;
  actor_name: string;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
}

const ACTION_LABELS: Record<string, string> = {
  create: "Added (Non-Tag Entry)",
  edit: "Edited",
  purchase_rate_amend: "Rate changed by purchase amendment",
  purchase_value_recalc: "Purchase Value recalculated",
  purchase_value_amend: "Purchase Value changed by purchase amendment",
  purchase_purity_amend: "Purity corrected by purchase amendment",
  void: "Voided",
  sold: "Sold",
  returned_to_stock: "Returned to stock (bill cancelled)",
};

const FIELD_LABELS: Record<string, string> = {
  name: "Product Name", huid: "HUID", rfid_tag_number: "RFID Tag Number", tray_no: "Tray Number", product_type_id: "Product Type",
  category_id: "Category", subcategory_id: "Subcategory", section_id: "Section", purity_id: "Purity",
  floor_id: "Floor", weight_range_id: "Weight Range", inward_type_id: "Inward Type", order_type_id: "Order Type",
  product_label_id: "Product Label", purchase_order_number: "Purchase / Order Number", pcs: "Pcs",
  pcs_rate: "Piece Rate", purchase_rate: "Purchase Rate", sale_price: "Sale Value / Sale Piece Price",
  purchase_value: "Purchase Value", gross_wt: "Gross Wt", less_wt: "Less Wt",
  net_wt: "Net Wt", pure_wt: "Pure Wt", avail_wt: "Available Wt", mc: "P.MC", mc_type: "P.MC Type",
  net_mc: "Total P.MC", sale_mc: "Sale MC", sale_mc_type: "Sale MC Type", wastage: "P.Wst",
  wastage_type: "P.Wst Type", sale_wastage: "Sale Wst", sale_wastage_type: "Sale Wst Type", hm_charge: "H/M Charge", hm_tax_pct: "H/M Tax (%)", hm_with_tax: "HM With Tax",
  total_amount: "Total Amount", is_stone_product: "Is Stone Product", stone_pcs: "Stone Pcs",
  stone_wt: "Stone Wt", stone_cost: "Stone Cost", specifications: "Specifications",
  additional_charges: "Additional Charges", product_video: "Product Video", allow_ecatalogue: "Allow E-Catalogue",
  brand: "Brand", description: "Description", status: "Status",
};
// Bookkeeping keys of an audit entry, not field changes; net_sale_mc is the internal Sale MC
// amount, never shown (Phase 3: no visible Net Sale MC).
const NOT_FIELDS = new Set(["tag", "reason", "receipt_no", "line_no", "unit", "receipt_number", "purchase_item_id", "net_sale_mc",
  "after_void_of", "after_edit_of", "bill_no", "sale_id"]);

export interface HistoryRow {
  key: number;
  when: string;
  who: string;
  action: string;
  changes: { field: string; from: string; to: string }[];
  reason: string;
}

const show = (v: unknown) => (blank(v) ? "—" : typeof v === "object" ? JSON.stringify(v) : String(v));

/** Audit entries as rows: what changed (from → to), by whom, when and why. */
export function historyRows(entries: HistoryEntry[]): HistoryRow[] {
  return entries.map((e) => {
    const before = e.before ?? {};
    const after = e.after ?? {};
    const keys = [...new Set([...Object.keys(before), ...Object.keys(after)])]
      .filter((k) => !NOT_FIELDS.has(k) && (e.action !== "create" || k in after));
    return {
      key: e.id,
      when: e.created_at,
      who: e.actor_name || "—",
      action: ACTION_LABELS[e.action] ?? e.action,
      changes: e.action === "create" ? [] : keys.map((k) => ({ field: FIELD_LABELS[k] ?? k, from: show(before[k]), to: show(after[k]) })),
      // A Purchase Value recalculation says which change on the line caused it.
      reason: String(after.reason ?? (after.after_void_of ? `After Tag ${after.after_void_of} was voided`
        : after.after_edit_of ? `After Tag ${after.after_edit_of} was edited`
        : e.action === "purchase_value_amend" && after.receipt_no ? `Purchase ${after.receipt_no} amended`
        : after.bill_no ? `Bill ${after.bill_no}` : "")),
    };
  });
}

export interface Specification { name: string; value: string }

/** "Size: 5", or the name alone when the value only repeats it ("SIZE 1.14") or is empty. */
export const specificationText = ({ name, value }: Specification) => (!value || name.includes(value) ? name : `${name}: ${value}`);

/** A copy of the chosen entry goes on the piece; the same one is not added twice. */
export function addSpecification(on: Specification[], chosen: Specification): Specification[] {
  return on.some((s) => s.name === chosen.name && s.value === chosen.value) ? on : [...on, { name: chosen.name, value: chosen.value }];
}

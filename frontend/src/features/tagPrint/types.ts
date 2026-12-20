/**
 * Tag Printing (P5): the shapes of the P3 / P4 / P4a / P5 API (`/api/tag-print/...`).
 * Types only: no runtime code, so the pure modules and their tests can import it freely.
 * The server is authoritative for every value; nothing here is computed in the browser.
 */

export type FieldKey =
  | "qr_code" | "shop_code" | "product" | "pcs" | "tag_number" | "subproduct" | "mrp"
  | "gross_wt" | "net_wt" | "purity" | "item_name" | "section" | "huid";

/** Catalogue order (the editor's order and the server's `CATALOG`). */
export const FIELD_KEYS: readonly FieldKey[] = [
  "qr_code", "shop_code", "product", "pcs", "tag_number", "subproduct", "mrp",
  "gross_wt", "net_wt", "purity", "item_name", "section", "huid",
];

export type Flag = "left" | "right";
export type Rotation = 0 | 90 | 180 | 270;
export type FontKey = "sans" | "serif" | "mono";
export type Align = "left" | "center" | "right";
export type ErrorLevel = "L" | "M" | "Q" | "H";

export interface BoxField {
  enabled: boolean;
  flag: Flag;
  x: number; // percent of the flag, one decimal
  y: number;
  w: number;
  h: number;
  rotation: Rotation;
  /** The numbered position (1-9) the field occupies; absent = placed freely (before the editor). */
  slot?: number;
}

export interface QrField extends BoxField {
  error_level: ErrorLevel;
}

export interface TextField extends BoxField {
  caption: string;
  font: FontKey;
  size_pt: number;
  bold: boolean;
  italic: boolean;
  align: Align;
}

export type TemplateFields = { qr_code: QrField } & { [K in Exclude<FieldKey, "qr_code">]: TextField };

export interface Template {
  fields: TemplateFields;
}

/** P3 schema 1 physical settings: historical versions only (they can be read, never saved). */
export interface PhysicalV1 {
  label_width_mm: number | null;
  label_height_mm: number | null;
  flag_split_mm: number | null;
  gap_mm: number | null;
  offset_x_mm: number;
  offset_y_mm: number;
}

/** P5 schema 2 (P0 V2 design section 11): every dimension carries its provenance. */
export type MeasurementStatus = "measured" | "estimated" | "unconfirmed";

export interface MeasurementMethod {
  instrument: string;
  accuracy_mm: number | null;
  samples_mm: number[] | null;
  span_mm: number | null;
  intervals: number | null;
  note: string | null;
}

export interface Measurement {
  value_mm: number | null;
  value_range_mm: [number, number] | null;
  unit: "mm";
  status: MeasurementStatus;
  method: MeasurementMethod | null;
  recorded_by_user_id: number | null;
  recorded_at: string | null;
}

export interface LayoutInput {
  value_mm: number;
  unit: "mm";
  kind: "layout_input";
  rationale: string;
  /** Absent = "candidate": a proposed value awaiting the owner's approval. */
  approval?: "candidate" | "owner_approved";
  selected_by_user_id: number | null;
  selected_at: string | null;
}

export const GEOMETRY_MEASUREMENT_KEYS = [
  "liner_width_mm", "body_offset_x_mm", "tag_width_mm", "tag_height_mm", "body_width_mm", "body_height_mm",
  "tail_length_mm", "tail_width_mm", "tail_offset_mm", "corner_radius_mm", "flag_split_mm", "gap_mm", "pitch_mm",
] as const;
export type GeometryMeasurementKey = (typeof GEOMETRY_MEASUREMENT_KEYS)[number];

export type Geometry = { [K in GeometryMeasurementKey]: Measurement | null } & {
  tail_direction: string | null;
  tail_alignment: string | null;
  split_kind: string | null;
};

export const LAYOUT_KEYS = ["margin_left_mm", "margin_right_mm", "margin_top_mm", "margin_bottom_mm", "keepout_width_mm"] as const;
export type LayoutKey = (typeof LAYOUT_KEYS)[number];

export interface PrinterSettings {
  printer_serial: string | null;
  printer_model: string | null;
  printer_firmware: string | null;
  media_detection: string | null;
  print_method: string | null;
  sensor_position_mm: Measurement | null;
  page_basis: string | null;
  print_rotation_deg: number | null;
  min_legible_pt: number | null;
  min_qr_module_dots: number | null;
  offset_x_mm: number;
  offset_y_mm: number;
}

export interface Physical {
  geometry: Geometry;
  layout: { [K in LayoutKey]: LayoutInput | null };
  printer: PrinterSettings;
}

/** The configuration the page edits and saves: always schema 2 (the server refuses schema 1). */
export interface TagPrintConfig {
  schema: 2;
  template: Template;
  shop: { shop_code: string };
  physical: Physical;
}

export interface CatalogField {
  key: FieldKey;
  label: string;
  kind: "qr" | "text";
  default_enabled: boolean;
  default_caption: string;
  has_source: boolean;
  source: string;
}

export interface ConfigWarning {
  code: string;
  message: string;
  fields?: string[] | null;
}

export interface TagPrintConfigOut {
  version: number; // 0 = never saved (the approved defaults)
  saved_at: string | null;
  saved_by_user_id: number | null;
  saved_by_name: string | null;
  config_sha256: string | null;
  config: TagPrintConfig;
  defaults: { template: Template; slots: Record<FieldKey, number> };
  catalog: CatalogField[];
  warnings: ConfigWarning[];
  limits: Record<string, unknown>;
  /** Always 2 for what the page edits. */
  config_schema: number;
  /** 1 when the latest saved version is schema 1: `config` is then a schema-2 draft of it. */
  upgraded_from_schema: number | null;
  /** That schema-1 version's physical settings, exactly as saved (read-only). */
  legacy_physical_v1: PhysicalV1 | null;
  /** The numbered positions of the SAVED safe regions (server: `slots.py`). */
  positions: PositionsOut | null;
}

export interface SlotOut {
  number: number;
  flag: Flag;
  kind: "qr" | "text";
  /** Body coordinates in mm (before rounding to the percent grid). */
  rect: { x0: number; x1: number; y0: number; y1: number };
  /** Percent of the flag, one decimal, rounded inward: a box filling the position. */
  box: { x: number; y: number; w: number; h: number };
}

export interface PositionsOut {
  slot_model: string;
  default_slots: Record<FieldKey, number>;
  /** null while the safe regions are not defined (margins or keep-out missing). */
  slots: SlotOut[] | null;
}

export type ReadinessState = "BLOCKED" | "TEST_ONLY_ALLOWED" | "REAL_PRINT_ALLOWED";

export interface ReadinessBlocker {
  code: string;
  message: string;
  issue?: string;
  real_print_only?: boolean;
  reason?: string | null;
}

/** The first real labels under a limited P6 acceptance (P0 V2 20.5.1): the server counts and refuses. */
export interface PilotOut {
  acceptance_id: number;
  limit: number;
  requested: number;
  remaining: number;
  /** `ended`: the acceptance ended before the pilot passed; its labels stay used. */
  status: "open" | "awaiting_inspection" | "passed" | "ended";
  /** Its requests whose outcome nobody has reported: they hold up every other pilot label. */
  unresolved_requests: number[];
}

/** `GET /tag-print/physical/readiness`: derived on the server, never stored or trusted from here. */
export interface ReadinessOut {
  state: ReadinessState;
  config_version: number;
  config_schema: number | null;
  configured: boolean;
  not_configured_reason: string | null;
  f1v: string | null;
  f1e: string | null;
  f2: string | null;
  renderer: { text_fit_validated: boolean } & Record<string, unknown>;
  renderer_version: number;
  missing_fields: string[];
  estimated_fields: string[];
  unconfirmed_fields: string[];
  blockers: ReadinessBlocker[];
  confirmation: { id: number; lineage_id: number; basis: string; confirmed_at: string } | null;
  acceptance: { id: number; scope: string; accepted_at: string } | null;
  test_only_allowed: boolean;
  real_print_allowed: boolean;
  /** False (owner decision 2026-12-21): real tags do not wait for the P6 acceptance. */
  p6_required: boolean;
  pilot: PilotOut | null;
  owner_authority: { active_admins: number; unambiguous: boolean; identity_configured: boolean; you_are_owner: boolean };
  acknowledgements: Record<"measured" | "owner_baseline", string>;
  p6_acknowledgements: Record<"full" | "limited" | "layout", string>;
  owner_risk_decisions: Record<"O-8" | "O-9", { title: string; discrepancy: string; acknowledgement: string }>;
}

export interface VersionSummary {
  version: number;
  base_version: number;
  saved_at: string;
  saved_by_user_id: number;
  saved_by_name: string | null;
  config_sha256: string;
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

/** `GET /tag-print/preview` (P4a): read-only, records nothing. */
export interface PreviewOut {
  product_id: number;
  tag_number: string | null;
  status: string | null;
  printable: boolean;
  reason: string | null;
  config_version: number;
  fields: Record<FieldKey, { value: string | null; reason: string | null }>;
  label: { values: Partial<Record<FieldKey, string>>; suppressed: Partial<Record<FieldKey, string>> };
}

/** Label values as the server returns them: switched-on fields that print, already formatted. */
export type LabelValues = Partial<Record<FieldKey, string>>;

export interface LayoutOut {
  version: number;
  saved_at: string;
  config_sha256: string;
  shop: { shop_code: string };
  template: Template;
  physical: Physical;
  config_schema?: number;
  renderer_version?: number;
  readiness_state?: ReadinessState;
}

export interface CandidateOut {
  product_id: number;
  tag_number: string | null;
  printable: boolean;
  reason: string | null;
  would_be: "print" | "reprint";
  last_requested_at: string | null;
}

export interface LabelOut {
  position: number;
  product_id: number | null;
  tag_number: string;
  action: "print" | "reprint" | "test";
  values: LabelValues;
  suppressed: Partial<Record<FieldKey, string>>;
}

export interface PrintRequestOut {
  request_id: number;
  replayed: boolean;
  kind: "labels" | "test";
  requested_at: string;
  user_id: number;
  config_version: number;
  config_sha256: string;
  reason: string | null;
  test_only: boolean;
  marking: string | null;
  layout: { template: Template; physical: Physical | PhysicalV1 };
  renderer_version?: number;
  labels: LabelOut[];
  /** Pilot labels: hold for inspection, never attach or release (P0 V2 20.5.1). */
  pilot?: boolean;
}

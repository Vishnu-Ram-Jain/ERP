/**
 * Shapes of the P5 Tag Print Preview API (`GET /api/tag-print/print-preview[/test]`) and of the
 * renderer manifest. Types only.
 */
import type { CandidateOut, FieldKey, LabelOut, Physical, PilotOut, PositionsOut, ReadinessBlocker, ReadinessState, Template } from "./types.ts";

export interface ManifestFont {
  family_key: "sans" | "serif" | "mono";
  bold: boolean;
  italic: boolean;
  file: string;
  format: string;
  sha256: string;
  font_version: string;
  font_name: string;
  license: string;
  copyright: string;
  source: string;
  css_family: string;
  css_weight: number;
  css_style: "normal" | "italic";
  url: string;
  units_per_em: number;
  ascender: number;
  descender: number;
  line_gap: number;
  /** Advance widths (font units) of the label repertoire, from the same pinned file. */
  advances?: Record<string, number> | null;
}

export interface RendererManifest {
  renderer_version: number;
  fonts: ManifestFont[];
  metrics_sha256: string | null;
  repertoire: string;
  fit: { safety_margin: number; line_factor: number; disabled_features: string[] };
  qr: { quiet_zone_modules: number; module_rounding: string };
  page: { default_basis: "tag" | "liner"; dpi: number };
  bundled_families: string[];
  font_errors: { file: string; problems: string[] }[];
  text_fit_validated: boolean;
}

export interface DerivedOut {
  geometry_model: string;
  body: { x0: number; x1: number; y0: number; y1: number };
  band: { x0: number; x1: number; y0: number; y1: number } | null;
  flags: Record<"left" | "right", { x0: number; x1: number; y0: number; y1: number }>;
}

export interface FitFailure {
  product_id: number | null;
  tag_number: string | null;
  field: FieldKey;
  code: string;
  needed_mm?: number;
  available_mm?: number;
  codepoint?: string;
  font?: string;
}

export interface PrintPreviewOut {
  kind: "labels" | "test";
  config_version: number;
  config_sha256: string;
  saved_at: string;
  config_schema: number;
  shop: { shop_code: string };
  template: Template;
  physical: Physical;
  derived: DerivedOut | null;
  positions?: PositionsOut | null;
  readiness: {
    state: ReadinessState;
    configured: boolean;
    not_configured_reason: string | null;
    missing_fields: string[];
    blockers: ReadinessBlocker[];
    layout_issues: { code: string; message: string; fields: string[] }[];
    test_only_allowed: boolean;
    real_print_allowed: boolean;
    p6_required?: boolean;
    pilot?: PilotOut | null;
    acceptance_scope?: "full" | "limited" | null;
  };
  renderer: RendererManifest;
  marking: string | null;
  items: CandidateOut[];
  selected_count: number;
  printable_count: number;
  representative: LabelOut | null;
  representative_fit: FitFailure[] | null;
}

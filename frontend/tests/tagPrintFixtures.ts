/**
 * Shared fixtures for the Tag Printing (P5) tests: the approved default template exactly as
 * the server defines it (`tag_print/catalog.py default_template`, provisional coordinates).
 */
import {
  GEOMETRY_MEASUREMENT_KEYS, LAYOUT_KEYS, type CatalogField, type Physical, type TagPrintConfig, type Template,
  type TextField,
} from "../src/features/tagPrint/types.ts";

const text = (enabled: boolean, flag: "left" | "right", x: number, y: number, w: number, h: number, caption: string,
  o: { size?: number; bold?: boolean; align?: TextField["align"] } = {}): TextField => ({
  enabled, flag, x, y, w, h, rotation: 0, caption, font: "sans", size_pt: o.size ?? 6.0, bold: o.bold ?? false,
  italic: false, align: o.align ?? "left",
});

export function defaultTemplate(): Template {
  return { fields: {
    qr_code: { enabled: true, flag: "left", x: 3.0, y: 5.0, w: 45.0, h: 90.0, rotation: 0, error_level: "M" },
    shop_code: text(true, "left", 51.0, 5.0, 46.0, 22.0, "", { bold: true }),
    product: text(true, "left", 51.0, 30.0, 46.0, 35.0, ""),
    pcs: text(true, "left", 51.0, 70.0, 46.0, 25.0, "Pcs"),
    tag_number: text(true, "right", 3.0, 4.0, 94.0, 24.0, "", { size: 9.0, bold: true, align: "center" }),
    subproduct: text(true, "right", 3.0, 30.0, 94.0, 20.0, ""),
    mrp: text(true, "right", 3.0, 52.0, 94.0, 20.0, "MRP"),
    gross_wt: text(true, "right", 3.0, 74.0, 94.0, 22.0, "G.Wt"),
    net_wt: text(false, "right", 3.0, 74.0, 94.0, 22.0, "N.Wt"),
    purity: text(false, "left", 51.0, 70.0, 46.0, 25.0, "Purity"),
    item_name: text(false, "right", 3.0, 30.0, 94.0, 20.0, ""),
    section: text(false, "right", 3.0, 52.0, 94.0, 20.0, ""),
    huid: text(false, "right", 3.0, 52.0, 94.0, 20.0, "HUID"),
  } };
}

/** The server's schema-2 default physical block (`physical_schema.default_physical`): nothing measured. */
export function defaultPhysical(): Physical {
  const geometry = Object.fromEntries(GEOMETRY_MEASUREMENT_KEYS.map((k) => [k, null])) as unknown as Physical["geometry"];
  geometry.tail_direction = null;
  geometry.tail_alignment = null;
  geometry.split_kind = null;
  return {
    geometry,
    layout: Object.fromEntries(LAYOUT_KEYS.map((k) => [k, null])) as unknown as Physical["layout"],
    printer: {
      printer_serial: null, printer_model: null, printer_firmware: null, media_detection: null, print_method: null,
      sensor_position_mm: null, page_basis: null, print_rotation_deg: null, min_legible_pt: null,
      min_qr_module_dots: null, offset_x_mm: 0, offset_y_mm: 0,
    },
  };
}

export function defaultConfig(): TagPrintConfig {
  return { schema: 2, template: defaultTemplate(), shop: { shop_code: "" }, physical: defaultPhysical() };
}

export const LABELS = {
  qr_code: "QR Code", shop_code: "Shop Code", product: "Product", pcs: "Pcs", tag_number: "Tag No.",
  subproduct: "Subproduct", mrp: "MRP", gross_wt: "Gross Wt.", net_wt: "Net Wt.", purity: "Purity",
  item_name: "Item Name", section: "Section", huid: "HUID",
} as const;

export const CATALOG: CatalogField[] = Object.entries(LABELS).map(([key, label]) => ({
  key: key as CatalogField["key"], label, kind: key === "qr_code" ? "qr" : "text", default_enabled: true,
  default_caption: "", has_source: true, source: "",
}));

/**
 * Tag Print Configuration editor state (P5): pure functions, no React, no network.
 *
 * - dirty check, Discard Changes and Restore Defaults (template only: Design v5 D4);
 * - client mirrors of the server's template / shop validation (P3 C-2..C-8) and warnings
 *   (W-1..W-4), for instant feedback only: the server validates every save again and its answer
 *   wins. Physical warnings (schema 2: missing or inconsistent measurements, printer limits) are
 *   computed by the server only; the editor does not change the physical block (P5 increment 1),
 *   so the saved version's physical warnings apply to the editor as well (`withServerWarnings`);
 * - mapping of the server's `details.field_errors` (dotted paths) onto the editor.
 *
 * The wording of every warning is identical to the server's (`tag_print/catalog.py`).
 */
import {
  FIELD_KEYS, type BoxField, type CatalogField, type ConfigWarning, type FieldKey, type TagPrintConfig,
  type Template, type TextField,
} from "./types.ts";

export const CAPTION_MAX = 20;
export const SHOP_CODE_MAX = 12;
export const SIZE_PT_MIN = 4;
export const SIZE_PT_MAX = 24;
const EPS = 1e-9;

export function clone<T>(v: T): T {
  return JSON.parse(JSON.stringify(v)) as T;
}

/** Canonical JSON (sorted keys) so that key order never makes a config look changed. */
export function canonical(v: unknown): string {
  if (Array.isArray(v)) return `[${v.map(canonical).join(",")}]`;
  if (v && typeof v === "object") {
    const o = v as Record<string, unknown>;
    return `{${Object.keys(o).sort().map((k) => `${JSON.stringify(k)}:${canonical(o[k])}`).join(",")}}`;
  }
  return JSON.stringify(v);
}

export function isDirty(editor: TagPrintConfig, saved: TagPrintConfig): boolean {
  return canonical(editor) !== canonical(saved);
}

/** Discard Changes: the last saved configuration, as a fresh copy. Persists nothing. */
export function discard(saved: TagPrintConfig): TagPrintConfig {
  return clone(saved);
}

/** Restore Defaults (D4): the approved template; Shop Code and physical settings are kept as
 *  they are in the editor. Changes the editor only; persists nothing. Always schema 2. */
export function restoreDefaults(editor: TagPrintConfig, defaultTemplate: Template): TagPrintConfig {
  return { schema: 2, template: clone(defaultTemplate), shop: clone(editor.shop), physical: clone(editor.physical) };
}

const isText = (key: FieldKey) => key !== "qr_code";

function oneDecimal(v: number): boolean {
  return Math.abs(v * 10 - Math.round(v * 10)) <= 1e-6;
}

/** Printable characters only (Python `str.isprintable`'s spirit: no control or separator
 *  characters other than the ordinary space). */
export function isPrintableText(v: string): boolean {
  return !/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}\p{Cs}\p{Co}\p{Cn}]/u.test(v) && !/[\p{Zs}]/u.test(v.replace(/ /g, ""));
}

/**
 * Client validation, keyed by the server's dotted paths (`template.fields.mrp.size_pt`,
 * `shop.shop_code`, `template.fields`). Empty = nothing found here; the server decides.
 */
export function validate(cfg: TagPrintConfig, labels: Partial<Record<FieldKey, string>> = {}): Record<string, string> {
  const errors: Record<string, string> = {};
  const f = cfg.template.fields;
  for (const key of FIELD_KEYS) {
    const field = f[key] as BoxField;
    const label = labels[key] ?? key;
    const at = (prop: string, msg: string) => { errors[`template.fields.${key}.${prop}`] = `${label} ${msg}`; };
    for (const p of ["x", "y", "w", "h"] as const) {
      const v = field[p];
      if (typeof v !== "number" || !Number.isFinite(v)) { at(p, "must be a number."); continue; }
      if (p === "w" || p === "h" ? !(v > 0 && v <= 100) : !(v >= 0 && v <= 100)) {
        at(p, p === "w" || p === "h" ? "must be more than 0 and at most 100." : "must be between 0 and 100.");
      } else if (!oneDecimal(v)) at(p, "can have at most 1 decimal place.");
    }
    if (field.x + field.w > 100 + EPS || field.y + field.h > 100 + EPS) {
      errors[`template.fields.${key}`] = `${label}: the box must fit inside its flag (x + w and y + h at most 100).`;
    }
    if (isText(key)) {
      const t = field as TextField;
      if (t.caption.length > CAPTION_MAX) at("caption", `caption must be at most ${CAPTION_MAX} characters.`);
      else if (!isPrintableText(t.caption)) at("caption", "caption can only contain printable characters.");
      if (!(t.size_pt >= SIZE_PT_MIN && t.size_pt <= SIZE_PT_MAX)) at("size_pt", `font size must be between ${SIZE_PT_MIN} and ${SIZE_PT_MAX}.`);
      else if (!oneDecimal(t.size_pt)) at("size_pt", "font size can have at most 1 decimal place.");
    }
  }
  if (!f.qr_code.enabled && !f.tag_number.enabled) {
    errors["template.fields"] = "QR Code and Tag No. cannot both be switched off: a tag must carry at least one way to identify the piece.";
  }
  const shop = cfg.shop.shop_code.trim();
  if (shop.length > SHOP_CODE_MAX) errors["shop.shop_code"] = `Shop Code must be at most ${SHOP_CODE_MAX} characters.`;
  else if (!isPrintableText(shop)) errors["shop.shop_code"] = "Shop Code can only contain printable characters.";
  return errors;
}

function overlap(a: BoxField, b: BoxField): boolean {
  return a.flag === b.flag && a.x < b.x + b.w - EPS && b.x < a.x + a.w - EPS && a.y < b.y + b.h - EPS && b.y < a.y + a.h - EPS;
}

/** The warning codes the client mirrors (template and shop only). */
export const CLIENT_WARNING_CODES: readonly string[] = ["shop_code_blank", "qr_code_off", "tag_number_off", "fields_overlap"];

/** Client mirror of the server's template / shop warnings (`catalog.warnings`): same codes, order
 *  and wording. Physical warnings come from the server (`withServerWarnings`). */
export function warnings(cfg: TagPrintConfig, labels: Partial<Record<FieldKey, string>>): ConfigWarning[] {
  const f = cfg.template.fields;
  const out: ConfigWarning[] = [];
  if (f.shop_code.enabled && !cfg.shop.shop_code.trim()) {
    out.push({ code: "shop_code_blank", message: "Shop Code is switched on but has not been set, so it will not print." });
  }
  if (!f.qr_code.enabled) out.push({ code: "qr_code_off", message: "QR Code is off: scanners will not be able to read these tags." });
  if (!f.tag_number.enabled) out.push({ code: "tag_number_off", message: "Tag No. is off: staff will have to rely on the QR Code." });
  const on = FIELD_KEYS.filter((k) => f[k].enabled);
  on.forEach((ka, i) => {
    for (const kb of on.slice(i + 1)) {
      const a = f[ka] as BoxField;
      if (overlap(a, f[kb] as BoxField)) {
        out.push({ code: "fields_overlap", message: `${labels[ka] ?? ka} and ${labels[kb] ?? kb} overlap on the ${a.flag} flag.` });
      }
    }
  });
  return out;
}

/** The editor's warnings: the client mirror, then the server's warnings it does not mirror
 *  (physical measurements, geometry, printer limits) for the saved version. */
export function withServerWarnings(client: ConfigWarning[], server: ConfigWarning[]): ConfigWarning[] {
  return [...client, ...server.filter((w) => !CLIENT_WARNING_CODES.includes(w.code))];
}

export function labelsOf(catalog: CatalogField[]): Partial<Record<FieldKey, string>> {
  return Object.fromEntries(catalog.map((c) => [c.key, c.label]));
}

export interface MappedErrors {
  /** Per field: property (or "_" for the whole field) -> message. */
  byField: Partial<Record<FieldKey, Record<string, string>>>;
  shop?: string;
  /** Messages that belong to no single field (e.g. C-2, physical, schema). */
  general: string[];
}

/** Map the server's (or the client mirror's) dotted `field_errors` onto the editor. */
export function mapFieldErrors(fieldErrors: Record<string, string> | undefined | null): MappedErrors {
  const out: MappedErrors = { byField: {}, general: [] };
  for (const [path, msg] of Object.entries(fieldErrors ?? {})) {
    const parts = path.split(".");
    if (parts[0] === "template" && parts[1] === "fields" && parts.length >= 3 && (FIELD_KEYS as readonly string[]).includes(parts[2])) {
      const key = parts[2] as FieldKey;
      (out.byField[key] ??= {})[parts[3] ?? "_"] = msg;
    } else if (parts[0] === "shop") {
      out.shop = msg;
    } else {
      out.general.push(msg);
    }
  }
  return out;
}

/** Set one property of one field, returning a new configuration (the editor is immutable). */
export function setField<K extends FieldKey>(
  cfg: TagPrintConfig, key: K, patch: Partial<TagPrintConfig["template"]["fields"][K]>,
): TagPrintConfig {
  return {
    ...cfg,
    template: { ...cfg.template, fields: { ...cfg.template.fields, [key]: { ...cfg.template.fields[key], ...patch } } },
  };
}

export function setShopCode(cfg: TagPrintConfig, shopCode: string): TagPrintConfig {
  return { ...cfg, shop: { ...cfg.shop, shop_code: shopCode } };
}

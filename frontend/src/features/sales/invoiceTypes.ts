/**
 * The saved invoice and the sale-invoice print settings as the API sends them (re-exported by api.ts). Kept free of
 * imports with side effects, so the layout rules that use them (invoiceFormat.ts, invoiceParts.ts) are unit-tested.
 */
import type { PrintColumn } from "../../core/printColumns.ts";

export type ArtworkKind = "heading" | "watermark";

export interface PrintSettings {
  general: {
    /** A4 only (owner 2026-12-24; Tag Printing apart). */
    company_name: string; address: string; gstin: string; invoice_title: string; paper_size: "A4";
    header_text: string; footer_message: string; terms: string; signature_label: string; show_logo: boolean;
  };
  columns: PrintColumn[];
  sections: Record<string, boolean>;
  /** Invoice formats (owner 2026-12-24): the physical print (pre-printed letterhead or plain paper). */
  physical: { letterhead: boolean; top_mm: number; bottom_mm: number; left_mm: number; right_mm: number };
  /** The branded digital copy (PDF, WhatsApp). */
  digital: {
    heading_line1: string; heading_line2: string; tagline: string;
    show_watermark: boolean; watermark_opacity: number; show_contact_footer: boolean;
  };
  contact: { phone1: string; phone2: string; email: string; address: string };
}

export interface PrintSettingsOut {
  document_type: string;
  version: number;
  has_logo: boolean;
  /** The GSTIN is the one of the shop's GST registration (Settings → GST). */
  gstin_from_registration: boolean;
  settings: PrintSettings;
  defaults: PrintSettings;
  catalogue: { key: string; heading: string; visible: boolean; mandatory: boolean }[];
  /** Which digital-copy images are uploaded. */
  artwork: Record<ArtworkKind, boolean>;
  /** The Terms on the back of the shop's letterhead, offered when the Terms are empty. */
  standard_terms: string;
}

export interface Invoice {
  bill_no: string;
  bill_date: string;
  /** When the bill was saved, shop time ("1:27 PM"). */
  bill_time?: string;
  status: string;
  cancelled_at: string | null;
  /** Date of the latest bill edit (owner 2026-12-12): printed as "Revised on <date>". */
  revised_on?: string | null;
  party_type: string;
  b2b: boolean;
  supply: string;
  seller: { name: string; address: string; gstin: string; state_code?: string; trade_name?: string; registered_address?: string; issued_from?: string };
  buyer: { name: string; code: string; mobile: string; address: string; state: string; gstin: string };
  employee_name?: string;
  silver_rate: string | null;
  cgst_rate: string;
  sgst_rate: string;
  igst_rate: string;
  lines: {
    serial: number; tag: string; category: string; description: string; hsn: string; purity: string | null; pcs: number;
    gross_wt: string; net_wt: string; rate: string | null; silver_rate?: string | null; wastage: string; wastage_type: string; wastage_wt: string;
    sale_mc: string; mc_type: string; mc_value: string; pricing: string; sale_value: string; discount: string;
    amount: string; delivered: boolean;
  }[];
  exchange: { serial: number; description: string; own_product?: boolean; gross_wt: string; less_wt: string; net_wt: string; purity_pct: string; rate_per_g: string; value: string }[];
  payments: { date: string; kind: string; mode: string; amount: string; reference: string }[];
  subtotal: string;
  line_discount: string;
  bill_discount: string;
  taxable_value: string;
  cgst: string;
  sgst: string;
  igst: string;
  bill_total: string;
  exchange_value: string;
  net_payable: string;
  exchange_excess: string;
  excess_settlement: string;
  excess_payout_mode: string;
  amount_paid: string;
  credit_used: string;
  amount_due: string;
  due_date: string | null;
  payment_status: string;
  delivery_status: string;
  order_no?: string;
  order_advance?: string;
  /** Savings Scheme (Batch C): paid from a disbursement (mode "Chit", never money). */
  scheme_paid?: string;
  scheme?: SchemeOnBill | null;
  scheme_ref?: string;
  /** A Repair order's bill: the Amount Charged (taxable), and what was repaired. It has no lines. */
  repair_charge?: string | null;
  repair_summary?: string;
  /** The service (SAC) code of the repair charge. */
  repair_code?: string;
  /** GST Phase 1B, on the saved copy of a tax invoice. */
  revision_no?: number;
  place_of_supply?: string;
  delivery_address?: string;
  supply_date?: string | null;
  round_off?: string;
  added_to?: string;
  replaces?: string;
  /** The Bill Statement: the bill as it is today, not a tax invoice. */
  statement?: boolean;
}

export interface PrintableInvoice {
  invoice: Invoice; settings: PrintSettings; settings_version: number; has_logo: boolean;
  has_heading_artwork?: boolean; has_watermark?: boolean;
  /** The saved tax invoice this is a copy of; its images come from it. Null: built from the bill now. */
  document_id?: number | null;
}

export interface SchemeOnBill {
  disbursement_id: number; disb_no: string; chit_id: number; chit_no: string; adjustment_type: string; amount: string;
  waiver: string; covered_grams: string; grams: string | null; rate: string | null; rounding: string; reversed: boolean;
}

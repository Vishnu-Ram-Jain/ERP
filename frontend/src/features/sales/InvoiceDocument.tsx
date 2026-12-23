import type { CSSProperties } from "react";
import dayjs from "dayjs";
import { couponLabel } from "../coupons/couponRules";
import type { Invoice, PrintSettings } from "./api";
import { amountInWords, invoiceRates, paise } from "./saleRules";

/**
 * The printed sale invoice, laid out by the print settings (decision 4: amounts come from
 * the bill's own saved copies; layout, columns and sections from the current settings).
 * The invoice data has no cost field, so no setting can print one.
 */
const m = (v: string | number | null | undefined) =>
  v == null || v === "" ? "" : Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const w3 = (v: string | number) => Number(v).toFixed(3);
type Line = Invoice["lines"][number];

const CELL: Record<string, (l: Line) => string> = {
  serial: (l) => String(l.serial),
  tag: (l) => l.tag,
  category: (l) => l.category,
  description: (l) => l.description,
  hsn: (l) => l.hsn,
  purity: (l) => (l.purity ? String(Number(l.purity)) : ""),
  gross_wt: (l) => w3(l.gross_wt),
  net_wt: (l) => (Number(l.net_wt) > 0 ? w3(l.net_wt) : `${l.pcs} pcs`),
  rate: (l) => m(l.rate),
  wastage: (l) => (l.pricing === "calculated" && Number(l.wastage_wt) ? `${w3(l.wastage_wt)} g` : ""),
  sale_mc: (l) => (l.pricing === "calculated" ? m(l.mc_value) : ""),
  sale_value: (l) => m(l.sale_value),
  discount: (l) => (Number(l.discount) ? m(l.discount) : ""),
  amount: (l) => m(l.amount),
};
/** The cell of a repair bill's single service line. */
function repairCell(key: string, inv: Invoice, hasDescription: boolean): string {
  if (key === "serial") return "1";
  if (key === "sale_value" || key === "amount") return m(inv.repair_charge ?? 0);
  if (key === "description" || (key === "category" && !hasDescription)) return `Repair charges${inv.repair_summary ? `: ${inv.repair_summary}` : ""}`;
  if (key === "category") return "Repair";
  return "";
}
const NUMERIC = new Set(["gross_wt", "net_wt", "rate", "wastage", "sale_mc", "sale_value", "discount", "amount", "purity"]);

export function InvoiceDocument({ invoice: inv, settings, logoUrl, preview = false, coupon }: {
  invoice: Invoice; settings: PrintSettings; logoUrl?: string | null; preview?: boolean;
  /** The code of the bill's coupon: it names the discount line (ERP-DEV-094). */
  coupon?: string;
}) {
  const g = settings.general;
  const sec = settings.sections;
  const a5 = g.paper_size === "A5";
  const cols = settings.columns.filter((c) => c.visible);
  const base: CSSProperties = { fontSize: a5 ? 10 : 12, color: "#111", fontFamily: "Arial, Helvetica, sans-serif" };
  const td: CSSProperties = { border: "1px solid #999", padding: a5 ? "2px 3px" : "3px 5px", verticalAlign: "top" };
  const cancelled = inv.status === "cancelled";
  const intra = inv.supply !== "inter";
  const mixedRates = invoiceRates(inv.silver_rate, inv.lines);
  // A saved bill prints the seller details copied onto it (decision 3); the preview shows the settings being edited.
  const seller = preview ? { name: g.company_name, address: g.address, gstin: g.gstin } : inv.seller;
  const tot = (label: string, value: string, strong = false) => (
    <tr><td style={{ ...td, border: "none", textAlign: "right" }}>{strong ? <b>{label}</b> : label}</td>
      <td style={{ ...td, border: "none", textAlign: "right", width: 110 }}>{strong ? <b>{m(value)}</b> : m(value)}</td></tr>
  );

  return (
    // Owner 2026-12-12: always portrait. On screen the page has the paper's shape (A4 210 x 297 mm,
    // A5 148 x 210 mm); printed, it fills the printable area of the portrait page.
    <div className={`invoice-page invoice-${a5 ? "a5" : "a4"}`} style={{
      ...base, position: "relative", background: "#fff", boxSizing: "border-box", margin: "0 auto",
      width: a5 ? "148mm" : "210mm", minHeight: a5 ? "210mm" : "297mm", padding: a5 ? "6mm" : "10mm",
      boxShadow: "0 1px 6px rgba(0,0,0,0.18)",
    }}>
      <style>{"@media print { .invoice-page { width: auto !important; min-height: 0 !important; padding: 0 !important; box-shadow: none !important; } }"}</style>
      {cancelled && (
        <div style={{ position: "absolute", inset: 0, display: "grid", placeItems: "center", pointerEvents: "none" }}>
          <div style={{ transform: "rotate(-30deg)", fontSize: a5 ? 56 : 90, color: "rgba(220,38,38,0.22)", fontWeight: 800, border: "6px solid rgba(220,38,38,0.22)", padding: "0 24px" }}>CANCELLED</div>
        </div>
      )}
      <div style={{ display: "flex", gap: 12, alignItems: "center", borderBottom: "2px solid #111", paddingBottom: 6 }}>
        {g.show_logo && logoUrl && <img src={logoUrl} alt="" style={{ maxHeight: a5 ? 48 : 70, maxWidth: 140 }} />}
        <div style={{ flex: 1 }}>
          <div style={{ fontSize: a5 ? 16 : 22, fontWeight: 700 }}>{seller.name || "—"}</div>
          <div style={{ whiteSpace: "pre-line" }}>{seller.address}</div>
          {seller.gstin && <div>GSTIN: <b>{seller.gstin}</b></div>}
          {g.header_text && <div style={{ whiteSpace: "pre-line", marginTop: 2 }}>{g.header_text}</div>}
        </div>
        <div style={{ textAlign: "right" }}>
          <div style={{ fontSize: a5 ? 14 : 18, fontWeight: 700 }}>{g.invoice_title || "Tax Invoice"}</div>
          <div>Bill No: <b>{inv.bill_no}</b></div>
          <div>Date: {dayjs(inv.bill_date).format("DD-MM-YYYY")}</div>
          {inv.order_no && <div>Order No: <b>{inv.order_no}</b></div>}
          {inv.due_date && Number(inv.amount_due) > 0 && <div>Due Date: <b>{dayjs(inv.due_date).format("DD-MM-YYYY")}</b></div>}
          {!cancelled && inv.revised_on && <div style={{ fontWeight: 700 }}>Revised on {dayjs(inv.revised_on).format("DD-MM-YYYY")}</div>}
          {cancelled && <div style={{ color: "#dc2626", fontWeight: 700 }}>CANCELLED{inv.cancelled_at ? ` ${dayjs(inv.cancelled_at).format("DD-MM-YYYY")}` : ""}</div>}
        </div>
      </div>

      <div style={{ display: "flex", justifyContent: "space-between", padding: "6px 0", gap: 12 }}>
        <div>
          <div style={{ color: "#555" }}>Bill to</div>
          <div><b>{inv.buyer.name}</b>{inv.buyer.code ? ` (${inv.buyer.code})` : ""}</div>
          {sec.customer_contact && <>
            {inv.buyer.mobile && <div>Mobile: {inv.buyer.mobile}</div>}
            {inv.buyer.address && <div style={{ whiteSpace: "pre-line" }}>{inv.buyer.address}</div>}
          </>}
          {inv.buyer.state && <div>State: {inv.buyer.state}</div>}
          {inv.buyer.gstin && <div>GSTIN: <b>{inv.buyer.gstin}</b></div>}
        </div>
        <div style={{ textAlign: "right" }}>
          <div>Supply: {intra ? "Intra-state" : "Inter-state"}</div>
          {/* ERP-DEV-070: a revised bill may price items at different rates. With one rate the label is
              unchanged; with several, every rate names its own items (lines priced at the bill's rate,
              including older lines without a saved rate, under the header rate). */}
          {mixedRates.length === 0
            ? inv.silver_rate && <div>Silver rate: ₹{m(inv.silver_rate)}/g</div>
            : mixedRates.map(([r, serials]) => <div key={r}>Silver rate ({serials.length === 1 ? "item" : "items"} {serials.join(", ")}): ₹{m(r)}/g</div>)}
          {inv.employee_name && <div>Sales person: {inv.employee_name}</div>}
          {sec.delivery_info && <div>Delivery: {({ delivered: "Delivered", partly_delivered: "Partly delivered", not_delivered: "Not delivered" } as Record<string, string>)[inv.delivery_status] ?? inv.delivery_status}</div>}
        </div>
      </div>

      <table style={{ width: "100%", borderCollapse: "collapse" }}>
        <thead>
          <tr>{cols.map((c) => <th key={c.key} style={{ ...td, background: "#f1f1f1", textAlign: NUMERIC.has(c.key) ? "right" : "left" }}>{c.heading}</th>)}</tr>
        </thead>
        <tbody>
          {inv.lines.map((l) => (
            <tr key={l.serial}>{cols.map((c) => <td key={c.key} style={{ ...td, textAlign: NUMERIC.has(c.key) ? "right" : "left" }}>{(CELL[c.key] ?? (() => ""))(l)}</td>)}</tr>
          ))}
          {/* A Repair order's bill (owner 2026-12-22): one service line, no goods. A SAC code can go in the HSN column later. */}
          {inv.repair_charge != null && (
            <tr>{cols.map((c) => <td key={c.key} style={{ ...td, textAlign: NUMERIC.has(c.key) ? "right" : "left" }}>{repairCell(c.key, inv, cols.some((x) => x.key === "description"))}</td>)}</tr>
          )}
        </tbody>
      </table>

      {sec.exchange_breakdown && inv.exchange.length > 0 && (
        <table style={{ width: "100%", borderCollapse: "collapse", marginTop: 6 }}>
          <thead><tr>{["#", "Old silver", "Gross", "Less", "Net", "Purity %", "Rate/g", "Value"].map((h) => <th key={h} style={{ ...td, background: "#f7f7f7" }}>{h}</th>)}</tr></thead>
          <tbody>{inv.exchange.map((x) => (
            <tr key={x.serial}>
              <td style={td}>{x.serial}</td><td style={td}>{x.description || "Old silver"}</td>
              <td style={{ ...td, textAlign: "right" }}>{w3(x.gross_wt)}</td><td style={{ ...td, textAlign: "right" }}>{w3(x.less_wt)}</td>
              <td style={{ ...td, textAlign: "right" }}>{w3(x.net_wt)}</td><td style={{ ...td, textAlign: "right" }}>{Number(x.purity_pct)}</td>
              <td style={{ ...td, textAlign: "right" }}>{m(x.rate_per_g)}</td><td style={{ ...td, textAlign: "right" }}>{m(x.value)}</td>
            </tr>))}</tbody>
        </table>
      )}

      <div style={{ display: "flex", justifyContent: "space-between", gap: 12, marginTop: 6 }}>
        <div style={{ flex: 1 }}>
          <div style={{ fontStyle: "italic" }}>{amountInWords(paise(inv.bill_total))}</div>
          {sec.payment_breakdown && inv.payments.length > 0 && (
            <div style={{ marginTop: 6 }}>
              <b>Payments</b>
              {inv.payments.map((p, i) => (
                <div key={i}>{p.kind === "refund" ? "Refund" : "Paid"} · {p.mode} ₹{m(p.amount)}{sec.payment_references && p.reference ? ` (${p.reference})` : ""} · {dayjs(p.date).format("DD-MM-YYYY")}</div>
              ))}
            </div>
          )}
        </div>
        <table style={{ borderCollapse: "collapse" }}>
          <tbody>
            {tot("Subtotal", inv.subtotal)}
            {Number(inv.line_discount) > 0 && tot(coupon ? couponLabel(coupon) : "Less: Discount", inv.line_discount)}
            {Number(inv.bill_discount) !== 0 && tot("Less: Discount", inv.bill_discount)}
            {tot("Taxable Value", inv.taxable_value)}
            {intra ? <>{tot(`CGST @ ${Number(inv.cgst_rate)}%`, inv.cgst)}{tot(`SGST @ ${Number(inv.sgst_rate)}%`, inv.sgst)}</> : tot(`IGST @ ${Number(inv.igst_rate)}%`, inv.igst)}
            {tot("Bill Total", inv.bill_total, true)}
            {Number(inv.exchange_value) > 0 && tot("Less: Old silver", inv.exchange_value)}
            {tot("Net Payable", inv.net_payable, true)}
            {Number(inv.exchange_excess) > 0 && tot(inv.excess_settlement === "cash" ? `Excess paid to you (${inv.excess_payout_mode})` : "Excess credited to your balance", inv.exchange_excess)}
            {Number(inv.order_advance) > 0 && tot(`Less: Advance (Order ${inv.order_no})`, inv.order_advance!)}
            {Number(inv.scheme_paid) > 0 && tot(`Less: Chit (${inv.scheme_ref})`, inv.scheme_paid!)}
            {sec.payment_breakdown && tot("Paid", inv.amount_paid)}
            {sec.payment_breakdown && Number(inv.credit_used) > 0 && tot("Credit used", inv.credit_used)}
            {sec.payment_breakdown && tot("Balance Due", inv.amount_due, true)}
          </tbody>
        </table>
      </div>

      {sec.terms && g.terms && <div style={{ marginTop: 10, whiteSpace: "pre-line", fontSize: a5 ? 9 : 11 }}><b>Terms</b><br />{g.terms}</div>}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-end", marginTop: 24 }}>
        <div>{sec.footer && g.footer_message}</div>
        {sec.signature && <div style={{ textAlign: "center", minWidth: 180 }}><div style={{ height: a5 ? 28 : 40 }} /><div style={{ borderTop: "1px solid #111" }}>{g.signature_label || "Authorised Signatory"}</div><div>for {seller.name}</div></div>}
      </div>
    </div>
  );
}

/** Sample data for the settings preview (no real bill). */
export const SAMPLE_INVOICE: Invoice = {
  bill_no: "S2627-00001", bill_date: dayjs().format("YYYY-MM-DD"), status: "active", cancelled_at: null, party_type: "customer",
  b2b: false, supply: "intra", seller: { name: "", address: "", gstin: "" },
  buyer: { name: "Sample Customer", code: "MCUST000001", mobile: "9876543210", address: "Manikonda, Hyderabad", state: "Telangana", gstin: "" },
  silver_rate: "185.00", cgst_rate: "1.500", sgst_rate: "1.500", igst_rate: "0.000",
  lines: [
    { serial: 1, tag: "TRG0001", category: "Rings", description: "Silver ring", hsn: "711311", purity: "92.5", pcs: 1, gross_wt: "6.000", net_wt: "6.000", rate: "171.13", wastage: "5", wastage_type: "%", wastage_wt: "0.300", sale_mc: "15", mc_type: "/gm", mc_value: "90.00", pricing: "calculated", sale_value: "1168.12", discount: "0.00", amount: "1168.12", delivered: true },
    { serial: 2, tag: "TPC0001", category: "Gifts", description: "Silver coin", hsn: "711311", purity: null, pcs: 1, gross_wt: "0.000", net_wt: "0.000", rate: null, wastage: "0", wastage_type: "", wastage_wt: "0.000", sale_mc: "0", mc_type: "", mc_value: "0.00", pricing: "fixed", sale_value: "500.00", discount: "0.00", amount: "500.00", delivered: true },
  ],
  exchange: [{ serial: 1, description: "Old anklets", gross_wt: "10.000", less_wt: "0.500", net_wt: "9.500", purity_pct: "80.000", rate_per_g: "148.00", value: "1406.00" }],
  payments: [{ date: dayjs().format("YYYY-MM-DD"), kind: "payment", mode: "UPI", amount: "200.00", reference: "UPI 12345" }],
  subtotal: "1668.12", line_discount: "0.00", bill_discount: "33.36", taxable_value: "1634.76", cgst: "24.52", sgst: "24.52", igst: "0.00",
  bill_total: "1683.80", exchange_value: "1406.00", net_payable: "277.80", exchange_excess: "0.00", amount_paid: "200.00", credit_used: "0.00",
  amount_due: "77.80", due_date: dayjs().add(30, "day").format("YYYY-MM-DD"), excess_settlement: "", excess_payout_mode: "",
  payment_status: "partly_paid", delivery_status: "delivered",
};

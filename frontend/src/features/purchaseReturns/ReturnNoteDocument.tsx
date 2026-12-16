import type { CSSProperties } from "react";
import dayjs from "dayjs";
import { balanceText } from "@/features/dealers/balance";
import type { ReturnDetail, ReturnItem, ReturnPrintSettings } from "./api";

/**
 * The printed Purchase Return Note (D8, owner 2026-12-16): the return's own frozen data
 * (dealer, purchase and piece details as saved); layout, columns, sections and the company
 * header from the current print settings. Cancelled notes are marked; an edited note shows
 * its version. An operational document between the shop and its dealer, not a tax document.
 */
const m = (v: string | number | null | undefined) =>
  v == null || v === "" ? "" : Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const w3 = (v: string | number) => Number(v).toFixed(3);
const snap = (it: ReturnItem, k: string) => String(it.snapshot?.[k] ?? "");

const CELL: Record<string, (it: ReturnItem, i: number) => string> = {
  serial: (_it, i) => String(i + 1),
  tag: (it) => (it.kind === "tagged" ? snap(it, "tag_number") : `Untagged (line ${snap(it, "line_no")})`),
  purchase: (it) => snap(it, "receipt_no"),
  category: (it) => snap(it, "category"),
  subcategory: (it) => snap(it, "subcategory"),
  qty: (it) => String(it.qty),
  gross_wt: (it) => (it.weighted ? w3(it.gross_wt) : ""),
  net_wt: (it) => (it.weighted ? w3(it.net_wt) : ""),
  purity: (it) => (snap(it, "purity") ? String(Number(snap(it, "purity"))) : ""),
  pure_wt: (it) => (it.weighted ? w3(it.pure_wt) : ""),
  mc: (it) => (it.weighted ? m(it.mc_amount) : ""),
  purchase_value: (it) => m(it.purchase_value),
  settle_metal: (it) => (Number(it.debit_metal) ? w3(it.debit_metal) : ""),
  settle_value: (it) => (Number(it.settle_value) ? m(it.settle_value) : ""),
};
const NUMERIC = new Set(["qty", "gross_wt", "net_wt", "purity", "pure_wt", "mc", "purchase_value", "settle_metal", "settle_value"]);
const TOTAL: Record<string, (r: ReturnDetail) => string> = {
  qty: (r) => String(r.total_pcs),
  gross_wt: (r) => w3(r.gross_wt),
  net_wt: (r) => w3(r.net_wt),
  pure_wt: (r) => w3(r.pure_wt),
  mc: (r) => m(r.mc_total),
  purchase_value: (r) => m(r.purchase_value),
  settle_metal: (r) => w3(r.settle_metal),
  settle_value: (r) => m(r.settle_amount),
};

export function ReturnNoteDocument({ ret, settings, logoUrl }: {
  ret: ReturnDetail; settings: ReturnPrintSettings; logoUrl?: string | null;
}) {
  const g = settings.general;
  const sec = settings.sections;
  const a5 = g.paper_size === "A5";
  const cols = settings.columns.filter((c) => c.visible);
  const base: CSSProperties = { fontSize: a5 ? 10 : 12, color: "#111", fontFamily: "Arial, Helvetica, sans-serif" };
  const td: CSSProperties = { border: "1px solid #999", padding: a5 ? "2px 3px" : "3px 5px", verticalAlign: "top" };
  const cancelled = ret.status === "cancelled";
  const doc = ret.document ?? {};
  const row = (label: string, value: string, strong = false) => (
    <tr><td style={{ ...td, border: "none", textAlign: "right" }}>{strong ? <b>{label}</b> : label}</td>
      <td style={{ ...td, border: "none", textAlign: "right", width: 140 }}>{strong ? <b>{value}</b> : value}</td></tr>
  );

  return (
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
          {sec.company_details && <>
            <div style={{ fontSize: a5 ? 16 : 22, fontWeight: 700 }}>{g.company_name || "—"}</div>
            <div style={{ whiteSpace: "pre-line" }}>{g.address}</div>
            {g.contact && <div>{g.contact}</div>}
            {g.gstin && <div>GSTIN: <b>{g.gstin}</b></div>}
          </>}
          {g.header_text && <div style={{ whiteSpace: "pre-line", marginTop: 2 }}>{g.header_text}</div>}
        </div>
        <div style={{ textAlign: "right" }}>
          <div style={{ fontSize: a5 ? 14 : 18, fontWeight: 700 }}>{g.title || "Purchase Return Note"}</div>
          <div>Return ID: <b>{ret.return_no}</b></div>
          <div>Date: {dayjs(ret.return_date).format("DD-MM-YYYY")}</div>
          {!cancelled && ret.version > 1 && <div style={{ fontWeight: 700 }}>Revised (version {ret.version})</div>}
          {cancelled && <div style={{ color: "#dc2626", fontWeight: 700 }}>CANCELLED{ret.cancelled_at ? ` ${dayjs(ret.cancelled_at).format("DD-MM-YYYY")}` : ""}</div>}
        </div>
      </div>

      <div style={{ display: "flex", justifyContent: "space-between", padding: "6px 0", gap: 12 }}>
        <div>
          <div style={{ color: "#555" }}>Returned to</div>
          <div><b>{doc.dealer_name || ret.dealer_name}</b>{doc.short_code ? ` (${doc.short_code})` : ""}</div>
          {sec.dealer_contact && doc.contact_number && <div>Contact: {doc.contact_number}</div>}
          {sec.dealer_address && doc.address && <div style={{ whiteSpace: "pre-line" }}>{doc.address}</div>}
          {sec.dealer_gstin && doc.gstin && <div>GSTIN: {doc.gstin}</div>}
        </div>
        <div style={{ textAlign: "right" }}>
          <div>Settlement: <b>{ret.method_label}</b></div>
          {sec.reason && <div>Reason: {ret.reason}</div>}
        </div>
      </div>

      <table style={{ width: "100%", borderCollapse: "collapse" }}>
        <thead>
          <tr>{cols.map((c) => <th key={c.key} style={{ ...td, background: "#f1f5f9", textAlign: NUMERIC.has(c.key) ? "right" : "left" }}>{c.heading}</th>)}</tr>
        </thead>
        <tbody>
          {ret.items.map((it, i) => (
            <tr key={`${it.kind}-${it.product_id ?? it.purchase_item_id}-${i}`}>
              {cols.map((c) => <td key={c.key} style={{ ...td, textAlign: NUMERIC.has(c.key) ? "right" : "left" }}>{CELL[c.key]?.(it, i) ?? ""}</td>)}
            </tr>
          ))}
          <tr>
            {cols.map((c, i) => (
              <td key={c.key} style={{ ...td, fontWeight: 700, textAlign: NUMERIC.has(c.key) ? "right" : "left" }}>
                {i === 0 ? "Total" : TOTAL[c.key]?.(ret) ?? ""}
              </td>
            ))}
          </tr>
        </tbody>
      </table>

      <div style={{ display: "flex", justifyContent: "space-between", gap: 12, marginTop: 8 }}>
        <div style={{ flex: 1 }}>
          {sec.purchase_application && ret.applications.length > 0 && <>
            <div style={{ fontWeight: 700, marginBottom: 2 }}>Adjusted against</div>
            <table style={{ borderCollapse: "collapse" }}>
              <tbody>
                {ret.applications.map((a, i) => (
                  <tr key={i}>
                    <td style={td}>{a.target === "purchase" ? `Purchase ${a.ref}` : "Owed by the dealer on this note"}</td>
                    <td style={{ ...td, textAlign: "right" }}>{Number(a.value) ? `₹${m(a.value)}` : ""}</td>
                    <td style={{ ...td, textAlign: "right" }}>{Number(a.metal) ? `${w3(a.metal)} g` : ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>}
          {sec.remarks && ret.remark && <div style={{ marginTop: 6 }}>Remarks: {ret.remark}</div>}
          {ret.amount_reason && <div style={{ marginTop: 2 }}>Agreed amount: {ret.amount_reason}</div>}
        </div>
        <table style={{ borderCollapse: "collapse" }}>
          <tbody>
            {row("Metal debited", `${w3(ret.settle_metal)} g`, true)}
            {row("Amount debited", `₹${m(ret.settle_amount)}`, true)}
            {sec.balance && <>
              {row("Balance before", `${balanceText(ret.balance_before_value, "value")} · ${balanceText(ret.balance_before_metal, "metal")}`)}
              {row("Balance after", `${balanceText(ret.balance_after_value, "value")} · ${balanceText(ret.balance_after_metal, "metal")}`, true)}
            </>}
          </tbody>
        </table>
      </div>

      {sec.signature && (
        <div style={{ display: "flex", justifyContent: "space-between", marginTop: a5 ? 28 : 48 }}>
          <div style={{ borderTop: "1px solid #111", paddingTop: 2, minWidth: 140, textAlign: "center" }}>{g.dealer_signature_label}</div>
          <div style={{ borderTop: "1px solid #111", paddingTop: 2, minWidth: 140, textAlign: "center" }}>{g.signature_label}</div>
        </div>
      )}
      {sec.footer && g.footer_message && <div style={{ textAlign: "center", marginTop: 10, color: "#555" }}>{g.footer_message}</div>}
    </div>
  );
}

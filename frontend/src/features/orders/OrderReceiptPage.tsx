/** /products/orders/:id/print: an Order Receipt on A4 (?event=n; default the latest: the cancellation, or the newest advance). Not a tax invoice. */
import { useEffect, type CSSProperties } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { Alert, Button, Space, Spin } from "antd";
import { PrinterOutlined } from "@ant-design/icons";
import { useShopBranding } from "@/components/receiptBranding";
import { errorMessage } from "@/core/api";
import { amountInWords, paise } from "@/features/sales/saleRules";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";
import { useOrderReceipt } from "./api";

const td: CSSProperties = { border: "1px solid #999", padding: "3px 6px", verticalAlign: "top" };
const right: CSSProperties = { ...td, textAlign: "right" };

export function OrderReceiptPage() {
  const { id } = useParams();
  const [params] = useSearchParams();
  const { data: r, error } = useOrderReceipt(Number(id), params.get("event"));
  const brand = useShopBranding();
  useEffect(() => { if (r) document.title = `${r.kind === "cancellation" ? "Cancellation Receipt" : "Order Receipt"} ${r.receipt_no}`; }, [r]);
  if (error) return <Alert type="error" showIcon message={errorMessage(error, "Receipt not found")} style={{ margin: 24 }} />;
  if (!r || brand.loading) return <div style={{ display: "grid", placeItems: "center", padding: 80 }}><Spin size="large" /></div>;
  const cancelled = r.kind === "cancellation";
  const repair = r.order_type === "repair";
  const line = (label: string, v: string, strong = false) => (
    <tr style={{ fontWeight: strong ? 700 : 400 }}><td style={{ padding: "2px 12px 2px 0", textAlign: "right" }}>{label}</td><td style={{ textAlign: "right", minWidth: 100 }}>₹{fmtMoney(v)}</td></tr>
  );
  return (
    <div style={{ background: "#e5e7eb", minHeight: "100vh", padding: 16 }}>
      <style>{`@page { size: A4 portrait; margin: 10mm; } @media print { .no-print { display: none !important; } body, html { background: #fff !important; } .print-wrap { padding: 0 !important; background: #fff !important; min-height: 0 !important; } .receipt { width: auto !important; min-height: 0 !important; padding: 0 !important; box-shadow: none !important; } }`}</style>
      <Space className="no-print" style={{ marginBottom: 12, width: "100%", justifyContent: "center" }}>
        <Button type="primary" icon={<PrinterOutlined />} onClick={() => window.print()}>Print (A4)</Button>
        <Button onClick={() => window.close()}>Close</Button>
      </Space>
      <div className="receipt" style={{ position: "relative", background: "#fff", width: "210mm", minHeight: "297mm", boxSizing: "border-box", margin: "0 auto", padding: "10mm", fontSize: 12.5, color: "#111", fontFamily: "Arial, Helvetica, sans-serif", boxShadow: "0 1px 6px rgba(0,0,0,0.18)" }}>
        <div style={{ display: "flex", justifyContent: "space-between", gap: 12, borderBottom: "2px solid #111", paddingBottom: 6 }}>
          <div style={{ display: "flex", gap: 12, alignItems: "center" }}>
            {brand.logoUrl && <img src={brand.logoUrl} alt="" style={{ maxHeight: 70, maxWidth: 140 }} />}
            <div><div style={{ fontSize: 17, fontWeight: 700 }}>{r.seller.name || "—"}</div><div style={{ whiteSpace: "pre-line" }}>{r.seller.address}</div>
              {r.seller.gstin && <div>GSTIN: <b>{r.seller.gstin}</b></div>}</div>
          </div>
          <div style={{ textAlign: "right" }}>
            <div style={{ fontSize: 15, fontWeight: 700 }}>{cancelled ? `${repair ? "Repair" : "Order"} Cancellation Receipt` : repair ? "Repair Order Receipt" : "Order Receipt"}</div>
            <div style={{ fontWeight: 700 }}>Not a tax invoice</div>
            <div>Order ID: <b>{r.order_no}</b></div><div>Receipt: {r.receipt_no}</div><div>Date: {fmtDate(r.receipt_date)}</div>
            {r.status === "cancelled" && <div style={{ color: "#dc2626", fontWeight: 700 }}>ORDER CANCELLED</div>}
          </div>
        </div>
        <div style={{ display: "flex", justifyContent: "space-between", gap: 12, padding: "8px 0" }}>
          <div><div style={{ color: "#555" }}>Customer</div><b>{r.customer_name}</b><div>Mobile: {r.customer_mobile}</div><div style={{ whiteSpace: "pre-line" }}>{r.customer_address}</div></div>
          <div style={{ textAlign: "right" }}><div>Ordered on {fmtDate(r.order_date)}</div><div>Expected delivery: <b>{fmtDate(r.delivery_date)}</b></div>{r.employee_name && <div>Order taken by: {r.employee_name}</div>}</div>
        </div>
        <table style={{ width: "100%", borderCollapse: "collapse" }}>
          <thead><tr>{["#", "Item", "Purity", "Size", "Qty", "Approx. wt/pc", "Estimate"].map((h) => <th key={h} style={{ ...td, background: "#f1f1f1", textAlign: ["Qty", "Approx. wt/pc", "Estimate"].includes(h) ? "right" : "left" }}>{h}</th>)}</tr></thead>
          <tbody>{r.items.map((i) => (
            <tr key={i.line_no}>
              <td style={td}>{i.line_no}</td>
              <td style={td}><b>{i.category || i.description}</b>{i.category && i.description && !i.category.split(" / ").includes(i.description) && <div style={{ color: "#555" }}>{i.description}</div>}{i.instructions && <div style={{ fontSize: 10.5 }}>Note: {i.instructions}</div>}</td>
              <td style={td}>{i.purity || "—"}</td><td style={td}>{i.size || "—"}</td><td style={right}>{i.qty}</td>
              <td style={right}>{i.approx_wt ? `${Number(i.approx_wt).toFixed(3)} g` : "—"}</td><td style={right}>{fmtMoney(i.estimate)}</td>
            </tr>))}</tbody>
        </table>
        <div style={{ display: "flex", justifyContent: "space-between", gap: 12, marginTop: 8 }}>
          <div style={{ flex: 1 }}>
            {cancelled ? <>
              <b>{r.settlement === "refund" ? `Refunded to you: ₹${fmtMoney(r.amount)}` : r.settlement === "credit" ? `Kept as your credit with us: ₹${fmtMoney(r.amount)}` : "No advance to give back"}</b>
              {r.cancel_reason && <div>Reason: {r.cancel_reason}</div>}
            </> : <b>Received now: ₹{fmtMoney(r.amount)}</b>}
            <div style={{ fontStyle: "italic" }}>{amountInWords(paise(r.amount))}</div>
            <div>{r.payments.map((p) => `${p.mode} ₹${fmtMoney(p.amount)}`).join(", ")}</div>
            {r.remark && <div style={{ marginTop: 6 }}>Notes: {r.remark}</div>}
          </div>
          <table><tbody>{cancelled ? <>{line("Total advance received", r.advance_total)}{line(r.settlement === "credit" ? "Kept as credit" : "Refunded", r.amount, true)}</>
            : <>{line("Estimated price", r.estimate_total)}{line("Total advance received", r.advance_total)}{line("Balance (estimate)", r.balance, true)}</>}</tbody></table>
        </div>
        {cancelled ? <div style={{ marginTop: 10, fontSize: 10.5, color: "#333" }}>This order is cancelled. The whole advance is settled as shown above; nothing more is due either way.</div>
        : <div style={{ marginTop: 10, fontSize: 10.5, color: "#333" }}>
          {repair ? <>Advance received for a repair service. The estimate is a guide: the repair charge is agreed when the work is done.
            This receipt is for the amount received. The tax invoice at delivery shows GST on the full repair charge, and this
            advance is deducted from the invoice total. Please bring this receipt when you collect your item.</>
            : <>The estimate is a guide: the final price depends on the finished weight and the work done. This receipt is for the amount received.
          The tax invoice at delivery shows GST on the full price, and this advance is deducted from the invoice total. Please bring this receipt when you collect your order.</>}
        </div>}
        <div style={{ display: "flex", justifyContent: "space-between", marginTop: 40 }}>
          <div style={{ borderTop: "1px solid #111", minWidth: 140, textAlign: "center" }}>Customer</div>
          <div style={{ borderTop: "1px solid #111", minWidth: 160, textAlign: "center" }}>for {r.seller.name}</div>
        </div>
      </div>
    </div>
  );
}

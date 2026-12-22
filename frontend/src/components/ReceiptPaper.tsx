/**
 * The A4 page of a printed receipt or voucher (owner 2026-12-22), drawn like the Tax Invoice and the Order Receipt:
 * Print / Close bar, the seller header (logo, name, address, GSTIN), the document block on the right, a CANCELLED
 * watermark when cancelled, and the signature line. Long tables repeat their header on every printed page.
 */
import type { CSSProperties, ReactNode } from "react";
import { Alert, Button, Space, Spin } from "antd";
import { PrinterOutlined } from "@ant-design/icons";

export const cell: CSSProperties = { border: "1px solid #999", padding: "3px 6px", verticalAlign: "top", overflowWrap: "anywhere" };
export const cellR: CSSProperties = { ...cell, textAlign: "right", whiteSpace: "nowrap" };
export const headCell = (right = false): CSSProperties => ({ ...cell, background: "#f1f1f1", textAlign: right ? "right" : "left" });

export function PrintState({ error, message }: { error?: unknown; message: string }) {
  if (error) return <Alert type="error" showIcon message={message} style={{ margin: 24 }} />;
  return <div style={{ display: "grid", placeItems: "center", padding: 80 }}><Spin size="large" /></div>;
}

export function ReceiptPaper({ seller, logoUrl, headerText, title, subtitle, docLines, cancelledText, children, signLeft, signRight }: {
  seller: { name: string; address: string; gstin: string };
  logoUrl?: string | null;
  headerText?: string;
  title: string;
  subtitle: string;
  docLines: ReactNode[];
  cancelledText?: string | null;
  children: ReactNode;
  signLeft: string;
  signRight: string;
}) {
  return (
    <div className="print-wrap" style={{ background: "#e5e7eb", minHeight: "100vh", padding: 16 }}>
      <style>{`@page { size: A4 portrait; margin: 10mm; }
@media print { .no-print { display: none !important; } body, html { background: #fff !important; }
  .print-wrap { padding: 0 !important; background: #fff !important; min-height: 0 !important; }
  .receipt-page { width: auto !important; min-height: 0 !important; padding: 0 !important; box-shadow: none !important; } }
.receipt-page table { width: 100%; border-collapse: collapse; } .receipt-page thead { display: table-header-group; }
.receipt-page tr { page-break-inside: avoid; }
* { -webkit-print-color-adjust: exact; print-color-adjust: exact; }`}</style>
      <Space className="no-print" style={{ marginBottom: 12, width: "100%", justifyContent: "center" }}>
        <Button type="primary" icon={<PrinterOutlined />} onClick={() => window.print()}>Print (A4 portrait)</Button>
        <Button onClick={() => window.close()}>Close</Button>
      </Space>
      <div className="receipt-page" style={{ position: "relative", background: "#fff", width: "210mm", minHeight: "297mm", boxSizing: "border-box",
        margin: "0 auto", padding: "10mm", fontSize: 12, color: "#111", fontFamily: "Arial, Helvetica, sans-serif", boxShadow: "0 1px 6px rgba(0,0,0,0.18)" }}>
        {cancelledText && (
          <div style={{ position: "absolute", inset: 0, display: "grid", placeItems: "center", pointerEvents: "none" }}>
            <div style={{ transform: "rotate(-30deg)", fontSize: 90, color: "rgba(220,38,38,0.22)", fontWeight: 800, border: "6px solid rgba(220,38,38,0.22)", padding: "0 24px" }}>CANCELLED</div>
          </div>
        )}
        <div style={{ display: "flex", gap: 12, alignItems: "center", borderBottom: "2px solid #111", paddingBottom: 6 }}>
          {logoUrl && <img src={logoUrl} alt="" style={{ maxHeight: 70, maxWidth: 140 }} />}
          <div style={{ flex: 1 }}>
            <div style={{ fontSize: 22, fontWeight: 700 }}>{seller.name || "—"}</div>
            <div style={{ whiteSpace: "pre-line" }}>{seller.address}</div>
            {seller.gstin && <div>GSTIN: <b>{seller.gstin}</b></div>}
            {headerText && <div style={{ whiteSpace: "pre-line", marginTop: 2 }}>{headerText}</div>}
          </div>
          <div style={{ textAlign: "right" }}>
            <div style={{ fontSize: 18, fontWeight: 700 }}>{title}</div>
            <div style={{ fontWeight: 700 }}>{subtitle}</div>
            {docLines.map((l, i) => <div key={i}>{l}</div>)}
            {cancelledText && <div style={{ color: "#dc2626", fontWeight: 700 }}>{cancelledText}</div>}
          </div>
        </div>
        {children}
        <div style={{ display: "flex", justifyContent: "space-between", marginTop: 48 }}>
          <div style={{ borderTop: "1px solid #111", minWidth: 160, textAlign: "center", paddingTop: 2 }}>{signLeft}</div>
          <div style={{ borderTop: "1px solid #111", minWidth: 180, textAlign: "center", paddingTop: 2 }}>{signRight}</div>
        </div>
      </div>
    </div>
  );
}

import { useEffect, type CSSProperties } from "react";
import { useParams } from "react-router-dom";
import { Alert, Button, Space, Spin } from "antd";
import { PrinterOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { errorMessage } from "@/core/api";
import { useShopBranding } from "@/components/receiptBranding";
import { fmtMoney } from "@/features/sales/SalesListPage";
import { useChallan, type ChallanSide } from "./api";

const td: CSSProperties = { border: "1px solid #999", padding: "3px 5px", verticalAlign: "top" };
const num: CSSProperties = { ...td, textAlign: "right" };
const COPIES = ["Original: with the goods", "Duplicate: sending branch"];

function Side({ title, s }: { title: string; s: ChallanSide }) {
  return (
    <div style={{ flex: 1, border: "1px solid #999", padding: 8 }}>
      <div style={{ color: "#555" }}>{title}</div>
      <b>{s.shop ? `${s.shop}, ${s.branch}` : s.branch}</b>
      <div style={{ whiteSpace: "pre-line" }}>{s.address}</div>
      {s.phone && <div>Phone: {s.phone}</div>}
      {s.gstin && <div>GSTIN: {s.gstin}</div>}
    </div>
  );
}

/** /stock-transfers/:id/print: the saved delivery challan, one copy for the goods and one to keep. A4, no cost, no dealer. */
export function ChallanPage() {
  const { data, error, isLoading } = useChallan(Number(useParams().id));
  const branding = useShopBranding();
  const c = data?.challan;
  useEffect(() => { if (c) document.title = `Challan ${c.number}`; }, [c]);
  if (isLoading || branding.loading) return <div style={{ display: "grid", placeItems: "center", padding: 80 }}><Spin size="large" /></div>;
  if (!c) return <Alert type="error" showIcon message={errorMessage(error, "Transfer not found")} style={{ margin: 24 }} />;
  const anyOwner = c.lines.some((x) => x.owner);
  return (
    <div style={{ background: "#e5e7eb", minHeight: "100vh", padding: 16 }}>
      <style>{"@page { size: A4 portrait; margin: 8mm; } @media print { .no-print { display: none !important; } body, html { background: #fff !important; } .print-wrap { padding: 0 !important; background: #fff !important; } .challan { width: auto !important; min-height: 0 !important; padding: 0 !important; margin: 0 !important; box-shadow: none !important; } .challan + .challan { break-before: page; page-break-before: always; } }"}</style>
      <Space className="no-print" style={{ marginBottom: 12, width: "100%", justifyContent: "center" }}>
        <Button type="primary" icon={<PrinterOutlined />} onClick={() => window.print()}>Print 2 copies (A4 portrait)</Button>
        <Button onClick={() => window.close()}>Close</Button>
      </Space>
      <div className="print-wrap" style={{ overflowX: "auto" }}>
        {COPIES.map((copy) => (
          <div key={copy} className="challan" style={{ fontSize: 12, color: "#111", fontFamily: "Arial, Helvetica, sans-serif", background: "#fff", boxSizing: "border-box",
            margin: "0 auto 16px", width: "210mm", minHeight: "297mm", padding: "10mm", boxShadow: "0 1px 6px rgba(0,0,0,0.18)" }}>
            <div style={{ display: "flex", gap: 12, alignItems: "center", borderBottom: "2px solid #111", paddingBottom: 6 }}>
              {branding.logoUrl && <img src={branding.logoUrl} alt="" style={{ maxHeight: 60, maxWidth: 140 }} />}
              <div style={{ flex: 1 }}>
                <div style={{ fontSize: 20, fontWeight: 700 }}>{c.from.shop || c.from.branch}</div>
                {c.registered_name && c.registered_name !== c.from.shop && <div>{c.registered_name}</div>}
              </div>
              <div style={{ textAlign: "right" }}>
                <div style={{ fontSize: 18, fontWeight: 700 }}>{c.title}</div>
                <div>Number: <b>{c.number}</b></div>
                <div>Date: {dayjs(c.date).format("DD-MM-YYYY")}</div>
                <div>{copy}</div>
              </div>
            </div>
            <div style={{ display: "flex", gap: 8, margin: "8px 0" }}><Side title="From" s={c.from} /><Side title="To" s={c.to} /></div>
            <table style={{ width: "100%", borderCollapse: "collapse" }}>
              <thead><tr style={{ background: "#f1f5f9" }}>
                <th style={td}>S.No</th><th style={td}>Tag / Reference</th><th style={td}>Goods</th><th style={td}>HSN</th><th style={num}>Pieces</th>
                <th style={num}>Gross (g)</th><th style={num}>Net (g)</th><th style={num}>Purity %</th><th style={num}>Value ₹</th></tr></thead>
              <tbody>
                {c.lines.map((x) => (
                  <tr key={x.no} style={{ breakInside: "avoid" }}>
                    <td style={td}>{x.no}</td><td style={td}>{x.tag || x.ref}</td>
                    <td style={td}>{x.item}{x.owner && <div>Property of {x.owner}</div>}</td><td style={td}>{x.hsn}</td>
                    <td style={num}>{x.pieces || ""}</td><td style={num}>{Number(x.gross) ? x.gross : ""}</td><td style={num}>{Number(x.net) ? x.net : ""}</td>
                    <td style={num}>{x.purity ?? ""}</td><td style={num}>{fmtMoney(x.value)}</td>
                  </tr>))}
                <tr style={{ fontWeight: 700 }}><td style={td} colSpan={4}>Total</td><td style={num}>{c.totals.pieces}</td><td style={num}>{c.totals.gross}</td>
                  <td style={num}>{c.totals.net}</td><td style={num} /><td style={num}>{fmtMoney(c.totals.value)}</td></tr>
              </tbody>
            </table>
            <div style={{ marginTop: 8 }}>
              {c.notes.map((n) => <div key={n}>{n}</div>)}
              {c.rate && !c.value_rule && <div>Value: net weight × the silver rate of the day, ₹{c.rate} per gram{anyOwner || c.lines.some((x) => !Number(x.net)) ? ", or the value stated for goods without weight" : ""}.</div>}
              {c.carried_by && <div>Carried by: {c.carried_by}</div>}
              {c.vehicle_no && <div>Vehicle: {c.vehicle_no}</div>}
              {c.remark && <div>Remark: {c.remark}</div>}
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", marginTop: 56 }}>
              {["Sent by", "Carried by", "Received by"].map((x) => <div key={x} style={{ borderTop: "1px solid #111", paddingTop: 2, minWidth: 140, textAlign: "center" }}>{x}</div>)}
            </div>
          </div>))}
      </div>
    </div>
  );
}

import { Alert, Descriptions, Divider, Tag, Typography } from "antd";
import { Link } from "react-router-dom";
import dayjs from "dayjs";
import { SilverCodeSelect } from "@/features/gst/SilverCodeSelect";
import { PlannedDocuments } from "@/features/gst/PlannedDocuments";
import { MetalRows } from "@/features/dealerTransactions/MetalRows";
import type { MetalRow } from "@/features/dealerTransactions/settlementRules";
import { fmtMoney } from "@/features/sales/SalesListPage";
import type { SilverFigures, SilverOut, SilverPreview } from "./api";

/** Silver given to the dealer on a Cash and Carry purchase (owner 2026-12-26): what was given, its Metal Invoice, and
 *  Net Payable = the dealer's invoice - the Metal Invoice, both with GST. The backend works the invoice out. */
export function SilverGiven({ rows, onChange, on, code, onCode, readOnly, draft, figures, preview, error, saved, invoice, metalInvoice, net, dealerOwes }: {
  rows: MetalRow[]; onChange: (rows: MetalRow[]) => void; on: string; code: string | null; onCode: (code: string) => void; readOnly: boolean; draft: boolean;
  figures: SilverFigures | null; preview?: SilverPreview; error: string; saved: SilverOut | null;
  invoice: number; metalInvoice: number; net: number; dealerOwes: number;
}) {
  const gone = saved?.status === "cancelled";
  return (<>
    <Divider orientation="left" orientationMargin={0} style={{ margin: "14px 0 8px", fontSize: 13 }}>
      Silver given to the dealer {gone && <Tag color="red">Cancelled</Tag>}
    </Divider>
    {!readOnly && (
      <Typography.Paragraph type="secondary" style={{ fontSize: 12, marginBottom: 8 }}>
        Weigh the silver handed over with this purchase. Posting makes its Metal Invoice and takes it out of the Shop Metal
        Stock.{draft ? " A saved draft does not keep the silver: enter it when you use Save & Post." : ""}
      </Typography.Paragraph>
    )}
    {readOnly && !rows.length ? <Typography.Text type="secondary">None</Typography.Text>
      : <MetalRows rows={rows} onChange={onChange} readOnly={readOnly} addLabel="Add silver" />}
    {!readOnly && rows.length > 0 && <div style={{ marginTop: 8 }}><SilverCodeSelect on={on} value={code} saved={saved?.hsn_code} onChange={onCode} /></div>}
    {error && <Alert type="error" showIcon style={{ marginTop: 8 }} message={error} />}
    {figures && !error && (
      <Descriptions size="small" column={{ xs: 1, md: 3 }} style={{ marginTop: 10 }}>
        <Descriptions.Item label="Metal Invoice value">₹{fmtMoney(figures.taxable)} ({Number(figures.pure_wt).toFixed(3)} g × ₹{fmtMoney(figures.rate_per_gram)})</Descriptions.Item>
        <Descriptions.Item label={`GST ${Number(figures.tax_rate)}%`}>{figures.supply === "inter" ? `IGST ₹${fmtMoney(figures.igst)}`
          : `CGST ₹${fmtMoney(figures.cgst)} · SGST ₹${fmtMoney(figures.sgst)}`}</Descriptions.Item>
        <Descriptions.Item label="Metal Invoice total"><b>₹{fmtMoney(figures.total)}</b></Descriptions.Item>
        {readOnly && figures.hsn_code && <Descriptions.Item label="HSN code">{figures.hsn_code}</Descriptions.Item>}
        {saved && !draft && <Descriptions.Item label="Recorded as" span={3}>
          <Link to={`/dealers-transaction/${saved.transaction_id}`}>{saved.txn_no}</Link>&nbsp;on {dayjs(saved.txn_date).format("DD-MM-YYYY")}{saved.invoice_no ? ` · Metal Invoice ${saved.invoice_no}` : ""}</Descriptions.Item>}
      </Descriptions>
    )}
    {!error && !readOnly && <PlannedDocuments documents={preview?.documents} warnings={preview?.warnings} />}
    <div style={{ marginTop: 10, padding: "8px 10px", background: "#f0f9ff", borderRadius: 8 }}>
      Dealer's invoice with GST ₹{fmtMoney(invoice)} − Metal Invoice ₹{fmtMoney(metalInvoice)} = <b>Net Payable ₹{fmtMoney(net)}</b>
      {dealerOwes > 0 && <div>The silver is worth ₹{fmtMoney(dealerOwes)} more than the dealer's invoice. The dealer owes
        it: it stays on the dealer's balance and is received later in Dealer Transactions.</div>}
    </div>
  </>);
}

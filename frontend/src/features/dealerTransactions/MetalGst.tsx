/** GST on silver given to or received from a dealer (GST Phase 1B): what saving will do, the dealer's own invoice, and
 *  what a saved entry carries. The backend works the figures out; nothing here is a rule. */
import { useState } from "react";
import { Alert, App, Button, Card, Col, DatePicker, Descriptions, Input, InputNumber, Modal, Row, Tooltip } from "antd";
import dayjs from "dayjs";
import { errorMessage } from "@/core/api";
import { fmtMoney } from "@/features/sales/SalesListPage";
import { ddmmyyyy } from "@/features/gst/gstRules";
import { PlannedDocuments } from "@/features/gst/PlannedDocuments";
import { useAddSupplierInvoice, type DealerTxnDetail, type GstPreview, type MetalGstInfo, type SupplierGst } from "./api";

const L = ({ children }: { children: React.ReactNode }) => <div style={{ fontSize: 12, color: "#64748b", marginBottom: 4 }}>{children}</div>;
const taxes = (g: MetalGstInfo) => (g.supply === "inter" ? [["IGST", g.igst]] : [["CGST", g.cgst], ["SGST", g.sgst]]);

export function GstPreviewCard({ preview, error, pay }: { preview?: GstPreview; error: string; pay: boolean }) {
  if (error) return <Alert type="error" showIcon style={{ marginBottom: 12 }} message={error} />;
  const g = preview?.gst;
  if (!g && !preview?.documents.length && !preview?.warnings.length) return null;
  return (
    <Card size="small" title={pay ? "GST on the silver given" : "GST on the silver received"} style={{ marginBottom: 12 }}>
      {g && <Descriptions size="small" column={{ xs: 1, md: 3 }}>
        <Descriptions.Item label="Silver">{Number(g.pure_wt).toFixed(3)} g pure{pay ? ` at ₹${fmtMoney(g.rate_per_gram)}/g` : ""}</Descriptions.Item>
        <Descriptions.Item label="Taxable value">₹{fmtMoney(g.taxable)}</Descriptions.Item>
        <Descriptions.Item label={`GST ${Number(g.tax_rate)}%`}>{taxes(g).map(([n, v]) => `${n} ₹${fmtMoney(v)}`).join(" · ")}</Descriptions.Item>
        {Number(g.gst) > 0 && <Descriptions.Item span={3} label={pay ? "The dealer owes this GST" : "The shop owes this GST"}>
          {preview!.rows.map((r) => `₹${fmtMoney(r.value)} against ${r.ref}`).concat(Number(g.open_value) ? [`₹${fmtMoney(g.open_value)} stays open to settle in money`] : []).join(" · ")}</Descriptions.Item>}
      </Descriptions>}
      <PlannedDocuments documents={preview?.documents} warnings={preview?.warnings} />
    </Card>
  );
}

const AMOUNTS: { key: "taxable" | "cgst" | "sgst" | "igst" | "round_off"; label: string }[] = [
  { key: "taxable", label: "Taxable value" }, { key: "cgst", label: "CGST" }, { key: "sgst", label: "SGST" }, { key: "igst", label: "IGST" },
  { key: "round_off", label: "Round off" },
];

/** The dealer's own invoice for silver received. It starts with the ERP's figures; ``typed``: they were changed. */
export function SupplierInvoiceCard({ value, typed, chargesGst, onChange }: {
  value: SupplierGst; typed: boolean; chargesGst: boolean; onChange: (v: SupplierGst | null) => void;
}) {
  return (
    <Card size="small" title="The dealer's invoice for this silver" style={{ marginBottom: 12 }}
      extra={typed && <Button size="small" onClick={() => onChange(null)}>Use the ERP's figures</Button>}>
      {!chargesGst && <Alert type="info" showIcon style={{ marginBottom: 8 }} message="This dealer has no GSTIN, or is under the composition scheme, so the invoice carries no GST." />}
      <Row gutter={[12, 8]}>
        {AMOUNTS.filter((a) => a.key !== "round_off" || chargesGst).filter((a) => chargesGst || a.key === "taxable").map((a) => (
          <Col key={a.key} xs={12} md={4}><L>{a.label}{a.key === "taxable" ? " *" : ""}</L>
            <InputNumber stringMode min={a.key === "round_off" ? "-1" : "0"} step="0.01" precision={2} style={{ width: "100%" }} value={value[a.key] || null}
              onChange={(v) => onChange({ ...value, [a.key]: v == null ? "" : String(v) })} /></Col>))}
        <Col xs={12} md={4}><L>Invoice number</L><Input maxLength={60} value={value.invoice_no} onChange={(e) => onChange({ ...value, invoice_no: e.target.value })} /></Col>
        <Col xs={12} md={4}><L>Invoice date</L><DatePicker format="DD-MM-YYYY" style={{ width: "100%" }} value={value.invoice_date ? dayjs(value.invoice_date) : null}
          disabledDate={(d) => d.isAfter(dayjs(), "day")} onChange={(v) => onChange({ ...value, invoice_date: v ? v.format("YYYY-MM-DD") : null })} /></Col>
      </Row>
      <div style={{ fontSize: 12, color: "#64748b", marginTop: 6 }}>Type the figures as on the dealer's invoice. If it has not come yet, leave its number and date empty and add them later on the saved entry.</div>
    </Card>
  );
}
export const figures = (g: MetalGstInfo) => ({ taxable: g.taxable, cgst: g.cgst, sgst: g.sgst, igst: g.igst, round_off: g.round_off });

/** The GST a saved entry carries, and the dealer's invoice when it comes later. */
export function SavedGst({ txn, edit }: { txn: DealerTxnDetail; edit: boolean }) {
  const [open, setOpen] = useState(false);
  const g = txn.current.gst;
  if (!g) return null;
  const received = g.kind === "received";
  return (
    <Card size="small" title={received ? "GST on the silver received" : "GST on the silver given"} style={{ marginBottom: 12 }}
      extra={received && edit && txn.status === "active" && !g.supplier_invoice_no && <Button size="small" onClick={() => setOpen(true)}>Add the dealer's invoice</Button>}>
      <Descriptions size="small" column={{ xs: 1, md: 3 }}>
        <Descriptions.Item label="Silver">{Number(g.pure_wt).toFixed(3)} g pure at ₹{fmtMoney(g.rate_per_gram)}/g</Descriptions.Item>
        {!received && g.hsn_code && <Descriptions.Item label="HSN code">{g.hsn_code}</Descriptions.Item>}
        <Descriptions.Item label="Taxable value">₹{fmtMoney(g.taxable)}</Descriptions.Item>
        <Descriptions.Item label={`GST ${Number(g.tax_rate)}%`}>{taxes(g).map(([n, v]) => `${n} ₹${fmtMoney(v)}`).join(" · ")}{Number(g.round_off) ? ` · round off ${fmtMoney(g.round_off)}` : ""}</Descriptions.Item>
        {Number(g.open_value) > 0 && <Descriptions.Item label="Left open to settle">₹{fmtMoney(g.open_value)}</Descriptions.Item>}
        {received && <Descriptions.Item label="Dealer's invoice">{g.supplier_invoice_no ? `${g.supplier_invoice_no}${g.supplier_invoice_date ? `, ${ddmmyyyy(g.supplier_invoice_date)}` : ""}` : "Not received yet"}</Descriptions.Item>}
        {received && <Descriptions.Item label="Input tax credit"><Tooltip title="Whether the shop can claim this GST is decided with the purchase tax records, in a later phase.">Not decided yet</Tooltip></Descriptions.Item>}
      </Descriptions>
      {open && <InvoiceForm txn={txn} onClose={() => setOpen(false)} />}
    </Card>
  );
}

function InvoiceForm({ txn, onClose }: { txn: DealerTxnDetail; onClose: () => void }) {
  const { message } = App.useApp();
  const save = useAddSupplierInvoice(txn.id);
  const [no, setNo] = useState("");
  const [day, setDay] = useState<string>(txn.txn_date);
  async function submit() {
    try {
      await save.mutateAsync({ invoice_no: no.trim(), invoice_date: day });
      message.success("The dealer's invoice is saved with the entry");
      onClose();
    } catch (e) { message.error(errorMessage(e)); }
  }
  return (
    <Modal open title={`The dealer's invoice for ${txn.txn_no}`} okText="Save" okButtonProps={{ disabled: !no.trim() }} confirmLoading={save.isPending} onOk={submit} onCancel={onClose}>
      <Alert type="info" showIcon style={{ marginBottom: 12 }} message="Only the number and date are added. If the amounts on the invoice differ, edit the entry instead." />
      <L>Invoice number *</L><Input maxLength={60} value={no} onChange={(e) => setNo(e.target.value)} style={{ marginBottom: 8 }} />
      <L>Invoice date *</L><DatePicker format="DD-MM-YYYY" allowClear={false} style={{ width: "100%" }} value={dayjs(day)} disabledDate={(d) => d.isAfter(dayjs(), "day")} onChange={(v) => v && setDay(v.format("YYYY-MM-DD"))} />
    </Modal>
  );
}

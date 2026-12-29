import { useRef, useState } from "react";
import { Alert, App, Col, Input, Modal, Row, Segmented, Select, Table, Typography } from "antd";
import { errorMessage } from "@/core/api";
import { gstinProblem, normaliseGstin } from "@/core/gstin";
import { useDebouncedValue } from "@/core/useDebouncedValue";
import { newIdempotencyKey } from "@/features/inventory/api";
import { useCorrectInvoice, type SaleDetail } from "@/features/sales/api";
import { fmtMoney } from "@/features/sales/SalesListPage";
import { useCorrectPreview, useStateOptions } from "./api";
import { PlannedDocuments } from "./PlannedDocuments";
import { DELIVERY_MODES, type DeliveryMode, type SupplyType } from "./supplyRules";

/** Correct the tax type, the buyer's GSTIN or name, or a code of a bill (Admin, gst:correct). The bill total, payments,
 *  stock and balances never change; the server says which documents it will issue before anything is saved. */
export function CorrectInvoiceModal({ sale, onClose }: { sale: SaleDetail; onClose: () => void }) {
  const { message } = App.useApp();
  const states = useStateOptions();
  const save = useCorrectInvoice(sale.id);
  const key = useRef(newIdempotencyKey());
  const [v, setV] = useState({
    supply: sale.supply as SupplyType, buyer_gstin: sale.buyer_gstin ?? "", buyer_name: sale.party_name,
    delivery_mode: (sale.delivery_mode || "collected") as DeliveryMode, delivery_address: sale.delivery_address ?? "",
    delivery_state_code: sale.delivery_state_code ?? null as string | null, supply_reason: sale.supply_reason ?? "",
  });
  const [hsn, setHsn] = useState<Record<number, string>>({});
  const [reason, setReason] = useState("");
  const set = (patch: Partial<typeof v>) => setV((x) => ({ ...x, ...patch }));
  const draft = { ...v, hsn: Object.entries(hsn).filter(([id, code]) => /^(\d{4}|\d{6}|\d{8})$/.test(code) && code !== sale.items.find((i) => i.id === Number(id))?.hsn_code)
    .map(([id, code]) => ({ sale_item_id: Number(id), hsn_code: code })) };
  const { data, error, isFetching } = useCorrectPreview(sale.id, useDebouncedValue(draft, 400));
  const L = ({ children }: { children: React.ReactNode }) => <div style={{ fontSize: 12, color: "#64748b", marginBottom: 4 }}>{children}</div>;

  async function submit() {
    if (reason.trim().length < 5) { message.error("Enter the reason (min 5 characters)."); return; }
    try {
      await save.mutateAsync({ key: key.current, payload: { ...draft, reason: reason.trim() } });
      message.success("Invoice corrected");
      onClose();
    } catch (e) { key.current = newIdempotencyKey(); message.error(errorMessage(e), 8); }
  }
  return (
    <Modal open width={760} title={`Correct invoice of bill ${sale.bill_no}`} okText="Save correction" onOk={submit} onCancel={onClose}
      okButtonProps={{ loading: save.isPending, disabled: Boolean(error) || isFetching || !data }}>
      <Typography.Paragraph type="secondary">Only the tax details change. The bill total ₹{fmtMoney(sale.bill_total)}, payments, stock and balance stay as they are. In the month of the invoice this makes a new revision; later, a Credit Note and a new invoice.</Typography.Paragraph>
      <Row gutter={[12, 12]}>
        <Col span={12}><L>Tax type</L><Segmented block value={v.supply} onChange={(x) => set({ supply: x as SupplyType })} options={[{ value: "intra", label: "CGST + SGST" }, { value: "inter", label: "IGST" }]} /></Col>
        <Col span={12}><L>How the goods left</L><Segmented block value={v.delivery_mode} onChange={(x) => set({ delivery_mode: x as DeliveryMode, ...(x === "collected" ? { delivery_address: "", delivery_state_code: null } : {}) })} options={DELIVERY_MODES} /></Col>
        {v.delivery_mode !== "collected" && <>
          <Col span={12}><L>Delivery address *</L><Input value={v.delivery_address} maxLength={500} onChange={(e) => set({ delivery_address: e.target.value })} /></Col>
          <Col span={12}><L>Delivery State *</L><Select showSearch optionFilterProp="label" style={{ width: "100%" }} options={states} value={v.delivery_state_code ?? undefined} onChange={(x) => set({ delivery_state_code: x })} /></Col></>}
        <Col span={12}><L>Buyer name on the invoice</L><Input value={v.buyer_name} maxLength={200} onChange={(e) => set({ buyer_name: e.target.value })} /></Col>
        <Col span={12}><L>Buyer GSTIN (empty = consumer)</L><Input value={v.buyer_gstin} maxLength={15} status={v.buyer_gstin && gstinProblem(v.buyer_gstin, sale.buyer_gstin) ? "error" : undefined} onChange={(e) => set({ buyer_gstin: normaliseGstin(e.target.value) })} /></Col>
        <Col span={24}><L>Reason, if the tax type is not the one of the place of supply</L><Input value={v.supply_reason} maxLength={500} onChange={(e) => set({ supply_reason: e.target.value })} /></Col>
      </Row>
      {sale.repair_charge == null && <Table style={{ marginTop: 12 }} size="small" rowKey="id" pagination={false} dataSource={sale.items.filter((i) => i.is_active)} columns={[
        { title: "Tag", dataIndex: "tag_number" }, { title: "Item", dataIndex: "item_name" },
        { title: "HSN", render: (_x, i) => <Input size="small" style={{ width: 110 }} maxLength={8} value={hsn[i.id] ?? i.hsn_code} onChange={(e) => setHsn((h) => ({ ...h, [i.id]: e.target.value.replace(/\D/g, "") }))} /> }]} />}
      {error ? <Alert style={{ marginTop: 8 }} type="warning" showIcon message={errorMessage(error)} /> : <PlannedDocuments documents={data?.documents} warnings={data?.warnings} />}
      <Input.TextArea style={{ marginTop: 12 }} rows={2} maxLength={255} placeholder="Reason for the correction (required, min 5 characters)" value={reason} onChange={(e) => setReason(e.target.value)} />
    </Modal>
  );
}

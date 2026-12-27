/** One gift, given with a scheme chit or a sale bill (GST Phase 1B): a tagged piece from stock, an article the shop
 *  bought to give away, or a description. The same record and the same rules for both. */
import { useState } from "react";
import { App, Button, Card, Col, DatePicker, Input, InputNumber, Modal, Row, Segmented, Select, Space, Table, Tag, Typography } from "antd";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import dayjs from "dayjs";
import { api, errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { useEmployeeOptions } from "@/features/employees/api";
import { newIdempotencyKey } from "@/features/inventory/api";
import { GstInCost } from "@/features/sales/GstInCost";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";

const L = ({ children }: { children: React.ReactNode }) => <div style={{ fontSize: 12, color: "#64748b", marginBottom: 4 }}>{children}</div>;

export interface GiftItem { id: number; name: string; hsn_code: string; gst_rate: string; usual_cost: string | null; is_active: boolean }
export const useGiftItems = (activeOnly: boolean, enabled = true) => useQuery({
  queryKey: ["gst", "gift-items", activeOnly], enabled,
  queryFn: async () => (await api.get<GiftItem[]>("/gst/gift-items", { params: { active_only: activeOnly } })).data,
});

type Kind = "tag" | "item" | "other";
export function GiftForm({ title, busy, onSave, onClose }: { title: string; busy: boolean; onSave: (body: Record<string, unknown>) => void; onClose: () => void }) {
  const employees = useEmployeeOptions();
  const items = useGiftItems(true).data ?? [];
  const [kind, setKind] = useState<Kind>("tag");
  const [tag, setTag] = useState("");
  const [itemId, setItemId] = useState<number | null>(null);
  const [text, setText] = useState("");
  const [qty, setQty] = useState(1);
  const [date, setDate] = useState(dayjs().format("YYYY-MM-DD"));
  const [emp, setEmp] = useState<number | null>(null);
  const [remarks, setRemarks] = useState("");
  const what = kind === "tag" ? { tag_number: tag.trim() } : kind === "item" ? { gift_item_id: itemId, quantity: qty } : { item: text.trim(), quantity: qty };
  const ready = kind === "tag" ? tag.trim() : kind === "item" ? itemId : text.trim();
  return (
    <Modal open title={title} onCancel={onClose} okText="Record gift" confirmLoading={busy} okButtonProps={{ disabled: !ready }}
      onOk={() => onSave({ ...what, issue_date: date, employee_id: emp, remarks })}>
      <Segmented block value={kind} onChange={(v) => setKind(v as Kind)} style={{ marginBottom: 12 }}
        options={[{ value: "tag", label: "Piece from stock" }, { value: "item", label: "Gift article" }, { value: "other", label: "Other" }]} />
      <Row gutter={[12, 10]}>
        {kind === "tag" && <Col span={24}><L>Tag Number *</L><Input autoFocus maxLength={60} placeholder="Scan or type the tag" value={tag} onChange={(e) => setTag(e.target.value)} />
          <div style={{ fontSize: 12, color: "#64748b", marginTop: 4 }}>The piece leaves stock as Gifted. Its cost shows in Profit &amp; Loss under Gifts given.</div></Col>}
        {kind === "item" && <Col span={16}><L>Gift article *</L><Select showSearch optionFilterProp="label" style={{ width: "100%" }} value={itemId ?? undefined} onChange={setItemId}
          placeholder={items.length ? "Choose" : "None entered yet (Settings → GST → Gift items)"} options={items.map((i) => ({ value: i.id, label: i.name }))} /></Col>}
        {kind === "other" && <Col span={16}><L>What was given *</L><Input maxLength={120} value={text} onChange={(e) => setText(e.target.value)} /></Col>}
        {kind !== "tag" && <Col span={8}><L>Quantity</L><InputNumber min={1} max={100} style={{ width: "100%" }} value={qty} onChange={(v) => setQty(v ?? 1)} /></Col>}
        <Col span={12}><L>Date given</L><DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" allowClear={false} value={dayjs(date)}
          disabledDate={(d) => d.isAfter(dayjs(), "day")} onChange={(d) => d && setDate(d.format("YYYY-MM-DD"))} /></Col>
        <Col span={12}><L>Employee</L><Select allowClear showSearch optionFilterProp="label" style={{ width: "100%" }} value={emp ?? undefined} onChange={(v) => setEmp(v ?? null)}
          options={(employees.data ?? []).map((e) => ({ value: e.id, label: e.name }))} /></Col>
        <Col span={24}><L>Remarks</L><Input maxLength={1000} value={remarks} onChange={(e) => setRemarks(e.target.value)} /></Col>
      </Row>
    </Modal>
  );
}

interface SaleGift {
  id: number; item: string; quantity: number; issue_date: string; hsn_code: string; recipient_name: string; employee_name: string;
  remarks: string; status: "issued" | "cancelled"; cancel_reason: string; tagged: boolean; unit_cost: string | null; gst_cost: string | null;
}

/** The gifts given with a bill. They are never on the invoice. */
export function SaleGiftsCard({ saleId, active }: { saleId: number; active: boolean }) {
  const { can } = useAuth();
  const { message } = App.useApp();
  const qc = useQueryClient();
  const { data } = useQuery({ queryKey: ["sale-gifts", saleId], queryFn: async () => (await api.get<SaleGift[]>(`/sales/${saleId}/gifts`)).data });
  const [open, setOpen] = useState<"give" | SaleGift | null>(null);
  const [reason, setReason] = useState("");
  const [key, setKey] = useState(newIdempotencyKey);
  const send = useMutation({
    mutationFn: ({ path, body }: { path: string; body: unknown }) => api.post(`/sales/${saleId}/gifts${path}`, body, { headers: { "Idempotency-Key": key } }),
    onSuccess: () => { for (const k of ["sale-gifts", "sale", "inventory", "products", "report"]) qc.invalidateQueries({ queryKey: [k] }); },
  });
  async function run(path: string, body: unknown, ok: string) {
    try {
      await send.mutateAsync({ path, body });
      setKey(newIdempotencyKey());
      message.success(ok);
      setOpen(null);
      setReason("");
    } catch (e) {
      if ((e as { response?: unknown }).response) setKey(newIdempotencyKey());     // answered: a new request; no answer: the same one again
      message.error(errorMessage(e), 6);
    }
  }
  const give = active && can("scheme_gift:issue");
  if (!data || (!data.length && !give)) return null;
  return (
    <Card size="small" title="Gifts given with this bill" style={{ marginBottom: 12 }} styles={data.length ? { body: { padding: 0 } } : undefined}
      extra={give && <Button size="small" onClick={() => setOpen("give")}>Record gift</Button>}>
      {!data.length ? <Typography.Text type="secondary">None. A gift is not shown on the invoice.</Typography.Text> : (
        <Table<SaleGift> rowKey="id" size="small" pagination={false} dataSource={data} scroll={{ x: "max-content" }} columns={[
          { title: "Gift", render: (_v, g) => <div>{g.quantity} × {g.item}{g.remarks ? <div style={{ fontSize: 12, color: "#64748b" }}>{g.remarks}</div> : null}</div> },
          { title: "Date", render: (_v, g) => fmtDate(g.issue_date) },
          { title: "Given by", render: (_v, g) => g.employee_name || "—" },
          ...(can("sale:view_cost") ? [{ title: "Cost", align: "right" as const, render: (_v: unknown, g: SaleGift) => g.unit_cost == null ? "Not known"
            : <>{fmtMoney(Number(g.unit_cost) * g.quantity)}<GstInCost value={g.gst_cost} /></> }] : []),
          { title: "", render: (_v, g) => (g.status === "cancelled" ? <Tag title={g.cancel_reason}>Cancelled</Tag>
            : can("scheme_gift:cancel") && <Button size="small" type="link" danger onClick={() => setOpen(g)}>Cancel</Button>) },
        ]} />)}
      {open === "give" && <GiftForm title="Gift with this bill" busy={send.isPending} onClose={() => setOpen(null)} onSave={(body) => run("", body, "Gift recorded")} />}
      {open && open !== "give" && (
        <Modal open title={`Cancel the gift ${open.item}`} okText="Cancel gift" cancelText="Close" okButtonProps={{ danger: true, disabled: reason.trim().length < 5 }}
          confirmLoading={send.isPending} onCancel={() => setOpen(null)} onOk={() => run(`/${open.id}/cancel`, { reason: reason.trim() }, "Gift cancelled")}>
          <Space direction="vertical" style={{ width: "100%" }}>
            {open.tagged && <span>The piece goes back into stock. Confirm that it is physically in the shop.</span>}
            <div><L>Reason * (at least 5 characters)</L><Input.TextArea rows={2} maxLength={255} value={reason} onChange={(e) => setReason(e.target.value)} /></div>
          </Space>
        </Modal>)}
    </Card>
  );
}

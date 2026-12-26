/** The dealer's own GST credit notes for goods sent back (GST Phase 1B): recorded only, nothing moves. */
import { useState } from "react";
import { Alert, App, Button, Card, Col, DatePicker, Descriptions, Input, InputNumber, Modal, Row, Table, Tag } from "antd";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import dayjs from "dayjs";
import { api, errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";

interface Note {
  id: number; note_no: string; note_date: string; received_on: string; taxable: string; cgst: string; sgst: string; igst: string;
  status: "active" | "cancelled"; reason: string; cancel_reason: string;
}
interface Notes { waiting: boolean; has_gst: boolean | null; expected_taxable: string | null; expected_tax: string | null; notes: Note[] }
const L = ({ children }: { children: React.ReactNode }) => <div style={{ fontSize: 12, color: "#64748b", marginBottom: 4 }}>{children}</div>;
const known = (v: string | null) => (v == null ? "Not known" : `₹${fmtMoney(v)}`);

export function DealerCreditNotes({ returnId, active }: { returnId: number; active: boolean }) {
  const { can } = useAuth();
  const { message } = App.useApp();
  const qc = useQueryClient();
  const url = `/purchase-returns/${returnId}/credit-notes`;
  const { data } = useQuery({ queryKey: ["purchase-return", "credit-notes", returnId], queryFn: async () => (await api.get<Notes>(url)).data });
  const [open, setOpen] = useState<"add" | Note | null>(null);
  const [reason, setReason] = useState("");
  const send = useMutation({ mutationFn: ({ path, body }: { path: string; body: unknown }) => api.post(`${url}${path}`, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["purchase-return"] }) });
  async function run(path: string, body: unknown, ok: string) {
    try { await send.mutateAsync({ path, body }); message.success(ok); setOpen(null); setReason(""); } catch (e) { message.error(errorMessage(e), 7); }
  }
  const edit = active && can("purchase_return:update");
  if (!data || (data.has_gst === false && !data.notes.length)) return null;
  return (
    <Card size="small" title="Dealer's GST credit note" style={{ marginBottom: 12 }}
      extra={edit && <Button size="small" onClick={() => setOpen("add")}>Add credit note</Button>}>
      {data.waiting && active && <Alert type="warning" showIcon style={{ marginBottom: 8 }} message="Waiting for the dealer's credit note" />}
      <Descriptions size="small" column={{ xs: 1, md: 2 }}>
        <Descriptions.Item label="Value of the goods sent back">{known(data.expected_taxable)}</Descriptions.Item>
        <Descriptions.Item label="GST on them at purchase">{known(data.expected_tax)}</Descriptions.Item>
      </Descriptions>
      {data.notes.length > 0 && <Table<Note> rowKey="id" size="small" pagination={false} dataSource={data.notes} scroll={{ x: "max-content" }} columns={[
        { title: "Number", render: (_v, n) => <b>{n.note_no}</b> }, { title: "Date", render: (_v, n) => fmtDate(n.note_date) },
        { title: "Received", render: (_v, n) => fmtDate(n.received_on) },
        { title: "Value", align: "right", render: (_v, n) => fmtMoney(n.taxable) },
        { title: "GST", align: "right", render: (_v, n) => fmtMoney(Number(n.cgst) + Number(n.sgst) + Number(n.igst)) },
        { title: "Note", render: (_v, n) => n.reason || "—" },
        { title: "", render: (_v, n) => (n.status === "cancelled" ? <Tag color="red" title={n.cancel_reason}>Cancelled</Tag>
          : edit && <Button size="small" type="link" danger onClick={() => setOpen(n)}>Cancel</Button>) },
      ]} />}
      <div style={{ fontSize: 12, color: "#64748b", marginTop: 6 }}>Only the details are kept. The dealer's balance does not change with this.</div>
      {open === "add" && <NoteForm expected={data} busy={send.isPending} onClose={() => setOpen(null)} onSave={(b) => run("", b, "Credit note recorded")} />}
      {open && open !== "add" && (
        <Modal open title={`Cancel credit note ${open.note_no}`} okText="Cancel credit note" cancelText="Close" confirmLoading={send.isPending}
          okButtonProps={{ danger: true, disabled: reason.trim().length < 5 }} onCancel={() => setOpen(null)} onOk={() => run(`/${open.id}/cancel`, { reason: reason.trim() }, "Credit note cancelled")}>
          <L>Reason * (at least 5 characters)</L><Input.TextArea rows={2} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
        </Modal>)}
    </Card>
  );
}

const TAXES = [["cgst", "CGST"], ["sgst", "SGST"], ["igst", "IGST"]] as const;
function NoteForm({ expected, busy, onSave, onClose }: { expected: Notes; busy: boolean; onSave: (b: Record<string, unknown>) => void; onClose: () => void }) {
  const [f, setF] = useState<Record<string, string>>({ note_no: "", note_date: dayjs().format("YYYY-MM-DD"), received_on: dayjs().format("YYYY-MM-DD"), taxable: "", cgst: "", sgst: "", igst: "", reason: "" });
  const set = (k: string, v: string) => setF((x) => ({ ...x, [k]: v }));
  const day = (k: string, label: string) => (
    <Col span={12}><L>{label}</L><DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" allowClear={false} value={dayjs(f[k])} disabledDate={(d) => d.isAfter(dayjs(), "day")} onChange={(d) => d && set(k, d.format("YYYY-MM-DD"))} /></Col>);
  const amount = (k: string, label: string, span: number) => (
    <Col key={k} span={span}><L>{label}</L><InputNumber stringMode min="0" precision={2} style={{ width: "100%" }} value={f[k] || null} onChange={(v) => set(k, v == null ? "" : String(v))} /></Col>);
  return (
    <Modal open title="The dealer's credit note" okText="Save" confirmLoading={busy} okButtonProps={{ disabled: !f.note_no.trim() || !f.taxable }} onCancel={onClose}
      onOk={() => onSave({ ...f, note_no: f.note_no.trim(), cgst: f.cgst || "0", sgst: f.sgst || "0", igst: f.igst || "0" })}>
      <Row gutter={[12, 10]}>
        <Col span={24}><L>Credit note number *</L><Input maxLength={60} value={f.note_no} onChange={(e) => set("note_no", e.target.value)} /></Col>
        {day("note_date", "Its date *")}{day("received_on", "Received on *")}
        {amount("taxable", "Taxable value *", 24)}
        {TAXES.map(([k, label]) => amount(k, label, 8))}
        <Col span={24}><L>Note{expected.expected_tax == null ? " * (the GST of these goods is not known)" : " (needed when it is more than the goods sent back)"}</L><Input maxLength={500} value={f.reason} onChange={(e) => set("reason", e.target.value)} /></Col>
      </Row>
    </Modal>
  );
}

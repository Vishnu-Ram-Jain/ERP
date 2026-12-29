/** The dealer's own GST notes (GST Phase 2). For goods sent back, the note takes their GST off the dealer's balance, once.
 *  For a changed price, the purchase was amended first and the note is only linked to it. */
import { useState } from "react";
import { Alert, App, Button, Card, Col, DatePicker, Descriptions, Input, InputNumber, Modal, Row, Segmented, Space, Table, Tag, Tooltip } from "antd";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import dayjs from "dayjs";
import { api, errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";

interface Note {
  id: number; kind?: "CN" | "DN"; note_no: string; note_date: string; received_on: string; taxable: string; cgst: string; sgst: string; igst: string;
  status: "active" | "cancelled"; reason: string; cancel_reason: string; posted: boolean;
}
interface ReturnNotes {
  waiting: boolean; waiting_days: number; has_gst: boolean | null; expected_taxable: string | null; expected_tax: string | null; received_tax: string;
  still_waiting: string | null; notes: Note[];
}
interface PurchaseNotes { notes: Note[]; can_credit: string; can_debit: string }
const muted = { fontSize: 12, color: "#64748b" };
const L = ({ children }: { children: React.ReactNode }) => <div style={{ ...muted, marginBottom: 4 }}>{children}</div>;
const known = (v: string | null) => (v == null ? "Not known" : `₹${fmtMoney(v)}`);
const KIND = { CN: "Credit note", DN: "Debit note" };

/** The notes under ``url`` and one step on them; the balances of the record are read again after it. */
function useNotes<T>(url: string, key: unknown[], enabled = true) {
  const { message } = App.useApp();
  const qc = useQueryClient();
  const { data } = useQuery({ queryKey: key, queryFn: async () => (await api.get<T>(url)).data, enabled });
  const send = useMutation({ mutationFn: ({ path, body }: { path: string; body: unknown }) => api.post(`${url}${path}`, body),
    onSuccess: () => ["purchase-return", "purchase-returns", "purchase", "purchases", "dealer-balance", "dealer-outstanding", "gst"].forEach((k) => qc.invalidateQueries({ queryKey: [k] })) });
  async function run(path: string, body: unknown, ok: string) {
    try { await send.mutateAsync({ path, body }); message.success(ok); return true; } catch (e) { message.error(errorMessage(e), 8); return false; }
  }
  return { data, run, busy: send.isPending };
}

export function DealerCreditNotes({ returnId, active }: { returnId: number; active: boolean }) {
  const { can } = useAuth();
  const { data, run, busy } = useNotes<ReturnNotes>(`/purchase-returns/${returnId}/credit-notes`, ["purchase-return", "credit-notes", returnId]);
  const [adding, setAdding] = useState(false);
  const edit = active && can("purchase_return:update");
  if (!data || (data.has_gst === false && !data.notes.length)) return null;
  const open = Number(data.still_waiting ?? 0);
  return (
    <Card size="small" title="Dealer's GST credit note" style={{ marginBottom: 12 }}
      extra={edit && <Button size="small" onClick={() => setAdding(true)}>Add credit note</Button>}>
      {active && (data.waiting || open > 0) && <Alert type="warning" showIcon style={{ marginBottom: 8 }}
        message={data.waiting ? `Waiting for the dealer's credit note${data.waiting_days ? ` for ${data.waiting_days} days` : ""}` : `₹${fmtMoney(open)} of GST is not covered by a credit note yet`} />}
      <Descriptions size="small" column={{ xs: 1, md: 3 }}>
        <Descriptions.Item label="Value of the goods sent back">{known(data.expected_taxable)}</Descriptions.Item>
        <Descriptions.Item label="GST on them at purchase">{known(data.expected_tax)}</Descriptions.Item>
        <Descriptions.Item label="GST of the notes received">{known(data.received_tax)}</Descriptions.Item>
      </Descriptions>
      <NoteTable notes={data.notes} edit={edit} busy={busy} run={run} />
      <div style={{ ...muted, marginTop: 6 }}>The goods are already off the dealer's balance. The note takes their GST off too, once.</div>
      {adding && <NoteForm reason={data.expected_tax == null ? " * (the GST of these goods is not known)" : " (needed when it is more than the goods sent back)"} busy={busy}
        onClose={() => setAdding(false)} onSave={async (b) => { if (await run("", b, "Credit note saved")) setAdding(false); }} />}
    </Card>
  );
}

/** On a purchase whose price was changed by an amendment. */
export function PurchaseDealerNotes({ purchaseId }: { purchaseId: number }) {
  const { can } = useAuth();
  const { data, run, busy } = useNotes<PurchaseNotes>(`/purchases/${purchaseId}/dealer-notes`, ["purchase", "dealer-notes", purchaseId], can("purchase:read"));
  const [adding, setAdding] = useState(false);
  if (!data || (!data.notes.length && !Number(data.can_credit) && !Number(data.can_debit))) return null;
  const edit = can("purchase:amend");
  const waiting = [Number(data.can_credit) ? `a credit note for ₹${fmtMoney(data.can_credit)} of GST` : "", Number(data.can_debit) ? `a debit note for ₹${fmtMoney(data.can_debit)} of GST` : ""].filter(Boolean);
  return (
    <Card size="small" title="Dealer's note for the changed price" style={{ marginBottom: 12 }}
      extra={edit && <Button size="small" onClick={() => setAdding(true)}>Add the dealer's note</Button>}>
      {waiting.length > 0 && <Alert type="warning" showIcon style={{ marginBottom: 8 }} message={`After the change of this purchase the dealer owes us ${waiting.join(" and ")}`} />}
      <NoteTable notes={data.notes} edit={edit} busy={busy} run={run} />
      <div style={{ ...muted, marginTop: 6 }}>The amended purchase already has the right balance. The note is kept as its GST document and changes no balance.</div>
      {adding && <NoteForm kinds={Number(data.can_debit) && !Number(data.can_credit) ? "DN" : "CN"} busy={busy} onClose={() => setAdding(false)}
        onSave={async (b) => { if (await run("", b, "Note saved")) setAdding(false); }} />}
    </Card>
  );
}

function NoteTable({ notes, edit, busy, run }: { notes: Note[]; edit: boolean; busy: boolean; run: (path: string, body: unknown, ok: string) => Promise<boolean> }) {
  const [cancelling, setCancelling] = useState<Note | null>(null);
  const [reason, setReason] = useState("");
  if (!notes.length) return null;
  const close = () => { setCancelling(null); setReason(""); };
  return (
    <>
      <Table<Note> rowKey="id" size="small" pagination={false} dataSource={notes} scroll={{ x: "max-content" }} columns={[
        { title: "Number", render: (_v, n) => <><b>{n.note_no}</b>{n.kind && <div style={muted}>{KIND[n.kind]}</div>}</> }, { title: "Date", render: (_v, n) => fmtDate(n.note_date) },
        { title: "Received", render: (_v, n) => fmtDate(n.received_on) },
        { title: "Value", align: "right", render: (_v, n) => fmtMoney(n.taxable) },
        { title: "GST", align: "right", render: (_v, n) => fmtMoney(Number(n.cgst) + Number(n.sgst) + Number(n.igst)) },
        { title: "Note", render: (_v, n) => n.reason || "—" },
        { title: "", render: (_v, n) => (n.status === "cancelled" ? <Tag color="red" title={n.cancel_reason}>Cancelled</Tag> : <Space size={4}>
          {!n.posted && <Tooltip title="Entered before its GST was taken off the dealer's balance"><Tag color="orange">Not on the balance</Tag></Tooltip>}
          {!n.posted && edit && <Button size="small" loading={busy} onClick={() => run(`/${n.id}/post`, {}, "The GST is off the dealer's balance")}>Take the GST off</Button>}
          {edit && <Button size="small" type="link" danger onClick={() => setCancelling(n)}>Cancel</Button>}</Space>) },
      ]} />
      {cancelling && (
        <Modal open title={`Cancel note ${cancelling.note_no}`} okText="Cancel the note" cancelText="Close" confirmLoading={busy} onCancel={close}
          okButtonProps={{ danger: true, disabled: reason.trim().length < 5 }}
          onOk={async () => { if (await run(`/${cancelling.id}/cancel`, { reason: reason.trim() }, "Note cancelled")) close(); }}>
          <L>Reason * (at least 5 characters)</L><Input.TextArea rows={2} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
        </Modal>)}
    </>
  );
}

const TAXES = [["cgst", "CGST"], ["sgst", "SGST"], ["igst", "IGST"]] as const;
/** ``kinds``: a purchase takes credit and debit notes, starting with this one; a return only credit notes. */
function NoteForm({ kinds, reason = "", busy, onSave, onClose }: { kinds?: "CN" | "DN"; reason?: string; busy: boolean; onSave: (b: Record<string, unknown>) => void; onClose: () => void }) {
  const [kind, setKind] = useState(kinds);
  const [f, setF] = useState<Record<string, string>>({ note_no: "", note_date: dayjs().format("YYYY-MM-DD"), received_on: dayjs().format("YYYY-MM-DD"), taxable: "", cgst: "", sgst: "", igst: "", reason: "" });
  const set = (k: string, v: string) => setF((x) => ({ ...x, [k]: v }));
  const day = (k: string, label: string) => (
    <Col span={12}><L>{label}</L><DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" allowClear={false} value={dayjs(f[k])} disabledDate={(d) => d.isAfter(dayjs(), "day")} onChange={(d) => d && set(k, d.format("YYYY-MM-DD"))} /></Col>);
  const amount = (k: string, label: string, span: number) => (
    <Col key={k} span={span}><L>{label}</L><InputNumber stringMode min="0" precision={2} style={{ width: "100%" }} value={f[k] || null} onChange={(v) => set(k, v == null ? "" : String(v))} /></Col>);
  return (
    <Modal open title={kind ? "The dealer's note" : "The dealer's credit note"} okText="Save" confirmLoading={busy} okButtonProps={{ disabled: !f.note_no.trim() || !f.taxable }} onCancel={onClose}
      onOk={() => onSave({ ...f, ...(kind ? { kind } : {}), note_no: f.note_no.trim(), cgst: f.cgst || "0", sgst: f.sgst || "0", igst: f.igst || "0" })}>
      <Row gutter={[12, 10]}>
        {kind && <Col span={24}><Segmented value={kind} onChange={(v) => setKind(v as "CN" | "DN")} options={[{ value: "CN", label: "Credit note (price lowered)" }, { value: "DN", label: "Debit note (price raised)" }]} /></Col>}
        <Col span={24}><L>Number *</L><Input maxLength={60} value={f.note_no} onChange={(e) => set("note_no", e.target.value)} /></Col>
        {day("note_date", "Its date *")}{day("received_on", "Received on *")}
        {amount("taxable", "Taxable value *", 24)}
        {TAXES.map(([k, label]) => amount(k, label, 8))}
        <Col span={24}><L>Note{reason}</L><Input maxLength={500} value={f.reason} onChange={(e) => set("reason", e.target.value)} /></Col>
      </Row>
    </Modal>
  );
}

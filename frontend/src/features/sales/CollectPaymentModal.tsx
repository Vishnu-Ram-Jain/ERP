import { useEffect, useRef, useState } from "react";
import { Alert, App, Button, Checkbox, Descriptions, Input, InputNumber, Modal, Select, Space, Typography } from "antd";
import { DeleteOutlined, PlusOutlined } from "@ant-design/icons";
import { useHere } from "@/components/BranchSelect";
import { errorMessage } from "@/core/api";
import { newIdempotencyKey } from "@/features/inventory/api";
import { useCollectPayment, useDeliver, useSale, type OpenBill } from "./api";
import { collections } from "./paymentReceipt";
import { MONEY_MODES, collectionProblems, formatPaise, paise, type PaymentRow } from "./saleRules";
import { fmtDate, fmtMoney } from "./SalesListPage";

/** Open the Payment Receipt of one collection on a bill (A4, refers to the tax invoice; printing saves nothing). */
export function printCollectionReceipt(saleId: number, eventNo: number) {
  window.open(`/sales/${saleId}/receipt/${eventNo}`, "_blank");
}

const EMPTY_ROW: PaymentRow = { mode: "Cash", amount: "", reference: "" };

/** Collect Payment (ERP-DEV-041): money against a customer bill's outstanding amount, by mode
 * (no Customer Balance in this release), optionally delivering items in the same save. Any branch may collect; the goods are
 * handed over at the bill's branch. ``other``: a bill of a branch that is not the person's, which they may not open. */
export function CollectPaymentModal({ saleId, other, open, onClose }: {
  saleId: number; other?: OpenBill & { customer: string }; open: boolean; onClose: () => void;
}) {
  const { data: s } = useSale(open && !other ? saleId : undefined);
  const here = useHere();
  const due = other ?? s;
  const collect = useCollectPayment(saleId);
  const { message, modal } = App.useApp();
  const [rows, setRows] = useState<PaymentRow[]>([EMPTY_ROW]);
  const [deliver, setDeliver] = useState<number[]>([]);
  const [remark, setRemark] = useState("");
  const keyRef = useRef(newIdempotencyKey());
  useEffect(() => {
    if (open) { setRows([EMPTY_ROW]); setDeliver([]); setRemark(""); keyRef.current = newIdempotencyKey(); }
  }, [open]);

  const outstanding = due ? paise(due.amount_due) : 0;
  const problems = due ? collectionProblems(rows, outstanding) : [];
  const total = rows.reduce((t, r) => t + (paise(r.amount) > 0 ? paise(r.amount) : 0), 0);
  const elsewhere = Boolean(other) || (Boolean(s) && here !== undefined && s!.branch_id !== here);
  const undelivered = elsewhere ? [] : (s?.items ?? []).filter((i) => i.is_active && !i.delivered);
  const settled = s ? paise(s.amount_paid) + paise(s.credit_used) + paise(s.order_advance ?? "0") : 0;
  const set = (i: number, patch: Partial<PaymentRow>) => setRows((rs) => rs.map((r, n) => (n === i ? { ...r, ...patch } : r)));

  async function submit() {
    if (problems.length) return;
    try {
      const saved = await collect.mutateAsync({
        key: keyRef.current,
        payload: { payments: rows.map((r) => ({ mode: r.mode, amount: r.amount, reference: r.reference })), deliver_product_ids: deliver, remark },
      });
      message.success(`Collected ${formatPaise(total)} on bill ${due?.bill_no}.`);
      onClose();
      const latest = "event_no" in saved ? { eventNo: saved.event_no, total: saved.received } : collections(saved)[0];
      if (latest) {
        modal.confirm({
          title: "Payment saved",
          content: `₹${fmtMoney(String(latest.total))} received on ${saved.bill_no}. Print the receipt for the customer?`,
          okText: "Print receipt", cancelText: "Close",
          onOk: () => printCollectionReceipt(saleId, latest.eventNo),
        });
      }
    } catch (e) {
      message.error(errorMessage(e));
    }
  }

  return (
    <Modal open={open} onCancel={onClose} title={`Collect Payment${due ? ` — ${due.bill_no}` : ""}`} width={640}
      okText="Save Collection" onOk={submit} okButtonProps={{ disabled: !due || problems.length > 0, loading: collect.isPending }}>
      {due && (
        <>
          {other && (
            <Descriptions size="small" column={2} bordered style={{ marginBottom: 12 }}>
              <Descriptions.Item label="Customer" span={2}>{other.customer}</Descriptions.Item>
              <Descriptions.Item label="Bill Date">{fmtDate(other.bill_date)}</Descriptions.Item>
              <Descriptions.Item label="Branch">{other.branch_name}</Descriptions.Item>
              <Descriptions.Item label="Outstanding" span={2}><b>₹{fmtMoney(other.amount_due)}</b></Descriptions.Item>
            </Descriptions>
          )}
          {s && <Descriptions size="small" column={2} bordered style={{ marginBottom: 12 }}>
            {elsewhere && <Descriptions.Item label="Bill of" span={2}>{s.branch_name}</Descriptions.Item>}
            <Descriptions.Item label="Customer" span={2}>{s.party_name} · {s.party_mobile}</Descriptions.Item>
            <Descriptions.Item label="Net Payable">₹{fmtMoney(s.net_payable)}</Descriptions.Item>
            <Descriptions.Item label="Settled so far">
              ₹{formatPaise(settled)}
              <div style={{ fontSize: 12, color: "#64748b" }}>money ₹{fmtMoney(s.amount_paid)}{Number(s.order_advance) > 0 ? ` · order advance ₹${fmtMoney(s.order_advance)}` : ""}{paise(s.credit_used) > 0 ? ` · Customer Balance ₹${fmtMoney(s.credit_used)}` : ""}</div>
            </Descriptions.Item>
            <Descriptions.Item label="Outstanding" span={2}><b>₹{fmtMoney(s.amount_due)}</b></Descriptions.Item>
          </Descriptions>}
          <Typography.Text strong>Payments</Typography.Text>
          {rows.map((r, i) => (
            <Space key={i} style={{ display: "flex", margin: "6px 0" }} wrap>
              <Select style={{ width: 150 }} value={r.mode} onChange={(v) => set(i, { mode: v })}
                options={MONEY_MODES.map((m) => ({ value: m, label: m, disabled: rows.some((x, n) => n !== i && x.mode === m) }))} />
              <InputNumber style={{ width: 150 }} min={0} step={0.01} precision={2} placeholder="Amount" value={r.amount === "" ? null : Number(r.amount)}
                onChange={(v) => set(i, { amount: v == null ? "" : String(v) })} />
              <Input style={{ width: 170 }} maxLength={60} placeholder="Reference (optional)" value={r.reference} onChange={(e) => set(i, { reference: e.target.value })} />
              {rows.length > 1 && <Button icon={<DeleteOutlined />} onClick={() => setRows((rs) => rs.filter((_x, n) => n !== i))} />}
            </Space>
          ))}
          <Space style={{ marginBottom: 8 }}>
            <Button size="small" icon={<PlusOutlined />} disabled={rows.length >= MONEY_MODES.length}
              onClick={() => setRows((rs) => [...rs, { mode: MONEY_MODES.find((m) => !rs.some((x) => x.mode === m)) ?? "", amount: "", reference: "" }])}>Add Payment</Button>
            <Button size="small" onClick={() => setRows((rs) => rs.map((r, n) => (n === 0 ? { ...r, amount: (outstanding / 100).toFixed(2) } : r)).slice(0, 1))}>Full amount</Button>
          </Space>
          <div style={{ marginBottom: 8 }}>Collecting <b>₹{formatPaise(total)}</b> · left due after this: <b>₹{formatPaise(Math.max(outstanding - total, 0))}</b></div>
          {problems.map((m) => <Alert key={m} type="warning" showIcon message={m} style={{ marginBottom: 6 }} />)}
          {undelivered.length > 0 && (
            <div style={{ marginTop: 8 }}>
              <Typography.Text strong>Deliver now (optional)</Typography.Text>
              <Checkbox.Group style={{ display: "flex", flexDirection: "column", marginTop: 4 }} value={deliver} onChange={(v) => setDeliver(v as number[])}
                options={undelivered.map((i) => ({ value: i.product_id, label: `${i.tag_number} · ${i.item_name}` }))} />
            </div>
          )}
          <Input.TextArea style={{ marginTop: 8 }} rows={2} maxLength={255} placeholder="Remark (optional)" value={remark} onChange={(e) => setRemark(e.target.value)} />
        </>
      )}
    </Modal>
  );
}

/** Mark the chosen undelivered items of one bill delivered. Nothing financial changes. */
export function DeliverModal({ saleId, open, onClose }: { saleId: number; open: boolean; onClose: () => void }) {
  const { data: s } = useSale(open ? saleId : undefined);
  const deliver = useDeliver();
  const { message } = App.useApp();
  const [chosen, setChosen] = useState<number[]>([]);
  const keyRef = useRef(newIdempotencyKey());
  useEffect(() => { if (open) { setChosen([]); keyRef.current = newIdempotencyKey(); } }, [open]);
  const undelivered = (s?.items ?? []).filter((i) => i.is_active && !i.delivered);

  async function submit() {
    try {
      await deliver.mutateAsync({ ids: chosen, key: keyRef.current });
      message.success(`${chosen.length} item(s) marked delivered.`);
      onClose();
    } catch (e) {
      message.error(errorMessage(e));
    }
  }

  return (
    <Modal open={open} onCancel={onClose} title={`Mark Delivered${s ? ` — ${s.bill_no}` : ""}`} okText="Mark Delivered"
      onOk={submit} okButtonProps={{ disabled: chosen.length === 0, loading: deliver.isPending }}>
      <Typography.Paragraph type="secondary">Delivery does not change any amount or balance. A bill can be delivered before it is fully paid.</Typography.Paragraph>
      <Checkbox
        checked={undelivered.length > 0 && chosen.length === undelivered.length}
        indeterminate={chosen.length > 0 && chosen.length < undelivered.length}
        onChange={(e) => setChosen(e.target.checked ? undelivered.map((i) => i.id) : [])}>All undelivered items</Checkbox>
      <Checkbox.Group style={{ display: "flex", flexDirection: "column", marginTop: 6 }} value={chosen} onChange={(v) => setChosen(v as number[])}
        options={undelivered.map((i) => ({ value: i.id, label: `${i.tag_number} · ${i.item_name}` }))} />
    </Modal>
  );
}

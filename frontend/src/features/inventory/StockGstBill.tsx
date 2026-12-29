import { useState } from "react";
import { App, Button, Card, Input, Modal, Radio, Space, Typography } from "antd";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import dayjs from "dayjs";
import { api, errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { useRegisterState } from "@/features/gst/api";
import type { SavedBill } from "@/features/gst/creditApi";
import { CreditCard } from "@/features/gst/CreditCard";
import { type BillErrors, billBody, billForm, billProblems, billServerErrors, type GstBill, newBill } from "@/features/gst/creditRules";
import { GstBillFields, SavedBillText } from "@/features/gst/GstBillFields";
import { day } from "@/features/gst/gstKit";
import type { Product } from "./api";
import { serverFieldErrors } from "./nonTagValidation";

/** The Inward Date; without one, the day the piece was entered (as on the server). */
const enteredOn = (p: Product) => p.inward_date ?? dayjs(p.created_at).format("YYYY-MM-DD");

/** The supplier's GST bill of a Non-Tag Entry (GST Phase 2). It never changes the piece's Purchase Value. */
export function StockGstBill({ p }: { p: Product }) {
  const { can } = useAuth();
  const direct = p.purchase_item_id == null && !p.source_order && can("sale:view_cost");
  const { data } = useQuery({
    queryKey: ["gst", "stock-bill", p.id], enabled: direct, staleTime: 0,
    queryFn: async () => (await api.get<SavedBill | null>(`/inventory/${p.id}/gst-bill`)).data,
  });
  const active = useRegisterState(enteredOn(p)).data?.active;
  const [open, setOpen] = useState(false);
  if (!direct || data === undefined || (!data && !active)) return null;
  const edit = can("inventory:update") && p.status !== "voided";
  return (
    <>
      <Card size="small" title="Supplier's GST bill" style={{ marginBottom: 12 }} extra={edit && <Button size="small" onClick={() => setOpen(true)}>{data ? "Change" : "Enter the bill"}</Button>}>
        {data ? <><SavedBillText b={data} /><div style={{ color: "#64748b" }}>{data.paid_on ? `Paid on ${day(data.paid_on)}` : "Payment date not entered"}</div></>
          : <Typography.Text type="secondary">No GST bill is entered. Its GST cannot be claimed.</Typography.Text>}
      </Card>
      {data && <CreditCard source="bill" id={data.id} />}
      {open && <Edit p={p} saved={data} onClose={() => setOpen(false)} />}
    </>
  );
}

function Edit({ p, saved, onClose }: { p: Product; saved: SavedBill | null; onClose: () => void }) {
  const { message } = App.useApp();
  const qc = useQueryClient();
  const today = dayjs().format("YYYY-MM-DD");
  const state = useRegisterState(enteredOn(p)).data;
  const start: Partial<GstBill> = { taxable: String(p.purchase_value ?? ""), rate: "3" };
  const [bill, setBill] = useState<GstBill | null>(saved ? billForm(saved) : newBill(start));
  const [mode, setMode] = useState<"own" | "same">("own");
  const [sameAs, setSameAs] = useState("");
  const [reason, setReason] = useState("");
  const [errors, setErrors] = useState<BillErrors>({});
  const save = useMutation({
    mutationFn: async () => api.put(`/inventory/${p.id}/gst-bill`, { reason: reason.trim(), ...(mode === "same" ? { same_as: sameAs.trim() } : { gst_bill: bill && billBody(bill) }) }),
    onSettled: () => qc.invalidateQueries({ queryKey: ["gst"] }),
  });
  async function submit() {
    const found = mode === "own" && bill ? billProblems(bill, state?.shop_state ?? "", null, today) : {};
    setErrors(found);
    if (Object.keys(found).length) return;
    try { await save.mutateAsync(); message.success("Saved"); onClose(); } catch (e) { setErrors(billServerErrors(serverFieldErrors(e))); message.error(errorMessage(e), 8); }
  }
  return (
    <Modal open width={820} title={`GST bill of ${p.tag_number}`} okText="Save" onOk={submit} onCancel={onClose} confirmLoading={save.isPending}
      okButtonProps={{ disabled: reason.trim().length < 5 || (mode === "same" && !sameAs.trim()) }}>
      <Radio.Group value={mode} onChange={(e) => setMode(e.target.value)} options={[{ value: "own", label: "Enter the bill" }, { value: "same", label: "Same bill as another piece" }]} />
      {mode === "same" ? <Space style={{ margin: "12px 0" }}><span>Tag Number of that piece</span><Input aria-label="Tag Number on the same bill" value={sameAs} onChange={(e) => setSameAs(e.target.value.toUpperCase())} /></Space>
        : <GstBillFields value={bill} onChange={setBill} errors={errors} start={start} paidOn entryDate={enteredOn(p)} saved={saved} />}
      <Input.TextArea rows={2} maxLength={255} placeholder="Reason (at least 5 characters)" value={reason} onChange={(e) => setReason(e.target.value)} />
    </Modal>
  );
}

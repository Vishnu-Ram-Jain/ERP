/** The dialogs of the coupon lots: generate, print, edit terms, cancel, history. */
import { type ReactNode, useRef, useState } from "react";
import { Alert, App, Col, Drawer, Input, InputNumber, Modal, Radio, Row, Spin, Timeline, Typography } from "antd";
import dayjs from "dayjs";
import { errorMessage } from "@/core/api";
import { chosenBranch, startBranch } from "@/core/branch";
import { useMyBranches } from "@/components/BranchSelect";
import { DateFilter } from "@/components/FilterFields";
import { newIdempotencyKey } from "@/features/inventory/api";
import { fmtMoney } from "@/features/sales/SalesListPage";
import { type CouponRow, type LotDetail, useCancelCoupon, useCancelRemaining, useCouponHistory, useEditTerms, useGenerate, useLot } from "./api";
import {
  MAX_LOT, MAX_PRINT, type TermsForm, checkPrintQuantity, checkQuantity, checkTerms, defaultPrint, reasonError, sheetsFor, termsBody, when,
} from "./couponRules";
import { openCouponPrint } from "./openCouponPrint";

const today = () => dayjs().format("YYYY-MM-DD");
export const plural = (n: number) => `${n.toLocaleString("en-IN")} coupon${n === 1 ? "" : "s"}`;

function Field({ label, error, hint, span = 12, children }: {
  label: string; error?: string | null; hint?: string; span?: number; children: ReactNode;
}) {
  return (
    <Col xs={24} sm={span} style={{ marginBottom: 12 }}>
      <label style={{ display: "block" }}><span style={{ fontSize: 12, color: "#5B6B63" }}>{label}</span>{children}</label>
      {(error || hint) && <Typography.Text type={error ? "danger" : "secondary"} style={{ fontSize: 12 }}>{error || hint}</Typography.Text>}
    </Col>
  );
}

function TermsFields({ form, set, errors }: { form: TermsForm; set: (f: Partial<TermsForm>) => void; errors: Record<string, string> }) {
  const st = (k: string) => (errors[k] ? "error" : undefined) as "error" | undefined;
  return (
    <>
      <Field label="Coupon amount (₹)" error={errors.amount}>
        <InputNumber style={{ width: "100%" }} min={0} precision={2} prefix="₹" value={form.amount as number} status={st("amount")}
          onChange={(v) => set({ amount: v })} />
      </Field>
      <Field label="Minimum bill (₹)" error={errors.min_bill} hint="Optional. Compared with the bill's Subtotal, before GST.">
        <InputNumber style={{ width: "100%" }} min={0} precision={2} prefix="₹" value={form.min_bill as number} status={st("min_bill")}
          placeholder="No minimum" onChange={(v) => set({ min_bill: v })} />
      </Field>
      <Field label="Start date" error={errors.valid_from}>
        <DateFilter value={form.valid_from} status={st("valid_from")} onChange={(v) => set({ valid_from: v })} />
      </Field>
      <Field label="Expiry date" error={errors.valid_until} hint="Valid until the end of this day.">
        <DateFilter value={form.valid_until} status={st("valid_until")} onChange={(v) => set({ valid_until: v })} />
      </Field>
      <Field label="Offer description (printed on the coupon)" span={24}>
        <Input value={form.description} maxLength={120} showCount placeholder="Festival Special Offer" onChange={(e) => set({ description: e.target.value })} />
      </Field>
    </>
  );
}

function ReasonField({ value, onChange, error, label = "Reason" }: { value: string; onChange: (v: string) => void; error?: string | null; label?: string }) {
  return (
    <Field label={label} error={error} span={24}>
      <Input.TextArea rows={2} maxLength={500} value={value} status={error ? "error" : undefined} onChange={(e) => onChange(e.target.value)} />
    </Field>
  );
}

// ------------------------------------------------------------------ generate
export function GenerateDialog({ onClose, onDone }: { onClose: () => void; onDone: (lot: LotDetail) => void }) {
  const { message } = App.useApp();
  const generate = useGenerate();
  const [form, setForm] = useState<TermsForm>({ amount: null, min_bill: null, valid_from: today(), valid_until: "", description: "" });
  const [quantity, setQuantity] = useState<number | null>(null);
  const [note, setNote] = useState("");
  const [everywhere, setEverywhere] = useState(true);
  const branches = useMyBranches().data ?? [];
  const here = startBranch(branches, chosenBranch());
  const [tried, setTried] = useState(false);
  // One key per set of values: a repeated click or a lost answer returns the same lot, a changed form is a new one.
  const sent = useRef({ text: "", key: "" });
  const terms = checkTerms(form, today());
  const quantityError = checkQuantity(quantity);

  async function submit() {
    setTried(true);
    if (quantityError || Object.keys(terms).length) return;
    const body = { quantity: quantity!, note: note.trim(), all_branches: everywhere, ...termsBody(form) };
    const text = JSON.stringify(body);
    if (sent.current.text !== text) sent.current = { text, key: newIdempotencyKey() };
    try {
      onDone(await generate.mutateAsync({ body, key: sent.current.key }));
    } catch (e) {
      message.error(errorMessage(e, "Could not generate the coupons."));
    }
  }

  return (
    <Modal open width={620} title="Generate Coupons" okText="Generate" onOk={submit} onCancel={onClose} maskClosable={false}
      okButtonProps={{ loading: generate.isPending }}>
      <Row gutter={12}>
        <Field label="Number of coupons" error={tried ? quantityError : null} hint={`1 to ${MAX_LOT.toLocaleString("en-IN")} in one lot`} span={24}>
          <InputNumber autoFocus style={{ width: "100%" }} min={1} max={MAX_LOT} precision={0} value={quantity} onChange={setQuantity}
            status={tried && quantityError ? "error" : undefined} />
        </Field>
        <TermsFields form={form} set={(f) => setForm((x) => ({ ...x, ...f }))} errors={tried ? terms : {}} />
        <Field label="Office note (not printed)" span={24}>
          <Input value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
        </Field>
        {branches.length > 1 && (
          <Field label="Can be used" span={24}>
            <Radio.Group value={everywhere} onChange={(e) => setEverywhere(e.target.value)}
              options={[{ value: true, label: "At every branch" }, { value: false, label: `Only at ${here?.name}` }]} />
          </Field>
        )}
      </Row>
    </Modal>
  );
}

// ------------------------------------------------------------------ print
/** `generated`: opened straight after generating the lot. */
export function PrintDialog({ lotId, remaining, generated, onClose }: {
  lotId: number; remaining: number; generated?: boolean; onClose: () => void;
}) {
  const [quantity, setQuantity] = useState<number | null>(defaultPrint(remaining));
  const error = checkPrintQuantity(quantity, remaining);
  return (
    <Modal open title={generated ? `${plural(remaining)} have been generated` : "Print coupons"} okText="Open preview"
      cancelText={generated ? "Not now" : "Close"} onCancel={onClose} okButtonProps={{ disabled: Boolean(error) }}
      onOk={() => { openCouponPrint(lotId, { quantity: quantity! }); onClose(); }}>
      <Typography.Paragraph>
        How many coupons would you like to print now? {plural(remaining)} not printed yet; the rest can be printed later.
      </Typography.Paragraph>
      <InputNumber autoFocus min={1} max={defaultPrint(remaining)} precision={0} value={quantity} onChange={setQuantity} status={error ? "error" : undefined}
        aria-label="Coupons to print now" />
      <div><Typography.Text type={error ? "danger" : "secondary"} style={{ fontSize: 12 }}>
        {error ?? `${sheetsFor(quantity ?? 0)} A4 sheet(s), 8 coupons on each. At most ${MAX_PRINT} in one print.`}
      </Typography.Text></div>
    </Modal>
  );
}

// ------------------------------------------------------------------ edit, cancel
/** Loads the lot first: what the dialog says it will change is what the server is told to expect. */
function WithLot({ lotId, onClose, title, children }: {
  lotId: number; onClose: () => void; title: string; children: (lot: LotDetail) => ReactNode;
}) {
  const { data, isFetching, error } = useLot(lotId);
  const shown = useRef<LotDetail | null>(null);
  if (data && !isFetching && !shown.current) shown.current = data;
  if (shown.current) return <>{children(shown.current)}</>;
  return <Modal open title={title} footer={null} onCancel={onClose}>{error ? <Alert type="error" message={errorMessage(error)} /> : <Spin />}</Modal>;
}

function Blocked({ lot }: { lot: LotDetail }) {
  if (lot.waiting_answer) return <Alert type="warning" showIcon message="A print of this lot has no answer yet. Say what came out of the printer first." />;
  if (!lot.changeable) return <Alert type="info" showIcon message="This lot has no unprinted coupons. Printed coupons never change." />;
  return null;
}

export function EditTermsDialog({ lotId, onClose }: { lotId: number; onClose: () => void }) {
  return <WithLot lotId={lotId} onClose={onClose} title="Edit coupons">{(lot) => <EditTerms lot={lot} onClose={onClose} />}</WithLot>;
}

function EditTerms({ lot, onClose }: { lot: LotDetail; onClose: () => void }) {
  const { message } = App.useApp();
  const save = useEditTerms();
  const last = lot.terms_history[0];
  const [form, setForm] = useState<TermsForm>({
    amount: Number(last.amount), min_bill: last.min_bill === null ? null : Number(last.min_bill), valid_from: last.valid_from,
    valid_until: last.valid_until, description: last.description });
  const [reason, setReason] = useState("");
  const [tried, setTried] = useState(false);
  const errors = checkTerms(form, today(), last.valid_from);
  const blocked = lot.waiting_answer || !lot.changeable;

  async function submit() {
    setTried(true);
    if (Object.keys(errors).length || reasonError(reason)) return;
    try {
      await save.mutateAsync({ id: lot.id, body: { ...termsBody(form), base_version: last.version, expected_count: lot.changeable, reason: reason.trim() } });
      message.success(`${plural(lot.changeable)} of ${lot.lot_no} changed.`);
      onClose();
    } catch (e) {
      message.error(errorMessage(e, "Could not save the change."));
    }
  }

  return (
    <Modal open width={620} title={`Edit ${lot.lot_no}`} okText={blocked ? "Save" : `Change ${plural(lot.changeable)}`} onOk={submit} onCancel={onClose} maskClosable={false}
      okButtonProps={{ loading: save.isPending, disabled: blocked }}>
      {blocked ? <Blocked lot={lot} /> : (
        <>
          <Alert type="info" showIcon style={{ marginBottom: 12 }} message={`This changes ${plural(lot.changeable)} not printed yet.${
            lot.counts.printed ? ` The ${plural(lot.counts.printed)} already printed keep their terms.` : ""} Codes and quantity never change.`} />
          <Row gutter={12}>
            <TermsFields form={form} set={(f) => setForm((x) => ({ ...x, ...f }))} errors={tried ? errors : {}} />
            <ReasonField value={reason} onChange={setReason} error={tried ? reasonError(reason) : null} label="Reason for the change" />
          </Row>
        </>
      )}
    </Modal>
  );
}

export function CancelRemainingDialog({ lotId, onClose }: { lotId: number; onClose: () => void }) {
  return <WithLot lotId={lotId} onClose={onClose} title="Cancel remaining coupons">{(lot) => <CancelRemaining lot={lot} onClose={onClose} />}</WithLot>;
}

function CancelRemaining({ lot, onClose }: { lot: LotDetail; onClose: () => void }) {
  const { message } = App.useApp();
  const cancel = useCancelRemaining();
  const [reason, setReason] = useState("");
  const [tried, setTried] = useState(false);
  const blocked = lot.waiting_answer || !lot.changeable;

  async function submit() {
    setTried(true);
    if (reasonError(reason)) return;
    try {
      await cancel.mutateAsync({ id: lot.id, expected_count: lot.changeable, reason: reason.trim() });
      message.success(`${plural(lot.changeable)} of ${lot.lot_no} cancelled.`);
      onClose();
    } catch (e) {
      message.error(errorMessage(e, "Could not cancel the coupons."));
    }
  }

  return (
    <Modal open title={`Cancel the remaining coupons of ${lot.lot_no}`} okText={blocked ? "Cancel coupons" : `Cancel ${plural(lot.changeable)}`} cancelText="Back" onOk={submit}
      onCancel={onClose} okButtonProps={{ danger: true, loading: cancel.isPending, disabled: blocked }}>
      {blocked ? <Blocked lot={lot} /> : (
        <>
          <Alert type="warning" showIcon style={{ marginBottom: 12 }} message={`${plural(lot.changeable)} not printed yet will be cancelled for good.`}
            description={`${lot.counts.printed ? `The ${plural(lot.counts.printed)} already printed stay as they are. ` : ""}Cancelled coupons are kept on record and cannot be used again.`} />
          <Row><ReasonField value={reason} onChange={setReason} error={tried ? reasonError(reason) : null} /></Row>
        </>
      )}
    </Modal>
  );
}

export function CancelCouponDialog({ coupon, onClose }: { coupon: CouponRow; onClose: () => void }) {
  const { message } = App.useApp();
  const cancel = useCancelCoupon();
  const [reason, setReason] = useState("");
  const [tried, setTried] = useState(false);

  async function submit() {
    setTried(true);
    if (reasonError(reason)) return;
    try {
      await cancel.mutateAsync({ id: coupon.id, reason: reason.trim() });
      message.success("The coupon is cancelled.");
      onClose();
    } catch (e) {
      message.error(errorMessage(e, "Could not cancel the coupon."));
    }
  }

  return (
    <Modal open title={`Cancel coupon ${coupon.code}`} okText="Cancel this coupon" cancelText="Back" onOk={submit} onCancel={onClose}
      okButtonProps={{ danger: true, loading: cancel.isPending }}>
      <Alert type="warning" showIcon style={{ marginBottom: 12 }} message={`This ₹${fmtMoney(coupon.amount)} coupon is printed and may be with a customer.`}
        description="Once cancelled it can never be used, even if the customer brings the paper." />
      <Row><ReasonField value={reason} onChange={setReason} error={tried ? reasonError(reason) : null} /></Row>
    </Modal>
  );
}

/** Everything that happened to a coupon, oldest first (needs coupon_history:read). */
export function CouponTimeline({ couponId }: { couponId: number }) {
  const { data, error } = useCouponHistory(couponId);
  if (error) return <Alert type="error" message={errorMessage(error)} />;
  if (!data) return <Spin />;
  return (
    <Timeline items={data.map((h) => ({ children: (
      <>
        <b>{h.what}</b>
        <div><Typography.Text type="secondary">{when(h.at)} · {h.by}</Typography.Text></div>
        {h.note && <div>{h.note}</div>}
      </>
    ) }))} />
  );
}

export function CouponHistoryDrawer({ coupon, onClose }: { coupon: { id: number; code: string }; onClose: () => void }) {
  return (
    <Drawer open width={420} title={`Coupon ${coupon.code}`} onClose={onClose}><CouponTimeline couponId={coupon.id} /></Drawer>
  );
}

/** /schemes/:id: one chit (?pay=1 opens Add Payment). Payments, corrections (versions), voids, gifts, credibility,
 *  Update Due No, closure (the disbursement, cancel closure, refund) and the history. Every write carries an Idempotency-Key. */
import { useEffect, useRef, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { Alert, App, Button, Card, Col, DatePicker, Descriptions, Empty, Input, InputNumber, Modal, Row, Segmented, Select, Space, Table, Tag, Timeline, Typography } from "antd";
import { CheckCircleOutlined, CloseCircleOutlined, DollarOutlined, RollbackOutlined, EditOutlined, GiftOutlined, HistoryOutlined, PrinterOutlined, StopOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { BackButton } from "@/components/BackButton";
import { GoldButton } from "@/components/GoldButton";
import { RowActions } from "@/components/RowActions";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { useEmployeeOptions } from "@/features/employees/api";
import { newIdempotencyKey } from "@/features/inventory/api";
import { MONEY_MODES } from "@/features/sales/saleRules";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";
import { useChit, useChitWrite, useClosurePreview, usePaymentVersions, useSchemeRate, type ChitDetail, type Disbursement, type SchemePayment } from "./api";
import { ChitStatus, COLLECTION_TYPES, CREDIBILITY, ENROLMENT_TYPES } from "./ChitsPages";
import { addRupees, closureInr, ENTRY_KIND_LABEL, gramsFor, instalmentsAmount, paymentProblems, type EntryKind } from "./schemeRules";
import { bonusText } from "./SchemeTypesPage";

const L = ({ children }: { children: React.ReactNode }) => <div style={{ fontSize: 12, color: "#64748b", marginBottom: 4 }}>{children}</div>;
const KIND_TEXT: Record<string, string> = {
  enrolled: "Enrolled", edited: "Details changed", credibility: "Credibility changed", due_updated: "Due No updated", cancelled: "Enrolment cancelled",
  payment: "Payment received", payment_corrected: "Payment corrected", payment_voided: "Payment voided", gift_issued: "Gift issued", gift_cancelled: "Gift cancelled",
  closed: "Chit closed", closure_cancelled: "Closure cancelled", refunded: "Refund paid",
};

/** One write: a fresh key per new request; the same key again only when there was no answer. */
function useWrite(onDone: () => void) {
  const write = useChitWrite();
  const { message } = App.useApp();
  const key = useRef(newIdempotencyKey());
  async function run(path: string, body: unknown, ok: string, method: "post" | "put" = "post") {
    try {
      await write.mutateAsync({ path, body, key: key.current, method });
      key.current = newIdempotencyKey();
      message.success(ok);
      onDone();
    } catch (e) {
      if ((e as { response?: unknown }).response) key.current = newIdempotencyKey();
      message.error(errorMessage(e), 6);
    }
  }
  return { run, busy: write.isPending };
}

function PaymentModal({ chit, payment, onClose }: { chit: ChitDetail; payment: SchemePayment | null; onClose: () => void }) {
  const { can } = useAuth();
  const today = dayjs().format("YYYY-MM-DD");
  const employees = useEmployeeOptions();
  const fixedKind: EntryKind | null = payment ? payment.entry_kind : null;
  const [kind, setKind] = useState<EntryKind>(fixedKind ?? "current");
  const [date, setDate] = useState(payment?.payment_date ?? today);
  const openDues = chit.months - chit.dues_paid + (payment?.status === "active" ? payment.instalments : 0);
  const [n, setN] = useState(payment?.instalments ?? 1);
  const [mode, setMode] = useState(payment?.mode ?? "Cash");
  const [reference, setReference] = useState(payment?.reference ?? "");
  const [agentId, setAgentId] = useState<number | null>(payment?.agent_id ?? null);
  const [counter, setCounter] = useState(payment?.counter_no ?? "");
  const [collection, setCollection] = useState(payment?.collection_type ?? chit.collection_type);
  const [remarks, setRemarks] = useState(payment?.remarks ?? "");
  const [sourceRef, setSourceRef] = useState("");
  const [reason, setReason] = useState("");
  const weight = chit.kind === "weight";
  const dayRate = useSchemeRate(weight ? date : null);
  const [rate, setRate] = useState<string | null>(payment?.rate ?? null);
  const [grams, setGrams] = useState(payment?.entry_kind === "imported" ? payment.grams ?? "" : "");
  useEffect(() => { if (!payment && dayRate.data) setRate(dayRate.data.rate); }, [dayRate.data, payment]);
  useEffect(() => { if (!payment) setDate(kind === "current" ? today : kind === "late" ? dayjs().subtract(1, "day").format("YYYY-MM-DD") : chit.enrol_date); }, [kind]); // eslint-disable-line react-hooks/exhaustive-deps
  const amount = instalmentsAmount(chit.instalment, n);
  const rateText = rate ?? "";
  const override = weight && dayRate.data && rateText !== (dayRate.data.rate ?? "") && rateText !== (payment?.rate ?? "");
  const computed = weight ? gramsFor(amount, rateText) : null;
  const problems = [
    ...paymentProblems({ entryKind: payment ? "imported" : kind, paymentDate: date, today: payment ? (payment.entered_on > today ? payment.entered_on : today) : today,
      enrolDate: chit.enrol_date, instalments: n, amount, instalment: chit.instalment, openDues, mode, kind: chit.kind, rate: rateText, grams }),
    ...(payment && reason.trim().length < 5 ? ["Give the reason for the correction (at least 5 characters)."] : []),
    ...(override && !can("scheme:rate_override") ? ["Another rate than the day's needs the permission scheme:rate_override."] : []),
  ];
  const { run, busy } = useWrite(onClose);
  const body = { payment_date: date, instalments: n, amount, rate: weight ? rateText : null,
    grams: weight && kind === "imported" && grams ? grams : null, mode, reference, agent_id: agentId, counter_no: counter,
    collection_type: collection, remarks };
  const submit = () => (payment
    ? run(`/payments/${payment.id}/correct`, { ...body, reason }, `Receipt ${payment.receipt_no ?? payment.source_ref} corrected`)
    : run(`/chits/${chit.id}/payments`, { ...body, entry_kind: kind, source_ref: sourceRef }, "Payment saved"));
  return (
    <Modal open width={720} title={payment ? `Correct receipt ${payment.receipt_no ?? payment.source_ref}` : `Add payment to ${chit.chit_no}`}
      onCancel={onClose} onOk={submit} okText={payment ? "Save correction" : "Save Payment"} confirmLoading={busy} okButtonProps={{ disabled: problems.length > 0 }}>
      <Row gutter={[12, 10]}>
        <Col xs={24}><L>Entry</L>
          {fixedKind ? <b>{ENTRY_KIND_LABEL[fixedKind]}</b> : (
            <Segmented value={kind} onChange={(v) => setKind(v as EntryKind)} options={[
              { value: "current", label: "Received today" },
              { value: "late", label: "Late entry (received earlier)", disabled: !can("scheme:backdate") },
              { value: "imported", label: "Old system history", disabled: !can("scheme:import") }]} />)}
          {kind === "imported" && !payment && <div style={{ fontSize: 11, color: "#b45309" }}>History from the old system: no receipt number, never in the Day Book; recorded grams are kept as given.</div>}
        </Col>
        <Col xs={12} md={6}><L>Payment date</L>
          <DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" allowClear={false} value={dayjs(date)} disabled={!payment && kind === "current"}
            disabledDate={(d) => d.format("YYYY-MM-DD") > today || d.format("YYYY-MM-DD") < chit.enrol_date} onChange={(d) => d && setDate(d.format("YYYY-MM-DD"))} /></Col>
        <Col xs={12} md={6}><L>Instalments (of {openDues} open)</L><InputNumber style={{ width: "100%" }} min={1} max={Math.max(1, openDues)} value={n} onChange={(v) => setN(v ?? 1)} /></Col>
        <Col xs={12} md={6}><L>Amount (₹)</L><Input value={fmtMoney(amount)} disabled /></Col>
        <Col xs={12} md={6}><L>Due No</L><b>{chit.dues_paid + 1 - (payment?.status === "active" ? payment.instalments : 0)}{n > 1 ? `–${chit.dues_paid + n - (payment?.status === "active" ? payment.instalments : 0)}` : ""} of {chit.months}</b></Col>
        {weight && <>
          <Col xs={12} md={6}><L>Rate (₹/g, 99.9){dayRate.data?.rate ? ` · day ${fmtMoney(dayRate.data.rate)}` : " · no rate set"}</L>
            <Input inputMode="decimal" value={rateText} status={override && !can("scheme:rate_override") ? "error" : undefined}
              disabled={!can("scheme:rate_override") && Boolean(dayRate.data?.rate)} onChange={(e) => setRate(e.target.value)} /></Col>
          <Col xs={12} md={6}><L>Grams</L>{kind === "imported"
            ? <Input inputMode="decimal" placeholder={computed ?? ""} value={grams} onChange={(e) => setGrams(e.target.value)} />
            : <b style={{ fontSize: 16 }}>{computed ?? "—"} g</b>}</Col>
        </>}
        <Col xs={12} md={6}><L>Mode</L><Select style={{ width: "100%" }} value={mode} onChange={setMode} options={MONEY_MODES.map((m) => ({ value: m, label: m }))} /></Col>
        <Col xs={12} md={6}><L>Reference</L><Input maxLength={60} value={reference} onChange={(e) => setReference(e.target.value)} /></Col>
        <Col xs={12} md={6}><L>Agent</L><Select allowClear showSearch optionFilterProp="label" style={{ width: "100%" }} value={agentId ?? undefined}
          onChange={(v) => setAgentId(v ?? null)} options={(employees.data ?? []).map((e) => ({ value: e.id, label: e.name }))} /></Col>
        <Col xs={12} md={6}><L>Counter No</L><Input maxLength={20} value={counter} onChange={(e) => setCounter(e.target.value)} /></Col>
        <Col xs={12} md={6}><L>Collection type</L><Select style={{ width: "100%" }} value={collection} onChange={setCollection} options={COLLECTION_TYPES.map((v) => ({ value: v, label: v }))} /></Col>
        {kind === "imported" && !payment && <Col xs={12} md={6}><L>Old receipt no.</L><Input maxLength={40} value={sourceRef} onChange={(e) => setSourceRef(e.target.value)} /></Col>}
        <Col xs={24}><L>Remarks</L><Input maxLength={1000} value={remarks} onChange={(e) => setRemarks(e.target.value)} /></Col>
        {payment && <Col xs={24}><L>Reason for the correction *</L><Input maxLength={255} value={reason} onChange={(e) => setReason(e.target.value)} /></Col>}
      </Row>
      {problems.length > 0 && <Alert type="warning" showIcon style={{ marginTop: 12 }} message={problems[0]} />}
    </Modal>
  );
}

function ReasonModal({ title, ok, onSubmit, onClose, busy, danger = true }: { title: string; ok: string; busy: boolean; danger?: boolean; onSubmit: (r: string) => void; onClose: () => void }) {
  const [reason, setReason] = useState("");
  return (
    <Modal open title={title} onCancel={onClose} okText={ok} okButtonProps={{ danger, disabled: reason.trim().length < 5 }} confirmLoading={busy} onOk={() => onSubmit(reason)}>
      <L>Reason * (at least 5 characters)</L><Input.TextArea rows={3} maxLength={255} value={reason} onChange={(e) => setReason(e.target.value)} />
    </Modal>
  );
}

function VersionsModal({ payment, onClose }: { payment: SchemePayment; onClose: () => void }) {
  const { data } = usePaymentVersions(payment.id);
  return (
    <Modal open width={900} footer={null} title={`History of receipt ${payment.receipt_no ?? payment.source_ref}`} onCancel={onClose}>
      <Table rowKey="version" size="small" pagination={false} dataSource={data ?? []} columns={[
        { title: "Version", dataIndex: "version" }, { title: "Date", key: "d", render: (_, v) => fmtDate(v.payment_date) },
        { title: "Instalments", dataIndex: "instalments" }, { title: "Amount", key: "a", align: "right", render: (_, v) => fmtMoney(v.amount) },
        { title: "Rate", key: "r", render: (_, v) => v.rate ?? "—" }, { title: "Grams", key: "g", render: (_, v) => v.grams ?? "—" },
        { title: "Mode", dataIndex: "mode" }, { title: "Reason", dataIndex: "reason" },
        { title: "By", key: "b", render: (_, v) => `${v.created_by_name} · ${dayjs(v.created_at).format("DD-MM-YYYY HH:mm")}` },
      ]} />
    </Modal>
  );
}

function GiftModal({ chit, onClose }: { chit: ChitDetail; onClose: () => void }) {
  const employees = useEmployeeOptions();
  const [item, setItem] = useState("");
  const [qty, setQty] = useState(1);
  const [date, setDate] = useState(dayjs().format("YYYY-MM-DD"));
  const [emp, setEmp] = useState<number | null>(null);
  const [remarks, setRemarks] = useState("");
  const { run, busy } = useWrite(onClose);
  return (
    <Modal open title={`Gift issue · ${chit.chit_no}`} onCancel={onClose} okText="Issue Gift" confirmLoading={busy} okButtonProps={{ disabled: !item.trim() }}
      onOk={() => run(`/chits/${chit.id}/gifts`, { item, quantity: qty, issue_date: date, employee_id: emp, remarks }, "Gift recorded")}>
      <Row gutter={[12, 10]}>
        <Col span={16}><L>Item *</L><Input maxLength={120} value={item} onChange={(e) => setItem(e.target.value)} /></Col>
        <Col span={8}><L>Quantity</L><InputNumber min={1} max={100} style={{ width: "100%" }} value={qty} onChange={(v) => setQty(v ?? 1)} /></Col>
        <Col span={12}><L>Issue date</L><DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" allowClear={false} value={dayjs(date)}
          disabledDate={(d) => d.isAfter(dayjs(), "day")} onChange={(d) => d && setDate(d.format("YYYY-MM-DD"))} /></Col>
        <Col span={12}><L>Employee</L><Select allowClear showSearch optionFilterProp="label" style={{ width: "100%" }} value={emp ?? undefined} onChange={(v) => setEmp(v ?? null)}
          options={(employees.data ?? []).map((e) => ({ value: e.id, label: e.name }))} /></Col>
        <Col span={24}><L>Remarks</L><Input maxLength={1000} value={remarks} onChange={(e) => setRemarks(e.target.value)} /></Col>
      </Row>
    </Modal>
  );
}

function DetailsModal({ chit, onClose }: { chit: ChitDetail; onClose: () => void }) {
  const employees = useEmployeeOptions();
  const [emp, setEmp] = useState<number | null>(chit.employee_id);
  const [collection, setCollection] = useState(chit.collection_type);
  const [enrolment, setEnrolment] = useState(chit.enrolment_type);
  const [sourceRef, setSourceRef] = useState(chit.source_ref);
  const [remark, setRemark] = useState(chit.remark);
  const { run, busy } = useWrite(onClose);
  return (
    <Modal open title={`Edit details · ${chit.chit_no}`} onCancel={onClose} okText="Save" confirmLoading={busy}
      onOk={() => run(`/chits/${chit.id}`, { employee_id: emp, collection_type: collection, enrolment_type: enrolment, source_ref: sourceRef, remark }, "Details saved", "put")}>
      <Alert type="info" showIcon style={{ marginBottom: 12 }} message="The terms of a chit (instalment, months, bonus, adjustment) never change." />
      <Row gutter={[12, 10]}>
        <Col span={12}><L>Employee</L><Select allowClear showSearch optionFilterProp="label" style={{ width: "100%" }} value={emp ?? undefined} onChange={(v) => setEmp(v ?? null)}
          options={(employees.data ?? []).map((e) => ({ value: e.id, label: e.name }))} /></Col>
        <Col span={12}><L>Collection type</L><Select style={{ width: "100%" }} value={collection} onChange={setCollection} options={COLLECTION_TYPES.map((v) => ({ value: v, label: v }))} /></Col>
        <Col span={12}><L>Enrolment type</L><Select style={{ width: "100%" }} value={enrolment} onChange={setEnrolment} options={ENROLMENT_TYPES.map((v) => ({ value: v, label: v }))} /></Col>
        <Col span={12}><L>Old Chit ID</L><Input maxLength={40} value={sourceRef} onChange={(e) => setSourceRef(e.target.value)} /></Col>
        <Col span={24}><L>Remark</L><Input.TextArea rows={2} maxLength={1000} value={remark} onChange={(e) => setRemark(e.target.value)} /></Col>
      </Row>
    </Modal>
  );
}

function CredibilityModal({ chit, onClose }: { chit: ChitDetail; onClose: () => void }) {
  const [value, setValue] = useState(chit.credibility);
  const [reason, setReason] = useState("");
  const { run, busy } = useWrite(onClose);
  return (
    <Modal open title={`Credibility · ${chit.chit_no}`} onCancel={onClose} okText="Save" confirmLoading={busy}
      okButtonProps={{ disabled: value === chit.credibility || reason.trim().length < 5 }}
      onOk={() => run(`/chits/${chit.id}/credibility`, { credibility: value, reason }, "Credibility saved")}>
      <Segmented value={value} onChange={(v) => setValue(v as typeof value)} options={Object.entries(CREDIBILITY).map(([k, c]) => ({ value: k, label: c.label }))} />
      <div style={{ marginTop: 12 }}><L>Reason *</L><Input maxLength={255} value={reason} onChange={(e) => setReason(e.target.value)} /></div>
    </Modal>
  );
}

function DueModal({ chit, onClose }: { chit: ChitDetail; onClose: () => void }) {
  const [value, setValue] = useState(chit.due_offset);
  const [reason, setReason] = useState("");
  const { run, busy } = useWrite(onClose);
  const recorded = chit.dues_paid - chit.due_offset;
  return (
    <Modal open title={`Update Due No · ${chit.chit_no}`} onCancel={onClose} okText="Save" confirmLoading={busy}
      okButtonProps={{ disabled: value === chit.due_offset || reason.trim().length < 5 || value + recorded > chit.months }}
      onOk={() => run(`/chits/${chit.id}/due-offset`, { due_offset: value, reason }, "Due No updated")}>
      <Alert type="info" showIcon style={{ marginBottom: 12 }} message="For an existing chit: the dues it settled in the old system before its first payment entered here. They count towards completing the chit, not towards the money held (enter old payments as Old system history for that)." />
      <L>Dues settled before ({recorded} recorded here, {chit.months} in all)</L>
      <InputNumber min={0} max={chit.months - recorded} value={value} onChange={(v) => setValue(v ?? 0)} />
      <div style={{ marginTop: 12 }}><L>Reason *</L><Input maxLength={255} value={reason} onChange={(e) => setReason(e.target.value)} /></div>
    </Modal>
  );
}

/** Close Chit: the server finds the closure type (maturity or early); the cashier picks the basis of a Weight chit
 *  at maturity, an optional offer (scheme:offer) and confirms. */
function CloseModal({ chit, onClose }: { chit: ChitDetail; onClose: () => void }) {
  const { can } = useAuth();
  const { data: p, error } = useClosurePreview(chit.id, true);
  const employees = useEmployeeOptions();
  const { run, busy } = useWrite(onClose);
  const [basis, setBasis] = useState<"INR" | "WEIGHT" | null>(null);
  const [rate, setRate] = useState<number | null>(null);
  const [offer, setOffer] = useState<number | null>(null);
  const [offerReason, setOfferReason] = useState("");
  const [type, setType] = useState<"sale" | "new_advance">("sale");
  const [employee, setEmployee] = useState<number | undefined>(chit.employee_id ?? undefined);
  const [remarks, setRemarks] = useState("");
  const [confirmEarly, setConfirmEarly] = useState(false);
  if (error) return <Modal open title="Close Chit" onCancel={onClose} footer={null}><Alert type="error" showIcon message={errorMessage(error)} /></Modal>;
  if (!p) return <Modal open title="Close Chit" onCancel={onClose} footer={null} loading />;
  const early = p.closure_type === "early";
  const b = basis ?? p.options[0].basis;
  const weightBasis = chit.kind === "weight" && !early;
  const closingRate = rate ?? (p.rate ? Number(p.rate) : null);
  const opt = p.options.find((o) => o.basis === b) ?? p.options[0];
  // Rupees of a Weight chit at the closing rate: exact, the same rounding as the server (principal and bonus apart).
  const offerText = early ? "0" : (offer ?? 0).toFixed(2);
  const shownInr = weightBasis && b === "INR"
    ? closureInr(p.principal_grams ?? "0", p.bonus, closingRate ? closingRate.toFixed(2) : "0", offerText)?.total ?? "0.00"
    : addRupees(opt.value_inr ?? "0", offerText) ?? "0.00";
  const problems = [
    ...(weightBasis && !closingRate ? ["Enter the closing rate (no 99.9 rate today)."] : []),
    ...((offer ?? 0) > 0 && offerReason.trim().length < 5 ? ["Give the reason for the offer."] : []),
    ...(early && !confirmEarly ? ["Confirm the early closure."] : []),
  ];
  const submit = () => run(`/chits/${chit.id}/close`, {
    closure_type: p.closure_type, basis: weightBasis ? b : "INR", rate: weightBasis ? closingRate : null,
    offer_amount: early ? 0 : (offer ?? 0), offer_reason: offerReason, disbursement_type: type, employee_id: employee ?? null, remarks,
  }, "Chit closed: disbursement created");
  return (
    <Modal open width={620} title={`Close Chit ${chit.chit_no}`} onCancel={onClose} okText={early ? "Close early" : "Close at maturity"}
      okButtonProps={{ danger: early, disabled: Boolean(p.blocked) || problems.length > 0, loading: busy }} onOk={submit}>
      {p.blocked ? <Alert type="error" showIcon message={p.blocked} /> : <>
        <Alert type={early ? "warning" : "success"} showIcon style={{ marginBottom: 12 }}
          message={early ? "Early closure" : p.bonus_eligible ? "Maturity closure, bonus earned" : "Maturity closure, no bonus"}
          description={early ? `${chit.dues_paid} of ${chit.months} instalments paid${p.maturity_reached ? "" : `, matures ${fmtDate(chit.maturity_date)}`}. `
            + "The customer gets back the money paid in, ₹" + fmtMoney(p.principal_cost) + ", as purchase credit only: no bonus, offer or wastage waiver"
            + (chit.kind === "weight" ? ", and the grams are not kept." : ".")
            : p.bonus_eligible ? `Bonus: ${chit.kind === "weight" ? `${p.bonus} g` : `₹${fmtMoney(p.bonus)}`}.` : p.bonus_reason} />
        {weightBasis && <><L>Take the value as</L>
          <Segmented block value={b} onChange={(v) => setBasis(v as "INR" | "WEIGHT")} style={{ marginBottom: 12 }}
            options={[{ value: "WEIGHT", label: `Grams: ${p.options[0].grams} g` }, { value: "INR", label: "Rupees at the closing rate" }]} /></>}
        <Row gutter={12}>
          {weightBasis && <Col span={8}><L>Closing rate (99.9, ₹/g)</L>
            <InputNumber style={{ width: "100%" }} min={0.01} precision={2} value={closingRate} disabled={!can("scheme:rate_override") && Boolean(p.rate)}
              onChange={(v) => setRate(v)} /></Col>}
          <Col span={weightBasis ? 8 : 12}><L>Use for</L>
            <Select style={{ width: "100%" }} value={type} onChange={setType} options={[{ value: "sale", label: "Sale" }, { value: "new_advance", label: "New Advance (order)" }]} /></Col>
          <Col span={weightBasis ? 8 : 12}><L>Employee</L>
            <Select style={{ width: "100%" }} allowClear showSearch optionFilterProp="label" value={employee} onChange={setEmployee} options={(employees.data ?? []).map((e) => ({ value: e.id, label: e.name }))} /></Col>
        </Row>
        {!early && can("scheme:offer") && <Row gutter={12} style={{ marginTop: 12 }}>
          <Col span={8}><L>Offer (₹, optional)</L><InputNumber style={{ width: "100%" }} min={0} precision={2} value={offer} onChange={setOffer} /></Col>
          <Col span={16}><L>Offer reason</L><Input value={offerReason} maxLength={255} onChange={(e) => setOfferReason(e.target.value)} disabled={!(offer ?? 0)} /></Col>
        </Row>}
        <div style={{ marginTop: 12 }}><L>Remarks</L><Input.TextArea rows={2} maxLength={1000} value={remarks} onChange={(e) => setRemarks(e.target.value)} /></div>
        <div style={{ marginTop: 12, padding: 10, background: "#f8fafc", borderRadius: 6 }}>
          <div>Money paid in: <b>₹{fmtMoney(p.principal_cost)}</b>{p.principal_grams && <> · held <b>{p.principal_grams} g</b></>}</div>
          {weightBasis && b === "WEIGHT"
            ? <div style={{ fontSize: 16, marginTop: 4 }}>Disbursement: <b>{opt.grams} g</b>{(offer ?? 0) > 0 && <> + offer <b>₹{fmtMoney(offer!)}</b></>}</div>
            : <div style={{ fontSize: 16, marginTop: 4 }}>Disbursement: <b>₹{fmtMoney(shownInr)}</b></div>}
        </div>
        {early && <div style={{ marginTop: 12 }}><label><input type="checkbox" checked={confirmEarly} onChange={(e) => setConfirmEarly(e.target.checked)} /> The customer asks to close early on these terms.</label></div>}
        {problems.length > 0 && !early && <Alert type="info" style={{ marginTop: 12 }} message={problems.join(" ")} />}
      </>}
    </Modal>
  );
}

function RefundModal({ disb, onClose }: { disb: Disbursement; onClose: () => void }) {
  const { run, busy } = useWrite(onClose);
  const [mode, setMode] = useState<string>("Cash");
  const [reference, setReference] = useState("");
  const [reason, setReason] = useState("");
  const forfeit = [Number(disb.bonus_left) > 0 && `bonus ${disb.basis === "WEIGHT" ? `${disb.bonus_left} g` : `₹${fmtMoney(disb.bonus_left)}`}`,
    Number(disb.offer_left) > 0 && `offer ₹${fmtMoney(disb.offer_left)}`].filter(Boolean).join(" and ");
  return (
    <Modal open title={`Refund ${disb.disb_no}`} onCancel={onClose} okText={`Pay ₹${fmtMoney(disb.refundable ?? "0")}`} okButtonProps={{ danger: true, loading: busy, disabled: reason.trim().length < 5 }}
      onOk={() => run(`/disbursements/${disb.id}/refund`, { mode, reference, reason }, "Refund recorded")}>
      <Alert type="warning" showIcon style={{ marginBottom: 12 }} message={`Pays back the unused principal: ₹${fmtMoney(disb.refundable ?? "0")}`}
        description={(disb.basis === "WEIGHT" ? `${disb.principal_left} g at the money actually paid in for them. ` : "") + (forfeit ? `The ${forfeit} left is forfeited. ` : "") + "The disbursement is then finished."} />
      <Row gutter={12}><Col span={12}><L>Mode</L><Select style={{ width: "100%" }} value={mode} onChange={setMode} options={MONEY_MODES.map((m) => ({ value: m, label: m }))} /></Col>
        <Col span={12}><L>Reference</L><Input value={reference} maxLength={60} onChange={(e) => setReference(e.target.value)} /></Col></Row>
      <div style={{ marginTop: 12 }}><L>Reason</L><Input.TextArea rows={2} maxLength={255} value={reason} onChange={(e) => setReason(e.target.value)} /></div>
    </Modal>
  );
}

const unit = (d: Disbursement, v: string) => (d.basis === "WEIGHT" ? `${v} g` : `₹${fmtMoney(v)}`);

function DisbursementCard({ d, onCancel, onRefund }: { d: Disbursement; onCancel?: () => void; onRefund?: () => void }) {
  return (
    <Card size="small" style={{ marginTop: 12 }} title={<>Disbursement {d.disb_no} <Tag color={d.use_status === "Completed" ? "blue" : d.use_status === "Refunded" ? "purple" : "gold"}>{d.use_status}</Tag></>}
      extra={<Space>
        <Button size="small" icon={<PrinterOutlined />} onClick={() => window.open(`/schemes/disbursements/${d.id}/print`, "_blank")}>Voucher</Button>
        {onRefund && <Button size="small" danger icon={<DollarOutlined />} onClick={onRefund}>Refund</Button>}
        {onCancel && <Button size="small" danger icon={<RollbackOutlined />} onClick={onCancel}>Cancel Closure</Button>}
      </Space>}>
      <Descriptions size="small" column={{ xs: 1, md: 4 }} items={[
        { key: "d", label: "Date", children: fmtDate(d.disb_date) },
        { key: "c", label: "Closure", children: d.closure_type === "early" ? "Early (principal only)" : "Maturity" },
        { key: "b", label: "Value in", children: d.basis === "WEIGHT" ? "Grams" : "Rupees" },
        { key: "t", label: "Use for", children: d.disbursement_type === "sale" ? "Sale" : "New Advance" },
        ...(d.rate ? [{ key: "r", label: "Closing rate", children: `₹${fmtMoney(d.rate)}` }] : []),
        { key: "pc", label: "Money paid in", children: `₹${fmtMoney(d.principal_cost)}${d.principal_grams ? ` (${d.principal_grams} g)` : ""}` },
        { key: "p", label: "Principal", children: `${unit(d, d.principal_open)} · left ${unit(d, d.principal_left)}` },
        { key: "bo", label: "Bonus", children: d.bonus_eligible ? `${unit(d, d.bonus_open)} · left ${unit(d, d.bonus_left)}` : "Not earned" },
        ...(Number(d.offer_amount) > 0 ? [{ key: "o", label: "Offer", children: `₹${fmtMoney(d.offer_amount)} · left ₹${fmtMoney(d.offer_left)} (${d.offer_reason})` }] : []),
        { key: "e", label: "By", children: `${d.created_by_name}${d.employee_name ? ` · ${d.employee_name}` : ""}` },
        ...(d.remarks ? [{ key: "rm", label: "Remarks", children: d.remarks }] : []),
      ]} />
      <div style={{ fontSize: 18, fontWeight: 700, marginTop: 6 }}>Available: {d.basis === "WEIGHT" ? `${d.available_grams} g` : `₹${fmtMoney(d.available_inr!)}`}
        {d.basis === "WEIGHT" && Number(d.offer_left) > 0 && <span> + ₹{fmtMoney(d.offer_left)} offer</span>}</div>
      {d.entries.length > 0 && <Table rowKey="id" size="small" pagination={false} style={{ marginTop: 8 }} dataSource={d.entries} columns={[
        { title: "Date", key: "d", render: (_, e) => fmtDate(e.entry_date) },
        { title: "Entry", key: "k", render: (_, e) => (e.kind === "refund" ? "Refund" : e.kind === "use" ? `Used on ${e.source_ref || e.source_type}` : "Reversed") },
        { title: "Principal", key: "p", align: "right", render: (_, e) => unit(d, e.principal) },
        { title: "Bonus", key: "b", align: "right", render: (_, e) => unit(d, e.bonus) },
        { title: "Offer", key: "o", align: "right", render: (_, e) => `₹${fmtMoney(e.offer)}` },
        { title: "Amount", key: "a", align: "right", render: (_, e) => `₹${fmtMoney(e.amount)}` },
        { title: "Mode / reason", key: "m", render: (_, e) => `${e.mode}${e.reference ? ` · ${e.reference}` : ""}${e.reason ? ` · ${e.reason}` : ""}` },
        { title: "By", key: "by", render: (_, e) => e.created_by_name },
      ]} />}
    </Card>
  );
}

type Dialog = { kind: "pay" } | { kind: "correct" | "void" | "versions"; payment: SchemePayment } | { kind: "gift" | "details" | "credibility" | "due" | "cancel" }
  | { kind: "gift_cancel"; giftId: number } | { kind: "close" } | { kind: "close_cancel" | "refund"; disb: Disbursement };

export function ChitViewPage() {
  const { id } = useParams();
  const { can } = useAuth();
  const { data: c, error } = useChit(Number(id));
  const [params, setParams] = useSearchParams();
  const [dialog, setDialog] = useState<Dialog | null>(null);
  useEffect(() => {
    if (params.get("pay") && c) { if (c.status === "active") setDialog({ kind: "pay" }); setParams({}, { replace: true }); }
  }, [params, c]); // eslint-disable-line react-hooks/exhaustive-deps
  const close = () => setDialog(null);
  const reasonWrite = useWrite(close);
  if (error) return <Alert type="error" showIcon message={errorMessage(error, "Chit not found")} />;
  if (!c) return <Card loading />;
  const active = c.status === "active";
  const weight = c.kind === "weight";

  return (
    <div>
      <div style={{ marginBottom: 12, display: "flex", justifyContent: "space-between", alignItems: "end", flexWrap: "wrap", gap: 8 }}>
        <div>
          <BackButton fallback="/schemes" />
          <Typography.Text type="secondary"> Savings Scheme / Customer Savings</Typography.Text>
          <Typography.Title level={4} style={{ margin: "4px 0 0" }}>{c.chit_no} · {c.customer_name} <ChitStatus row={c} /></Typography.Title>
        </div>
        <Space wrap>
          {active && can("scheme:collect") && <GoldButton icon={<DollarOutlined />} disabled={c.instalments_complete} onClick={() => setDialog({ kind: "pay" })}>Add Payment</GoldButton>}
          <Button icon={<PrinterOutlined />} onClick={() => window.open(`/schemes/${c.id}/passbook`, "_blank")}>Passbook</Button>
          {can("scheme_gift:issue") && c.status !== "cancelled" && <Button icon={<GiftOutlined />} onClick={() => setDialog({ kind: "gift" })}>Gift Issue</Button>}
          {active && can("scheme:update") && <Button icon={<EditOutlined />} onClick={() => setDialog({ kind: "details" })}>Edit</Button>}
          {active && can("scheme:update") && <Button onClick={() => setDialog({ kind: "credibility" })}>Credibility</Button>}
          {active && can("scheme:due_update") && <Button onClick={() => setDialog({ kind: "due" })}>Update Due No</Button>}
          {active && can("scheme:close") && c.receipts > 0 && <Button type={c.instalments_complete && c.maturity_reached ? "primary" : "default"} icon={<CheckCircleOutlined />} onClick={() => setDialog({ kind: "close" })}>Close Chit</Button>}
          {active && can("scheme:cancel") && c.receipts === 0 && <Button danger icon={<StopOutlined />} onClick={() => setDialog({ kind: "cancel" })}>Cancel Enrolment</Button>}
        </Space>
      </div>
      {c.status === "cancelled" && <Alert type="error" showIcon style={{ marginBottom: 12 }} message={`Enrolment cancelled: ${c.cancel_reason}`} />}
      <Row gutter={[12, 12]}>
        <Col xs={24} lg={16}>
          <Card size="small" title="Chit">
            <Descriptions size="small" column={{ xs: 1, md: 3 }} items={[
              { key: "s", label: "Scheme", children: `${c.scheme_name} (${weight ? "Weight" : "Money"})` },
              { key: "i", label: "Instalment", children: `₹${fmtMoney(c.instalment)} × ${c.months}` },
              { key: "a", label: "Adjustment", children: `${c.adjustment_type}${c.waive_purchase_wastage ? " · Purchase + Sale Wastage waived" : c.adjustment_type.startsWith("NO_") ? " · Sale Wastage waived" : ""}` },
              { key: "e", label: "Enrolled", children: fmtDate(c.enrol_date) },
              { key: "m", label: "Matures", children: fmtDate(c.maturity_date) },
              { key: "b", label: "Bonus", children: bonusText(c) },
              { key: "l", label: "Paying late", children: c.late_rule === "flexible" ? "Flexible" : `Within ${c.late_days} days of each due` },
              { key: "n", label: "Next due", children: c.next_due_no ? `${c.next_due_no} on ${fmtDate(c.next_due_date!)}` : "All paid" },
              { key: "c", label: "Credibility", children: <Tag color={CREDIBILITY[c.credibility].color}>{CREDIBILITY[c.credibility].label}</Tag> },
              { key: "mo", label: "Customer", children: `${c.customer_name} · ${c.customer_mobile}` },
              { key: "em", label: "Employee", children: c.employee_name || "—" },
              { key: "ct", label: "Collection / Enrolment", children: `${c.collection_type} / ${c.enrolment_type}` },
              ...(c.source_ref ? [{ key: "o", label: "Old Chit ID", children: c.source_ref }] : []),
              ...(c.due_offset ? [{ key: "do", label: "Dues settled before", children: c.due_offset }] : []),
              ...(c.remark ? [{ key: "r", label: "Remark", children: c.remark }] : []),
            ]} />
            {c.adjustments.length > 0 && <div style={{ marginTop: 8, fontSize: 12 }}>Purity table: {c.adjustments.map((a) =>
              `${a.purity_label || a.purity_value}: wastage ${Number(a.wastage_charge)}${a.wastage_charge_type === "%" ? " %" : " ₹/g"}, MC ${Number(a.mc_charge)}${a.mc_charge_type === "%" ? " %" : " ₹/g"}`).join(" · ")}</div>}
          </Card>
        </Col>
        <Col xs={24} lg={8}>
          <Card size="small" title="Balance">
            <div style={{ fontSize: 13 }}>Instalments paid: <b>{c.dues_paid} of {c.months}</b>{c.dues_overdue ? <Tag color="red" style={{ marginLeft: 8 }}>Overdue {c.dues_overdue}</Tag> : null}</div>
            <div style={{ fontSize: 22, fontWeight: 700, marginTop: 6 }}>₹{fmtMoney(c.principal)}</div>
            {weight && <div style={{ fontSize: 18, fontWeight: 600 }}>{c.grams} g <span style={{ fontSize: 11, color: "#64748b", fontWeight: 400 }}>(±{c.rounding_bound} g rounding over {c.receipts} receipt{c.receipts === 1 ? "" : "s"})</span></div>}
            <div style={{ fontSize: 12, color: "#64748b", marginTop: 6 }}>{c.instalments_complete ? "All instalments paid" : `${c.months - c.dues_paid} instalment(s) open`} · {c.maturity_reached ? "maturity reached" : `matures ${fmtDate(c.maturity_date)}`}</div>
          </Card>
        </Col>
      </Row>

      {c.disbursement && <DisbursementCard d={c.disbursement}
        onCancel={c.disbursement.can_cancel && can("scheme:close_cancel") ? () => setDialog({ kind: "close_cancel", disb: c.disbursement! }) : undefined}
        onRefund={c.disbursement.refundable !== null && Number(c.disbursement.refundable) > 0 && can("scheme:refund") ? () => setDialog({ kind: "refund", disb: c.disbursement! }) : undefined} />}
      {c.past_disbursements.length > 0 && <Typography.Text type="secondary" style={{ display: "block", marginTop: 6, fontSize: 12 }}>Cancelled closures: {c.past_disbursements.join(", ")}</Typography.Text>}

      <Card size="small" title="Payments" style={{ marginTop: 12 }}>
        <Table<SchemePayment> rowKey="id" size="small" pagination={false} dataSource={c.payments} scroll={{ x: 1100 }} locale={{ emptyText: <Empty description="No payments yet" /> }}
          rowClassName={(p) => (p.status === "cancelled" ? "row-cancelled" : "")}
          columns={[
            { key: "a", width: 50, render: (_, p) => <RowActions items={[
              ...(p.receipt_no ? [{ key: "print", icon: <PrinterOutlined />, label: "Print Receipt", onClick: () => window.open(`/schemes/receipts/${p.id}/print`, "_blank") }] : []),
              { key: "hist", icon: <HistoryOutlined />, label: "History", onClick: () => setDialog({ kind: "versions", payment: p }) },
              ...(active && p.status === "active" && can("scheme:payment_edit") ? [{ key: "edit", icon: <EditOutlined />, label: "Correct", onClick: () => setDialog({ kind: "correct", payment: p }) }] : []),
              ...(active && p.status === "active" && can("scheme:payment_cancel") ? [{ key: "void", icon: <CloseCircleOutlined />, label: "Void (entered by mistake)", danger: true, onClick: () => setDialog({ kind: "void", payment: p }) }] : []),
            ]} /> },
            { title: "Receipt", key: "r", render: (_, p) => <div>{p.receipt_no ?? <i>{p.source_ref || "imported"}</i>}{p.version > 1 && <Tag style={{ marginLeft: 4 }}>v{p.version}</Tag>}</div> },
            { title: "Date", key: "d", render: (_, p) => fmtDate(p.payment_date) },
            { title: "Entry", key: "k", render: (_, p) => <div>{ENTRY_KIND_LABEL[p.entry_kind]}{p.entry_kind === "late" && <div style={{ fontSize: 11, color: "#64748b" }}>entered {fmtDate(p.entered_on)}</div>}</div> },
            { title: "Due", key: "due", render: (_, p) => (p.due_from === null ? "—" : p.due_from === p.due_to ? p.due_from : `${p.due_from}–${p.due_to}`) },
            { title: "Amount", key: "amt", align: "right", render: (_, p) => fmtMoney(p.amount) },
            ...(weight ? [{ title: "Rate", key: "rate", align: "right" as const, render: (_: unknown, p: SchemePayment) => (p.rate ? fmtMoney(p.rate) : "—") },
              { title: "Grams", key: "g", align: "right" as const, render: (_: unknown, p: SchemePayment) => p.grams ?? "—" }] : []),
            { title: "Mode", key: "m", render: (_, p) => `${p.mode}${p.reference ? ` · ${p.reference}` : ""}` },
            { title: "Agent", key: "ag", render: (_, p) => p.agent_name || "—" },
            { title: "Status", key: "s", render: (_, p) => (p.status === "cancelled" ? <Tag color="red" title={p.cancel_reason}>Void</Tag> : <Tag color="green">Active</Tag>) },
            { title: "By", key: "by", render: (_, p) => <span style={{ fontSize: 12 }}>{p.created_by_name}</span> },
          ]} />
      </Card>

      <Row gutter={[12, 12]} style={{ marginTop: 12 }}>
        <Col xs={24} lg={12}>
          <Card size="small" title="Gifts">
            {c.gifts.length === 0 ? <Typography.Text type="secondary">No gift issued.</Typography.Text> : c.gifts.map((g) => (
              <div key={g.id} style={{ display: "flex", justifyContent: "space-between", padding: "4px 0", borderBottom: "1px solid #f1f5f9" }}>
                <span style={{ textDecoration: g.status === "cancelled" ? "line-through" : undefined }}>{g.quantity} × {g.item} · {fmtDate(g.issue_date)}{g.employee_name ? ` · ${g.employee_name}` : ""}{g.remarks ? ` · ${g.remarks}` : ""}</span>
                {g.status === "issued" && can("scheme_gift:cancel") ? <Button size="small" danger type="link" onClick={() => setDialog({ kind: "gift_cancel", giftId: g.id })}>Cancel</Button>
                  : g.status === "cancelled" ? <Tag title={g.cancel_reason}>Cancelled</Tag> : null}
              </div>))}
          </Card>
        </Col>
        <Col xs={24} lg={12}>
          <Card size="small" title="History">
            <Timeline items={c.events.slice().reverse().map((e) => ({
              children: <div><b>{KIND_TEXT[e.kind] ?? e.kind}</b> · {dayjs(e.created_at).format("DD-MM-YYYY HH:mm")} · {e.actor_name}
                {e.reason && <div style={{ fontSize: 12 }}>Reason: {e.reason}</div>}
                {e.kind === "credibility" && e.details && <div style={{ fontSize: 12 }}>{String(e.details.from)} → {String(e.details.to)}</div>}
                {e.kind === "due_updated" && e.details && <div style={{ fontSize: 12 }}>{String(e.details.from)} → {String(e.details.to)}</div>}
                {(e.kind === "closed" || e.kind === "closure_cancelled" || e.kind === "refunded") && e.details?.disb_no ? <div style={{ fontSize: 12 }}>{String(e.details.disb_no)}{e.kind === "refunded" ? ` · ₹${fmtMoney(String(e.details.amount))}` : ""}</div> : null}
                {(e.kind === "payment" || e.kind === "payment_voided" || e.kind === "payment_corrected") && e.details?.receipt_no ? <div style={{ fontSize: 12 }}>{String(e.details.receipt_no)}</div> : null}
              </div> }))} />
          </Card>
        </Col>
      </Row>

      {dialog?.kind === "pay" && <PaymentModal chit={c} payment={null} onClose={close} />}
      {dialog?.kind === "correct" && <PaymentModal chit={c} payment={dialog.payment} onClose={close} />}
      {dialog?.kind === "versions" && <VersionsModal payment={dialog.payment} onClose={close} />}
      {dialog?.kind === "gift" && <GiftModal chit={c} onClose={close} />}
      {dialog?.kind === "details" && <DetailsModal chit={c} onClose={close} />}
      {dialog?.kind === "credibility" && <CredibilityModal chit={c} onClose={close} />}
      {dialog?.kind === "due" && <DueModal chit={c} onClose={close} />}
      {dialog?.kind === "void" && <ReasonModal title={`Void receipt ${dialog.payment.receipt_no ?? dialog.payment.source_ref}`} ok="Void receipt" busy={reasonWrite.busy} onClose={close}
        onSubmit={(reason) => reasonWrite.run(`/payments/${dialog.payment.id}/void`, { reason }, "Receipt voided")} />}
      {dialog?.kind === "cancel" && <ReasonModal title={`Cancel the enrolment ${c.chit_no}`} ok="Cancel Enrolment" busy={reasonWrite.busy} onClose={close}
        onSubmit={(reason) => reasonWrite.run(`/chits/${c.id}/cancel`, { reason }, "Enrolment cancelled")} />}
      {dialog?.kind === "close" && <CloseModal chit={c} onClose={close} />}
      {dialog?.kind === "refund" && <RefundModal disb={dialog.disb} onClose={close} />}
      {dialog?.kind === "close_cancel" && <ReasonModal title={`Cancel the closure ${dialog.disb.disb_no}`} ok="Cancel Closure" busy={reasonWrite.busy} onClose={close}
        onSubmit={(reason) => reasonWrite.run(`/disbursements/${dialog.disb.id}/cancel`, { reason }, "Closure cancelled: the chit is active again")} />}
      {dialog?.kind === "gift_cancel" && <ReasonModal title="Cancel this gift issue" ok="Cancel gift" busy={reasonWrite.busy} onClose={close}
        onSubmit={(reason) => reasonWrite.run(`/gifts/${dialog.giftId}/cancel`, { reason }, "Gift issue cancelled")} />}
    </div>
  );
}

/** The supplier's GST bill, on Expenses, order tagging and Non-Tag Entry (GST Phase 2). It is optional everywhere. */
import { useEffect, useRef } from "react";
import { Alert, Card, Checkbox, Col, DatePicker, Input, InputNumber, Row, Segmented, Select, Space, Typography } from "antd";
import dayjs from "dayjs";
import { useRegisterState, useStateOptions } from "./api";
import { type SavedBill, useReverseCases } from "./creditApi";
import { type BillErrors, billTotal, type Claim, type GstBill, newBill, otherState, withTax } from "./creditRules";
import { DocLink, money } from "./gstKit";
import { ddmmyyyy } from "./gstRules";

const RATES = ["3", "5", "12", "18", "28", "0.25", "1.5"];

function Field({ label, error, span = 8, children }: { label: string; error?: string; span?: number; children: React.ReactNode }) {
  return <Col xs={24} sm={span}><div style={{ fontSize: 12, color: "#64748b", marginBottom: 4 }}>{label}</div>{children}{error && <div style={{ fontSize: 12, color: "#cf1322" }}>{error}</div>}</Col>;
}

export function GstBillFields({ value, onChange, errors, start = {}, reverseCharge = false, paidOn = false, entryDate, saved }: {
  value: GstBill | null; onChange: (b: GstBill | null) => void; errors: BillErrors; start?: Partial<GstBill>;
  /** Expenses only: the reverse charge cases that are switched on. */
  reverseCharge?: boolean;
  /** Non-Tag Entry only: that screen records no payment. */
  paidOn?: boolean;
  entryDate: string; saved?: SavedBill | null;
}) {
  const state = useRegisterState(entryDate || undefined).data;
  const cases = useReverseCases(reverseCharge && Boolean(state?.active)).data ?? [];
  const states = useStateOptions();
  const shop = state?.shop_state ?? "";
  // The State of the shop arrives after the first figures: the split follows it once.
  const typed = useRef(false);
  const latest = useRef({ value, onChange });
  latest.current = { value, onChange };
  useEffect(() => {
    const { value: v, onChange: change } = latest.current;
    if (v && shop && !typed.current && !saved && (Number(v.cgst) || Number(v.igst))) change(withTax(v, shop));
  }, [shop, saved]);
  if (!saved && !value && !state?.active) return null;                // before the register starts the screens stay as they were
  const locked = saved?.locked ?? "";
  const b = value;
  const set = (patch: Partial<GstBill>, again = false) => { if (!b) return; const n = { ...b, ...patch }; if (!again) typed.current = true; onChange(again ? withTax(n, shop) : n); };
  const num = (key: keyof GstBill, again = false, min = "0") => (
    <InputNumber stringMode disabled={Boolean(locked)} aria-label={String(key)} min={min} step="0.01" precision={2} style={{ width: "100%" }} status={errors[key] ? "error" : undefined}
      value={(b![key] as string) || null} onChange={(v) => set({ [key]: v == null ? "" : String(v) }, again)} />);
  const date = (key: "invoice_date" | "received_on" | "paid_on") => (
    <DatePicker disabled={Boolean(locked)} aria-label={key} format="DD-MM-YYYY" style={{ width: "100%" }} disabledDate={(d) => d.isAfter(dayjs(), "day")} value={b![key] ? dayjs(b![key]) : null}
      onChange={(d) => set({ [key]: d ? d.format("YYYY-MM-DD") : null })} />);
  const inter = b ? otherState(b, shop) : false;
  const rcm = cases.find((c) => c.key === b?.reverse_charge_case);
  return (
    <Card size="small" style={{ margin: "12px 0" }} title={<Checkbox checked={Boolean(b)} disabled={Boolean(locked)} onChange={(e) => onChange(e.target.checked ? withTax(newBill(start), shop) : null)}>There is a GST bill</Checkbox>}>
      {!b ? <Typography.Text type="secondary">Tick it when the supplier's bill shows GST. Its GST can then be claimed after it is found in the GSTR-2B.</Typography.Text> : <>
        {locked && <Alert type="info" showIcon style={{ marginBottom: 8 }} message={locked} />}
        {(cases.length > 0 || b.reverse_charge_case) && <Space style={{ marginBottom: 8 }} wrap>
          <Select aria-label="Who pays the GST" disabled={Boolean(locked)} style={{ width: 360 }} value={b.reverse_charge_case} onChange={(v) => set({ reverse_charge_case: v }, true)}
            options={[{ value: "", label: "The supplier charges the GST" }, ...cases.map((c) => ({ value: c.key, label: `Reverse charge: ${c.name}, ${Number(c.rate)}%` }))]} />
        </Space>}
        {b.reverse_charge_case && <Alert type="info" showIcon style={{ marginBottom: 8 }} message={`The shop pays this GST itself${rcm ? ` (${Number(rcm.rate)}% on the value)` : ""}, with the monthly return. The supplier gets only the value.`} />}
        <Row gutter={[12, 8]}>
          <Field label="Supplier *" error={errors.supplier_name}><Input disabled={Boolean(locked)} aria-label="Supplier" maxLength={200} value={b.supplier_name} onChange={(e) => set({ supplier_name: e.target.value })} /></Field>
          <Field label="Supplier's GSTIN" error={errors.supplier_gstin}><Input disabled={Boolean(locked)} aria-label="GSTIN" maxLength={20} value={b.supplier_gstin} onChange={(e) => set({ supplier_gstin: e.target.value.toUpperCase().trim() }, true)} /></Field>
          <Field label="Supplier's State" error={errors.state_code}><Select disabled={Boolean(locked) || Boolean(b.supplier_gstin)} aria-label="State" allowClear showSearch optionFilterProp="label" placeholder="Our State" style={{ width: "100%" }}
            value={(b.supplier_gstin ? b.supplier_gstin.slice(0, 2) : b.state_code) || undefined} onChange={(v) => set({ state_code: v ?? "" }, true)} options={states} /></Field>
          <Field label={`Invoice number${b.reverse_charge_case && !b.supplier_gstin ? "" : " *"}`} error={errors.invoice_no}><Input disabled={Boolean(locked)} aria-label="Invoice number" maxLength={60} value={b.invoice_no} onChange={(e) => set({ invoice_no: e.target.value })} /></Field>
          <Field label={`Invoice date${b.reverse_charge_case && !b.supplier_gstin ? "" : " *"}`} error={errors.invoice_date}>{date("invoice_date")}</Field>
          <Field label="HSN / SAC" error={errors.hsn_code}><Input disabled={Boolean(locked)} aria-label="HSN" maxLength={8} value={b.hsn_code} onChange={(e) => set({ hsn_code: e.target.value.trim() })} /></Field>
          <Field label="Value without GST *" error={errors.taxable}>{num("taxable", true)}</Field>
          {!b.reverse_charge_case && <>
            <Field label="GST rate" error={errors.rate}><Select disabled={Boolean(locked)} aria-label="GST rate" style={{ width: "100%" }} value={String(Number(b.rate) || "")} onChange={(v) => set({ rate: v }, true)}
              options={[...new Set([...RATES, String(Number(b.rate) || "18")])].sort((x, y) => Number(x) - Number(y)).map((r) => ({ value: r, label: `${r}%` }))} /></Field>
            {inter ? <Field label="IGST *" error={errors.igst ?? errors.cgst}>{num("igst")}</Field> : <>
              <Field label="CGST *" error={errors.cgst ?? errors.igst}>{num("cgst")}</Field><Field label="SGST *" error={errors.sgst}>{num("sgst")}</Field></>}
          </>}
          <Field label="Round off" error={errors.round_off}>{num("round_off", false, "-1")}</Field>
          {paidOn && <Field label="Paid to the supplier on" error={errors.paid_on}>{date("paid_on")}</Field>}
          {b.reverse_charge_case && <Field label="Service received on" error={errors.received_on}>{date("received_on")}</Field>}
          <Field label="Can the shop claim this GST?" span={24}>
            <Segmented disabled={Boolean(locked)} value={b.claim} onChange={(v) => set({ claim: v as Claim })} options={[{ value: "yes", label: "Yes" }, { value: "part", label: "Partly" }, { value: "no", label: "No" }]} />
            <span style={{ marginLeft: 8, fontSize: 12, color: "#64748b" }}>No for food, personal use and anything not for the business.</span></Field>
          {b.claim === "part" && (inter ? <Field label="IGST that can be claimed" error={errors.claim_cgst}>{num("claim_igst")}</Field>
            : <Field label="CGST and SGST that can be claimed, each" error={errors.claim_cgst}><InputNumber stringMode disabled={Boolean(locked)} aria-label="claim_each" min="0" precision={2} style={{ width: "100%" }} value={b.claim_cgst || null}
              onChange={(v) => { const x = v == null ? "" : String(v); set({ claim_cgst: x, claim_sgst: x }); }} /></Field>)}
          {b.claim !== "yes" && <Field label="Why *" span={16} error={errors.reason}><Input disabled={Boolean(locked)} aria-label="Why" maxLength={300} value={b.reason} onChange={(e) => set({ reason: e.target.value })} /></Field>}
        </Row>
        <div style={{ marginTop: 8 }}>{b.reverse_charge_case ? "Pay to the supplier" : "Bill total"}: <b>{money(billTotal(b))}</b></div>
      </>}
    </Card>
  );
}

/** A saved GST bill, read only. */
export function SavedBillText({ b }: { b: SavedBill }) {
  return (
    <>{b.supplier_name}{b.supplier_gstin && ` (${b.supplier_gstin})`}: {b.invoice_no} of {ddmmyyyy(b.invoice_date)}, {money(b.taxable)} + GST {money(String(Number(b.cgst) + Number(b.sgst) + Number(b.igst)))}
      {b.reverse_charge_case && " paid by the shop (reverse charge)"}{b.claim !== "yes" && <div>GST {b.claim === "no" ? "not claimed" : "claimed in part"}: {b.reason}</div>}
      {b.self_invoice_no && <div>Self-Invoice <DocLink id={b.self_invoice_id} no={b.self_invoice_no} /></div>}</>
  );
}

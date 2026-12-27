/** Record a GSTR-3B: every table as it was filed on the portal, beside the ERP's figures. */
import { useState } from "react";
import { Alert, App, Checkbox, DatePicker, Form, Input, InputNumber, Modal, Space, Spin, Table, Typography } from "antd";
import dayjs, { type Dayjs } from "dayjs";
import { errorMessage } from "@/core/api";
import { fmtMoney } from "@/features/sales/SalesListPage";
import { asCalculated, cashOf, creditAndDue, differing, type Filed3b, FILED_ROWS, type FiledRow, HEAD_NAME, HEADS, headsTotal, holdsUp, netOf, sameHeads, useProblems, WAY_LIST, WAYS, withValue } from "./gstr3bRules";
import { arnProblem, monthName } from "./returnRules";
import { type MonthRow, useGstr3b, useRecordFiling } from "./returnsApi";

const REASON = [{ required: true, whitespace: true, min: 5, message: "At least 5 characters" }];
/** The form's values as whole figures; null while one is missing. */
function filedOf(v: unknown): Filed3b | null {
  const x = v as Record<string, Record<string, string | number | null | undefined>> | undefined;
  if (!x?.use) return null;
  const fixed = (group: string, names: readonly string[]) => Object.fromEntries(names.map((n) => [n, x[group]?.[n] == null || x[group][n] === "" ? null : Number(x[group][n]).toFixed(2)]));
  const out = { ...Object.fromEntries(FILED_ROWS.map(([row]) => [row, fixed(row, withValue(row) ? ["taxable", ...HEADS] : HEADS)])), use: fixed("use", WAY_LIST) };
  return Object.values(out).some((g) => Object.values(g).includes(null)) ? null : out as unknown as Filed3b;
}

export function Filing3bForm({ month, onClose }: { month: MonthRow; onClose: () => void }) {
  const { message } = App.useApp();
  const record = useRecordFiling();
  const [form] = Form.useForm();
  const [day, setDay] = useState<Dayjs | null>(null);
  const [paid, setPaid] = useState<Dayjs | null>(null);
  const { data, error } = useGstr3b(month.period, day?.format("YYYY-MM-DD"), day && paid && !paid.isAfter(day, "day") ? paid.format("YYYY-MM-DD") : undefined);
  const missed = (data?.missed_sales.length ?? 0) > 0;
  const filed = filedOf(Form.useWatch("filed", form));
  const opening = data?.ledgers.find((x) => x.ledger === "credit");
  const own = data ? asCalculated(data.lines, data.use) : null;
  const differs = filed && data ? differing(filed, data.lines, data.use) : [];
  const money = filed && opening ? creditAndDue(opening.opening, filed) : null;
  // Without the opening credit of the portal nobody can say that too much was used.
  const wrong = filed && money && opening?.known ? useProblems(filed.use, money.available, money.due) : [];
  const open = (data?.points ?? []).filter(holdsUp);
  const needsReason = open.length > 0 || differs.length > 0;
  async function submit() {
    const v = await form.validateFields().catch(() => null);
    const f = v && filedOf(v.filed);
    if (!f || !data || !own) return;
    const { outward, ...tables } = f;
    try {
      await record.mutateAsync({ period: month.period, body: { form: "GSTR3B", arn: v.arn.trim(), filed_on: v.filed_on.format("YYYY-MM-DD"), ...(missed ? { tax_paid_on: v.tax_paid_on.format("YYYY-MM-DD") } : {}), portal: outward, version: month.version, reason: v.reason ?? "",
        tables: { ...tables, seen_net: netOf(own) } } });
      message.success(`GSTR-3B of ${monthName(month.period)} recorded`);
      onClose();
    } catch (e) { message.error(errorMessage(e), 10); }
  }
  const cell = (path: string[], negative = false) => <Form.Item name={["filed", ...path]} noStyle rules={[{ required: true, message: "" }]}><InputNumber size="small" aria-label={path.join(" ")} style={{ width: 120 }} precision={2} stringMode min={negative ? undefined : "0"} /></Form.Item>;
  return (
    <Modal open width={920} title={`Record GSTR-3B of ${monthName(month.period)}`} okText="Record" okButtonProps={{ disabled: !filed || wrong.length > 0 }} onOk={submit} onCancel={onClose} confirmLoading={record.isPending}>
      <Alert type="info" showIcon style={{ marginBottom: 12 }} message="Enter it only after the accountant has filed on the portal. A recorded return cannot be changed or removed." />
      {error ? <Alert type="error" showIcon message={errorMessage(error)} /> : !data || !own ? <Spin /> : <Form form={form} layout="vertical">
        <Space wrap align="start">
          <Form.Item name="arn" label="ARN" rules={[{ required: true, message: "Enter the ARN" }, { validator: (_r, v) => { const e = v && arnProblem(v); return e ? Promise.reject(new Error(e)) : Promise.resolve(); } }]}><Input maxLength={20} style={{ width: 220 }} /></Form.Item>
          <Form.Item name="filed_on" label="Filed on" rules={[{ required: true, message: "Choose the day" }]}><DatePicker format="DD-MM-YYYY" onChange={setDay} disabledDate={(d) => d.isAfter(dayjs(), "day") || d.format("YYYY-MM") <= month.period} /></Form.Item>
          {missed && <Form.Item name="tax_paid_on" label="Tax paid on" dependencies={["filed_on"]} extra="This return holds a missed sale: its interest ends on this day. It is the day the tax was taken from the cash or credit ledger, not the day of the challan." style={{ maxWidth: 360 }}
            rules={[{ required: true, message: "Choose the day" }, { validator: (_r, v?: Dayjs) => (v && day && v.isAfter(day, "day") ? Promise.reject(new Error("Not after the day of filing")) : Promise.resolve()) }]}>
            <DatePicker format="DD-MM-YYYY" onChange={setPaid} disabledDate={(d) => d.isAfter(day ?? dayjs(), "day") || d.format("YYYY-MM") < month.period} /></Form.Item>}
        </Space>
        <div style={{ marginBottom: 8 }}><Checkbox checked={Boolean(filed) && !differs.length} onChange={(e) => (e.target.checked ? form.setFieldsValue({ filed: own }) : form.resetFields(["filed"]))}>I compared every table: the filed return shows the ERP's figures</Checkbox></div>
        <Table<(typeof FILED_ROWS)[number]> size="small" rowKey={(r) => r[0]} pagination={false} dataSource={[...FILED_ROWS]} scroll={{ x: true }} columns={[
          { title: "As filed", render: (_v, [row, table]) => <span style={{ color: filed && !sameHeads(filed[row], own[row]) ? "#b45309" : undefined }}>{data.lines.find((x) => x.table === table)?.title ?? table}</span> },
          { title: "Taxable", render: (_v, [row]: readonly [FiledRow, string]) => (withValue(row) ? cell([row, "taxable"], row === "outward") : null) },
          ...HEADS.map((h) => ({ title: HEAD_NAME[h], render: (_v: unknown, [row]: readonly [FiledRow, string]) => cell([row, h], row === "outward" || row === "a5") })),
          { title: "ERP's GST", align: "right", render: (_v, [row]) => fmtMoney(headsTotal(own[row])) }]} />
        <Typography.Paragraph strong style={{ margin: "12px 0 4px" }}>Credit used (table 6.1)</Typography.Paragraph>
        <Space wrap>{WAY_LIST.map((w) => <div key={w}><div style={{ fontSize: 12, color: "#64748b" }}>{HEAD_NAME[WAYS[w][0]]} credit for {HEAD_NAME[WAYS[w][1]]}</div>{cell(["use", w])}</div>)}</Space>
        {filed && money && <p style={{ margin: "8px 0" }}>Tax paid in cash: <b>{fmtMoney(headsTotal(cashOf(filed.use, money.due, filed.reverse)))}</b>, reverse charge included.</p>}
        {wrong.length > 0 && <Alert type="error" showIcon style={{ margin: "8px 0" }} message="The credit cannot have been used like this" description={wrong.map((x) => <div key={x}>{x}</div>)} />}
        {needsReason && <Alert type="warning" showIcon style={{ margin: "8px 0" }} message={[differs.length > 0 && `Filed with other figures: ${differs.join(", ")}`, open.length > 0 && `${open.length} point(s) are still open`].filter(Boolean).join(". ")}
          description={<>{open.slice(0, 6).map((p) => <div key={p.key}>{p.title}: {p.text}</div>)}If it was filed all the same, enter the reason. The difference stays visible. Undecided 180-day cases, an unconfirmed interest method and an unconfirmed table still stop the recording.</>} />}
        <Form.Item name="reason" label={needsReason ? "Reason" : "Remarks (optional)"} rules={needsReason ? REASON : []} style={{ marginTop: 8 }}><Input maxLength={500} /></Form.Item>
      </Form>}
    </Modal>
  );
}

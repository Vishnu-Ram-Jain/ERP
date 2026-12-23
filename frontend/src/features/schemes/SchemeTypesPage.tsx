/** /schemes/types: the scheme templates (owner 2026-12-23). A type with chits keeps its money terms: only its name,
 *  remark and status change (stop it and create a new type for new terms). */
import { useState } from "react";
import { Alert, App, Button, Card, Checkbox, Col, Input, InputNumber, Modal, Row, Select, Space, Table, Tag, Typography } from "antd";
import { DeleteOutlined, EditOutlined, PlusOutlined } from "@ant-design/icons";
import { GoldButton } from "@/components/GoldButton";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { usePurities } from "@/features/products/api";
import { fmtMoney } from "@/features/sales/SalesListPage";
import { useSaveSchemeType, useSchemeTypes, type Adjustment, type SchemeType, type SchemeTypeBody } from "./api";
import { ADJUSTMENT_LABEL, ADJUSTMENTS_OF, BONUS_LABEL, groupCodeError, WAIVER_TYPES, type SchemeKind } from "./schemeRules";

const L = ({ children }: { children: React.ReactNode }) => <div style={{ fontSize: 12, color: "#64748b", marginBottom: 4 }}>{children}</div>;
const STATUS_COLOR = { draft: "default", active: "green", stopped: "red" } as const;

const blank = (): SchemeTypeBody => ({
  name: "", group_code: "", kind: "money", months: 11, min_due: "1000", max_due: "500000", bonus_type: "none", bonus_value: "0",
  late_rule: "flexible", late_days: null, adjustment_type: "INR", waive_purchase_wastage: false, refund_allowed: false,
  status: "draft", remark: "", adjustments: [],
});

function toBody(t: SchemeType): SchemeTypeBody {
  const { id: _i, chits: _c, active_chits: _a, capacity_left: _k, terms_locked: _t, created_at: _d, ...body } = t;
  return { ...body, adjustments: t.adjustments.map(({ purity_id, wastage_charge, wastage_charge_type, mc_charge, mc_charge_type }) =>
    ({ purity_id, wastage_charge, wastage_charge_type, mc_charge, mc_charge_type })) };
}

export function bonusText(t: { kind: SchemeKind; bonus_type: string; bonus_value: string }) {
  const v = Number(t.bonus_value);
  if (t.bonus_type === "none" || !v) return "No bonus";
  if (t.bonus_type === "flat") return t.kind === "weight" ? `${Number(v).toFixed(3)} g` : `₹${fmtMoney(t.bonus_value)}`;
  if (t.bonus_type === "percent") return `${v} %`;
  return `${v} instalment${v > 1 ? "s" : ""}`;
}

function TypeForm({ type, onClose }: { type: SchemeType | null; onClose: () => void }) {
  const { message } = App.useApp();
  const [b, setB] = useState<SchemeTypeBody>(() => (type ? toBody(type) : blank()));
  const save = useSaveSchemeType();
  const purities = (usePurities().data ?? []).filter((p) => p.is_active);
  const locked = Boolean(type?.terms_locked);
  const set = <K extends keyof SchemeTypeBody>(k: K, v: SchemeTypeBody[K]) => setB((x) => ({ ...x, [k]: v }));
  const setAdj = (n: number, patch: Partial<Adjustment>) => set("adjustments", b.adjustments.map((a, i) => (i === n ? { ...a, ...patch } : a)));
  const waiver = WAIVER_TYPES.includes(b.adjustment_type);
  const codeError = b.group_code ? groupCodeError(b.group_code) : null;

  async function submit() {
    if (!b.name.trim()) { message.error("Enter the scheme name."); return; }
    if (!b.group_code || codeError) { message.error(codeError ?? "Enter the Group Code."); return; }
    try {
      const t = await save.mutateAsync({ id: type?.id, body: { ...b, adjustments: waiver ? b.adjustments : [], waive_purchase_wastage: waiver && b.waive_purchase_wastage } });
      message.success(`Scheme type ${t.name} saved`);
      onClose();
    } catch (e) { message.error(errorMessage(e), 6); }
  }

  return (
    <Modal open width={860} title={type ? `Edit scheme type ${type.name}` : "New scheme type"} onCancel={onClose} onOk={submit}
      okText="Save" confirmLoading={save.isPending}>
      {locked && <Alert type="info" showIcon style={{ marginBottom: 12 }} message={`${type!.chits} chit(s) use this type: only the name, remark and status can change. Stop it and create a new type for new terms.`} />}
      <Row gutter={[12, 10]}>
        <Col xs={24} md={10}><L>Scheme name *</L><Input maxLength={80} value={b.name} onChange={(e) => set("name", e.target.value)} /></Col>
        <Col xs={12} md={5}><L>Group Code *</L><Input maxLength={8} disabled={locked} status={codeError ? "error" : undefined} value={b.group_code}
          onChange={(e) => set("group_code", e.target.value.toUpperCase().replace(/\s/g, ""))} />
          <div style={{ fontSize: 11, color: codeError ? "#dc2626" : "#64748b" }}>{codeError ?? (b.group_code ? `Chit IDs ${b.group_code}0001 … ${b.group_code}9999` : "e.g. WS5")}</div></Col>
        <Col xs={12} md={4}><L>Type</L><Select style={{ width: "100%" }} disabled={locked} value={b.kind}
          onChange={(v: SchemeKind) => setB((x) => ({ ...x, kind: v, adjustment_type: ADJUSTMENTS_OF[v][0] }))}
          options={[{ value: "money", label: "Money" }, { value: "weight", label: "Weight" }]} /></Col>
        <Col xs={12} md={5}><L>Status</L><Select style={{ width: "100%" }} value={b.status} onChange={(v) => set("status", v)}
          options={[{ value: "draft", label: "Draft" }, { value: "active", label: "Active (takes enrolments)" }, { value: "stopped", label: "Stopped" }]} /></Col>
        <Col xs={8} md={4}><L>Months *</L><InputNumber style={{ width: "100%" }} min={1} max={60} disabled={locked} value={b.months} onChange={(v) => set("months", v ?? 1)} /></Col>
        <Col xs={8} md={5}><L>Minimum instalment (₹)</L><Input disabled={locked} value={b.min_due} onChange={(e) => set("min_due", e.target.value)} /></Col>
        <Col xs={8} md={5}><L>Maximum instalment (₹)</L><Input disabled={locked} value={b.max_due} onChange={(e) => set("max_due", e.target.value)} /></Col>
        <Col xs={12} md={5}><L>Bonus</L><Select style={{ width: "100%" }} disabled={locked} value={b.bonus_type}
          onChange={(v) => setB((x) => ({ ...x, bonus_type: v, bonus_value: v === "none" ? "0" : x.bonus_value }))}
          options={Object.entries(BONUS_LABEL).map(([value, label]) => ({ value, label }))} /></Col>
        <Col xs={12} md={5}><L>{b.bonus_type === "flat" ? (b.kind === "weight" ? "Bonus (g)" : "Bonus (₹)") : b.bonus_type === "percent" ? "Bonus (%)" : b.bonus_type === "instalments" ? "Bonus (instalments)" : "Bonus value"}</L>
          <Input disabled={locked || b.bonus_type === "none"} value={b.bonus_value} onChange={(e) => set("bonus_value", e.target.value)} /></Col>
        <Col xs={12} md={6}><L>Paying late</L><Select style={{ width: "100%" }} disabled={locked} value={b.late_rule}
          onChange={(v) => setB((x) => ({ ...x, late_rule: v, late_days: v === "within_days" ? x.late_days ?? 5 : null }))}
          options={[{ value: "flexible", label: "Flexible (bonus kept)" }, { value: "within_days", label: "Within N days of each due" }]} /></Col>
        {b.late_rule === "within_days" && <Col xs={12} md={4}><L>Days allowed</L><InputNumber style={{ width: "100%" }} min={0} max={60} disabled={locked}
          value={b.late_days ?? 0} onChange={(v) => set("late_days", v ?? 0)} /></Col>}
        <Col xs={24} md={14}><L>Adjustment Type (how the chit is used on a bill)</L><Select style={{ width: "100%" }} disabled={locked} value={b.adjustment_type}
          onChange={(v) => set("adjustment_type", v)} options={ADJUSTMENTS_OF[b.kind].map((a) => ({ value: a, label: ADJUSTMENT_LABEL[a] }))} /></Col>
        <Col xs={24} md={10}><L>Options</L>
          <Space direction="vertical">
            {waiver && <Checkbox disabled={locked} checked={b.waive_purchase_wastage} onChange={(e) => set("waive_purchase_wastage", e.target.checked)}>Waive Purchase and Sale Wastage (otherwise Sale Wastage only)</Checkbox>}
            <Checkbox disabled={locked} checked={b.refund_allowed} onChange={(e) => set("refund_allowed", e.target.checked)}>Refunds allowed (exception, with permission)</Checkbox>
          </Space></Col>
        <Col xs={24}><L>Remark</L><Input.TextArea rows={2} maxLength={1000} value={b.remark} onChange={(e) => set("remark", e.target.value)} /></Col>
      </Row>
      {waiver && <Card size="small" style={{ marginTop: 12 }} title="Purity table: what a scheme customer still pays on the covered metal (0 = fully waived)"
        extra={!locked && <Button size="small" icon={<PlusOutlined />} onClick={() => set("adjustments", [...b.adjustments, { purity_id: 0, wastage_charge: "0", wastage_charge_type: "%", mc_charge: "0", mc_charge_type: "flat" }])}>Add purity</Button>}>
        {b.adjustments.length === 0 ? <Typography.Text type="secondary">No rows: wastage and making are fully waived on the covered metal of every purity.</Typography.Text> :
          b.adjustments.map((a, n) => (
            <Row key={n} gutter={8} style={{ marginBottom: 6 }} align="middle">
              <Col span={6}><Select style={{ width: "100%" }} disabled={locked} placeholder="Purity" value={a.purity_id || undefined}
                onChange={(v) => setAdj(n, { purity_id: v })} options={purities.map((p) => ({ value: p.id, label: `${p.label || p.value} (${p.product_type?.label ?? ""})` }))} /></Col>
              <Col span={4}><Input disabled={locked} addonBefore="Wastage" value={a.wastage_charge} onChange={(e) => setAdj(n, { wastage_charge: e.target.value })} /></Col>
              <Col span={4}><Select style={{ width: "100%" }} disabled={locked} value={a.wastage_charge_type} onChange={(v) => setAdj(n, { wastage_charge_type: v })}
                options={[{ value: "%", label: "% of covered metal" }, { value: "flat", label: "₹ per covered g" }]} /></Col>
              <Col span={4}><Input disabled={locked} addonBefore="MC" value={a.mc_charge} onChange={(e) => setAdj(n, { mc_charge: e.target.value })} /></Col>
              <Col span={4}><Select style={{ width: "100%" }} disabled={locked} value={a.mc_charge_type} onChange={(v) => setAdj(n, { mc_charge_type: v })}
                options={[{ value: "%", label: "% of covered metal" }, { value: "flat", label: "₹ per covered g" }]} /></Col>
              <Col span={2}>{!locked && <Button type="text" danger icon={<DeleteOutlined />} onClick={() => set("adjustments", b.adjustments.filter((_, i) => i !== n))} />}</Col>
            </Row>
          ))}
      </Card>}
    </Modal>
  );
}

export function SchemeTypesPage() {
  const { can } = useAuth();
  const { data, isFetching } = useSchemeTypes();
  const [editing, setEditing] = useState<SchemeType | null | "new">(null);
  const manage = can("scheme_type:manage");
  return (
    <div>
      <div style={{ marginBottom: 12, display: "flex", justifyContent: "space-between", alignItems: "end" }}>
        <div><Typography.Text type="secondary">Savings Scheme / Scheme Types</Typography.Text>
          <Typography.Title level={4} style={{ margin: "4px 0 0" }}>Scheme Types</Typography.Title></div>
        {manage && <GoldButton icon={<PlusOutlined />} onClick={() => setEditing("new")}>New Scheme Type</GoldButton>}
      </div>
      <Table<SchemeType> rowKey="id" size="small" loading={isFetching} dataSource={data ?? []} pagination={false} scroll={{ x: 1100 }}
        columns={[
          ...(manage ? [{ key: "a", width: 50, render: (_: unknown, t: SchemeType) => <Button size="small" type="text" icon={<EditOutlined />} aria-label="Edit" onClick={() => setEditing(t)} /> }] : []),
          { title: "Scheme", key: "name", render: (_, t) => <div><b>{t.name}</b><div style={{ fontSize: 12, color: "#64748b" }}>{t.remark}</div></div> },
          { title: "Group Code", dataIndex: "group_code" },
          { title: "Type", key: "kind", render: (_, t) => (t.kind === "weight" ? "Weight" : "Money") },
          { title: "Months", dataIndex: "months", align: "right" },
          { title: "Instalment (₹)", key: "due", align: "right", render: (_, t) => `${fmtMoney(t.min_due)} – ${fmtMoney(t.max_due)}` },
          { title: "Bonus", key: "bonus", render: (_, t) => bonusText(t) },
          { title: "Late", key: "late", render: (_, t) => (t.late_rule === "flexible" ? "Flexible" : `Within ${t.late_days} days`) },
          { title: "Adjustment", key: "adj", render: (_, t) => <div>{t.adjustment_type}{WAIVER_TYPES.includes(t.adjustment_type) && <div style={{ fontSize: 11 }}>{t.waive_purchase_wastage ? "Purchase + Sale Wastage waived" : "Sale Wastage waived"}{t.adjustments.length ? `, table of ${t.adjustments.length}` : ""}</div>}</div> },
          { title: "Chits", key: "chits", align: "right", render: (_, t) => `${t.active_chits} active / ${t.chits}` },
          { title: "Chit IDs left", dataIndex: "capacity_left", align: "right", render: (v: number) => <span style={{ color: v < 100 ? "#dc2626" : undefined }}>{v.toLocaleString("en-IN")}</span> },
          { title: "Status", key: "status", render: (_, t) => <Tag color={STATUS_COLOR[t.status]}>{t.status}</Tag> },
        ]} />
      {editing && <TypeForm type={editing === "new" ? null : editing} onClose={() => setEditing(null)} />}
    </div>
  );
}

import { type ReactNode, useEffect, useState } from "react";
import { Alert, App, Button, Card, Col, ColorPicker, Input, InputNumber, Radio, Row, Space, Switch, Tabs, Typography } from "antd";
import { SaveOutlined, UndoOutlined } from "@ant-design/icons";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { type CouponDesign, useCouponLogo, useDesign, useFormat, useSaveDesign, useSaveFormat } from "./api";
import { CouponCard, SAMPLE_COUPON } from "./CouponDocument";
import { type CodeFormat, checkFormat, combinations, exampleCode } from "./couponRules";

const Row_ = ({ label, error, hint, children }: { label: string; error?: string; hint?: string; children: ReactNode }) => (
  <div style={{ marginBottom: 14 }}>
    <div style={{ fontSize: 12, color: "#5B6B63", marginBottom: 4 }}>{label}</div>
    {children}
    {(error || hint) && <div><Typography.Text type={error ? "danger" : "secondary"} style={{ fontSize: 12 }}>{error || hint}</Typography.Text></div>}
  </div>
);

/** Settings -> Coupon Code Configuration: the code format (coupon_settings:manage) and the printed design (print_settings:manage). */
export function CouponSettingsPage() {
  const { can } = useAuth();
  return (
    <Card>
      <Typography.Title level={4} style={{ marginTop: 0 }}>Coupon Code Configuration</Typography.Title>
      <Tabs items={[
        ...(can("coupon_settings:manage") ? [{ key: "format", label: "Code format", children: <FormatTab /> }] : []),
        ...(can("print_settings:manage") ? [{ key: "design", label: "Printed design", children: <DesignTab /> }] : []),
      ]} />
    </Card>
  );
}

const shapeOf = ({ prefix, random_length, charset, separator, group_size }: CodeFormat): CodeFormat =>
  ({ prefix, random_length, charset, separator, group_size });

function FormatTab() {
  const { message } = App.useApp();
  const { data, error } = useFormat();
  const save = useSaveFormat();
  const [f, setF] = useState<CodeFormat | null>(null);
  useEffect(() => { if (data) setF(shapeOf(data)); }, [data]);
  if (error) return <Alert type="error" showIcon message={errorMessage(error)} />;
  if (!data || !f) return <Card loading />;
  const set = (p: Partial<CodeFormat>) => setF((x) => x && { ...x, ...p });
  const errors = checkFormat(f, data.issued);
  const dirty = JSON.stringify(f) !== JSON.stringify(shapeOf(data));

  return (
    <Row gutter={[24, 16]}>
      <Col xs={24} lg={10}>
        <Row_ label="Prefix" error={errors.prefix} hint="Up to 6 capital letters or digits. May be empty.">
          <Input value={f.prefix} maxLength={6} status={errors.prefix ? "error" : undefined} aria-label="Prefix" onChange={(e) => set({ prefix: e.target.value.toUpperCase() })} />
        </Row_>
        <Row_ label="Random characters">
          <Radio.Group value={f.charset} onChange={(e) => set({ charset: e.target.value, ...(e.target.value === "digits" && f.random_length < 10 ? { random_length: 10 } : {}) })}
            options={[{ value: "mixed", label: "Letters and digits (no 0, O, 1, I or L)" }, { value: "digits", label: "Digits only" }]} />
        </Row_>
        <Row_ label="How many random characters" error={errors.random_length} hint="8 to 16">
          <InputNumber min={8} max={16} precision={0} value={f.random_length} aria-label="How many random characters" onChange={(v) => set({ random_length: v ?? 0 })} />
        </Row_>
        <Row_ label="Dashes"><Space>
          <Switch checked={f.separator === "-"} aria-label="Dashes" onChange={(v) => set({ separator: v ? "-" : "" })} />
          {f.separator && <>every <InputNumber min={2} max={8} precision={0} value={f.group_size} aria-label="Characters in a group" onChange={(v) => set({ group_size: v ?? 4 })} /> characters</>}
        </Space></Row_>
        <Space>
          <Button type="primary" icon={<SaveOutlined />} disabled={!dirty || Object.keys(errors).length > 0} loading={save.isPending}
            onClick={() => save.mutate({ ...f, base_version: data.version }, { onSuccess: () => message.success("Saved. New lots use this format."), onError: (e) => message.error(errorMessage(e)) })}>Save</Button>
          <Button icon={<UndoOutlined />} disabled={!dirty} onClick={() => setF(shapeOf(data))}>Discard changes</Button>
        </Space>
      </Col>
      <Col xs={24} lg={14}>
        <Card size="small" title="Example">
          <div style={{ fontFamily: "Consolas, monospace", fontSize: 26, fontWeight: 700 }}>{exampleCode(f, data.letter)}</div>
          <Typography.Paragraph type="secondary" style={{ margin: "8px 0 0" }}>
            {combinations(f).toLocaleString("en-IN")} combinations; {data.issued.toLocaleString("en-IN")} codes issued so far.
            The characters are random, so one coupon does not reveal the next. A saved format is used for new lots only.
          </Typography.Paragraph>
        </Card>
      </Col>
    </Row>
  );
}

function DesignTab() {
  const { message } = App.useApp();
  const { data, error } = useDesign();
  const save = useSaveDesign();
  const logo = useCouponLogo(Boolean(data?.has_logo));
  const [d, setD] = useState<CouponDesign | null>(null);
  useEffect(() => { if (data) setD(data.design); }, [data]);
  if (error) return <Alert type="error" showIcon message={errorMessage(error)} />;
  if (!data || !d) return <Card loading />;
  const set = (p: Partial<CouponDesign>) => setD((x) => x && { ...x, ...p });
  const dirty = JSON.stringify(d) !== JSON.stringify(data.design);
  const toggle = (k: "show_logo" | "show_shop_name" | "show_lot_no" | "cut_lines", label: string) =>
    <div style={{ marginBottom: 8 }}><Switch size="small" checked={d[k]} aria-label={label} onChange={(v) => set({ [k]: v })} /> {label}</div>;

  return (
    <Row gutter={[24, 16]}>
      <Col xs={24} lg={10}>
        {(!data.shop_name || !data.has_logo) && <Alert type="info" showIcon style={{ marginBottom: 12 }}
          message={`Bill Print Configuration has no ${[!data.shop_name && "company name", !data.has_logo && "logo"].filter(Boolean).join(" and no ")}. Coupons take both from there.`} />}
        <Row_ label="Title" error={d.title.trim() ? undefined : "Enter a title."}><Input value={d.title} maxLength={40} aria-label="Title" onChange={(e) => set({ title: e.target.value })} /></Row_>
        <Row_ label="Conditions"><Input.TextArea rows={2} value={d.terms} maxLength={200} showCount aria-label="Conditions" onChange={(e) => set({ terms: e.target.value })} /></Row_>
        <Row_ label="Colour"><ColorPicker value={d.accent} disabledAlpha showText onChange={(c) => set({ accent: c.toHexString().slice(0, 7) })} /></Row_>
        {toggle("show_logo", "Logo")}{toggle("show_shop_name", "Shop name")}{toggle("show_lot_no", "Lot and coupon number")}{toggle("cut_lines", "Cut lines")}
        <Space style={{ marginTop: 8 }} wrap>
          <Button type="primary" icon={<SaveOutlined />} disabled={!dirty || !d.title.trim()} loading={save.isPending}
            onClick={() => save.mutate({ base_version: data.version, design: d }, { onSuccess: () => message.success("Saved. New prints use this design."), onError: (e) => message.error(errorMessage(e)) })}>Save</Button>
          <Button icon={<UndoOutlined />} disabled={!dirty} onClick={() => setD(data.design)}>Discard changes</Button>
          <Button onClick={() => setD(data.defaults)}>Restore defaults</Button>
        </Space>
      </Col>
      <Col xs={24} lg={14}>
        <Card size="small" title="Preview (sample values, actual size; 8 on an A4 sheet)" styles={{ body: { background: "#e5e7eb", overflowX: "auto" } }}>
          <CouponCard values={SAMPLE_COUPON} design={d} shopName={data.shop_name} logoUrl={logo.data} />
        </Card>
      </Col>
    </Row>
  );
}

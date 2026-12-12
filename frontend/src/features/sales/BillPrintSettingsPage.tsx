import { useEffect, useState } from "react";
import {
  Alert, App, Button, Card, Checkbox, Col, Input, Row, Segmented, Space, Switch, Table, Tag, Typography, Upload,
} from "antd";
import { ArrowDownOutlined, ArrowUpOutlined, DeleteOutlined, SaveOutlined, UndoOutlined, UploadOutlined } from "@ant-design/icons";
import { errorMessage } from "@/core/api";
import { useLogo, useLogoUrl, usePrintSettings, useSavePrintSettings, type PrintColumn, type PrintSettings } from "./api";
import { InvoiceDocument, SAMPLE_INVOICE } from "./InvoiceDocument";
import { isValidGstin, normaliseGstin } from "./saleRules";

const SECTION_LABEL: Record<string, string> = {
  customer_contact: "Customer mobile and address",
  payment_breakdown: "Payments, paid and balance due",
  payment_references: "Payment references (UPI / cheque no.)",
  delivery_info: "Delivery status",
  exchange_breakdown: "Old silver exchange table",
  terms: "Terms",
  footer: "Footer message",
  signature: "Signature block",
};
const L = ({ children }: { children: React.ReactNode }) => <div style={{ fontSize: 12, color: "#64748b", margin: "8px 0 4px" }}>{children}</div>;

/** /settings/bill-print: what the sale invoice shows and how (print_settings:manage). */
export function BillPrintSettingsPage() {
  const { message } = App.useApp();
  const { data, isLoading } = usePrintSettings();
  const save = useSavePrintSettings();
  const logo = useLogo();
  const logoUrl = useLogoUrl(Boolean(data?.has_logo), data?.version ?? 0);
  const [s, setS] = useState<PrintSettings | null>(null);
  useEffect(() => { if (data) setS(structuredClone(data.settings)); }, [data]);
  if (isLoading || !data || !s) return <Card loading />;

  const mandatory = new Set(data.catalogue.filter((c) => c.mandatory).map((c) => c.key));
  const labelOf = Object.fromEntries(data.catalogue.map((c) => [c.key, c.label]));
  const dirty = JSON.stringify(s) !== JSON.stringify(data.settings);
  const gstinBad = Boolean(s.general.gstin) && !isValidGstin(s.general.gstin);
  const setGeneral = <K extends keyof PrintSettings["general"]>(k: K, v: PrintSettings["general"][K]) =>
    setS((x) => (x ? { ...x, general: { ...x.general, [k]: v } } : x));
  const setColumn = (i: number, patch: Partial<PrintColumn>) =>
    setS((x) => (x ? { ...x, columns: x.columns.map((c, j) => (j === i ? { ...c, ...patch } : c)) } : x));
  const move = (i: number, d: -1 | 1) => setS((x) => {
    if (!x) return x;
    const cols = [...x.columns];
    const j = i + d;
    if (j < 0 || j >= cols.length) return x;
    [cols[i], cols[j]] = [cols[j], cols[i]];
    return { ...x, columns: cols };
  });

  async function submit() {
    if (gstinBad) { message.error("Enter a valid 15-character GSTIN or leave it blank."); return; }
    if (s!.columns.some((c) => !c.heading.trim())) { message.error("Every column needs a heading."); return; }
    try {
      await save.mutateAsync({ base_version: data!.version, settings: s! });
      message.success("Print settings saved. New bills copy the seller details; every reprint uses this layout.");
    } catch (e) { message.error(errorMessage(e)); }
  }

  return (
    <div>
      <div style={{ marginBottom: 12 }}>
        <Typography.Text type="secondary">Settings / Bill Print Configuration</Typography.Text>
        <Typography.Title level={4} style={{ margin: "4px 0 0" }}>Bill Print Configuration — Sale Invoice</Typography.Title>
      </div>
      <Row gutter={12}>
        <Col xs={24} xl={11}>
          <Card size="small" title="Seller and page" style={{ marginBottom: 12 }}>
            <Alert type="info" showIcon style={{ marginBottom: 8 }} message="Seller name, address and GSTIN are copied onto each new bill when it is saved; changing them here does not change bills already saved." />
            <L>Company name</L><Input value={s.general.company_name} maxLength={120} onChange={(e) => setGeneral("company_name", e.target.value)} />
            <L>Address</L><Input.TextArea rows={2} value={s.general.address} maxLength={400} onChange={(e) => setGeneral("address", e.target.value)} />
            <L>GSTIN</L><Input value={s.general.gstin} maxLength={15} status={gstinBad ? "error" : undefined} onChange={(e) => setGeneral("gstin", normaliseGstin(e.target.value))} />
            <Row gutter={12}>
              <Col span={12}><L>Invoice title</L><Input value={s.general.invoice_title} maxLength={60} onChange={(e) => setGeneral("invoice_title", e.target.value)} /></Col>
              <Col span={12}><L>Paper size</L><Segmented value={s.general.paper_size} options={[{ value: "A4", label: "A4 portrait" }, { value: "A5", label: "A5 portrait" }]} onChange={(v) => setGeneral("paper_size", v as "A4" | "A5")} /></Col>
            </Row>
            <L>Header text (under the address)</L><Input.TextArea rows={2} value={s.general.header_text} maxLength={400} onChange={(e) => setGeneral("header_text", e.target.value)} />
            <L>Terms</L><Input.TextArea rows={3} value={s.general.terms} maxLength={2000} onChange={(e) => setGeneral("terms", e.target.value)} />
            <L>Footer message</L><Input value={s.general.footer_message} maxLength={200} onChange={(e) => setGeneral("footer_message", e.target.value)} />
            <L>Signature label</L><Input value={s.general.signature_label} maxLength={60} onChange={(e) => setGeneral("signature_label", e.target.value)} />
            <L>Logo</L>
            <Space wrap>
              <Switch checked={s.general.show_logo} onChange={(v) => setGeneral("show_logo", v)} /> Show logo
              <Upload accept="image/png,image/jpeg,image/webp" showUploadList={false}
                beforeUpload={(f) => { logo.upload.mutate(f, { onError: (e) => message.error(errorMessage(e)), onSuccess: () => message.success("Logo uploaded") }); return false; }}>
                <Button icon={<UploadOutlined />} loading={logo.upload.isPending}>{data.has_logo ? "Replace" : "Upload"}</Button>
              </Upload>
              {data.has_logo && <Button danger icon={<DeleteOutlined />} loading={logo.remove.isPending} onClick={() => logo.remove.mutate(undefined, { onError: (e) => message.error(errorMessage(e)) })}>Remove</Button>}
              {logoUrl.data && <img src={logoUrl.data} alt="" style={{ maxHeight: 40 }} />}
            </Space>
          </Card>

          <Card size="small" title="Columns (order, heading, shown)" style={{ marginBottom: 12 }}>
            <Typography.Paragraph type="secondary" style={{ fontSize: 12 }}>
              Columns marked <Tag>Required</Tag> are needed on a tax invoice and cannot be hidden. Cost and markup are never printable.
            </Typography.Paragraph>
            <Table<PrintColumn> size="small" rowKey="key" pagination={false} dataSource={s.columns}
              columns={[
                { title: "", width: 70, render: (_v, _c, i) => <Space size={2}><Button size="small" type="text" icon={<ArrowUpOutlined />} disabled={i === 0} onClick={() => move(i, -1)} /><Button size="small" type="text" icon={<ArrowDownOutlined />} disabled={i === s.columns.length - 1} onClick={() => move(i, 1)} /></Space> },
                { title: "Field", render: (_v, c) => <span>{labelOf[c.key] ?? c.key} {mandatory.has(c.key) && <Tag>Required</Tag>}</span> },
                { title: "Heading", render: (_v, c, i) => <Input size="small" maxLength={30} value={c.heading} onChange={(e) => setColumn(i, { heading: e.target.value })} /> },
                { title: "Show", width: 60, render: (_v, c, i) => <Checkbox checked={c.visible} disabled={mandatory.has(c.key)} onChange={(e) => setColumn(i, { visible: e.target.checked })} /> },
              ]} />
          </Card>

          <Card size="small" title="Sections" style={{ marginBottom: 12 }}>
            {Object.keys(SECTION_LABEL).map((k) => (
              <div key={k}><Checkbox checked={Boolean(s.sections[k])} onChange={(e) => setS((x) => (x ? { ...x, sections: { ...x.sections, [k]: e.target.checked } } : x))}>{SECTION_LABEL[k]}</Checkbox></div>
            ))}
          </Card>

          <Space>
            <Button type="primary" icon={<SaveOutlined />} disabled={!dirty} loading={save.isPending} onClick={submit}>Save Settings</Button>
            <Button icon={<UndoOutlined />} disabled={!dirty} onClick={() => setS(structuredClone(data.settings))}>Discard changes</Button>
            <Button onClick={() => setS(structuredClone(data.defaults))}>Restore defaults</Button>
            <Typography.Text type="secondary">Version {data.version}</Typography.Text>
          </Space>
        </Col>
        <Col xs={24} xl={13}>
          <Card size="small" title={`Preview (${s.general.paper_size} portrait, sample data)`} styles={{ body: { background: "#e5e7eb", overflowX: "auto" } }}>
            <InvoiceDocument invoice={SAMPLE_INVOICE} settings={s} logoUrl={logoUrl.data} preview />
          </Card>
        </Col>
      </Row>
    </div>
  );
}

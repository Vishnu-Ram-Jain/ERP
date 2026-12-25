import { useEffect, useState } from "react";
import {
  Alert, App, Button, Card, Checkbox, Col, Input, InputNumber, Row, Segmented, Slider, Space, Switch, Tag, Typography, Upload,
} from "antd";
import { DeleteOutlined, SaveOutlined, UndoOutlined, UploadOutlined } from "@ant-design/icons";
import { PrintColumnsTable } from "@/components/PrintColumnsTable";
import { errorMessage } from "@/core/api";
import {
  useArtwork, useArtworkUrl, useLogo, useLogoUrl, usePrintSettings, useSavePrintSettings, type ArtworkKind, type PrintSettings,
} from "./api";
import { clampMm, PHYSICAL_LIMITS, type CopyKind, sheetMode } from "./invoiceFormat";
import { InvoiceSheet } from "./InvoiceSheet";
import { SAMPLE_INVOICE } from "./invoiceSample";
import { isValidGstin, normaliseGstin } from "./saleRules";

const SECTION_LABEL: Record<string, string> = {
  customer_contact: "Customer mobile and address",
  payment_breakdown: "Payments, paid and balance due",
  payment_references: "Payment references (UPI / cheque no.)",
  delivery_info: "Delivery status",
  exchange_breakdown: "Old silver exchange table",
  terms: "Terms and Conditions (a last page of the digital copy and of plain-paper prints)",
  footer: "Footer message",
  signature: "Signature block",
  silver_rate: "Show Silver Rate on Invoices",
  scheme_silver_rate: "Show Silver Rate on Savings Scheme Prints (weight schemes: receipt, passbook, disbursement)",
};
const L = ({ children }: { children: React.ReactNode }) => <div style={{ fontSize: 12, color: "#64748b", margin: "8px 0 4px" }}>{children}</div>;
const EMAIL = /^$|^[^@\s]+@[^@\s]+\.[^@\s]+$/;

/** /settings/bill-print: what the sale invoice shows and how (print_settings:manage). A4 only (owner 2026-12-24). */
export function BillPrintSettingsPage() {
  const { message } = App.useApp();
  const { data, isLoading } = usePrintSettings();
  const save = useSavePrintSettings();
  const logo = useLogo();
  const version = data?.version ?? 0;
  const logoUrl = useLogoUrl(Boolean(data?.has_logo), version);
  const headingUrl = useArtworkUrl("heading", Boolean(data?.artwork.heading), version);
  const watermarkUrl = useArtworkUrl("watermark", Boolean(data?.artwork.watermark), version);
  const [s, setS] = useState<PrintSettings | null>(null);
  const [view, setView] = useState<CopyKind>("physical");
  useEffect(() => { if (data) setS(structuredClone(data.settings)); }, [data]);
  if (isLoading || !data || !s) return <Card loading />;

  const mandatory = new Set(data.catalogue.filter((c) => c.mandatory).map((c) => c.key));
  const labelOf = Object.fromEntries(data.catalogue.map((c) => [c.key, c.heading]));
  const dirty = JSON.stringify(s) !== JSON.stringify(data.settings);
  const gstinBad = Boolean(s.general.gstin) && !isValidGstin(s.general.gstin);
  const emailBad = !EMAIL.test(s.contact.email.trim());
  const set = <G extends "general" | "physical" | "digital" | "contact", K extends keyof PrintSettings[G]>(group: G, k: K, v: PrintSettings[G][K]) =>
    setS((x) => (x ? { ...x, [group]: { ...x[group], [k]: v } } : x));
  const mm = (k: keyof typeof PHYSICAL_LIMITS) => {
    const [lo, hi, def] = PHYSICAL_LIMITS[k];
    return <InputNumber min={lo} max={hi} step={1} precision={0} addonAfter="mm" value={s.physical[k]} style={{ width: "100%" }}
      onChange={(v) => set("physical", k, clampMm(v, lo, hi, def))} />;
  };

  async function submit() {
    if (gstinBad) { message.error("Enter a valid 15-character GSTIN or leave it blank."); return; }
    if (emailBad) { message.error("Enter a valid email address or leave it blank."); return; }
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
          <Card size="small" title="Seller" style={{ marginBottom: 12 }}>
            <Alert type="info" showIcon style={{ marginBottom: 8 }} message="Seller name, address and GSTIN are copied onto each new bill when it is saved; changing them here does not change bills already saved." />
            <L>Company name</L><Input value={s.general.company_name} maxLength={120} onChange={(e) => set("general", "company_name", e.target.value)} />
            <L>Address</L><Input.TextArea rows={2} value={s.general.address} maxLength={400} onChange={(e) => set("general", "address", e.target.value)} />
            <L>GSTIN{data.gstin_from_registration ? " (from Settings → GST)" : ""}</L><Input value={s.general.gstin} maxLength={15} disabled={data.gstin_from_registration} status={gstinBad ? "error" : undefined} onChange={(e) => set("general", "gstin", normaliseGstin(e.target.value))} />
            <L>Invoice title</L><Input value={s.general.invoice_title} maxLength={60} onChange={(e) => set("general", "invoice_title", e.target.value)} />
            <L>Signature label (under "For {s.general.company_name || "the shop"}")</L><Input value={s.general.signature_label} maxLength={60} onChange={(e) => set("general", "signature_label", e.target.value)} />
            <L>Footer message</L><Input value={s.general.footer_message} maxLength={200} onChange={(e) => set("general", "footer_message", e.target.value)} />
          </Card>

          <Card size="small" title="A. Physical print" style={{ marginBottom: 12 }}>
            <Space wrap style={{ marginBottom: 4 }}><Tag color="blue">A4 portrait</Tag><Typography.Text type="secondary" style={{ fontSize: 12 }}>Every document prints on A4.</Typography.Text></Space>
            <div><Space><Switch checked={s.physical.letterhead} onChange={(v) => set("physical", "letterhead", v)} /> Print on pre-printed letterhead</Space></div>
            <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: "4px 0 0" }}>
              {s.physical.letterhead
                ? "The top and bottom are kept free on every page for the sheet's printed heading and contact footer. The logo, heading, watermark, footer and Terms (on the sheet's back) are not printed again."
                : "Plain paper: the shop name, address, logo and header text below are printed at the top."}
            </Typography.Paragraph>
            <Row gutter={12}>
              <Col span={6}><L>Top kept free</L>{mm("top_mm")}</Col>
              <Col span={6}><L>Bottom kept free</L>{mm("bottom_mm")}</Col>
              <Col span={6}><L>Left margin</L>{mm("left_mm")}</Col>
              <Col span={6}><L>Right margin</L>{mm("right_mm")}</Col>
            </Row>
            {!s.physical.letterhead && <>
              <L>Header text (plain paper, under the address)</L><Input.TextArea rows={2} value={s.general.header_text} maxLength={400} onChange={(e) => set("general", "header_text", e.target.value)} />
              <L>Logo (plain paper)</L>
              <Space wrap>
                <Switch checked={s.general.show_logo} onChange={(v) => set("general", "show_logo", v)} /> Show logo
                <ImageUpload present={data.has_logo} url={logoUrl.data} upload={logo.upload} remove={logo.remove} label="Logo" />
              </Space>
            </>}
          </Card>

          <Card size="small" title="B. Digital PDF branding (Digital Copy and WhatsApp)" style={{ marginBottom: 12 }}>
            <L>Heading artwork (optional: the letterhead's heading as an image; replaces the lines below)</L>
            <ArtworkUpload kind="heading" present={data.artwork.heading} url={headingUrl.data} />
            <Row gutter={12}>
              <Col span={12}><L>Heading</L><Input value={s.digital.heading_line1} maxLength={60} onChange={(e) => set("digital", "heading_line1", e.target.value)} /></Col>
              <Col span={12}><L>Second line</L><Input value={s.digital.heading_line2} maxLength={60} onChange={(e) => set("digital", "heading_line2", e.target.value)} /></Col>
            </Row>
            <L>Tagline</L><Input value={s.digital.tagline} maxLength={80} onChange={(e) => set("digital", "tagline", e.target.value)} />
            <L>Watermark</L>
            <Space wrap><Switch checked={s.digital.show_watermark} onChange={(v) => set("digital", "show_watermark", v)} /> Show watermark on every page</Space>
            <div style={{ marginTop: 6 }}><ArtworkUpload kind="watermark" present={data.artwork.watermark} url={watermarkUrl.data} /></div>
            {!data.artwork.watermark && <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: "4px 0 0" }}>
              {data.has_logo ? "No watermark image: the shop logo is used. Upload a large, high-resolution image (at least 1,500 pixels) for a sharp watermark." : "Upload a watermark image or a shop logo to show a watermark."}</Typography.Paragraph>}
            <L>Watermark strength: {s.digital.watermark_opacity}%</L>
            <Slider min={3} max={40} value={s.digital.watermark_opacity} onChange={(v) => set("digital", "watermark_opacity", v)} />
            <Space><Switch checked={s.digital.show_contact_footer} onChange={(v) => set("digital", "show_contact_footer", v)} /> Contact details at the foot of every page</Space>
          </Card>

          <Card size="small" title="C. Contact details (digital copy footer)" style={{ marginBottom: 12 }}>
            <Row gutter={12}>
              <Col span={12}><L>Phone 1</L><Input value={s.contact.phone1} maxLength={20} onChange={(e) => set("contact", "phone1", e.target.value)} /></Col>
              <Col span={12}><L>Phone 2</L><Input value={s.contact.phone2} maxLength={20} onChange={(e) => set("contact", "phone2", e.target.value)} /></Col>
            </Row>
            <L>Email</L><Input value={s.contact.email} maxLength={120} status={emailBad ? "error" : undefined} onChange={(e) => set("contact", "email", e.target.value)} />
            <L>Full address</L><Input value={s.contact.address} maxLength={200} onChange={(e) => set("contact", "address", e.target.value)} />
          </Card>

          <Card size="small" title="D. Terms and Conditions" style={{ marginBottom: 12 }}>
            <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: 0 }}>
              Printed on their own page after the digital copy, and on plain-paper prints; not on the pre-printed letterhead (they are on its back).
              A line such as "1. Product Authenticity" prints as a bold heading, and a line starting with "•" as a bullet. Shown when the Terms section is ticked below.
            </Typography.Paragraph>
            {!s.general.terms.trim() && data.standard_terms && (
              <Alert type="warning" showIcon style={{ margin: "8px 0" }} message="The Terms are empty."
                action={<Button size="small" onClick={() => set("general", "terms", data.standard_terms)}>Use the letterhead's Terms</Button>}
                description="Fills in the wording printed on the back of the shop's letterhead. Nothing is saved until you press Save Settings." />
            )}
            <Input.TextArea rows={10} value={s.general.terms} maxLength={2000} showCount onChange={(e) => set("general", "terms", e.target.value)} style={{ marginTop: 6 }} />
          </Card>

          <Card size="small" title="Columns (order, heading, shown)" style={{ marginBottom: 12 }}>
            <Typography.Paragraph type="secondary" style={{ fontSize: 12 }}>
              Columns marked <Tag>Required</Tag> are needed on a tax invoice and cannot be hidden. Cost and markup are never printable.
            </Typography.Paragraph>
            <PrintColumnsTable columns={s.columns} mandatory={mandatory} labels={labelOf}
              onChange={(columns) => setS((x) => (x ? { ...x, columns } : x))} />
          </Card>

          <Card size="small" title="Sections" style={{ marginBottom: 12 }}>
            {Object.keys(SECTION_LABEL).map((k) => (
              <div key={k}><Checkbox checked={Boolean(s.sections[k])} onChange={(e) => setS((x) => (x ? { ...x, sections: { ...x.sections, [k]: e.target.checked } } : x))}>{SECTION_LABEL[k]}</Checkbox></div>
            ))}
          </Card>

          <Space wrap>
            <Button type="primary" icon={<SaveOutlined />} disabled={!dirty} loading={save.isPending} onClick={submit}>Save Settings</Button>
            <Button icon={<UndoOutlined />} disabled={!dirty} onClick={() => setS(structuredClone(data.settings))}>Discard changes</Button>
            <Button onClick={() => setS(structuredClone(data.defaults))}>Restore defaults</Button>
            <Typography.Text type="secondary">Version {data.version}</Typography.Text>
          </Space>
        </Col>
        <Col xs={24} xl={13}>
          <Card size="small" title="Preview (A4 portrait, sample data)"
            extra={<Segmented size="small" value={view} onChange={(v) => setView(v as CopyKind)}
              options={[{ value: "physical", label: "Physical print" }, { value: "digital", label: "Digital PDF" }]} />}
            styles={{ body: { background: "#e5e7eb", overflowX: "auto" } }}>
            <InvoiceSheet invoice={SAMPLE_INVOICE} settings={s} mode={sheetMode(view, s)} preview
              images={{ logo: logoUrl.data, heading: headingUrl.data, watermark: watermarkUrl.data }} />
            {view === "physical" && s.physical.letterhead && <Typography.Paragraph type="secondary" style={{ fontSize: 12, marginTop: 8 }}>
              The shaded bands show the pre-printed areas; they are not printed. Fine-tune the space after a test print on a real sheet.</Typography.Paragraph>}
          </Card>
        </Col>
      </Row>
    </div>
  );
}

type Upl = ReturnType<typeof useLogo>;

function ImageUpload({ present, url, upload, remove, label }: { present: boolean; url?: string; upload: Upl["upload"]; remove: Upl["remove"]; label: string }) {
  const { message } = App.useApp();
  return (
    <Space wrap>
      <Upload accept="image/png,image/jpeg,image/webp" showUploadList={false}
        beforeUpload={(f) => { upload.mutate(f, { onError: (e) => message.error(errorMessage(e)), onSuccess: () => message.success(`${label} uploaded`) }); return false; }}>
        <Button icon={<UploadOutlined />} loading={upload.isPending}>{present ? "Replace" : "Upload"}</Button>
      </Upload>
      {present && <Button danger icon={<DeleteOutlined />} loading={remove.isPending} onClick={() => remove.mutate(undefined, { onError: (e) => message.error(errorMessage(e)) })}>Remove</Button>}
      {url && <img src={url} alt="" style={{ maxHeight: 40, maxWidth: 160, objectFit: "contain" }} />}
    </Space>
  );
}

function ArtworkUpload({ kind, present, url }: { kind: ArtworkKind; present: boolean; url?: string }) {
  const art = useArtwork(kind);
  return <ImageUpload present={present} url={url} upload={art.upload} remove={art.remove} label={kind === "heading" ? "Heading artwork" : "Watermark"} />;
}

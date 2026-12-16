import { useEffect, useState } from "react";
import { Alert, App, Button, Card, Checkbox, Col, Input, Row, Segmented, Space, Switch, Typography, Upload } from "antd";
import { DeleteOutlined, SaveOutlined, UndoOutlined, UploadOutlined } from "@ant-design/icons";
import { PrintColumnsTable } from "@/components/PrintColumnsTable";
import { errorMessage } from "@/core/api";
import { useLogo, useLogoUrl } from "@/features/sales/api";
import { isValidGstin, normaliseGstin } from "@/features/sales/saleRules";
import { PURCHASE_RETURN_DOC, useReturnPrintSettings, useSaveReturnPrintSettings, type ReturnDetail, type ReturnPrintSettings } from "./api";
import { ReturnNoteDocument } from "./ReturnNoteDocument";

const SECTION_LABEL: Record<string, string> = {
  company_details: "Company name, address, contact and GSTIN",
  dealer_contact: "Dealer contact number",
  dealer_address: "Dealer address",
  dealer_gstin: "Dealer GSTIN",
  purchase_application: "How the debit was adjusted (purchases / owed by the dealer)",
  balance: "Dealer balance before and after",
  reason: "Reason for the return",
  remarks: "Remarks",
  signature: "Signature block (shop and dealer)",
  footer: "Footer message",
};
const L = ({ children }: { children: React.ReactNode }) => <div style={{ fontSize: 12, color: "#64748b", margin: "8px 0 4px" }}>{children}</div>;

const SAMPLE: ReturnDetail = {
  id: 0, return_no: "PR2627ABC0001", batch_id: 0, return_date: "2026-12-16", status: "active", version: 1,
  reason: "Damaged pieces", document: { dealer_name: "Sample Dealer", short_code: "ABC", contact_number: "+91 9000000000", address: "Main Road, Hyderabad, Telangana", gstin: "" },
  dealer_id: 0, dealer_name: "Sample Dealer", short_code: "ABC", contact_number: "+91 9000000000", method: "metal_value", metal_basis: "pure",
  method_label: "Pure Weight + Value",
  items: [
    { line_no: 1, kind: "tagged", product_id: 1, purchase_id: 1, purchase_item_id: 1, qty: 1, weighted: true, gross_wt: "6.000", net_wt: "6.000", pure_wt: "5.550", mc_amount: "30.00", purchase_value: "585.00", cost_discrepancy: null, default_amount: "30.00", settle_value: "30.00", debit_value: "30.00", debit_metal: "5.550", snapshot: { tag_number: "TTS0001", receipt_no: "2627ABC0001", line_no: 1, category: "Anklets", subcategory: "Payal", purity: "92.5" } },
    { line_no: 2, kind: "untagged", product_id: null, purchase_id: 1, purchase_item_id: 1, qty: 1, weighted: true, gross_wt: "4.000", net_wt: "4.000", pure_wt: "3.700", mc_amount: "20.00", purchase_value: "390.00", cost_discrepancy: null, default_amount: "20.00", settle_value: "20.00", debit_value: "20.00", debit_metal: "3.700", snapshot: { receipt_no: "2627ABC0001", line_no: 1, category: "Anklets", subcategory: "Payal", purity: "92.5" } },
  ],
  total_pcs: 2, gross_wt: "10.000", net_wt: "10.000", pure_wt: "9.250", purchase_value: "975.00", mc_total: "50.00", default_amount: "50.00",
  settle_amount: "50.00", amount_reason: "", settle_metal: "9.250", ledger_value: "-50.00", ledger_metal: "-9.250",
  applications: [{ target: "purchase", purchase_id: 1, ref: "2627ABC0001", value: "50.00", metal: "9.250" }],
  applied_value: "50.00", applied_metal: "9.250", due_value: "0.00", due_metal: "0.000",
  balance_before_value: "50.00", balance_before_metal: "9.250", balance_after_value: "0.00", balance_after_metal: "0.000",
  remark: "Sent with the courier", warnings: [], dealer_settled_value: "0.00", dealer_settled_metal: "0.000", settled_by: [],
  cancel_reason: "", cancelled_at: null, created_by_name: "", created_at: "2026-12-16T10:00:00Z", batch_return_ids: [0], history: [],
};

/** /settings/return-print: what the Purchase Return Note shows and how (print_settings:manage). */
export function ReturnPrintSettingsPage() {
  const { message } = App.useApp();
  const { data, isLoading } = useReturnPrintSettings();
  const save = useSaveReturnPrintSettings();
  const logo = useLogo(PURCHASE_RETURN_DOC);
  const logoUrl = useLogoUrl(Boolean(data?.has_logo), data?.version ?? 0, PURCHASE_RETURN_DOC);
  const [s, setS] = useState<ReturnPrintSettings | null>(null);
  useEffect(() => { if (data) setS(structuredClone(data.settings)); }, [data]);
  if (isLoading || !data || !s) return <Card loading />;

  const mandatory = new Set(data.catalogue.filter((c) => c.mandatory).map((c) => c.key));
  const labelOf = Object.fromEntries(data.catalogue.map((c) => [c.key, c.heading]));
  const dirty = JSON.stringify(s) !== JSON.stringify(data.settings);
  const gstinBad = Boolean(s.general.gstin) && !isValidGstin(s.general.gstin);
  const setGeneral = <K extends keyof ReturnPrintSettings["general"]>(k: K, v: ReturnPrintSettings["general"][K]) =>
    setS((x) => (x ? { ...x, general: { ...x.general, [k]: v } } : x));

  async function submit() {
    if (gstinBad) { message.error("Enter a valid 15-character GSTIN or leave it blank."); return; }
    if (s!.columns.some((c) => !c.heading.trim())) { message.error("Every column needs a heading."); return; }
    try {
      await save.mutateAsync({ base_version: data!.version, settings: s! });
      message.success("Print settings saved. Every Return Note print and reprint uses this layout.");
    } catch (e) { message.error(errorMessage(e)); }
  }

  return (
    <div>
      <div style={{ marginBottom: 12 }}>
        <Typography.Text type="secondary">Settings / Return Note Print Configuration</Typography.Text>
        <Typography.Title level={4} style={{ margin: "4px 0 0" }}>Print Configuration — Purchase Return Note</Typography.Title>
      </div>
      <Row gutter={12}>
        <Col xs={24} xl={11}>
          <Card size="small" title="Company and page" style={{ marginBottom: 12 }}>
            <Alert type="info" showIcon style={{ marginBottom: 8 }} message="The note keeps its own dealer, purchase and item details as saved; the company header and layout here apply to every print and reprint." />
            <L>Company name</L><Input value={s.general.company_name} maxLength={150} onChange={(e) => setGeneral("company_name", e.target.value)} />
            <L>Address</L><Input.TextArea rows={2} value={s.general.address} maxLength={500} onChange={(e) => setGeneral("address", e.target.value)} />
            <Row gutter={12}>
              <Col span={12}><L>Contact</L><Input value={s.general.contact} maxLength={150} onChange={(e) => setGeneral("contact", e.target.value)} /></Col>
              <Col span={12}><L>GSTIN</L><Input value={s.general.gstin} maxLength={15} status={gstinBad ? "error" : undefined} onChange={(e) => setGeneral("gstin", normaliseGstin(e.target.value))} /></Col>
            </Row>
            <Row gutter={12}>
              <Col span={12}><L>Title</L><Input value={s.general.title} maxLength={60} onChange={(e) => setGeneral("title", e.target.value)} /></Col>
              <Col span={12}><L>Paper size</L><Segmented value={s.general.paper_size} options={[{ value: "A4", label: "A4 portrait" }, { value: "A5", label: "A5 portrait" }]} onChange={(v) => setGeneral("paper_size", v as "A4" | "A5")} /></Col>
            </Row>
            <L>Header text (under the address)</L><Input.TextArea rows={2} value={s.general.header_text} maxLength={500} onChange={(e) => setGeneral("header_text", e.target.value)} />
            <L>Footer message</L><Input value={s.general.footer_message} maxLength={500} onChange={(e) => setGeneral("footer_message", e.target.value)} />
            <Row gutter={12}>
              <Col span={12}><L>Shop signature label</L><Input value={s.general.signature_label} maxLength={60} onChange={(e) => setGeneral("signature_label", e.target.value)} /></Col>
              <Col span={12}><L>Dealer signature label</L><Input value={s.general.dealer_signature_label} maxLength={60} onChange={(e) => setGeneral("dealer_signature_label", e.target.value)} /></Col>
            </Row>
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
            <PrintColumnsTable columns={s.columns} mandatory={mandatory} labels={labelOf}
              onChange={(columns) => setS((x) => (x ? { ...x, columns } : x))} />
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
            <ReturnNoteDocument ret={SAMPLE} settings={s} logoUrl={logoUrl.data} />
          </Card>
        </Col>
      </Row>
    </div>
  );
}

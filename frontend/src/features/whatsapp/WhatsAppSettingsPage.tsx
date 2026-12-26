import { useState } from "react";
import { Alert, App, Button, Card, Descriptions, Space, Switch, Table, Tag, Typography } from "antd";
import { ApiOutlined, CheckCircleFilled, CloseCircleFilled, FilePdfOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { errorMessage } from "@/core/api";
import { type TestResult, useCheckPdfPrinter, useSaveWhatsAppSettings, useTestWhatsApp, useWhatsAppSettings } from "./api";
import { pdfPrinterView } from "./pdfCheckRules";

const when = (v: string | null) => (v ? dayjs(v).format("DD-MM-YYYY HH:mm") : "Never");

/**
 * Settings -> WhatsApp Integration (whatsapp_settings:manage). The credentials live in the backend .env only
 * (owner decision D5): this screen shows which are set, never a secret. Two switches: sending invoices, and
 * delivery status from Meta's webhook (D2, webhook-ready V1), which needs a public HTTPS address first.
 */
export function WhatsAppSettingsPage() {
  const { message, modal } = App.useApp();
  const { data, error, isLoading } = useWhatsAppSettings();
  const save = useSaveWhatsAppSettings();
  const test = useTestWhatsApp();
  const pdfCheck = useCheckPdfPrinter();
  const [result, setResult] = useState<TestResult | null>(null);
  if (error) return <Alert type="error" showIcon message={errorMessage(error)} />;
  if (isLoading || !data) return <Card loading />;
  const { configuration: c, state: s } = data;
  const printer = pdfPrinterView(data.pdf_printer, when);

  const change = (enabled: boolean, webhooks_enabled: boolean) =>
    save.mutate({ base_version: s.version, enabled, webhooks_enabled }, {
      onSuccess: () => message.success("Saved."),
      onError: (e) => message.error(errorMessage(e)),
    });
  const toggleSending = (on: boolean) => {
    if (on) return change(true, s.webhooks_enabled);
    modal.confirm({
      title: "Switch off WhatsApp sending?",
      content: "Employees will no longer see Send to WhatsApp. The history is kept.",
      okText: "Switch off", onOk: () => change(false, false),
    });
  };

  return (
    <Card>
      <Typography.Title level={4} style={{ marginTop: 0 }}>WhatsApp Integration</Typography.Title>
      <Typography.Paragraph type="secondary">
        Sends a saved customer bill's invoice PDF through the shop's WhatsApp Business number (Meta's official Cloud
        API), only when an employee presses Send to WhatsApp. Setup steps: docs/WHATSAPP_SETUP.md.
      </Typography.Paragraph>

      {!c.configured && (
        <Alert type="warning" showIcon style={{ marginBottom: 16 }} message="Not configured"
          description="Some values below are not set in the backend .env file. Sending cannot be switched on until they are. The rest of the application works as usual." />
      )}

      <Descriptions bordered size="small" column={1} style={{ marginBottom: 16 }} labelStyle={{ width: 280 }}>
        <Descriptions.Item label="Send invoices on WhatsApp">
          <Space>
            <Switch checked={s.enabled} disabled={!c.configured && !s.enabled} loading={save.isPending}
              aria-label="Send invoices on WhatsApp" onChange={toggleSending} />
            {s.active ? <Tag color="green">On</Tag> : s.enabled ? <Tag color="orange">On, but not configured</Tag> : <Tag>Off</Tag>}
          </Space>
        </Descriptions.Item>
        <Descriptions.Item label="Delivery status (webhook)">
          <Space direction="vertical" size={4}>
            <Space>
              <Switch checked={s.webhooks_enabled} disabled={!s.enabled || (!c.webhook_configured && !s.webhooks_enabled)}
                loading={save.isPending} aria-label="Delivery status" onChange={(on) => change(s.enabled, on)} />
              {s.webhooks_active ? <Tag color="green">On</Tag> : s.webhooks_enabled ? <Tag color="orange">On, but not configured</Tag> : <Tag>Off</Tag>}
            </Space>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {s.webhooks_active
                ? <>Delivered, read and failed are shown from Meta's reports. Last report received: {when(s.last_webhook_at)}.</>
                : <>Off: an invoice shows "Accepted by WhatsApp" once Meta takes it; whether it reached the phone is not
                  tracked, and some failures (for example a number not on WhatsApp) are not reported. Switch on once the
                  public HTTPS address forwards to <Typography.Text code>{c.webhook_path}</Typography.Text> and the two
                  webhook values are set in the backend .env.</>}
            </Typography.Text>
          </Space>
        </Descriptions.Item>
        <Descriptions.Item label="Invoice PDFs are kept for">{c.pdf_retention_days} days</Descriptions.Item>
        <Descriptions.Item label="PDF printer (this API)">
          <Space direction="vertical" size={4}>
            <Tag color={printer.color}>{printer.tag}</Tag>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>{printer.detail}</Typography.Text>
          </Space>
        </Descriptions.Item>
        <Descriptions.Item label="Last connection test">
          {s.last_test_at
            ? <Space>{s.last_test_ok ? <Tag color="green">Passed</Tag> : <Tag color="red">Failed</Tag>}{when(s.last_test_at)}</Space>
            : "Never"}
        </Descriptions.Item>
      </Descriptions>

      <Space style={{ marginBottom: 16 }}>
        <Button icon={<ApiOutlined />} loading={test.isPending}
          onClick={() => test.mutate(undefined, { onSuccess: setResult, onError: (e) => message.error(errorMessage(e)) })}>
          Test connection
        </Button>
        <Typography.Text type="secondary">Reads the business number and the template from Meta. Sends no message.</Typography.Text>
      </Space>
      <Space style={{ marginBottom: 16, display: "flex" }}>
        <Button icon={<FilePdfOutlined />} loading={pdfCheck.isPending}
          onClick={() => pdfCheck.mutate(undefined, { onError: (e) => message.error(errorMessage(e)) })}>
          Check PDF printer
        </Button>
        <Typography.Text type="secondary">
          Prints a sample invoice (not a real bill) with the current print settings. Sends nothing; the PDF is not kept.
        </Typography.Text>
      </Space>
      {result && (
        <Alert style={{ marginBottom: 16 }} type={result.ok ? "success" : "error"} showIcon
          message={result.ok ? "Connection works" : "Connection test failed"}
          description={<ul style={{ margin: 0, paddingLeft: 18 }}>{result.checks.map((k) => (
            <li key={k.name}><b>{k.name}:</b> {k.detail}</li>))}</ul>} />
      )}

      <Typography.Title level={5}>Backend .env values</Typography.Title>
      <Table size="small" rowKey="name" pagination={false} dataSource={c.items} columns={[
        { title: "Name", dataIndex: "name", render: (v: string) => <Typography.Text code>{v}</Typography.Text> },
        { title: "Needed for", width: 160, render: (_, i) => (i.required ? "Sending" : "Delivery status") },
        { title: "Set", width: 80, render: (_, i) => (i.set
          ? <CheckCircleFilled style={{ color: "#389e0d" }} aria-label="set" />
          : <CloseCircleFilled style={{ color: "#cf1322" }} aria-label="not set" />) },
        { title: "Value", render: (_, i) => (i.secret ? <Typography.Text type="secondary">Secret: never shown</Typography.Text> : i.value ?? "—") },
      ]} />
    </Card>
  );
}

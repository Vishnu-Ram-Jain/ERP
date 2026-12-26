import { useEffect } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { Alert, Button, Segmented, Space, Spin, Typography } from "antd";
import { FilePdfOutlined, PrinterOutlined } from "@ant-design/icons";
import { errorMessage } from "@/core/api";
import { useDocumentFile } from "@/features/gst/api";
import { useBillCoupon } from "@/features/coupons/api";
import { useArtworkUrl, useInvoice, useLogoUrl } from "./api";
import { pageCss, sheetMode, type CopyKind } from "./invoiceFormat";
import { InvoiceSheet } from "./InvoiceSheet";

/**
 * /sales/:id/print: the invoice alone (no menu), always A4 portrait (owner 2026-12-24). Two presentations of the same
 * saved bill: Print Invoice (the physical print, on the pre-printed letterhead or plain paper, as configured) and
 * Digital Copy (PDF) (the branded copy, saved with the browser's "Save as PDF"; WhatsApp sends the same layout).
 * ?copy=digital opens the digital copy. Viewing and printing change nothing.
 */
export function SalePrintPage() {
  const { id } = useParams();
  const [params, setParams] = useSearchParams();
  const copy: CopyKind = params.get("copy") === "digital" ? "digital" : "physical";
  // GST Phase 1B: ?statement=1 is the Bill Statement, the bill as it is today; else a tax invoice prints its saved copy.
  const statement = params.get("statement") === "1";
  const { data, isLoading, error } = useInvoice(Number(id), statement);
  // ERP-DEV-094: the invoice waits for the coupon's name, so it is never printed without it unnoticed.
  const coupon = useBillCoupon(Number(id), Number(data?.invoice.line_discount) > 0);
  const version = data?.settings_version ?? 0;
  const saved = data?.document_id ?? null;
  const want = { logo: Boolean(data?.has_logo), heading: copy === "digital" && Boolean(data?.has_heading_artwork),
    watermark: copy === "digital" && Boolean(data?.has_watermark) };
  const now = { logo: useLogoUrl(!saved && want.logo, version), heading: useArtworkUrl("heading", !saved && want.heading, version),
    watermark: useArtworkUrl("watermark", !saved && want.watermark, version) };
  const own = { logo: useDocumentFile(saved, "logo", want.logo), heading: useDocumentFile(saved, "heading", want.heading),
    watermark: useDocumentFile(saved, "watermark", want.watermark) };
  const { logo, heading, watermark } = saved ? own : now;
  useEffect(() => {
    if (data) document.title = `${statement ? "Bill Statement" : "Invoice"} ${data.invoice.bill_no}${copy === "digital" ? "" : " (print)"}`;
  }, [data, copy, statement]);
  const loading = isLoading || coupon.isLoading || logo.isLoading || heading.isLoading || watermark.isLoading;
  if (loading) return <div style={{ display: "grid", placeItems: "center", padding: 80 }}><Spin size="large" /></div>;
  if (error || !data) return <Alert type="error" showIcon message={errorMessage(error, "Bill not found")} style={{ margin: 24 }} />;
  const mode = sheetMode(copy, data.settings);
  return (
    <div className="print-screen" style={{ background: "#e5e7eb", minHeight: "100vh", padding: 16 }}>
      <style>{`${pageCss(mode, data.settings.physical)} @media print { .no-print { display: none !important; } body, html { background: #fff !important; } .print-screen { padding: 0 !important; min-height: 0 !important; background: #fff !important; } .print-wrap { padding: 0 !important; background: #fff !important; } }`}</style>
      <div className="no-print" style={{ marginBottom: 12, display: "flex", flexDirection: "column", alignItems: "center", gap: 8 }}>
        <Segmented value={copy} onChange={(v) => setParams({ ...(v === "digital" ? { copy: "digital" } : {}), ...(statement ? { statement: "1" } : {}) }, { replace: true })}
          options={[{ value: "physical", label: statement ? "Print Statement" : "Print Invoice", icon: <PrinterOutlined /> },
            { value: "digital", label: "Digital Copy (PDF)", icon: <FilePdfOutlined /> }]} />
        <Space>
          <Button type="primary" icon={copy === "digital" ? <FilePdfOutlined /> : <PrinterOutlined />} onClick={() => window.print()}>
            {copy === "digital" ? "Save as PDF" : "Print (A4)"}</Button>
          <Button onClick={() => window.close()}>Close</Button>
        </Space>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {copy === "digital"
            ? "The branded copy for the customer. In the print window choose \"Save as PDF\" as the destination. WhatsApp sends this same layout."
            : mode === "letterhead"
              ? "For the shop's pre-printed letterhead: load the sheets in the printer. The sheet's heading, footer and back-page Terms are not printed again."
              : "Plain A4 paper: the shop name, address and logo are printed (Settings → Bill Print Configuration)."}
        </Typography.Text>
      </div>
      {coupon.isError && <Alert className="no-print" type="warning" showIcon style={{ marginBottom: 12 }}
        message="Could not check whether this bill has a coupon, so its line says Discount. The amounts are right. Reload the page to try again." />}
      <div className="print-wrap" style={{ overflowX: "auto" }}>
        <InvoiceSheet invoice={data.invoice} settings={data.settings} mode={mode} coupon={coupon.data?.code}
          images={{ logo: logo.data, heading: heading.data, watermark: watermark.data }} />
      </div>
    </div>
  );
}

import { useEffect } from "react";
import { useParams } from "react-router-dom";
import { Alert, Button, Space, Spin } from "antd";
import { PrinterOutlined } from "@ant-design/icons";
import { errorMessage } from "@/core/api";
import { useBillCoupon } from "@/features/coupons/api";
import { useInvoice, useLogoUrl } from "./api";
import { InvoiceDocument } from "./InvoiceDocument";

/** /sales/:id/print: the invoice alone (no menu), on an A4 or A5 portrait page (print settings). */
export function SalePrintPage() {
  const { id } = useParams();
  const { data, isLoading, error } = useInvoice(Number(id));
  // ERP-DEV-094: the invoice waits for the coupon's name, so it is never printed without it unnoticed.
  const coupon = useBillCoupon(Number(id), Number(data?.invoice.line_discount) > 0);
  const logo = useLogoUrl(Boolean(data?.has_logo), data?.settings_version ?? 0);
  const size = data?.settings.general.paper_size ?? "A4";
  useEffect(() => {
    if (data) document.title = `Invoice ${data.invoice.bill_no}`;
  }, [data]);
  if (isLoading || coupon.isLoading) return <div style={{ display: "grid", placeItems: "center", padding: 80 }}><Spin size="large" /></div>;
  if (error || !data) return <Alert type="error" showIcon message={errorMessage(error, "Bill not found")} style={{ margin: 24 }} />;
  return (
    <div style={{ background: "#e5e7eb", minHeight: "100vh", padding: 16 }}>
      <style>{`@page { size: ${size} portrait; margin: 8mm; } @media print { .no-print { display: none !important; } body, html { background: #fff !important; } .print-wrap { padding: 0 !important; background: #fff !important; } }`}</style>
      <Space className="no-print" style={{ marginBottom: 12, width: "100%", justifyContent: "center" }}>
        <Button type="primary" icon={<PrinterOutlined />} onClick={() => window.print()}>Print ({size} portrait)</Button>
        <Button onClick={() => window.close()}>Close</Button>
      </Space>
      {coupon.isError && <Alert className="no-print" type="warning" showIcon style={{ marginBottom: 12 }}
        message="Could not check whether this bill has a coupon, so its line says Discount. The amounts are right. Reload the page to try again." />}
      <div className="print-wrap" style={{ overflowX: "auto" }}>
        <InvoiceDocument invoice={data.invoice} settings={data.settings} logoUrl={logo.data} coupon={coupon.data?.code} />
      </div>
    </div>
  );
}

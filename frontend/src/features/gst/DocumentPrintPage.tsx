import { useEffect } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { Alert, Button, Segmented, Space, Spin } from "antd";
import { FilePdfOutlined, PrinterOutlined } from "@ant-design/icons";
import { errorMessage } from "@/core/api";
import { pageCss, sheetMode, type CopyKind } from "@/features/sales/invoiceFormat";
import { InvoiceSheet } from "@/features/sales/InvoiceSheet";
import { useDocumentFile, useDocumentPrint } from "./api";
import { DocumentPaper } from "./DocumentPaper";

/** /gst/documents/:id/print: any tax document from its saved copy (GST Phase 1B). Later changes of the shop's details,
 *  the print settings or the customer never change it; only a cancellation or an added address is shown on it. */
export function DocumentPrintPage() {
  const id = Number(useParams().id);
  const [params, setParams] = useSearchParams();
  const copy: CopyKind = params.get("copy") === "digital" ? "digital" : "physical";
  const { data, isLoading, error } = useDocumentPrint(id);
  const logo = useDocumentFile(id, "logo", Boolean(data?.has_logo));
  const heading = useDocumentFile(id, "heading", copy === "digital" && Boolean(data?.has_heading_artwork));
  const watermark = useDocumentFile(id, "watermark", copy === "digital" && Boolean(data?.has_watermark));
  useEffect(() => { if (data) document.title = `${data.document.title} ${data.document.doc_no}`; }, [data]);
  if (isLoading || logo.isLoading || heading.isLoading || watermark.isLoading) return <div style={{ display: "grid", placeItems: "center", padding: 80 }}><Spin size="large" /></div>;
  if (error || !data) return <Alert type="error" showIcon message={errorMessage(error, "Document not found")} style={{ margin: 24 }} />;
  const mode = sheetMode(copy, data.settings);
  const images = { logo: logo.data, heading: heading.data, watermark: watermark.data };
  return (
    <div className="print-screen" style={{ background: "#e5e7eb", minHeight: "100vh", padding: 16 }}>
      <style>{`${pageCss(mode, data.settings.physical)} @media print { .no-print { display: none !important; } body, html { background: #fff !important; } .print-screen { padding: 0 !important; min-height: 0 !important; background: #fff !important; } }`}</style>
      <div className="no-print" style={{ marginBottom: 12, display: "flex", flexDirection: "column", alignItems: "center", gap: 8 }}>
        <Segmented value={copy} onChange={(v) => setParams(v === "digital" ? { copy: "digital" } : {}, { replace: true })}
          options={[{ value: "physical", label: "Print", icon: <PrinterOutlined /> }, { value: "digital", label: "Digital Copy (PDF)", icon: <FilePdfOutlined /> }]} />
        <Space><Button type="primary" onClick={() => window.print()}>{copy === "digital" ? "Save as PDF" : "Print (A4)"}</Button><Button onClick={() => window.close()}>Close</Button></Space>
        {data.document.status === "superseded" && <Alert type="warning" showIcon message="This is an earlier revision. Print the latest one for the customer." />}
      </div>
      <div style={{ overflowX: "auto" }}>
        {data.invoice ? <InvoiceSheet invoice={data.invoice} settings={data.settings} mode={mode} images={images} />
          : <DocumentPaper paper={data.paper!} settings={data.settings} mode={mode} images={images} status={data.document.status} details={data.details} />}
      </div>
    </div>
  );
}

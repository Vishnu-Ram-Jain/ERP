import { useEffect } from "react";
import { useParams } from "react-router-dom";
import { Alert, Button, Space, Spin } from "antd";
import { PrinterOutlined } from "@ant-design/icons";
import { errorMessage } from "@/core/api";
import { useLogoUrl } from "@/features/sales/api";
import { useShopBranding } from "@/components/receiptBranding";
import { PURCHASE_RETURN_DOC, useBatch, useReturn, useReturnPrintSettings, type ReturnDetail } from "./api";
import { ReturnNoteDocument } from "./ReturnNoteDocument";

/** /purchase-returns/:id/print (one note) and /purchase-returns/batches/:batchId/print (Print
 * All: every dealer's note of one submission, each on its own page). No menu. */
export function PurchaseReturnPrintPage() {
  const { id, batchId } = useParams();
  const one = useReturn(batchId ? undefined : Number(id));
  const all = useBatch(batchId ? Number(batchId) : undefined);
  const settings = useReturnPrintSettings();
  const logo = useLogoUrl(Boolean(settings.data?.has_logo), settings.data?.version ?? 0, PURCHASE_RETURN_DOC);
  // Return Note Print Configuration never saved (version 0): the note uses the invoice's shop
  // details and logo (owner 2026-12-22, item 8 b). Saved settings are always used as they are.
  const unconfigured = settings.data?.version === 0;
  const branding = useShopBranding();
  const noteSettings = settings.data && unconfigured && branding.shop
    ? { ...settings.data.settings, general: { ...settings.data.settings.general,
      company_name: branding.shop.name, address: branding.shop.address, gstin: branding.shop.gstin } }
    : settings.data?.settings;
  const logoUrl = unconfigured ? branding.logoUrl : logo.data;
  const notes: ReturnDetail[] = batchId ? all.data?.returns ?? [] : one.data ? [one.data] : [];
  const loading = (batchId ? all.isLoading : one.isLoading) || settings.isLoading || (unconfigured && branding.loading);
  const error = (batchId ? all.error : one.error) || settings.error;
  const size = "A4";   // every document prints on A4 (owner 2026-12-24; Tag Printing apart)
  useEffect(() => {
    if (notes.length) document.title = notes.length === 1 ? `Return ${notes[0].return_no}` : `Returns (${notes.length})`;
  }, [notes]);
  if (loading) return <div style={{ display: "grid", placeItems: "center", padding: 80 }}><Spin size="large" /></div>;
  if (error || !notes.length || !settings.data) {
    return <Alert type="error" showIcon message={errorMessage(error, "Purchase Return not found")} style={{ margin: 24 }} />;
  }
  return (
    <div style={{ background: "#e5e7eb", minHeight: "100vh", padding: 16 }}>
      <style>{`@page { size: ${size} portrait; margin: 8mm; } @media print { .no-print { display: none !important; } body, html { background: #fff !important; } .print-wrap { padding: 0 !important; background: #fff !important; } .note-break { break-after: page; page-break-after: always; margin: 0 !important; } }`}</style>
      <Space className="no-print" style={{ marginBottom: 12, width: "100%", justifyContent: "center" }}>
        <Button type="primary" icon={<PrinterOutlined />} onClick={() => window.print()}>
          Print {notes.length > 1 ? `all ${notes.length} notes ` : ""}({size} portrait)
        </Button>
        <Button onClick={() => window.close()}>Close</Button>
      </Space>
      <div className="print-wrap" style={{ overflowX: "auto" }}>
        {notes.map((r, i) => (
          <div key={r.id} className={i < notes.length - 1 ? "note-break" : undefined} style={{ marginBottom: 16 }}>
            <ReturnNoteDocument ret={r} settings={noteSettings!} logoUrl={logoUrl} />
          </div>
        ))}
      </div>
    </div>
  );
}

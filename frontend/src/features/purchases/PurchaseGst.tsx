import { Alert, Descriptions, Typography } from "antd";
import { REG_TYPE_LABEL } from "@/core/gstin";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/core/api";
import { DocumentsCard } from "@/features/gst/DocumentsCard";
import { useGstStates, type TaxDocument } from "@/features/gst/api";
import type { PurchaseDetail } from "./api";

const SOURCE: Record<string, string> = {
  saved: "Saved when the purchase was posted", amended: "Changed by an amendment (the first figures are in the Change History)",
  imported: "As imported from the old system", derived: "Worked out during import",
};

/** The Self-Invoice of a reverse charge purchase, and the Metal Invoice and notes of silver given on a Cash and Carry
 *  purchase, with their revisions (GST Phase 1B). */
export function PurchaseDocuments({ id }: { id: number }) {
  const { data } = useQuery({ queryKey: ["gst", "purchase-documents", id], queryFn: async () => (await api.get<TaxDocument[]>(`/purchases/${id}/documents`)).data });
  return <DocumentsCard documents={data ?? []} />;
}

/** The GST a purchase keeps for itself, and what is still missing (GST Phase 1A). ``choose``: this amendment must choose
 *  the tax again. */
export function PurchaseGst({ p, choose }: { p: PurchaseDetail; choose: boolean }) {
  const states = useGstStates().data ?? {};
  const taxed = Number(p.tax_amount) !== 0;
  const posted = p.status !== "draft";
  return (<>
    {p.gst_warning && <Alert type="warning" showIcon style={{ marginBottom: 8 }} message={p.gst_warning} />}
    {choose && <Alert type="warning" showIcon style={{ marginBottom: 8 }} message="Choose the tax again before saving this amendment"
      description={`This purchase was posted before its GST rate was kept with it. Its recorded tax is ₹${p.tax_amount}. Choose the Tax Type and Tax Details as on the supplier's invoice.`} />}
    {posted && taxed && (p.tax_source ? (
      <Descriptions size="small" column={{ xs: 1, md: 3 }} style={{ marginBottom: 8 }}>
        <Descriptions.Item label="Saved GST">{p.tax_lines.map((t) => `${t.label}%: ₹${t.amount}`).join("  ·  ") || "Split not available"}</Descriptions.Item>
        <Descriptions.Item label="Supplier">{[p.supplier_gstin, REG_TYPE_LABEL[p.supplier_reg_type], states[p.supplier_state_code]].filter(Boolean).join(", ") || "Not recorded"}</Descriptions.Item>
        <Descriptions.Item label="Source">{SOURCE[p.tax_source] ?? p.tax_source}</Descriptions.Item>
      </Descriptions>
    ) : !choose && <Typography.Paragraph type="secondary" style={{ marginBottom: 8 }}>GST split not available: this purchase was posted before the split was kept.</Typography.Paragraph>)}
  </>);
}

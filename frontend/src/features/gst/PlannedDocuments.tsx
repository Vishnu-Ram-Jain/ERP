import { Alert } from "antd";
import type { PlannedDocument } from "@/features/sales/api";
import { fmtMoney } from "@/features/sales/SalesListPage";

/** "What this will issue": the tax documents a change makes, and warnings that never stop it (GST Phase 1B). */
export function PlannedDocuments({ documents = [], warnings = [] }: { documents?: PlannedDocument[]; warnings?: string[] }) {
  if (!documents.length && !warnings.length) return null;
  return (<>
    {documents.length > 0 && (
      <Alert style={{ marginTop: 8 }} type="info" showIcon message="Saving will issue"
        description={<ul style={{ margin: 0, paddingLeft: 18 }}>{documents.map((d, i) => (
          <li key={i}>{d.text}: ₹{fmtMoney(d.total)} (value ₹{fmtMoney(d.taxable)} + GST ₹{fmtMoney(d.tax)})</li>))}</ul>} />
    )}
    {warnings.map((w) => <Alert key={w} style={{ marginTop: 8 }} type="warning" showIcon message={w} />)}
  </>);
}

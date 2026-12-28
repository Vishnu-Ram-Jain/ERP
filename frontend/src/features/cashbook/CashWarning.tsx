import { Link } from "react-router-dom";
import { Alert } from "antd";
import { fmtMoney } from "@/features/sales/SalesListPage";
import { useCashBelowZero } from "./api";

/** On the dashboard: a drawer of the branches shown holds less than nothing by the book, so something was not written down. */
export function CashWarning() {
  const low = useCashBelowZero().data ?? [];
  return low.length ? <Alert type="warning" showIcon style={{ marginBottom: 16 }}
    message={`Cash is below zero: ${low.map((x) => (low.length > 1 ? `${x.branch} ${fmtMoney(x.cash)}` : fmtMoney(x.cash))).join(", ")}`}
    action={<Link to="/cash-book">Open Cash Book</Link>} /> : null;
}

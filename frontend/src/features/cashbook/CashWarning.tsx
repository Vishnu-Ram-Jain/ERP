import { Link } from "react-router-dom";
import { Alert } from "antd";
import { fmtMoney } from "@/features/sales/SalesListPage";
import { useCashNow } from "./api";

/** Dashboard: the drawer of this branch is below zero, so something was not entered. */
export function CashWarning() {
  const { data } = useCashNow();
  return data?.below_zero ? <Alert type="warning" showIcon style={{ marginBottom: 16 }} message={`Cash is below zero: ${fmtMoney(data.cash ?? 0)}`}
    action={<Link to="/cash-book">Open Cash Book</Link>} /> : null;
}

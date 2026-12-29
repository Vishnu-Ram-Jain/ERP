import { Alert, Button, Input, Select, Space, Tag } from "antd";
import { DeleteOutlined, PlusOutlined } from "@ant-design/icons";
import { useNavigate } from "react-router-dom";
import { useHere } from "@/components/BranchSelect";
import { useAuth } from "@/core/auth";
import { formatPaise, MONEY_MODES, paise, type PaymentRow } from "@/features/sales/saleRules";
import { fmtMoney } from "@/features/sales/SalesListPage";
import type { OrderRow } from "./api";
import { ORDER_STATUS, ORDER_TYPE, rowsTotal, bookedElsewhere, workflowAction, type OrderStatus, type OrderType } from "./orderRules";

/** New or Repair (owner 2026-12-22), shown wherever orders are listed. */
export function OrderTypeTag({ type }: { type?: OrderType }) {
  const t = ORDER_TYPE[type ?? "new"];
  return <Tag color={t.color} style={{ margin: 0 }}>{t.label}</Tag>;
}

export function OrderStatusTag({ status, billStatus }: { status: OrderStatus; billStatus?: string }) {
  // A delivered order whose sale bill was cancelled: the pieces are back in stock and the money settled.
  if (status === "delivered" && billStatus === "cancelled") return <Tag color="red" style={{ margin: 0 }}>Bill cancelled</Tag>;
  return <Tag color={ORDER_STATUS[status]?.color} style={{ margin: 0 }}>{ORDER_STATUS[status]?.label ?? status}</Tag>;
}

/** The order's amount as it stands: the delivery bill's total once delivered (struck through when that bill
 *  was cancelled), otherwise the estimate. */
export function OrderAmount({ row }: { row: Pick<OrderRow, "bill_total" | "bill_status" | "estimate_total"> }) {
  if (row.bill_total === null) return <span>{fmtMoney(row.estimate_total)}<div style={{ color: "#94a3b8", fontSize: 11 }}>estimate</div></span>;
  if (row.bill_status === "cancelled") return <span><s>{fmtMoney(row.bill_total)}</s><div style={{ color: "#dc2626", fontSize: 11 }}>bill cancelled</div></span>;
  return <span>{fmtMoney(row.bill_total)}<div style={{ color: "#94a3b8", fontSize: 11 }}>final bill</div></span>;
}

/** Money by mode: Cash, UPI… one row each. ``fill``: what a new row starts with (paise left to enter). */
export function MoneyRows({ rows, onChange, fill, problems = [], modes = MONEY_MODES }: {
  rows: PaymentRow[]; onChange: (rows: PaymentRow[]) => void; fill?: number; problems?: string[]; modes?: readonly string[];
}) {
  const set = (i: number, patch: Partial<PaymentRow>) => onChange(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  const left = fill === undefined ? 0 : Math.max(fill - rowsTotal(rows), 0);
  return (
    <div>
      {rows.map((r, i) => (
        <Space key={i} style={{ display: "flex", marginBottom: 6 }} wrap>
          <Select style={{ width: 150 }} aria-label="Payment mode" placeholder="Mode" value={r.mode || undefined} onChange={(v) => set(i, { mode: v })}
            options={modes.map((m) => ({ value: m, label: m, disabled: rows.some((x, j) => j !== i && x.mode === m) }))} />
          <Input style={{ width: 140 }} aria-label="Amount" prefix="₹" inputMode="decimal" value={r.amount} onChange={(e) => set(i, { amount: e.target.value })} />
          <Input style={{ width: 170 }} aria-label="Reference" maxLength={60} placeholder="Reference (optional)" value={r.reference} onChange={(e) => set(i, { reference: e.target.value })} />
          {rows.length > 1 && <Button danger type="text" aria-label="Remove payment" icon={<DeleteOutlined />} onClick={() => onChange(rows.filter((_x, j) => j !== i))} />}
        </Space>
      ))}
      <Button size="small" icon={<PlusOutlined />} disabled={rows.length >= modes.length}
        onClick={() => onChange([...rows, { mode: modes.find((m) => !rows.some((x) => x.mode === m)) ?? "", amount: left ? formatPaise(left) : "", reference: "" }])}>
        Add Payment
      </Button>
      {problems.map((m) => <Alert key={m} type="warning" showIcon message={m} style={{ marginTop: 6 }} />)}
    </div>
  );
}

export const cleanRows = (rows: PaymentRow[]) => rows.filter((r) => paise(r.amount) > 0)
  .map((r) => ({ mode: r.mode, amount: r.amount.trim(), reference: r.reference }));

export const tagUrl = (orderNo: string) => `/products/products/inventory/add?order=${encodeURIComponent(orderNo)}`;

/** The next step of an order, for the gear menu and the order page. Only opens the right screen. */
export function useOrderWorkflow() {
  const navigate = useNavigate();
  const { can } = useAuth();
  const here = useHere();
  return (o: Pick<OrderRow, "id" | "order_no" | "status" | "tagged" | "sale_id" | "bill_no" | "branch_id" | "branch_name"> & { order_type?: OrderType }) => {
    const a = workflowAction(o, can, bookedElsewhere(o, here));
    const to = { start: `/products/orders/${o.id}?start=1`, tag: tagUrl(o.order_no), deliver: `/sales/add?order=${o.id}`,
      bill: `/sales/${o.sale_id}`, view: `/products/orders/${o.id}` }[a.key];
    return { ...a, run: () => navigate(to) };
  };
}

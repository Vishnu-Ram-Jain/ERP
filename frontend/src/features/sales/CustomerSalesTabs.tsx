import { Link } from "react-router-dom";
import { Empty, Typography } from "antd";
import { Table } from "@/components/SortableTable";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/core/api";
import { useBalanceHistory, type BalanceEntry, type PagedSales, type SaleRow } from "./api";
import { OpenBills } from "./OpenBills";
import { DeliveryTag, fmtDate, fmtMoney, PaymentTag, StatusTag } from "./SalesListPage";

/** Balance text: + Cr = the shop owes the customer (credit); - Dr = the customer owes the shop. */
export function customerBalanceText(v: string | number) {
  const n = Number(v);
  if (!n) return "₹0.00";
  return `₹${fmtMoney(Math.abs(n))} ${n > 0 ? "Cr (customer's credit)" : "Dr (customer owes)"}`;
}

export function CustomerBalanceTab({ customerId, customer }: { customerId: number; customer: string }) {
  const { data, isLoading } = useBalanceHistory(customerId);
  return (
    <div>
      <Typography.Paragraph>
        Balance: <b style={{ color: Number(data?.balance ?? 0) < 0 ? "#dc2626" : "#15803d" }}>{data ? customerBalanceText(data.balance) : "—"}</b>
      </Typography.Paragraph>
      {data?.entries.some((e) => e.branch_name) && Number(data.balance) < 0 && (
        <div style={{ marginBottom: 16 }}>
          <Typography.Text strong>To collect, in any branch</Typography.Text>
          <OpenBills customerId={customerId} customer={customer} />
        </div>
      )}
      <Table<BalanceEntry>
        rowKey="id" size="small" loading={isLoading} pagination={false} scroll={{ x: "max-content" }} dataSource={data?.entries ?? []}
        locale={{ emptyText: <Empty description="No balance movements yet" /> }}
        columns={[
          { title: "Date", render: (_v, r) => fmtDate(r.date) },
          { title: "Bill / Order", render: (_v, r) => (r.sale_id ? <Link to={`/sales/${r.sale_id}`}>{r.source_ref}</Link> : r.order_id ? <Link to={`/products/orders/${r.order_id}`}>{r.source_ref}</Link> : r.source_ref) },
          ...(data?.entries.some((e) => e.branch_name) ? [{ title: "Branch", dataIndex: "branch_name" }] : []),
          { title: "Operation", dataIndex: "operation_label" },
          { title: "Debit (Dr)", align: "right", render: (_v, r) => (Number(r.amount) < 0 ? fmtMoney(-Number(r.amount)) : "") },
          { title: "Credit (Cr)", align: "right", render: (_v, r) => (Number(r.amount) > 0 ? fmtMoney(r.amount) : "") },
          { title: "Balance", align: "right", render: (_v, r) => customerBalanceText(r.running_balance) },
          { title: "Narration", dataIndex: "narration" },
          { title: "By", dataIndex: "actor_name" },
        ]}
      />
    </div>
  );
}

export function CustomerSalesTab({ customerId }: { customerId: number }) {
  const { data, isLoading } = useQuery({
    queryKey: ["sales", "customer", customerId],
    queryFn: async () => (await api.get<PagedSales>("/sales", { params: { customer_id: customerId, page_size: 200 } })).data,
  });
  return (
    <Table<SaleRow>
      rowKey="id" size="small" loading={isLoading} dataSource={data?.items ?? []} pagination={{ pageSize: 20 }}
      locale={{ emptyText: <Empty description="No bills yet" /> }}
      columns={[
        { title: "Bill Date", render: (_v, r) => fmtDate(r.bill_date) },
        { title: "Bill No", render: (_v, r) => <Link to={`/sales/${r.id}`}>{r.bill_no}</Link> },
        { title: "Status", render: (_v, r) => <StatusTag status={r.status} /> },
        { title: "Bill Total", align: "right", render: (_v, r) => fmtMoney(r.bill_total) },
        { title: "Order advance", align: "right", render: (_v, r) => fmtMoney(r.order_advance ?? 0) },
        { title: "Paid", align: "right", render: (_v, r) => fmtMoney(r.amount_paid) },
        { title: "Due", align: "right", render: (_v, r) => fmtMoney(r.amount_due) },
        { title: "Payment", render: (_v, r) => <PaymentTag status={r.payment_status} /> },
        { title: "Delivery", render: (_v, r) => <DeliveryTag status={r.delivery_status} /> },
      ]}
    />
  );
}

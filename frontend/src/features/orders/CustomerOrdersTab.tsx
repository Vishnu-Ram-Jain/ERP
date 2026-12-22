/** Customer page, Orders tab: every Product Order of the customer, newest first. */
import { Link } from "react-router-dom";
import { Empty } from "antd";
import { Table } from "@/components/SortableTable";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";
import { useCustomerOrders, type OrderRow } from "./api";
import { OrderAmount, OrderStatusTag, OrderTypeTag } from "./OrderParts";
import { DeliveryCell, OrderRowActions } from "./OrdersListPage";

export function CustomerOrdersTab({ customerId }: { customerId: number }) {
  const { data, isLoading } = useCustomerOrders(customerId);
  return (
    <Table<OrderRow> rowKey="id" size="small" loading={isLoading} dataSource={data?.items ?? []} pagination={{ pageSize: 20 }} scroll={{ x: "max-content" }}
      locale={{ emptyText: <Empty description="No orders yet" /> }} columns={[
        { title: "Action", width: 72, render: (_v, r) => <OrderRowActions row={r} /> },
        { title: "Order ID", render: (_v, r) => <Link to={`/products/orders/${r.id}`}>{r.order_no}</Link> },
        { title: "Order Date", render: (_v, r) => fmtDate(r.order_date) },
        { title: "Delivery Date", render: (_v, r) => <DeliveryCell row={r} /> },
        { title: "Type", render: (_v, r) => <OrderTypeTag type={r.order_type} /> },
        { title: "Items", dataIndex: "summary" },
        { title: "Status", render: (_v, r) => <OrderStatusTag status={r.status} billStatus={r.bill_status} /> },
        { title: "Amount", align: "right", render: (_v, r) => <OrderAmount row={r} /> },
        { title: "Advance held", align: "right", render: (_v, r) => fmtMoney(r.advance_held) },
        { title: "Balance", align: "right", render: (_v, r) => fmtMoney(r.balance) },
        { title: "Bill", render: (_v, r) => (r.sale_id ? <Link to={`/sales/${r.sale_id}`}>{r.bill_no}</Link> : "—") },
      ]} />
  );
}

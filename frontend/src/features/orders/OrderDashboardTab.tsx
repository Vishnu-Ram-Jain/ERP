/** Dashboard, Orders tab: open Product Orders, the nearest delivery date first; late ones in red. The order cards
 *  count New orders; open Repair orders have cards of their own (each order is counted once). */
import { Link, useNavigate } from "react-router-dom";
import { Alert, Button, Card, Col, Empty, Row, Space, Statistic, Table } from "antd";
import { ReloadOutlined } from "@ant-design/icons";
import { errorMessage } from "@/core/api";
import { fmtMoney } from "@/features/sales/SalesListPage";
import { useOrderDashboard, type OrderRow } from "./api";
import { OrderStatusTag, OrderTypeTag } from "./OrderParts";
import { DeliveryCell, OrderRowActions } from "./OrdersListPage";

export function OrderDashboardTab() {
  const navigate = useNavigate();
  const { data: d, isLoading, isFetching, error, refetch } = useOrderDashboard();
  if (error) return <Alert type="error" showIcon message={errorMessage(error)} />;
  // Each card opens the order list filtered to what it counts.
  const cards: [string, string | number, string, string?][] = [
    ["Overdue", d?.overdue ?? 0, "order_type=new&due=overdue", d?.overdue ? "#dc2626" : undefined],
    ["Due today", d?.due_today ?? 0, "order_type=new&due=today", d?.due_today ? "#c2410c" : undefined],
    ["Due in 3 days", d?.due_soon ?? 0, "order_type=new&due=soon"], ["Not started", d?.ordered ?? 0, "order_type=new&status=ordered"],
    ["In progress", d?.in_progress ?? 0, "order_type=new&status=in_progress"],
    ["Ready to deliver", d?.ready ?? 0, "order_type=new&status=ready", d?.ready ? "#047857" : undefined],
    ["Advances held", `₹${fmtMoney(d?.advances_held ?? 0)}`, "status=open"],
    ["Repairs open", d?.repairs ?? 0, "order_type=repair&status=open", d?.repairs ? "#7c3aed" : undefined],
    ["Repairs in progress", d?.repairs_in_progress ?? 0, "order_type=repair&status=in_progress"]];
  return (
    <>
      <Row gutter={[12, 12]} style={{ marginBottom: 12 }}>
        {cards.map(([title, value, filter, color]) => (
          <Col key={title} xs={12} md={8} xl={title === "Advances held" ? 6 : title.startsWith("Repairs") ? 4 : 3}>
            <Card size="small" loading={isLoading} hoverable onClick={() => navigate(`/products/orders?${filter}`)}><Statistic title={title} value={value} valueStyle={{ color, fontSize: 22 }} /></Card>
          </Col>))}
      </Row>
      <Card size="small" title="Open orders — nearest delivery date first"
        extra={<Space><Button size="small" icon={<ReloadOutlined />} loading={isFetching} onClick={() => refetch()}>Refresh</Button><Link to="/products/orders">All orders</Link></Space>}>
        <Table<OrderRow> rowKey="id" size="small" pagination={false} loading={isLoading} dataSource={d?.rows ?? []} scroll={{ x: "max-content" }}
          locale={{ emptyText: <Empty description="No open orders" /> }} columns={[
            { title: "Action", width: 72, render: (_v, r) => <OrderRowActions row={r} /> },
            { title: "Delivery Date", render: (_v, r) => <DeliveryCell row={r} /> },
            { title: "Order ID", render: (_v, r) => <Link to={`/products/orders/${r.id}`}>{r.order_no}</Link> },
            { title: "Customer", render: (_v, r) => <div>{r.customer_name}<div style={{ color: "#94a3b8", fontSize: 12 }}>{r.customer_mobile}</div></div> },
            { title: "Type", render: (_v, r) => <OrderTypeTag type={r.order_type} /> },
            { title: "Items", dataIndex: "summary" },
            { title: "Stage", render: (_v, r) => <OrderStatusTag status={r.status} /> },
            { title: "Tagged", align: "right", render: (_v, r) => (r.order_type === "repair" ? "—" : `${r.tagged}/${r.qty}`) },
            { title: "Balance", align: "right", render: (_v, r) => fmtMoney(r.balance) },
          ]} />
        {d && d.total_open > d.rows.length && <div style={{ marginTop: 8 }}>Showing the first {d.rows.length} of {d.total_open} open orders. <Link to="/products/orders">See all</Link></div>}
      </Card>
    </>
  );
}

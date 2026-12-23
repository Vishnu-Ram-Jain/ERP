/**
 * The Savings Scheme tab of Customer Details (Batch D): the customer's chits and one statement of what each chit
 * holds. Kept apart from the general Customer Ledger (a scheme is not a customer balance).
 */
import { Link } from "react-router-dom";
import { Alert, Empty, Space, Tag, Typography } from "antd";
import { Table } from "@/components/SortableTable";
import { SummaryStrip } from "@/components/SummaryStrip";
import { errorMessage } from "@/core/api";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";
import { g } from "@/features/reports/reportKit";
import { type ChitRow, type StatementRow, useCustomerStatement } from "./api";
import { ChitStatus } from "./ChitsPages";

const signed = (v: string, fmt: (x: string) => string) => (Number(v) === 0 ? "" : `${Number(v) > 0 ? "+" : "−"} ${fmt(String(Math.abs(Number(v))))}`);

export function CustomerSchemeTab({ customerId }: { customerId: number }) {
  const { data, isLoading, error } = useCustomerStatement(customerId);
  if (error) return <Alert type="error" showIcon message={errorMessage(error)} />;
  if (!isLoading && data && !data.chits.length) return <Empty description="No savings scheme for this customer." />;
  const weight = (data?.chits ?? []).some((c) => c.kind === "weight");
  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      <SummaryStrip items={[
        { label: "Chits", value: data?.chits.length ?? 0 }, { label: "Money received", value: fmtMoney(data?.received ?? "0") },
        { label: "Refunded", value: fmtMoney(data?.refunded ?? "0") },
        { label: "Still owed ₹", value: fmtMoney(data?.available_inr ?? "0"), tone: "gold" },
        ...(weight ? [{ label: "Still owed grams", value: g(data?.available_grams ?? "0") }] : []),
      ]} />
      <Table<ChitRow> size="small" rowKey="id" loading={isLoading} dataSource={data?.chits ?? []} pagination={false}
        columns={[
          { title: "Chit ID", render: (_, r) => <Link to={`/schemes/${r.id}`}>{r.chit_no}</Link> },
          { title: "Scheme", dataIndex: "scheme_name" }, { title: "Enrolled", render: (_, r) => fmtDate(r.enrol_date) },
          { title: "Maturity", render: (_, r) => fmtDate(r.maturity_date) },
          { title: "Dues", render: (_, r) => `${r.dues_paid} / ${r.months}` },
          { title: "Principal", align: "right", render: (_, r) => fmtMoney(r.principal) },
          { title: "Grams", align: "right", render: (_, r) => (r.grams ? g(r.grams) : "—") },
          { title: "Status", render: (_, r) => <ChitStatus row={r} /> },
          { title: "Dis. ID", dataIndex: "disb_no" },
        ]} />
      <Typography.Title level={5} style={{ margin: "8px 0 0" }}>Scheme statement</Typography.Title>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        Money is what was really received or paid out. ₹ and grams are what the customer is owed on each chit: payments, the bonus and
        offer at closure, uses on bills and orders, their returns and refunds. Not part of the Customer Ledger.
      </Typography.Text>
      <Table<StatementRow> size="small" rowKey={(r) => `${r.chit_id}-${r.document}-${r.date}-${r.description}`} loading={isLoading}
        dataSource={data?.rows ?? []} pagination={(data?.rows.length ?? 0) > 50 ? { pageSize: 50 } : false} scroll={{ x: true }}
        columns={[
          { title: "Date", render: (_, r) => fmtDate(r.date) }, { title: "Chit", dataIndex: "chit_no" },
          { title: "Document", dataIndex: "document" },
          { title: "Description", render: (_, r) => <>{r.description}{r.status && <Tag style={{ marginLeft: 6 }}>{r.status}</Tag>}</> },
          { title: "Money", align: "right", render: (_, r) => signed(r.cash, fmtMoney) },
          { title: "₹", align: "right", render: (_, r) => signed(r.inr, fmtMoney) },
          ...(weight ? [{ title: "Grams", align: "right" as const, render: (_: unknown, r: StatementRow) => signed(r.grams, g) }] : []),
          { title: "Owed ₹", align: "right", render: (_, r) => fmtMoney(r.balance_inr) },
          ...(weight ? [{ title: "Owed grams", align: "right" as const, render: (_: unknown, r: StatementRow) => g(r.balance_grams) }] : []),
        ]} />
    </Space>
  );
}

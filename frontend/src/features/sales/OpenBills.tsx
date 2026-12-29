/** What a customer still owes, bill by bill, in every branch of the shop. Any branch may collect it (ERP-DEV-099): the money is
 *  counted where it was taken; a bill of a branch that is not the person's shows only its date, number, branch and amount. */
import { useState } from "react";
import { Link } from "react-router-dom";
import { Button, Modal } from "antd";
import { WalletOutlined } from "@ant-design/icons";
import { Table } from "@/components/SortableTable";
import { useAuth } from "@/core/auth";
import { CustomerPicker, type Party } from "@/features/customers/CustomerPicker";
import { useOpenBills, type OpenBill } from "./api";
import { CollectPaymentModal } from "./CollectPaymentModal";
import { fmtDate, fmtMoney } from "./SalesListPage";

export function OpenBills({ customerId, customer }: { customerId: number; customer: string }) {
  const { can } = useAuth();
  const { data, isLoading } = useOpenBills(customerId);
  const [collecting, setCollecting] = useState<OpenBill | null>(null);
  return (
    <>
      <Table<OpenBill>
        rowKey="sale_id" size="small" loading={isLoading} pagination={false} dataSource={data ?? []}
        locale={{ emptyText: "Nothing to collect" }}
        columns={[
          { title: "Bill", render: (_v, r) => <>
            {r.can_open ? <Link to={`/sales/${r.sale_id}`}>{r.bill_no}</Link> : r.bill_no}
            <div style={{ fontSize: 12, color: "#64748b" }}>{[fmtDate(r.bill_date), r.branch_name].filter(Boolean).join(" · ")}</div>
          </> },
          { title: "Outstanding", align: "right" as const, render: (_v: unknown, r: OpenBill) => <b>{fmtMoney(r.amount_due)}</b> },
          ...(can("sale:collect") ? [{ title: "", width: 100, render: (_v: unknown, r: OpenBill) => (
            <Button size="small" type="link" icon={<WalletOutlined />} onClick={() => setCollecting(r)}>Collect</Button>) }] : []),
        ]} />
      {collecting && <CollectPaymentModal saleId={collecting.sale_id} other={collecting.can_open ? undefined : { ...collecting, customer }} open
        onClose={() => setCollecting(null)} />}
    </>
  );
}

/** For the counter: find the customer who came to pay, whatever branch made the bill. */
export function FindOpenBills({ onClose }: { onClose: () => void }) {
  const [customer, setCustomer] = useState<Party | null>(null);
  return (
    <Modal open title="Collect a bill of any branch" footer={null} onCancel={onClose} width={680}>
      <CustomerPicker value={customer} onChange={setCustomer} />
      {customer && <div style={{ marginTop: 12 }}><OpenBills customerId={customer.id} customer={`${customer.name} · ${customer.mobile}`} /></div>}
    </Modal>
  );
}

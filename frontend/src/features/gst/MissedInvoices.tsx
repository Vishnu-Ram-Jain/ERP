/** Bills saved while the GST register was switched off (owner 2026-12-27): the preview of their invoices, one button that makes
 *  them, and the record of everything that was left out. */
import { useState } from "react";
import { Alert, App, Button, Modal, Table, Tag, Tooltip } from "antd";
import dayjs from "dayjs";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { type Excluded, type MissedBill, useExcluded, useMakeInvoices, useMissedInvoices } from "./api";
import { day, money, RecordLink } from "./gstKit";
import { inParts, toMake } from "./gstRules";

const right = { align: "right" as const };

/** Every bill without a GST invoice. Those with a written explanation are listed, but not ticked. ``ifAny``: nothing is shown
 *  when no invoice is missing (after the register was switched on). */
export function MissedInvoicesModal({ ifAny, onClose }: { ifAny?: boolean; onClose: () => void }) {
  const { can } = useAuth();
  const { message } = App.useApp();
  const { data, isLoading, error } = useMissedInvoices();
  const make = useMakeInvoices();
  const [picked, setPicked] = useState<number[] | null>(null);
  const items = data?.items ?? [], chosen = picked ?? toMake(items);
  const may = can("gst:settings") && data?.register_on === true;
  async function go() {
    let made = 0;
    try {
      for (const part of inParts(chosen)) { await make.mutateAsync(part); made += part.length; }
      message.success(`${made} invoice${made === 1 ? "" : "s"} made`);
      setPicked(null);
      if (made === items.length) onClose();
    } catch (e) { message.error(`${made ? `${made} were made. ` : ""}${errorMessage(e)}`, 10); }
  }
  if (ifAny && !data?.total) return null;
  return (
    <Modal open width={980} title="Bills without a GST invoice" onCancel={onClose} footer={[<Button key="c" onClick={onClose}>{may ? "Later" : "Close"}</Button>,
      may && items.length > 0 && <Button key="m" type="primary" disabled={!chosen.length} loading={make.isPending} onClick={go}>Make {chosen.length} invoice{chosen.length === 1 ? "" : "s"}</Button>]}>
      {error ? <Alert type="error" showIcon message={errorMessage(error)} /> : <>
        <Alert type="info" showIcon style={{ marginBottom: 12 }} message={data && !data.register_on ? "Switch the GST register on first; then their invoices can be made here."
          : "Each invoice gets the number and the date of its bill. The real time of making it is kept too. No bill gets a second invoice."}
          description="Leave a bill out if its GST was already reported in Zinger, and say so in GST → Reconciliation." />
        <Table<MissedBill> size="small" rowKey="sale_id" loading={isLoading} dataSource={items} pagination={items.length > 20 ? { pageSize: 20 } : false} scroll={{ x: "max-content" }}
          locale={{ emptyText: "Every bill has its invoice" }}
          rowSelection={may ? { selectedRowKeys: chosen, onChange: (keys) => setPicked(keys as number[]), getCheckboxProps: (r) => ({ disabled: !r.can_make }), preserveSelectedRowKeys: true } : undefined}
          summary={() => data && items.length > 0 && <Table.Summary.Row><Table.Summary.Cell index={0} colSpan={may ? 4 : 3}><b>{data.total} bill{data.total === 1 ? "" : "s"}</b></Table.Summary.Cell>
            <Table.Summary.Cell index={1} align="right"><b>{money(data.taxable)}</b></Table.Summary.Cell><Table.Summary.Cell index={2} align="right"><b>{money(data.tax)}</b></Table.Summary.Cell><Table.Summary.Cell index={3} colSpan={2} /></Table.Summary.Row>}
          columns={[
            { title: "Bill", render: (_v, r) => <RecordLink type="sale" id={r.sale_id}>{r.bill_no}</RecordLink> }, { title: "Date", render: (_v, r) => day(r.bill_date) },
            { title: "Customer", dataIndex: "party_name" }, { title: "Taxable", ...right, render: (_v, r) => money(r.taxable) },
            { title: "GST", ...right, render: (_v, r) => money(r.tax) }, { title: "Total", ...right, render: (_v, r) => money(r.total) },
            { title: "Note", render: (_v, r) => <>{r.why_not && <Tag color="orange">{r.why_not}</Tag>}{r.explained && <Tag color="blue">{r.explained}</Tag>}</> },
          ]} />
      </>}
    </Modal>
  );
}

const STATE: Record<Excluded["state"], { label: string; color: string }> = {
  invoiced: { label: "Invoice made", color: "green" }, missing: { label: "No document", color: "orange" },
  explained: { label: "Explained", color: "blue" }, cancelled: { label: "Cancelled", color: "default" },
};

/** What was saved while the register was off. The record stays, also after the invoice was made. */
export function ExcludedModal({ onClose }: { onClose: () => void }) {
  const [page, setPage] = useState(1);
  const { data, isLoading, error } = useExcluded(page);
  return (
    <Modal open width={980} title="Saved while the GST register was off" footer={<Button onClick={onClose}>Close</Button>} onCancel={onClose}>
      {error ? <Alert type="error" showIcon message={errorMessage(error)} /> : (
        <Table<Excluded> size="small" rowKey={(r) => `${r.entity_type} ${r.entity_id} ${r.saved_at}`} loading={isLoading} dataSource={data?.items ?? []} scroll={{ x: "max-content" }}
          pagination={{ current: page, pageSize: 50, total: data?.total ?? 0, showSizeChanger: false, hideOnSinglePage: true, onChange: setPage }} locale={{ emptyText: "Nothing was left out" }} columns={[
            { title: "Record", render: (_v, r) => <RecordLink type={r.entity_type} id={r.entity_id}>{r.ref}</RecordLink> }, { title: "Date", render: (_v, r) => day(r.date) },
            { title: "Party", dataIndex: "party_name" }, { title: "Taxable", ...right, render: (_v, r) => (r.pure_wt != null ? `${Number(r.pure_wt).toFixed(3)} g silver` : money(r.taxable)) },
            { title: "GST", ...right, render: (_v, r) => (r.pure_wt != null ? "—" : money(r.tax)) },
            { title: "Saved", render: (_v, r) => <>{dayjs(r.saved_at).format("DD-MM-YYYY HH:mm")}<div style={{ fontSize: 12, color: "#64748b" }}>{r.saved_by}</div></> },
            { title: "Now", render: (_v, r) => <><Tooltip title={r.note || undefined}><Tag color={STATE[r.state].color}>{STATE[r.state].label}</Tag></Tooltip>{r.invoiced_at && <div style={{ fontSize: 12, color: "#64748b" }}>{dayjs(r.invoiced_at).format("DD-MM-YYYY HH:mm")}</div>}</> },
          ]} />)}
    </Modal>
  );
}

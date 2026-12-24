import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Button, Card, DatePicker, Input, Space, Tag, Typography } from "antd";
import { PlusOutlined } from "@ant-design/icons";
import type { ColumnsType } from "antd/es/table";
import dayjs from "dayjs";
import { useAuth } from "@/core/auth";
import { PAGE_SIZES } from "@/core/listState";
import { FilterField, FilterGrid } from "@/components/FilterFields";
import { ACTION_COLUMN_WIDTH, ActionHeader, RowActions } from "@/components/RowActions";
import { ServerPagedTable, type SortState, sortParams } from "@/components/SortableTable";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";
import { type Lot, type LotFilters, useLots } from "./api";
import { CancelRemainingDialog, EditTermsDialog, GenerateDialog, PrintDialog } from "./CouponDialogs";
import { FindCouponButton } from "./CouponReportPages";
import { LOT_STATUS } from "./couponRules";

type Dialog = { kind: "generate" } | { kind: "print"; id: number; remaining: number; generated?: boolean } | { kind: "edit" | "cancel"; id: number };

/** Settings -> Coupon Code (ERP-DEV-094; moved from Utility by the owner 2026-12-24): the coupon lots, with Find Coupon. */
export function CouponLotsPage() {
  const { can } = useAuth();
  const navigate = useNavigate();
  const [draft, setDraft] = useState<LotFilters>({});
  const [filters, setFilters] = useState<LotFilters>({});
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const [sort, setSort] = useState<SortState | null>(null);
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const { data, isFetching } = useLots({ ...filters, ...sortParams(sort) }, page, pageSize);
  const close = () => setDialog(null);

  const actions = (r: Lot) => {
    const left = r.counts.remaining + r.counts.waiting;
    return [
      { key: "view", label: "View", onClick: () => navigate(`/utility/coupons/lots/${r.id}`) },
      ...(can("coupon:print") && r.counts.remaining ? [{ key: "print", label: "Print", onClick: () => setDialog({ kind: "print", id: r.id, remaining: r.counts.remaining }) }] : []),
      ...(can("coupon:edit") && left ? [{ key: "edit", label: "Edit", onClick: () => setDialog({ kind: "edit", id: r.id }) }] : []),
      ...(can("coupon:cancel") && left ? [{ key: "cancel", label: "Cancel remaining", danger: true, onClick: () => setDialog({ kind: "cancel", id: r.id }) }] : []),
    ];
  };

  const columns: ColumnsType<Lot> = [
    { title: "Lot No.", dataIndex: "lot_no", width: 100, render: (_, r) => <Link to={`/utility/coupons/lots/${r.id}`}>{r.lot_no}</Link> },
    { title: "Created", dataIndex: "created_at", width: 140, render: (_, r) => dayjs(r.created_at).format("DD-MM-YYYY HH:mm") },
    { title: "Offer", key: "description", width: 200, ellipsis: true, render: (_, r) => r.terms[0]?.description },
    { title: "Quantity", dataIndex: "quantity", width: 95, align: "right" },
    { title: "Amount (₹)", key: "amount", width: 150, align: "right", render: (_, r) => (r.terms.length === 1 ? fmtMoney(r.terms[0].amount)
      : r.terms.map((t) => <div key={t.id}>{fmtMoney(t.amount)} <Typography.Text type="secondary">({t.count})</Typography.Text></div>)) },
    { title: "Printed", key: "printed", width: 90, align: "right", render: (_, r) => r.counts.printed },
    { title: "Remaining", key: "remaining", width: 105, align: "right", render: (_, r) => r.counts.remaining },
    { title: "Cancelled", key: "cancelled", width: 100, align: "right", render: (_, r) => r.counts.cancelled_printed + r.counts.cancelled_unprinted },
    { title: "Valid Until", key: "valid_until", width: 115, render: (_, r) => fmtDate(r.terms[0]?.valid_until) },
    { title: "Status", key: "status", sorter: false, width: 155, render: (_, r) => <Tag color={LOT_STATUS[r.status]?.color}>{LOT_STATUS[r.status]?.label ?? r.status}</Tag> },
    { title: "Created By", dataIndex: "created_by_name", width: 140 },
    { title: <ActionHeader />, key: "action", width: ACTION_COLUMN_WIDTH, align: "center", render: (_, r) => <RowActions items={actions(r)} /> },
  ];

  return (
    <Card>
      <Space style={{ width: "100%", justifyContent: "space-between", marginBottom: 8 }} wrap>
        <Typography.Title level={4} style={{ margin: 0 }}>Coupon Code</Typography.Title>
        <Space>
          <FindCouponButton />
          {can("coupon:generate") && <Button type="primary" icon={<PlusOutlined />} onClick={() => setDialog({ kind: "generate" })}>Generate Coupons</Button>}
        </Space>
      </Space>
      <form onSubmit={(e) => { e.preventDefault(); setFilters({ ...draft, search: draft.search?.trim() }); setPage(1); }}>
        <FilterGrid>
          <FilterField label="Search">
            <Input allowClear placeholder="Lot No., offer or note" value={draft.search ?? ""} onChange={(e) => setDraft((d) => ({ ...d, search: e.target.value }))} />
          </FilterField>
          <FilterField label="Created">
            <DatePicker.RangePicker style={{ width: "100%" }} format="DD-MM-YYYY"
              value={[draft.date_from ? dayjs(draft.date_from) : null, draft.date_to ? dayjs(draft.date_to) : null]}
              onChange={(r) => setDraft((d) => ({ ...d, date_from: r?.[0]?.format("YYYY-MM-DD") ?? "", date_to: r?.[1]?.format("YYYY-MM-DD") ?? "" }))} />
          </FilterField>
        </FilterGrid>
        <Space>
          <Button type="primary" htmlType="submit">Apply</Button>
          <Button onClick={() => { setDraft({}); setFilters({}); setPage(1); }}>Reset</Button>
        </Space>
      </form>
      <ServerPagedTable<Lot> style={{ marginTop: 12 }} rowKey="id" size="small" loading={isFetching} columns={columns} dataSource={data?.items ?? []}
        sort={sort} onSortChange={(s) => { setSort(s); setPage(1); }} page={page} pageSize={pageSize} total={data?.total ?? 0}
        onPageChange={(p, s) => { setPage(p); setPageSize(s); }} pageSizeOptions={PAGE_SIZES.map(String)} showTotal={(n) => `${n} lot(s)`}
        scroll={{ x: 1400 }} onRow={(r) => ({ onDoubleClick: () => navigate(`/utility/coupons/lots/${r.id}`) })} />
      {dialog?.kind === "generate" && <GenerateDialog onClose={close} onDone={(lot) => {
        if (can("coupon:print")) setDialog({ kind: "print", id: lot.id, remaining: lot.counts.remaining, generated: true });
        else navigate(`/utility/coupons/lots/${lot.id}`);
      }} />}
      {dialog?.kind === "print" && <PrintDialog lotId={dialog.id} remaining={dialog.remaining} generated={dialog.generated} onClose={close} />}
      {dialog?.kind === "edit" && <EditTermsDialog lotId={dialog.id} onClose={close} />}
      {dialog?.kind === "cancel" && <CancelRemainingDialog lotId={dialog.id} onClose={close} />}
    </Card>
  );
}

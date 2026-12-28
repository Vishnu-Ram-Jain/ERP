import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Alert, App, Badge, Button, Form, Input, Modal, Select, Space, Table, Tabs, Tag, Tooltip, Typography } from "antd";
import { PlusOutlined } from "@ant-design/icons";
import { DataTable, type DataColumn } from "@/components/DataTable";
import { GoldButton } from "@/components/GoldButton";
import { useMyBranches } from "@/components/BranchSelect";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { chosenBranch, startBranch } from "@/core/branch";
import { DEFAULT_PAGE_SIZE, PAGE_SIZES, useListState } from "@/core/listState";
import { InfoTip } from "@/features/gst/points";
import { fmtDate } from "@/features/sales/SalesListPage";
import { fetchTransfers, useSaveTransfer, useTransferCheck, useTransfers, useWaiting, type TransferRow } from "./api";
import { g3, STATUS, TABS, type Tab } from "./transferRules";

/** The branch this person works in now. */
export function useHere() {
  return startBranch(useMyBranches().data ?? [], chosenBranch())?.id;
}

/** The branches goods can go to or come from. */
export function useOtherBranches() {
  const here = useHere();
  return (useWaiting().data?.branches ?? []).filter((b) => b.id !== here && b.status === "open").map((b) => ({ value: b.id, label: b.name }));
}

export function TransferStatusTag({ t }: { t: Pick<TransferRow, "status" | "days" | "late"> }) {
  const s = STATUS[t.status];
  return (
    <Space size={4}>
      <Tag color={s.color} style={{ marginRight: 0 }}>{s.text}</Tag>
      {t.late && <Tag color="red">{t.days} days</Tag>}
    </Space>
  );
}

function AskForGoods({ onClose }: { onClose: () => void }) {
  const others = useOtherBranches();
  const save = useSaveTransfer();
  const { message } = App.useApp();
  const [form] = Form.useForm<{ from_branch_id: number; note: string }>();
  return (
    <Modal open title="Ask another branch for goods" okText="Send request" confirmLoading={save.isPending} onCancel={onClose} onOk={form.submit}>
      <Form form={form} layout="vertical" initialValues={{ from_branch_id: others.length === 1 ? others[0].value : undefined }}
        onFinish={async (body) => {
          try {
            await save.mutateAsync({ what: "request", body });
            message.success("Request sent");
            onClose();
          } catch (e) { message.error(errorMessage(e)); }
        }}>
        <Form.Item name="from_branch_id" label="From branch" rules={[{ required: true, message: "Choose the branch" }]}><Select options={others} /></Form.Item>
        <Form.Item name="note" label="What is needed" rules={[{ required: true, min: 3, whitespace: true, message: "Write what is needed" }]}>
          <Input.TextArea rows={3} maxLength={2000} placeholder="Example: 10 anklets of about 20 g, 5 plain rings size 14" />
        </Form.Item>
      </Form>
    </Modal>
  );
}

/** Admin: does everything sent, received and in stock add up to what was purchased? */
function CheckStock({ onClose }: { onClose: () => void }) {
  const { data, isFetching, error } = useTransferCheck(true);
  return (
    <Modal open title="Check stock of all branches" footer={<Button onClick={onClose}>Close</Button>} onCancel={onClose} width={760} loading={isFetching}>
      {error ? <Alert type="error" showIcon message={errorMessage(error)} /> : data && (data.problems.length === 0
        ? <Alert type="success" showIcon message="Everything adds up"
            description={`${data.transfers} transfers and ${data.lines} purchase lines were compared.`} />
        : <Table size="small" rowKey={(r) => `${r.check}${r.problem}${r.purchase_ref}${r.transfer_no}`} pagination={false} scroll={{ x: true, y: 400 }} dataSource={data.problems}
            columns={[{ title: "Check", dataIndex: "check" }, { title: "Transfer", dataIndex: "transfer_no" }, { title: "Purchase", dataIndex: "purchase_ref" },
              { title: "What is wrong", dataIndex: "problem" }]} />)}
    </Modal>
  );
}

/** Stock Transfer: what is to send, on the way and to receive for the branch of this tab. */
export function TransferListPage() {
  const navigate = useNavigate();
  const { can } = useAuth();
  const { data: waiting } = useWaiting();
  const [open, setOpen] = useState<"ask" | "check" | null>(null);
  const list = useListState<{ tab: Tab }>("stock-transfers", {
    query: { page: 1, pageSize: DEFAULT_PAGE_SIZE }, search: "", filters: { tab: "to_receive" }, hidden: [], filtersOpen: false });
  const { tab } = list.filters;
  const listQuery = { ...list.query, search: list.search };
  const { data, isFetching } = useTransfers(tab, listQuery);

  const columns: DataColumn<TransferRow>[] = [
    { key: "transfer_no", title: "Transfer", alwaysVisible: true, width: 170,
      render: (r) => <Link to={`/stock-transfers/${r.id}`}>{r.transfer_no ?? (r.status === "requested" ? "Request" : "Draft")}</Link>, exportValue: (r) => r.transfer_no ?? "" },
    { key: "status", title: "Status", width: 170, render: (r) => <TransferStatusTag t={r} />, exportValue: (r) => STATUS[r.status].text },
    { key: "transfer_date", title: "Sent on", width: 110, render: (r) => fmtDate(r.transfer_date), excel: { kind: "date", value: (r) => r.transfer_date } },
    { key: "from_branch", title: "From", dataIndex: "from_branch", render: (r) => r.from_branch },
    { key: "to_branch", title: "To", dataIndex: "to_branch", render: (r) => r.to_branch },
    { key: "pieces", title: "Pieces", align: "right", width: 90, render: (r) => r.pieces, excel: { kind: "int" } },
    { key: "gross_wt", title: "Gross Wt (g)", align: "right", width: 120, render: (r) => g3(r.gross_wt), excel: { kind: "weight" } },
    { key: "left", title: "Still on the way", align: "right", width: 170, sorter: false,
      render: (r) => (r.left_pcs || Number(r.left_wt) ? `${r.left_pcs} pcs, ${g3(r.left_wt)} g` : "—") },
    { key: "request_note", title: "Request", sorter: false, render: (r) => r.request_note || "—", exportValue: (r) => r.request_note },
  ];

  return (
    <div>
      <Space style={{ width: "100%", justifyContent: "space-between", marginBottom: 8 }} wrap>
        <Typography.Title level={4} style={{ margin: 0 }}>
          Stock Transfer <InfoTip text="Goods stay in the stock of the sending branch, marked On the way, until the other branch has counted them. Their cost, purchase and dealer never change." />
        </Typography.Title>
        <Space wrap>
          {can("stock_transfer:settle") && <Button onClick={() => setOpen("check")}>Check stock</Button>}
          {can("stock_transfer:request") && <Button onClick={() => setOpen("ask")}>Ask for goods</Button>}
          {can("stock_transfer:dispatch") && <GoldButton icon={<PlusOutlined />} onClick={() => navigate("/stock-transfers/new")}>New Transfer</GoldButton>}
        </Space>
      </Space>
      {Boolean(waiting?.late) && <Alert type="warning" showIcon style={{ marginBottom: 8 }} message={`${waiting!.late} transfer(s) are on the way for too long.`} />}
      <Tabs activeKey={tab} onChange={(k) => list.applyFilters({ tab: k as Tab })}
        items={TABS.map((x) => ({ key: x.key, label: (
          <Tooltip title={x.tip}><Badge size="small" offset={[10, 0]} count={x.key === "all" ? 0 : waiting?.[x.key]}>{x.label}</Badge></Tooltip>) }))} />
      <DataTable<TransferRow> rowKey="id" columns={columns} data={data?.items ?? []} loading={isFetching} total={data?.total ?? 0}
        query={list.query} onQueryChange={list.setQuery} search={list.search} onSearchChange={list.setSearch}
        searchPlaceholder="Transfer, Tag Number, Purchase ID or item" pageSizes={PAGE_SIZES} hiddenColumns={list.hidden} onHiddenColumnsChange={list.setHidden}
        exportName="stock-transfers" excel={{
          module: "Stock Transfers",
          fetchAll: async (onProgress) => {
            const { fetchAllRows } = await import("@/core/listExport");
            return fetchAllRows((page, pageSize) => fetchTransfers(tab, { ...listQuery, page, pageSize }), (r) => r.id, { onProgress });
          },
        }} />
      {open === "ask" && <AskForGoods onClose={() => setOpen(null)} />}
      {open === "check" && <CheckStock onClose={() => setOpen(null)} />}
    </div>
  );
}

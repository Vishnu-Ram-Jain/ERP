import { useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  Alert, App, Button, Card, Col, DatePicker, Descriptions, Drawer, Dropdown, Form, Input, InputNumber, Modal, Row, Select,
  Space, Tag, Timeline, Typography, Upload,
} from "antd";
import { ServerPagedTable, type SortState, Table, sortParams } from "@/components/SortableTable";
import { ACTION_COLUMN_WIDTH, ActionHeader, RowActions } from "@/components/RowActions";
import { DeleteOutlined, DownloadOutlined, FilePdfOutlined, PaperClipOutlined, PlusOutlined } from "@ant-design/icons";
import { useQueryClient } from "@tanstack/react-query";
import type { ColumnsType } from "antd/es/table";
import dayjs, { type Dayjs } from "dayjs";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { FilterField, FilterGrid } from "@/components/FilterFields";
import { SummaryStrip } from "@/components/SummaryStrip";
import { type ExportColumn, ExportError, exportFileName, fetchAllRows, saveFile, workbookBytes } from "@/core/listExport";
import { exportDoc } from "@/core/printDocument";
import { openPrintWindow } from "@/core/printWindow";
import { downloadProtectedFile } from "@/core/protectedFiles";
import { PAGE_SIZES } from "@/core/listState";
import { newIdempotencyKey } from "@/features/inventory/api";
import { serverFieldErrors } from "@/features/inventory/nonTagValidation";
import { useRegisterState } from "@/features/gst/api";
import { CreditCard } from "@/features/gst/CreditCard";
import { type BillErrors, billBody, billForm, billProblems, billServerErrors, type GstBill } from "@/features/gst/creditRules";
import { GstBillFields, SavedBillText } from "@/features/gst/GstBillFields";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";
import {
  type Expense, type ExpenseBody, type ExpenseDetail, type ExpenseFilters, fetchExpense, fetchExpenses, receiptUrl, useCancelExpense,
  useCategories, useCreateExpense, useExpense, useExpenses, useSubcategories, useUpdateExpense, useUploadReceipt,
} from "./api";
import { EXPENSE_MODES, MAX_PAYMENTS, type PaymentRow, checkExpense, fillFor, nextMode, reasonError } from "./expenseRules";

const today = () => dayjs().format("YYYY-MM-DD");
const STATUS_COLOR: Record<string, string> = { active: "green", cancelled: "default" };

const EXPORT: ExportColumn<Expense>[] = [
  { key: "entered", title: "Date Entered", kind: "datetime", value: (r) => r.created_at },
  { key: "date", title: "Expense Date", kind: "date", value: (r) => r.expense_date },
  { key: "no", title: "Expense No", kind: "text", value: (r) => r.expense_no },
  { key: "cat", title: "Category", kind: "text", value: (r) => r.category.name },
  { key: "sub", title: "Subcategory", kind: "text", value: (r) => r.subcategory?.name ?? "" },
  { key: "paid_to", title: "Paid To", kind: "text", value: (r) => r.paid_to },
  { key: "desc", title: "Description", kind: "text", value: (r) => r.description },
  { key: "bill", title: "Supplier Bill No", kind: "text", value: (r) => r.bill_no },
  { key: "modes", title: "Payment Modes", kind: "text", value: (r) => r.modes },
  { key: "amount", title: "Amount", kind: "money", value: (r) => r.amount },
  { key: "status", title: "Status", kind: "text", value: (r) => (r.status === "active" ? "Active" : "Cancelled") },
  { key: "by", title: "Entered By", kind: "text", value: (r) => r.created_by_name },
];

/** Expenses -> Expenses (owner 2026-12-18): operating expenses of the shop, fully paid when
 * entered. Purchases, Dealer Transactions and customer refunds are never entered here. */
export function ExpensesPage() {
  const { can } = useAuth();
  const { message } = App.useApp();
  // The Expense Report drills down here with its period and category in the address.
  const [params] = useSearchParams();
  const initial = useMemo<ExpenseFilters>(() => {
    const f: ExpenseFilters = { status: "active" };
    for (const k of ["date_from", "date_to", "search", "mode"] as const) if (params.get(k)) f[k] = params.get(k)!;
    for (const k of ["category_id", "subcategory_id"] as const) if (Number(params.get(k)) > 0) f[k] = Number(params.get(k));
    return f;
  }, [params]);
  const [draft, setDraft] = useState<ExpenseFilters>(initial);
  const [filters, setFilters] = useState<ExpenseFilters>(initial);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const [sort, setSort] = useState<SortState | null>(null);
  // The list, its Excel and its PDF ask the server for the same filtered, sorted rows.
  const query: ExpenseFilters = { ...filters, ...sortParams(sort) };
  const { data, isFetching } = useExpenses(query, page, pageSize);
  const { data: cats } = useCategories();
  const { data: subs } = useSubcategories();
  const [form, setForm] = useState<ExpenseDetail | "new" | null>(null);
  const [viewing, setViewing] = useState<number | null>(null);
  const [cancelling, setCancelling] = useState<Expense | null>(null);
  const [exporting, setExporting] = useState(false);
  const qc = useQueryClient();

  // Row actions (owner 2026-12-20): View, Edit and Cancel from an Action menu on each expense.
  async function editRow(r: Expense) {
    try {
      setForm(await qc.fetchQuery({ queryKey: ["expense", r.id], queryFn: () => fetchExpense(r.id) }));
    } catch (e) {
      message.error(errorMessage(e, "Could not open the expense."));
    }
  }
  const rowActions = (r: Expense) => [
    { key: "view", label: "View", onClick: () => setViewing(r.id) },
    ...(r.status === "active" && can("expense:edit") ? [{ key: "edit", label: "Edit", onClick: () => editRow(r) }] : []),
    ...(r.status === "active" && can("expense:cancel") ? [{ key: "cancel", label: "Cancel expense", danger: true, onClick: () => setCancelling(r) }] : []),
  ];

  const subOptions = (subs ?? []).filter((s) => !draft.category_id || s.category.id === draft.category_id)
    .map((s) => ({ value: s.id, label: draft.category_id ? s.name : `${s.category.name} / ${s.name}` }));
  const rangeBad = !!(draft.date_from && draft.date_to && draft.date_from > draft.date_to);

  function apply() {
    if (rangeBad) return;
    setFilters({ ...draft, search: draft.search?.trim() });
    setPage(1);
  }

  async function pdf(type: "Page" | "All") {
    const win = openPrintWindow("pdf");
    setExporting(true);
    try {
      const rows = type === "Page" ? data?.items ?? []
        : await fetchAllRows((p, s) => fetchExpenses(query, p, s), (r) => r.id);
      const period = filters.date_from || filters.date_to
        ? `Expense date ${filters.date_from ? fmtDate(filters.date_from) : "…"} to ${filters.date_to ? fmtDate(filters.date_to) : "…"}` : undefined;
      await win.show(exportDoc("Expenses", period, EXPORT, rows));
    } catch (e) {
      win.close();
      message.error(e instanceof ExportError ? e.message : errorMessage(e, "Could not prepare the PDF."));
    } finally {
      setExporting(false);
    }
  }

  async function download(type: "Page" | "All") {
    setExporting(true);
    try {
      const rows = type === "Page" ? data?.items ?? []
        : await fetchAllRows((p, s) => fetchExpenses(query, p, s), (r) => r.id);
      saveFile(workbookBytes("Expenses", EXPORT, rows), exportFileName("Expenses", type));
    } catch (e) {
      message.error(e instanceof ExportError ? e.message : errorMessage(e, "Could not download."));
    } finally {
      setExporting(false);
    }
  }

  const columns: ColumnsType<Expense> = [
    // Date Entered first (owner 2026-12-20): when the expense was recorded; Expense Date is the day it was incurred.
    { title: "Date Entered", width: 140, dataIndex: "created_at", render: (_, r) => dayjs(r.created_at).format("DD-MM-YYYY HH:mm") },
    { title: "Expense Date", width: 115, dataIndex: "expense_date", render: (_, r) => fmtDate(r.expense_date) },
    { title: "Expense No", width: 140, dataIndex: "expense_no", render: (_, r) => <a onClick={() => setViewing(r.id)}>{r.expense_no}</a> },
    { title: "Category", key: "category", width: 200, render: (_, r) => [r.category.name, r.subcategory?.name].filter(Boolean).join(" / ") },
    { title: "Paid To", width: 150, dataIndex: "paid_to" },
    { title: "Description", width: 220, dataIndex: "description", ellipsis: true },
    { title: "Bill No", dataIndex: "bill_no", width: 110 },
    { title: "Payment", dataIndex: "modes", width: 150 },
    { title: "Amount", align: "right", width: 120, dataIndex: "amount", render: (_, r) => <b>{fmtMoney(r.amount)}</b> },
    { title: "", width: 34, render: (_, r) => (r.has_attachment ? <PaperClipOutlined title="Receipt attached" /> : null) },
    { title: "Status", key: "status", width: 100, render: (_, r) => <Tag color={STATUS_COLOR[r.status]}>{r.status === "active" ? "Active" : "Cancelled"}</Tag> },
    { title: "Entered By", width: 130, dataIndex: "created_by_name" },
    { title: <ActionHeader />, key: "action", width: ACTION_COLUMN_WIDTH, align: "center", fixed: "left",
      render: (_, r) => <RowActions items={rowActions(r)} /> },
  ];
  const t = data?.totals;

  return (
    <Card>
      <Space style={{ width: "100%", justifyContent: "space-between", marginBottom: 8 }} wrap>
        <Typography.Title level={4} style={{ margin: 0 }}>Expenses</Typography.Title>
        <Space>
          <Dropdown menu={{ items: [{ key: "Page", label: "Download Page" }, { key: "All", label: "Download All" }],
            onClick: ({ key }) => download(key as "Page" | "All") }}>
            <Button icon={<DownloadOutlined />} loading={exporting}>Excel</Button>
          </Dropdown>
          <Dropdown menu={{ items: [{ key: "Page", label: "PDF of this page" }, { key: "All", label: "PDF of all rows" }],
            onClick: ({ key }) => void pdf(key as "Page" | "All") }}>
            <Button icon={<FilePdfOutlined />} loading={exporting}>PDF</Button>
          </Dropdown>
          {can("expense:create") && <Button type="primary" icon={<PlusOutlined />} onClick={() => setForm("new")}>Add Expense</Button>}
        </Space>
      </Space>
      <form onSubmit={(e) => { e.preventDefault(); apply(); }}>
        <FilterGrid>
          <FilterField label="Date range">
            <DatePicker.RangePicker style={{ width: "100%" }} format="DD-MM-YYYY" status={rangeBad ? "error" : undefined}
              value={[draft.date_from ? dayjs(draft.date_from) : null, draft.date_to ? dayjs(draft.date_to) : null]}
              onChange={(r) => setDraft((d) => ({ ...d, date_from: r?.[0]?.format("YYYY-MM-DD") ?? "", date_to: r?.[1]?.format("YYYY-MM-DD") ?? "" }))} />
          </FilterField>
          <FilterField label="Category">
            <Select allowClear style={{ width: "100%" }} placeholder="All" showSearch optionFilterProp="label"
              value={draft.category_id || undefined} options={(cats ?? []).map((c) => ({ value: c.id, label: c.name }))}
              onChange={(v) => setDraft((d) => ({ ...d, category_id: v ?? "", subcategory_id: "" }))} />
          </FilterField>
          <FilterField label="Subcategory">
            <Select allowClear style={{ width: "100%" }} placeholder="All" showSearch optionFilterProp="label"
              value={draft.subcategory_id || undefined} options={subOptions}
              onChange={(v) => setDraft((d) => ({ ...d, subcategory_id: v ?? "" }))} />
          </FilterField>
          <FilterField label="Payment mode">
            <Select allowClear style={{ width: "100%" }} placeholder="All" value={draft.mode || undefined}
              options={EXPENSE_MODES.map((m) => ({ value: m, label: m }))} onChange={(v) => setDraft((d) => ({ ...d, mode: v ?? "" }))} />
          </FilterField>
          <FilterField label="Status">
            <Select style={{ width: "100%" }} value={draft.status ?? ""} onChange={(v) => setDraft((d) => ({ ...d, status: v }))}
              options={[{ value: "active", label: "Active" }, { value: "cancelled", label: "Cancelled" }, { value: "", label: "All" }]} />
          </FilterField>
          <FilterField label="Search">
            <Input allowClear placeholder="Expense ID / No, Paid To, description, bill no" value={draft.search ?? ""}
              onChange={(e) => setDraft((d) => ({ ...d, search: e.target.value }))} />
          </FilterField>
        </FilterGrid>
        <Space style={{ marginBottom: 4 }}>
          <Button type="primary" htmlType="submit" disabled={rangeBad}>Apply</Button>
          <Button onClick={() => { setDraft({ status: "active" }); setFilters({ status: "active" }); setPage(1); }}>Reset</Button>
          {rangeBad && <Typography.Text type="danger">From date must be on or before To date.</Typography.Text>}
        </Space>
      </form>
      <SummaryStrip title="Totals (active)" items={[
        { label: "Expenses", value: t?.count ?? 0 },
        { label: "Amount", value: fmtMoney(t?.amount ?? "0"), tone: "emerald" },
        ...(t?.by_mode ?? []).map((m) => ({ label: m.mode, value: fmtMoney(m.amount) })),
      ]} />
      <ServerPagedTable<Expense>
        style={{ marginTop: 12 }}
        rowKey="id"
        sort={sort} onSortChange={(s) => { setSort(s); setPage(1); }}
        page={page} pageSize={pageSize} total={data?.total ?? 0}
        onPageChange={(p, s) => { setPage(p); setPageSize(s); }} pageSizeOptions={PAGE_SIZES.map(String)}
        showTotal={(n) => `${n} expense(s)`}
        size="small"
        loading={isFetching}
        columns={columns}
        dataSource={data?.items ?? []}
        scroll={{ x: 1450 }}
        onRow={(r) => ({ onDoubleClick: () => setViewing(r.id) })}
      />
      {form && <ExpenseFormModal expense={form === "new" ? null : form} onClose={() => setForm(null)}
        onSaved={(id) => { setForm(null); setViewing(id); }} />}
      {viewing && <ExpenseDrawer id={viewing} onClose={() => setViewing(null)} onEdit={(e) => setForm(e)} />}
      {cancelling && <CancelModal expense={cancelling} onClose={() => setCancelling(null)} />}
    </Card>
  );
}

interface FormValues {
  expense_date: Dayjs;
  category_id: number;
  subcategory_id?: number;
  amount: number | null;
  paid_to: string;
  bill_no: string;
  description: string;
  reason?: string;
}

function ExpenseFormModal({ expense, onClose, onSaved }: {
  expense: ExpenseDetail | null; onClose: () => void; onSaved: (id: number) => void;
}) {
  const { message, modal } = App.useApp();
  const create = useCreateExpense();
  const update = useUpdateExpense();
  const upload = useUploadReceipt();
  const { data: cats } = useCategories();
  const { data: subs } = useSubcategories();
  const [form] = Form.useForm<FormValues>();
  const categoryId = Form.useWatch("category_id", form);
  const amount = Form.useWatch("amount", form);
  const date = Form.useWatch("expense_date", form);
  const [payments, setPayments] = useState<PaymentRow[]>(
    expense ? expense.payments.map((p) => ({ mode: p.mode, amount: p.amount, reference: p.reference })) : [{ mode: "Cash", amount: "", reference: "" }]);
  const [file, setFile] = useState<File | null>(null);
  const [tried, setTried] = useState(false);
  const keyRef = useRef<string>(newIdempotencyKey());
  const paidTo = Form.useWatch("paid_to", form), billNo = Form.useWatch("bill_no", form);
  const saved = expense?.gst_bill ?? null;
  const [bill, setBill] = useState<GstBill | null>(saved ? billForm(saved) : null);
  const [billServer, setBillServer] = useState<BillErrors>({});
  const entryDate = date ? date.format("YYYY-MM-DD") : "";
  const shopState = useRegisterState(entryDate || undefined).data?.shop_state ?? "";
  const billErrors = bill && !saved?.locked ? billProblems(bill, shopState, String(amount ?? "0"), today()) : {};

  const check = checkExpense(amount ?? "", payments, date ? date.format("YYYY-MM-DD") : "", today());
  // Inactive entries stay selectable only on the expense that already uses them.
  const catOptions = (cats ?? []).filter((c) => c.is_active || c.id === expense?.category.id).map((c) => ({ value: c.id, label: c.name }));
  const subOptions = (subs ?? []).filter((s) => s.category.id === categoryId && (s.is_active || s.id === expense?.subcategory?.id))
    .map((s) => ({ value: s.id, label: s.name }));
  const setRow = (i: number, patch: Partial<PaymentRow>) => setPayments((rows) => rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));

  async function submit() {
    setTried(true);
    const v = await form.validateFields();
    setBillServer({});
    if (!check.ok || Object.keys(billErrors).length) return;
    const body: ExpenseBody = {
      expense_date: v.expense_date.format("YYYY-MM-DD"), category_id: v.category_id, subcategory_id: v.subcategory_id ?? null,
      amount: String(v.amount), paid_to: (v.paid_to ?? "").trim(), description: (v.description ?? "").trim(), bill_no: (v.bill_no ?? "").trim(),
      payments: payments.map((p) => ({ mode: p.mode, amount: String(p.amount), reference: (p.reference ?? "").trim() })),
      ...(saved?.locked ? {} : { gst_bill: bill ? billBody(bill) : null }),
    };
    try {
      const saved = expense
        ? await update.mutateAsync({ id: expense.id, body: { ...body, version: expense.version, reason: (v.reason ?? "").trim() } })
        : await create.mutateAsync({ body, key: keyRef.current });
      if (file) {
        try {
          await upload.mutateAsync({ id: saved.id, file });
        } catch (e) {
          modal.warning({ title: `${saved.expense_no} was saved, but the receipt was not`,
            content: `${errorMessage(e, "The receipt could not be uploaded.")} Open the expense and attach it again.` });
        }
      }
      message.success(`${saved.expense_no} ${expense ? "updated" : "saved"}.`);
      onSaved(saved.id);
    } catch (e) {
      setBillServer(billServerErrors(serverFieldErrors(e)));
      message.error(errorMessage(e, "Could not save the expense."));
    }
  }

  return (
    <Modal open width={760} title={expense ? `Edit ${expense.expense_no}` : "Add Expense"} onCancel={onClose} onOk={submit}
      okText={expense ? "Save changes" : "Save expense"} okButtonProps={{ loading: create.isPending || update.isPending || upload.isPending }}
      destroyOnClose maskClosable={false}>
      <Form form={form} layout="vertical" initialValues={expense ? {
        expense_date: dayjs(expense.expense_date), category_id: expense.category.id, subcategory_id: expense.subcategory?.id,
        amount: Number(expense.amount), paid_to: expense.paid_to, bill_no: expense.bill_no, description: expense.description,
      } : { expense_date: dayjs(), paid_to: "", bill_no: "", description: "" }}>
        <Row gutter={12}>
          <Col xs={24} sm={8}>
            <Form.Item name="expense_date" label="Expense Date" rules={[{ required: true, message: "Choose the date." }]}
              validateStatus={check.errors.expense_date ? "error" : undefined} help={check.errors.expense_date}>
              <DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" disabledDate={(d) => d.isAfter(dayjs(), "day")} />
            </Form.Item>
          </Col>
          <Col xs={24} sm={8}>
            <Form.Item name="category_id" label="Category" rules={[{ required: true, message: "Choose the category." }]}>
              <Select showSearch optionFilterProp="label" options={catOptions} onChange={() => form.setFieldValue("subcategory_id", undefined)} />
            </Form.Item>
          </Col>
          <Col xs={24} sm={8}>
            <Form.Item name="subcategory_id" label="Subcategory" rules={[{ required: true, message: "Choose the subcategory." }]}>
              <Select showSearch optionFilterProp="label" options={subOptions} disabled={!categoryId} />
            </Form.Item>
          </Col>
          <Col xs={24} sm={8}>
            <Form.Item name="amount" label="Amount" rules={[{ required: true, message: "Enter the amount." }]}
              validateStatus={tried && check.errors.amount ? "error" : undefined} help={tried ? check.errors.amount : undefined}>
              <InputNumber style={{ width: "100%" }} min={0} precision={2} prefix="₹"
                onChange={(v) => { if (payments.length === 1) setRow(0, { amount: v == null ? "" : String(v) }); }} />
            </Form.Item>
          </Col>
          <Col xs={24} sm={8}>
            <Form.Item name="paid_to" label="Paid To"><Input maxLength={150} /></Form.Item>
          </Col>
          <Col xs={24} sm={8}>
            <Form.Item name="bill_no" label="Supplier Bill No"><Input maxLength={60} /></Form.Item>
          </Col>
          <Col span={24}>
            <Form.Item name="description" label="Description"><Input.TextArea rows={2} maxLength={1000} /></Form.Item>
          </Col>
        </Row>
        <GstBillFields value={bill} onChange={(b) => { setBill(b); setBillServer({}); }} errors={{ ...(tried ? billErrors : {}), ...billServer }} reverseCharge entryDate={entryDate} saved={saved}
          start={{ supplier_name: paidTo ?? "", invoice_no: billNo ?? "", invoice_date: entryDate || null,
            taxable: amount ? (Math.round((Number(amount) * 10000) / 118) / 100).toFixed(2) : "" }} />
        <Typography.Text strong>Payment</Typography.Text>
        <Table<PaymentRow & { i: number }>
          size="small" pagination={false} rowKey="i" style={{ margin: "6px 0" }}
          dataSource={payments.map((p, i) => ({ ...p, i }))}
          columns={[
            { title: "Mode", width: 170, render: (_, r) => (
              <Select style={{ width: "100%" }} value={r.mode || undefined} onChange={(m) => setRow(r.i, { mode: m })}
                options={EXPENSE_MODES.map((m) => ({ value: m, label: m, disabled: payments.some((p, j) => j !== r.i && p.mode === m) }))} />
            ) },
            { title: "Amount", width: 170, render: (_, r) => (
              <InputNumber style={{ width: "100%" }} min={0} precision={2} value={r.amount === "" || r.amount == null ? null : Number(r.amount)}
                onChange={(v) => setRow(r.i, { amount: v == null ? "" : String(v) })}
                onFocus={() => { if (r.amount === "" || r.amount == null) setRow(r.i, { amount: fillFor(amount ?? "", payments, r.i) }); }} />
            ) },
            { title: "Reference (UTR / cheque / card)", render: (_, r) => (
              <Input maxLength={60} value={r.reference} onChange={(e) => setRow(r.i, { reference: e.target.value })} />
            ) },
            { title: "", width: 40, render: (_, r) => payments.length > 1 && (
              <Button type="text" danger icon={<DeleteOutlined />} onClick={() => setPayments((rows) => rows.filter((_, j) => j !== r.i))} />
            ) },
          ]}
        />
        <Space style={{ justifyContent: "space-between", width: "100%" }} wrap>
          <Button size="small" icon={<PlusOutlined />} disabled={payments.length >= MAX_PAYMENTS}
            onClick={() => setPayments((rows) => [...rows, { mode: nextMode(rows), amount: fillFor(amount ?? "", [...rows, { mode: "", amount: "" }], rows.length), reference: "" }])}>
            Add payment mode
          </Button>
          <Typography.Text>Paid {fmtMoney(check.paid)} · Remaining <b style={{ color: Number(check.remaining) === 0 ? undefined : "#cf1322" }}>{fmtMoney(check.remaining)}</b></Typography.Text>
        </Space>
        {tried && check.errors.payments && <Alert style={{ marginTop: 8 }} type="error" showIcon message={check.errors.payments} />}
        {!expense && (
          <div style={{ marginTop: 12 }}>
            <Upload accept="image/jpeg,image/png,image/webp,application/pdf" maxCount={1} beforeUpload={(f) => { setFile(f); return false; }}
              onRemove={() => setFile(null)} fileList={file ? [{ uid: "1", name: file.name, status: "done" }] : []}>
              <Button icon={<PaperClipOutlined />}>Attach receipt (photo or PDF)</Button>
            </Upload>
          </div>
        )}
        {expense && (
          <Form.Item style={{ marginTop: 12 }} name="reason" label="Reason for the change"
            rules={[{ validator: (_, v) => (reasonError(v) ? Promise.reject(new Error(reasonError(v)!)) : Promise.resolve()) }]}>
            <Input maxLength={255} />
          </Form.Item>
        )}
      </Form>
    </Modal>
  );
}

const ACTION_LABEL: Record<string, string> = { create: "Created", update: "Edited", cancel: "Cancelled", attachment: "Receipt attached" };

function ExpenseDrawer({ id, onClose, onEdit }: { id: number; onClose: () => void; onEdit: (e: ExpenseDetail) => void }) {
  const { can } = useAuth();
  const { message } = App.useApp();
  const { data: e, isFetching } = useExpense(id);
  const upload = useUploadReceipt();
  const [cancelling, setCancelling] = useState(false);
  const [replacing, setReplacing] = useState<File | null>(null);
  const [reason, setReason] = useState("");
  const active = e?.status === "active";
  const history = useMemo(() => [...(e?.history ?? [])].reverse(), [e]);

  async function attach(file: File, why = "") {
    if (!e) return;
    try {
      await upload.mutateAsync({ id: e.id, file, reason: why.trim() });
      message.success(why ? "Receipt replaced." : "Receipt attached.");
      setReplacing(null);
      setReason("");
    } catch (err) {
      message.error(errorMessage(err, "Could not attach the receipt."));
    }
  }

  return (
    <Drawer open width={640} onClose={onClose} title={e ? `${e.expense_no}` : "Expense"} loading={isFetching && !e}
      extra={e && active && (
        <Space>
          {can("expense:edit") && <Button onClick={() => onEdit(e)}>Edit</Button>}
          {can("expense:cancel") && <Button danger onClick={() => setCancelling(true)}>Cancel expense</Button>}
        </Space>
      )}>
      {e && (
        <Space direction="vertical" style={{ width: "100%" }} size="middle">
          {!active && <Alert type="warning" showIcon message={`Cancelled ${e.cancelled_at ? dayjs(e.cancelled_at).format("DD-MM-YYYY HH:mm") : ""}`}
            description={`Reason: ${e.cancel_reason}. A cancelled expense is kept as history and counts in no total.`} />}
          <Descriptions size="small" column={2} bordered>
            <Descriptions.Item label="Expense Date">{fmtDate(e.expense_date)}</Descriptions.Item>
            <Descriptions.Item label="Amount"><b>{fmtMoney(e.amount)}</b></Descriptions.Item>
            <Descriptions.Item label="Category">{e.category.name}</Descriptions.Item>
            <Descriptions.Item label="Subcategory">{e.subcategory?.name ?? "—"}</Descriptions.Item>
            <Descriptions.Item label="Paid To">{e.paid_to || "—"}</Descriptions.Item>
            <Descriptions.Item label="Supplier Bill No">{e.bill_no || "—"}</Descriptions.Item>
            <Descriptions.Item label="Description" span={2}>{e.description || "—"}</Descriptions.Item>
            {e.gst_bill && <Descriptions.Item label="GST bill" span={2}><SavedBillText b={e.gst_bill} /></Descriptions.Item>}
            <Descriptions.Item label="Entered by">{e.created_by_name}</Descriptions.Item>
            <Descriptions.Item label="Version">{e.version}</Descriptions.Item>
          </Descriptions>
          {e.gst_bill && <CreditCard source="bill" id={e.gst_bill.id} />}
          <Table size="small" pagination={false} rowKey="mode" dataSource={e.payments}
            columns={[{ title: "Payment mode", dataIndex: "mode" }, { title: "Reference", dataIndex: "reference" },
              { title: "Amount", align: "right", render: (_, p) => fmtMoney(p.amount) }]} />
          <Space>
            {e.has_attachment && (
              <Button icon={<DownloadOutlined />} onClick={() => downloadProtectedFile(receiptUrl(e.id), `${e.expense_no}-receipt`)
                .catch((err) => message.error(errorMessage(err, "Could not open the receipt.")))}>Receipt</Button>
            )}
            {active && (can("expense:create") || can("expense:edit")) && (
              <Upload accept="image/jpeg,image/png,image/webp,application/pdf" showUploadList={false}
                beforeUpload={(f) => { if (e.has_attachment) setReplacing(f); else attach(f); return false; }}>
                <Button icon={<PaperClipOutlined />} loading={upload.isPending}>{e.has_attachment ? "Replace receipt" : "Attach receipt"}</Button>
              </Upload>
            )}
          </Space>
          <div>
            <Typography.Text strong>History</Typography.Text>
            <Timeline style={{ marginTop: 10 }} items={history.map((h) => ({
              children: (
                <div>
                  <b>{ACTION_LABEL[h.action] ?? h.action}</b> · {dayjs(h.at).format("DD-MM-YYYY HH:mm")} · {h.by}
                  {h.reason && <div>Reason: {h.reason}</div>}
                  {h.action === "update" && h.before && h.after && <ChangeList before={h.before} after={h.after} />}
                </div>
              ),
            }))} />
          </div>
        </Space>
      )}
      {e && cancelling && <CancelModal expense={e} onClose={() => setCancelling(false)} />}
      {replacing && (
        <Modal open title="Replace receipt" onCancel={() => setReplacing(null)} okText="Replace"
          okButtonProps={{ disabled: !!reasonError(reason), loading: upload.isPending }} onOk={() => attach(replacing, reason)}>
          <Typography.Paragraph>The earlier receipt is kept in the history. New file: {replacing.name}</Typography.Paragraph>
          <Input autoFocus maxLength={255} placeholder="Reason (at least 5 characters)" value={reason} onChange={(ev) => setReason(ev.target.value)} />
        </Modal>
      )}
    </Drawer>
  );
}

const FIELD_LABEL: Record<string, string> = {
  expense_date: "Expense Date", category_id: "Category", subcategory_id: "Subcategory", amount: "Amount", paid_to: "Paid To",
  description: "Description", bill_no: "Bill No", payments: "Payment",
};

const show = (k: string, v: unknown) => (k === "payments" && Array.isArray(v)
  ? v.map((p: { mode: string; amount: string }) => `${p.mode} ${p.amount}`).join(", ") : String(v ?? "") || "—");

function ChangeList({ before, after }: { before: Record<string, unknown>; after: Record<string, unknown> }) {
  const keys = Object.keys(FIELD_LABEL).filter((k) => JSON.stringify(before[k]) !== JSON.stringify(after[k]));
  return (
    <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>
      {keys.map((k) => <li key={k}>{FIELD_LABEL[k]}: {show(k, before[k])} → {show(k, after[k])}</li>)}
    </ul>
  );
}

function CancelModal({ expense, onClose }: { expense: Pick<Expense, "id" | "version" | "expense_no" | "amount">; onClose: () => void }) {
  const { message } = App.useApp();
  const cancel = useCancelExpense();
  const [form] = Form.useForm<{ reason: string }>();
  async function save() {
    const { reason } = await form.validateFields();
    try {
      await cancel.mutateAsync({ id: expense.id, version: expense.version, reason: reason.trim() });
      message.success(`${expense.expense_no} cancelled.`);
      onClose();
    } catch (e) {
      message.error(errorMessage(e, "Could not cancel."));
    }
  }
  return (
    <Modal open title={`Cancel ${expense.expense_no}`} onCancel={onClose} onOk={save} okText="Cancel expense"
      okButtonProps={{ danger: true, loading: cancel.isPending }}>
      <Typography.Paragraph>
        {fmtMoney(expense.amount)} will be taken out of the expense totals and reports. The expense is kept as history.
      </Typography.Paragraph>
      <Form form={form} layout="vertical">
        <Form.Item name="reason" label="Reason"
          rules={[{ validator: (_, v) => (reasonError(v) ? Promise.reject(new Error(reasonError(v)!)) : Promise.resolve()) }]}>
          <Input.TextArea rows={2} maxLength={255} />
        </Form.Item>
      </Form>
    </Modal>
  );
}

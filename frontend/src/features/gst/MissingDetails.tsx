import { useState } from "react";
import { App, Card, Collapse, Form, Input, Modal, Select, Table, Tag, Typography } from "antd";
import { Link } from "react-router-dom";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { useImports, useSetImportStatus, type ImportRecord, type MissingDetails, type MissingList } from "./api";
import { ddmmyyyy, IMPORT_STATUS } from "./gstRules";

const DOC: Record<string, string> = { sale: "Bill", purchase: "Purchase", purchase_return: "Purchase Return", credit_note: "Credit note", debit_note: "Debit note" };

/** GST → Overview: the GST details still to be completed. They are listed only: nothing here blocks a bill or a purchase. */
export function MissingDetailsCard({ missing }: { missing: MissingDetails }) {
  const edit = useAuth().can("gst:settings");
  const imports = useImports(missing.imports.total > 0);
  const [open, setOpen] = useState<ImportRecord | null>(null);
  const lists = [["Dealers", missing.dealers, (id: number) => `/dealers/${id}/edit`], ["Purchases", missing.purchases, (id: number) => `/dealers-purchase/${id}/edit`]] as const;
  const total = missing.dealers.total + missing.purchases.total + missing.imports.total;
  if (!total) return null;
  return (
    <Card size="small" title={`Missing GST details (${total})`} style={{ marginTop: 16 }}>
      <Typography.Paragraph type="secondary">Nothing here blocks your work. The input credit of a purchase stays pending until its details are complete.</Typography.Paragraph>
      <Collapse size="small" items={[
        ...lists.filter(([, l]) => l.total > 0).map(([title, l, to]) => ({ key: title, label: `${title} (${l.total})`, children: <List list={l} to={to} /> })),
        ...(missing.imports.total > 0 ? [{ key: "imports", label: `Imported records to be decided (${missing.imports.total})`, children: (
          <Table<ImportRecord> rowKey="id" size="small" pagination={{ pageSize: 20 }} dataSource={imports.data ?? []} loading={imports.isLoading} scroll={{ x: "max-content" }} columns={[
            { title: "Document", render: (_v, r) => `${DOC[r.entity_type] ?? r.entity_type} ${r.source_doc_no || r.source_ref}` },
            { title: "Date", render: (_v, r) => ddmmyyyy(r.source_doc_date) || "—" }, { title: "Import", dataIndex: "batch" },
            { title: "GST", render: (_v, r) => <Tag color={IMPORT_STATUS[r.gst_status]?.color}>{IMPORT_STATUS[r.gst_status]?.label ?? r.gst_status}</Tag> },
            { title: "Note", dataIndex: "note", render: (v: string) => v || "—" },
            ...(edit ? [{ title: "", render: (_v: unknown, r: ImportRecord) => <a onClick={() => setOpen(r)}>Change</a> }] : []),
          ]} />) }] : []),
      ]} />
      {open && <StatusForm row={open} onClose={() => setOpen(null)} />}
    </Card>
  );
}

function List({ list, to }: { list: MissingList; to: (id: number) => string }) {
  return (
    <Table rowKey="id" size="small" dataSource={list.items} pagination={list.items.length > 10 ? { pageSize: 10 } : false}
      footer={list.total > list.items.length ? () => `The first ${list.items.length} are shown.` : undefined}
      columns={[
        { title: "Name", width: 320, render: (_v, r) => <Link to={to(r.id)}>{r.name}</Link> },
        { title: "Missing", render: (_v, r) => r.missing.map((x: string) => <Tag key={x} color="orange">{x}</Tag>) },
      ]} />
  );
}

function StatusForm({ row, onClose }: { row: ImportRecord; onClose: () => void }) {
  const { message } = App.useApp();
  const save = useSetImportStatus();
  const [form] = Form.useForm();
  async function submit() {
    const v = await form.validateFields().catch(() => null);
    if (!v) return;
    try { await save.mutateAsync({ id: row.id, body: v }); message.success("Saved."); onClose(); } catch (e) { message.error(errorMessage(e), 8); }
  }
  return (
    <Modal open title={`GST of ${row.source_doc_no || row.source_ref}`} okText="Save" onOk={submit} onCancel={onClose} confirmLoading={save.isPending}>
      <Form form={form} layout="vertical" initialValues={{ gst_status: row.gst_status }}>
        <Form.Item name="gst_status" label="Was its GST already reported through the old system?"
          extra="An imported document that is already reported, or not yet decided, cannot be edited or cancelled.">
          <Select options={Object.entries(IMPORT_STATUS).map(([value, s]) => ({ value, label: s.label }))} />
        </Form.Item>
        <Form.Item name="reason" label="Reason" rules={[{ required: true, min: 5, message: "At least 5 characters" }]}><Input maxLength={500} /></Form.Item>
      </Form>
    </Modal>
  );
}

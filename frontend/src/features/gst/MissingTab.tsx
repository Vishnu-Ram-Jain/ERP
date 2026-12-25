import { useState } from "react";
import { Alert, App, Card, Form, Input, Modal, Select, Table, Tag } from "antd";
import { Link } from "react-router-dom";
import { errorMessage } from "@/core/api";
import { useImports, useMissingDetails, useSetImportStatus, type ImportRecord, type MissingList } from "./api";
import { ddmmyyyy, IMPORT_STATUS } from "./gstRules";

const DOC: Record<string, string> = { sale: "Bill", purchase: "Purchase", purchase_return: "Purchase Return", credit_note: "Credit note", debit_note: "Debit note" };

/** The GST details still to be completed. They are listed only: nothing here blocks a bill or a purchase. */
export function MissingTab({ edit }: { edit: boolean }) {
  const { data, isLoading } = useMissingDetails();
  const imports = useImports();
  const [open, setOpen] = useState<ImportRecord | null>(null);
  if (isLoading || !data) return <Card loading />;
  return (<>
    <Alert type="info" showIcon style={{ marginBottom: 12 }} message="Nothing here blocks your work. A purchase from a dealer with missing details is saved, and its input credit stays pending. Older records are listed, never corrected." />
    <List title="Dealers" list={data.dealers} to={(id) => `/dealers/${id}/edit`} />
    <List title="Purchases" list={data.purchases} to={(id) => `/dealers-purchase/${id}/edit`} />
    {(imports.data?.length ?? 0) > 0 && (
      <Card size="small" title="Imported bills, purchases and returns" styles={{ body: { padding: 0 } }}>
        <Table<ImportRecord> rowKey="id" size="small" pagination={{ pageSize: 20 }} dataSource={imports.data} scroll={{ x: "max-content" }} columns={[
          { title: "Document", render: (_v, r) => `${DOC[r.entity_type] ?? r.entity_type} ${r.source_doc_no || r.source_ref}` },
          { title: "Date", render: (_v, r) => ddmmyyyy(r.source_doc_date) || "—" }, { title: "Import", dataIndex: "batch" },
          { title: "GST", render: (_v, r) => <Tag color={IMPORT_STATUS[r.gst_status]?.color}>{IMPORT_STATUS[r.gst_status]?.label ?? r.gst_status}</Tag> },
          { title: "Note", dataIndex: "note", render: (v: string) => v || "—" },
          ...(edit ? [{ title: "", render: (_v: unknown, r: ImportRecord) => <a onClick={() => setOpen(r)}>Change</a> }] : []),
        ]} />
      </Card>
    )}
    {open && <StatusForm row={open} onClose={() => setOpen(null)} />}
  </>);
}

function List({ title, list, to }: { title: string; list: MissingList; to: (id: number) => string }) {
  return (
    <Card size="small" title={`${title} (${list.total})`} style={{ marginBottom: 12 }} styles={{ body: { padding: 0 } }}>
      <Table rowKey="id" size="small" dataSource={list.items} pagination={list.items.length > 10 ? { pageSize: 10 } : false}
        locale={{ emptyText: "Nothing missing" }} footer={list.total > list.items.length ? () => `The first ${list.items.length} are shown.` : undefined}
        columns={[
          { title: "Name", width: 320, render: (_v, r) => <Link to={to(r.id)}>{r.name}</Link> },
          { title: "Missing", render: (_v, r) => r.missing.map((x: string) => <Tag key={x} color="orange">{x}</Tag>) },
        ]} />
    </Card>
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

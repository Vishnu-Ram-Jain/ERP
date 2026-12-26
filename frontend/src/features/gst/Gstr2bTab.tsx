/** GST → Reconciliation → GSTR-2B: upload the portal's file of a month, see what it holds before saving, and compare it with
 *  our records. The Accountant may upload; the Admin decides. Nothing is sent to the portal. */
import { useState } from "react";
import { Alert, App, Button, Card, Input, Modal, Radio, Select, Space, Table, Tag, Tooltip, Typography, Upload } from "antd";
import { UploadOutlined } from "@ant-design/icons";
import type { DataColumn } from "@/components/DataTable";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { fmtMoney } from "@/features/sales/SalesListPage";
import { dateCol, moneyCol, PagedTable, textCol, usePaged } from "@/features/reports/reportKit";
import { type Change2b, type Check2b, type CompareRow, fetchComparison, type Import2b, type Section2b, useCheck2b, useComparison2b, useCredit, useImport2b, useImports2b, useLineStep } from "./creditApi";
import { CreditDrawer, TextTag } from "./CreditRegister";
import { fileProblem, LIST_NAME, RESULT_2B, RESULT_ORDER } from "./creditRules";
import { ddmmyyyy } from "./gstRules";
import { day, money } from "./gstKit";
import { monthName } from "./returnRules";

const muted = { fontSize: 12, color: "#64748b" };

export function Gstr2bTab({ period }: { period: string }) {
  const { can } = useAuth();
  const [uploading, setUploading] = useState(false);
  const { data: imports } = useImports2b(period);
  const now = imports?.find((i) => i.status === "current");
  return (
    <>
      <Card size="small" style={{ marginBottom: 12 }} title={`GSTR-2B of ${monthName(period)}`}
        extra={can("gst:import_2b") && <Button type="primary" icon={<UploadOutlined />} onClick={() => setUploading(true)}>{now ? "Upload a newer file" : "Upload the file"}</Button>}>
        {!imports ? null : now ? <>
          <Space wrap size="large"><span><b>{now.documents}</b> documents</span><span>File made on {day(now.generated_on)}</span>
            <span>Uploaded {day(now.created_at)} by {now.created_by_name}</span>{now.version > 1 && <Tag>version {now.version}</Tag>}</Space>
          <Sections rows={now.sections} />
          {imports.length > 1 && <Typography.Paragraph type="secondary" style={{ margin: "8px 0 0" }}>Earlier files: {imports.filter((i) => i !== now).map((i: Import2b) => `version ${i.version}, ${day(i.created_at)}, ${i.documents} documents`).join("; ")}</Typography.Paragraph>}
        </> : <Typography.Paragraph style={{ margin: 0 }}>No file yet. The GST portal makes it on the 14th of the next month: Returns → {monthName(period)} → GSTR-2B → Download → Generate JSON file.</Typography.Paragraph>}
      </Card>
      <Compare period={period} />
      {uploading && <UploadForm period={period} onClose={() => setUploading(false)} />}
    </>
  );
}

const Sections = ({ rows }: { rows: Section2b[] }) => (
  <Table<Section2b> size="small" style={{ marginTop: 8 }} pagination={false} rowKey={(r) => r.list + r.section} dataSource={rows} scroll={{ x: true }} columns={[
    { title: "Part", render: (_v, r) => <>{r.name} {r.list !== "available" && <Tag color="orange">{LIST_NAME[r.list] ?? r.list}</Tag>}</> }, { title: "Documents", dataIndex: "documents", align: "right" },
    ...(["taxable", "cgst", "sgst", "igst"] as const).map((k) => ({ title: k === "taxable" ? "Taxable" : k.toUpperCase(), align: "right" as const, render: (_v: unknown, r: Section2b) => money(r[k]) }))]} />
);

const CHANGE: Record<Change2b["kind"], [string, string]> = { new: ["New", "green"], changed: ["Changed", "orange"], missing: ["Not in the new file", "red"] };

function UploadForm({ period, onClose }: { period: string; onClose: () => void }) {
  const { message } = App.useApp();
  const check = useCheck2b(), save = useImport2b();
  const [files, setFiles] = useState<File[]>([]);
  const [found, setFound] = useState<Check2b | null>(null);
  const [problem, setProblem] = useState("");
  const pick = (next: File[]) => { setFiles(next); setFound(null); setProblem(next.length ? fileProblem(next) ?? "" : ""); };
  async function run() {
    try {
      if (!found) { setFound(await check.mutateAsync({ period, files })); return; }
      const r = await save.mutateAsync({ period, files, sha256: found.sha256 });
      message.success(`${r.imported.documents} documents saved, ${r.joined} joined with our records${r.carried_over ? `, ${r.carried_over} kept from the earlier file` : ""}`, 6);
      onClose();
    } catch (e) { setProblem(errorMessage(e)); setFound(null); }
  }
  return (
    <Modal open width={820} title={`Upload the GSTR-2B of ${monthName(period)}`} onCancel={onClose} okText={found ? "Save the file" : "Check the file"}
      onOk={run} confirmLoading={check.isPending || save.isPending} okButtonProps={{ disabled: !files.length || Boolean(problem) }}>
      <Alert type="info" showIcon style={{ marginBottom: 12 }} message="Choose the JSON file from the GST portal, not the Excel or PDF. If the portal made several files for the month, choose them all."
        description="The file is checked first. Our records are not changed by it, and no GST is claimed by it." />
      <Upload.Dragger multiple accept=".json,application/json" fileList={files.map((f, i) => ({ uid: String(i), name: f.name, status: "done" as const }))}
        beforeUpload={(_f, list) => { pick(list as File[]); return Upload.LIST_IGNORE; }} onRemove={(f) => pick(files.filter((_x, i) => String(i) !== f.uid))}>
        <p style={{ margin: 8 }}>Drop the file here, or click to choose it</p></Upload.Dragger>
      {problem && <Alert type="error" showIcon style={{ marginTop: 12 }} message={problem} />}
      {found && <div style={{ marginTop: 12 }}>
        <Alert type={found.replaces ? "warning" : "success"} showIcon message={`${found.documents} documents, made on ${day(found.generated_on)}. Nothing is saved yet.`}
          description={found.replaces ? `It replaces version ${found.replaces}. Decisions on unchanged documents are kept; for changed or missing ones, GST that is not in a recorded return is pending again.` : undefined} />
        {found.month_filed && <Alert type="warning" showIcon style={{ marginTop: 8 }} message="The GSTR-3B of this month is already recorded. It stays as it is; new credit goes to a later month." />}
        <Sections rows={found.sections} />
        {found.changes.length > 0 && <Table<Change2b> size="small" style={{ marginTop: 8 }} title={() => <b>What is different from the file saved before</b>} rowKey={(c) => c.kind + c.supplier_gstin + c.doc_type + c.doc_no}
          dataSource={found.changes} pagination={{ pageSize: 10, hideOnSinglePage: true }} columns={[{ title: "", render: (_v, c) => <Tag color={CHANGE[c.kind][1]}>{CHANGE[c.kind][0]}</Tag> },
            { title: "Supplier", render: (_v, c) => <>{c.supplier_name}<div style={muted}>{c.supplier_gstin}</div></> }, { title: "Document", render: (_v, c) => `${c.doc_no}, ${ddmmyyyy(c.doc_date)}` },
            { title: "GST", align: "right", render: (_v, c) => money(c.tax) }, { title: "Before", align: "right", render: (_v, c) => (c.earlier_tax == null ? "" : money(c.earlier_tax)) }]} />}
      </div>}
    </Modal>
  );
}

// ------------------------------------------------------------------ the comparison
type Ask = { row: CompareRow; what: "link" | "decide" | "undo" };

function Compare({ period }: { period: string }) {
  const { can } = useAuth();
  const paged = usePaged();
  const [result, setResult] = useState("");
  const [ask, setAsk] = useState<Ask | null>(null);
  const [credit, setCredit] = useState<number | null>(null);
  const params = { result: result || undefined };
  const { data, isFetching, error } = useComparison2b(period, { ...params, ...paged.params });
  const s = { sorter: true };
  const columns: DataColumn<CompareRow>[] = [
    { ...textCol<CompareRow>("result", "Result", (r) => RESULT_2B[r.result]?.label ?? r.result, s), alwaysVisible: true,
      render: (r) => <><TextTag of={RESULT_2B[r.result]} />{r.line?.list === "unavailable" && <Tag color="orange">Credit not available</Tag>}{r.reason && <div style={{ ...muted, maxWidth: 220 }}>{r.reason}</div>}</> },
    { ...textCol<CompareRow>("supplier_name", "Supplier", (r) => r.supplier_name, s), render: (r) => <>{r.supplier_name}<div style={muted}>{r.supplier_gstin}</div></> },
    textCol<CompareRow>("doc_no", "Invoice or note", (r) => r.doc_no, s), dateCol<CompareRow>("doc_date", "Date", (r) => r.doc_date, ddmmyyyy, s),
    moneyCol<CompareRow>("taxable", "GSTR-2B taxable", (r) => r.line?.taxable, fmtMoney), moneyCol<CompareRow>("tax", "GSTR-2B GST", (r) => r.line?.tax, fmtMoney),
    moneyCol<CompareRow>("our_taxable", "Our taxable", (r) => r.our_taxable, fmtMoney, s), moneyCol<CompareRow>("our_tax", "Our GST", (r) => r.our_tax, fmtMoney, s),
    moneyCol<CompareRow>("difference", "Difference", (r) => r.difference, fmtMoney, s),
    moneyCol<CompareRow>("already_reversed", "Already lowered by us", (r) => (Number(r.already_reversed) ? r.already_reversed : null), fmtMoney),
    { ...textCol<CompareRow>("ref", "Our record", (r) => r.ref, s), render: (r) => (r.document_id ? <a onClick={() => setCredit(r.document_id)}>{r.ref}</a>
      : r.suggestions.map((x) => <div key={x.document_id}>{x.ref}?<div style={muted}>{x.why}</div></div>)) },
    { ...textCol<CompareRow>("portal_action", "On the portal", (r) => r.portal_action, s), title: "On the portal" },
    ...(can("gst:itc") ? [{ key: "action", title: "", render: (r: CompareRow) => (!r.line || ["rejected", "reversed", "replaced"].includes(r.result) ? null : r.match_id
      ? <Button size="small" onClick={() => setAsk({ row: r, what: "undo" })}>Undo</Button>
      : <Space size={4}><Button size="small" type="primary" ghost onClick={() => setAsk({ row: r, what: "link" })}>Join</Button><Button size="small" onClick={() => setAsk({ row: r, what: "decide" })}>Decide</Button></Space>) } as DataColumn<CompareRow>] : []),
  ];
  const summary = [...(data?.summary ?? [])].sort((a, b) => RESULT_ORDER.indexOf(a.result) - RESULT_ORDER.indexOf(b.result));
  return (
    <>
      {error ? <Alert type="error" showIcon message={errorMessage(error)} /> : null}
      <Space wrap size={6} style={{ marginBottom: 12 }}>
        <Tag.CheckableTag checked={!result} onChange={() => setResult("")}>All</Tag.CheckableTag>
        {summary.map((x) => <Tooltip key={x.result} title={RESULT_2B[x.result]?.help}><Tag.CheckableTag checked={result === x.result}
          onChange={(on) => { setResult(on ? x.result : ""); paged.setQuery({ ...paged.query, page: 1 }); }}>{RESULT_2B[x.result]?.label ?? x.result}: <b>{x.count}</b> ({money(x.tax)})</Tag.CheckableTag></Tooltip>)}
      </Space>
      <PagedTable<CompareRow> name={`GSTR-2B ${period}`} rowKey="key" columns={columns} rows={data?.items ?? []} total={data?.total ?? 0} loading={isFetching} paged={paged} idOf={(r) => r.key}
        searchPlaceholder="Supplier, GSTIN, invoice or record…" fetchPage={(page, size) => fetchComparison(period, { ...params, ...paged.params, page, page_size: size })} />
      <Typography.Paragraph type="secondary" style={{ marginTop: 8 }}>“On the portal” is only a suggestion for the portal's own screen. The ERP sends nothing to the GST portal.</Typography.Paragraph>
      {ask && <Decision {...ask} onClose={() => setAsk(null)} />}
      {credit && <CreditDrawer id={credit} onClose={() => setCredit(null)} />}
    </>
  );
}

function Decision({ row, what, onClose }: Ask & { onClose: () => void }) {
  const { message } = App.useApp();
  const step = useLineStep();
  const [reason, setReason] = useState("");
  const [target, setTarget] = useState<number | null>(row.suggestions[0]?.document_id ?? null);
  const [decision, setDecision] = useState("not_ours");
  const [search, setSearch] = useState("");
  // Another record of the supplier's GSTIN or PAN may be joined by hand; the server refuses any other supplier.
  const others = useCredit({ search: search || row.supplier_gstin.slice(2, 12), page: 1, page_size: 50 }).data?.items ?? [];
  const label = (ref: string, no: string, date: string | null, tax: string) => `${ref} · ${no || "no invoice number"}${date ? ` of ${ddmmyyyy(date)}` : ""} · GST ${money(tax)}`;
  const options = [...row.suggestions.map((x) => ({ value: x.document_id, label: label(x.ref, x.doc_no, x.doc_date, x.tax) })),
    ...others.filter((o) => !o.match_result && o.route === "other" && !row.suggestions.some((x) => x.document_id === o.id)).map((o) => ({ value: o.id, label: label(o.ref, o.doc_no, o.doc_date, o.tax) }))];
  async function submit() {
    const line_id = row.line!.id;
    try {
      await step.mutateAsync(what === "undo" ? { path: `matches/${row.match_id}/undo`, body: { reason } } : what === "link" ? { path: "link", body: { line_id, document_id: target, reason } }
        : { path: "decide", body: { line_id, decision, reason } });
      message.success("Saved");
      onClose();
    } catch (e) { message.error(errorMessage(e), 8); }
  }
  return (
    <Modal open title={{ link: "Join with our record", decide: "Decide on this line", undo: "Undo this decision" }[what]} okText="Save" onCancel={onClose} onOk={submit} confirmLoading={step.isPending}
      okButtonProps={{ disabled: reason.trim().length < 5 || (what === "link" && !target) }}>
      <Typography.Paragraph>{row.supplier_name} ({row.supplier_gstin}): <b>{row.doc_no}</b> of {ddmmyyyy(row.doc_date)}, {money(row.line!.taxable)} + GST {money(row.line!.tax)}</Typography.Paragraph>
      {what === "link" && <>
        <Select showSearch filterOption={false} onSearch={setSearch} style={{ width: "100%", marginBottom: 8 }} placeholder="Our record: type its number" value={target ?? undefined} onChange={setTarget} options={options} />
        <Typography.Paragraph type="secondary">Joining changes no figure. If the supplier used another GSTIN or the amounts differ, the GST is still checked before it can be confirmed.</Typography.Paragraph></>}
      {what === "decide" && <Radio.Group value={decision} onChange={(e) => setDecision(e.target.value)} style={{ marginBottom: 12 }}
        options={[{ value: "not_ours", label: "Not our purchase" }, { value: "hold", label: "Keep it for later" }]} />}
      {what === "undo" && <Alert type="info" showIcon style={{ marginBottom: 12 }} message="GST confirmed on it is pending again. A claim in a recorded return stays and is corrected by giving it back." />}
      <Input.TextArea rows={2} maxLength={500} placeholder="Reason (at least 5 characters)" value={reason} onChange={(e) => setReason(e.target.value)} />
    </Modal>
  );
}

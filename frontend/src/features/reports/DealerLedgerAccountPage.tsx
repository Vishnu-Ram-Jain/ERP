/**
 * Reports -> Dealer Ledger Account (owner 2026-12-20, point 7): one dealer's ledger for a financial year
 * in the "Ledger Account" layout of the owner's example, with the balance brought forward from earlier
 * years. Read-only; the figures are the dealer ledger's (Dealer Details -> Transactions).
 */
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Alert, App, Button, Card, Select, Space, Table, Typography } from "antd";
import { DownloadOutlined, FilePdfOutlined, PrinterOutlined } from "@ant-design/icons";
import { errorMessage } from "@/core/api";
import { exportFileName, saveFile, workbookBytes, type ExportColumn } from "@/core/listExport";
import { openPrintWindow } from "@/core/printWindow";
import { useDealerOptions } from "@/features/purchases/api";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";
import { useReport } from "./api";
import { type DealerStatement, type LayoutRow, closingText, fyOptions, layoutRows, statementHtml } from "./ledgerStatement";
import { g, today } from "./reportKit";

const LINK: Record<string, (id: number) => string> = {
  purchase: (id) => `/dealers-purchase/${id}/edit`,
  dealer_txn: (id) => `/dealers-transaction/${id}`,
  sale: (id) => `/sales/${id}`,
  purchase_return: (id) => `/purchase-returns/${id}`,
};

export function DealerLedgerAccountPage() {
  const { message } = App.useApp();
  const years = useMemo(() => fyOptions(today()), []);
  const [fy, setFy] = useState(years[0].value);
  const [dealer, setDealer] = useState<number | undefined>(() => {
    const id = Number(new URLSearchParams(window.location.search).get("dealer_id"));
    return id > 0 ? id : undefined;
  });
  const { data: dealers } = useDealerOptions();
  const year = years.find((y) => y.value === fy) ?? years[0];
  const { data: st, error, isFetching } = useReport<DealerStatement>("dealer-ledger/statement",
    { dealer_id: dealer, date_from: year.from, date_to: year.to }, !!dealer);
  const rows = st ? layoutRows(st) : [];
  const title = st ? `${st.dealer_name} Ledger Account ${fmtDate(st.date_from)} to ${fmtDate(st.date_to)}` : "Ledger Account";

  const money = (v: string, strong = false) => (v ? (strong ? <b>{fmtMoney(v)}</b> : fmtMoney(v)) : "");
  const metal = (v: string, strong = false) => (v ? (strong ? <b>{g(v)}</b> : g(v)) : "");
  const strong = (r: LayoutRow) => r.kind === "opening" || r.kind === "grand";
  const branches = !!st?.lines.some((l) => l.branch);
  const columns = [
    { title: "Date", width: 105, render: (_: unknown, r: LayoutRow) => (r.kind === "line" || r.kind === "opening" ? fmtDate(r.date) : "") },
    { title: "", width: 40, dataIndex: "side" },
    { title: "Particulars", render: (_: unknown, r: LayoutRow) => (r.kind === "total" ? <Typography.Text type="secondary">Total</Typography.Text>
      : <b>{r.particulars}</b>) },
    { title: "Vch Type", dataIndex: "vch_type" },
    { title: "Vch No.", render: (_: unknown, r: LayoutRow) => (r.line && r.line.can_open !== false && LINK[r.line.source_type]
      ? <Link to={LINK[r.line.source_type](r.line.source_id)}>{r.vch_no}</Link> : r.vch_no) },
    ...(branches ? [{ title: "Branch", render: (_: unknown, r: LayoutRow) => r.line?.branch ?? "" }] : []),
    { title: "Debit (₹)", align: "right" as const, render: (_: unknown, r: LayoutRow) => money(r.debit, strong(r)) },
    { title: "Credit (₹)", align: "right" as const, render: (_: unknown, r: LayoutRow) => money(r.credit, strong(r)) },
    ...(st?.has_metal ? [
      { title: "Debit metal", align: "right" as const, render: (_: unknown, r: LayoutRow) => metal(r.debit_metal, strong(r)) },
      { title: "Credit metal", align: "right" as const, render: (_: unknown, r: LayoutRow) => metal(r.credit_metal, strong(r)) },
    ] : []),
  ];

  const exportColumns: ExportColumn<LayoutRow>[] = [
    { key: "d", title: "Date", kind: "date", value: (r) => (r.kind === "line" || r.kind === "opening" ? r.date : null) },
    { key: "s", title: "To / By", kind: "text", value: (r) => r.side },
    { key: "p", title: "Particulars", kind: "text", value: (r) => (r.kind === "grand" ? "Grand total" : r.particulars) },
    { key: "t", title: "Vch Type", kind: "text", value: (r) => r.vch_type },
    { key: "n", title: "Vch No.", kind: "text", value: (r) => r.vch_no },
    ...(branches ? [{ key: "b", title: "Branch", kind: "text" as const, value: (r: LayoutRow) => r.line?.branch ?? "" }] : []),
    { key: "dv", title: "Debit (₹)", kind: "money", value: (r) => r.debit || null },
    { key: "cv", title: "Credit (₹)", kind: "money", value: (r) => r.credit || null },
    ...(st?.has_metal ? [
      { key: "dm", title: "Debit metal (g)", kind: "weight" as const, value: (r: LayoutRow) => r.debit_metal || null },
      { key: "cm", title: "Credit metal (g)", kind: "weight" as const, value: (r: LayoutRow) => r.credit_metal || null },
    ] : []),
  ];

  function print() {
    if (!st) return;
    void openPrintWindow("pdf").show((shop, at) => statementHtml(st, shop, at));
  }

  function excel() {
    if (!st) return;
    try {
      saveFile(workbookBytes("Ledger Account", exportColumns, rows), exportFileName(title, "All"));
    } catch (e) {
      message.error(errorMessage(e, "Could not download."));
    }
  }

  return (
    <Card>
      <Typography.Title level={4} style={{ marginTop: 0 }}>Dealer Ledger Account</Typography.Title>
      <Typography.Paragraph type="secondary" style={{ marginTop: -8 }}>
        One dealer&apos;s ledger for a financial year, with the balance brought forward from earlier years. To = Debit
        (the dealer owes the shop); By = Credit (the shop owes the dealer). The same entries as Dealer Details → Transactions.
      </Typography.Paragraph>
      <Space wrap style={{ marginBottom: 12 }}>
        <Select showSearch optionFilterProp="label" placeholder="Choose a dealer" style={{ width: 260 }} value={dealer}
          onChange={setDealer} options={(dealers ?? []).map((d) => ({ value: d.id, label: d.name }))} />
        <Select style={{ width: 150 }} value={fy} onChange={setFy} options={years.map((y) => ({ value: y.value, label: y.label }))} />
        <Button icon={<PrinterOutlined />} disabled={!st} onClick={print}>Print</Button>
        <Button icon={<FilePdfOutlined />} disabled={!st} onClick={print}>PDF</Button>
        <Button icon={<DownloadOutlined />} disabled={!st} onClick={excel}>Excel</Button>
      </Space>
      {!dealer && <Alert type="info" showIcon message="Choose a dealer to see its Ledger Account." />}
      {error ? <Alert type="error" showIcon message={errorMessage(error, "Could not load the ledger.")} /> : null}
      {st && (
        <>
          <div style={{ textAlign: "center", marginBottom: 8 }}>
            <Typography.Title level={5} style={{ margin: 0 }}>{st.dealer_name}</Typography.Title>
            <div>Ledger Account</div>
            {st.address_lines.map((l) => <div key={l} style={{ color: "#5B6B63" }}>{l}</div>)}
            <div style={{ marginTop: 4 }}>{fmtDate(st.date_from)} to {fmtDate(st.date_to)}</div>
          </div>
          <Table<LayoutRow> size="small" rowKey={(_, i) => String(i)} loading={isFetching} columns={columns} dataSource={rows}
            pagination={false} scroll={{ x: true }}
            onRow={(r) => ({ style: r.kind === "grand" || r.kind === "total" ? { background: "#FAFCFB" } : undefined })} />
          <Typography.Paragraph style={{ marginTop: 8 }}><b>{closingText(st)}</b></Typography.Paragraph>
        </>
      )}
    </Card>
  );
}

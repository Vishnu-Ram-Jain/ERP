import { useEffect, useMemo, useRef, useState } from "react";
import { BackButton } from "@/components/BackButton";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import {
  Alert, App, Button, Card, Col, DatePicker, Descriptions, Empty, Input, InputNumber, Row, Segmented, Select, Space,
  Table, Tag, Tooltip, Typography,
} from "antd";
import { CloseCircleOutlined, DeleteOutlined, EditOutlined, PlusOutlined, PrinterOutlined, ThunderboltOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { useAuth } from "@/core/auth";
import { errorMessage } from "@/core/api";
import { balanceColor, balanceText } from "@/features/dealers/balance";
import { newIdempotencyKey } from "@/features/inventory/api";
import {
  useAmendDealerTxn, useCancelDealerTxn, useCreateDealerTxn, useDealerPicker, useDealerTxn, useGstPreview, useOutstanding, useTxnDocuments,
  type DealerTxnDetail, type OutstandingRow, type SupplierGst, type TxnVersion,
} from "./api";
import { MetalRows } from "./MetalRows";
import { figures, GstPreviewCard, SavedGst, SupplierInvoiceCard } from "./MetalGst";
import { DocumentsCard } from "@/features/gst/DocumentsCard";
import { useRegisterState } from "@/features/gst/api";
import { CreditCard } from "@/features/gst/CreditCard";
import { SilverCodeSelect } from "@/features/gst/SilverCodeSelect";
import { DIRECTION_LABEL, PRINT_LABEL, confirmCancelTxn, printDealerTxn } from "./DealerTransactionListPage";
import {
  EMPTY_SETTLE, formatMg, fillSetOff, formatPaise, isEmpty, mg, needed, oldestFirst, paise, pureOf, purchaseViewLink, type MetalRow, rowProblem, setOff, settleable,
  allocationIds, rowKey, type Direction, type Settle,
} from "./settlementRules";

const MODES = ["Cash", "Bank Transfer", "UPI", "Cheque"];
const money = (v: string | number) => Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const wt = (v: string | number) => Number(v).toFixed(3);
const d = (v: string | null) => (v ? dayjs(v).format("DD-MM-YYYY") : "—");
const SOURCE: Record<string, [string, string]> = {
  opening: ["Opening Balance", "default"], purchase: ["Purchase", "blue"], sale: ["Sale Bill", "purple"],
  purchase_return: ["Purchase Return", "orange"], sale_credit: ["Bill Credit", "green"], metal_gst: ["GST on silver", "gold"],
};
const sourceTag = (target: string) => <Tag color={SOURCE[target]?.[1]} style={{ marginInlineEnd: 0 }}>{SOURCE[target]?.[0] ?? target}</Tag>;
const rupees = (v: string | null | undefined) => `₹${Number(v ?? 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

/** What identifies a liability row: its source, reference and (sale bills) the bill's figures. */
function liability(r: OutstandingRow, canOpenPurchase: boolean) {
  const returned = Number(r.returned_value ?? 0) || Number(r.returned_metal ?? 0)
    ? ` · Returned ${rupees(String(-Number(r.returned_value ?? 0)))} / ${wt(-Number(r.returned_metal ?? 0))} g` : "";
  const sub = r.target === "purchase" ? `${d(r.date)} · ${r.txn_adjust_type}${returned}`
    : r.target === "sale" ? `Bill ${d(r.date)} · Due ${d(r.due_date ?? null)} · Net Payable ${rupees(r.net_payable)} · Paid ${rupees(r.paid)}`
      : r.target === "purchase_return" ? `Return ${d(r.date)} · owed by the dealer on the note`
        : r.target === "sale_credit" ? `Bill ${d(r.date)} · credit kept for the dealer (cancelled bill or exchange excess)`
        : r.target === "metal_gst" ? `Silver of ${d(r.date)} · its GST, settled in money only`
        : "Dealer master";
  const ref = r.target === "purchase" && r.purchase_id && canOpenPurchase
    ? <a href={purchaseViewLink(r.purchase_id)} target="_blank" rel="noopener noreferrer" title="Open the purchase in a new tab (read-only)">{r.ref}</a>
    : <span>{r.ref}</span>;
  return <div><Space size={6}>{sourceTag(r.target)}{ref}</Space><div style={{ color: "#94a3b8", fontSize: 12 }}>{sub}</div></div>;
}
const L = ({ children }: { children: React.ReactNode }) => <div style={{ fontSize: 12, color: "#64748b", marginBottom: 4 }}>{children}</div>;

interface PayRow { mode: string; amount: string; reference: string }

function Balance({ label, value, metal }: { label: string; value: string; metal: string }) {
  return (
    <Card size="small" style={{ height: "100%" }}>
      <L>{label}</L>
      <div style={{ fontWeight: 600, color: balanceColor(value) }}>{balanceText(value, "value")}</div>
      <div style={{ fontWeight: 600, color: balanceColor(metal) }}>{balanceText(metal, "metal")}</div>
    </Card>
  );
}

/** /dealers-transaction/add, /:id (view) and /:id/edit. */
export function DealerTransactionFormPage() {
  const { id } = useParams();
  const { pathname } = useLocation();
  const txnId = id ? Number(id) : undefined;
  const editing = Boolean(txnId) && pathname.endsWith("/edit");
  const { data: txn, isLoading } = useDealerTxn(txnId);
  if (txnId && isLoading) return <Card loading />;
  if (txnId && !txn) return <Empty description="Dealer transaction not found" />;
  if (txn && !editing) return <TxnView txn={txn} />;
  return <TxnForm key={txn ? `${txn.id}-${txn.version}` : "new"} txn={txn} />;
}

function TxnForm({ txn }: { txn?: DealerTxnDetail }) {
  const navigate = useNavigate();
  const { can } = useAuth();
  const { message, modal } = App.useApp();
  const isEdit = Boolean(txn);
  const [dealerId, setDealerId] = useState<number | null>(txn?.dealer_id ?? null);
  const [direction, setDirection] = useState<Direction>(txn?.direction ?? "pay");
  const [date, setDate] = useState<string>(txn?.txn_date ?? dayjs().format("YYYY-MM-DD"));
  const [rate, setRate] = useState<string>(txn?.current.conversion_rate ?? txn?.conversion_rate ?? "");
  const [rateTouched, setRateTouched] = useState(isEdit);
  const [settles, setSettles] = useState<Record<string, Settle>>(() => Object.fromEntries((txn?.current.allocations ?? [])
    .map((a) => [rowKey(a), { value_by_money: a.value_by_money, value_by_metal: a.value_by_metal, metal_by_metal: a.metal_by_metal, metal_by_money: a.metal_by_money, rate: a.conversion_rate ?? "" }])));
  const [pays, setPays] = useState<PayRow[]>(txn?.current.payments.map((p) => ({ mode: p.mode, amount: p.amount, reference: p.reference })) ?? []);
  const [metals, setMetals] = useState<MetalRow[]>(txn?.current.metals.map((m) => ({ gross_wt: m.gross_wt, purity_pct: m.purity_pct })) ?? []);
  const [remark, setRemark] = useState(txn?.remark ?? "");
  const [reason, setReason] = useState("");
  const [fillValue, setFillValue] = useState("");
  const [fillMetal, setFillMetal] = useState("");
  // GST Phase 1B: the dealer's own invoice for silver received. Null = the ERP's suggested figures.
  const savedGst = txn?.current.gst;
  const [supplier, setSupplier] = useState<SupplierGst | null>(savedGst?.kind === "received"
    ? { ...figures(savedGst), invoice_no: savedGst.supplier_invoice_no, invoice_date: savedGst.supplier_invoice_date } : null);
  const [silverCode, setSilverCode] = useState<string | null>(null);          // null = the saved code, else the setting
  const register = useRegisterState(date);
  const keyRef = useRef(newIdempotencyKey());
  const dealers = useDealerPicker();
  const { data: out, isFetching } = useOutstanding(dealerId, txn?.id);
  const create = useCreateDealerTxn();
  const amend = useAmendDealerTxn(txn?.id ?? 0);

  // Default conversion rate: today's 99.9 rate (editable).
  useEffect(() => {
    if (!rateTouched && out?.today_rate) setRate(out.today_rate);
  }, [out?.today_rate, rateTouched]);
  // A new dealer or direction starts the settlement again.
  const firstRender = useRef(true);
  useEffect(() => {
    if (firstRender.current) { firstRender.current = false; return; }
    if (!isEdit) { setSettles({}); }
  }, [dealerId, direction, isEdit]);

  const rows: (OutstandingRow & { key: string })[] = useMemo(() => (out?.rows ?? []).map((r) => ({ ...r, key: rowKey(r) })), [out]);
  const active = rows.filter((r) => !isEmpty(settles[r.key]));
  const problems = active.map((r) => rowProblem(direction, r, settles[r.key])).filter(Boolean) as string[];
  const adjust = direction === "adjust";                       // two open amounts set off: nothing changes hands
  const both = setOff(active, settles);
  const need = adjust ? { money: 0, metal: 0, converts: false } : needed(active.map((r) => settles[r.key]), rate);
  const payTotal = pays.reduce((s, p) => s + (paise(p.amount) || 0), 0);
  const metalTotal = metals.reduce((s, m) => s + pureOf(m.gross_wt, m.purity_pct), 0);
  const converting = (s: Settle | undefined) => !!s && ((paise(s.value_by_metal) || 0) > 0 || (mg(s.metal_by_money) || 0) > 0);
  // ERP-DEV-076: a row converting without its own Silver Rate needs the transaction's rate.
  const rateMissing = active.some((r) => converting(settles[r.key]) && !(paise(settles[r.key].rate) > 0)) && !(paise(rate) > 0);
  const verb = direction === "pay" ? { money: "paid", metal: "given" } : { money: "received", metal: "received" };

  const setSettle = (key: string, field: keyof Settle, v: string | null) =>
    setSettles((s) => ({ ...s, [key]: { ...(s[key] ?? EMPTY_SETTLE), [field]: v ?? "" } }));
  const settleFull = (r: OutstandingRow & { key: string }) => setSettles((s) => ({
    ...s,
    [r.key]: {
      ...EMPTY_SETTLE,
      value_by_money: settleable(direction, r.remaining_value) ? formatPaise(Math.abs(paise(r.remaining_value))) : "",
      metal_by_metal: settleable(direction, r.remaining_metal) ? formatMg(Math.abs(mg(r.remaining_metal))) : "",
    },
  }));

  function fillOldestFirst() {
    const r = oldestFirst(direction, rows, fillValue, fillMetal);
    setSettles(r.settles);
    const left = [paise(r.leftValue) ? `₹${money(r.leftValue)}` : "", mg(r.leftMetal) ? `${r.leftMetal} g` : ""].filter(Boolean);
    if (left.length) message.warning(`${left.join(" and ")} is more than is outstanding and was not allocated.`);
    else message.info("Allocated oldest first. Review the rows before saving.");
  }

  function fillAdjust() {
    const filled = fillSetOff(rows);
    if (!Object.keys(filled).length) { message.info("Nothing can be set off: only one side has something outstanding."); return; }
    setSettles(filled);
  }

  function payload(invoice: SupplierGst | null = supplier) {
    return {
      txn_date: date, conversion_rate: !adjust && rate && paise(rate) > 0 ? rate : null, remark,
      allocations: active.map((r) => ({
        ...allocationIds(r),
        value_by_money: settles[r.key].value_by_money || "0", value_by_metal: settles[r.key].value_by_metal || "0",
        metal_by_metal: settles[r.key].metal_by_metal || "0", metal_by_money: settles[r.key].metal_by_money || "0",
        conversion_rate: converting(settles[r.key]) && paise(settles[r.key].rate) > 0 ? settles[r.key].rate : null,
      })),
      payments: (adjust ? [] : pays).filter((p) => p.mode || p.amount).map((p) => ({ mode: p.mode, amount: p.amount || "0", reference: p.reference })),
      metals: (adjust ? [] : metals).filter((m) => m.gross_wt || m.purity_pct).map((m) => ({ gross_wt: m.gross_wt || "0", purity_pct: m.purity_pct || "0" })),
      ...(direction === "receive" && metalTotal > 0 && invoice ? { supplier_gst: {
        taxable: invoice.taxable || "0", cgst: invoice.cgst || "0", sgst: invoice.sgst || "0", igst: invoice.igst || "0", round_off: invoice.round_off || "0",
        invoice_no: invoice.invoice_no.trim(), invoice_date: invoice.invoice_date } } : {}),
      ...(direction === "pay" && metalTotal > 0 && gstRuns && silverCode ? { hsn_code: silverCode } : {}),
    };
  }

  // What saving does for GST, asked once the settlement itself is complete.
  const gstRuns = Boolean(register.data?.active && register.data.metal_two_supply) || Boolean(txn?.metal_two_supply) || Boolean(savedGst);
  const askGst = !adjust && gstRuns && !check(false) && (metalTotal > 0 || Boolean(savedGst));
  const gst = useGstPreview(txn?.id, !askGst ? null : isEdit
    ? { ...payload(), version: txn!.version, reason: "Preview only" } : { ...payload(), dealer_id: dealerId, direction });
  const gstError = askGst && gst.error ? errorMessage(gst.error) : "";
  const shownGst = askGst && !gst.error ? gst.data : undefined;
  const invoiceShown = askGst && direction === "receive" && metalTotal > 0;
  const suggested = supplier ? null : shownGst?.gst;

  function check(withReason = true): string | null {
    if (!dealerId) return "Select a dealer.";
    if (!active.length) return "Enter what to settle on at least one row.";
    if (problems.length) return problems[0];
    if (adjust) {
      if (!both.equal) return `Both sides must be equal. What the shop owes: ₹${money(formatPaise(both.value.credit))} and ${formatMg(both.metal.credit)} g. What the dealer owes: ₹${money(formatPaise(both.value.debit))} and ${formatMg(both.metal.debit)} g.`;
      return withReason && isEdit && reason.trim().length < 5 ? "Enter the reason for this edit (min 5 characters)." : null;
    }
    if (rateMissing) return "Enter a conversion rate: part of this settlement converts between money and metal.";
    if (payTotal !== need.money) return `The money ${verb.money} must be ₹${money(formatPaise(need.money))}; the payment rows add up to ₹${money(formatPaise(payTotal))}.`;
    if (metalTotal !== need.metal) return `The pure metal ${verb.metal} must be ${formatMg(need.metal)} g; the metal rows add up to ${formatMg(metalTotal)} g.`;
    if (pays.some((p) => !p.mode)) return "Choose the payment mode of every payment row.";
    if (new Set(pays.map((p) => p.mode)).size !== pays.length) return "Enter one amount per payment mode.";
    if (withReason && isEdit && reason.trim().length < 5) return "Enter the reason for this edit (min 5 characters).";
    return null;
  }

  function save() {
    const problem = check();
    if (problem) { message.error(problem); return; }
    if (askGst && (gst.isFetching || !gst.data) && !gstError) { message.info("The GST is still being worked out. Try again in a moment."); return; }
    if (gstError) { message.error(gstError); return; }
    const body = payload(supplier ?? (invoiceShown && shownGst?.gst ? { ...figures(shownGst.gst), invoice_no: "", invoice_date: null } : null));
    const gstMove = Number(shownGst?.gst?.gst ?? 0);
    const sign = direction === "pay" ? -1 : 1;
    const valueMove = active.reduce((s, r) => s + (paise(settles[r.key].value_by_money) || 0) + (paise(settles[r.key].value_by_metal) || 0), 0);
    const metalMove = active.reduce((s, r) => s + (mg(settles[r.key].metal_by_metal) || 0) + (mg(settles[r.key].metal_by_money) || 0), 0);
    modal.confirm({
      title: isEdit ? `Save changes to ${txn?.txn_no}?` : "Save this dealer transaction?",
      width: 520,
      content: (
        <div>
          <p>{out?.dealer_name} · {DIRECTION_LABEL[direction]} · {d(date)}</p>
          <ul style={{ paddingLeft: 18 }}>
            {active.map((r) => {
              const s = settles[r.key];
              return <li key={r.key}>{r.ref}: ₹{money(paise(s.value_by_money) + paise(s.value_by_metal) ? formatPaise((paise(s.value_by_money) || 0) + (paise(s.value_by_metal) || 0)) : "0")} and {formatMg((mg(s.metal_by_metal) || 0) + (mg(s.metal_by_money) || 0))} g</li>;
            })}
          </ul>
          {adjust && <p>₹{money(formatPaise(both.value.credit))} and {formatMg(both.metal.credit)} g are set off. No money or metal changes hands and the dealer's balance stays the same.</p>}
          {!adjust && <><p>Money {verb.money}: ₹{money(formatPaise(need.money))} · Pure metal {verb.metal}: {formatMg(need.metal)} g{need.converts ? ` · Rate ₹${money(rate)}/g${active.some((r) => converting(settles[r.key]) && paise(settles[r.key].rate) > 0) ? " (rows with their own rate use it)" : ""}` : ""}</p>
          <p>Dealer ledger: {balanceText(formatPaise(sign * valueMove), "value").replace(/ (Cr|Dr)$/, "")} {sign < 0 ? "less owed to the dealer" : "less owed by the dealer"}, {formatMg(metalMove)} g of metal.</p></>}
          {gstMove > 0 && <p>GST on the silver: ₹{money(gstMove)} more, {direction === "pay" ? "owed by the dealer" : "owed to the dealer"}.</p>}
          {shownGst?.documents.length ? <p>Issues: {shownGst.documents.map((x) => x.text).join("; ")}</p> : null}
          {isEdit && <p>The current entries are reversed and the new ones posted (version {(txn?.version ?? 0) + 1}).</p>}
        </div>
      ),
      okText: "Save",
      onOk: async () => {
        try {
          if (isEdit && txn) {
            const r = await amend.mutateAsync({ ...body, version: txn.version, reason: reason.trim() });
            message.success(`Dealer transaction ${r.txn_no} updated (version ${r.version})`);
            navigate(`/dealers-transaction/${r.id}`);
          } else {
            const r = await create.mutateAsync({ payload: { ...body, dealer_id: dealerId, direction }, key: keyRef.current });
            keyRef.current = newIdempotencyKey();
            message.success(`Dealer transaction ${r.txn_no} saved`);
            navigate(`/dealers-transaction/${r.id}`);
            modal.confirm({ title: "Transaction saved", content: `Print the ${PRINT_LABEL[r.direction]} of ${r.txn_no}?`,
              okText: "Print", cancelText: "Close", onOk: () => printDealerTxn(r) });
          }
        } catch (e) { message.error(errorMessage(e)); }
      },
    });
  }

  if (!can(isEdit ? "dealer_transaction:update" : "dealer_transaction:create")) {
    return <Alert type="warning" showIcon message="You don't have permission to do this." />;
  }

  const amountInput = (r: OutstandingRow & { key: string }, field: keyof Settle, metal: boolean, enabled: boolean) => (
    <InputNumber stringMode min="0" step={metal ? "0.001" : "0.01"} precision={metal ? 3 : 2} style={{ width: 110 }}
      disabled={!enabled} value={settles[r.key]?.[field] || null} placeholder="0"
      onChange={(v) => setSettle(r.key, field, v == null ? "" : String(v))} />
  );
  const every = [
    { title: "Liability", key: "ref", render: (_: unknown, r: OutstandingRow) => liability(r, can("purchase:read")) },
    { title: "Original", key: "orig", render: (_: unknown, r: OutstandingRow) => <div>{balanceText(r.original_value, "value")}<br />{balanceText(r.original_metal, "metal")}</div> },
    { title: "Settled (by transactions)", key: "set", render: (_: unknown, r: OutstandingRow) => <div>{balanceText(String(-Number(r.settled_value)), "value").replace(/ (Cr|Dr)$/, "")}<br />{balanceText(String(-Number(r.settled_metal)), "metal").replace(/ (Cr|Dr)$/, "")}</div> },
    { title: "Remaining", key: "rem", render: (_: unknown, r: OutstandingRow) => <div style={{ fontWeight: 600 }}><span style={{ color: balanceColor(r.remaining_value) }}>{balanceText(r.remaining_value, "value")}</span><br /><span style={{ color: balanceColor(r.remaining_metal) }}>{balanceText(r.remaining_metal, "metal")}</span></div> },
    { title: "₹ by Money", key: "vbm", render: (_: unknown, r: OutstandingRow & { key: string }) => amountInput(r, "value_by_money", false, settleable(direction, r.remaining_value)) },
    { title: "₹ by Metal", key: "vbme", render: (_: unknown, r: OutstandingRow & { key: string }) => amountInput(r, "value_by_metal", false, r.target !== "metal_gst" && settleable(direction, r.remaining_value)) },
    { title: "g by Metal", key: "mbm", render: (_: unknown, r: OutstandingRow & { key: string }) => amountInput(r, "metal_by_metal", true, settleable(direction, r.remaining_metal)) },
    { title: "g by Money", key: "mbmo", render: (_: unknown, r: OutstandingRow & { key: string }) => amountInput(r, "metal_by_money", true, settleable(direction, r.remaining_metal)) },
    {
      title: <Tooltip title="The Silver Rate this row converts at (default: the Conversion Rate above). A rate typed here is kept.">Silver Rate (₹/g)</Tooltip>, key: "rate",
      render: (_: unknown, r: OutstandingRow & { key: string }) => (
        <InputNumber stringMode min="0.01" step="0.01" precision={2} style={{ width: 110 }} disabled={!converting(settles[r.key])}
          value={settles[r.key]?.rate || null} placeholder={rate ? money(rate) : "Rate"}
          onChange={(v) => setSettle(r.key, "rate", v == null ? "" : String(v))} />
      ),
    },
    {
      title: "", key: "act", width: 130, render: (_: unknown, r: OutstandingRow & { key: string }) => (
        <Space size={4}>
          <Button size="small" disabled={!settleable(direction, r.remaining_value) && !settleable(direction, r.remaining_metal)} onClick={() => settleFull(r)}>Settle</Button>
          {!isEmpty(settles[r.key]) && <Button size="small" type="text" onClick={() => setSettles((s) => { const n = { ...s }; delete n[r.key]; return n; })}>Clear</Button>}
        </Space>
      ),
    },
  ];

  const columns = !adjust ? every : every.filter((c) => !["vbme", "mbmo", "rate"].includes(c.key))
    .map((c) => (c.key === "vbm" ? { ...c, title: "₹ to set off" } : c.key === "mbm" ? { ...c, title: "g to set off" } : c));

  return (
    <div>
      <div style={{ marginBottom: 12 }}>
        <Typography.Text type="secondary">Dealer / Dealer Transaction</Typography.Text>
        <Typography.Title level={4} style={{ margin: "4px 0 0" }}>{isEdit ? `Edit ${txn?.txn_no}` : "Add Transaction"}</Typography.Title>
      </div>
      <Card size="small" style={{ marginBottom: 12 }}>
        <Row gutter={[12, 12]}>
          <Col xs={24} md={7}>
            <L>Dealer * (name, short code or mobile)</L>
            <Select showSearch optionFilterProp="label" placeholder="Type a dealer name or mobile number" style={{ width: "100%" }}
              value={dealerId ?? undefined} disabled={isEdit} loading={dealers.isLoading} allowClear onChange={(v) => setDealerId(v ?? null)}
              options={(dealers.data ?? []).map((x) => ({ value: x.id, label: `${x.name} (${x.short_code}) · ${x.contact_number}` }))} />
          </Col>
          <Col xs={24} md={8}>
            <L>Type *</L>
            <Segmented block disabled={isEdit} value={direction} onChange={(v) => setDirection(v as Direction)}
              options={[{ value: "pay", label: "Pay to dealer" }, { value: "receive", label: "Receive from dealer" }, { value: "adjust", label: "Adjust" }]} />
          </Col>
          <Col xs={12} md={4}>
            <L>Date *</L>
            <DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" allowClear={false} value={dayjs(date)} onChange={(v) => v && setDate(v.format("YYYY-MM-DD"))} />
          </Col>
          {adjust ? <Col xs={24} md={5}><L>What this does</L><div style={{ fontSize: 12, color: "#64748b" }}>Sets what the shop owes this dealer off against what the dealer owes. No money or silver changes hands.</div></Col>
            : <Col xs={12} md={5}>
            <L>Conversion Rate (₹ per gram){need.converts ? " *" : ""}</L>
            <InputNumber stringMode min="0.01" step="0.01" precision={2} style={{ width: "100%" }} value={rate || null}
              status={rateMissing ? "error" : undefined} onChange={(v) => { setRateTouched(true); setRate(v == null ? "" : String(v)); }} />
            <div style={{ fontSize: 12, color: "#64748b" }}>
              {out?.today_rate ? `Today's 99.9 rate: ₹${money(out.today_rate)}` : dealerId ? "No 99.9 rate for today: enter a rate to convert." : ""}
            </div>
          </Col>}
        </Row>
      </Card>

      {dealerId && out && (
        <>
          <Row gutter={12} style={{ marginBottom: 12 }}>
            <Col xs={12} md={6}><Balance label="Current Balance (opening + ledger)" value={out.balance_value} metal={out.balance_metal} /></Col>
            <Col xs={12} md={6}><Balance label="Opening Balance (dealer master)" value={out.opening_value} metal={out.opening_metal} /></Col>
            <Col xs={24} md={12}>
              {adjust ? <Card size="small" style={{ height: "100%" }}>
                <L>Set off — equal amounts from the Cr rows and the Dr rows</L>
                <Space wrap>
                  <Button icon={<ThunderboltOutlined />} onClick={fillAdjust}>Fill the most possible</Button>
                  <span style={{ color: both.equal ? "#047857" : "#dc2626" }}>Cr ₹{money(formatPaise(both.value.credit))} / {formatMg(both.metal.credit)} g · Dr ₹{money(formatPaise(both.value.debit))} / {formatMg(both.metal.debit)} g</span>
                </Space>
              </Card> : <Card size="small" style={{ height: "100%" }}>
                <L>Oldest First — fill an amount into the oldest {direction === "pay" ? "Cr" : "Dr"} rows, then review</L>
                <Space wrap>
                  <InputNumber stringMode min="0" precision={2} placeholder="₹ by money" style={{ width: 140 }} value={fillValue || null} onChange={(v) => setFillValue(v == null ? "" : String(v))} />
                  <InputNumber stringMode min="0" precision={3} placeholder="g by metal" style={{ width: 140 }} value={fillMetal || null} onChange={(v) => setFillMetal(v == null ? "" : String(v))} />
                  <Button icon={<ThunderboltOutlined />} onClick={fillOldestFirst}>Fill Oldest First</Button>
                </Space>
              </Card>}
            </Col>
          </Row>
          <Card size="small" title="Outstanding" style={{ marginBottom: 12 }}
            extra={<span style={{ fontSize: 12, color: "#64748b" }}>Cr = the shop owes the dealer · Dr = the dealer owes the shop</span>}>
            <Table size="small" rowKey="key" pagination={false} loading={isFetching} dataSource={rows} columns={columns} scroll={{ x: 1100 }}
              locale={{ emptyText: "Nothing is outstanding with this dealer." }} />
            {problems.map((p) => <Alert key={p} type="error" showIcon message={p} style={{ marginTop: 8 }} />)}
          </Card>

          {!adjust && <Row gutter={12} style={{ marginBottom: 12 }}>
            <Col xs={24} md={12}>
              <Card size="small" title={`Money ${verb.money}`} extra={<span>Needed ₹{money(formatPaise(need.money))} · Entered <span style={{ color: payTotal === need.money ? "#047857" : "#dc2626" }}>₹{money(formatPaise(payTotal))}</span></span>}>
                {pays.map((p, i) => (
                  <Space key={i} style={{ marginBottom: 6 }} wrap>
                    <Select style={{ width: 140 }} placeholder="Mode" value={p.mode || undefined} options={MODES.map((m) => ({ value: m, label: m }))}
                      onChange={(v) => setPays((ps) => ps.map((x, j) => (j === i ? { ...x, mode: v } : x)))} />
                    <InputNumber stringMode min="0.01" precision={2} placeholder="Amount" style={{ width: 130 }} value={p.amount || null}
                      onChange={(v) => setPays((ps) => ps.map((x, j) => (j === i ? { ...x, amount: v == null ? "" : String(v) } : x)))} />
                    <Input maxLength={60} placeholder="Reference (optional)" style={{ width: 180 }} value={p.reference}
                      onChange={(e) => setPays((ps) => ps.map((x, j) => (j === i ? { ...x, reference: e.target.value } : x)))} />
                    <Button type="text" danger icon={<DeleteOutlined />} onClick={() => setPays((ps) => ps.filter((_, j) => j !== i))} />
                  </Space>
                ))}
                <Button size="small" icon={<PlusOutlined />} onClick={() => setPays((ps) => [...ps, { mode: MODES.find((m) => !ps.some((x) => x.mode === m)) ?? "", amount: pays.length ? "" : (need.money - payTotal > 0 ? formatPaise(need.money - payTotal) : ""), reference: "" }])}>Add payment</Button>
              </Card>
            </Col>
            <Col xs={24} md={12}>
              <Card size="small" title={`Metal ${verb.metal}`} extra={<span>Needed {formatMg(need.metal)} g · Entered <span style={{ color: metalTotal === need.metal ? "#047857" : "#dc2626" }}>{formatMg(metalTotal)} g</span> pure</span>}>
                <MetalRows rows={metals} onChange={setMetals} />
              </Card>
            </Col>
          </Row>}
          {!adjust && gstRuns && direction === "pay" && metalTotal > 0 && <Card size="small" title="Metal Invoice of the silver given" style={{ marginBottom: 12 }}>
            <SilverCodeSelect on={date} value={silverCode} saved={savedGst?.kind === "given" ? savedGst.hsn_code : undefined} onChange={setSilverCode} />
            <div style={{ fontSize: 12, color: "#64748b", marginTop: 6 }}>One code for all the silver of this entry. Give refined silver and scrap in two entries.</div>
          </Card>}
          {invoiceShown && <SupplierInvoiceCard chargesGst={gst.data?.charges_gst ?? true} typed={supplier != null} onChange={setSupplier}
            value={supplier ?? { taxable: "", cgst: "", sgst: "", igst: "", round_off: "", ...(suggested ? figures(suggested) : {}), invoice_no: "", invoice_date: null }} />}
          {askGst && <GstPreviewCard preview={shownGst} error={gstError} pay={direction === "pay"} />}
          <Card size="small" style={{ marginBottom: 12 }}>
            <Row gutter={12}>
              <Col xs={24} md={isEdit ? 12 : 24}><L>Remark</L><Input.TextArea rows={2} maxLength={500} value={remark} onChange={(e) => setRemark(e.target.value)} /></Col>
              {isEdit && <Col xs={24} md={12}><L>Reason for edit *</L><Input.TextArea rows={2} maxLength={500} value={reason} placeholder="Why is this transaction being changed?" onChange={(e) => setReason(e.target.value)} /></Col>}
            </Row>
            <div style={{ fontSize: 12, color: "#64748b", marginTop: 6 }}>No TDS is deducted at settlement: TDS is deducted on the purchase.</div>
          </Card>
        </>
      )}
      <Space>
        <Button onClick={() => navigate(isEdit && txn ? `/dealers-transaction/${txn.id}` : "/dealers-transaction")}>Cancel</Button>
        <Button type="primary" disabled={!dealerId} loading={create.isPending || amend.isPending} onClick={save}>{isEdit ? "Save Changes" : "Save Transaction"}</Button>
      </Space>
    </div>
  );
}

function VersionTables({ v }: { v: TxnVersion }) {
  return (
    <>
      <Table size="small" rowKey="id" pagination={false} dataSource={v.allocations} style={{ marginBottom: 8 }}
        columns={[
          { title: "Liability", render: (_, a) => <Space size={6}>{sourceTag(a.target)}<span>{a.ref}</span></Space> },
          ...(v.allocations.some((a) => a.side) ? [{ title: "Was owed by", render: (_: unknown, a: TxnVersion["allocations"][number]) => (a.side === "credit" ? "The shop" : "The dealer") }] : []),
          { title: "₹ by Money", align: "right", render: (_, a) => money(a.value_by_money) },
          { title: "₹ by Metal", align: "right", render: (_, a) => money(a.value_by_metal) },
          ...(v.allocations.some((a) => Number(a.value_by_gst)) ? [{ title: "₹ by GST", align: "right" as const, render: (_: unknown, a: TxnVersion["allocations"][number]) => money(a.value_by_gst) }] : []),
          { title: "g by Metal", align: "right", render: (_, a) => wt(a.metal_by_metal) },
          { title: "g by Money", align: "right", render: (_, a) => wt(a.metal_by_money) },
          { title: "Silver Rate", align: "right", render: (_, a) => (a.conversion_rate ? `₹${money(a.conversion_rate)}/g` : "—") },
          { title: "Ledger Entry", align: "right", render: (_, a) => (a.ledger_entry_id ? `#${a.ledger_entry_id}` : "—") },
        ]} />
      <Row gutter={12}>
        <Col xs={24} md={12}>
          <Table size="small" rowKey="id" pagination={false} dataSource={v.payments} locale={{ emptyText: "No money" }}
            columns={[{ title: "Mode", dataIndex: "mode" }, { title: "Amount", align: "right", render: (_, p) => money(p.amount) }, { title: "Reference", render: (_, p) => p.reference || "—" }]} />
        </Col>
        <Col xs={24} md={12}>
          <Table size="small" rowKey="id" pagination={false} dataSource={v.metals} locale={{ emptyText: "No metal" }}
            columns={[{ title: "Gross Wt", align: "right", render: (_, m) => wt(m.gross_wt) }, { title: "Purity %", align: "right", render: (_, m) => Number(m.purity_pct).toFixed(3) }, { title: "Pure Wt", align: "right", render: (_, m) => wt(m.pure_wt) }]} />
        </Col>
      </Row>
    </>
  );
}

function TxnView({ txn }: { txn: DealerTxnDetail }) {
  const navigate = useNavigate();
  const { can } = useAuth();
  const app = App.useApp();
  const cancel = useCancelDealerTxn();
  const active = txn.status === "active";
  const owner = txn.owner_purchase_id;      // silver given on a Cash and Carry purchase: changed only there
  const v = txn.current;
  const documents = useTxnDocuments(txn.id).data ?? [];
  return (
    <div>
      <Space style={{ marginBottom: 12, width: "100%", justifyContent: "space-between" }} wrap>
        <div>
          <Typography.Text type="secondary">Dealer / Dealer Transaction</Typography.Text>
          <Typography.Title level={4} style={{ margin: "4px 0 0" }}>
            {txn.txn_no} {active ? <Tag color="green">Active</Tag> : <Tag color="red">Cancelled</Tag>}
          </Typography.Title>
        </div>
        <Space>
          <BackButton fallback="/dealers-transaction" icon={null} />
          <Button icon={<PrinterOutlined />} onClick={() => printDealerTxn(txn)}>Print {PRINT_LABEL[txn.direction]}</Button>
          {active && !owner && can("dealer_transaction:update") && <Button icon={<EditOutlined />} onClick={() => navigate(`/dealers-transaction/${txn.id}/edit`)}>Edit</Button>}
          {active && !owner && can("dealer_transaction:cancel") && <Button danger icon={<CloseCircleOutlined />} onClick={() => confirmCancelTxn(app, cancel, txn)}>Cancel Transaction</Button>}
        </Space>
      </Space>
      {owner && <Alert type="info" showIcon style={{ marginBottom: 12 }}
        message={<>Silver given on a Cash and Carry purchase. It is corrected or cancelled only with <Link to={purchaseViewLink(owner)}>that purchase</Link>.</>} />}
      <Card size="small" style={{ marginBottom: 12 }}>
        <Descriptions size="small" column={{ xs: 1, md: 3 }}>
          <Descriptions.Item label="Dealer">{txn.dealer_name} ({txn.short_code})</Descriptions.Item>
          <Descriptions.Item label="Type">{DIRECTION_LABEL[txn.direction]}</Descriptions.Item>
          <Descriptions.Item label="Date">{d(txn.txn_date)}</Descriptions.Item>
          <Descriptions.Item label="Value Settled">₹{money(txn.value_settled)}</Descriptions.Item>
          <Descriptions.Item label="Metal Settled">{wt(txn.metal_settled)} g</Descriptions.Item>
          <Descriptions.Item label="Conversion Rate">{v.conversion_rate ? `₹${money(v.conversion_rate)} / g` : "—"}</Descriptions.Item>
          <Descriptions.Item label="Money">₹{money(v.money_total)}</Descriptions.Item>
          <Descriptions.Item label="Metal (pure)">{wt(v.metal_total)} g</Descriptions.Item>
          <Descriptions.Item label="Version">{txn.version}</Descriptions.Item>
          <Descriptions.Item label="Remark">{txn.remark || "—"}</Descriptions.Item>
          {!active && <Descriptions.Item label="Cancel Reason">{txn.cancel_reason}</Descriptions.Item>}
        </Descriptions>
      </Card>
      <SavedGst txn={txn} edit={can("dealer_transaction:update")} />
      <DocumentsCard documents={documents} />
      {v.gst?.kind === "received" && <CreditCard source="silver" id={txn.id} />}
      <Card size="small" title={`Settlement (version ${v.version})`} style={{ marginBottom: 12 }}><VersionTables v={v} /></Card>
      {txn.versions.length > 1 && (
        <Card size="small" title="Earlier versions" style={{ marginBottom: 12 }}>
          {txn.versions.slice(0, -1).reverse().map((x) => (
            <div key={x.version} style={{ marginBottom: 12 }}>
              <Typography.Text strong>Version {x.version}</Typography.Text>
              <VersionTables v={x} />
            </div>
          ))}
        </Card>
      )}
      <Card size="small" title="Change History">
        <Table size="small" rowKey={(h) => `${h.action}-${h.version}-${h.created_at}`} pagination={false} dataSource={txn.history}
          columns={[
            { title: "When", render: (_, h) => (h.created_at ? dayjs(h.created_at).format("DD-MM-YYYY HH:mm") : "—") },
            { title: "By", dataIndex: "actor_name" },
            { title: "Action", render: (_, h) => ({ create: "Created", amend: "Edited", cancel: "Cancelled", supplier_invoice: "Dealer's invoice added" }[h.action] ?? h.action) },
            { title: "Version", render: (_, h) => h.version ?? "—" },
            { title: "Reason", render: (_, h) => h.reason || "—" },
          ]} />
      </Card>
    </div>
  );
}

/** /schemes/receipts/:id/print (a Scheme Payment Receipt), /schemes/:id/passbook (the Passbook) and
 *  /schemes/disbursements/:id/print (the Disbursement Voucher of a closure), A4, on the shared
 *  receipt paper. Not tax invoices; printing only reads. */
import { useEffect } from "react";
import { useParams } from "react-router-dom";
import { cell, cellR, headCell, PrintState, ReceiptPaper } from "@/components/ReceiptPaper";
import { useShopBranding } from "@/components/receiptBranding";
import { errorMessage } from "@/core/api";
import { amountInWords, paise } from "@/features/sales/saleRules";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";
import { useDisbursementVoucher, usePassbook, useSchemeReceipt } from "./api";
import { ENTRY_KIND_LABEL } from "./schemeRules";

const dues = (from: number | null, to: number | null, months: number) =>
  from === null ? "—" : from === to ? `${from} of ${months}` : `${from}–${to} of ${months}`;

export function SchemeReceiptPage() {
  const { id } = useParams();
  const { data: r, error } = useSchemeReceipt(Number(id));
  const brand = useShopBranding();
  useEffect(() => { if (r) document.title = `Scheme Receipt ${r.receipt_no}`; }, [r]);
  if (error) return <PrintState error message={errorMessage(error, "Receipt not found")} />;
  if (!r || brand.loading) return <PrintState message="" />;
  const weight = r.kind === "weight";
  const sum = (label: string, v: string, strong = false) => (
    <tr style={{ fontWeight: strong ? 700 : 400 }}><td style={{ padding: "3px 12px 3px 0", textAlign: "right" }}>{label}</td>
      <td style={{ textAlign: "right", minWidth: 110 }}>{v}</td></tr>
  );
  return (
    <ReceiptPaper seller={r.seller} logoUrl={brand.logoUrl} title="Savings Scheme Receipt" subtitle="Not a tax invoice"
      docLines={[<>Receipt No: <b>{r.receipt_no}</b></>, <>Date: {fmtDate(r.payment_date)}</>, <>Chit ID: <b>{r.chit_no}</b></>,
        ...(r.entry_kind !== "current" ? [<>{ENTRY_KIND_LABEL[r.entry_kind]}, entered {fmtDate(r.entered_on)}</>] : []),
        ...(r.version > 1 ? [<>Corrected (version {r.version})</>] : [])]}
      cancelledText={r.status === "cancelled" ? "VOID" : null} signLeft="Customer" signRight={`for ${r.seller.name || "the shop"}`}>
      <div style={{ display: "flex", justifyContent: "space-between", padding: "6px 0", gap: 12 }}>
        <div>
          <div style={{ color: "#555" }}>Received from</div>
          <div><b>{r.customer_name}</b></div>
          {r.customer_mobile && <div>Mobile: {r.customer_mobile}</div>}
          {r.customer_address && <div style={{ whiteSpace: "pre-line" }}>{r.customer_address}</div>}
        </div>
        <div style={{ textAlign: "right" }}>
          <div>Scheme: <b>{r.scheme_name}</b></div>
          <div>Matures on {fmtDate(r.maturity_date)}</div>
          {r.agent_name && <div>Collected by: {r.agent_name}</div>}
        </div>
      </div>
      <table>
        <thead><tr><th style={headCell()}>Instalment(s)</th><th style={headCell()}>Mode</th>
          {weight && r.show_rate && <th style={headCell(true)}>Rate (₹/g, 99.9)</th>}{weight && <th style={headCell(true)}>Grams</th>}
          <th style={headCell(true)}>Amount (₹)</th></tr></thead>
        <tbody><tr>
          <td style={cell}>{dues(r.due_from, r.due_to, r.months)}{r.instalments > 1 ? ` (${r.instalments} instalments)` : ""}</td>
          <td style={cell}>{r.mode}{r.reference ? ` · ${r.reference}` : ""}</td>
          {weight && r.show_rate && <td style={cellR}>{r.rate ? fmtMoney(r.rate) : "—"}</td>}{weight && <td style={cellR}>{r.grams ?? "—"}</td>}
          <td style={cellR}>{fmtMoney(r.amount)}</td>
        </tr></tbody>
      </table>
      <div style={{ display: "flex", justifyContent: "space-between", marginTop: 8, gap: 12 }}>
        <div style={{ flex: 1 }}>
          <b>Received: ₹{fmtMoney(r.amount)}</b>
          <div style={{ fontStyle: "italic" }}>{amountInWords(paise(r.amount))}</div>
          {r.status === "cancelled" && <div style={{ color: "#dc2626" }}>This receipt is void: {r.cancel_reason}</div>}
        </div>
        {/* A void receipt settled no due: no running totals on it. */}
        {r.status !== "cancelled" && <table style={{ width: "auto" }}><tbody>
          {sum("Instalments paid", `${r.dues_paid} of ${r.months}`)}
          {sum("Total paid into the scheme", `₹${fmtMoney(r.principal)}`, !weight)}
          {weight && r.total_grams && sum("Total grams saved", `${r.total_grams} g`, true)}
        </tbody></table>}
      </div>
      <div style={{ marginTop: 10, fontSize: 10.5, color: "#333" }}>
        Money paid into a savings scheme is held for you and is used towards your purchase when the scheme is closed.
        {weight ? ` Grams are worked out once for each receipt${r.show_rate ? " at the rate shown" : ""}, to 3 decimals.` : ""} Please keep this receipt.
      </div>
    </ReceiptPaper>
  );
}

export function PassbookPage() {
  const { id } = useParams();
  const { data: p, error } = usePassbook(Number(id));
  const brand = useShopBranding();
  useEffect(() => { if (p) document.title = `Passbook ${p.chit_no}`; }, [p]);
  if (error) return <PrintState error message={errorMessage(error, "Chit not found")} />;
  if (!p || brand.loading) return <PrintState message="" />;
  const weight = p.kind === "weight";
  return (
    <ReceiptPaper seller={p.seller} logoUrl={brand.logoUrl} title="Savings Scheme Passbook" subtitle="Statement of payments"
      docLines={[<>Chit ID: <b>{p.chit_no}</b></>, <>Printed on {fmtDate(p.printed_on)}</>]}
      cancelledText={p.status === "cancelled" ? "CANCELLED" : null} signLeft="Customer" signRight={`for ${p.seller.name || "the shop"}`}>
      <div style={{ display: "flex", justifyContent: "space-between", padding: "6px 0", gap: 12 }}>
        <div>
          <div><b>{p.customer_name}</b></div>
          {p.customer_mobile && <div>Mobile: {p.customer_mobile}</div>}
          {p.customer_address && <div style={{ whiteSpace: "pre-line" }}>{p.customer_address}</div>}
        </div>
        <div style={{ textAlign: "right" }}>
          <div>Scheme: <b>{p.scheme_name}</b> ({weight ? "Weight" : "Money"}, {p.adjustment_type})</div>
          <div>{p.months} instalments of ₹{fmtMoney(p.instalment)} · Bonus: {p.bonus_text}</div>
          <div>Enrolled {fmtDate(p.enrol_date)} · Matures {fmtDate(p.maturity_date)}</div>
        </div>
      </div>
      <table>
        <thead><tr><th style={headCell()}>#</th><th style={headCell()}>Receipt</th><th style={headCell()}>Date</th><th style={headCell()}>Due</th>
          <th style={headCell()}>Mode</th><th style={headCell(true)}>Amount</th>
          {weight && p.show_rate && <th style={headCell(true)}>Rate</th>}{weight && <th style={headCell(true)}>Grams</th>}
          <th style={headCell(true)}>Total (₹)</th>{weight && <th style={headCell(true)}>Total (g)</th>}</tr></thead>
        <tbody>{p.rows.map((r, n) => {
          const voided = r.status === "cancelled";
          const st = voided ? { textDecoration: "line-through", color: "#888" } : {};
          return (
            <tr key={n}>
              <td style={cell}>{n + 1}</td><td style={{ ...cell, ...st }}>{r.receipt_no}{voided ? " (void)" : ""}</td>
              <td style={cell}>{fmtDate(r.payment_date)}</td><td style={cell}>{r.due_from === null ? "—" : r.due_from === r.due_to ? r.due_from : `${r.due_from}–${r.due_to}`}</td>
              <td style={cell}>{r.mode}</td><td style={{ ...cellR, ...st }}>{fmtMoney(r.amount)}</td>
              {weight && p.show_rate && <td style={cellR}>{r.rate ? fmtMoney(r.rate) : "—"}</td>}{weight && <td style={{ ...cellR, ...st }}>{r.grams ?? "—"}</td>}
              <td style={cellR}>{fmtMoney(r.cumulative_amount)}</td>{weight && <td style={cellR}>{r.cumulative_grams}</td>}
            </tr>
          );
        })}</tbody>
      </table>
      <div style={{ marginTop: 8, textAlign: "right", fontWeight: 700 }}>
        Instalments paid: {p.dues_paid} of {p.months} · Total ₹{fmtMoney(p.principal)}{weight && p.grams ? ` · ${p.grams} g` : ""}
      </div>
    </ReceiptPaper>
  );
}


/** The closure voucher: what the customer holds after closing (Dis. ID), and how it was worked out. */
export function DisbursementVoucherPage() {
  const { id } = useParams();
  const { data: v, error } = useDisbursementVoucher(Number(id));
  const brand = useShopBranding();
  useEffect(() => { if (v) document.title = `Disbursement ${v.disbursement.disb_no}`; }, [v]);
  if (error) return <PrintState error message={errorMessage(error, "Disbursement not found")} />;
  if (!v || brand.loading) return <PrintState message="" />;
  const d = v.disbursement;
  const g = d.basis === "WEIGHT";
  const u = (x: string) => (g ? `${x} g` : `₹${fmtMoney(x)}`);
  const refund = d.entries.find((e) => e.kind === "refund" && !e.reversed);
  const row = (label: string, value: string, strong = false) => (
    <tr style={{ fontWeight: strong ? 700 : 400 }}><td style={cell}>{label}</td><td style={cellR}>{value}</td></tr>
  );
  return (
    <ReceiptPaper seller={v.seller} logoUrl={brand.logoUrl} title="Savings Scheme Disbursement" subtitle="Not a tax invoice · not cash"
      docLines={[<>Dis. ID: <b>{d.disb_no}</b></>, <>Date: {fmtDate(d.disb_date)}</>, <>Chit ID: <b>{v.chit_no}</b></>]}
      cancelledText={d.status === "cancelled" ? "CANCELLED" : null} signLeft="Customer" signRight={`for ${v.seller.name || "the shop"}`}>
      <div style={{ display: "flex", justifyContent: "space-between", padding: "6px 0", gap: 12 }}>
        <div>
          <div><b>{v.customer_name}</b></div>
          {v.customer_mobile && <div>Mobile: {v.customer_mobile}</div>}
          {v.customer_address && <div style={{ whiteSpace: "pre-line" }}>{v.customer_address}</div>}
        </div>
        <div style={{ textAlign: "right" }}>
          <div>Scheme: <b>{v.scheme_name}</b> ({v.kind === "weight" ? "Weight" : "Money"}, {v.adjustment_type})</div>
          <div>Enrolled {fmtDate(v.enrol_date)} · matures {fmtDate(v.maturity_date)}</div>
          <div>Instalments paid: {v.dues_paid} of {v.months}</div>
        </div>
      </div>
      <table>
        <thead><tr><th style={headCell()}>Closure ({d.closure_type === "early" ? "early: principal only" : "maturity"})</th><th style={headCell(true)}>{g ? "Grams" : "Amount (₹)"}</th></tr></thead>
        <tbody>
          {row("Money paid in", `₹${fmtMoney(d.principal_cost)}${d.principal_grams ? ` (${d.principal_grams} g)` : ""}`)}
          {d.rate && v.show_rate && row("Closing rate (99.9, ₹/g)", `₹${fmtMoney(d.rate)}`)}
          {row("Principal", u(d.principal_open))}
          {row("Bonus", d.bonus_eligible ? u(d.bonus_open) : "Not earned")}
          {Number(d.offer_amount) > 0 && row(`Offer (${d.offer_reason})`, `₹${fmtMoney(d.offer_amount)}`)}
          {row("To use on purchases", g ? `${(Number(d.principal_open) + Number(d.bonus_open)).toFixed(3)} g${Number(d.offer_amount) > 0 ? ` + ₹${fmtMoney(d.offer_amount)}` : ""}`
            : `₹${fmtMoney((Number(d.principal_open) + Number(d.bonus_open) + Number(d.offer_amount)).toFixed(2))}`, true)}
          {refund && row(`Refunded on ${fmtDate(refund.entry_date)} (${refund.mode}${refund.reference ? ` · ${refund.reference}` : ""})`,
            `₹${fmtMoney(refund.amount)}`, true)}
          {refund && (Number(refund.forfeited_bonus) > 0 || Number(refund.forfeited_offer) > 0) && row("Forfeited at the refund",
            [Number(refund.forfeited_bonus) > 0 ? `Bonus ${u(refund.forfeited_bonus)}` : "", Number(refund.forfeited_offer) > 0
              ? `Offer ₹${fmtMoney(refund.forfeited_offer)}` : ""].filter(Boolean).join(" · "))}
          {row("Available now", g ? `${d.available_grams} g` : `₹${fmtMoney(d.available_inr!)}`, true)}
        </tbody>
      </table>
      <div style={{ marginTop: 8, fontSize: 11 }}>
        {d.closure_type === "early" ? "Closed before completing the scheme: the money paid in is given as purchase credit; no bonus, offer or wastage waiver. "
          : g ? "Grams are valued at the 99.9 silver rate of the bill day. " : ""}
        {refund ? `The unused principal was refunded (an exception${g ? ", at the money paid in for those grams" : ""}); bonus and offer left were forfeited.`
          : `This value is used on purchases at this shop (use: ${d.disbursement_type === "sale" ? "Sale" : "New Advance"}); it is not paid out as cash.`}
        {d.status === "cancelled" && <div style={{ color: "#dc2626" }}>This closure was cancelled: {d.cancel_reason}</div>}
      </div>
    </ReceiptPaper>
  );
}

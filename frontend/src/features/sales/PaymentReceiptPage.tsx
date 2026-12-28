/** /sales/:id/receipt/:event: the Payment Receipt of one collection on a customer bill (owner 2026-12-22), A4, in the
 *  invoice's layout. It refers to the tax invoice and lists what the customer bought on it; it shows no cost. Printing
 *  only reads: nothing is saved. */
import { useEffect } from "react";
import { useParams } from "react-router-dom";
import { cell, cellR, headCell, PrintState, ReceiptPaper } from "@/components/ReceiptPaper";
import { useShopBranding } from "@/components/receiptBranding";
import { errorMessage } from "@/core/api";
import { useCollectionPaper, useInvoice, useSale, type CollectionPaper } from "./api";
import { collectionReceipt } from "./paymentReceipt";
import { amountInWords, paise } from "./saleRules";
import { fmtDate, fmtMoney } from "./SalesListPage";

const sum = (label: string, v: string, strong = false) => (
  <tr style={{ fontWeight: strong ? 700 : 400 }}><td style={{ padding: "3px 12px 3px 0", textAlign: "right" }}>{label}</td>
    <td style={{ textAlign: "right", minWidth: 110 }}>₹{fmtMoney(v)}</td></tr>
);

/** The modes, the total in words and the balance before and after: the same on both receipts. */
function Received({ payments, received, before, after, note }: {
  payments: { mode: string; amount: string; reference: string }[]; received: string; before: string; after: string; note?: string;
}) {
  return (
    <>
      <div style={{ fontWeight: 700, margin: "10px 0 4px" }}>Amount received</div>
      <table>
        <thead><tr><th style={headCell()}>Mode</th><th style={headCell()}>Reference</th><th style={headCell(true)}>Amount (₹)</th></tr></thead>
        <tbody>
          {payments.map((p, i) => <tr key={i}><td style={cell}>{p.mode}</td><td style={cell}>{p.reference || "—"}</td><td style={cellR}>{fmtMoney(p.amount)}</td></tr>)}
          <tr style={{ fontWeight: 700 }}><td style={cell} colSpan={2}>Total received</td><td style={cellR}>{fmtMoney(received)}</td></tr>
        </tbody>
      </table>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 12, marginTop: 6 }}>
        <div style={{ flex: 1 }}>
          <div style={{ fontStyle: "italic" }}>{amountInWords(paise(received))}</div>
          {note && <div style={{ marginTop: 4 }}>{note}</div>}
        </div>
        <table style={{ width: "auto" }}><tbody>
          {sum("Balance before this receipt", before)}
          {sum("Received with this receipt", received)}
          {sum("Balance due after this receipt", after, true)}
        </tbody></table>
      </div>
    </>
  );
}

export function PaymentReceiptPage() {
  const { id, event } = useParams();
  const { data, error } = useCollectionPaper(Number(id), Number(event));
  if (error) return <PrintState error message={errorMessage(error, "Receipt not found")} />;
  if (!data) return <PrintState message="" />;
  return data.elsewhere ? <ReceiptOfAnotherBranch r={data} /> : <ReceiptWithInvoice />;
}

/** Money taken at another branch than the bill's: the paper of the branch that took it. The pieces of the bill stay with its branch. */
function ReceiptOfAnotherBranch({ r }: { r: CollectionPaper }) {
  const brand = useShopBranding();
  useEffect(() => { document.title = `Payment Receipt ${r.receipt_no}`; }, [r.receipt_no]);
  if (brand.loading) return <PrintState message="" />;
  return (
    <ReceiptPaper seller={r.seller} logoUrl={brand.logoUrl} title="Payment Receipt" subtitle="Not a tax invoice"
      docLines={[<>Receipt No: <b>{r.receipt_no}</b></>, <>Date: {fmtDate(r.date)}</>, <>Against Tax Invoice: <b>{r.bill_no}</b> dated {fmtDate(r.bill_date)}</>,
        <>Invoice of: {r.bill_branch}</>]}
      cancelledText={r.cancelled ? "INVOICE CANCELLED" : null} signLeft="Customer" signRight={`for ${r.seller.name || "the shop"}`}>
      <div style={{ padding: "6px 0" }}>
        <div style={{ color: "#555" }}>Received from</div>
        <div><b>{r.customer_name}</b></div>
        {r.customer_mobile && <div>Mobile: {r.customer_mobile}</div>}
      </div>
      <Received payments={r.payments} received={r.received} before={r.due_before} after={r.due_after} />
      <div style={{ marginTop: 8, fontSize: 10.5, color: "#333" }}>
        The amounts are as recorded on {fmtDate(r.date)}. This receipt acknowledges a payment against Tax Invoice {r.bill_no}; it is not a tax invoice.
      </div>
    </ReceiptPaper>
  );
}

function ReceiptWithInvoice() {
  const { id, event } = useParams();
  const inv = useInvoice(Number(id));
  const sale = useSale(Number(id));
  const brand = useShopBranding();
  let r: ReturnType<typeof collectionReceipt> | null = null;
  let problem = "";
  if (sale.data) {
    try { r = collectionReceipt(sale.data, Number(event)); } catch (e) { problem = (e as Error).message; }
  }
  useEffect(() => { if (r) document.title = `Payment Receipt ${r.receiptNo}`; }, [r?.receiptNo]); // eslint-disable-line react-hooks/exhaustive-deps
  if (inv.error || sale.error || problem) return <PrintState error message={problem || errorMessage(inv.error ?? sale.error, "Receipt not found")} />;
  if (!inv.data || !r || brand.loading) return <PrintState message="" />;
  const b = inv.data.invoice;
  const g = inv.data.settings.general;
  const section = { fontWeight: 700, margin: "6px 0 4px", borderBottom: "1px solid #999" } as const;
  return (
    <ReceiptPaper seller={b.seller} logoUrl={brand.logoUrl} headerText={g.header_text} title="Payment Receipt" subtitle="Not a tax invoice"
      docLines={[<>Receipt No: <b>{r.receiptNo}</b></>, <>Date: {fmtDate(r.date)}</>,
        <>Against Tax Invoice: <b>{r.billNo}</b> dated {fmtDate(r.billDate)}</>, ...(b.order_no ? [<>Order No: <b>{b.order_no}</b></>] : [])]}
      cancelledText={r.cancelled ? `INVOICE CANCELLED${b.cancelled_at ? ` ${fmtDate(b.cancelled_at)}` : ""}` : null}
      signLeft="Customer" signRight={`for ${b.seller.name || "the shop"}`}>
      <div style={{ display: "flex", justifyContent: "space-between", padding: "6px 0", gap: 12 }}>
        <div>
          <div style={{ color: "#555" }}>Received from</div>
          <div><b>{b.buyer.name}</b>{b.buyer.code ? ` (${b.buyer.code})` : ""}</div>
          {b.buyer.mobile && <div>Mobile: {b.buyer.mobile}</div>}
          {b.buyer.address && <div style={{ whiteSpace: "pre-line" }}>{b.buyer.address}</div>}
        </div>
        <div style={{ textAlign: "right" }}>{b.employee_name && <div>Sales person: {b.employee_name}</div>}</div>
      </div>

      {(() => {
        const at = r.atPayment;
        const revised = at.revisedAfter !== null;
        const current = (
          <>
            <table>
              <thead><tr><th style={headCell()}>#</th><th style={headCell()}>Tag</th><th style={headCell()}>Item</th><th style={headCell()}>Purity</th>
                <th style={headCell(true)}>Net Wt (g)</th><th style={headCell(true)}>Amount (₹)</th><th style={headCell()}>Delivered (now)</th></tr></thead>
              <tbody>{b.lines.map((l) => (
                <tr key={l.serial}><td style={cell}>{l.serial}</td><td style={cell}>{l.tag}</td>
                  <td style={cell}>{l.description || l.category}{l.description && l.category ? <div style={{ color: "#555" }}>{l.category}</div> : null}</td>
                  <td style={cell}>{l.purity ?? "—"}</td><td style={cellR}>{Number(l.net_wt).toFixed(3)}</td><td style={cellR}>{fmtMoney(l.amount)}</td>
                  <td style={cell}>{l.delivered ? "Yes" : "Not yet"}</td></tr>))}</tbody>
            </table>
            <table style={{ width: "auto", marginLeft: "auto", marginTop: 4 }}><tbody>
              {sum("Invoice total (incl. GST)", b.bill_total)}
              {Number(b.exchange_value) > 0 && sum("Less: old silver exchange", b.exchange_value)}
              {Number(b.exchange_value) > 0 && sum("Net payable", b.net_payable, true)}
              {revised && sum(r.cancelled ? "Balance due now (cancelled)" : "Balance due now", b.amount_due, true)}
            </tbody></table>
          </>
        );
        return (
          <>
            <div style={section}>{revised ? `A. Receipt details at the time of payment (${fmtDate(r.date)})` : `Receipt details — Tax Invoice ${b.bill_no}`}</div>
            {revised && <div style={{ fontSize: 10.5, marginBottom: 4 }}>Rebuilt from the invoice's revision history: the pieces on the invoice and its total as recorded before the revision of {fmtDate(at.revisedAfter!)}. Per-item amounts at that time are not shown.</div>}
            {revised && (at.items ? (
              <table>
                <thead><tr><th style={headCell()}>#</th><th style={headCell()}>Tag</th><th style={headCell()}>Item</th><th style={headCell()}>Purity</th><th style={headCell(true)}>Net Wt (g)</th></tr></thead>
                <tbody>{at.items.map((x, i) => (
                  <tr key={x.tag + i}><td style={cell}>{i + 1}</td><td style={cell}>{x.tag}</td><td style={cell}>{x.item}</td><td style={cell}>{x.purity ?? "—"}</td>
                    <td style={cellR}>{Number(x.netWt).toFixed(3)}</td></tr>))}</tbody>
              </table>
            ) : <div style={{ fontSize: 10.5 }}>The pieces on the invoice at that time cannot be rebuilt from its revision history; see the current invoice below.</div>)}
            {revised && at.billTotal && (
              <table style={{ width: "auto", marginLeft: "auto", marginTop: 4 }}><tbody>
                {sum("Invoice total then (incl. GST)", at.billTotal)}
                {at.netPayable && at.netPayable !== at.billTotal && sum("Net payable then", at.netPayable, true)}
              </tbody></table>
            )}
            {!revised && current}
            <Received payments={r.payments} received={r.received} before={r.dueBefore} after={r.dueAfter}
              note={r.deliveredNow.length > 0 ? `Delivered with this payment: ${r.deliveredNow.join(", ")}` : undefined} />
            <div style={{ marginTop: 8, fontSize: 10.5, color: "#333" }}>
              {revised ? "Part A is as recorded" : "The amounts received and balances are as recorded"} on {fmtDate(r.date)}. This receipt acknowledges a payment against Tax Invoice {r.billNo}; it is not a tax invoice.
            </div>
            {r.laterChanges.length > 0 && (
              <div style={{ marginTop: 6, fontSize: 10.5, border: "1px solid #999", padding: "4px 6px" }}>
                <b>Since this receipt:</b> {r.laterChanges.join(" ")}
              </div>
            )}
            {revised && (
              <>
                <div style={{ ...section, marginTop: 14 }}>B. Current invoice details (Tax Invoice {b.bill_no}, revised {fmtDate(at.revisedAfter!)}{b.revised_on && b.revised_on.slice(0, 10) !== at.revisedAfter ? ` and ${fmtDate(b.revised_on)}` : ""})</div>
                <div style={{ fontSize: 10.5, marginBottom: 4 }}>For reference only: these are today's invoice figures, not part of this payment.</div>
                {current}
              </>
            )}
          </>
        );
      })()}
    </ReceiptPaper>
  );
}

/** /dealers-transaction/:id/print: the Payment Voucher (shop pays) or Receipt (dealer pays) of a Dealer Transaction
 *  (owner 2026-12-22), A4, in the invoice's layout. Money and metal settlements are shown apart. Printing only reads. */
import { useEffect } from "react";
import { useParams } from "react-router-dom";
import { cell, cellR, headCell, PrintState, ReceiptPaper } from "@/components/ReceiptPaper";
import { errorMessage } from "@/core/api";
import { useShopBranding } from "@/components/receiptBranding";
import { amountInWords, paise } from "@/features/sales/saleRules";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";
import { useDealerTxn } from "./api";
import { type DealerVoucher, dealerVoucher } from "./txnReceipt";

export function DealerVoucherPage() {
  const { id } = useParams();
  const txn = useDealerTxn(Number(id));
  const brand = useShopBranding();
  const v = txn.data ? dealerVoucher(txn.data) : null;
  useEffect(() => { if (v) document.title = `${v.title} ${v.txnNo}`; }, [v?.txnNo]); // eslint-disable-line react-hooks/exhaustive-deps
  if (txn.error) return <PrintState error message={errorMessage(txn.error, "Transaction not found")} />;
  if (!v || brand.loading) return <PrintState message="" />;
  const s = brand.shop;
  const g = (w: string) => (Number(w) ? `${w} g` : "—");
  const gst = Number(v.totals.valueByGst) > 0;
  const r = (x: string) => (Number(x) ? fmtMoney(x) : "—");
  return (
    <ReceiptPaper seller={{ name: s?.name ?? "", address: s?.address ?? "", gstin: s?.gstin ?? "" }} logoUrl={brand.logoUrl} title={v.title}
      subtitle="Dealer settlement · not a tax invoice"
      docLines={[<>Transaction No: <b>{v.txnNo}</b></>, <>Date: {fmtDate(v.date)}</>,
        ...(v.version > 1 ? [<>Version {v.version} (amended; earlier versions reversed)</>] : [])]}
      cancelledText={v.cancelled ? `TRANSACTION CANCELLED${v.cancelled.at ? ` ${fmtDate(v.cancelled.at)}` : ""}` : null}
      signLeft={v.setOff ? "For the dealer" : v.pay ? "Received by (dealer)" : "Paid by (dealer)"} signRight={`for ${s?.name || "the shop"}`}>
      <div style={{ padding: "6px 0" }}>
        <div style={{ color: "#555" }}>{v.setOff ? "Dealer" : v.pay ? "Paid to" : "Received from"}</div>
        <div><b>{v.dealer}</b>{v.code ? ` (${v.code})` : ""}</div>
        {v.cancelled?.reason && <div style={{ color: "#dc2626" }}>Cancelled: {v.cancelled.reason}. Its ledger entries were reversed.</div>}
      </div>

      {v.setOff ? <SetOffRows v={v} g={g} r={r} /> : <>
      <div style={{ fontWeight: 700, margin: "4px 0" }}>1. Money settlement — {v.pay ? "money paid" : "money received"}</div>
      <table>
        <thead><tr><th style={headCell()}>Mode</th><th style={headCell()}>Reference</th><th style={headCell(true)}>Amount (₹)</th></tr></thead>
        <tbody>
          {v.money.length ? v.money.map((p, i) => <tr key={i}><td style={cell}>{p.mode}</td><td style={cell}>{p.reference || "—"}</td><td style={cellR}>{fmtMoney(p.amount)}</td></tr>)
            : <tr><td style={cell} colSpan={3}>No money in this transaction.</td></tr>}
          {v.money.length > 0 && <tr style={{ fontWeight: 700 }}><td style={cell} colSpan={2}>Total money</td><td style={cellR}>{fmtMoney(v.moneyTotal)}</td></tr>}
        </tbody>
      </table>
      {Number(v.moneyTotal) > 0 && <div style={{ fontStyle: "italic", marginTop: 2 }}>{amountInWords(paise(v.moneyTotal))}</div>}

      <div style={{ fontWeight: 700, margin: "10px 0 4px" }}>2. Metal settlement — {v.pay ? "metal given" : "metal received"}</div>
      <table>
        <thead><tr><th style={headCell()}>#</th><th style={headCell(true)}>Gross Wt (g)</th><th style={headCell(true)}>Purity (%)</th><th style={headCell(true)}>Pure Wt (g)</th></tr></thead>
        <tbody>
          {v.metals.length ? v.metals.map((m, i) => <tr key={i}><td style={cell}>{i + 1}</td><td style={cellR}>{m.gross}</td><td style={cellR}>{m.purity}</td><td style={cellR}>{m.pure}</td></tr>)
            : <tr><td style={cell} colSpan={4}>No metal in this transaction.</td></tr>}
          {v.metals.length > 0 && <tr style={{ fontWeight: 700 }}><td style={cell} colSpan={3}>Total pure metal</td><td style={cellR}>{v.metalPure}</td></tr>}
        </tbody>
      </table>

      <div style={{ fontWeight: 700, margin: "10px 0 4px" }}>3. Settled against</div>
      <table>
        <thead><tr><th style={headCell()}>Bill / entry</th><th style={headCell(true)}>Value by money (₹)</th><th style={headCell(true)}>Value by metal (₹)</th>{gst && <th style={headCell(true)}>GST on metal (₹)</th>}
          <th style={headCell(true)}>Metal by metal</th><th style={headCell(true)}>Metal by money</th>{v.conversion && <th style={headCell(true)}>Rate (₹/g)</th>}</tr></thead>
        <tbody>
          {v.rows.map((x, i) => (
            <tr key={i}><td style={cell}>{x.ref}</td><td style={cellR}>{r(x.valueByMoney)}</td><td style={cellR}>{r(x.valueByMetal)}</td>{gst && <td style={cellR}>{r(x.valueByGst)}</td>}
              <td style={cellR}>{g(x.metalByMetal)}</td><td style={cellR}>{g(x.metalByMoney)}</td>
              {v.conversion && <td style={cellR}>{Number(x.valueByMetal) || Number(x.metalByMoney) ? fmtMoney(x.rate ?? v.rate ?? "0") : "—"}</td>}</tr>))}
          <tr style={{ fontWeight: 700 }}><td style={cell}>Total</td><td style={cellR}>{r(v.totals.valueByMoney)}</td><td style={cellR}>{r(v.totals.valueByMetal)}</td>{gst && <td style={cellR}>{r(v.totals.valueByGst)}</td>}
            <td style={cellR}>{g(v.totals.metalByMetal)}</td><td style={cellR}>{g(v.totals.metalByMoney)}</td>{v.conversion && <td style={cell} />}</tr>
        </tbody>
      </table>
      <div style={{ display: "flex", justifyContent: "flex-end", marginTop: 6 }}>
        <table style={{ width: "auto" }}><tbody>
          <tr><td style={{ padding: "3px 12px 3px 0", textAlign: "right" }}>Value settled</td><td style={{ textAlign: "right", fontWeight: 700 }}>₹{fmtMoney(v.totals.value)}</td></tr>
          <tr><td style={{ padding: "3px 12px 3px 0", textAlign: "right" }}>Pure metal settled</td><td style={{ textAlign: "right", fontWeight: 700 }}>{v.totals.metal} g</td></tr>
        </tbody></table>
      </div>
      <div style={{ marginTop: 8, fontSize: 10.5, color: "#333" }}>
        Value by money: rupees of the bill settled with money. Value by metal: rupees settled with metal{v.rate ? ` at ₹${fmtMoney(v.rate)}/g` : ""}.
        Metal by metal: grams settled with metal. Metal by money: grams settled with money{v.rate ? ` at ₹${fmtMoney(v.rate)}/g` : ""}.
      </div>
      </>}
      {v.remark && <div style={{ marginTop: 6, overflowWrap: "anywhere" }}>Remark: {v.remark}</div>}
    </ReceiptPaper>
  );
}

/** An Adjust entry: what the shop owed is set off against what the dealer owed. */
function SetOffRows({ v, g, r }: { v: DealerVoucher; g: (w: string) => string; r: (x: string) => string }) {
  return (
    <>
      <div style={{ fontWeight: 700, margin: "4px 0" }}>Set off against each other</div>
      <table>
        <thead><tr><th style={headCell()}>Bill / entry</th><th style={headCell()}>Was owed by</th><th style={headCell(true)}>Value (₹)</th><th style={headCell(true)}>Metal</th></tr></thead>
        <tbody>
          {v.rows.map((x, i) => <tr key={i}><td style={cell}>{x.ref}</td><td style={cell}>{x.owedBy}</td><td style={cellR}>{r(x.valueByMoney)}</td><td style={cellR}>{g(x.metalByMetal)}</td></tr>)}
          <tr style={{ fontWeight: 700 }}><td style={cell} colSpan={2}>Set off</td><td style={cellR}>{r(v.totals.value)}</td><td style={cellR}>{g(v.totals.metal)}</td></tr>
        </tbody>
      </table>
      <div style={{ marginTop: 8, fontSize: 10.5, color: "#333" }}>Equal amounts on both sides. No money and no metal changed hands, and the total balance did not change.</div>
    </>
  );
}

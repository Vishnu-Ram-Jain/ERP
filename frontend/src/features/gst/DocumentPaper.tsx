import dayjs from "dayjs";
import { CancelledStamp, A4Frame, DigitalHeading, PlainHeader, type SheetImages } from "@/features/sales/InvoiceSheet";
import { gapPt, pageBodyMm, registeredSeller, type SheetMode } from "@/features/sales/invoiceFormat";
import { m, w3 } from "@/features/sales/invoiceParts";
import type { PrintSettings } from "@/features/sales/invoiceTypes";
import { amountInWords, paise } from "@/features/sales/saleRules";
import type { DocumentPrint, Paper } from "./api";
import { ddmmyyyy, paperRows } from "./gstRules";

const PARTY: Record<string, string> = { INV: "Billed to", CN: "Issued to", DN: "Issued to", MI: "Billed to", SI: "Supplier", PV: "Bought from" };
const RELATION: Record<string, string> = { adjusts: "Against invoice", replaces: "Replaces", added_to: "Added to bill" };

/** A Credit Note, Debit Note, Metal Invoice, Self-Invoice or Purchase Voucher on A4, from its saved copy. */
export function DocumentPaper({ paper: p, settings, mode, images = {}, status, cancelledOn, details = [] }: {
  paper: Paper; settings: PrintSettings; mode: SheetMode; images?: SheetImages; status: string; cancelledOn?: string | null;
  details?: DocumentPrint["details"];
}) {
  const registered = registeredSeller(p.seller, mode);
  const voucher = p.doc_type === "PV";
  const note = p.doc_type === "CN" || p.doc_type === "DN";
  const inter = p.supply === "inter";
  const last = details[details.length - 1];
  return (
    <A4Frame settings={settings} mode={mode} images={images} terms={false}>
      <div className="inv-body" data-page-mm={pageBodyMm(mode, settings.physical)}>
        {mode === "plain" && <PlainHeader settings={settings} seller={p.seller} logo={images.logo} />}
        {mode === "digital" && <DigitalHeading settings={settings} artwork={images.heading} />}
        {status === "cancelled" && <CancelledStamp />}
        <div style={{ textAlign: "center", padding: `${gapPt("aboveTitle")} 0 ${gapPt("belowTitle")}` }}>
          <div style={{ fontWeight: 700, fontSize: "11pt", letterSpacing: ".06em", textTransform: "uppercase" }}>{p.title}</div>
          {voucher && <div style={{ fontSize: "7.5pt", fontWeight: 700 }}>INTERNAL DOCUMENT: NOT PART OF A GST RETURN</div>}
          {status === "superseded" && <div style={{ fontSize: "8pt", fontWeight: 700, color: "#b91c1c" }}>EARLIER REVISION: replaced by a later one</div>}
        </div>
        <div style={{ display: "flex", justifyContent: "space-between", gap: "6mm", alignItems: "flex-start" }}>
          <div style={{ minWidth: 0 }}>
            <div style={{ color: "#6b7280", fontSize: "8pt" }}>{PARTY[p.doc_type]}</div>
            <div><b>{p.party.name}</b>{p.party.code ? <span style={{ color: "#6b7280" }}> ({p.party.code})</span> : null}</div>
            {p.party.mobile && <div><b>Ph:</b> {p.party.mobile}</div>}
            <div style={{ whiteSpace: "pre-line" }}>{p.party.address || (note ? "Address: not recorded" : "")}</div>
            {p.party.state && <div>State: {p.party.state}</div>}
            {p.party.gstin && <div><b>GSTIN:</b> {p.party.gstin}</div>}
            {last && <div style={{ marginTop: "1mm", padding: "1mm 1.6mm", border: ".5pt solid #9ca3af", fontSize: "8.5pt" }}>
              <b>Details added on {dayjs(last.created_at).format("DD-MM-YYYY")}:</b> {last.party_address}, {last.state}</div>}
          </div>
          <div style={{ textAlign: "right", flexShrink: 0 }}>
            <div><b>NO: {p.doc_no}{p.revision_no > 1 ? ` (Revision ${p.revision_no})` : ""}</b></div>
            <div><b>DATE: {ddmmyyyy(p.document_date)}</b></div>
            {p.seller.gstin && <div><b>GSTIN: {p.seller.gstin}</b></div>}
            {registered && <div style={{ fontSize: "8pt", maxWidth: "78mm", marginLeft: "auto" }}><b>{registered[0]}</b>{registered[1] && `, ${registered[1]}`}</div>}
            {p.originals.map((o, i) => <div key={i}>{RELATION[o.relation] ?? "Against"}: <b>{o.no}</b>{o.date ? ` dated ${ddmmyyyy(o.date)}` : ""}</div>)}
            {p.source_ref && !p.originals.some((o) => o.no === p.source_ref) && <div>{voucher ? "Bill" : "Reference"}: <b>{p.source_ref}</b></div>}
            {p.supplier_invoice_no && <div>Supplier's bill: <b>{p.supplier_invoice_no}</b>{p.supplier_invoice_date ? ` dated ${ddmmyyyy(p.supplier_invoice_date)}` : ""}</div>}
            {status === "cancelled" && <div style={{ color: "#b91c1c", fontWeight: 700 }}>CANCELLED{cancelledOn ? ` ${dayjs(cancelledOn).format("DD-MM-YYYY")}` : ""}</div>}
          </div>
        </div>
        <table className="inv-items" style={{ marginTop: gapPt("aboveItems") }}>
          <thead><tr>
            <th style={{ textAlign: "left" }}>S.No</th><th style={{ textAlign: "left" }}>Description</th>
            {!voucher && <th style={{ textAlign: "left" }}>HSN / SAC</th>}
            <th className="inv-num">Net Wt (g)</th>{voucher && <th className="inv-num">Purity %</th>}
            {p.rate_per_gram && <th className="inv-num">Rate (₹/g)</th>}
            <th className="inv-num">{voucher ? "Value (₹)" : "Taxable (₹)"}</th>
            {!voucher && <><th className="inv-num">{inter ? "IGST (₹)" : "CGST + SGST (₹)"}</th><th className="inv-num">Total (₹)</th></>}
          </tr></thead>
          <tbody>{p.lines.map((l) => (
            <tr key={l.serial}>
              <td>{l.serial}</td><td>{l.description}</td>{!voucher && <td>{l.hsn}</td>}
              <td className="inv-num">{l.net && Number(l.net) > 0 && Number(l.quantity) > 0 ? w3(l.net) : ""}</td>
              {voucher && <td className="inv-num">{l.purity ? Number(l.purity) : ""}</td>}
              {p.rate_per_gram && <td className="inv-num">{m(p.rate_per_gram)}</td>}
              <td className="inv-num">{m(l.taxable)}</td>
              {!voucher && <><td className="inv-num">{m(Number(l.cgst) + Number(l.sgst) + Number(l.igst))}</td><td className="inv-num">{m(l.total)}</td></>}
            </tr>))}</tbody>
        </table>
        <div className="inv-closing-space" aria-hidden />
        <div className="inv-closing">
          <div style={{ display: "flex", justifyContent: "space-between", gap: "6mm" }}>
            <div style={{ flex: 1, minWidth: 0, fontSize: "9pt" }}>
              <div style={{ fontWeight: 700 }}>({amountInWords(paise(p.total))})</div>
              {p.reason && <div style={{ marginTop: "2mm" }}><b>Reason:</b> {p.reason}</div>}
              {p.settles && p.settles.length > 0 && <div style={{ marginTop: "2mm" }}><b>Given in settlement of:</b> {p.settles.join(", ")}</div>}
              {p.note && <div style={{ marginTop: "2mm" }}>{p.note}</div>}
              {p.reverse_charge && <div style={{ marginTop: "2mm" }}><b>Tax payable on reverse charge: Yes</b></div>}
              {!p.gst_effective && <div style={{ marginTop: "2mm" }}><b>Issued after the last date for a GST credit note: the GST already paid does not change.</b></div>}
            </div>
            <table className="inv-totals" style={{ minWidth: "72mm" }}><tbody>{paperRows(p).map((r) => (
              <tr key={r.label} className={r.strong ? "strong" : undefined}><td style={{ textAlign: "right" }}>{r.label}</td><td className="inv-num" style={{ width: "28mm" }}>{m(r.value)}</td></tr>))}</tbody></table>
          </div>
          <div style={{ marginTop: "14mm", display: "flex", justifyContent: "space-between", alignItems: "flex-end", fontSize: "9pt" }}>
            <div>{voucher ? "CUSTOMER SIGN" : "RECEIVER SIGN"}</div>
            <div style={{ textAlign: "right" }}>For <b>{p.seller.trade_name || p.seller.name || "—"}</b>{settings.general.signature_label ? <div style={{ fontSize: "8pt", color: "#4b5563" }}>{settings.general.signature_label}</div> : null}</div>
          </div>
          {!voucher && <div style={{ borderTop: "1pt solid #374151", marginTop: "2mm", paddingTop: "1.5mm", fontSize: "8pt" }}>
            <b>Place of Supply:</b> {p.place_of_supply ? `${p.place_of_supply} (${inter ? "Inter-state supply" : "Intra-state supply"})` : "not recorded on the original bill"}</div>}
        </div>
      </div>
    </A4Frame>
  );
}

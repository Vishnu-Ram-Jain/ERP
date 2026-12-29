import { useEffect, useRef, type CSSProperties, type ReactNode } from "react";
import dayjs from "dayjs";
import type { Invoice, PrintSettings } from "./invoiceTypes.ts";
import { CELL, m, NUMERIC, repairCell, totalRows, w3 } from "./invoiceParts";
import {
  DIGITAL, documentDescription, gapPt, pageBodyMm, parseTerms, placeOfSupply, registeredSeller, silverRateLine,
  type SheetMode,
} from "./invoiceFormat";
import { fitClosing } from "./invoicePaging";
import { amountInWords, paise } from "./saleRules";

/**
 * The A4 sale invoice (owner 2026-12-24): one layout of the bill's saved figures, in three presentations
 * (invoiceFormat.ts): the physical print on the pre-printed letterhead, the physical print on plain paper, and the
 * branded digital copy (PDF, WhatsApp). Amounts come from the bill's own saved copies (decision 4); the columns,
 * sections and wording from the current settings. The invoice data has no cost field, so nothing can print one.
 */
const GOLD = "#C9971C";
const GREEN = "#0F3D2E";
const INK = "#1f2937";

const CSS = `
.inv-sheet { color: ${INK}; font-family: Arial, Helvetica, sans-serif; font-size: 10pt; line-height: 1.3; }
.inv-sheet table { border-collapse: collapse; }
.inv-items { width: 100%; }
.inv-items th { font-size: 8.5pt; text-transform: uppercase; letter-spacing: .02em; font-weight: 700; padding: 1.4mm 1.6mm;
  border-top: .8pt solid #374151; border-bottom: .8pt solid #374151; vertical-align: bottom; }
.inv-items td { padding: 1.2mm 1.6mm; border-bottom: .4pt solid #c7cbd1; vertical-align: top; }
.inv-items tr { break-inside: avoid; }
.inv-items thead { display: table-header-group; }
.inv-num { text-align: right; white-space: nowrap; }
.inv-totals td { padding: .7mm 1.6mm; }
.inv-totals tr.strong td { font-weight: 700; border-top: .5pt solid #9ca3af; }
.inv-body { position: relative; }
.inv-closing, .inv-closing-space { break-inside: avoid; }
.inv-closing { padding-top: 4mm; }
.inv-body[data-fitted] .inv-closing { position: absolute; left: 0; right: 0; bottom: 0; }
.inv-terms-line { margin: 0 0 1.2mm; }
.inv-screen-band { display: none !important; }
@media screen { .inv-screen-band { display: grid !important; place-items: center; } }
.inv-wm, .inv-foot { position: absolute; }
@media print {
  .inv-page { width: auto !important; min-height: 0 !important; padding: 0 !important; box-shadow: none !important; margin: 0 !important; }
  .inv-wm, .inv-foot { position: fixed; }
  .inv-terms-page { break-before: page; }
}
`;

export interface SheetImages { logo?: string | null; heading?: string | null; watermark?: string | null }

export function InvoiceSheet({ invoice: inv, settings, mode, images = {}, coupon, preview = false }: {
  invoice: Invoice; settings: PrintSettings; mode: SheetMode; images?: SheetImages;
  /** The code of the bill's coupon: it names the discount line (ERP-DEV-094). */
  coupon?: string;
  /** The settings preview: seller details from the settings being edited (a saved bill prints its own copy). */
  preview?: boolean;
}) {
  const g = settings.general;
  const sec = settings.sections;
  const rateLine = silverRateLine(inv, sec);
  const phys = settings.physical;
  const digital = mode === "digital";
  const seller: Invoice["seller"] = preview ? { name: g.company_name, address: g.address, gstin: g.gstin } : inv.seller;
  const registered = registeredSeller(seller, mode);
  const cancelled = inv.status === "cancelled";
  const cols = settings.columns.filter((c) => c.visible);
  const hasDescription = cols.some((c) => c.key === "description");
  const description = documentDescription(inv);

  const body = (
    <div className="inv-body" data-page-mm={pageBodyMm(mode, phys)}>
      {mode === "plain" && <PlainHeader settings={settings} seller={seller} logo={images.logo} />}
      {digital && <DigitalHeading settings={settings} artwork={images.heading} />}
      {cancelled && <CancelledStamp />}

      <div style={{ textAlign: "center", padding: `${gapPt("aboveTitle")} 0 ${gapPt("belowTitle")}` }}>
        <div style={{ fontWeight: 700, fontSize: "11pt", letterSpacing: ".06em", textTransform: "uppercase" }}>{inv.statement ? "Bill Statement" : g.invoice_title || "Tax Invoice"}</div>
        {description && <div style={{ fontSize: "7.5pt", fontWeight: 700, textTransform: "uppercase", letterSpacing: ".05em" }}>{description}</div>}
      </div>

      <div style={{ display: "flex", justifyContent: "space-between", gap: "6mm", alignItems: "flex-start" }}>
        <div style={{ minWidth: 0 }}>
          <div><b>Mr./Ms. {inv.buyer.name}</b>{inv.buyer.code ? <span style={{ color: "#6b7280" }}> ({inv.buyer.code})</span> : null}</div>
          {sec.customer_contact && inv.buyer.mobile && <div><b>Ph:</b> {inv.buyer.mobile}</div>}
          {sec.customer_contact && inv.buyer.address && <div style={{ whiteSpace: "pre-line" }}>{inv.buyer.address}</div>}
          {inv.buyer.state && <div>State: {inv.buyer.state}</div>}
          {inv.buyer.gstin && <div><b>GSTIN:</b> {inv.buyer.gstin}</div>}
          {inv.delivery_address && <div style={{ whiteSpace: "pre-line" }}><b>Delivery address:</b> {inv.delivery_address}</div>}
        </div>
        <div style={{ textAlign: "right", flexShrink: 0 }}>
          <div><b>{inv.statement ? "BILL NO" : "INVOICE NO"}: {inv.bill_no}{Number(inv.revision_no) > 1 ? ` (Revision ${inv.revision_no})` : ""}</b></div>
          <div><b>DATE: {dayjs(inv.bill_date).format("DD-MM-YYYY")}{inv.bill_time ? ` / ${inv.bill_time}` : ""}</b></div>
          {seller.gstin && <div><b>GSTIN: {seller.gstin}</b></div>}
          {registered && <div style={{ fontSize: "8pt", maxWidth: "78mm", marginLeft: "auto" }}><b>{registered[0]}</b>{registered[1] && `, ${registered[1]}`}</div>}
          {inv.added_to && <div>Added to bill <b>{inv.added_to}</b></div>}
          {inv.replaces && <div>Replaces invoice <b>{inv.replaces}</b></div>}
          {inv.supply_date && <div>Date of sale: <b>{dayjs(inv.supply_date).format("DD-MM-YYYY")}</b></div>}
          {inv.order_no && <div>Order No: <b>{inv.order_no}</b></div>}
          {inv.due_date && Number(inv.amount_due) > 0 && <div>Due Date: <b>{dayjs(inv.due_date).format("DD-MM-YYYY")}</b></div>}
          {!cancelled && inv.revised_on && <div style={{ fontWeight: 700 }}>Revised on {dayjs(inv.revised_on).format("DD-MM-YYYY")}</div>}
          {cancelled && <div style={{ color: "#b91c1c", fontWeight: 700 }}>CANCELLED{inv.cancelled_at ? ` ${dayjs(inv.cancelled_at).format("DD-MM-YYYY")}` : ""}</div>}
          {rateLine && <div>{rateLine}</div>}
          {sec.delivery_info && <div>Delivery: {({ delivered: "Delivered", partly_delivered: "Partly delivered", not_delivered: "Not delivered" } as Record<string, string>)[inv.delivery_status] ?? inv.delivery_status}</div>}
        </div>
      </div>

      <table className="inv-items" style={{ marginTop: gapPt("aboveItems") }}>
        <thead><tr>{cols.map((c) => <th key={c.key} className={NUMERIC.has(c.key) ? "inv-num" : undefined} style={{ textAlign: NUMERIC.has(c.key) ? "right" : "left" }}>{c.heading}</th>)}</tr></thead>
        <tbody>
          {inv.lines.map((l) => (
            <tr key={l.serial}>{cols.map((c) => <td key={c.key} className={NUMERIC.has(c.key) ? "inv-num" : undefined}>{(CELL[c.key] ?? (() => ""))(l)}</td>)}</tr>
          ))}
          {inv.repair_charge != null && (
            <tr>{cols.map((c) => <td key={c.key} className={NUMERIC.has(c.key) ? "inv-num" : undefined}>{repairCell(c.key, inv, hasDescription)}</td>)}</tr>
          )}
        </tbody>
      </table>

      {sec.exchange_breakdown && inv.exchange.length > 0 && (
        <table className="inv-items" style={{ marginTop: gapPt("aboveOldSilver") }}>
          <thead>
            <tr><th colSpan={8} style={{ textAlign: "left", borderTop: "none", textTransform: "none", fontSize: "9pt" }}>Old silver received (purchase)</th></tr>
            <tr>{["S.No", "Description", "Gross Wt (g)", "Less (g)", "Net Wt (g)", "Purity %", "Rate (₹/g)", "Amount (₹)"].map((h, i) => <th key={h} style={{ textAlign: i < 2 ? "left" : "right" }}>{h}</th>)}</tr>
          </thead>
          <tbody>{inv.exchange.map((x) => (
            <tr key={x.serial}>
              <td>{x.serial}</td><td>{x.description || "Old silver"}</td>
              <td className="inv-num">{w3(x.gross_wt)}</td><td className="inv-num">{w3(x.less_wt)}</td>
              <td className="inv-num">{w3(x.net_wt)}</td><td className="inv-num">{Number(x.purity_pct)}</td>
              <td className="inv-num">{m(x.rate_per_g)}</td><td className="inv-num">{m(x.value)}</td>
            </tr>))}</tbody>
        </table>
      )}

      <div className="inv-closing-space" aria-hidden />
      <div className="inv-closing">
        <div style={{ display: "flex", justifyContent: "space-between", gap: "6mm" }}>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontWeight: 700, fontSize: "9pt" }}>({amountInWords(paise(inv.bill_total))})</div>
            {sec.payment_breakdown && inv.payments.length > 0 && (
              <div style={{ marginTop: "2mm" }}>
                {inv.payments.map((p, i) => (
                  <div key={i}><b>{p.mode} [{p.kind === "refund" ? "Refunded" : "Received"}]</b> : ₹{m(p.amount)}
                    {sec.payment_references && p.reference ? ` (${p.reference})` : ""} · {dayjs(p.date).format("DD-MM-YYYY")}</div>
                ))}
              </div>
            )}
          </div>
          <table className="inv-totals" style={{ minWidth: "72mm" }}>
            <tbody>{totalRows(inv, sec, coupon).map((r) => (
              <tr key={r.label} className={r.strong ? "strong" : undefined}><td style={{ textAlign: "right" }}>{r.label}</td><td className="inv-num" style={{ width: "28mm" }}>{m(r.value)}</td></tr>
            ))}</tbody>
          </table>
        </div>

        {sec.footer && g.footer_message && <div style={{ marginTop: "3mm", textAlign: "center", fontSize: "9pt" }}>{g.footer_message}</div>}

        <div style={{ marginTop: "12mm" }}>
          {sec.signature && (
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-end", gap: "6mm", fontSize: "9pt" }}>
              <div>SALESMAN SIGN{inv.employee_name ? <> : <b>{inv.employee_name}</b></> : ""}</div>
              <div>CUSTOMER SIGN</div>
              <div style={{ textAlign: "right" }}>For <b>{seller.trade_name || seller.name || "—"}</b>{g.signature_label ? <div style={{ fontSize: "8pt", color: "#4b5563" }}>{g.signature_label}</div> : null}</div>
            </div>
          )}
          <div style={{ borderTop: "1pt solid #374151", marginTop: "2mm", paddingTop: "1.5mm", display: "flex", justifyContent: "space-between", gap: "6mm", fontSize: "8pt" }}>
            <div><b>Place of Supply:</b> {placeOfSupply(inv)}</div>
            <div><b>(Certified that the particulars given above are true and correct.)</b></div>
          </div>
        </div>
      </div>
    </div>
  );

  return <A4Frame settings={settings} mode={mode} images={images} terms={sec.terms} preview={preview}>{body}</A4Frame>;
}

/** The A4 page of every sale and tax document: the reserved letterhead areas, the watermark, the contact footer and
 *  the Terms. The document itself is the child (one ``.inv-body``). */
export function A4Frame({ settings, mode, images = {}, terms: withTerms, preview = false, children: body }: {
  settings: PrintSettings; mode: SheetMode; images?: SheetImages; terms: boolean; preview?: boolean; children: ReactNode;
}) {
  const phys = settings.physical;
  const dig = settings.digital;
  const digital = mode === "digital";
  const terms = withTerms ? parseTerms(settings.general.terms) : [];
  const watermark = digital && dig.show_watermark ? (images.watermark ?? images.logo ?? null) : null;

  // The closing block sits at the bottom of the last invoice page (invoicePaging.ts); measured again when an image or
  // font arrives, and just before printing.
  const sheet = useRef<HTMLDivElement>(null);
  useEffect(() => { fitClosing(sheet.current); });
  useEffect(() => {
    const el = sheet.current;
    const fit = () => fitClosing(el);
    void document.fonts?.ready.then(fit);
    el?.addEventListener("load", fit, true);
    window.addEventListener("beforeprint", fit);
    return () => { el?.removeEventListener("load", fit, true); window.removeEventListener("beforeprint", fit); };
  }, []);

  // On screen the page has A4's shape, with the print margins as padding (the reserved letterhead areas shaded).
  const pad = mode === "letterhead" ? `${phys.top_mm}mm ${phys.right_mm}mm ${phys.bottom_mm}mm ${phys.left_mm}mm`
    : mode === "plain" ? `10mm ${phys.right_mm}mm 12mm ${phys.left_mm}mm` : `0 0 ${DIGITAL.numberStripMm}mm 0`;
  const page: CSSProperties = {
    position: "relative", background: "#fff", boxSizing: "border-box", margin: "0 auto", width: "210mm",
    minHeight: "297mm", padding: pad, boxShadow: "0 1px 6px rgba(0,0,0,0.18)", overflow: "hidden",
  };

  return (
    <div className="inv-sheet" ref={sheet}>
      <style>{CSS}</style>
      <div className={`inv-page inv-${mode}`} style={page}>
        {mode === "letterhead" && <ReservedBands physical={phys} />}
        {watermark && <Watermark src={watermark} opacity={dig.watermark_opacity} />}
        {digital && dig.show_contact_footer && <ContactFooter contact={settings.contact} />}
        {digital ? (
          // The frame repeats its head and foot on every printed page: the top space, and room for the contact footer.
          <table style={{ width: "100%", position: "relative", zIndex: 2 }}>
            <thead><tr><td style={{ padding: 0 }}><div style={{ height: `${DIGITAL.topMm}mm` }} /></td></tr></thead>
            <tfoot><tr><td style={{ padding: 0 }}><div style={{ height: `${DIGITAL.footerMm + DIGITAL.footerGapMm}mm` }} /></td></tr></tfoot>
            <tbody>
              <tr><td style={{ padding: `0 ${DIGITAL.sideMm}mm` }}>{body}</td></tr>
              {terms.length > 0 && (
                <tr className="inv-terms-page"><td style={{ padding: `0 ${DIGITAL.sideMm}mm` }}>
                  <TermsPage lines={terms} preview={preview} />
                </td></tr>
              )}
            </tbody>
          </table>
        ) : (
          <div style={{ position: "relative", zIndex: 2 }}>
            {body}
            {mode === "plain" && terms.length > 0 && <div className="inv-terms-page"><TermsPage lines={terms} preview={preview} /></div>}
          </div>
        )}
      </div>
    </div>
  );
}

export function PlainHeader({ settings, seller, logo }: { settings: PrintSettings; seller: Invoice["seller"]; logo?: string | null }) {
  const g = settings.general;
  return (
    <div style={{ display: "flex", gap: "4mm", alignItems: "center", borderBottom: "1.2pt solid #111", paddingBottom: "2mm", marginBottom: "3mm" }}>
      {g.show_logo && logo && <img src={logo} alt="" style={{ maxHeight: "18mm", maxWidth: "36mm" }} />}
      <div style={{ flex: 1 }}>
        <div style={{ fontSize: "15pt", fontWeight: 700 }}>{seller.name || "—"}</div>
        <div style={{ whiteSpace: "pre-line" }}>{seller.address}</div>
        {g.header_text && <div style={{ whiteSpace: "pre-line" }}>{g.header_text}</div>}
      </div>
    </div>
  );
}

export function DigitalHeading({ settings, artwork }: { settings: PrintSettings; artwork?: string | null }) {
  const d = settings.digital;
  if (artwork) {
    return <div style={{ textAlign: "center", marginBottom: "2mm" }}><img src={artwork} alt="" style={{ maxHeight: "34mm", maxWidth: "120mm" }} /></div>;
  }
  return (
    <div style={{ textAlign: "center", color: GOLD, marginBottom: "2mm" }}>
      {d.heading_line1 && <div style={{ fontFamily: "'Cinzel Decorative', Georgia, serif", fontSize: "26pt", lineHeight: 1.05, letterSpacing: ".02em" }}>{d.heading_line1}</div>}
      {d.heading_line2 && (
        <div style={{ display: "inline-block", borderTop: `1pt solid ${GOLD}`, marginTop: "1mm", padding: "1mm 4mm 0", fontWeight: 700, fontSize: "14pt", letterSpacing: ".12em" }}>{d.heading_line2}</div>
      )}
      {d.tagline && <div style={{ fontFamily: "Georgia, 'Times New Roman', serif", fontWeight: 700, fontSize: "10.5pt", marginTop: ".5mm" }}>{d.tagline}</div>}
    </div>
  );
}

function Watermark({ src, opacity }: { src: string; opacity: number }) {
  // Centred on every page (fixed when printed), scaled to fit 150 × 170 mm without distortion, behind the text.
  return (
    <div className="inv-wm" aria-hidden style={{ inset: 0, display: "flex", alignItems: "center", justifyContent: "center", pointerEvents: "none", zIndex: 0 }}>
      <img src={src} alt="" style={{ maxWidth: "150mm", maxHeight: "170mm", width: "auto", height: "auto", objectFit: "contain", opacity: Math.min(40, Math.max(3, opacity)) / 100 }} />
    </div>
  );
}

const Icon = ({ children }: { children: ReactNode }) => (
  <span style={{ display: "inline-grid", placeItems: "center", width: "4.6mm", height: "4.6mm", borderRadius: "50%", background: GOLD, color: "#fff", fontSize: "7pt", marginRight: "1.5mm", verticalAlign: "middle" }}>{children}</span>
);

function ContactFooter({ contact }: { contact: PrintSettings["contact"] }) {
  const phones = [contact.phone1, contact.phone2].filter(Boolean).join(", ");
  if (!phones && !contact.email && !contact.address) return null;
  return (
    <div className="inv-foot" style={{ left: 0, right: 0, bottom: 0, height: `${DIGITAL.footerMm}mm`, display: "flex", flexDirection: "column", justifyContent: "center", alignItems: "center", gap: "1.5mm", color: GREEN, fontSize: "10pt", zIndex: 1 }}>
      <div style={{ display: "flex", gap: "10mm", flexWrap: "wrap", justifyContent: "center" }}>
        {phones && <span><Icon>✆</Icon>{phones}</span>}
        {contact.email && <span><Icon>✉</Icon>{contact.email}</span>}
      </div>
      {contact.address && <div><Icon>⌖</Icon>{contact.address}</div>}
    </div>
  );
}

function TermsList({ lines }: { lines: ReturnType<typeof parseTerms> }) {
  return (
    <div style={{ marginTop: "1.5mm" }}>
      {lines.map((l, i) => l.kind === "heading"
        ? <div key={i} style={{ fontWeight: 700, color: GREEN, margin: i ? "2.2mm 0 .8mm" : "0 0 .8mm" }}>{l.text}</div>
        : l.kind === "bullet"
          ? <div key={i} className="inv-terms-line" style={{ display: "flex", gap: "2mm", paddingLeft: "1mm" }}><span>•</span><span>{l.text}</span></div>
          : <div key={i} className="inv-terms-line">{l.text}</div>)}
    </div>
  );
}

function TermsPage({ lines, preview }: { lines: ReturnType<typeof parseTerms>; preview: boolean }) {
  return (
    <div style={{ paddingTop: preview ? "6mm" : "12mm", color: GREEN, fontSize: "10pt", lineHeight: 1.4 }}>
      {preview && <div style={{ borderTop: "1px dashed #9ca3af", margin: "0 0 6mm", textAlign: "center", fontSize: "8pt", color: "#6b7280" }}>next page</div>}
      <div style={{ fontWeight: 700, fontSize: "11pt", marginBottom: "3mm" }}>Terms and Conditions :</div>
      <TermsList lines={lines} />
    </div>
  );
}

function ReservedBands({ physical }: { physical: PrintSettings["physical"] }) {
  // Screen only: where the sheet's printed heading and contact footer are. Nothing here is printed.
  const band = (style: CSSProperties, label: string) => (
    <div className="inv-screen-band" style={{ position: "absolute", left: 0, right: 0, background: "repeating-linear-gradient(45deg,#fef3c7,#fef3c7 6px,#fde68a 6px,#fde68a 12px)", opacity: 0.55, fontSize: 11, color: "#92400e", ...style }}>{label}</div>
  );
  return (
    <>
      {physical.top_mm > 0 && band({ top: 0, height: `${physical.top_mm}mm` }, `Pre-printed heading — ${physical.top_mm} mm kept free`)}
      {physical.bottom_mm > 0 && band({ bottom: 0, height: `${physical.bottom_mm}mm` }, `Pre-printed footer — ${physical.bottom_mm} mm kept free`)}
    </>
  );
}

export function CancelledStamp() {
  return (
    <div aria-hidden className="inv-stamp" style={{ position: "absolute", left: 0, right: 0, top: "60mm", display: "grid", placeItems: "center", pointerEvents: "none", zIndex: 3 }}>
      <div style={{ transform: "rotate(-30deg)", fontSize: "60pt", color: "rgba(220,38,38,0.22)", fontWeight: 800, border: "5pt solid rgba(220,38,38,0.22)", padding: "0 8mm" }}>CANCELLED</div>
    </div>
  );
}

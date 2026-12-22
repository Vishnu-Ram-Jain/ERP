/**
 * The printed coupons: A4 portrait sheets of 8 (2 × 4), sized in millimetres, the same on screen and on paper.
 * Long texts are set smaller, never cut: they can hold a condition of the offer.
 * It shows only what the server sent (the exact values of each coupon), so what was printed is what was recorded.
 */
import type { CouponDesign, CouponValues } from "./api";
import { sheets } from "./couponRules";

/** The page's printable area with the 8 mm margin of `PAGE_CSS`: 194 × 281 mm. */
export const PAGE_CSS = "@page { size: A4 portrait; margin: 8mm; }";
const SHEET_W = 194, SHEET_H = 280;

const date = (iso: string) => iso.split("-").reverse().join("-");
export const rupeesText = (v: string) => {
  const n = Number(v);
  return `₹${n.toLocaleString("en-IN", Number.isInteger(n) ? {} : { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
};

export function CouponCard({ values: v, design: d, shopName, logoUrl }: {
  values: CouponValues; design: CouponDesign; shopName: string; logoUrl?: string;
}) {
  const later = v.valid_from !== v.issued_on;
  return (
    <div data-coupon={v.serial} style={{ boxSizing: "border-box", width: "97mm", height: "70mm", padding: "3mm", overflow: "hidden",
      outline: d.cut_lines ? "0.2mm dashed #9ca3af" : undefined, outlineOffset: "-0.1mm", color: "#111827", background: "#fff",
      fontFamily: "'Segoe UI', Arial, sans-serif", lineHeight: 1.25 }}>
      <div style={{ boxSizing: "border-box", height: "100%", border: `0.5mm solid ${d.accent}`, borderRadius: "2mm", padding: "2.5mm 3mm",
        display: "flex", flexDirection: "column", justifyContent: "space-between" }}>
        <div style={{ display: "flex", alignItems: "center", gap: "2.5mm", minHeight: "9mm" }}>
          {d.show_logo && logoUrl && <img src={logoUrl} alt="" style={{ maxHeight: "9mm", maxWidth: "24mm", objectFit: "contain" }} />}
          <div style={{ flex: 1, minWidth: 0 }}>
            {d.show_shop_name && shopName && <div style={{ fontSize: "3.6mm", fontWeight: 700, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{shopName}</div>}
            <div style={{ fontSize: "2.9mm", color: d.accent, fontWeight: 600 }}>{d.title}</div>
          </div>
        </div>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "3mm" }}>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontSize: v.description.length > 60 ? "2.6mm" : "3.1mm", overflowWrap: "anywhere" }}>{v.description}</div>
            {v.min_bill && <div style={{ fontSize: "2.6mm", color: "#374151", marginTop: "0.8mm" }}>On a bill of {rupeesText(v.min_bill)} or more</div>}
          </div>
          <div style={{ textAlign: "right", whiteSpace: "nowrap", color: d.accent }}>
            <div style={{ fontSize: "2.5mm" }}>Discount of</div>
            <div style={{ fontSize: rupeesText(v.amount).length > 9 ? "6mm" : "8.5mm", fontWeight: 800, lineHeight: 1.05 }}>{rupeesText(v.amount)}</div>
            <div style={{ fontSize: "2.5mm" }}>before GST</div>
          </div>
        </div>
        <div style={{ border: `0.3mm dashed ${d.accent}`, borderRadius: "1mm", textAlign: "center", padding: "1.2mm", fontSize: v.code.length > 20 ? "3.8mm" : "5mm",
          fontWeight: 700, fontFamily: "Consolas, 'Courier New', monospace", letterSpacing: "0.3mm" }}>{v.code}</div>
        <div style={{ fontSize: "2.6mm" }}>
          <div style={{ display: "flex", justifyContent: "space-between", fontWeight: 600 }}>
            <span>{later ? `Valid from ${date(v.valid_from)}` : `Issued ${date(v.issued_on)}`}</span>
            <span>Valid until {date(v.valid_until)}</span>
          </div>
          <div style={{ display: "flex", justifyContent: "space-between", gap: "2mm", color: "#4b5563", marginTop: "0.8mm" }}>
            <span style={{ fontSize: d.terms.length > 100 ? "2.1mm" : undefined, overflowWrap: "anywhere" }}>{d.terms}</span>
            {d.show_lot_no && <span style={{ whiteSpace: "nowrap" }}>{v.lot_no}/{v.serial}</span>}
          </div>
        </div>
      </div>
    </div>
  );
}

export function CouponSheets({ items, ...rest }: {
  items: { position: number; values: CouponValues }[]; design: CouponDesign; shopName: string; logoUrl?: string;
}) {
  return (
    <>
      {sheets(items).map((page, n, all) => (
        <div key={n} className="coupon-sheet" style={{ width: `${SHEET_W}mm`, height: `${SHEET_H}mm`, margin: "0 auto", background: "#fff",
          display: "grid", gridTemplateColumns: "97mm 97mm", gridAutoRows: "70mm", alignContent: "start",
          breakAfter: n < all.length - 1 ? "page" : "auto", breakInside: "avoid" }}>
          {page.map((i) => <CouponCard key={i.position} values={i.values} {...rest} />)}
        </div>
      ))}
    </>
  );
}

export const SAMPLE_COUPON: CouponValues = {
  code: "SLV-7K4M-Q9XT", lot_no: "CL001", serial: 1, amount: "500.00", min_bill: "2000.00", issued_on: "2026-12-21",
  valid_from: "2026-12-21", valid_until: "2027-01-31", description: "Festival Special Offer",
};

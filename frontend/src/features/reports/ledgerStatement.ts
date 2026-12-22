/**
 * Dealer Ledger Account (owner 2026-12-20, point 7): one dealer's ledger for a financial year in the
 * usual "Ledger Account" layout (the owner's example: a vendor's statement). Opening balance brought
 * forward, every entry with To (Debit) / By (Credit), column totals, the closing balance on the side
 * that balances the account, and the grand totals. The figures are the backend's
 * (reports/statement.py); this module only lays them out, for the screen, the print / PDF and Excel.
 * Pure: unit-tested with Node's runner.
 */
import { escapeHtml } from "../../core/html.ts";
import { formatCell, type ShopHeader } from "../../core/printDocument.ts";

export interface StatementLine {
  date: string; side: string; particulars: string; vch_type: string; vch_no: string; source_type: string;
  source_id: number; debit_value: string; credit_value: string; debit_metal: string; credit_metal: string;
  narration: string;
}
export interface DealerStatement {
  dealer_id: number; dealer_name: string; dealer_code: string; address_lines: string[]; gstin: string; contact: string;
  date_from: string; date_to: string; opening_value: string; opening_metal: string; closing_value: string;
  closing_metal: string; lines: StatementLine[]; total_debit_value: string; total_credit_value: string;
  total_debit_metal: string; total_credit_metal: string; closing_value_side: string; closing_metal_side: string;
  grand_total_value: string; grand_total_metal: string; has_metal: boolean;
}

/** The financial years offered: this one and the five before it (1 April to 31 March; the current
 *  one runs to today). */
export function fyOptions(today: string, count = 6): { value: number; label: string; from: string; to: string }[] {
  const y = Number(today.slice(0, 4));
  const current = Number(today.slice(5, 7)) >= 4 ? y : y - 1;
  return Array.from({ length: count }, (_, i) => {
    const start = current - i;
    const end = `${start + 1}-03-31`;
    return { value: start, label: `FY ${start}-${String(start + 1).slice(2)}`, from: `${start}-04-01`, to: end < today ? end : today };
  });
}

/** One row of the statement as laid out (the same rows on screen, in print and in Excel). */
export interface LayoutRow {
  kind: "opening" | "line" | "total" | "closing" | "grand";
  date: string; side: string; particulars: string; vch_type: string; vch_no: string;
  debit: string; credit: string; debit_metal: string; credit_metal: string;
  line?: StatementLine;
}

const nz = (v: string) => Number(v) !== 0;
const abs = (v: string) => (v.startsWith("-") ? v.slice(1) : v);

export function layoutRows(st: DealerStatement): LayoutRow[] {
  const blank = { date: "", side: "", vch_type: "", vch_no: "", debit: "", credit: "", debit_metal: "", credit_metal: "" };
  // Opening: a Debit balance (the dealer owes, negative) is "To Opening Balance" in the Debit column.
  const ov = st.opening_value, om = st.opening_metal;
  const opening: LayoutRow = {
    ...blank, kind: "opening", date: st.date_from, particulars: "Opening Balance",
    side: Number(ov) < 0 || (Number(ov) === 0 && Number(om) < 0) ? "To" : "By",
    debit: Number(ov) < 0 ? abs(ov) : "", credit: Number(ov) > 0 ? ov : "",
    debit_metal: Number(om) < 0 ? abs(om) : "", credit_metal: Number(om) > 0 ? om : "",
  };
  const lines: LayoutRow[] = st.lines.map((l) => ({
    kind: "line", date: l.date, side: l.side, particulars: l.particulars, vch_type: l.vch_type, vch_no: l.vch_no,
    debit: nz(l.debit_value) ? l.debit_value : "", credit: nz(l.credit_value) ? l.credit_value : "",
    debit_metal: nz(l.debit_metal) ? l.debit_metal : "", credit_metal: nz(l.credit_metal) ? l.credit_metal : "", line: l,
  }));
  const total: LayoutRow = { ...blank, kind: "total", particulars: "Total", debit: st.total_debit_value,
    credit: st.total_credit_value, debit_metal: st.total_debit_metal, credit_metal: st.total_credit_metal };
  // Closing: written on the side that makes both columns equal ("By" = Credit column, "To" = Debit column).
  const cv = abs(st.closing_value), cm = abs(st.closing_metal);
  const closing: LayoutRow = { ...blank, kind: "closing", date: st.date_to, particulars: "Closing Balance",
    side: nz(st.closing_value) ? st.closing_value_side : st.closing_metal_side,
    debit: st.closing_value_side === "To" && nz(cv) ? cv : "", credit: st.closing_value_side === "By" && nz(cv) ? cv : "",
    debit_metal: st.closing_metal_side === "To" && nz(cm) ? cm : "", credit_metal: st.closing_metal_side === "By" && nz(cm) ? cm : "" };
  const grand: LayoutRow = { ...blank, kind: "grand", particulars: "", debit: st.grand_total_value, credit: st.grand_total_value,
    debit_metal: st.grand_total_metal, credit_metal: st.grand_total_metal };
  return [opening, ...lines, total, closing, grand];
}

/** Where the dealer stands at the end of the period, in words. */
export function closingText(st: DealerStatement): string {
  const v = Number(st.closing_value), m = Number(st.closing_metal);
  const money = formatCell("money", abs(st.closing_value)), metal = `${formatCell("weight", abs(st.closing_metal))} g of metal`;
  if (v === 0 && m === 0) return "Settled: nothing is owed either way.";
  const owes = (amount: number, what: string) =>
    (amount > 0 ? `The shop owes ${st.dealer_name} ${what}.` : `${st.dealer_name} owes the shop ${what}.`);
  return [v !== 0 ? owes(v, `₹${money}`) : "", m !== 0 ? owes(m, metal) : ""].filter(Boolean).join(" ");
}

const dmy = (d: string) => formatCell("date", d);

/** The printable Ledger Account (Print and PDF): the shop as the header, the dealer, the period, the table. */
export function statementHtml(st: DealerStatement, shop: ShopHeader | null, printedAt: string): string {
  const e = escapeHtml;
  const name = shop?.name?.trim() || "Silvix";
  const metal = st.has_metal;
  const m = (v: string) => (v ? formatCell("money", v) : "");
  const w = (v: string) => (v ? formatCell("weight", v) : "");
  const rows = layoutRows(st).map((r) => {
    const cls = r.kind === "line" ? "" : ` class="${r.kind}"`;
    const date = r.kind === "line" || r.kind === "opening" ? e(dmy(r.date)) : "";
    return `<tr${cls}><td class="d">${date}</td><td class="s">${e(r.side)}</td><td class="p">${e(r.particulars)}</td>`
      + `<td class="t">${e(r.vch_type)}</td><td class="n">${e(r.vch_no)}</td>`
      + `<td class="r">${m(r.debit)}</td><td class="r">${m(r.credit)}</td>`
      + (metal ? `<td class="r">${w(r.debit_metal)}</td><td class="r">${w(r.credit_metal)}</td>` : "") + "</tr>";
  }).join("");
  const addr = (lines: string[]) => lines.filter(Boolean).map((l) => `<div>${e(l)}</div>`).join("");
  return `<!DOCTYPE html><html><head><meta charset="utf-8"><title>${e(`${st.dealer_name} Ledger Account ${dmy(st.date_from)} to ${dmy(st.date_to)}`)}</title><style>
@page { size: A4 ${metal ? "landscape" : "portrait"}; margin: 12mm 10mm 14mm;
  @bottom-right { content: "Page " counter(page) " of " counter(pages); font: 9px Arial; color: #666; } }
body { font-family: Arial, Helvetica, sans-serif; color: #111; margin: 0; padding: 12px; font-size: 11px; }
.c { text-align: center; } .shop { font-size: 16px; font-weight: 700; } .party { font-size: 14px; font-weight: 700; margin-top: 10px; }
.period { margin: 8px 0 4px; } .printed { text-align: right; font-size: 9.5px; color: #666; }
table { border-collapse: collapse; width: 100%; } thead { display: table-header-group; } tr { page-break-inside: avoid; }
th { border-top: 1px solid #000; border-bottom: 1px solid #000; padding: 4px 5px; font-size: 11px; text-align: left; }
th.r, td.r { text-align: right; white-space: nowrap; } td { padding: 2px 5px; vertical-align: top; }
td.d { white-space: nowrap; width: 70px; } td.s { width: 22px; } td.p { font-weight: 700; } td.t { font-size: 10px; } td.n { font-size: 10px; }
tr.opening td.r, tr.opening td.p { font-weight: 700; }
tr.total td.r { border-top: 1px solid #000; } tr.total td.p { font-weight: 400; color: #555; }
tr.grand td.r { border-top: 1px solid #000; border-bottom: 2px solid #000; font-weight: 700; }
.note { margin-top: 10px; font-size: 10px; color: #555; }
* { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
</style></head><body>
<div class="c"><div class="shop">${e(name)}</div>${addr((shop?.address ?? "").split("\n"))}${shop?.gstin ? `<div>GSTIN: ${e(shop.gstin)}</div>` : ""}
<div class="party">${e(st.dealer_name)}</div><div>Ledger Account</div>${addr(st.address_lines)}${st.gstin ? `<div>GSTIN: ${e(st.gstin)}</div>` : ""}
<div class="period">${e(dmy(st.date_from))} to ${e(dmy(st.date_to))}</div></div>
<div class="printed">Printed ${e(printedAt)}</div>
<table><thead><tr><th>Date</th><th></th><th>Particulars</th><th>Vch Type</th><th>Vch No.</th><th class="r">Debit (₹)</th><th class="r">Credit (₹)</th>${metal ? `<th class="r">Debit metal (g)</th><th class="r">Credit metal (g)</th>` : ""}</tr></thead>
<tbody>${rows}</tbody></table>
<div class="note">${e(closingText(st))} Debit = the dealer owes the shop; Credit = the shop owes the dealer.${metal ? " Metal is pure weight in grams, kept apart from the value." : ""}</div>
</body></html>`;
}

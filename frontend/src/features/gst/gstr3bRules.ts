/** The complete GSTR-3B: which credit may pay which tax, and the form of what was filed. Mirrors backend gst/credit_use.py and
 *  gst/gstr3b.py; the server checks again. Everything is counted in whole paise. */
import type { Figures } from "./returnRules";

export interface Heads { igst: string; cgst: string; sgst: string }
export type Head = keyof Heads;
export const HEADS: Head[] = ["igst", "cgst", "sgst"];
export const HEAD_NAME: Record<Head, string> = { igst: "IGST", cgst: "CGST", sgst: "SGST" };

type Paise = Record<Head, number>;
const p = (v: string | number | null | undefined) => Math.round(Number(v ?? 0) * 100);
const text = (n: number) => (n / 100).toFixed(2);
const paise = (h: Heads): Paise => ({ igst: p(h.igst), cgst: p(h.cgst), sgst: p(h.sgst) });
const each = (f: (h: Head) => number): Paise => ({ igst: f("igst"), cgst: f("cgst"), sgst: f("sgst") });
const heads = (x: Paise): Heads => ({ igst: text(x.igst), cgst: text(x.cgst), sgst: text(x.sgst) });
export const NONE: Heads = { igst: "0.00", cgst: "0.00", sgst: "0.00" };
export const headsTotal = (h: Heads) => text(p(h.igst) + p(h.cgst) + p(h.sgst));
export const sameHeads = (a: Heads, b: Heads) => HEADS.every((h) => p(a[h]) === p(b[h]));

/** [credit used, tax paid] */
export const WAYS = {
  igst_igst: ["igst", "igst"], igst_cgst: ["igst", "cgst"], igst_sgst: ["igst", "sgst"], cgst_cgst: ["cgst", "cgst"],
  cgst_igst: ["cgst", "igst"], sgst_sgst: ["sgst", "sgst"], sgst_igst: ["sgst", "igst"],
} as const satisfies Record<string, readonly [Head, Head]>;
export type Way = keyof typeof WAYS;
export type CreditUse = Record<Way, string>;
export const WAY_LIST = Object.keys(WAYS) as Way[];
const side = (use: CreditUse, end: 0 | 1): Paise => each((h) => WAY_LIST.reduce((t, w) => t + (WAYS[w][end] === h ? p(use[w]) : 0), 0));

/** What the credit rules say against this use; empty = it is allowed. */
export function useProblems(use: CreditUse, available: Heads, due: Heads): string[] {
  const out: string[] = [];
  const have = paise(available), owed = paise(due), used = side(use, 0), paid = side(use, 1), u = (w: Way) => p(use[w]);
  if (WAY_LIST.some((w) => u(w) < 0)) out.push("An amount of credit is below zero.");
  for (const h of HEADS) {
    if (used[h] > have[h]) out.push(`More ${HEAD_NAME[h]} credit is used than there is (${text(have[h])}).`);
    if (paid[h] > owed[h]) out.push(`More ${HEAD_NAME[h]} is paid than is due (${text(owed[h])}).`);
  }
  if ((u("igst_cgst") || u("igst_sgst")) && u("igst_igst") < Math.min(owed.igst, have.igst)) out.push("IGST credit pays IGST first.");
  if (have.igst > used.igst && (used.cgst || used.sgst)) out.push("IGST credit is used up before CGST or SGST credit.");
  if (u("cgst_igst") && u("cgst_cgst") + u("igst_cgst") < owed.cgst) out.push("CGST credit pays CGST before IGST.");
  if (u("sgst_igst") && u("sgst_sgst") + u("igst_sgst") < owed.sgst) out.push("SGST credit pays SGST before IGST.");
  return out;
}

export interface Line3b { table: string; title: string; calculated: Figures; portal: Figures | null; filed: Figures | null }
/** Table 5.1: the interest of a late return, of credit given back and of missed sales, for each tax. */
export const interestOf = (d: { interest_late: Heads; interest_reversals: Heads; interest_missed: Heads }): Heads => Object.fromEntries(HEADS.map((h) =>
  [h, ([d.interest_late, d.interest_reversals, d.interest_missed].reduce((t, x) => t + Math.round(Number(x[h]) * 100), 0) / 100).toFixed(2)])) as unknown as Heads;
/** The late fee in words, step by step, for a return filed after its due date. */
export function lateFeeSteps(w: { days: number; tax: string; nil: boolean; turnover_year: string; per_day: string | null; before_limit: string | null; limit: string | null; limit_name: string; fee: string; missing: string[] }, money: (v: string) => string): string[] {
  return [
    w.nil ? "No tax to pay before credit: the fee of a nil return." : `Tax to pay before credit: ${money(w.tax)}. This is not a nil return, also when credit pays all of it.`,
    ...(w.per_day !== null && w.before_limit !== null ? [`${w.days} days × ${money(w.per_day)} = ${money(w.before_limit)}`] : []),
    ...(w.limit !== null ? [`Highest fee: ${money(w.limit)} (${w.limit_name}${w.nil || w.missing.length ? "" : `, year ${w.turnover_year}`})`] : []),
    ...(w.per_day !== null ? [`Late fee: ${money(w.fee)}, half central and half state`] : []),
    ...(w.missing.length ? [`Not entered in Settings yet: ${w.missing.join(", ")}`] : []),
  ];
}
export interface Filed3b { outward: Figures; reverse: Figures; a3: Heads; a5: Heads; b1: Heads; b2: Heads; d1: Heads; d2: Heads; interest: Heads; late_fee: Heads; use: CreditUse }
/** The rows of the form: [its name there, the table]. 3.1(a) and 3.1(d) also have a value. */
export const FILED_ROWS = [["outward", "3.1a"], ["reverse", "3.1d"], ["a3", "4A3"], ["a5", "4A5"], ["b1", "4B1"], ["b2", "4B2"], ["d1", "4D1"], ["d2", "4D2"],
  ["interest", "5.1i"], ["late_fee", "5.1f"]] as const;
export type FiledRow = (typeof FILED_ROWS)[number][0];
export const withValue = (row: FiledRow) => row === "outward" || row === "reverse";

/** The form filled with the ERP's own figures. */
export function asCalculated(lines: Line3b[], use: CreditUse): Filed3b {
  const of = (table: string) => lines.find((x) => x.table === table)?.calculated ?? { taxable: "0.00", ...NONE };
  const rows = Object.fromEntries(FILED_ROWS.map(([row, table]) => {
    const { taxable, igst, cgst, sgst } = of(table);
    return [row, withValue(row) ? { taxable, igst, cgst, sgst } : { igst, cgst, sgst }];
  }));
  return { ...rows, use: { ...use } } as unknown as Filed3b;
}

/** 4(C): the credit after what was given back. */
export const netOf = (f: Pick<Filed3b, "a3" | "a5" | "b1" | "b2">): Heads => heads(each((h) => p(f.a3[h]) + p(f.a5[h]) - p(f.b1[h]) - p(f.b2[h])));

/** The credit that can be used and the tax it may pay. A net credit below the opening balance is tax to pay. */
export function creditAndDue(opening: Heads, f: Filed3b): { available: Heads; due: Heads } {
  const o = paise(opening), n = paise(netOf(f)), s = paise(f.outward);
  return { available: heads(each((h) => Math.max(o[h] + n[h], 0))), due: heads(each((h) => Math.max(s[h], 0) + Math.max(-(o[h] + n[h]), 0))) };
}
/** Tax paid in cash: sales tax not paid with credit, and all reverse charge. */
export function cashOf(use: CreditUse, due: Heads, reverse: Heads): Heads {
  const paid = side(use, 1), d = paise(due), r = paise(reverse);
  return heads(each((h) => d[h] - paid[h] + r[h]));
}
/** The rows whose filed figure is not the calculated one. */
export function differing(f: Filed3b, lines: Line3b[], use: CreditUse): string[] {
  const own = asCalculated(lines, use);
  const out = FILED_ROWS.filter(([row]) => !sameHeads(f[row], own[row])
    || (withValue(row) && p((f[row] as Figures).taxable) !== p((own[row] as Figures).taxable))).map(([, table]) => lines.find((x) => x.table === table)?.title ?? table);
  return WAY_LIST.some((w) => p(f.use[w]) !== p(use[w])) ? [...out, "Credit use"] : out;
}

/** A point that keeps the return from being ready. */
export const holdsUp = (e: { type: string; state: string }) => e.type === "blocking" || (e.type === "to_explain" && e.state === "open");

export interface CardFilter { period?: string; fy?: string; supplier?: string; state?: string; source?: string; result?: string }
export const CARDS: Record<string, { title: string; help: string; count: string }> = {
  pending: { title: "Credit pending", help: "GST of purchases and expenses that nobody has confirmed yet.", count: "invoices" },
  unmatched: { title: "Not in a GSTR-2B", help: "Pending, and not found in any uploaded GSTR-2B.", count: "invoices" },
  ready: { title: "Ready to confirm", help: "Every condition is met. The Admin confirms.", count: "invoices" },
  eligible: { title: "Eligible, not claimed yet", help: "Confirmed. It counts as claimed once its GSTR-3B is recorded.", count: "invoices" },
  claimed: { title: "Claimed", help: "In the recorded GSTR-3B of the chosen month or year.", count: "invoices" },
  blocked: { title: "Can never be claimed", help: "Blocked, or given back for good. It is part of the cost.", count: "invoices" },
  unpaid: { title: "180 days: due in 60 days", help: "Claimed GST of invoices not fully paid, whose 180 days end soon or have ended.", count: "invoices" },
  reversed: { title: "Given back for now", help: "It can be claimed again once its reason has ended.", count: "invoices" },
  dealer_notes: { title: "Dealer credit notes waiting", help: "Purchase returns whose GST the dealer has not credited yet.", count: "returns" },
  output: { title: "GST on sales", help: "3.1(a) of the GSTR-3B.", count: "" },
  net: { title: "GST to pay in cash", help: "After credit, reverse charge included; without interest and late fee.", count: "" },
  not_filed: { title: "Months not filed", help: "Ended months without a recorded GSTR-3B.", count: "months" },
  points: { title: "Open points", help: "Of the month and its GSTR-3B.", count: "points" },
};
/** The list behind a card, with the same filters. */
export function cardLink(key: string, months: string[], f: CardFilter): string {
  const month = months[months.length - 1] ?? "";
  const register = (more: Record<string, string>) => {
    const q = new URLSearchParams({ month, tab: "input-credit", all: "1", ...more });
    for (const [name, v] of [["supplier", f.supplier], ["place", f.state], ["source", f.source]] as const) if (v) q.set(name, v);
    if (f.result && !q.has("result")) q.set("result", f.result);
    return `/gst/registers?${q}`;
  };
  switch (key) {
    case "unmatched": return register({ state: "pending", result: "none" });
    case "claimed": return register({ claimed_in: months.join(",") });
    case "reversed": return register({ state: "temporary" });
    case "blocked": return register({ state: "lost" });
    case "unpaid": return `/gst/reconciliation?month=${month}&tab=unpaid`;
    case "dealer_notes": return `/gst/registers?month=${month}&tab=dealer-notes`;
    case "output": return `/gst/returns?month=${month}&tab=gstr1`;
    case "net": case "points": return `/gst/returns?month=${month}&tab=gstr3b`;
    case "not_filed": return "/gst/periods";
    default: return register({ state: key });
  }
}
/** Financial years with a register month, newest first: ["2728", ...]. */
export const yearsOf = (months: string[]): string[] => [...new Set(months.map((m) => {
  const y = Number(m.slice(0, 4)) - (Number(m.slice(5, 7)) < 4 ? 1 : 0);
  return `${String(y % 100).padStart(2, "0")}${String((y + 1) % 100).padStart(2, "0")}`;
}))].sort().reverse();

/**
 * Dealer Transaction settlement rules (ERP-DEV-034). Pure; mirrors
 * backend/app/modules/dealer_transactions/service.py for display and early warnings
 * (the backend decides). Amounts are handled as whole paise and milligrams, never floats.
 *
 * * Pay settles Credit (+) balances, Receive settles Debit (-) balances.
 * * Per row, value (Rs) and metal (pure g) are settled separately, each with money or metal;
 *   never more than is outstanding.
 * * Rate R (Rs per ledger gram): metal settled with money costs round2(g x R); value settled
 *   with metal costs round3(Rs / R) pure. Rounding ROUND_HALF_UP, per row.
 * * Metal rows: pure = round3(gross x purity / 100).
 * * Adjust (GST Phase 2) sets a Credit off against a Debit of the same dealer: equal amounts on both sides, no
 *   money, no metal and no conversion; the dealer's total does not change.
 */
export type Direction = "pay" | "receive" | "adjust";

export interface Settle {
  value_by_money: string;
  value_by_metal: string;
  metal_by_metal: string;
  metal_by_money: string;
  /** ERP-DEV-076: this row's own Silver Rate; blank = the transaction's conversion rate. */
  rate?: string;
}

export const EMPTY_SETTLE: Settle = { value_by_money: "", value_by_metal: "", metal_by_metal: "", metal_by_money: "" };

export interface OutstandingLike {
  key: string;
  ref: string;
  remaining_value: string;
  remaining_metal: string;
}

/** A decimal string as an integer number of 10^-dp units, rounded half up; NaN when invalid. */
export function scaled(text: string | number | null | undefined, dp: number): number {
  const s = String(text ?? "").trim();
  if (s === "") return 0;
  const m = /^(-?)(\d*)(?:\.(\d*))?$/.exec(s);
  if (!m || (m[2] === "" && (m[3] ?? "") === "")) return Number.NaN;
  const frac = (m[3] ?? "").padEnd(dp + 1, "0");
  let n = Number(m[2] || "0") * 10 ** dp + Number(frac.slice(0, dp) || "0");
  if (Number(frac[dp]) >= 5) n += 1;
  return m[1] === "-" ? -n : n;
}

export const paise = (s: string | number | null | undefined) => scaled(s, 2);
export const mg = (s: string | number | null | undefined) => scaled(s, 3);

/** a / b rounded half up (a >= 0, b > 0). */
function divHalfUp(a: number, b: number): number {
  return Math.floor((2 * a + b) / (2 * b));
}

export function formatPaise(p: number): string {
  const sign = p < 0 ? "-" : "";
  const a = Math.abs(p);
  return `${sign}${Math.floor(a / 100)}.${String(a % 100).padStart(2, "0")}`;
}

export function formatMg(n: number): string {
  const sign = n < 0 ? "-" : "";
  const a = Math.abs(n);
  return `${sign}${Math.floor(a / 1000)}.${String(a % 1000).padStart(3, "0")}`;
}

/** "1,257.50 Cr" / "2.250 g Dr" / "0.00". */
export function crDr(value: string | number, metal = false): string {
  const n = metal ? mg(value) : paise(value);
  const text = metal ? formatMg(Math.abs(n)) : formatPaise(Math.abs(n));
  const shown = metal ? `${Number(text).toLocaleString("en-IN", { minimumFractionDigits: 3, maximumFractionDigits: 3 })} g`
    : Number(text).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return n > 0 ? `${shown} Cr` : n < 0 ? `${shown} Dr` : shown;
}

/** Whether a remaining amount can be settled in this direction. */
export function settleable(direction: Direction, remaining: string): boolean {
  const n = Number(remaining);
  return direction === "adjust" ? n !== 0 : direction === "pay" ? n > 0 : n < 0;
}

export function converts(s: Settle): boolean {
  return paise(s.value_by_metal) > 0 || mg(s.metal_by_money) > 0;
}

export function isEmpty(s: Settle | undefined): boolean {
  return !s || [paise(s.value_by_money), paise(s.value_by_metal), mg(s.metal_by_metal), mg(s.metal_by_money)]
    .every((n) => !n);
}

/** What one row's settlement would leave a problem with, or null. */
export function rowProblem(direction: Direction, row: OutstandingLike, s: Settle): string | null {
  const parts = [paise(s.value_by_money), paise(s.value_by_metal), mg(s.metal_by_metal), mg(s.metal_by_money)];
  if (parts.some((n) => Number.isNaN(n) || n < 0)) return "Enter amounts of 0 or more.";
  const value = parts[0] + parts[1];
  const metal = parts[2] + parts[3];
  const side = direction === "pay" ? "Cr" : "Dr";
  if (direction === "adjust") {
    if (parts[1] || parts[3]) return `${row.ref}: a set-off does not convert between money and metal.`;
    if (value && metal && (paise(row.remaining_value) > 0) !== (mg(row.remaining_metal) > 0)) {
      return `${row.ref}: its value and its metal are on different sides. Set them off in two transactions.`;
    }
  }
  for (const [amount, rem, isMetal, label] of [
    [value, paise(row.remaining_value), false, "value"], [metal, mg(row.remaining_metal), true, "metal"],
  ] as const) {
    if (!amount) continue;
    if (!rem) return `${row.ref}: there is no ${label} outstanding to settle.`;
    if (direction !== "adjust" && (rem > 0) !== (direction === "pay")) {
      return `${row.ref}: its ${label} outstanding is ${crDr(isMetal ? formatMg(rem) : formatPaise(rem), isMetal)}; `
        + `a ${direction === "pay" ? "Pay" : "Receive"} transaction settles only ${side} balances.`;
    }
    if (amount > Math.abs(rem)) {
      return `${row.ref}: settling more than the ${crDr(isMetal ? formatMg(rem) : formatPaise(rem), isMetal)} outstanding. `
        + "Advances are not allowed.";
    }
  }
  return null;
}

export interface Needed {
  /** paise of money that changes hands */
  money: number;
  /** mg of pure metal that changes hands */
  metal: number;
  /** some settlement converts between money and metal */
  converts: boolean;
}

/** The money and pure metal a settlement needs: each row converts at its own Silver Rate, or at
 *  the transaction's rate R when it has none (ERP-DEV-076; invalid -> conversions count 0). */
export function needed(settles: Settle[], rate: string | null | undefined): Needed {
  const header = paise(rate);
  let money = 0;
  let metal = 0;
  let conv = false;
  for (const s of settles) {
    const own = paise(s.rate);
    const r = own > 0 ? own : header;
    const ok = r > 0;
    money += paise(s.value_by_money) || 0;
    metal += mg(s.metal_by_metal) || 0;
    const m = mg(s.metal_by_money) || 0;
    const v = paise(s.value_by_metal) || 0;
    if (m > 0 || v > 0) conv = true;
    if (ok && m > 0) money += divHalfUp(m * r, 1000);          // g x R, to the paisa
    if (ok && v > 0) metal += divHalfUp(v * 1000, r);          // Rs / R, to the milligram
  }
  return { money, metal, converts: conv };
}

export interface SetOff { value: { credit: number; debit: number }; metal: { credit: number; debit: number }; equal: boolean }
/** Both sides of an Adjust entry: paise and mg set off from what the shop owes (Credit) and what the dealer owes (Debit). */
export function setOff(rows: OutstandingLike[], settles: Record<string, Settle>): SetOff {
  const value = { credit: 0, debit: 0 };
  const metal = { credit: 0, debit: 0 };
  for (const r of rows) {
    const s = settles[r.key];
    if (!s) continue;
    value[paise(r.remaining_value) > 0 ? "credit" : "debit"] += paise(s.value_by_money) || 0;
    metal[mg(r.remaining_metal) > 0 ? "credit" : "debit"] += mg(s.metal_by_metal) || 0;
  }
  return { value, metal, equal: value.credit === value.debit && metal.credit === metal.debit };
}

/** The most that can be set off, oldest first on both sides. A row whose value and metal are on different sides gives
 *  only its value: its metal needs an entry of its own. */
export function fillSetOff(rows: OutstandingLike[]): Record<string, Settle> {
  const out: Record<string, Settle> = {};
  const fill = (rem: (r: OutstandingLike) => number, put: (s: Settle, n: number) => void) => {
    const sum = (sign: number) => rows.reduce((t, r) => t + Math.max(rem(r) * sign, 0), 0);
    const left = { 1: Math.min(sum(1), sum(-1)), [-1]: Math.min(sum(1), sum(-1)) } as Record<number, number>;
    for (const r of rows) {
      const n = rem(r);
      const take = Math.min(Math.abs(n), left[Math.sign(n)] ?? 0);
      if (!take) continue;
      left[Math.sign(n)] -= take;
      put((out[r.key] ??= { ...EMPTY_SETTLE }), take);
    }
  };
  fill((r) => paise(r.remaining_value), (s, n) => { s.value_by_money = formatPaise(n); });
  fill((r) => (out[r.key] && paise(r.remaining_value) * mg(r.remaining_metal) < 0 ? 0 : mg(r.remaining_metal)), (s, n) => { s.metal_by_metal = formatMg(n); });
  return out;
}

/** Purity % a new metal row starts with (owner decision 2026-12-11): pure = gross until edited. */
export const DEFAULT_METAL_PURITY = "100";

export interface MetalRow { gross_wt: string; purity_pct: string }

/** Metal rows as sent to the API: rows left empty are dropped. */
export const metalPayload = (rows: readonly MetalRow[]) => rows.filter((m) => m.gross_wt)
  .map((m) => ({ gross_wt: m.gross_wt, purity_pct: m.purity_pct || "0" }));

/** A new, empty metal row. Edit forms load their saved rows instead. */
export function newMetalRow(): MetalRow {
  return { gross_wt: "", purity_pct: DEFAULT_METAL_PURITY };
}

/** Pure weight (mg) of a metal row: gross x purity / 100, 3 dp half up. */
export function pureOf(gross: string, purity: string): number {
  const g = mg(gross);
  const p = mg(purity);                                        // purity in thousandths of a percent
  if (!(g > 0) || !(p > 0)) return 0;
  return divHalfUp(g * p, 100_000);
}

/**
 * Oldest First: fills ``value`` Rs (settled with money) and ``metal`` g (settled with metal)
 * into the settleable rows in the order given (opening first, then purchases oldest first),
 * each up to what the row has outstanding. Returns the settlement per row key and what was
 * left over (more than is outstanding).
 */
export function oldestFirst(direction: Direction, rows: OutstandingLike[], value: string, metal: string) {
  let v = Math.max(paise(value) || 0, 0);
  let m = Math.max(mg(metal) || 0, 0);
  const out: Record<string, Settle> = {};
  for (const row of rows) {
    const s = { ...EMPTY_SETTLE };
    const rv = paise(row.remaining_value);
    const rm = mg(row.remaining_metal);
    if (v > 0 && settleable(direction, row.remaining_value)) {
      const take = Math.min(v, Math.abs(rv));
      s.value_by_money = formatPaise(take);
      v -= take;
    }
    if (m > 0 && settleable(direction, row.remaining_metal)) {
      const take = Math.min(m, Math.abs(rm));
      s.metal_by_metal = formatMg(take);
      m -= take;
    }
    if (!isEmpty(s)) out[row.key] = s;
  }
  return { settles: out, leftValue: formatPaise(v), leftMetal: formatMg(m) };
}

/** The purchase of an Outstanding row, opened read-only in a new tab (owner 2026-12-17, item 5):
 *  the purchase page in view mode, even for users who may amend or cancel it. */
export const purchaseViewLink = (purchaseId: number) => `/dealers-purchase/${purchaseId}/edit?view=1`;

/** What identifies a liability: its target and the id of its source (owner 2026-12-19:
 * ``sale_credit`` is the credit a dealer sale bill left the dealer, keyed by the bill). */
export interface LiabilityIds {
  target: string; purchase_id: number | null; sale_id?: number | null; purchase_return_id?: number | null; gst_txn_id?: number | null;
}

/** A unique key per liability row (a bill can have both its amount due and its credit). */
export function rowKey(r: LiabilityIds): string {
  if (r.target === "opening") return "opening";
  if (r.target === "sale") return `s${r.sale_id}`;
  if (r.target === "sale_credit") return `c${r.sale_id}`;
  if (r.target === "purchase_return") return `r${r.purchase_return_id}`;
  if (r.target === "metal_gst") return `g${r.gst_txn_id}`;
  return `p${r.purchase_id}`;
}

/** The source ids an allocation of this row sends (only the one its target uses). */
export function allocationIds(r: LiabilityIds) {
  return {
    target: r.target,
    purchase_id: r.target === "purchase" ? r.purchase_id : null,
    sale_id: r.target === "sale" || r.target === "sale_credit" ? r.sale_id ?? null : null,
    purchase_return_id: r.target === "purchase_return" ? r.purchase_return_id ?? null : null,
    ...(r.target === "metal_gst" ? { gst_txn_id: r.gst_txn_id ?? null } : {}),
  };
}

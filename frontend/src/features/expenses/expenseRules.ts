/**
 * Expense rules (owner 2026-12-18), mirroring backend app/modules/expenses/service.py `_check`.
 * Exact integer arithmetic in paise. An expense is positive and fully paid when it is entered:
 * the payments (each mode once, each > 0) add up exactly to the amount.
 */
import { roundMoney } from "../../core/money.ts";

export const EXPENSE_MODES = ["Cash", "UPI", "Debit Card", "Credit Card", "Bank Transfer", "Cheque"] as const;
export const MAX_PAYMENTS = EXPENSE_MODES.length;
export const MIN_REASON = 5;

export interface PaymentRow { mode: string; amount: string | number | null | undefined; reference?: string }

/** Entered money -> paise (2 dp, half up, like the server); null when empty or not a number. */
export function paise(v: string | number | null | undefined): number | null {
  if (v === null || v === undefined || String(v).trim() === "") return null;
  const n = Number(v);
  return Number.isFinite(n) ? Math.round(roundMoney(n) * 100) : null;
}

export const rupees = (p: number) => (p / 100).toFixed(2);

export interface ExpenseCheck {
  ok: boolean;
  paid: string;
  /** amount - paid (positive: still to allocate; negative: over-allocated). */
  remaining: string;
  errors: Partial<Record<"amount" | "payments" | "expense_date", string>>;
}

export function checkExpense(amount: string | number | null | undefined, payments: PaymentRow[],
                             expenseDate: string, today: string): ExpenseCheck {
  const errors: ExpenseCheck["errors"] = {};
  const a = paise(amount);
  if (a === null || a <= 0) errors.amount = "The amount must be greater than 0.";
  if (expenseDate && expenseDate > today) errors.expense_date = "The expense date cannot be in the future.";
  const rows = payments.filter((p) => p.mode || paise(p.amount) !== null);
  const paid = rows.reduce((s, p) => s + (paise(p.amount) ?? 0), 0);
  const modes = rows.map((p) => p.mode);
  if (!rows.length) errors.payments = "Enter how the expense was paid.";
  else if (modes.some((m) => !(EXPENSE_MODES as readonly string[]).includes(m))) errors.payments = "Choose a payment mode for each payment.";
  else if (new Set(modes).size !== modes.length) errors.payments = "Enter each payment mode once.";
  else if (rows.some((p) => (paise(p.amount) ?? 0) <= 0)) errors.payments = "Each payment must be greater than 0.";
  else if (a !== null && a > 0 && paid !== a) {
    errors.payments = `The payments add up to ${rupees(paid)} but the amount is ${rupees(a)}. An expense is fully paid when it is entered.`;
  }
  return { ok: Object.keys(errors).length === 0, paid: rupees(paid), remaining: rupees((a ?? 0) - paid), errors };
}

/** What is left to allocate to the row at `index` (the amount minus every other row), never below 0. */
export function fillFor(amount: string | number | null | undefined, payments: PaymentRow[], index: number): string {
  const others = payments.reduce((s, p, i) => (i === index ? s : s + (paise(p.amount) ?? 0)), 0);
  return rupees(Math.max(0, (paise(amount) ?? 0) - others));
}

/** The first mode not used yet (for a new payment row). */
export function nextMode(payments: PaymentRow[]): string {
  return EXPENSE_MODES.find((m) => !payments.some((p) => p.mode === m)) ?? "";
}

export function reasonError(reason: string | null | undefined): string | null {
  return (reason ?? "").trim().length < MIN_REASON ? `Enter the reason (at least ${MIN_REASON} characters).` : null;
}

/**
 * Dealer balances as text (ERP-DEV-011). Signed figures from the backend: + Credit (the shop
 * owes the dealer), - Debit (the dealer owes the shop). Value (INR) and metal (grams) are
 * always shown separately; zero has no Cr/Dr.
 */
export type BalanceKind = "value" | "metal";

const DIGITS: Record<BalanceKind, number> = { value: 2, metal: 3 };

export function balanceText(signed: string | number | null | undefined, kind: BalanceKind): string {
  const digits = DIGITS[kind];
  const v = Number(Number(signed ?? 0).toFixed(digits));
  const amount = Math.abs(v).toLocaleString("en-IN", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  const text = kind === "value" ? `₹${amount}` : `${amount} gm`;
  return v === 0 ? text : `${text} ${v > 0 ? "Cr" : "Dr"}`;
}

/** Colour of a balance: Credit (shop owes) amber, Debit (dealer owes) green, zero neutral. */
export function balanceColor(signed: string | number | null | undefined): string | undefined {
  const v = Number(signed ?? 0);
  return v > 0 ? "#b45309" : v < 0 ? "#047857" : undefined;
}

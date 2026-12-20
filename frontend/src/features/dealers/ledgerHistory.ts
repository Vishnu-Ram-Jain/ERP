/**
 * Dealer Details -> Transactions (the dealer ledger history): pure display rules.
 * Signed movements from the backend: + Credit (the shop owes the dealer), - Debit (the dealer
 * owes the shop). Value has 2 decimals, metal 3; the backend has already rounded both.
 */
export type LedgerSource = "purchase" | "dealer_txn" | "sale" | "purchase_return";

export const LEDGER_SOURCE_OPTIONS: { value: LedgerSource; label: string }[] = [
  { value: "purchase", label: "Purchase" },
  { value: "dealer_txn", label: "Dealer Transaction" },
  { value: "sale", label: "Sale" },
  { value: "purchase_return", label: "Purchase Return" },
];

/** Where a document number links, and the permission needed to open it. */
const LINKS: Record<LedgerSource, { path: (id: number) => string; perm: string }> = {
  purchase: { path: (id) => `/dealers-purchase/${id}/edit`, perm: "purchase:read" },
  dealer_txn: { path: (id) => `/dealers-transaction/${id}`, perm: "dealer_transaction:read" },
  sale: { path: (id) => `/sales/${id}`, perm: "sale:read" },
  purchase_return: { path: (id) => `/purchase-returns/${id}`, perm: "purchase_return:read" },
};

/** The link of a document, or null when the user cannot open that module (shown as text). */
export function documentLink(source: string, id: number, can: (perm: string) => boolean): string | null {
  const link = LINKS[source as LedgerSource];
  return link && can(link.perm) ? link.path(id) : null;
}

/** A signed movement split into its Dr and Cr columns ("" when it is not on that side). */
export function drCr(signed: string | number, digits: 2 | 3): { dr: string; cr: string } {
  const v = Number(Number(signed ?? 0).toFixed(digits));
  const text = Math.abs(v).toLocaleString("en-IN", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  return v < 0 ? { dr: text, cr: "" } : v > 0 ? { dr: "", cr: text } : { dr: "", cr: "" };
}

/** The transaction (document) date, shown only when it differs from the posting date. */
export function differentTransactionDate(posting: string, transaction: string | null): string | null {
  return transaction && transaction !== posting ? transaction : null;
}

/** A purchase with no ledger posting (Cash and Carry, historical, or such a purchase cancelled),
 *  listed for information only: no Dr / Cr, the running balance is unchanged. */
export function isInfoRow(row: { kind: string }): boolean {
  return row.kind === "info";
}

/** A reversal entry (it cancels an earlier entry out). */
export function isReversal(row: { reverses_id: number | null }): boolean {
  return row.reverses_id != null;
}

/** The revision an entry belongs to: a purchase's amendment number, or the version of a Dealer
 *  Transaction or Purchase Return (shown from version 2, since version 1 is the original). */
export function revisionText(source: string, n: number | null): string | null {
  if (!n) return null;
  if (source === "purchase") return `Amendment ${n}`;
  return n > 1 ? `Version ${n}` : null;
}

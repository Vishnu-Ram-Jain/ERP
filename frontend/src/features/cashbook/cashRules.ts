/** Cash Book and Cash Transfer: the rules the screens share with the server (backend/app/modules/cash_book). Pure, unit-tested. */
import { roundMoney } from "../../core/money.ts";

export type EntryKind = "bank_deposit" | "bank_withdrawal" | "owner_in" | "owner_out";
export const ENTRY_KINDS: { value: EntryKind; label: string }[] = [
  { value: "bank_deposit", label: "Deposited in the bank" },
  { value: "bank_withdrawal", label: "Taken from the bank" },
  { value: "owner_in", label: "Owner's money in" },
  { value: "owner_out", label: "Taken by the owner" },
];
export const ENTRY_LABEL: Record<string, string> = {
  opening: "Opening cash", count_difference: "Counted difference accepted", ...Object.fromEntries(ENTRY_KINDS.map((k) => [k.value, k.label])),
};

export type CountState = "exact" | "open" | "accepted" | "replaced" | "explained";
export const COUNT_STATE: Record<CountState, { text: string; color: string; tip: string }> = {
  exact: { text: "Exact", color: "green", tip: "The drawer held what the ERP showed." },
  open: { text: "Open", color: "orange", tip: "The difference is not accepted yet. The balance is unchanged." },
  accepted: { text: "Accepted", color: "blue", tip: "The balance was corrected once by this difference." },
  replaced: { text: "Counted again", color: "default", tip: "A newer count took its place." },
  explained: { text: "Explained", color: "green", tip: "Later entries for that day explain the difference." },
};

export type CashStatus = "in_transit" | "coming_back" | "completed";
export const CASH_STATUS: Record<CashStatus, { text: string; color: string }> = {
  in_transit: { text: "On the way", color: "orange" }, coming_back: { text: "Called back", color: "purple" }, completed: { text: "Completed", color: "green" } };
export const CASH_EVENT: Record<string, string> = {
  sent: "Sent", received: "Received", called_back: "Called back", returned: "Counted back at the sending branch",
  difference: "Closed as not found", difference_reversed: "Found again",
};

export interface CashActions { receive: boolean; call_back: boolean; take_back: boolean; difference: boolean; found: boolean }

/** What this person may do with a transfer in the branch they work in. The server decides again. */
export function cashActions(t: { status: CashStatus; from_branch_id: number; to_branch_id: number; difference: string }, here: number | undefined,
  can: (code: string) => boolean): CashActions {
  const from = t.from_branch_id === here, to = t.to_branch_id === here, settle = can("cash_transfer:settle") && (from || to);
  return {
    receive: t.status === "in_transit" && to && can("cash_transfer:receive"),
    call_back: t.status === "in_transit" && from && can("cash_transfer:call_back"),
    take_back: t.status === "coming_back" && from && can("cash_transfer:call_back"),
    difference: t.status !== "completed" && settle,
    found: settle && Number(t.difference) > 0,
  };
}

/** Counted less expected; null while nothing is typed. */
export function countDifference(counted: number | null | undefined, expected: string | null): number | null {
  return counted === null || counted === undefined || expected === null ? null : roundMoney(counted - Number(expected));
}

/** Short words for a difference: "₹50.00 short". */
export function differenceText(value: string | number, money: (v: number) => string): string {
  const n = Number(value);
  return n === 0 ? "No difference" : `${money(Math.abs(n))} ${n < 0 ? "short" : "more"}`;
}

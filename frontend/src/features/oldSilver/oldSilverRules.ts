/**
 * Old Silver Process rules (ERP-DEV-087), mirroring backend app/modules/old_silver/service.py.
 * Exact integer arithmetic: weights in milligrams, percentages in thousandths, half up.
 *
 * Melting (Gross basis): recovered pure = round3(Gross x Melting % / 100). When the recovered
 * Pure Weight is entered it is authoritative and the % is recalculated: round3(pure / Gross x 100).
 * Loss (grams) = Gross - recovered pure. Pure must be > 0 and never more than the Gross Wt.
 */
import { formatMg, mg } from "../dealerTransactions/settlementRules.ts";

const pctK = (s: string | number | null | undefined) => mg(s); // 3 decimals, like grams

function divHalfUp(a: number, b: number): number {
  return Math.floor((2 * a + b) / (2 * b));
}

export interface MeltingCalc {
  ok: boolean;
  pure: string;
  pct: string;
  loss: string;
  error?: string;
}

/** The figures of a Melting entry from what was entered: the recovered pure weight (preferred)
 *  or the Melting %. */
export function meltingCalc(gross: string, entered: { pure?: string | null; pct?: string | null }): MeltingCalc {
  const g = mg(gross);
  const empty = { ok: false, pure: "", pct: "", loss: "" };
  if (!(g > 0)) return { ...empty, error: "No Gross Wt." };
  let pure: number;
  let pct: number;
  if (entered.pure != null && String(entered.pure).trim() !== "") {
    pure = mg(entered.pure);
    pct = pure > 0 ? divHalfUp(pure * 100000, g) : 0;
  } else if (entered.pct != null && String(entered.pct).trim() !== "") {
    pct = pctK(entered.pct);
    if (!(pct > 0) || pct > 100000) return { ...empty, error: "Melting % must be greater than 0 and at most 100." };
    pure = divHalfUp(g * pct, 100000);
  } else {
    return { ...empty, error: "Enter the recovered Pure Weight or the Melting %." };
  }
  if (!(pure > 0)) return { ...empty, error: "The recovered Pure Weight must be greater than 0." };
  if (pure > g) {
    return { ...empty, error: `The recovered Pure Weight ${formatMg(pure)} g cannot be more than the Gross Wt ${formatMg(g)} g.` };
  }
  return { ok: true, pure: formatMg(pure), pct: formatMg(pct), loss: formatMg(g - pure) };
}

export type ProcessStatus = "awaiting" | "pending" | "processed";

export const PROCESS_STATUS_LABEL: Record<ProcessStatus, string> = {
  awaiting: "Awaiting Processing",
  pending: "Processing Pending",
  processed: "Processed",
};

export const BATCH_STATUS_LABEL: Record<string, string> = {
  pending: "Pending",
  processed: "Processed",
  open: "Open",
  completed: "Completed",
  cancelled: "Cancelled",
};

/** Weight still to tag on a receipt line (never negative; 0 once closed). */
export function pendingWeight(gross: string, tagged: string, closed: boolean): string {
  if (closed) return "0.000";
  return formatMg(Math.max(mg(gross) - mg(tagged), 0));
}

/** The pieces entered for one line must fit in what is left to tag (equal is allowed). */
export function tagWeightError(pending: string, weights: string[]): string | null {
  const ws = weights.map((w) => mg(w));
  if (!ws.length) return "Enter at least one piece.";
  if (ws.some((w) => !(w > 0))) return "Every piece needs a Gross Wt greater than 0.";
  const total = ws.reduce((a, b) => a + b, 0);
  if (total > mg(pending)) return `Cannot tag ${formatMg(total)} g. Only ${pending} g is left to tag on this line.`;
  return null;
}

/** Signed pure grams of a movement, e.g. "+11.625" / "-2.000". */
export function signedGrams(v: string): string {
  const n = mg(v);
  return `${n > 0 ? "+" : ""}${formatMg(n)}`;
}

export const SOURCE_LABEL: Record<string, string> = {
  opening: "Opening",
  adjustment: "Adjustment",
  melting: "Melting",
  dealer_transaction: "Dealer Transaction",
};

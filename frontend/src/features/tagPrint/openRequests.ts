/**
 * Print requests whose outcome is not known yet. Pure: no React, no network.
 *
 * The server keeps the list, for every user and computer, and refuses a new request for the same tags (in a pilot: for
 * any tag) until someone has reported what came out of the printer. This only decides what the page shows.
 */
import type { PreviewKind } from "./printFlow.ts";

export type LabelResult = "printed" | "not_printed" | "unknown";
export const RESULT_TEXT: Record<LabelResult, string> = { printed: "Came out", not_printed: "Did not come out", unknown: "Not known" };
export const OUTCOME_REASON_MIN = 10;

/** One row of `GET /tag-print/requests/unresolved`. */
export interface OpenRequest {
  request_id: number;
  kind: PreviewKind;
  requested_at: string;
  user_id: number;
  user_name: string | null;
  config_version: number;
  /** `not_opened`: its print dialog never opened, so nothing can have come out. */
  state: "not_opened" | "awaiting_outcome";
  handed_over_at: string | null;
  labels: { position: number; product_id: number | null; tag_number: string }[];
  /** It belongs to a pilot: a label that did not come out ends that pilot. */
  pilot: boolean;
  mine: boolean;
  can_report: boolean;
}

export interface OutcomeBody { results: { position: number; result: LabelResult }[]; reason: string | null }

/** The open requests that stop this page from printing, oldest first. `pilot`: a pilot limits these labels. */
export function inTheWay(open: readonly OpenRequest[], kind: PreviewKind, ids: readonly number[], pilot: boolean): OpenRequest[] {
  const wanted = new Set(ids);
  return open.filter((r) => r.kind === kind && (kind === "test" || (pilot && r.pilot)
    || r.labels.some((l) => l.product_id !== null && wanted.has(l.product_id))));
}

/** Every label starts unanswered: nobody should confirm a label they did not look at. */
export function outcomeBody(r: OpenRequest, results: Partial<Record<number, LabelResult>>, reason: string): OutcomeBody | string {
  const left = r.labels.filter((l) => !results[l.position]);
  if (left.length) return `${left.length} label${left.length === 1 ? " has" : "s have"} no answer yet.`;
  const out = r.labels.map((l) => ({ position: l.position, result: results[l.position]! }));
  const lost = out.some((x) => x.result !== "printed");
  if (lost && reason.trim().length < OUTCOME_REASON_MIN) return `Say what happened (at least ${OUTCOME_REASON_MIN} characters).`;
  return { results: out, reason: lost ? reason.trim() : null };
}

export const allOf = (r: OpenRequest, result: LabelResult): Partial<Record<number, LabelResult>> =>
  Object.fromEntries(r.labels.map((l) => [l.position, result]));

export const endsPilot = (r: OpenRequest, results: Partial<Record<number, LabelResult>>) =>
  r.pilot && Object.values(results).some((x) => x !== undefined && x !== "printed");

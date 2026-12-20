/**
 * The Tag Print Preview workflow (P5): pure decisions, no DOM and no React, shared by every
 * entry point (Inventory, Asset view, Receipt Tagging, Non-Tag Entry, Tag Print Configuration).
 *
 * Opening follows the Sales bill print: a new browser tab with no menu (`window.open(url, "_blank")`),
 * so the page that opened it keeps its filters, scroll position and selection; Close closes the tab.
 * The preview reads the SAVED configuration only; Print asks the server first (`POST
 * /tag-print/requests[/test]`), which checks every label, and only an accepted response is printed.
 */
import type { PrintPreviewOut } from "./printTypes.ts";
import type { PilotOut } from "./types.ts";

/** This page's renderer version (`X-Tag-Renderer-Version`); must equal the server's. */
export const CLIENT_RENDERER_VERSION = 3;
export const RENDERER_HEADER = "X-Tag-Renderer-Version";
export const ENV_HEADER = "X-Tag-Print-Env";
export const PREVIEW_PATH = "/tag-print/preview";
export const MAX_LABELS = 200;

export type PreviewKind = "labels" | "test";
export interface Selection {
  kind: PreviewKind;
  ids: number[];
  /** Where the preview was opened from (display only). */
  from: string | null;
  error: string | null;
}

/** The URL an entry point opens. `ids` keep the user's order; duplicates are dropped. */
export function previewUrl(kind: PreviewKind, ids: readonly number[] = [], from?: string): string {
  const q = new URLSearchParams();
  if (kind === "test") q.set("test", "1");
  else q.set("ids", Array.from(new Set(ids)).join(","));
  if (from) q.set("from", from);
  return `${PREVIEW_PATH}?${q.toString()}`;
}

/** The question after tagging, with one print per group of at most ``MAX_LABELS`` tags (in tagging order). */
export function printQuestion(ids: readonly number[]): { title: string; question: string; groups: { label: string; ids: number[] }[] } {
  const n = ids.length;
  const groups: { label: string; ids: number[] }[] = [];
  for (let i = 0; i < n; i += MAX_LABELS) {
    const part = ids.slice(i, i + MAX_LABELS);
    groups.push({ ids: part, label: n > MAX_LABELS ? `Print tags ${i + 1} to ${i + part.length}` : n === 1 ? "Print tag" : `Print ${n} tags` });
  }
  return {
    title: n === 1 ? "1 item is tagged" : `${n} items are tagged`,
    question: (n === 1 ? "Do you want to print this tag?" : `Do you want to print these ${n} tags?`)
      + (n > MAX_LABELS ? ` At most ${MAX_LABELS} tags print at once, so print them group by group.` : ""),
    groups,
  };
}

export function parseSelection(search: string): Selection {
  const q = new URLSearchParams(search);
  const from = q.get("from");
  if (q.get("test") === "1") return { kind: "test", ids: [], from, error: null };
  const raw = (q.get("ids") ?? "").split(",").map((s) => s.trim()).filter(Boolean);
  const ids = raw.map(Number);
  if (!raw.length) return { kind: "labels", ids: [], from, error: "No item was selected for printing." };
  if (ids.some((n) => !Number.isInteger(n) || n < 1)) return { kind: "labels", ids: [], from, error: "The item list in the address is not valid." };
  if (new Set(ids).size !== ids.length) return { kind: "labels", ids: [], from, error: "An item appears more than once in the selection." };
  if (ids.length > MAX_LABELS) return { kind: "labels", ids: [], from, error: `At most ${MAX_LABELS} tags can be printed at once.` };
  return { kind: "labels", ids, from, error: null };
}

/** The O-4 environment signal from `navigator.userAgentData` (Chrome and Edge provide it). */
export function printEnvHeader(nav: { userAgentData?: { brands?: { brand: string; version: string }[]; mobile?: boolean } }): string {
  const d = nav.userAgentData;
  return JSON.stringify({ brands: (d?.brands ?? []).map((b) => ({ brand: b.brand, version: b.version })), mobile: d ? Boolean(d.mobile) : null });
}

export function newIdempotencyKey(): string {
  const c = globalThis.crypto;
  return `tp-${c.randomUUID().replace(/-/g, "")}`;
}

export const PILOT_NOTICE = "PILOT LABELS: hold for inspection; do not attach or release";
export const LIMITED_NOTICE = "Limited P6 (PT6, PT13 partial; long text unverified in print)";

/** The pilot that limits this preview's real labels, or null (TEST ONLY, full acceptance, pilot passed). */
export function openPilot(p: Pick<PrintPreviewOut, "kind" | "readiness">): PilotOut | null {
  const pilot = p.kind === "labels" ? p.readiness.pilot ?? null : null;
  return pilot && pilot.status !== "passed" ? pilot : null;
}

export interface PrintReadiness {
  allowed: boolean;
  /** Why Print is not offered (empty when allowed). Advisory: the server decides on Print. */
  reasons: string[];
}

const NOT_CONFIGURED: Record<string, string> = {
  no_configuration: "No Tag Print Configuration has been saved yet.",
  schema_1: "The saved configuration predates the physical tag measurements: open Tag Print Configuration and save it.",
  measurements_missing: "The saved configuration has incomplete tag measurements.",
};

/** Whether the Print button is offered. The server re-checks everything when it is pressed. */
export function printReadiness(p: PrintPreviewOut, opts: { fontsReady: boolean; framed: boolean; placed: boolean }): PrintReadiness {
  const reasons: string[] = [];
  const r = p.readiness;
  if (p.renderer.renderer_version !== CLIENT_RENDERER_VERSION) reasons.push("This page uses another label renderer version: reload it.");
  if (!r.configured) reasons.push(NOT_CONFIGURED[r.not_configured_reason ?? ""] ?? "The saved configuration is not complete.");
  else {
    for (const b of r.blockers) {
      if (p.kind === "test" && b.real_print_only) continue;
      reasons.push(b.message);
    }
  }
  if (p.kind === "labels") {
    const refused = p.items.filter((i) => !i.printable);
    if (refused.length) reasons.push(`${refused.length} selected item${refused.length > 1 ? "s" : ""} cannot be printed (listed below): go back and change the selection.`);
  }
  const pilot = openPilot(p);
  if (pilot && pilot.remaining > 0 && p.selected_count > pilot.remaining) {
    reasons.push(`Only ${pilot.remaining} of the ${pilot.limit} pilot labels ${pilot.remaining === 1 ? "is" : "are"} left: select fewer items.`);
  }
  if (!opts.framed) reasons.push("The tag shape cannot be drawn from the saved measurements.");
  else if (!opts.placed) reasons.push("The safe printable regions are not defined (margins and keep-out not chosen).");
  if (!opts.fontsReady) reasons.push("The bundled label font is not loaded and verified.");
  const allowedByState = p.kind === "test" ? r.test_only_allowed : r.real_print_allowed;
  if (!allowedByState && !reasons.length) reasons.push("The physical readiness state does not allow this print.");
  return { allowed: reasons.length === 0 && allowedByState, reasons: Array.from(new Set(reasons)) };
}

/** "Previewing 1 of N tags" (N = every selected item; the test label is one tag). */
export function previewCaption(p: Pick<PrintPreviewOut, "kind" | "selected_count" | "representative">): string {
  if (p.kind === "test") return "Previewing the TEST ONLY label";
  if (!p.representative) return `No printable tag among the ${p.selected_count} selected`;
  return `Previewing 1 of ${p.selected_count} tag${p.selected_count === 1 ? "" : "s"}`;
}

export function actionCounts(p: Pick<PrintPreviewOut, "items">): { print: number; reprint: number; refused: number } {
  let print = 0, reprint = 0, refused = 0;
  for (const i of p.items) {
    if (!i.printable) refused += 1;
    else if (i.would_be === "reprint") reprint += 1;
    else print += 1;
  }
  return { print, reprint, refused };
}

/** The saved configuration the server reports now (GET /tag-print/physical/readiness). */
export interface LatestSaved { config_version: number | null; state: string }

/**
 * Why this preview's snapshot is out of date, or null. A newer saved version, or a readiness state
 * that changed since the preview was prepared, means the drawing and the Print decision no longer
 * describe what the server would do: the preview must be refreshed. (The server refuses a stale
 * version on Print in any case; this only tells the user before they press it.)
 */
export function snapshotStale(p: Pick<PrintPreviewOut, "config_version" | "readiness">, latest: LatestSaved | undefined): string | null {
  if (!latest) return null;
  if (latest.config_version !== p.config_version) {
    return `The tag print configuration was saved again (now version ${latest.config_version ?? "none"}; this preview shows version ${p.config_version}).`;
  }
  if (latest.state !== p.readiness.state) {
    return `The physical readiness changed (now ${latest.state}; this preview was prepared as ${p.readiness.state}).`;
  }
  return null;
}

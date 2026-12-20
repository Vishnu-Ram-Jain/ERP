/**
 * The P0 and P6 screens' rules (B4 / B5): pure, no React, no network.
 *
 * The form asks for what each test measured, in the shape `p6_rules.py` reads. It starts EMPTY and never suggests
 * a passing value; the server compares every number with the criterion and works out the run's outcome.
 */
import { printerMissing } from "./physicalForms.ts";
import { LAYOUT_KEYS, type FieldKey, type ReadinessOut, type TagPrintConfig } from "./types.ts";

export type RunKind = "full" | "spot_check";
export type ItemResult = "FULL_PASS" | "PARTIAL" | "FAIL" | "BLOCKED" | "NOT_APPLICABLE";
export const RESULT_LABELS: Record<ItemResult | "NOT_RUN", string> = {
  FULL_PASS: "Passed", PARTIAL: "Partly tested", FAIL: "Failed", BLOCKED: "Could not be tested",
  NOT_APPLICABLE: "Not applicable", NOT_RUN: "Not done",
};

// --- the measurements of each test -------------------------------------------------------------------
export type Spec = { k: string; label: string; unit?: string } & (
  | { t: "yes" | "int" | "num" | "text" | "request" | "requests" }
  | { t: "pick"; options: [string, string][] }
  | { t: "group"; fields: Spec[] }
  | { t: "rows"; fields: Spec[]; start?: (c: RunContext) => Record<string, unknown>[] });

/** What the rows of a test are about: the chosen TEST ONLY requests and the saved layout. */
export interface RunContext { requestIds: number[]; fields: { key: FieldKey; label: string }[]; fonts: string[] }

const yes = (k: string, label: string): Spec => ({ t: "yes", k, label });
const int = (k: string, label: string): Spec => ({ t: "int", k, label });
const num = (k: string, label: string, unit?: string): Spec => ({ t: "num", k, label, unit });
const text = (k: string, label: string): Spec => ({ t: "text", k, label });
const pick = (k: string, label: string, options: [string, string][]): Spec => ({ t: "pick", k, label, options });
const READING = [num("dx_top", "X at top", "mm"), num("dx_bottom", "X at bottom", "mm"), num("dy_left", "Y at left", "mm"), num("dy_right", "Y at right", "mm")];
const HOW = [text("reference", "Measured against"), text("instrument", "Instrument"), num("instrument_accuracy_mm", "Instrument accuracy", "mm")];
const REQUEST: Spec = { t: "request", k: "request_id", label: "TEST ONLY request" };
const scans = (good: string, label: string): Spec[] => [int("scans", "Scans"), int(good, label)];
const attached = (k: string, label: string): Spec => ({ t: "group", k, label, fields: [
  yes("keepout_clear", "Nothing printed in the no-print band"), yes("both_blocks_readable", "Both sides readable")] });

export interface ItemSpec { key: string; title: string; how: string; fields: Spec[] }
export const ITEMS: ItemSpec[] = [
  { key: "PT1", title: "Print gate", how: "Try to print a real tag before P6: it must be refused. Then print a TEST ONLY label.", fields: [
    pick("real_print_refusal_code", "The real tag was refused because", [["tag_print_physical_unaccepted", "Printing is not accepted yet (P6)"]]),
    yes("test_only_accepted", "The TEST ONLY label was printed")] },
  { key: "PT2", title: "Feed and sensor", how: "Print one TEST ONLY request with 20 copies. Inspect every label and the gaps.", fields: [
    REQUEST, int("labels_printed", "Labels printed"), int("labels_good", "Good labels"), int("skipped", "Skipped tags"), int("doubled", "Double prints"),
    int("misregistered", "Out of position"), int("error_led_events", "Error light events"), yes("tear_in_gap", "Every tear is in the gap")] },
  { key: "PT3", title: "Alignment at the start of a run", how: "Measure 5 labels, each from its own TEST ONLY request. Enter measured minus expected; minus is left or up.", fields: [
    ...HOW, { t: "rows", k: "readings", label: "Labels", fields: [REQUEST, ...READING], start: (c) => c.requestIds.map((request_id) => ({ request_id })) }] },
  { key: "PT4", title: "Alignment drift in a batch", how: "Print one request with 20 copies. Measure labels 1, 5, 10, 15 and 20.", fields: [
    ...HOW, REQUEST, { t: "rows", k: "readings", label: "Labels", fields: [int("label", "Label no."), ...READING], start: () => [1, 5, 10, 15, 20].map((label) => ({ label })) }] },
  { key: "PT5", title: "Fold and attachment", how: "Fold or attach printed TEST ONLY tags to a ring, a chain and a bangle, as in the shop.", fields: [
    { t: "group", k: "q1", label: "About the tag", fields: [
      pick("line_nature", "The line on the tag is", [["fold", "A fold"], ["crease", "A crease"], ["glue_line", "A glue line"], ["manufacturing_mark", "A manufacturing mark"], ["print_boundary", "A print boundary"]]),
      yes("two_printable_faces", "It has two printable faces"), yes("tail_wraps_item", "The tail wraps around the item"),
      yes("adhesive_elsewhere", "There is adhesive anywhere else"), yes("second_part", "The tag has a second part")] },
    attached("ring", "Ring"), attached("chain", "Chain"), attached("bangle", "Bangle")] },
  { key: "PT6", title: "Margins and clipping", how: "Inspect TEST ONLY labels under a loupe. Full scope needs the calibration labels (P4-X1), which are not authorised, so this can only be partly tested.", fields: [
    yes("test_only_text_inside", "The text is inside its box"), yes("marking_inside", "The TEST ONLY marking is inside"), yes("qr_inside", "The QR is inside"),
    yes("clear_of_margins_and_keepout", "Nothing is in a margin or the no-print band"), yes("boundary_report_attached", "The longest-text report is attached (evidence)")] },
  { key: "PT7", title: "Smallest readable text", how: "Print TEST ONLY labels with smaller and smaller text, regular and bold. Save the result in the printer settings first, then print the run's labels.", fields: [
    num("min_legible_pt", "Smallest readable size", "pt"), num("distance_cm", "Reading distance", "cm"), int("readers", "People who read it"),
    { t: "rows", k: "fonts", label: "Smallest size per font", fields: [text("family", "Font"), num("regular_pt", "Regular", "pt"), num("bold_pt", "Bold", "pt")], start: (c) => c.fonts.map((family) => ({ family })) }] },
  { key: "PT8", title: "Smallest readable QR", how: "Print TEST ONLY labels with a smaller and smaller QR. Scan each 20 times. Save the result in the printer settings first.", fields: [
    int("min_qr_module_dots", "Smallest module (dots)"), ...scans("first_attempt_reads", "Read at the first attempt")] },
  { key: "PT9", title: "Batch consistency", how: "Print 3 requests one after the other and one with 20 copies. Compare them with the print history.", fields: [
    { t: "requests", k: "request_ids", label: "The 4 requests" }, int("dialogs_per_request", "Print windows per request"), yes("labels_match_history", "Labels match the history")] },
  { key: "PT10", title: "Print quality", how: "Inspect the 20 labels of PT2 under a loupe.", fields: [
    int("labels_inspected", "Labels inspected"), yes("qr_edges_sharp", "QR edges are sharp"), int("voids_or_streaks", "Labels with gaps or streaks"),
    text("darkness", "Darkness setting"), text("speed", "Speed setting")] },
  { key: "PT11", title: "Recovery", how: "Let the paper end, or open the head, in the middle of a print.", fields: [
    pick("condition", "What was done", [["paper_end", "Paper end"], ["head_open", "Head open"]]), yes("error_led", "The error light came on"),
    int("unrequested_reprints", "Labels printed again by themselves")] },
  { key: "PT12", title: "Repeat after a layout change", how: "Change offset X by 0.1 mm and save. Then send an earlier TEST ONLY request of yours again with the button below: it must be refused. The button never opens the print window.", fields: [
    pick("replay_refusal_code", "It was refused because", [["print_request_layout_stale", "The tag layout has changed since"]]), int("rows_written", "New history entries")] },
  { key: "PT13", title: "Printed text width", how: "Measure the width of the printed texts on a TEST ONLY label. Full scope needs the calibration labels (P4-X1), so this can only be partly tested.", fields: [
    { t: "rows", k: "widths", label: "Texts", fields: [pick("field", "Field", []), num("measured_mm", "Measured width", "mm"), yes("inside_box", "Inside its box")], start: (c) => c.fields.map((f) => ({ field: f.key })) },
    int("tripwire_mismatches", "Width warnings in the browser")] },
  { key: "S1", title: "Scan: existing 8-digit tags", how: "Scan 10 existing tags into Notepad.", fields: scans("exact", "Exactly right") },
  { key: "S2", title: "Scan: older tag numbers", how: "Scan 10 tags with older numbers into Notepad.", fields: scans("exact", "Exactly right") },
  { key: "S3", title: "Scan: printed labels", how: "Scan the printed TEST ONLY labels of PT2, not the screen.", fields: [
    int("labels_scanned", "Labels scanned"), int("exact", "Exactly right"), text("payload", "Text read")] },
  { key: "S4", title: "Scan into Silvix", how: "Scan 10 times into Find Asset and 10 times into Add Sale.", fields: [
    { t: "group", k: "find_asset", label: "Find Asset", fields: scans("exact", "Exactly right") },
    { t: "group", k: "add_sale", label: "Add Sale", fields: scans("exact", "Exactly right") }] },
  { key: "S5", title: "Scan: no lost characters", how: "50 scans one after the other, compared with the printed numbers.", fields: [
    ...scans("identical", "Identical"), int("wrong_characters", "Wrong characters")] },
  { key: "S6", title: "Scan: capitals and spaces", how: "Scan a TEST ONLY label with Caps Lock on and off.", fields: [
    yes("case_kept_caps_on", "Capitals kept with Caps Lock on"), yes("case_kept_caps_off", "Capitals kept with Caps Lock off"), int("stray_spaces", "Extra spaces")] },
  { key: "S7", title: "Scan: Enter at the end", how: "Scan into Notepad: each scan must add exactly one new line.", fields: [
    ...scans("exactly_one_enter", "With exactly one Enter"), int("other_keys", "Other keys sent")] },
  { key: "S8", title: "Scan: distance and angle", how: "Flat at 25, 50, 100 and 150 mm; tilted 30 degrees; attached to a ring, a chain and a bangle.", fields: [
    num("working_distance_mm", "Usual distance", "mm"), num("range_min_mm", "Nearest", "mm"), num("range_max_mm", "Farthest", "mm"),
    int("flat_scans", "Flat scans"), int("flat_reads", "Flat scans read"), int("tilted_scans", "Tilted scans"), int("tilted_reads", "Tilted scans read"),
    int("ring_attempts", "Attempts on a ring"), int("chain_attempts", "Attempts on a chain"), int("bangle_attempts", "Attempts on a bangle")] },
  { key: "S9", title: "Scanner: wireless reliability", how: "100 scans across the counter; then after 30 minutes idle, and after recharging.", fields: [
    int("scans", "Scans"), int("lost", "Lost scans"), yes("reconnects_after_idle", "Connects again after idle"), yes("pairing_survives_recharge", "Still paired after recharging")] },
];
const SPOT = ["PT3", "PT13", "S3"];
export const LIMITED_ITEMS = ["PT6", "PT13"];
export const itemsOf = (kind: RunKind) => (kind === "full" ? ITEMS : ITEMS.filter((i) => SPOT.includes(i.key)));

/** PT6 and PT13 cannot pass in full without the calibration labels; only PT5 can be not applicable. */
export function resultsFor(key: string): ItemResult[] {
  return [...(LIMITED_ITEMS.includes(key) ? [] : ["FULL_PASS" as const]), "PARTIAL", "FAIL", "BLOCKED", ...(key === "PT5" ? ["NOT_APPLICABLE" as const] : [])];
}

/** The server names a measurement by its key ("readings[2].dx_top must be ..."): shown with the form's label. */
export function explain(spec: ItemSpec, message: string): string {
  const labels = new Map<string, string>();
  const collect = (fields: Spec[]) => fields.forEach((f) => { labels.set(f.k, f.label); if ("fields" in f) collect(f.fields); });
  collect(spec.fields);
  const path = /^([a-z0-9_]+(?:\[\d+\])?(?:\.[a-z0-9_]+)*) (.*)$/s.exec(message);
  if (!path) return message;
  const parts = path[1].split(".").map((p) => { const [, k, row] = /^([a-z0-9_]+)(?:\[(\d+)\])?$/.exec(p)!; return labels.has(k) ? `${labels.get(k)}${row ? `, row ${row}` : ""}` : null; });
  return parts.includes(null) ? message : `${parts.join(", ")}: ${path[2]}`;
}

// --- the run -------------------------------------------------------------------------------------------
export interface ItemDraft {
  result: ItemResult | null;
  measurements: Record<string, unknown>;
  scope_performed: string; scope_missing: string; blocked_by: string; na_reason: string;
  note: string; evidence: string; tested_by: string; tested_at: string | null;
}
export const ENVIRONMENT_FIELDS = [
  { k: "os_name", label: "Windows edition", required: true }, { k: "os_build", label: "Windows build", required: true },
  { k: "driver_name", label: "Printer driver", required: true }, { k: "driver_version", label: "Driver version" }, { k: "printer_port", label: "Printer port" },
  { k: "stock_name", label: "Paper name in the driver" }, { k: "media_type", label: "Media type" }, { k: "print_method", label: "Print method" },
  { k: "darkness", label: "Darkness" }, { k: "speed", label: "Speed" }, { k: "dialog_settings", label: "Print window settings" },
] as const;
export interface RunDraft {
  /** The layout the draft was made for; a draft of another layout must not be recorded. */
  f2: string | null;
  kind: RunKind;
  requestIds: number[];
  scannerSerial: string;
  environment: Record<string, string>;
  items: Record<string, ItemDraft>;
}

export const emptyRun = (f2: string | null): RunDraft => ({ f2, kind: "full", requestIds: [], scannerSerial: "", environment: {}, items: {} });

export function startItem(spec: ItemSpec, result: ItemResult, ctx: RunContext, testedBy: string, now: Date): ItemDraft {
  const measurements: Record<string, unknown> = {};
  for (const f of spec.fields) if (f.t === "rows" && f.start) measurements[f.k] = f.start(ctx);
  return { result, measurements, scope_performed: "", scope_missing: "", blocked_by: "", na_reason: "", note: "", evidence: "",
    tested_by: testedBy, tested_at: now.toISOString() };
}

/** Blank entries are left out: the server then says "is not recorded" instead of reading a guess. */
export function filled(v: unknown): unknown {
  if (Array.isArray(v)) {
    const rows = v.map(filled).filter((x) => x !== undefined);
    return rows.length ? rows : undefined;
  }
  if (v !== null && typeof v === "object") {
    const entries = Object.entries(v).map(([k, x]) => [k, filled(x)] as const).filter(([, x]) => x !== undefined);
    return entries.length ? Object.fromEntries(entries) : undefined;
  }
  if (typeof v === "string") return v.trim() || undefined;
  return v === null ? undefined : v;
}

const lines = (s: string) => s.split("\n").map((x) => x.trim()).filter(Boolean);

export function runBody(d: RunDraft, configVersion: number, printerSerial: string | null) {
  const line = (s: string) => s.trim() || null;
  return {
    kind: d.kind, config_version: configVersion, f2: d.f2, printer_serial: printerSerial, scanner_serial: line(d.scannerSerial),
    environment: (filled(d.environment) ?? {}) as Record<string, string>,
    checklist: itemsOf(d.kind).filter((i) => d.items[i.key]?.result).map(({ key }) => {
      const x = d.items[key];
      return { item: key, result: x.result, measurements: (filled(x.measurements) ?? {}) as Record<string, unknown>,
        scope_performed: line(x.scope_performed), scope_missing: line(x.scope_missing), blocked_by: line(x.blocked_by),
        na_reason: line(x.na_reason), note: line(x.note), evidence_refs: lines(x.evidence), tested_by: line(x.tested_by), tested_at: x.tested_at };
    }),
    test_request_ids: [...d.requestIds].sort((a, b) => a - b),
  };
}

/** What stops the run from being sent at all. The measurements are checked by the server. */
export function runProblems(d: RunDraft, currentF2: string | null): string[] {
  const out: string[] = [];
  if (!d.f2 || d.f2 !== currentF2) out.push("This draft was made for another tag layout or printer setting. Clear it and start again.");
  if (!d.requestIds.length) out.push("Choose the TEST ONLY requests printed for this run.");
  if (!d.environment.browser || !/^\d{1,5}(\.\d{1,6}){3}$/.test(d.environment.browser_version ?? "")) out.push("Enter the browser and its full version (four numbers).");
  const missing = ENVIRONMENT_FIELDS.filter((f) => "required" in f && !d.environment[f.k]?.trim()).map((f) => f.label);
  if (missing.length) out.push(`Enter: ${missing.join(", ")}.`);
  if (!itemsOf(d.kind).some((i) => d.items[i.key]?.result)) out.push("Enter the result of at least one test.");
  return out;
}

// --- evidence (20.1, 24) ----------------------------------------------------------------------------------
export const EVIDENCE: [string, string][] = [
  ["W1", "Windows edition and build (winver)"], ["W2", "Installed printer driver name"], ["W3", "Driver version and provider"],
  ["W4", "USB connection and port"], ["W5", "Paper size, media type, method, darkness and speed"], ["W6", "Position adjustments in the driver"],
  ["W7", "Browser and version"], ["W8", "Printer self-test page"], ["W9", "Scanner shown as a keyboard in Device Manager"],
  ["self_test", "Self-test: print width and firmware"], ["sensor_waveform", "Sensor waveform print"], ["media_ribbon", "Tag stock and ribbon material"],
];

// --- the history -------------------------------------------------------------------------------------------
export interface RunOut {
  id: number; kind: RunKind; outcome: string; config_version: number; f2: string; printer_serial: string | null; scanner_serial: string | null;
  checklist: { item: string; result: ItemResult | "NOT_RUN"; note?: string | null; tested_by?: string | null; tested_at?: string | null }[];
  open_items: { item: string; result: string; scope_missing: string | null; blocked_by: string | null; below_minimum: string[] }[];
  test_request_ids: number[]; recorded_by_user_id: number; recorded_at: string; matches_current: boolean;
  /** It already supported an acceptance, or an acceptance ended after its labels were printed: not a fresh validation. */
  spent?: boolean;
}
export interface RiskOut {
  id: number; decision_ref: "O-8" | "O-9"; scope: Record<string, unknown>; rationale: string; status: "recorded" | "revoked"; approved_at: string;
  approver: { full_name: string; verified_by?: string };
}
export interface AcceptanceOut {
  id: number; status: "active" | "revoked" | "risk_revoked" | "not_current"; scope: "full" | "limited"; test_run_id: number; f2: string;
  accepted_config_version: number; risk_acceptance_ids: number[]; accepted_at: string; accepted_by_user_id: number; pilot: ReadinessOut["pilot"];
}
export interface ConfirmationOut {
  id: number; basis: string; decision_ref: string | null; config_version: number; estimated_keys: string[]; confirmed_at: string; confirmed_by_user_id: number;
  notes: string | null; status: "head" | "superseded" | "revoked" | "lineage_revoked";
}
export interface PhysicalHistory {
  confirmations: ConfirmationOut[];
  revocations: { id: number; confirmation_id: number | null; acceptance_id: number | null; risk_acceptance_id: number | null; reason: string; revoked_by_user_id: number; revoked_at: string }[];
  test_runs: RunOut[]; owner_risk_acceptances: RiskOut[]; acceptances: AcceptanceOut[];
  verifications: { id: number; acceptance_id: number; outcome: "passed" | "failed"; results: { tag_number: string; result: string; note: string | null }[]; root_cause: string | null; recorded_at: string }[];
}

/** The newest run that can support a NEW acceptance of the saved layout. */
export function passedRun(h: PhysicalHistory): RunOut | null {
  return h.test_runs.find((r) => r.kind === "full" && r.matches_current && !r.spent && (r.outcome === "passed_full" || r.outcome === "passed_limited")) ?? null;
}

/** The unused record that covers this run and this printer, mirroring `p6._usable_risks`. */
export function usableRisk(h: PhysicalHistory, ref: "O-8" | "O-9", run: RunOut | null, cfg: TagPrintConfig): RiskOut | null {
  const used = new Set(h.acceptances.flatMap((a) => a.risk_acceptance_ids ?? []));
  const p = cfg.physical.printer;
  return h.owner_risk_acceptances.find((r) => r.decision_ref === ref && r.status === "recorded" && (ref === "O-8"
    ? r.scope.printer_model === p.printer_model && r.scope.printer_serial === p.printer_serial && r.scope.printer_firmware === p.printer_firmware
    : run !== null && r.scope.test_run_id === run.id && r.scope.f2 === run.f2 && !used.has(r.id))) ?? null;
}

/** What an acceptance still needs, in order. `clarified`: TVS-E's written answer is entered instead of O-8. */
export function acceptanceNeeds(r: ReadinessOut, h: PhysicalHistory, cfg: TagPrintConfig, clarified: boolean): string[] {
  const out: string[] = [];
  const run = passedRun(h);
  if (!r.confirmation) out.push("The tag measurements are not confirmed (P0).");
  const open = LAYOUT_KEYS.filter((k) => (cfg.physical.layout[k]?.approval ?? "candidate") !== "owner_approved").length;
  if (open) out.push(`${open} of the 5 margins are not approved by the owner.`);
  const printer = printerMissing(cfg.physical.printer);
  if (printer.length) out.push(`Printer settings are missing: ${printer.join(", ")}.`);
  if (!run) out.push("No full test run has passed with the saved layout.");
  else {
    if (!run.printer_serial || run.printer_serial !== cfg.physical.printer.printer_serial) out.push("The test run does not name this printer's serial number.");
    if (!run.scanner_serial) out.push("The test run does not name the scanner's serial number.");
  }
  if (!clarified && !usableRisk(h, "O-8", run, cfg)) out.push("The owner's O-8 decision is not recorded for this printer.");
  if (run?.outcome === "passed_limited" && !usableRisk(h, "O-9", run, cfg)) out.push("The owner's O-9 decision is not recorded for this test run.");
  return out;
}

// --- the pilot inspection --------------------------------------------------------------------------------------
export interface PilotLabel { request_id: number; product_id: number; tag_number: string; values: Partial<Record<FieldKey, string>>; measure_widths: FieldKey[]; rupee: boolean }
export interface PilotDraft { result: "pass" | "fail" | null; scanned_text: string; first_attempt: boolean | null; inside_boxes: boolean | null; legible: boolean | null; rupee_rendered: boolean | null; widths: Partial<Record<FieldKey, number | null>>; note: string; inspector: string; inspected_at: string | null }
export const pilotKey = (l: Pick<PilotLabel, "request_id" | "product_id">) => `${l.request_id}-${l.product_id}`;
export const emptyPilot = (inspector: string, now: Date): PilotDraft => ({ result: null, scanned_text: "", first_attempt: null, inside_boxes: null, legible: null, rupee_rendered: null, widths: {}, note: "", inspector, inspected_at: now.toISOString() });

export function pilotResults(labels: PilotLabel[], drafts: Record<string, PilotDraft>) {
  return labels.filter((l) => drafts[pilotKey(l)]?.result).map((l) => {
    const d = drafts[pilotKey(l)];
    return {
      request_id: l.request_id, product_id: l.product_id, result: d.result, inspector: d.inspector.trim(), inspected_at: d.inspected_at, note: d.note.trim() || null,
      measurements: (filled({ scanned_text: d.scanned_text, first_attempt: d.first_attempt, inside_boxes: d.inside_boxes, legible: d.legible,
        rupee_rendered: l.rupee ? d.rupee_rendered : null,
        widths: l.measure_widths.filter((k) => d.widths[k] != null).map((field) => ({ field, measured_mm: d.widths[field] })) }) ?? {}) as Record<string, unknown>,
    };
  });
}

/** Why the inspection cannot be recorded yet, or null. A failed label may be recorded at any time: it ends the acceptance. */
export function pilotBlocked(labels: PilotLabel[], drafts: Record<string, PilotDraft>, limit: number, unresolved: readonly number[] = []): string | null {
  const done = labels.map((l) => drafts[pilotKey(l)]).filter((d) => d?.result);
  if (!done.length) return "Enter the result of the inspected labels.";
  if (done.some((d) => !d.inspector.trim() || !d.inspected_at)) return "Enter the inspector and the time for every inspected label.";
  if (done.some((d) => d.result === "fail")) return null;
  if (unresolved.length) return `It is not reported yet what came out for request ${unresolved.map((i) => `#${i}`).join(", ")}.`;
  if (labels.length < limit) return `${labels.length} of the ${limit} pilot labels are printed. A good result needs all ${limit}.`;
  return done.length < labels.length ? `${labels.length - done.length} labels are not inspected yet.` : null;
}

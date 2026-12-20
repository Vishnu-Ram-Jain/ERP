/** B4 / B5: the P0 / P6 forms send what the server reads, and never suggest a result. */
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  acceptanceNeeds, emptyPilot, emptyRun, EVIDENCE, explain, filled, ITEMS, itemsOf, passedRun, pilotBlocked, pilotKey, pilotResults, resultsFor,
  runBody, runProblems, startItem, usableRisk, type PhysicalHistory, type PilotLabel, type RunContext, type RunOut, type Spec,
} from "../src/features/tagPrint/p6Form.ts";
import { LAYOUT_KEYS, type ReadinessOut } from "../src/features/tagPrint/types.ts";
import { defaultConfig } from "./tagPrintFixtures.ts";

const CTX: RunContext = { requestIds: [4, 5], fields: [{ key: "mrp", label: "MRP" }], fonts: ["sans"] };
const NOW = new Date("2026-12-20T10:00:00Z");

/** The measurements `p6_rules.py` reads for each test: an unknown or missing key is refused there. */
const READING = ["dx_bottom", "dx_top", "dy_left", "dy_right"];
const HOW = ["instrument", "instrument_accuracy_mm", "reference"];
const ATTACHED = ["both_blocks_readable", "keepout_clear"];
const SERVER: Record<string, unknown> = {
  PT1: ["real_print_refusal_code", "test_only_accepted"],
  PT2: ["doubled", "error_led_events", "labels_good", "labels_printed", "misregistered", "request_id", "skipped", "tear_in_gap"],
  PT3: [...HOW, { readings: ["request_id", ...READING] }], PT4: [...HOW, "request_id", { readings: ["label", ...READING] }],
  PT5: [{ q1: ["adhesive_elsewhere", "line_nature", "second_part", "tail_wraps_item", "two_printable_faces"] }, { ring: ATTACHED }, { chain: ATTACHED }, { bangle: ATTACHED }],
  PT6: ["boundary_report_attached", "clear_of_margins_and_keepout", "marking_inside", "qr_inside", "test_only_text_inside"],
  PT7: ["distance_cm", "min_legible_pt", "readers", { fonts: ["bold_pt", "family", "regular_pt"] }],
  PT8: ["first_attempt_reads", "min_qr_module_dots", "scans"], PT9: ["dialogs_per_request", "labels_match_history", "request_ids"],
  PT10: ["darkness", "labels_inspected", "qr_edges_sharp", "speed", "voids_or_streaks"], PT11: ["condition", "error_led", "unrequested_reprints"],
  PT12: ["replay_refusal_code", "rows_written"], PT13: ["tripwire_mismatches", { widths: ["field", "inside_box", "measured_mm"] }],
  S1: ["exact", "scans"], S2: ["exact", "scans"], S3: ["exact", "labels_scanned", "payload"],
  S4: [{ find_asset: ["exact", "scans"] }, { add_sale: ["exact", "scans"] }], S5: ["identical", "scans", "wrong_characters"],
  S6: ["case_kept_caps_off", "case_kept_caps_on", "stray_spaces"], S7: ["exactly_one_enter", "other_keys", "scans"],
  S8: ["bangle_attempts", "chain_attempts", "flat_reads", "flat_scans", "range_max_mm", "range_min_mm", "ring_attempts", "tilted_reads", "tilted_scans", "working_distance_mm"],
  S9: ["lost", "pairing_survives_recharge", "reconnects_after_idle", "scans"],
};
type Shape = string | { [k: string]: Shape[] };
const shape = (specs: Spec[]): Shape[] => specs.map((s) => ("fields" in s ? { [s.k]: shape(s.fields) } : s.k));
const sorted = (x: unknown): string[] => (x as Shape[]).map((v) => (typeof v === "string" ? v : `${Object.keys(v)[0]}:${sorted(Object.values(v)[0]).join(",")}`)).sort();

test("every test asks exactly for the measurements the server reads", () => {
  assert.deepEqual(ITEMS.map((i) => i.key), Object.keys(SERVER));
  for (const i of ITEMS) assert.deepEqual(sorted(shape(i.fields)), sorted(SERVER[i.key]), i.key);
  assert.deepEqual(itemsOf("spot_check").map((i) => i.key), ["PT3", "PT13", "S3"]);
  assert.equal(EVIDENCE.length, 12);
});

test("nothing is pre-filled except which label, request, field or font a row is about", () => {
  for (const i of ITEMS) {
    const d = startItem(i, resultsFor(i.key)[0], CTX, "Tester", NOW);
    const given = JSON.stringify(filled(d.measurements) ?? {});
    const about = given.replace(/"(request_id|label|field|family)":("[a-z]+"|\d+)/g, "").replace(/"(readings|widths|fonts)":/g, "");
    assert.match(about, /^[{}[\],]*$/, i.key);
  }
  assert.ok(!resultsFor("PT6").includes("FULL_PASS") && !resultsFor("PT13").includes("FULL_PASS"));
  assert.deepEqual(ITEMS.filter((i) => resultsFor(i.key).includes("NOT_APPLICABLE")).map((i) => i.key), ["PT5"]);
});

test("the sent run: blanks are left out, a zero and a No are kept, tests not done are not sent", () => {
  const d = emptyRun("f".repeat(64));
  assert.equal(runProblems(d, d.f2).length, 4);
  d.requestIds = [5, 4];
  d.scannerSerial = " SC-1 ";
  d.environment = { browser: "Google Chrome", browser_version: "143.0.1.2", os_name: "Windows 11", os_build: "26300", driver_name: "D", speed: " " };
  d.items.PT2 = { ...startItem(ITEMS[1], "FAIL", CTX, "Tester", NOW), evidence: "a.jpg\n\n b.jpg ",
    measurements: { skipped: 0, tear_in_gap: false, doubled: null, labels_good: undefined } };
  assert.deepEqual(runProblems(d, d.f2), []);
  assert.equal(runProblems(d, "0".repeat(64)).length, 1);                        // a draft of another layout
  const body = runBody(d, 9, "SN-1");
  assert.deepEqual(body.test_request_ids, [4, 5]);
  assert.deepEqual([body.scanner_serial, "speed" in body.environment, body.checklist.length], ["SC-1", false, 1]);
  assert.deepEqual(body.checklist[0].measurements, { skipped: 0, tear_in_gap: false });
  assert.deepEqual(body.checklist[0].evidence_refs, ["a.jpg", "b.jpg"]);
});

test("a refusal is shown with the labels of the form", () => {
  const of = (key: string) => ITEMS.find((i) => i.key === key)!;
  assert.equal(explain(of("PT2"), "skipped must be at most 0."), "Skipped tags: must be at most 0.");
  assert.equal(explain(of("PT3"), "readings[2].dx_top is not recorded."), "Labels, row 2, X at top: is not recorded.");
  assert.equal(explain(of("PT5"), "ring.keepout_clear must be true."), "Ring, Nothing printed in the no-print band: must be true.");
  for (const other of ["Who tested it and when are required.", "no printed width for sans bold 9 pt."]) assert.equal(explain(of("PT13"), other), other);
});

const run = (over: Partial<RunOut> = {}): RunOut => ({ id: 3, kind: "full", outcome: "passed_limited", config_version: 9, f2: "x", printer_serial: "SN-1", scanner_serial: "SC-1",
  checklist: [], open_items: [], test_request_ids: [4], recorded_by_user_id: 1, recorded_at: "2026-12-20T00:00:00Z", matches_current: true, ...over });
function setup() {
  const cfg = defaultConfig();
  for (const k of LAYOUT_KEYS) cfg.physical.layout[k] = { value_mm: 1, unit: "mm", kind: "layout_input", rationale: "r".repeat(10), approval: "owner_approved", selected_by_user_id: 1, selected_at: null };
  Object.assign(cfg.physical.printer, { printer_serial: "SN-1", printer_model: "TVS LP 46 NEO", printer_firmware: "F1", media_detection: "gap", print_method: "thermal_transfer", min_legible_pt: 5, min_qr_module_dots: 2 });
  const risk = (id: number, ref: "O-8" | "O-9", scope: Record<string, unknown>) => ({ id, decision_ref: ref, scope, rationale: "", status: "recorded" as const, approved_at: "", approver: { full_name: "O" } });
  const h = { confirmations: [], revocations: [], test_runs: [run()], acceptances: [], verifications: [], owner_risk_acceptances: [
    risk(1, "O-8", { printer_model: "TVS LP 46 NEO", printer_serial: "SN-1", printer_firmware: "F1" }), risk(2, "O-9", { f2: "x", test_run_id: 3 })] } as unknown as PhysicalHistory;
  return { cfg, h, r: { confirmation: { id: 1 } } as unknown as ReadinessOut };
}

test("what an acceptance still needs", () => {
  const { cfg, h, r } = setup();
  assert.deepEqual(acceptanceNeeds(r, h, cfg, false), []);
  const bare = { ...h, test_runs: [], owner_risk_acceptances: [] };
  assert.equal(acceptanceNeeds({ ...r, confirmation: null }, bare, defaultConfig(), false).length, 5);
  assert.deepEqual(acceptanceNeeds(r, { ...h, owner_risk_acceptances: h.owner_risk_acceptances.slice(1) }, cfg, true), []);     // TVS-E answered
  assert.equal(passedRun({ ...h, test_runs: [run({ outcome: "incomplete" }), run({ matches_current: false }), run({ kind: "spot_check" }), run({ spent: true })] }), null);
});

test("an owner record counts only for its printer, its run and (O-9) one acceptance", () => {
  const { cfg, h } = setup();
  assert.equal(usableRisk(h, "O-9", run(), cfg)?.id, 2);
  assert.equal(usableRisk(h, "O-9", run({ id: 4 }), cfg), null);
  assert.equal(usableRisk({ ...h, acceptances: [{ risk_acceptance_ids: [1, 2] }] } as unknown as PhysicalHistory, "O-9", run(), cfg), null);
  assert.equal(usableRisk({ ...h, acceptances: [{ risk_acceptance_ids: [1, 2] }] } as unknown as PhysicalHistory, "O-8", run(), cfg)?.id, 1);
  cfg.physical.printer.printer_serial = "SN-2";
  assert.equal(usableRisk(h, "O-8", run(), cfg), null);
});

test("pilot: a good result needs all 20; one failed label can be recorded at once", () => {
  const labels: PilotLabel[] = Array.from({ length: 20 }, (_, i) => ({ request_id: 1, product_id: i + 1, tag_number: `T${i}`, values: {}, measure_widths: ["mrp"], rupee: i === 0 }));
  const good = () => ({ ...emptyPilot("Inspector", NOW), result: "pass" as const, scanned_text: "T", rupee_rendered: true, widths: { mrp: 8.1 } });
  const drafts = Object.fromEntries(labels.map((l) => [pilotKey(l), good()]));
  assert.equal(pilotBlocked(labels, drafts, 20), null);
  assert.match(pilotBlocked(labels.slice(0, 19), drafts, 20)!, /19 of the 20/);
  assert.match(pilotBlocked(labels, drafts, 20, [7])!, /not reported yet .* request #7/);
  assert.match(pilotBlocked(labels, { [pilotKey(labels[0])]: good() }, 20)!, /19 labels are not inspected/);
  assert.equal(pilotBlocked(labels, { [pilotKey(labels[0])]: { ...good(), result: "fail" } }, 20), null);
  const sent = pilotResults(labels, drafts);
  assert.equal(sent.length, 20);
  assert.deepEqual(sent[0].measurements, { scanned_text: "T", rupee_rendered: true, widths: [{ field: "mrp", measured_mm: 8.1 }] });
  assert.ok(!("rupee_rendered" in sent[1].measurements));
});

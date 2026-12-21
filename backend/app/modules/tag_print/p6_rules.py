"""P6 rules: the test-run checklist, the owner decisions and the pilot labels (P0 V2 design sections
11.7, 20.2, 20.3, 20.5, 20.6 and 21). Pure: no SQL.

Nobody enters an outcome. A person records what each test measured; these rules decide whether the
recorded numbers support the recorded result, and ``outcome`` derives the run's outcome:

* ``FULL_PASS`` is refused unless every minimum criterion of the item is proven by its measurements, so
  a stored FULL_PASS is never an unsupported claim. A criterion that was not met is a ``FAIL``.
* PT6 and PT13 cannot be ``FULL_PASS``: their full scope needs the calibration fixtures (P4-X1), which
  are not authorised (O-6) and do not exist. Whoever adds the fixtures must add their criteria here.
* A ``PARTIAL`` PT6 / PT13 below the minimum reduced scope (20.5) is stored, with the reasons in the
  item's ``derived.below_minimum``, and leaves the run ``incomplete``.

The numeric thresholds are the design's PROVISIONAL working values.
"""
import json
import math

from app.modules.tag_print import labels, renderer
from app.modules.tag_print.physical_models import RUN_FULL

PRINTER_ITEMS = tuple(f"PT{i}" for i in range(1, 14))
SCANNER_ITEMS = tuple(f"S{i}" for i in range(1, 10))            # S3 is S3a; S3b follows acceptance
FULL_ITEMS = PRINTER_ITEMS + SCANNER_ITEMS
SPOT_ITEMS = ("PT3", "PT13", "S3")                              # section 20.4

FULL_PASS, PARTIAL, NOT_RUN, BLOCKED_ITEM = "FULL_PASS", "PARTIAL", "NOT_RUN", "BLOCKED"
FAIL, NOT_APPLICABLE = "FAIL", "NOT_APPLICABLE"
PERFORMED = (FULL_PASS, PARTIAL, FAIL)
LIMITABLE = ("PT6", "PT13")
FIXTURES = "P4-X1"

ALIGNMENT_MAX_MM = ALIGNMENT_RANGE_MM = 0.5                     # provisional (21.3)
SKEW_WARNING_MM = 0.3
INSTRUMENT_ACCURACY_MAX_MM = 0.1
WIDTH_TOLERANCE_MM, WIDTH_TOLERANCE_RATIO = 0.25, 0.03          # provisional (PT13)
BATCH_LABELS = (1, 5, 10, 15, 20)
ATTACHMENTS = ("ring", "chain", "bangle")
LINE_NATURES = ("fold", "crease", "glue_line", "manufacturing_mark", "print_boundary")
MEASUREMENTS_MAX_CHARS = 8000
EVIDENCE_ITEMS = (*(f"W{i}" for i in range(1, 10)), "self_test", "sensor_waveform", "media_ribbon")   # 20.1, 24

FULL, LIMITED = "full", "limited"                               # the scope of an acceptance
PILOT_LABELS = 20                                               # 20.5.1
U10_ITEMS = ("PT2", "PT3", "PT4", "PT10")                       # operational compatibility (U10-B)
LIMITATION_REASON = "P4-X1 not authorised (O-6)"

# The owner decisions that can be recorded in the application (20.6): O-8 and O-9, approved for use by the owner on
# 2026-12-20. Listing one here accepts no risk: each use still needs the owner's own record, with a rationale and
# the exact acknowledgement. No runtime action can add to this list.
OWNER_RISK_ACCEPTANCES: dict[str, dict[str, str]] = {
    "O-8": {
        "title": "Use this tag stock although the printer manual's dimension b is not clarified",
        "discrepancy": "The LP 46 NEO manual (Appx 1.2) says b ≤ 1 mm; the tag stock's liner margins are about "
                       "2.9 mm and 2.2 mm (D8). TVS-E has not clarified what b means (U10-A unresolved).",
        "acknowledgement": "I accept the risk of using this tag stock on this printer although TVS-E has not "
                           "clarified manual dimension b. This is not a manufacturer compliance claim."},
    "O-9": {
        "title": "Accept P6 with PT6 and PT13 only partially tested",
        "discrepancy": "Not certified: that real business text (long amounts, long descriptions, maximum-length "
                       "strings) prints inside its boxes as the server predicts, and the width of any text not "
                       "printed in PT13.",
        "acknowledgement": "I accept P6 with PT6 and PT13 performed only partially, because P4-X1 is not authorised. "
                           "Long business text is not verified in print."},
}
ACKNOWLEDGEMENTS = {
    FULL: "I accept physical printing for this printer, tag stock and layout on the recorded test run and evidence.",
    LIMITED: "I accept physical printing for this printer, tag stock and layout on the recorded test run and "
             "evidence, as a limited acceptance: PT6 and PT13 are partial, long text is not verified in print, and "
             "only 20 real labels may be printed until their inspection is recorded.",
    "layout": "I approve these layout choices as verified by the recorded P6 run.",
}
_EPS = 1e-9


def expected_items(kind: str) -> tuple[str, ...]:
    return FULL_ITEMS if kind == RUN_FULL else SPOT_ITEMS


class Context:
    """What the server knows about the run: never taken from the client."""

    def __init__(self, kind: str, cfg, request_ids: list[int]):
        self.kind, self.cfg, self.request_ids = kind, cfg, set(request_ids)
        self.printer = cfg.physical.printer
        self.test_values = {k: v for k, v in labels.build_test_label(cfg)["values"].items() if k != "qr_code"}
        self.faces = {(b.font, b.bold, b.italic, b.size_pt) for _, b in self.text_fields()}

    def text_fields(self):
        return [(k, b) for k, b in self.cfg.template.fields if k != "qr_code" and b.enabled]


class _Reader:
    """Reads one level of an item's measurements. ``missing``: not recorded; ``failed``: recorded, but
    malformed or not meeting the criterion."""

    def __init__(self, data, where: str = "", sink: "_Reader | None" = None):
        self.data = data if isinstance(data, dict) else {}
        self.where = where
        self.missing = sink.missing if sink else []
        self.failed = sink.failed if sink else []
        self.seen: set[str] = set()
        if not isinstance(data, dict):
            self.failed.append(f"{where or 'measurements'} must be an object")

    def _get(self, key: str):
        self.seen.add(key)
        if self.data.get(key) is None:
            self.missing.append(f"{self.where}{key} is not recorded")
            return None
        return self.data[key]

    def fail(self, key: str, message: str) -> None:
        self.failed.append(f"{self.where}{key} {message}")

    def true(self, *keys: str) -> None:
        for key in keys:
            v = self._get(key)
            if v is not None and v is not True:
                self.fail(key, "must be true")

    def flag(self, key: str) -> bool | None:
        v = self._get(key)
        if v is not None and not isinstance(v, bool):
            self.fail(key, "must be true or false")
            return None
        return v

    def text(self, key: str, *, equals: str | None = None, one_of: tuple[str, ...] = ()) -> str | None:
        v = self._get(key)
        if v is None:
            return None
        if not isinstance(v, str) or not v.strip() or not v.isprintable() or len(v) > 200:
            self.fail(key, "must be a text of 1 to 200 printable characters")
        elif equals is not None and v != equals:
            self.fail(key, f"must be '{equals}'")
        elif one_of and v not in one_of:
            self.fail(key, "must be one of " + ", ".join(one_of))
        else:
            return v
        return None

    def number(self, key: str, *, low: float | None = None, high: float | None = None) -> float | None:
        v = self._get(key)
        if v is None:
            return None
        if isinstance(v, bool) or not isinstance(v, (int, float)) or abs(v) > 1e9 or not math.isfinite(v):
            self.fail(key, "must be a number")
        elif low is not None and v < low - _EPS:
            self.fail(key, f"must be at least {low:g}")
        elif high is not None and v > high + _EPS:
            self.fail(key, f"must be at most {high:g}")
        else:
            return v
        return None

    def count(self, key: str, *, low: int = 0, high: int | None = None) -> int | None:
        v = self.number(key, low=low, high=high)
        if v is not None and not isinstance(v, int):
            self.fail(key, "must be a whole number")
            return None
        return v

    def zero(self, *keys: str) -> None:
        for key in keys:
            self.count(key, high=0)

    def all_of(self, total_key: str, good_key: str, *, low: int) -> None:
        total = self.count(total_key, low=low)
        good = self.count(good_key)
        if total is not None and good is not None and good != total:
            self.fail(good_key, f"must be {total} of {total}")

    def rows(self, key: str) -> list["_Reader"]:
        v = self._get(key)
        if v is None:
            return []
        if not isinstance(v, list) or not v:
            self.fail(key, "must be a list with at least one entry")
            return []
        return [_Reader(r, f"{self.where}{key}[{i + 1}].", self) for i, r in enumerate(v)]

    def group(self, key: str) -> "_Reader":
        v = self._get(key)
        return _Reader({} if v is None else v, f"{self.where}{key}.", self)

    def linked(self, ctx: Context, key: str = "request_id") -> int | None:
        v = self.count(key, low=1)
        if v is not None and v not in ctx.request_ids:
            self.fail(key, f"{v} is not one of this run's TEST ONLY requests")
            return None
        return v

    def done(self) -> None:
        """Every key must be known: a misspelt criterion is never silently ignored."""
        for key in self.data:
            if key not in self.seen:
                self.fail(str(key)[:60], "is not a measurement of this test")


# ---------------------------------------------------------------------------------------------
# The items (what each needs, 20.3 and 21)
# ---------------------------------------------------------------------------------------------
def _alignment(m: _Reader, rows: list[_Reader], *, ranged: bool) -> dict:
    """21.3: deviations (measured - nominal) per label; decided on the worst reading, not the mean."""
    m.text("reference")                                         # what the deviations were measured against
    m.text("instrument")
    m.number("instrument_accuracy_mm", low=0, high=INSTRUMENT_ACCURACY_MAX_MM)
    dx, dy, skew = [], [], []
    for r in rows:
        got = {k: r.number(k) for k in ("dx_top", "dx_bottom", "dy_left", "dy_right")}
        r.done()
        if None in got.values():
            continue
        dx += [got["dx_top"], got["dx_bottom"]]
        dy += [got["dy_left"], got["dy_right"]]
        skew.append(abs(got["dx_top"] - got["dx_bottom"]))
    out = {}
    for axis, d in (("x", dx), ("y", dy)):
        if not d:
            continue
        worst, spread = max(abs(v) for v in d), max(d) - min(d)
        out[f"mean_{axis}_mm"], out[f"max_abs_{axis}_mm"] = round(sum(d) / len(d), 3), round(worst, 3)
        if worst > ALIGNMENT_MAX_MM + _EPS:
            m.fail("readings", f"deviate by up to {worst:.2f} mm in {axis.upper()} (limit {ALIGNMENT_MAX_MM:g} mm)")
        if ranged:
            out[f"range_{axis}_mm"] = round(spread, 3)
            if spread > ALIGNMENT_RANGE_MM + _EPS:
                m.fail("readings", f"drift by {spread:.2f} mm in {axis.upper()} (limit {ALIGNMENT_RANGE_MM:g} mm)")
    if skew:
        out["max_skew_mm"] = round(max(skew), 3)
        out["skew_warning"] = max(skew) > SKEW_WARNING_MM + _EPS
    return out


def _pt1(m, ctx):
    m.text("real_print_refusal_code", equals="tag_print_physical_unaccepted")
    m.true("test_only_accepted")


def _pt2(m, ctx):
    m.linked(ctx)
    m.all_of("labels_printed", "labels_good", low=20)
    m.zero("skipped", "doubled", "misregistered", "error_led_events")
    m.true("tear_in_gap")


def _pt3(m, ctx):
    need = 5 if ctx.kind == RUN_FULL else 3
    rows = m.rows("readings")
    ids = [r.linked(ctx) for r in rows]
    if rows and (len(rows) < need or len(set(ids)) != len(ids)):
        m.fail("readings", f"must cover at least {need} labels, each from its own TEST ONLY request")
    return _alignment(m, rows, ranged=False)


def _pt4(m, ctx):
    m.linked(ctx)
    rows = m.rows("readings")
    if rows and sorted(r.count("label", low=1) or 0 for r in rows) != list(BATCH_LABELS):
        m.fail("readings", "must be of labels 1, 5, 10, 15 and 20")
    return _alignment(m, rows, ranged=True)


def _q1(m: _Reader) -> None:
    """The open questions about the tag itself (11.7). Each needs an answer before P6 can pass."""
    q = m.group("q1")
    q.text("line_nature", one_of=LINE_NATURES)
    q.flag("two_printable_faces")
    q.flag("tail_wraps_item")
    for key in ("adhesive_elsewhere", "second_part"):
        if q.flag(key):
            q.fail(key, "changes the tag geometry: record the geometry first, then confirm P0 and test again")
    q.done()


def _pt5(m, ctx):
    _q1(m)
    for item in ATTACHMENTS:
        g = m.group(item)
        g.true("keepout_clear", "both_blocks_readable")
        g.done()


def _pt5_not_applicable(m, ctx):
    _q1(m)


def _pt6(m, ctx):
    m.true("test_only_text_inside", "marking_inside", "qr_inside", "clear_of_margins_and_keepout",
           "boundary_report_attached")


def _pt7(m, ctx):
    floor = m.number("min_legible_pt", low=1)
    m.number("distance_cm", low=30)
    m.count("readers", low=2)
    fonts: dict[str, float] = {}
    for r in m.rows("fonts"):
        fam, sizes = r.text("family"), [r.number(k, low=1) for k in ("regular_pt", "bold_pt")]
        r.done()
        if fam and None not in sizes:
            fonts[fam] = max(sizes)
    untested = {f[0] for f in ctx.faces} - set(fonts)
    if fonts and untested:
        m.fail("fonts", "must cover every font used: " + ", ".join(sorted(untested)))
    if floor is not None and fonts and abs(floor - max(fonts.values())) > _EPS:
        m.fail("min_legible_pt", f"must be the largest size found for the fonts ({max(fonts.values()):g} pt)")
    _recorded(m, "min_legible_pt", floor, ctx.printer.min_legible_pt)


def _pt8(m, ctx):
    dots = m.count("min_qr_module_dots", low=1)
    m.all_of("scans", "first_attempt_reads", low=20)
    _recorded(m, "min_qr_module_dots", dots, ctx.printer.min_qr_module_dots)


def _recorded(m: _Reader, key: str, measured, saved) -> None:
    """PT7 / PT8 results belong in the printer settings, which the layout check then enforces."""
    if measured is not None and (saved is None or abs(saved - measured) > _EPS):
        m.fail(key, f"must first be saved in the printer settings (saved: {'nothing' if saved is None else f'{saved:g}'}), "
                    "then TEST ONLY labels printed with that version")


def _pt9(m, ctx):
    ids = m._get("request_ids")
    if ids is not None and not (
            isinstance(ids, list) and all(type(i) is int and i in ctx.request_ids for i in ids)
            and len(ids) >= 4 and len(set(ids)) == len(ids)):
        m.fail("request_ids", "must list this run's 3 consecutive requests and its 20-copy request")
    m.count("dialogs_per_request", low=1, high=1)
    m.true("labels_match_history")


def _pt10(m, ctx):
    m.count("labels_inspected", low=20)
    m.true("qr_edges_sharp")
    m.zero("voids_or_streaks")
    m.text("darkness")
    m.text("speed")


def _pt11(m, ctx):
    m.text("condition", one_of=("paper_end", "head_open"))
    m.true("error_led")
    m.zero("unrequested_reprints")


def _pt12(m, ctx):
    m.text("replay_refusal_code", equals="print_request_layout_stale")
    m.zero("rows_written")


def predicted_width(box, value: str) -> tuple[str, float | None]:
    text = renderer.run_text(box.caption, value)
    return text, renderer.width_mm(text, box.font, box.bold, box.italic, box.size_pt)


def _compare_width(r: _Reader, key: str, box, value: str, measured: float | None) -> dict | None:
    """The printed width against the server's own prediction: the client never supplies the prediction."""
    text, predicted = predicted_width(box, value)
    if predicted is None:
        r.fail("field", f"'{key}' cannot be predicted: its label font is not loaded")
    if predicted is None or measured is None:
        return None
    tolerance = max(WIDTH_TOLERANCE_MM, WIDTH_TOLERANCE_RATIO * predicted)
    if abs(measured - predicted) > tolerance + _EPS:
        r.fail("measured_mm", f"differs from the predicted {predicted:.2f} mm by more than {tolerance:.2f} mm")
    return {"field": key, "text": text, "predicted_mm": round(predicted, 3), "measured_mm": measured,
            "tolerance_mm": round(tolerance, 3)}


def _pt13(m, ctx):
    boxes, covered, checks = dict(ctx.text_fields()), set(), []
    for r in m.rows("widths"):
        key, measured = r.text("field"), r.number("measured_mm", low=0.1)
        r.true("inside_box")
        r.done()
        if key is None:
            continue
        if key not in ctx.test_values:
            r.fail("field", f"'{key}' prints nothing on this run's TEST ONLY label")
            continue
        b = boxes[key]
        compared = _compare_width(r, key, b, ctx.test_values[key], measured)
        if compared is not None:
            checks.append(compared)
            covered.add((b.font, b.bold, b.italic, b.size_pt))
    for font, bold, italic, size in sorted(ctx.faces - covered):
        m.missing.append(f"no printed width for {font} {'bold' if bold else 'regular'}{' italic' if italic else ''} "
                         f"{size:g} pt")
    m.zero("tripwire_mismatches")
    return {"widths": checks}


def _s1(m, ctx):
    m.all_of("scans", "exact", low=10)


def _s3(m, ctx):
    m.all_of("labels_scanned", "exact", low=20 if ctx.kind == RUN_FULL else 10)
    m.text("payload", equals=labels.TEST_LABEL_ID)


def _s4(m, ctx):
    for target in ("find_asset", "add_sale"):
        g = m.group(target)
        g.all_of("scans", "exact", low=10)
        g.done()


def _s5(m, ctx):
    m.all_of("scans", "identical", low=50)
    m.zero("wrong_characters")


def _s6(m, ctx):
    m.true("case_kept_caps_on", "case_kept_caps_off")
    m.zero("stray_spaces")


def _s7(m, ctx):
    m.all_of("scans", "exactly_one_enter", low=10)
    m.zero("other_keys")


def _s8(m, ctx):
    m.number("working_distance_mm", low=1)
    near, far = m.number("range_min_mm", low=0), m.number("range_max_mm", low=0)
    if near is not None and far is not None and near > far:
        m.fail("range_max_mm", "is below range_min_mm")
    m.all_of("flat_scans", "flat_reads", low=20)
    tilted, reads = m.count("tilted_scans", low=10), m.count("tilted_reads")
    if tilted and reads is not None and not 0.9 * tilted - _EPS <= reads <= tilted:
        m.fail("tilted_reads", "must be at least 9 of 10")
    for item in ATTACHMENTS:
        m.count(f"{item}_attempts", low=1, high=3)


def _s9(m, ctx):
    m.count("scans", low=100)
    m.zero("lost")
    m.true("reconnects_after_idle", "pairing_survives_recharge")


CHECKS = {"PT1": _pt1, "PT2": _pt2, "PT3": _pt3, "PT4": _pt4, "PT5": _pt5, "PT6": _pt6, "PT7": _pt7, "PT8": _pt8,
          "PT9": _pt9, "PT10": _pt10, "PT11": _pt11, "PT12": _pt12, "PT13": _pt13, "S1": _s1, "S2": _s1, "S3": _s3,
          "S4": _s4, "S5": _s5, "S6": _s6, "S7": _s7, "S8": _s8, "S9": _s9}


def _measure(check, item: dict, ctx: Context) -> tuple[_Reader, dict]:
    m = _Reader(item["measurements"])
    derived = check(m, ctx) or {}
    m.done()
    return m, derived


def _unstorable(measurements: dict) -> list[str]:
    try:
        too_long = len(json.dumps(measurements, allow_nan=False)) > MEASUREMENTS_MAX_CHARS
    except ValueError:
        return ["The measurements contain a number that is not finite."]
    return ["The measurements are too long."] if too_long else []


def _check_item(item: dict, ctx: Context) -> tuple[list[str], dict]:
    """(why the item is refused, what the server derived from it)."""
    key, result = item["item"], item["result"]
    problems = _unstorable(item["measurements"])
    if result in PERFORMED and (not item["tested_by"] or not item["tested_at"]):
        problems.append("Who tested it and when are required.")
    for need, results in (("scope_performed", (PARTIAL,)), ("scope_missing", (PARTIAL, BLOCKED_ITEM)),
                          ("blocked_by", (BLOCKED_ITEM,)), ("na_reason", (NOT_APPLICABLE,))):
        if result in results and not item[need]:
            problems.append(f"{need} is required for {result}.")
    if result == NOT_APPLICABLE and key != "PT5":
        problems.append("Only PT5 can be NOT_APPLICABLE.")
    if problems:
        return problems, {}
    if result == FULL_PASS and key in LIMITABLE:
        return [f"{key} cannot be FULL_PASS: its full scope needs the calibration labels ({FIXTURES}), which are not "
                "authorised (O-6). Record it as PARTIAL."], {}
    if result == FULL_PASS or (result == NOT_APPLICABLE and key == "PT5"):
        check = _pt5_not_applicable if result == NOT_APPLICABLE else CHECKS[key]
        m, derived = _measure(check, item, ctx)
        return [p + "." for p in m.missing + m.failed], derived
    if result == PARTIAL and key in LIMITABLE:
        m, derived = _measure(CHECKS[key], item, ctx)
        below = list(m.missing)
        if FIXTURES not in f"{item['scope_missing']} {item['blocked_by'] or ''}":
            below.append(f"the missing scope does not name {FIXTURES}")
        if key == "PT6" and not item["evidence_refs"]:
            below.append("the content-fit boundary report is not attached as evidence")
        return [p + "." for p in m.failed], {**derived, "below_minimum": below}
    return [], {}


def check(items: list[dict], ctx: Context) -> tuple[list[dict], dict[str, list[str]]]:
    """The complete checklist in order (an item that was not sent is ``NOT_RUN``), and the refusals
    by item (non-empty: nothing may be recorded)."""
    expected = expected_items(ctx.kind)
    by_key, problems = {}, {}
    for item in items:
        if item["item"] not in expected:
            problems[item["item"]] = ["This test is not part of this kind of run."]
        elif item["item"] in by_key:
            problems[item["item"]] = ["This test is listed more than once."]
        by_key[item["item"]] = item
    out = []
    for key in expected:
        item = by_key.get(key)
        if item is None:
            out.append({"item": key, "result": NOT_RUN, "derived": {}})
            continue
        refused, derived = _check_item(item, ctx)
        if refused:
            problems.setdefault(key, []).extend(refused)
        out.append({**item, "derived": derived})
    return out, problems


def _meets_reduced_scope(i: dict) -> bool:
    return i["item"] in LIMITABLE and i["result"] == PARTIAL and i["derived"].get("below_minimum") == []


def _passed(i: dict) -> bool:
    return i["result"] == FULL_PASS or (i["item"] == "PT5" and i["result"] == NOT_APPLICABLE)


def outcome(checklist: list[dict], *, limited_allowed: bool = True) -> str:
    """20.2. ``limited_allowed``: always for a full run (acceptance then needs O-9); for a spot check only
    while the active acceptance is itself limited (20.4)."""
    if any(i["result"] == FAIL for i in checklist):
        return "failed"
    if all(_passed(i) for i in checklist):
        return "passed_full"
    if limited_allowed and all(_passed(i) or _meets_reduced_scope(i) for i in checklist):
        return "passed_limited"
    return "incomplete"


def open_items(checklist: list[dict]) -> list[dict]:
    """Every item that is not a full pass, with the reason: a run is never summarised as "all passed"
    while this is non-empty."""
    return [{"item": i["item"], "result": i["result"], "scope_missing": i.get("scope_missing"),
             "blocked_by": i.get("blocked_by"), "below_minimum": i["derived"].get("below_minimum", [])}
            for i in checklist if not _passed(i)]


# ---------------------------------------------------------------------------------------------
# The pilot labels of a limited acceptance (20.5.1)
# ---------------------------------------------------------------------------------------------
def widest_fields(values: dict, cfg) -> list[str]:
    """The two longest printed texts of a label: their printed widths must be measured."""
    boxes = {k: getattr(cfg.template.fields, k) for k in values if k != "qr_code"}
    return sorted(boxes, key=lambda k: -(predicted_width(boxes[k], values[k])[1] or 0))[:2]


def check_pilot_label(row: dict, tag_number: str, values: dict, cfg) -> tuple[list[str], dict]:
    """One inspected real label. A ``pass`` is refused unless its measurements prove it; the server never turns it
    into a ``fail`` by itself, because a failed label ends the acceptance: the inspector must say so."""
    problems = _unstorable(row["measurements"])
    if problems:
        return problems, {}
    if row["result"] == "fail":
        return ([] if row["note"] else ["Say what is wrong with the label (note)."]), {}
    m = _Reader(row["measurements"])
    m.text("scanned_text", equals=tag_number)
    m.true("first_attempt", "inside_boxes", "legible")
    if "₹" in values.get("mrp", ""):
        m.true("rupee_rendered")
    boxes = {k: getattr(cfg.template.fields, k) for k in values if k != "qr_code"}
    checks = []
    for r in m.rows("widths"):
        key, measured = r.text("field"), r.number("measured_mm", low=0.1)
        r.done()
        if key is not None and key not in boxes:
            r.fail("field", f"'{key}' is not printed on this label")
        elif key is not None and (compared := _compare_width(r, key, boxes[key], values[key], measured)) is not None:
            checks.append(compared)
    m.missing += [f"the printed width of '{key}' (one of its two longest texts) is not recorded"
                  for key in widest_fields(values, cfg) if key not in {c["field"] for c in checks}]
    m.done()
    return [p + "." for p in m.missing + m.failed], {"widths": checks}

"""P6 test runs (P0 V2 design sections 11.6 step 5, 14.3, 20.2, 20.3, 20.5, 21).

The recorded numbers here are INVENTED test data: nothing in this file is evidence of a physical test.
Runs are made from real TEST ONLY requests in the throw-away test database.
"""
import copy
import datetime as dt

import pytest
from sqlalchemy import func, select, text

from app.audit.models import AuditLog
from app.core.database import AsyncSessionLocal
from app.modules.tag_print import catalog, labels, p6_rules, renderer
from app.modules.tag_print.physical_models import TagPrintPhysicalAcceptance, TagPrintPhysicalTestRun
from tests._tag_physical import OWNER, confirm_p0, readiness, synthetic_metrics
from tests.test_purchase_transaction_type import _h
from tests.test_tag_print_config import _get, _save
from tests.test_tag_print_physical_gate import _generation, _prepare
from tests.test_tag_print_requests import URL, _ok, _post, _post_test, _weight
from tests.test_tagging_hardening import _employee
from tests import _clock

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("p6_required")]
RUNS = f"{URL}/physical/test-runs"
ENVIRONMENT = {"browser": "Google Chrome", "browser_version": "131.0.6778.86", "os_name": "Windows 11",
               "os_build": "26300", "driver_name": "Test driver"}
WHEN = "2026-12-01T10:00:00+05:30"


@pytest.fixture(autouse=True)
def _synthetic_font_metrics():
    with synthetic_metrics():
        yield


class Bench:
    """A confirmed test layout (PT7 / PT8 results saved) with five TEST ONLY requests."""

    def __init__(self, client, h, version, f2, cfg, ids):
        self.client, self.h, self.version, self.f2, self.cfg, self.ids = client, h, version, f2, cfg, ids

    def width(self, key: str) -> float:
        b = getattr(self.cfg.template.fields, key)
        value = labels.build_test_label(self.cfg)["values"][key]
        return renderer.width_mm(renderer.run_text(b.caption, value), b.font, b.bold, b.italic, b.size_pt)

    def fields(self) -> list[str]:
        return [k for k in labels.build_test_label(self.cfg)["values"] if k != "qr_code"]

    def items(self) -> dict[str, dict]:
        """Every test at its best possible result: PT6 and PT13 PARTIAL, everything else FULL_PASS."""
        reading = {"dx_top": 0.1, "dx_bottom": -0.2, "dy_left": 0.3, "dy_right": 0.0}
        how = {"reference": "calibration reference", "instrument": "digital_calliper", "instrument_accuracy_mm": 0.02}
        attached = {"keepout_clear": True, "both_blocks_readable": True}
        fams = sorted({getattr(self.cfg.template.fields, k).font for k in self.fields()})
        measured = {
            "PT1": {"real_print_refusal_code": "tag_print_physical_unaccepted", "test_only_accepted": True},
            "PT2": {"request_id": self.ids[0], "labels_printed": 20, "labels_good": 20, "skipped": 0, "doubled": 0,
                    "misregistered": 0, "error_led_events": 0, "tear_in_gap": True},
            "PT3": {**how, "readings": [{"request_id": i, **reading} for i in self.ids]},
            "PT4": {**how, "request_id": self.ids[0], "readings": [
                {"label": n, "dx_top": 0.1, "dx_bottom": 0.0, "dy_left": 0.2, "dy_right": 0.1} for n in (1, 5, 10, 15, 20)]},
            "PT5": {"q1": {"line_nature": "fold", "two_printable_faces": True, "tail_wraps_item": True,
                           "adhesive_elsewhere": False, "second_part": False},
                    "ring": attached, "chain": attached, "bangle": attached},
            "PT6": {"test_only_text_inside": True, "marking_inside": True, "qr_inside": True,
                    "clear_of_margins_and_keepout": True, "boundary_report_attached": True},
            "PT7": {"min_legible_pt": 5, "distance_cm": 30, "readers": 2,
                    "fonts": [{"family": f, "regular_pt": 5, "bold_pt": 4.5} for f in fams]},
            "PT8": {"min_qr_module_dots": 2, "scans": 20, "first_attempt_reads": 20},
            "PT9": {"request_ids": self.ids[:4], "dialogs_per_request": 1, "labels_match_history": True},
            "PT10": {"labels_inspected": 20, "qr_edges_sharp": True, "voids_or_streaks": 0, "darkness": "10", "speed": "2"},
            "PT11": {"condition": "paper_end", "error_led": True, "unrequested_reprints": 0},
            "PT12": {"replay_refusal_code": "print_request_layout_stale", "rows_written": 0},
            "PT13": {"widths": [{"field": k, "measured_mm": round(self.width(k) + 0.1, 2), "inside_box": True}
                                for k in self.fields()], "tripwire_mismatches": 0},
            "S1": {"scans": 10, "exact": 10}, "S2": {"scans": 10, "exact": 10},
            "S3": {"labels_scanned": 20, "exact": 20, "payload": "TEST ONLY"},
            "S4": {"find_asset": {"scans": 10, "exact": 10}, "add_sale": {"scans": 10, "exact": 10}},
            "S5": {"scans": 50, "identical": 50, "wrong_characters": 0},
            "S6": {"case_kept_caps_on": True, "case_kept_caps_off": True, "stray_spaces": 0},
            "S7": {"scans": 10, "exactly_one_enter": 10, "other_keys": 0},
            "S8": {"working_distance_mm": 100, "range_min_mm": 25, "range_max_mm": 150, "flat_scans": 20, "flat_reads": 20,
                   "tilted_scans": 10, "tilted_reads": 9, "ring_attempts": 1, "chain_attempts": 2, "bangle_attempts": 3},
            "S9": {"scans": 100, "lost": 0, "reconnects_after_idle": True, "pairing_survives_recharge": True},
        }
        assert tuple(measured) == p6_rules.FULL_ITEMS
        out = {k: {"item": k, "result": "FULL_PASS", "measurements": m, "tested_by": "Tester", "tested_at": WHEN}
               for k, m in copy.deepcopy(measured).items()}
        for k in p6_rules.LIMITABLE:
            out[k].update(result="PARTIAL", scope_performed="TEST ONLY labels",
                          scope_missing="Long business text: P4-X1 not authorised (O-6)")
        out["PT6"]["evidence_refs"] = ["boundary report v1"]
        return out

    def body(self, items, **over) -> dict:
        return {"kind": "full", "config_version": self.version, "f2": self.f2, "printer_serial": "SN-1",
                "scanner_serial": "SC-1", "environment": ENVIRONMENT, "checklist": list(items.values()),
                "test_request_ids": self.ids, **over}

    async def post(self, items, *, headers=None, **over):
        return await self.client.post(RUNS, headers=headers or self.h, json=self.body(items, **over))


async def _bench(client, admin_token, *, requests=5, setup=None) -> Bench:
    h = _h(admin_token)
    await _prepare(client, h, confirm=False)
    version = await _printer(client, h, min_legible_pt=5, min_qr_module_dots=2)
    if setup is not None:
        version = (await _save(client, {**h, **OWNER}, setup))["version"]
    await confirm_p0(client, h)
    ids = [(await _ok(await _post_test(client, h, version)))["request_id"] for _ in range(requests)]
    cfg = catalog.parse((await _get(client, h))["config"])
    return Bench(client, h, version, (await readiness(client, h))["f2"], cfg, ids)


async def _printer(client, h, **values) -> int:
    return (await _save(client, h, lambda cfg: cfg["physical"]["printer"].update(values)))["version"]


async def _runs() -> int:
    async with AsyncSessionLocal() as s:
        return (await s.execute(select(func.count()).select_from(TagPrintPhysicalTestRun))).scalar_one()


async def _refused(bench, items, code="test_run_invalid", status=422, **over) -> dict:
    """The run is refused and nothing at all is written (not even the guard generation)."""
    before = (await _runs(), await _generation())
    r = await bench.post(items, **over)
    assert r.status_code == status and r.json()["code"] == code, r.text
    assert (await _runs(), await _generation()) == before
    return r.json()["details"]


# --- outcomes --------------------------------------------------------------------------------------

async def test_the_best_possible_run_is_limited_and_never_allows_real_printing(client, admin_token):
    b = await _bench(client, admin_token)
    generation = await _generation()
    run = await _ok(await b.post(b.items()))
    assert run["outcome"] == "passed_limited" and run["matches_current"] is True
    assert [i["item"] for i in run["open_items"]] == ["PT6", "PT13"]                # never "all passed"
    assert [i["item"] for i in run["checklist"]] == list(p6_rules.FULL_ITEMS)
    ready = await readiness(client, b.h)
    assert (run["f2"], run["layout_sha256"], run["lineage_id"]) == (ready["f2"], ready["layout_sha256"], ready["lineage_id"])
    assert run["layout_snapshot"]["margin_left_mm"]["rationale"] == "Arbitrary test layout choice"
    assert await _generation() == generation + 1 == run["guard_generation"]
    # The run changes nothing about what may be printed.
    assert ready["state"] == "TEST_ONLY_ALLOWED" and ready["acceptance"] is None
    [piece] = await _weight(client, b.h)
    r = await _post(client, b.h, [piece], b.version)
    assert r.status_code == 409 and r.json()["code"] == "tag_print_physical_unaccepted"
    async with AsyncSessionLocal() as s:
        assert (await s.execute(select(func.count()).select_from(TagPrintPhysicalAcceptance)
                                .where(TagPrintPhysicalAcceptance.f2 == b.f2))).scalar_one() == 0
        audit = (await s.execute(select(AuditLog).where(AuditLog.action == "tag_print_physical.test_run",
                                                        AuditLog.entity_id == run["id"]))).scalar_one()
    assert audit.after["outcome"] == "passed_limited" and audit.after["results"]["PT13"] == "PARTIAL"
    history = (await client.get(f"{URL}/physical/history", headers=b.h)).json()
    assert history["test_runs"][0] == {**run, "spent": False}        # it can still support an acceptance


async def test_server_statistics_are_stored(client, admin_token):
    b = await _bench(client, admin_token)
    items = b.items()
    items["PT3"]["measurements"]["readings"][0].update(dx_top=0.4, dx_bottom=0.0)
    run = await _ok(await b.post(items))
    derived = {i["item"]: i["derived"] for i in run["checklist"]}
    assert derived["PT3"] == {"mean_x_mm": 0.0, "max_abs_x_mm": 0.4, "mean_y_mm": 0.15, "max_abs_y_mm": 0.3,
                              "max_skew_mm": 0.4, "skew_warning": True}
    assert derived["PT4"]["range_x_mm"] == 0.1 and derived["PT4"]["skew_warning"] is False
    widths = {w["field"]: w for w in derived["PT13"]["widths"]}
    assert set(widths) == set(b.fields()) and widths["tag_number"]["predicted_mm"] == round(b.width("tag_number"), 3)


async def test_runs_of_every_outcome_are_stored(client, admin_token):
    b = await _bench(client, admin_token)
    one_fail = b.items()
    one_fail["S5"] = {"item": "S5", "result": "FAIL", "tested_by": "Tester", "tested_at": WHEN, "note": "2 wrong characters",
                      "measurements": {"scans": 50, "identical": 48}}
    assert (await _ok(await b.post(one_fail)))["outcome"] == "failed"
    missing = b.items()
    del missing["S9"]
    run = await _ok(await b.post(missing))
    assert run["outcome"] == "incomplete" and run["checklist"][-1] == {"item": "S9", "result": "NOT_RUN", "derived": {}}
    blocked = b.items()
    blocked["PT11"] = {"item": "PT11", "result": "BLOCKED", "scope_missing": "All of it", "blocked_by": "No spare roll"}
    assert (await _ok(await b.post(blocked)))["outcome"] == "incomplete"
    other_partial = b.items()
    other_partial["PT2"].update(result="PARTIAL", scope_performed="5 labels", scope_missing="15 labels", measurements={})
    assert (await _ok(await b.post(other_partial)))["outcome"] == "incomplete"


async def test_pt6_and_pt13_below_the_reduced_scope_leave_the_run_incomplete(client, admin_token):
    b = await _bench(client, admin_token)

    async def below(item, items) -> str:
        run = await _ok(await b.post(items))
        assert run["outcome"] == "incomplete"
        return " ".join(next(i for i in run["open_items"] if i["item"] == item)["below_minimum"])
    items = b.items()
    items["PT6"]["evidence_refs"] = []
    assert "boundary report" in await below("PT6", items)
    items = b.items()
    items["PT6"]["scope_missing"] = "Long text"
    assert "does not name P4-X1" in await below("PT6", items)
    items = b.items()                                                   # the only 9 pt bold text is not measured
    m = items["PT13"]["measurements"]
    m["widths"] = [w for w in m["widths"] if w["field"] != "tag_number"]
    assert "no printed width for sans bold 9 pt" in await below("PT13", items)


async def test_pt5_can_be_not_applicable_only_with_the_tag_questions_answered(client, admin_token):
    b = await _bench(client, admin_token)
    items = b.items()
    q1 = items["PT5"]["measurements"]["q1"]
    items["PT5"].update(result="NOT_APPLICABLE", na_reason="Never folded or attached", measurements={"q1": q1})
    assert (await _ok(await b.post(items)))["outcome"] == "passed_limited"
    items["PT5"]["measurements"] = {}
    assert "q1 is not recorded" in " ".join((await _refused(b, items))["items"]["PT5"])
    items = b.items()
    items["S1"].update(result="NOT_APPLICABLE", na_reason="Not needed")
    assert set((await _refused(b, items))["items"]) == {"S1"}


# --- a claim the numbers do not support is refused, and nothing is written ---------------------------

@pytest.mark.parametrize("item, change, reason", [
    ("PT1", {"real_print_refusal_code": "other"}, "tag_print_physical_unaccepted"),
    ("PT2", {"labels_good": 19}, "20 of 20"), ("PT2", {"labels_printed": 5, "labels_good": 5}, "at least 20"),
    ("PT2", {"skipped": 1}, "at most 0"), ("PT2", {"request_id": 999999}, "not one of this run's"),
    ("PT3", {"instrument_accuracy_mm": 0.5}, "at most 0.1"), ("PT3", {"readings": []}, "at least one entry"),
    ("PT5", {"ring": {"keepout_clear": True, "both_blocks_readable": False}}, "both_blocks_readable must be true"),
    ("PT7", {"min_legible_pt": 6}, "largest size found"), ("PT7", {"readers": 1}, "at least 2"),
    ("PT8", {"min_qr_module_dots": 3}, "saved in the printer settings"), ("PT8", {"first_attempt_reads": 19}, "20 of 20"),
    ("PT9", {"request_ids": [1, 2]}, "3 consecutive"), ("PT10", {"voids_or_streaks": 1}, "at most 0"),
    ("PT11", {"condition": "other"}, "one of"), ("PT12", {"rows_written": 1}, "at most 0"),
    ("S1", {"exact": 9}, "10 of 10"), ("S3", {"payload": "test only"}, "TEST ONLY"), ("S3", {"exact": None}, "not recorded"),
    ("S4", {"add_sale": {"scans": 9, "exact": 9}}, "at least 10"), ("S5", {"identical": 49}, "50 of 50"),
    ("S6", {"case_kept_caps_on": "yes"}, "must be true"), ("S7", {"scans": True}, "must be a number"),
    ("S8", {"tilted_reads": 8}, "9 of 10"), ("S8", {"ring_attempts": 4}, "at most 3"), ("S9", {"lost": 1}, "at most 0"),
    ("S9", {"lots": 0}, "is not a measurement"),
])
async def test_a_full_pass_needs_every_criterion(item, change, reason):
    """The rules alone, on the same data the API tests send (no database)."""
    ctx, items = _offline()
    items[item]["measurements"].update(change)
    _, refused = p6_rules.check(_as_stored(items), ctx)
    assert set(refused) == {item} and reason in " ".join(refused[item]), refused


def _offline():
    from tests._tag_physical import MEASURED, TILE
    raw = {"schema": 2, "shop": {"shop_code": "SMJ"}, "template": catalog.default_template()}
    MEASURED(raw)
    TILE(raw)
    raw["physical"]["printer"].update(min_legible_pt=5, min_qr_module_dots=2)
    cfg = catalog.validate(raw)
    b = Bench(None, None, 1, "0" * 64, cfg, [1, 2, 3, 4, 5])
    return p6_rules.Context("full", cfg, b.ids), b.items()


def _as_stored(items) -> list[dict]:
    blank = dict.fromkeys(("scope_performed", "scope_missing", "blocked_by", "na_reason", "note"))
    return [{**blank, "evidence_refs": [], **i} for i in items.values()]


async def test_alignment_is_decided_on_the_worst_label_and_the_drift():
    ctx, items = _offline()
    items["PT3"]["measurements"]["readings"][4]["dy_left"] = -0.51
    items["PT4"]["measurements"]["readings"][0]["dx_top"] = 0.4
    items["PT4"]["measurements"]["readings"][4]["dx_top"] = -0.2
    _, refused = p6_rules.check(_as_stored(items), ctx)
    assert "0.51 mm in Y" in refused["PT3"][0] and "drift by 0.60 mm in X" in refused["PT4"][0]
    ctx, items = _offline()
    items["PT3"]["measurements"]["readings"][4].update(dy_left=-0.5)                # exactly on the limit
    assert p6_rules.check(_as_stored(items), ctx)[1] == {}
    items["PT3"]["measurements"]["readings"][4]["request_id"] = 1                   # the same label twice
    assert "own TEST ONLY request" in p6_rules.check(_as_stored(items), ctx)[1]["PT3"][0]


async def test_widths_are_compared_with_the_servers_prediction_only():
    ctx, items = _offline()
    widths = items["PT13"]["measurements"]["widths"]
    widths[0]["measured_mm"] += 5
    assert "differs from the predicted" in p6_rules.check(_as_stored(items), ctx)[1]["PT13"][0]
    widths[0]["measured_mm"] -= 5
    widths[0]["predicted_mm"] = 99
    assert "is not a measurement" in p6_rules.check(_as_stored(items), ctx)[1]["PT13"][0]
    del widths[0]["predicted_mm"]
    widths[0]["field"] = "mrp"                                                      # never on a TEST ONLY label
    assert "prints nothing" in p6_rules.check(_as_stored(items), ctx)[1]["PT13"][0]


async def test_unanswered_or_geometry_changing_tag_questions_block_pt5():
    for key, value in (("line_nature", None), ("two_printable_faces", None), ("adhesive_elsewhere", True),
                       ("second_part", True)):
        ctx, items = _offline()
        items["PT5"]["measurements"]["q1"][key] = value
        assert key in p6_rules.check(_as_stored(items), ctx)[1]["PT5"][0]


async def test_pt6_and_pt13_are_never_a_full_pass(client, admin_token):
    b = await _bench(client, admin_token)
    items = b.items()
    for k in p6_rules.LIMITABLE:
        items[k]["result"] = "FULL_PASS"
    details = await _refused(b, items)
    assert set(details["items"]) == {"PT6", "PT13"} and "P4-X1" in details["items"]["PT6"][0]
    # The outcome rule itself knows a full pass, for the day the calibration labels exist.
    assert p6_rules.outcome([{"item": k, "result": "FULL_PASS", "derived": {}} for k in p6_rules.FULL_ITEMS]) == "passed_full"


async def test_a_performed_test_needs_a_tester_a_past_time_and_finite_numbers(client, admin_token):
    b = await _bench(client, admin_token)
    items = b.items()
    del items["S1"]["tested_by"]
    del items["S2"]["tested_at"]
    assert set((await _refused(b, items))["items"]) == {"S1", "S2"}
    items = b.items()
    items["S1"]["tested_at"] = (_clock.now() + dt.timedelta(days=1)).isoformat()
    assert set((await _refused(b, items))["items"]) == {"S1"}
    items = b.items()
    items["S1"]["tested_at"] = "2026-12-01T10:00:00"                                   # no time zone
    assert (await b.post(items)).status_code == 422
    ctx, items = _offline()
    items["S1"].update(result="FAIL", measurements={"scans": float("nan")})
    assert "not finite" in p6_rules.check(_as_stored(items), ctx)[1]["S1"][0]


# --- the run is bound to its TEST ONLY requests --------------------------------------------------------

async def test_requests_must_be_usable_and_share_one_layout(client, admin_token):
    b = await _bench(client, admin_token)
    items = b.items()
    assert (await _refused(b, items, test_request_ids=b.ids + [999999]))["request_ids"] == [999999]
    await _refused(b, items, test_request_ids=b.ids + b.ids[:1])
    await _refused(b, items, code="config_version_stale", status=409, config_version=b.version + 1)
    await _refused(b, items, code="physical_fingerprint_mismatch", status=409, f2="0" * 64)
    assert (await b.post(items, test_request_ids=[])).status_code == 422
    moved = await _printer(client, b.h, offset_x_mm=0.1)                                # another F2
    other = (await _ok(await _post_test(client, b.h, moved)))["request_id"]
    assert len((await _refused(b, items, test_request_ids=b.ids + [other]))["requests"]) == 6
    # The earlier layout can still be recorded (exploratory), but it is marked as not the current one.
    run = await _ok(await b.post(items))
    assert run["matches_current"] is False and run["f2"] == b.f2 and run["config_version"] == b.version


async def test_a_real_label_request_can_never_support_a_run(client, admin_token):
    from tests._tag_physical import accept_p6_for_tests
    b = await _bench(client, admin_token)
    await accept_p6_for_tests()
    [piece] = await _weight(client, b.h)
    real = (await _ok(await _post(client, b.h, [piece], b.version)))["request_id"]
    assert (await _refused(b, b.items(), test_request_ids=b.ids + [real]))["request_ids"] == [real]


async def test_the_printer_serial_must_match_the_saved_one(client, admin_token):
    b = await _bench(client, admin_token)
    version = await _printer(client, b.h, printer_serial="SN-2")
    b.ids = [(await _ok(await _post_test(client, b.h, version)))["request_id"] for _ in range(5)]
    b.version, b.f2 = version, (await readiness(client, b.h))["f2"]
    assert (await _refused(b, b.items()))["printer_serial"] == "SN-2"
    assert (await _ok(await b.post(b.items(), printer_serial="SN-2")))["printer_serial"] == "SN-2"
    await _printer(client, b.h, printer_serial=None, min_legible_pt=None, min_qr_module_dots=None)


async def test_body_shape_is_strict(client, admin_token):
    b = await _bench(client, admin_token, requests=1)
    items = b.items()
    for over in ({"outcome": "passed_full"}, {"layout_sha256": "0" * 64}, {"environment": {**ENVIRONMENT, "browser": "Firefox"}},
                 {"environment": {**ENVIRONMENT, "browser_version": "131"}}, {"kind": "other"},
                 {"test_request_ids": [True]}, {"checklist": [{"item": "PT99", "result": "FULL_PASS"}]}):
        assert (await b.post(items, **over)).status_code == 422, over
    assert set((await _refused(b, {"a": items["S1"], "b": items["S1"]}))["items"]) == {"S1"}        # listed twice


# --- spot checks -------------------------------------------------------------------------------------

async def test_a_spot_check_covers_its_three_tests_and_needs_a_limited_acceptance(client, admin_token):
    b = await _bench(client, admin_token)
    items = {k: v for k, v in b.items().items() if k in p6_rules.SPOT_ITEMS}
    items["PT3"]["measurements"]["readings"] = items["PT3"]["measurements"]["readings"][:3]
    items["S3"]["measurements"].update(labels_scanned=10, exact=10)
    run = await _ok(await b.post(items, kind="spot_check"))
    assert run["outcome"] == "incomplete" and [i["item"] for i in run["checklist"]] == ["PT3", "PT13", "S3"]
    assert p6_rules.outcome(run["checklist"], limited_allowed=True) == "passed_limited"
    assert set((await _refused(b, {**items, "S1": b.items()["S1"]}, kind="spot_check"))["items"]) == {"S1"}


# --- permissions, storage ------------------------------------------------------------------------------

async def test_only_the_acceptance_permission_records_runs(client, admin_token):
    b = await _bench(client, admin_token)
    for codes in ([], ["tag_print:print"], ["tag_print_physical:confirm"], ["tag_print_settings:manage"],
                  ["tag_print_log:read"]):
        _uid, eh = await _employee(client, b.h, codes)
        assert (await b.post(b.items(), headers=eh)).status_code == 403, codes
    uid, eh = await _employee(client, b.h, ["tag_print_physical:accept"])
    run = await _ok(await b.post(b.items(), headers=eh))
    assert run["recorded_by_user_id"] == uid


async def test_runs_are_append_only_and_a_failure_records_nothing(client, admin_token, monkeypatch):
    b = await _bench(client, admin_token)
    run = await _ok(await b.post(b.items()))
    for stmt in ("UPDATE tag_print_physical_test_runs SET outcome = 'passed_full' WHERE id = :i",
                 "DELETE FROM tag_print_physical_test_runs WHERE id = :i"):
        async with AsyncSessionLocal() as s:
            with pytest.raises(Exception, match="append-only"):
                await s.execute(text(stmt), {"i": run["id"]})
            await s.rollback()
    before = (await _runs(), await _generation())

    async def broken(*a, **kw):
        raise RuntimeError("audit failed")
    from app.modules.tag_print import p6
    monkeypatch.setattr(p6, "record_audit", broken)
    with pytest.raises(RuntimeError):
        await b.post(b.items())
    assert (await _runs(), await _generation()) == before


async def test_the_guard_is_taken_first(client, admin_token):
    from sqlalchemy import event
    from app.core.database import engine
    b = await _bench(client, admin_token)
    seen: list[str] = []

    def before(conn, cursor, statement, parameters, context, executemany):
        seen.append(" ".join(statement.split()))
    event.listen(engine.sync_engine, "before_cursor_execute", before)
    try:
        await _ok(await b.post(b.items()))
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", before)
    first = next(s for s in seen if "tag_print" in s or "audit_logs" in s)
    assert first.startswith("UPDATE tag_print_physical_guard SET state_generation=(tag_print_physical_guard.state_generation +")

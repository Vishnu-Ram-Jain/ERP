"""Owner risk records, the P6 acceptance and the controlled 20-label pilot (P0 V2 design sections 20.5, 20.5.1,
20.6): real labels are refused until every approval and all evidence exist, and then only 20 until the owner has
recorded their inspection.

Everything is recorded through the API, in the throw-away test database, with INVENTED measurements: nothing here
is evidence of a physical test.
"""
import asyncio
import copy
import itertools

import pytest
from sqlalchemy import event, func, select

from app.audit.models import AuditLog
from app.core.config import settings
from app.core.database import AsyncSessionLocal, engine
from app.modules.tag_print import catalog, p6, p6_rules
from app.modules.tag_print.models import TagPrintLog, TagPrintRequest
from app.modules.tag_print.physical_models import (
    TagPrintOwnerRiskAcceptance, TagPrintPhysicalAcceptance, TagPrintPhysicalRevocation,
    TagPrintPostAcceptanceVerification, TagPrintRequestPhysical,
)
from app.modules.tag_print.physical_schema import PRINTER_MODEL
from app.rbac.models import User
from tests._tag_physical import OWNER, name_the_owner, readiness, synthetic_metrics
from tests.test_purchase_transaction_type import _h
from tests.test_tag_print_config import _save
from tests.test_tag_print_p6_runs import WHEN, Bench, _bench
from tests.test_tag_print_physical_gate import _generation
from tests.test_tag_print_requests import URL, _key, _ok, _post, _post_test, _weight, settle
from tests.test_tagging_hardening import _employee

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("p6_required")]
PHYSICAL = f"{URL}/physical"
EVIDENCE = {k: {"reference": f"photo {k}"} for k in p6_rules.EVIDENCE_ITEMS}
RATIONALE = "Invented test rationale of the owner"
_serials = itertools.count(1)


@pytest.fixture(autouse=True)
def _synthetic_font_metrics():
    with synthetic_metrics():
        yield


@pytest.fixture(autouse=True)
def _owner(monkeypatch):
    name_the_owner(monkeypatch)


@pytest.fixture(autouse=True)
async def _restore_printer(client, admin_token):
    """Later tests in this process start from the layout they expect: no printer identity left over."""
    yield
    await _save(client, _h(admin_token), lambda cfg: cfg["physical"]["printer"].update(
        printer_model=None, printer_serial=None, printer_firmware=None, min_legible_pt=None, min_qr_module_dots=None))


def _accepted_setup(cfg):
    """Everything saved. A new printer each time: an O-8 record is about the printer and outlives one test."""
    cfg["physical"]["printer"].update(printer_model=PRINTER_MODEL, printer_serial=f"SN-P6-{next(_serials)}",
                                      printer_firmware="FW-1")
    for choice in cfg["physical"]["layout"].values():
        choice["approval"] = "owner_approved"


class Desk:
    """The whole P6 procedure, one call per recorded step."""

    def __init__(self, bench: Bench):
        self.b, self.client, self.h = bench, bench.client, {**bench.h, **OWNER}

    async def run(self, items=None) -> int:
        serial = self.b.cfg.physical.printer.printer_serial
        return (await _ok(await self.b.post(items or self.b.items(), printer_serial=serial)))["id"]

    def _tokens(self) -> dict:
        return {"config_version": self.b.version, "f2": self.b.f2}

    def risk(self, ref, run_id, *, headers=None, **over):
        return self.client.post(f"{PHYSICAL}/owner-risk-acceptances", headers=headers or self.h, json={
            "decision_ref": ref, **self._tokens(), "test_run_id": run_id, "rationale": RATIONALE,
            "acknowledgement": p6_rules.OWNER_RISK_ACCEPTANCES.get(ref, {}).get("acknowledgement", ""), **over})

    async def risks(self, run_id, *refs) -> list[int]:
        return [(await _ok(await self.risk(ref, run_id)))["id"] for ref in refs]

    def accept(self, run_id, risk_ids, *, headers=None, **over):
        return self.client.post(f"{PHYSICAL}/acceptances", headers=headers or self.h, json={
            **self._tokens(), "test_run_id": run_id, "evidence": EVIDENCE, "risk_acceptance_ids": risk_ids,
            "acknowledgement": p6_rules.ACKNOWLEDGEMENTS["limited"],
            "layout_acknowledgement": p6_rules.ACKNOWLEDGEMENTS["layout"], **over})

    async def accepted(self) -> dict:
        run_id = await self.run()
        return await _ok(await self.accept(run_id, await self.risks(run_id, "O-8", "O-9")))

    def print(self, ids, **kw):
        return _post(self.client, self.h, ids, self.b.version, **kw)

    async def inspection(self, acceptance_id: int) -> list[dict]:
        """A pass for every real label printed so far, measured exactly as the server predicts."""
        async with AsyncSessionLocal() as s:
            logs = (await s.execute(select(TagPrintLog).join(
                TagPrintRequestPhysical, TagPrintRequestPhysical.request_id == TagPrintLog.request_id)
                .where(TagPrintRequestPhysical.acceptance_id == acceptance_id).order_by(TagPrintLog.id))).scalars().all()
        fields, out = self.b.cfg.template.fields, []
        for log in logs:
            widths = [{"field": k, "measured_mm": round(p6_rules.predicted_width(getattr(fields, k), v)[1], 2)}
                      for k, v in log.printed_values["values"].items() if k != "qr_code"]
            out.append({"request_id": log.request_id, "product_id": log.product_id, "result": "pass",
                        "inspector": "Inspector", "inspected_at": WHEN, "measurements": {
                            "scanned_text": log.tag_number, "first_attempt": True, "inside_boxes": True,
                            "legible": True, "rupee_rendered": True, "widths": widths}})
        return out

    def verify(self, acceptance_id, results, *, headers=None, **over):
        return self.client.post(f"{PHYSICAL}/acceptances/{acceptance_id}/verification", headers=headers or self.h,
                                json={"results": results, **over})

    def revoke(self, kind, record_id, *, headers=None):
        return self.client.post(f"{PHYSICAL}/{kind}/{record_id}/revoke", headers=headers or self.h,
                                json={"reason": "Invented test revocation"})


async def _desk(client, admin_token, setup=_accepted_setup) -> Desk:
    return Desk(await _bench(client, admin_token, setup=setup))


async def _records() -> tuple[int, ...]:
    async with AsyncSessionLocal() as s:
        return tuple([(await s.execute(select(func.count()).select_from(m))).scalar_one() for m in (
            TagPrintOwnerRiskAcceptance, TagPrintPhysicalAcceptance, TagPrintPostAcceptanceVerification,
            TagPrintPhysicalRevocation, TagPrintRequest, TagPrintLog)] + [await _generation()])


async def _refused(call, code: str, status: int) -> dict:
    """Refused, and nothing at all was written."""
    before = await _records()
    r = await call
    assert r.status_code == status and r.json()["code"] == code, r.text
    assert await _records() == before
    return r.json()["details"]


def _failing(results: list[dict], i: int = 0) -> list[dict]:
    out = copy.deepcopy(results)
    out[i].update(result="fail", note="Text outside its box", measurements={})
    return out


# --- every approval and all evidence are needed ---------------------------------------------------------

async def test_real_printing_needs_every_step_in_order(client, admin_token):
    d = await _desk(client, admin_token)
    [piece] = await _weight(client, d.h)

    async def still_refused():
        await _refused(d.print([piece]), "tag_print_physical_unaccepted", 409)
    await still_refused()
    run_id = await d.run()
    await still_refused()
    assert (await _refused(d.accept(run_id, []), "owner_risk_acceptance_required", 422))["missing"] == ["O-8", "O-9"]
    [o8] = await d.risks(run_id, "O-8")
    assert (await _refused(d.accept(run_id, [o8]), "owner_risk_acceptance_required", 422))["missing"] == ["O-9"]
    [o9] = await d.risks(run_id, "O-9")
    await still_refused()                                            # the risk records alone allow nothing
    assert (await _refused(d.accept(run_id, [o9]), "owner_risk_acceptance_required", 422))["missing"] == ["O-8"]

    acc = await _ok(await d.accept(run_id, [o8, o9]))
    assert (acc["status"], acc["scope"], acc["risk_acceptance_ids"]) == ("active", "limited", [o8, o9])
    assert acc["limitation"]["limited_items"] == ["PT6", "PT13"]
    assert "unresolved" in acc["spec_discrepancies"][0]["manufacturer"]
    assert acc["pilot"] == {"acceptance_id": acc["id"], "limit": 20, "requested": 0, "remaining": 20, "status": "open",
                            "unresolved_requests": []}
    again = await d.accept(run_id, [o8, o9])                          # already active: nothing new is recorded
    assert again.status_code == 200 and again.json()["id"] == acc["id"]

    printed = await _ok(await d.print([piece]))
    assert printed["pilot"] is True
    ready = await readiness(client, d.h)
    assert ready["state"] == "REAL_PRINT_ALLOWED" and ready["pilot"]["requested"] == 1
    history = (await client.get(f"{PHYSICAL}/history", headers=d.h)).json()
    assert history["acceptances"][0]["status"] == "active" and history["acceptances"][0]["pilot"]["requested"] == 1
    assert [x["decision_ref"] for x in history["owner_risk_acceptances"][:2]] == ["O-9", "O-8"]
    async with AsyncSessionLocal() as s:
        audit = {a.action: a.after for a in (await s.execute(select(AuditLog).where(AuditLog.action.in_(
            ("tag_print_owner_risk.accept", "tag_print_physical.accept"))).order_by(AuditLog.id))).scalars()}
    assert audit["tag_print_owner_risk.accept"]["approver"]["is_superuser"] is True
    assert audit["tag_print_owner_risk.accept"]["approver"]["verified_by"] == "owner_passphrase"
    assert audit["tag_print_owner_risk.accept"]["rationale"] == RATIONALE
    assert audit["tag_print_physical.accept"]["id"] == acc["id"]


async def test_the_acceptance_names_every_missing_piece_of_evidence(client, admin_token):
    d = Desk(await _bench(client, admin_token))                       # no printer identity, margins still candidates
    run_id = await d.run(None)
    some = {k: v for k, v in EVIDENCE.items() if k not in ("W3", "self_test")}
    missing = (await _refused(d.accept(run_id, [], evidence=some), "acceptance_evidence_incomplete", 422))["missing"]
    assert missing == [
        *(f"{k} is not approved by the owner" for k in ("margin_left_mm", "margin_right_mm", "margin_top_mm",
                                                        "margin_bottom_mm", "keepout_width_mm")),
        "printer_model is not saved in the printer settings", "printer_serial is not saved in the printer settings",
        "printer_firmware is not saved in the printer settings",
        "the test run does not name this printer's serial number", "evidence W3 is missing", "evidence self_test is missing"]
    assert (await _refused(d.risk("O-8", run_id), "scope_invalid", 422))["missing"] == [
        "printer_model", "printer_serial", "printer_firmware"]


async def test_the_run_must_have_passed_on_the_current_layout(client, admin_token):
    d = await _desk(client, admin_token)
    items = d.b.items()
    del items["S9"]
    incomplete = await d.run(items)
    for call in (d.risk("O-8", incomplete), d.risk("O-9", incomplete), d.accept(incomplete, [])):
        assert (await _refused(call, "acceptance_run_not_passed", 422))["outcome"] == "incomplete"
    await _refused(d.accept(999999, []), "not_found", 404)
    run_id = await d.run()
    await _refused(d.accept(run_id, [], f2="0" * 64), "physical_fingerprint_mismatch", 409)
    await _refused(d.accept(run_id, [], config_version=d.b.version + 1), "config_version_stale", 409)
    d.b.version = (await _save(client, d.h, lambda c: c["physical"]["printer"].update(offset_x_mm=0.2)))["version"]
    d.b.f2 = (await readiness(client, d.h))["f2"]
    for call in (d.risk("O-9", run_id), d.accept(run_id, [])):        # the earlier run no longer applies
        await _refused(call, "physical_fingerprint_mismatch", 409)


async def test_exact_texts_reasons_and_registered_decisions_are_required(client, admin_token, monkeypatch):
    d = await _desk(client, admin_token)
    run_id = await d.run()
    await _refused(d.risk("O-9", run_id, rationale="short"), "rationale_required", 422)
    assert "P4-X1" in (await _refused(d.risk("O-9", run_id, acknowledgement="I agree"), "acknowledgement_required",
                                      422))["expected"]
    assert (await d.risk("O-7", run_id)).status_code == 422
    ids = await d.risks(run_id, "O-8", "O-9")
    await _refused(d.risk("O-9", run_id), "owner_risk_already_recorded", 409)
    await _refused(d.accept(run_id, ids, acknowledgement=p6_rules.ACKNOWLEDGEMENTS["full"]), "acknowledgement_required", 422)
    await _refused(d.accept(run_id, ids, layout_acknowledgement="Yes"), "acknowledgement_required", 422)
    assert (await _refused(d.accept(run_id, [*ids, 999999]), "owner_risk_acceptance_required", 422))["not_usable"] == [999999]
    monkeypatch.setattr(p6_rules, "OWNER_RISK_ACCEPTANCES", {})
    await _refused(d.risk("O-9", run_id, acknowledgement="x"), "owner_decision_not_approved", 422)


async def test_a_manufacturer_answer_replaces_o8_and_only_the_owner_can_record_it(client, admin_token):
    d = await _desk(client, admin_token)
    run_id = await d.run()
    o8, o9 = await d.risks(run_id, "O-8", "O-9")
    answer = {"reference": "TVS-E mail (invented)", "statement": "Dimension b is not the liner margin.",
              "statement_date": "2026-12-01"}
    _uid, acceptor = await _employee(client, d.h, ["tag_print_physical:accept"])
    await _refused(d.accept(run_id, [o9], headers=acceptor, manufacturer_clarification=answer),
                   "owner_authority_required", 403)
    assert (await _refused(d.accept(run_id, [o8, o9], manufacturer_clarification=answer),
                           "owner_risk_acceptance_required", 422))["not_usable"] == [o8]      # no misleading reference
    acc = await _ok(await d.accept(run_id, [o9], manufacturer_clarification=answer))
    assert acc["spec_discrepancies"][0]["clarification_recorded_by"]["verified_by"] == "owner_passphrase"
    assert acc["spec_discrepancies"][0]["clarification"] == answer and acc["scope"] == "limited"


# --- who may do what --------------------------------------------------------------------------------------

async def test_owner_records_need_the_single_active_admin(client, admin_token):
    d = await _desk(client, admin_token)
    run_id = await d.run()
    _uid, acceptor = await _employee(client, d.h, ["tag_print_physical:accept"])
    _uid, manager = await _employee(client, d.h, ["tag_print_settings:manage", "tag_print:print", "tag_print_log:read",
                                                  "tag_print_physical:confirm"])
    await _refused(d.risk("O-9", run_id, headers=acceptor), "owner_authority_required", 403)
    await _refused(d.risk("O-9", run_id, headers=manager), "permission_denied", 403)
    o8, o9 = await d.risks(run_id, "O-8", "O-9")
    await _refused(d.revoke("owner-risk-acceptances", o9, headers=acceptor), "owner_authority_required", 403)
    await _refused(d.accept(run_id, [o8, o9], headers=manager), "permission_denied", 403)
    acc = await _ok(await d.accept(run_id, [o8, o9], headers=acceptor))          # on the owner's recorded decisions
    [piece] = await _weight(client, d.h)
    await _ok(await d.print([piece]))
    results = await d.inspection(acc["id"])
    await _refused(d.verify(acc["id"], _failing(results), headers=acceptor), "owner_authority_required", 403)
    await _refused(d.revoke("acceptances", acc["id"], headers=manager), "permission_denied", 403)

    async with AsyncSessionLocal() as s:                                         # a second Admin: ambiguous owner
        admin = (await s.execute(select(User).where(User.username == settings.seed_admin_username))).scalar_one()
        second = User(username="second_admin_p6", full_name="Second", password_hash="x", role_id=admin.role_id,
                      is_active=True)
        s.add(second)
        await s.commit()
        try:
            await _refused(d.verify(acc["id"], _failing(results), root_cause=RATIONALE), "owner_authority_ambiguous", 403)
        finally:
            await s.delete(second)
            await s.commit()
    await _ok(await d.revoke("acceptances", acc["id"], headers=acceptor))        # stopping is always possible
    await _refused(d.revoke("acceptances", acc["id"]), "already_revoked", 409)
    await _refused(d.print([piece]), "tag_print_physical_unaccepted", 409)


# --- the pilot limit --------------------------------------------------------------------------------------

async def test_only_20_labels_until_all_have_passed_the_inspection(client, admin_token):
    d = await _desk(client, admin_token)
    acc = await d.accepted()
    ids = await _weight(client, d.h, 21)
    key = _key()
    await _ok(await d.print(ids[:15], key=key))
    replay = await _ok(await d.print(ids[:15], key=key), 200)                    # the same labels again: none used
    assert replay["replayed"] and replay["pilot"] is True
    details = await _refused(d.print(ids[:10]), "pilot_verification_pending", 409)
    assert (details["requested"], details["remaining"]) == (15, 5)
    assert (await readiness(client, d.h))["pilot"]["remaining"] == 5
    assert (await _refused(d.verify(acc["id"], await d.inspection(acc["id"])), "pilot_inspection_invalid",
                           422))["printed"] == 15                                # 15 good labels are not a pilot
    await _ok(await d.print([*ids[15:19], ids[0]]))                              # a reprint uses a pilot label too
    await settle()

    ready = await readiness(client, d.h)
    assert ready["pilot"]["status"] == "awaiting_inspection" and ready["real_print_allowed"] is False
    assert [b["code"] for b in ready["blockers"]] == ["pilot_verification_pending"]
    preview = (await client.get(f"{URL}/print-preview", headers=d.h, params={"product_ids": ids[20:]})).json()
    assert preview["readiness"]["real_print_allowed"] is False and preview["readiness"]["pilot"]["remaining"] == 0
    await _refused(d.print(ids[20:]), "pilot_verification_pending", 409)
    await _ok(await _post_test(client, d.h, d.b.version))                        # TEST ONLY labels are never limited
    assert (await readiness(client, d.h))["pilot"]["requested"] == 20

    results = await d.inspection(acc["id"])
    assert len(results) == 20
    listed = (await client.get(f"{PHYSICAL}/acceptances/{acc['id']}/pilot-labels", headers=d.h)).json()
    assert [(x["request_id"], x["product_id"], x["tag_number"]) for x in listed["labels"]] == [
        (x["request_id"], x["product_id"], x["measurements"]["scanned_text"]) for x in results]
    assert all(len(x["measure_widths"]) == 2 and "predicted" not in str(x) for x in listed["labels"])
    # What the form sends: only the two named widths.
    for x, label in zip(results, listed["labels"]):
        x["measurements"]["widths"] = [w for w in x["measurements"]["widths"] if w["field"] in label["measure_widths"]]
    assert len((await _refused(d.verify(acc["id"], results[:19]), "pilot_inspection_invalid", 422))["not_inspected"]) == 1
    await _refused(d.verify(acc["id"], [*results[:19], results[0]]), "pilot_inspection_invalid", 422)
    wrong = copy.deepcopy(results)
    wrong[3]["measurements"]["scanned_text"] = "10000000"
    wrong[4]["inspected_at"] = "2099-01-01T00:00:00+05:30"
    assert len((await _refused(d.verify(acc["id"], wrong), "pilot_inspection_invalid", 422))["labels"]) == 2

    done = await _ok(await d.verify(acc["id"], results))
    assert (done["outcome"], done["acceptance_revoked"], done["void_labels"]) == ("passed", False, [])
    ready = await readiness(client, d.h)
    assert ready["pilot"]["status"] == "passed" and ready["real_print_allowed"] is True
    assert ready["acceptance"]["scope"] == "limited"                             # never becomes a full acceptance
    assert (await _ok(await d.print(ids[20:])))["pilot"] is False
    await _refused(d.verify(acc["id"], results), "pilot_already_recorded", 409)


async def test_two_prints_at_once_never_exceed_the_limit(client, admin_token):
    d = await _desk(client, admin_token)
    await d.accepted()
    ids = await _weight(client, d.h, 20)
    await _ok(await d.print(ids[:18]))
    await settle()
    answers = await asyncio.gather(*(d.print([ids[18], ids[19]], settled=False) for _ in range(4)))
    assert sorted(r.status_code for r in answers) == [201, 409, 409, 409], [r.text for r in answers]
    assert {r.json()["code"] for r in answers if r.status_code == 409} == {"pilot_verification_pending"}
    assert (await readiness(client, d.h))["pilot"]["requested"] == 20


async def test_one_failed_label_ends_the_acceptance_and_needs_new_tests_and_a_new_decision(client, admin_token):
    d = await _desk(client, admin_token)
    run_id = await d.run()
    o8, o9 = await d.risks(run_id, "O-8", "O-9")
    acc = await _ok(await d.accept(run_id, [o8, o9]))
    a, b = await _weight(client, d.h, 2)
    key = _key()
    await _ok(await d.print([a, b], key=key))
    results = _failing(await d.inspection(acc["id"]))
    await _refused(d.verify(acc["id"], results), "rationale_required", 422)       # the root cause
    silent = copy.deepcopy(results)
    silent[0]["note"] = None
    await _refused(d.verify(acc["id"], silent, root_cause=RATIONALE), "pilot_inspection_invalid", 422)

    out = await _ok(await d.verify(acc["id"], results[:1], root_cause=RATIONALE))  # at once, not after 20
    assert out["outcome"] == "failed" and out["acceptance_revoked"] is True
    assert [x["product_id"] for x in out["void_labels"]] == [a, b]                # the good one is void too
    await _refused(d.print([a]), "tag_print_physical_unaccepted", 409)
    await _refused(d.print([a, b], key=key), "tag_print_physical_unaccepted", 409)
    await _refused(d.verify(acc["id"], results, root_cause=RATIONALE), "already_revoked", 409)
    history = (await client.get(f"{PHYSICAL}/history", headers=d.h)).json()
    assert history["acceptances"][0]["status"] == "revoked" and history["verifications"][0]["outcome"] == "failed"

    # The old run, and a copy of it on the same old test labels, are spent.
    for old in (run_id, await d.run()):
        assert await _refused(d.accept(old, [o8, o9]), "acceptance_run_not_passed", 422) == {
            "run_used" if old == run_id else "printed_before_end": True}
        await _refused(d.risk("O-9", old), "acceptance_run_not_passed", 422)
    d.b.ids = [(await _ok(await _post_test(client, d.h, d.b.version)))["request_id"] for _ in range(5)]
    new_run = await d.run()
    assert (await _refused(d.accept(new_run, [o8, o9]), "owner_risk_acceptance_required", 422))["missing"] == ["O-9"]
    again = await _ok(await d.accept(new_run, [o8, *(await d.risks(new_run, "O-9"))]))     # O-8 is about the printer
    assert again["pilot"]["requested"] == 0
    # A request of the ended acceptance is never sent again under the new one: it would not be counted.
    await _refused(d.print([a, b], key=key), "tag_print_physical_unaccepted", 409)


async def test_withdrawing_and_accepting_again_never_gives_another_20_labels(client, admin_token):
    d = await _desk(client, admin_token)
    run_id = await d.run()
    o8, o9 = await d.risks(run_id, "O-8", "O-9")
    _uid, acceptor = await _employee(client, d.h, ["tag_print_physical:accept"])
    first = await _ok(await d.accept(run_id, [o8, o9], headers=acceptor))
    await _ok(await d.revoke("acceptances", first["id"], headers=acceptor))
    for headers in (acceptor, d.h):                                              # not even for the owner
        assert await _refused(d.accept(run_id, [o8, o9], headers=headers), "acceptance_run_not_passed", 422) == {"run_used": True}
    await _refused(d.risk("O-9", run_id), "acceptance_run_not_passed", 422)


async def test_revoking_a_risk_record_stops_real_printing(client, admin_token):
    d = await _desk(client, admin_token)
    acc = await d.accepted()
    [piece] = await _weight(client, d.h)
    await _ok(await d.print([piece]))
    await _ok(await d.revoke("owner-risk-acceptances", acc["risk_acceptance_ids"][0]))
    await _refused(d.print([piece]), "tag_print_physical_unaccepted", 409)
    history = (await client.get(f"{PHYSICAL}/history", headers=d.h)).json()
    assert history["acceptances"][0]["status"] == "risk_revoked"
    assert {x["status"] for x in history["owner_risk_acceptances"][:2]} == {"revoked", "recorded"}


async def test_a_layout_change_ends_the_acceptance_and_changing_back_keeps_the_count(client, admin_token):
    d = await _desk(client, admin_token)
    await d.accepted()
    [piece] = await _weight(client, d.h)
    await _ok(await d.print([piece]))

    async def offset(value):
        d.b.version = (await _save(client, d.h, lambda c: c["physical"]["printer"].update(offset_x_mm=value)))["version"]
    await offset(0.3)
    await _refused(d.print([piece]), "tag_print_physical_unaccepted", 409)
    await offset(0)
    assert (await readiness(client, d.h))["pilot"]["requested"] == 1


# --- atomicity, lock order, the label rules ---------------------------------------------------------------

async def test_a_failed_pilot_is_recorded_with_its_revocation_or_not_at_all(client, admin_token, monkeypatch):
    d = await _desk(client, admin_token)
    acc = await d.accepted()
    [piece] = await _weight(client, d.h)
    await _ok(await d.print([piece]))
    results, before = _failing(await d.inspection(acc["id"])), await _records()
    real = p6._revoke_acceptance

    async def broken(*a, **kw):
        await real(*a, **kw)
        raise RuntimeError("after the revocation")
    monkeypatch.setattr(p6, "_revoke_acceptance", broken)
    with pytest.raises(RuntimeError):
        await d.verify(acc["id"], results, root_cause=RATIONALE)
    assert await _records() == before


async def test_every_p6_write_takes_the_guard_first(client, admin_token):
    d = await _desk(client, admin_token)
    [piece] = await _weight(client, d.h)
    run_id, seen = await d.run(), []

    def record(conn, cursor, statement, parameters, context, executemany):
        seen.append(" ".join(statement.split()))

    async def guarded(call) -> dict:
        seen.clear()
        event.listen(engine.sync_engine, "before_cursor_execute", record)
        try:
            out = await _ok(await call)
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", record)
        seen[:] = [s for s in seen if "tag_print" in s or "audit_logs" in s]
        bump = next(i for i, s in enumerate(seen) if s.startswith(
            "UPDATE tag_print_physical_guard SET state_generation=(tag_print_physical_guard.state_generation +"))
        # Before it, only the owner check: the guard again, and the count of wrong passphrases.
        assert [s.split()[0] for s in seen[:bump]] in ([], ["UPDATE", "SELECT"]), seen[:bump]
        assert bump == 0 or (seen[0].startswith("UPDATE tag_print_physical_guard") and "FROM audit_logs" in seen[1])
        return out
    o8, o9 = (await guarded(d.risk("O-8", run_id)))["id"], (await guarded(d.risk("O-9", run_id)))["id"]
    acc = await guarded(d.accept(run_id, [o8, o9]))
    await _ok(await d.print([piece]))
    await guarded(d.verify(acc["id"], _failing(await d.inspection(acc["id"])), root_cause=RATIONALE))
    await guarded(d.revoke("owner-risk-acceptances", o8))


@pytest.mark.parametrize("change, reason", [
    ({"scanned_text": "1"}, "must be '10000008'"), ({"first_attempt": False}, "first_attempt must be true"),
    ({"inside_boxes": None}, "inside_boxes is not recorded"), ({"legible": "yes"}, "legible must be true"),
    ({"rupee_rendered": None}, "rupee_rendered is not recorded"), ({"widths": []}, "at least one entry"),
    ({"other": 1}, "not a measurement"),
])
async def test_a_pilot_label_passes_only_on_its_own_measurements(change, reason):
    cfg = catalog.validate({"schema": 2, "shop": {"shop_code": "SMJ"}, "template": catalog.default_template(),
                            "physical": catalog.default_physical()})
    values = {"qr_code": "10000008", "tag_number": "10000008", "product": "SILVER ANKLETS LONG", "mrp": "₹1,250.00",
              "pcs": "1"}
    width = {k: p6_rules.predicted_width(getattr(cfg.template.fields, k), values[k])[1] for k in values if k != "qr_code"}
    longest = sorted(width, key=lambda k: -width[k])[:2]
    good = {"scanned_text": "10000008", "first_attempt": True, "inside_boxes": True, "legible": True,
            "rupee_rendered": True, "widths": [{"field": k, "measured_mm": width[k]} for k in longest]}

    def check(m):
        return p6_rules.check_pilot_label({"result": "pass", "note": None, "measurements": m}, "10000008", values, cfg)[0]
    assert check(good) == []
    assert reason in " ".join(check({**good, **change}))
    assert longest[1] in " ".join(check({**good, "widths": good["widths"][:1]}))              # both longest texts
    far = [good["widths"][0], {"field": longest[1], "measured_mm": width[longest[1]] + 1}]
    assert "differs from the predicted" in " ".join(check({**good, "widths": far}))

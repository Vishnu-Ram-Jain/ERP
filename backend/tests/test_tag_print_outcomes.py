"""Print outcomes, the pilot's life cycle and the integrity of the print gate (owner request 2026-12-20).

A request opens the print dialog at most once. Until a person has reported what came out, nobody can request its
items again, from any computer. In a pilot, a label that did not come out ends the acceptance, and however a pilot
ended, a new one needs new test labels, a new run and a new O-9 of the owner.

Throw-away test database only, with invented measurements and passphrases.
"""
import asyncio
import re
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select, text

from app.audit.models import AuditLog
from app.core.database import AsyncSessionLocal
from app.main import app
from app.modules.tag_print import outcome_models as om
from app.modules.tag_print import p6_rules, physical, printing
from app.modules.tag_print.models import TagPrintLog, TagPrintRequest
from app.modules.tag_print.outcome_models import TagPrintHandover, TagPrintOutcome
from app.modules.tag_print.physical_models import TagPrintPhysicalAcceptance, TagPrintRequestPhysical
from app.rbac.models import User
from tests._tag_physical import PRINT_HEADERS, accept_p6_for_tests, confirm_p0, name_the_owner, readiness, synthetic_metrics
from tests.test_purchase_transaction_type import _h
from tests.test_tag_print_config import _save
from tests.test_tag_print_p6_acceptance import PHYSICAL, RATIONALE, Desk, _desk, _failing, _refused
from tests.test_tag_print_p6_acceptance import _restore_printer  # noqa: F401  (autouse fixture)
from tests.test_tag_print_physical_gate import _generation
from tests.test_tag_print_requests import (
    LOG, PRINT, REPRINT, URL, _configure, _counts, _key, _log_rows, _ok, _post, _post_test, _sql, _weight, settle,
)
from tests.test_tagging_hardening import _employee

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("p6_required")]
WHY = "The paper ran out, invented for this test"


@pytest.fixture(autouse=True)
def _synthetic_font_metrics():
    with synthetic_metrics():
        yield


@pytest.fixture(autouse=True)
async def _nothing_left_open(monkeypatch):
    """Later tests must not meet an open request of these tests."""
    name_the_owner(monkeypatch)
    await settle()
    yield
    await settle()


def _token() -> str:
    return _key()


def _hand_over(client, h, request_id, token=None, headers=PRINT_HEADERS):
    return client.post(f"{URL}/requests/{request_id}/handover", headers={**h, **headers},
                       json={"page_token": token or _token()})


def _resume(client, h, request_id):
    return client.post(f"{URL}/requests/{request_id}/resume", headers={**h, **PRINT_HEADERS})


def _report(client, h, request_id, *results, reason=None):
    return client.post(f"{URL}/requests/{request_id}/outcome", headers=h, json={
        "results": [{"position": i, "result": r} for i, r in enumerate(results, 1)], "reason": reason})


async def _open_requests(client, h) -> list[dict]:
    return (await _ok(await client.get(f"{URL}/requests/unresolved", headers=h), 200))["items"]


async def _code(call, status: int, code: str) -> dict:
    """Refused, and no request, label, handover or outcome was written."""
    async def rows():
        async with AsyncSessionLocal() as s:
            return (*await _counts(), *[(await s.execute(select(func.count()).select_from(m))).scalar_one()
                                        for m in (TagPrintHandover, TagPrintOutcome, AuditLog)], await _generation())
    before = await rows()
    r = await call
    assert (r.status_code, r.json()["code"]) == (status, code), r.text
    assert await rows() == before
    return r.json()["details"]


async def _ready(client, admin_token, n=1) -> tuple[dict, int, list[int]]:
    h = _h(admin_token)
    return h, await _configure(client, h), await _weight(client, h, n)


async def _printed(d: Desk, ids, *results, **kw) -> dict:
    """One pilot request, handed over and reported."""
    req = await _ok(await d.print(ids, settled=False, **kw))
    await _ok(await _hand_over(d.client, d.h, req["request_id"]), 200)
    return await _ok(await _report(d.client, d.h, req["request_id"], *(results or ["printed"] * len(ids)),
                                   reason=WHY if set(results) - {"printed"} else None))


# ================================================================== the dialog opens once
async def test_a_request_is_handed_to_the_print_dialog_once_and_its_labels_are_never_sent_again(client, admin_token):
    h, version, [w] = await _ready(client, admin_token)
    key, token = _key(), _token()
    req = await _ok(await _post(client, h, [w], version, key=key))
    rid = req["request_id"]
    assert (await _ok(await _post(client, h, [w], version, key=key, settled=False), 200))["labels"] == req["labels"]
    assert (await _ok(await _resume(client, h, rid), 200))["labels"] == req["labels"]           # no dialog yet
    first = await _ok(await _hand_over(client, h, rid, token), 200)
    assert first["state"] == "awaiting_outcome"
    assert await _ok(await _hand_over(client, h, rid, token), 200) == first    # the same page: its answer was lost

    for again in (_hand_over(client, h, rid), _resume(client, h, rid), _post(client, h, [w], version, key=key, settled=False)):
        details = await _code(again, 409, "print_already_handed_over")
        assert details == {"request_id": rid, "state": "awaiting_outcome"}
    await _ok(await _report(client, h, rid, "printed"))
    for again in (_hand_over(client, h, rid, token), _resume(client, h, rid),
                  _post(client, h, [w], version, key=key, settled=False)):
        assert (await _code(again, 409, "print_already_handed_over"))["state"] == "closed"


async def test_ten_pages_at_once_open_one_dialog(client, admin_token):
    h, version, [w] = await _ready(client, admin_token)
    rid = (await _ok(await _post(client, h, [w], version)))["request_id"]
    answers = await asyncio.gather(*(_hand_over(client, h, rid) for _ in range(10)))
    assert sorted(r.status_code for r in answers) == [200] + [409] * 9, [r.text for r in answers]


async def test_the_handover_checks_the_gate_and_the_person_again(client, admin_token):
    h, version, [w] = await _ready(client, admin_token)
    _uid, other = await _employee(client, h, [PRINT, REPRINT])
    rid = (await _ok(await _post(client, h, [w], version)))["request_id"]
    await _code(_hand_over(client, other, rid), 403, "permission_denied")
    await _code(_resume(client, other, rid), 403, "permission_denied")
    await _code(_hand_over(client, h, rid, headers={}), 409, "renderer_version_required")
    await _code(_hand_over(client, h, rid, token="short"), 422, "validation_error")
    await _code(_hand_over(client, h, 999_999), 404, "not_found")
    acceptance = (await readiness(client, h))["acceptance"]["id"]
    await _ok(await client.post(f"{PHYSICAL}/acceptances/{acceptance}/revoke", headers=h, json={"reason": WHY}))
    for call in (_hand_over(client, h, rid), _resume(client, h, rid)):
        await _code(call, 409, "tag_print_physical_unaccepted")                 # it ended before the dialog opened


# ================================================================== an unknown outcome blocks
@pytest.mark.parametrize("handed_over", [False, True])
async def test_nobody_can_request_an_item_again_until_its_outcome_is_reported(client, admin_token, handed_over):
    """Not the same user in a new session, not another user, not in a larger batch: from any computer."""
    h, version, [a, b] = await _ready(client, admin_token, 2)
    _uid, other = await _employee(client, h, [PRINT, REPRINT])
    req = await _ok(await _post(client, h, [a], version))
    rid = req["request_id"]
    if handed_over:
        await _ok(await _hand_over(client, h, rid), 200)
    for who, ids in ((h, [a]), (other, [a]), (other, [b, a])):
        details = await _code(_post(client, who, ids, version, settled=False), 409, "print_outcome_unresolved")
        assert details["request_ids"] == [rid] and details["labels"] == [
            {"request_id": rid, "product_id": a, "tag_number": req["labels"][0]["tag_number"]}]
    await _ok(await _post(client, other, [b], version, settled=False))          # other items are not held up

    [mine] = [x for x in await _open_requests(client, h) if x["request_id"] == rid]
    [theirs] = [x for x in await _open_requests(client, other) if x["request_id"] == rid]
    assert mine["state"] == ("awaiting_outcome" if handed_over else "not_opened") and mine["pilot"] is False
    assert (mine["mine"], theirs["mine"], theirs["can_report"]) == (True, False, True)

    await _ok(await _report(client, h, rid, "not_printed", reason=WHY))
    assert rid not in [x["request_id"] for x in await _open_requests(client, h)]
    again = await _ok(await _post(client, h, [a], version, settled=False))      # deliberate, new, and recorded as such
    assert again["request_id"] != rid and [x for x, _ in await _log_rows(a)] == ["print", "reprint"]


async def test_two_computers_at_once_record_one_request(client, admin_token):
    h, version, [w] = await _ready(client, admin_token)
    _uid, other = await _employee(client, h, [PRINT, REPRINT])
    before = await _counts()
    answers = await asyncio.gather(*(_post(client, who, [w], version, settled=False) for who in (h, other, h, other)))
    assert sorted(r.status_code for r in answers) == [201, 409, 409, 409], [r.text for r in answers]
    assert {r.json()["code"] for r in answers if r.status_code == 409} == {"print_outcome_unresolved"}
    assert await _counts() == (before[0] + 1, before[1] + 1)


async def test_a_test_label_is_reported_before_the_next_one(client, admin_token):
    h, version, [w] = await _ready(client, admin_token)
    _uid, other = await _employee(client, h, [PRINT])
    never_opened = (await _ok(await _post_test(client, h, version)))["request_id"]
    rid = (await _ok(await _post_test(client, h, version)))["request_id"]        # nothing was printed: not in the way
    await _ok(await _hand_over(client, h, rid), 200)
    for who in (h, other):
        assert await _code(_post_test(client, who, version), 409, "print_outcome_unresolved") == {"request_ids": [rid]}
    await _ok(await _post(client, h, [w], version, settled=False))               # a real label is another matter
    open_ = [x["request_id"] for x in await _open_requests(client, h)]
    assert rid in open_ and never_opened not in open_
    await _code(_report(client, other, rid, "printed"), 403, "permission_denied")
    await _ok(await _report(client, h, rid, "unknown", reason=WHY))
    await _ok(await _post_test(client, h, version))
    assert (await readiness(client, h))["state"] == "REAL_PRINT_ALLOWED"          # a test label never ends an acceptance


# ================================================================== the report
async def test_the_report_is_complete_final_and_kept(client, admin_token):
    h, version, ids = await _ready(client, admin_token, 3)
    _uid, print_only = await _employee(client, h, [PRINT])
    _uid, reader = await _employee(client, h, [LOG])
    uid, printer = await _employee(client, h, [PRINT])
    req = await _ok(await _post(client, printer, ids, version))
    rid = req["request_id"]
    await _code(_report(client, printer, rid, "printed", "not_printed", "not_printed", reason=WHY), 422, "print_outcome_invalid")
    await _ok(await _hand_over(client, printer, rid), 200)
    await _code(_report(client, printer, rid, "printed", "printed"), 422, "print_outcome_invalid")       # one is missing
    await _code(_report(client, printer, rid, "printed", "printed", "not_printed"), 422, "reason_required")
    await _code(_report(client, print_only, rid, *["printed"] * 3), 403, "permission_denied")            # not theirs
    await _code(_report(client, reader, rid, *["printed"] * 3), 403, "permission_denied")
    r = await _report(client, printer, rid, "printed", "perhaps", "printed")
    assert r.status_code == 422

    out = await _ok(await _report(client, printer, rid, "printed", "not_printed", "unknown", reason=WHY))
    assert (out["state"], out["pilot_ended"], out["void_labels"]) == ("closed", False, [])
    tags = [x["tag_number"] for x in req["labels"]]
    assert [(x["tag_number"], x["result"]) for x in out["outcome"]["results"]] == list(
        zip(tags, ("printed", "not_printed", "unknown")))
    await _code(_report(client, h, rid, *["printed"] * 3), 409, "print_outcome_already_reported")        # not even the Admin
    detail = await _ok(await client.get(f"{URL}/requests/{rid}", headers=reader), 200)
    assert detail["state"] == "closed" and detail["outcome"]["reason"] == WHY
    assert (detail["outcome"]["reported_by_user_id"], detail["outcome"]["reported_by"]["user_id"]) == (uid, uid)
    async with AsyncSessionLocal() as s:
        entry = (await s.execute(select(AuditLog).where(AuditLog.action == "tag_print.outcome", AuditLog.entity_id == rid)
                                 )).scalar_one()
    assert entry.actor_user_id == uid and entry.after["outcome"]["unknown"] == 1
    for table in om.TABLES:
        for change in (f"UPDATE {table} SET request_id = request_id WHERE request_id = {rid}",
                       f"DELETE FROM {table} WHERE request_id = {rid}"):
            with pytest.raises(Exception, match="append-only"):
                await _sql(change)


async def test_the_database_refuses_outcomes_that_cannot_be_true(client, admin_token):
    h, version, [w] = await _ready(client, admin_token)
    rid = (await _ok(await _post(client, h, [w], version)))["request_id"]

    def outcome(opened, printed, missing, unknown=0):
        return _sql(f"INSERT INTO {om.OUTCOMES} (request_id, dialog_opened, results, printed_count, not_printed_count, "
                    "unknown_count, reason, reported_by_user_id, reporter_snapshot, reported_at) VALUES "
                    f"({rid}, {opened}, '[]', {printed}, {missing}, {unknown}, 'x', 1, '{{}}', '2026-12-20 10:00:00')")
    for args, why in (((True, 1, 0), "never opened"), ((False, 1, 0), "never opened"), ((False, 0, 0, 1), "never opened"),
                      ((False, 0, 2), "exactly one result")):
        with pytest.raises(Exception, match=why):
            await outcome(*args)
    await outcome(False, 0, 1)
    with pytest.raises(Exception, match="already recorded"):
        await _sql(f"INSERT INTO {om.HANDOVERS} (request_id, page_token, handed_over_by_user_id, handed_over_at) "
                   f"VALUES ({rid}, 'x', 1, '2026-12-20 10:00:00')")


# ================================================================== the pilot's accounting
async def test_pilot_labels_are_held_until_the_outcome_is_known(client, admin_token):
    d = await _desk(client, admin_token)
    acc = await d.accepted()
    a, b = await _weight(client, d.h, 2)
    rid = (await _ok(await d.print([a], settled=False)))["request_id"]
    await _ok(await _hand_over(client, d.h, rid), 200)
    assert await _code(d.print([b], settled=False), 409, "print_outcome_unresolved") == {"request_ids": [rid], "pilot": True}
    ready = await readiness(client, d.h)
    assert ready["real_print_allowed"] is False and ready["pilot"]["unresolved_requests"] == [rid]
    assert [x["code"] for x in ready["blockers"]] == ["print_outcome_unresolved"]
    [open_] = await _open_requests(client, d.h)
    assert (open_["request_id"], open_["pilot"]) == (rid, True)
    await _ok(await _post_test(client, d.h, d.b.version))                         # TEST ONLY is never held up by it

    await _ok(await _report(client, d.h, rid, "printed"))
    ready = await readiness(client, d.h)
    assert (ready["acceptance"]["id"], ready["pilot"]["requested"], ready["real_print_allowed"]) == (acc["id"], 1, True)
    await _ok(await d.print([b], settled=False))


async def test_the_inspection_cannot_pass_while_an_outcome_is_unknown(client, admin_token):
    d = await _desk(client, admin_token)
    acc = await d.accepted()
    ids = await _weight(client, d.h, 20)
    await _printed(d, ids[:19])
    rid = (await _ok(await d.print(ids[19:], settled=False)))["request_id"]
    results = await d.inspection(acc["id"])
    assert (await _refused(d.verify(acc["id"], results), "print_outcome_unresolved", 409))["request_ids"] == [rid]
    await _ok(await _hand_over(client, d.h, rid), 200)
    await _ok(await _report(client, d.h, rid, "printed"))
    assert (await _ok(await d.verify(acc["id"], results)))["outcome"] == "passed"


@pytest.mark.parametrize("handed_over, result", [(True, "not_printed"), (True, "unknown"), (False, "not_printed")])
async def test_a_pilot_label_that_did_not_come_out_ends_the_pilot(client, admin_token, handed_over, result):
    """Owner decision 2026-12-20: no second attempt. A print user's report is enough to STOP real printing."""
    d = await _desk(client, admin_token)
    acc = await d.accepted()
    a, b, c = await _weight(client, d.h, 3)
    _uid, printer = await _employee(client, d.h, [PRINT, REPRINT])
    await _printed(d, [a])
    req = await _ok(await _post(client, printer, [b, c], d.b.version, settled=False))
    if handed_over:
        await _ok(await _hand_over(client, printer, req["request_id"]), 200)
    out = await _ok(await _report(client, printer, req["request_id"], "printed" if handed_over else "not_printed", result,
                                  reason=WHY))
    assert out["pilot_ended"] is True and out["outcome"]["ended_acceptance_id"] == acc["id"]
    assert [x["product_id"] for x in out["void_labels"]] == [a, b, c]              # no label of it is released
    ready = await readiness(client, d.h)
    assert (ready["state"], ready["acceptance"]) == ("TEST_ONLY_ALLOWED", None)
    await _refused(d.print([a]), "tag_print_physical_unaccepted", 409)
    history = (await client.get(f"{PHYSICAL}/history", headers=d.h)).json()
    assert history["acceptances"][0]["status"] == "revoked"
    assert history["acceptances"][0]["pilot"]["requested"] == 3                     # used, and never used again
    assert (history["acceptances"][0]["pilot"]["status"], history["acceptances"][0]["pilot"]["remaining"]) == ("ended", 0)
    assert history["revocations"][0]["reason"].startswith(f"Pilot failed: request #{req['request_id']}")


async def test_a_pilot_is_ended_with_its_outcome_or_not_at_all(client, admin_token, monkeypatch):
    d = await _desk(client, admin_token)
    await d.accepted()
    [w] = await _weight(client, d.h)
    rid = (await _ok(await d.print([w], settled=False)))["request_id"]
    from app.modules.tag_print import p6
    real = p6._revoke_acceptance

    async def broken(*a, **kw):
        await real(*a, **kw)
        raise RuntimeError("after the revocation")
    monkeypatch.setattr(p6, "_revoke_acceptance", broken)
    before = await _generation()
    with pytest.raises(RuntimeError):
        await _report(client, d.h, rid, "not_printed", reason=WHY)
    assert await _generation() == before and (await readiness(client, d.h))["acceptance"] is not None
    assert [x["request_id"] for x in await _open_requests(client, d.h)] == [rid]


async def test_after_the_pilot_passed_a_missing_label_does_not_end_the_acceptance(client, admin_token):
    d = await _desk(client, admin_token)
    acc = await d.accepted()
    ids = await _weight(client, d.h, 21)
    await _printed(d, ids[:20])
    await _ok(await d.verify(acc["id"], await d.inspection(acc["id"])))
    out = await _printed(d, ids[20:], "not_printed")
    assert out["pilot_ended"] is False and (await readiness(client, d.h))["real_print_allowed"] is True


# ================================================================== the pilot's life cycle (Priority 1)
async def _ended(d: Desk, how: str, acc: dict) -> None:
    if how == "withdrawn":
        await _ok(await d.revoke("acceptances", acc["id"]))
    elif how == "risk withdrawn":
        await _ok(await d.revoke("owner-risk-acceptances", acc["risk_acceptance_ids"][1]))
    else:
        await _ok(await d.verify(acc["id"], _failing(await d.inspection(acc["id"])), root_cause=RATIONALE))


@pytest.mark.parametrize("how", ["withdrawn", "risk withdrawn", "failed inspection"])
async def test_however_a_pilot_ended_a_new_one_needs_new_tests_and_a_new_owner_decision(client, admin_token, how):
    d = await _desk(client, admin_token)
    run_id = await d.run()
    spare = await d.run()                                  # a second good run, recorded before the pilot started
    o8, o9 = await d.risks(run_id, "O-8", "O-9")
    [o9_spare] = await d.risks(spare, "O-9")
    acc = await _ok(await d.accept(run_id, [o8, o9]))
    ids = await _weight(client, d.h, 12)
    await _printed(d, ids)
    await _ended(d, how, acc)

    # The same run, another run on the same labels, and a new run on the old labels: none is a fresh validation.
    for run, o9_id in ((run_id, o9), (spare, o9_spare), (await d.run(), o9_spare)):
        details = await _refused(d.accept(run, [o8, o9_id]), "acceptance_run_not_passed", 422)
        assert details == ({"run_used": True} if run == run_id else {"printed_before_end": True})
        await _refused(d.risk("O-9", run), "acceptance_run_not_passed", 422)       # no new decision on it either

    d.b.ids = [(await _ok(await _post_test(client, d.h, d.b.version)))["request_id"] for _ in range(5)]
    fresh = await d.run()
    missing = (await _refused(d.accept(fresh, [o8, o9_spare]), "owner_risk_acceptance_required", 422))["missing"]
    assert missing == ["O-9"]                              # a decision about another run does not count
    no_owner = {k: v for k, v in d.h.items() if k == "Authorization"}
    await _refused(d.risk("O-9", fresh, headers=no_owner), "owner_verification_required", 403)
    new = await _ok(await d.accept(fresh, [o8, *await d.risks(fresh, "O-9")]))
    assert new["id"] != acc["id"] and new["pilot"]["requested"] == 0 and new["pilot"]["remaining"] == 20

    history = (await client.get(f"{PHYSICAL}/history", headers=d.h)).json()["acceptances"]
    old = next(x for x in history if x["id"] == acc["id"])
    assert (old["pilot"]["requested"], old["pilot"]["remaining"], old["pilot"]["status"]) == (12, 0, "ended")
    labels = (await client.get(f"{PHYSICAL}/acceptances/{acc['id']}/pilot-labels", headers=d.h)).json()["labels"]
    assert [x["product_id"] for x in labels] == ids         # every used label stays in the ended pilot's history


async def test_withdrawing_never_brings_an_older_acceptance_back(client, admin_token):
    """Even if two acceptances of the same layout ever coexisted: only the newest one can be in force."""
    h, _version, [w] = await _ready(client, admin_token)
    older = (await readiness(client, h))["acceptance"]["id"]
    async with AsyncSessionLocal() as s:                    # impossible through the program: written directly
        gen = await physical.acquire_guard(s, bump=True)
        a = await s.get(TagPrintPhysicalAcceptance, older)
        run = (await s.execute(text("SELECT MAX(id) FROM tag_print_physical_test_runs"))).scalar_one()
        row = {c.name: getattr(a, c.name) for c in a.__table__.columns if c.name != "id"}
        with pytest.raises(Exception, match="one acceptance only"):
            async with s.begin_nested():
                s.add(TagPrintPhysicalAcceptance(**row | {"guard_generation": gen}))
                await s.flush()
        assert run is not None
        new_run = (await s.execute(text(
            "INSERT INTO tag_print_physical_test_runs SELECT kind, config_version, f1v, f2, layout_sha256, layout_snapshot, "
            "renderer_version, lineage_id, printer_serial, scanner_serial, environment, checklist, outcome, test_request_ids, "
            "recorded_by_user_id, recorded_at, guard_generation, NULL FROM tag_print_physical_test_runs WHERE id = :r "
            "RETURNING id"), {"r": a.test_run_id})).scalar_one()
        s.add(TagPrintPhysicalAcceptance(**row | {"guard_generation": gen, "test_run_id": new_run}))
        await s.commit()
    newer = (await readiness(client, h))["acceptance"]["id"]
    assert newer > older
    await _ok(await client.post(f"{PHYSICAL}/acceptances/{newer}/revoke", headers=h, json={"reason": WHY}))
    ready = await readiness(client, h)
    assert (ready["state"], ready["acceptance"]) == ("TEST_ONLY_ALLOWED", None)
    r = await _post(client, h, [w], ready["config_version"])
    assert r.status_code == 409 and r.json()["code"] == "tag_print_physical_unaccepted"
    await _ok(await client.post(f"{PHYSICAL}/acceptances/{older}/revoke", headers=h, json={"reason": WHY}))


async def test_a_withdrawn_acceptance_stays_ended_when_the_layout_returns(client, admin_token):
    d = await _desk(client, admin_token)
    acc = await d.accepted()
    [w] = await _weight(client, d.h)
    await _printed(d, [w])
    await _ok(await d.revoke("acceptances", acc["id"]))
    for offset in (0.3, 0):
        d.b.version = (await _save(client, d.h, lambda c: c["physical"]["printer"].update(offset_x_mm=offset)))["version"]
        assert (await readiness(client, d.h))["acceptance"] is None
        await _refused(d.print([w]), "tag_print_physical_unaccepted", 409)


# ================================================================== the gate (Priority 4)
async def test_twenty_requests_at_once_and_the_21st_label_is_always_refused(client, admin_token):
    d = await _desk(client, admin_token)
    await d.accepted()
    ids = await _weight(client, d.h, 24)
    await _printed(d, ids[:17])
    batches = [ids[17:20], ids[18:21], ids[19:22], ids[20:23], ids[21:24], ids[17:21]]
    answers = await asyncio.gather(*(d.print(b, settled=False) for b in batches))
    assert sorted(r.status_code for r in answers) == [201] + [409] * 5, [r.text for r in answers]
    [won] = [r.json() for r in answers if r.status_code == 201]
    await _ok(await _hand_over(client, d.h, won["request_id"]), 200)
    await _ok(await _report(client, d.h, won["request_id"], *["printed"] * 3))
    ready = await readiness(client, d.h)
    assert (ready["pilot"]["requested"], ready["pilot"]["status"]) == (20, "awaiting_inspection")
    for batch in (ids[23:], ids[:1], ids[:21]):                                     # new, reprinted, or in a batch
        assert (await _refused(d.print(batch), "pilot_verification_pending", 409))["remaining"] == 0


async def test_the_database_itself_refuses_the_21st_pilot_label(client, admin_token, monkeypatch):
    """Even if the program's own check were missing."""
    d = await _desk(client, admin_token)
    await d.accepted()
    ids = await _weight(client, d.h, 21)
    await _printed(d, ids[:20])
    real = physical.pilot_of

    async def blind(session, a):
        pilot = await real(session, a)
        return physical.Pilot(acceptance_id=a.id, requested=0, passed=False) if pilot else None
    monkeypatch.setattr(physical, "pilot_of", blind)
    before = await _counts()
    r = await d.print(ids[20:], settled=False)
    assert r.status_code == 409 and r.json()["code"] == "tag_print_busy", r.text
    assert await _counts() == before
    assert om.PILOT_LABELS == p6_rules.PILOT_LABELS


async def test_every_route_that_releases_labels_for_printing_uses_the_gate(client, admin_token, monkeypatch):
    """The complete list of POST routes under /requests. A new one fails this test until it is listed and gated."""
    h, version, [w] = await _ready(client, admin_token)
    routes = {(m, r.path.removeprefix("/api/tag-print")) for r in app.routes if "/tag-print/requests" in getattr(r, "path", "")
              for m in r.methods if m != "GET"}
    assert routes == {("POST", "/requests"), ("POST", "/requests/test"), ("POST", "/requests/{request_id}/resume"),
                      ("POST", "/requests/{request_id}/handover"), ("POST", "/requests/{request_id}/outcome")}
    seen = []
    gate, replay = physical.gate, physical.replay_check

    async def spy_gate(session, **kw):
        seen.append(("gate", kw["real_labels"]))
        return await gate(session, **kw)

    async def spy_replay(*a, **kw):
        seen.append(("replay_check", None))
        return await replay(*a, **kw)
    monkeypatch.setattr(physical, "gate", spy_gate)
    monkeypatch.setattr(physical, "replay_check", spy_replay)
    key = _key()
    rid = (await _ok(await _post(client, h, [w], version, key=key)))["request_id"]
    await _ok(await _post(client, h, [w], version, key=key, settled=False), 200)
    await _ok(await _post_test(client, h, version))
    await _ok(await _resume(client, h, rid), 200)
    await _ok(await _hand_over(client, h, rid), 200)
    assert seen == [("gate", 1), ("replay_check", None), ("gate", 0), ("replay_check", None), ("replay_check", None)]
    # Nothing else in the program creates a print request, and the two that do are the two routes above.
    from pathlib import Path
    root = Path(printing.__file__).parents[2]
    made = {p.name for p in root.rglob("*.py") if re.search(r"(?<!class )TagPrintRequest\(", p.read_text(encoding="utf-8"))}
    assert made == {"printing.py"}


async def test_no_acceptance_no_confirmation_no_print_on_any_route(client, admin_token):
    h, version, [w] = await _ready(client, admin_token)
    key = _key()
    rid = (await _ok(await _post(client, h, [w], version, key=key)))["request_id"]
    confirmation = (await readiness(client, h))["confirmation"]["id"]
    await _ok(await client.post(f"{PHYSICAL}/confirmations/{confirmation}/revoke", headers=h, json={"reason": WHY}))
    assert (await readiness(client, h))["state"] == "BLOCKED"
    for call in (_post(client, h, [w], version, settled=False), _post(client, h, [w], version, key=key, settled=False),
                 _post_test(client, h, version), _resume(client, h, rid), _hand_over(client, h, rid)):
        await _code(call, 409, "tag_print_physical_unconfirmed")
    await _ok(await _report(client, h, rid, "not_printed", reason=WHY))             # an answer is always possible
    await confirm_p0(client, h)
    await accept_p6_for_tests()


def _user(*codes, uid=1):
    return SimpleNamespace(id=uid, effective_permission_codes=set(codes))


async def test_who_may_report():
    from app.modules.tag_print import outcomes
    rec = SimpleNamespace(user_id=1)
    assert outcomes._may_report(_user(PRINT), rec) and outcomes._may_report(_user(REPRINT, uid=2), rec)
    assert outcomes._may_report(_user("*", uid=2), rec) and not outcomes._may_report(_user(PRINT, LOG, uid=2), rec)

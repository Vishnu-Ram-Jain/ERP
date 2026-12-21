"""Real tags without the P6 printer acceptance (owner decision 2026-12-21): the default of ``tag_print_require_p6``.

Only the acceptance and its pilot are left out. Confirmed measurements, the current version, a valid layout, text
that fits, permissions, the recorded outcome and the history stay. The P6 gate itself is tested, switched on, in
``test_tag_print_physical_gate.py``, ``test_tag_print_p6_acceptance.py`` and ``test_tag_print_outcomes.py``.
"""
import pytest

from app.core.config import Settings, settings
from app.modules.tag_print import p6_rules
from tests._tag_physical import name_the_owner, readiness, synthetic_metrics
from tests.test_purchase_transaction_type import _h
from tests.test_tag_print_p6_acceptance import _desk, _restore_printer  # noqa: F401  (autouse fixture)
from tests.test_tag_print_physical_gate import _links, _prepare
from tests.test_tag_print_outcomes import _hand_over, _report
from tests.test_tag_print_requests import URL, _counts, _key, _log_rows, _ok, _post, _post_test, _weight, settle
from tests.test_tagging_hardening import _employee

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
async def _clean():
    await settle()
    with synthetic_metrics():
        yield
    await settle()


async def test_real_tags_print_after_p0_alone_and_claim_no_acceptance(client, admin_token):
    assert Settings.model_fields["tag_print_require_p6"].default is False and settings.tag_print_require_p6 is False
    h = _h(admin_token)
    version = await _prepare(client, h, confirm=False)
    [w] = await _weight(client, h)
    before = await _counts()
    ready = await readiness(client, h)
    assert (ready["state"], [b["code"] for b in ready["blockers"]]) == ("BLOCKED", ["tag_print_physical_unconfirmed"])
    for r in (await _post(client, h, [w], version), await _post_test(client, h, version)):     # P0 is still needed
        assert (r.status_code, r.json()["code"]) == (409, "tag_print_physical_unconfirmed"), r.text
    assert await _counts() == before

    version = await _prepare(client, h)
    ready = await readiness(client, h)
    assert (ready["state"], ready["real_print_allowed"], ready["p6_required"], ready["blockers"]) == (
        "REAL_PRINT_ALLOWED", True, False, [])
    assert ready["acceptance"] is None and ready["pilot"] is None                # nothing pretends that P6 was passed
    prepared = await _ok(await client.get(f"{URL}/print-preview", headers=h, params={"product_ids": [w]}), 200)
    assert prepared["readiness"]["real_print_allowed"] and prepared["readiness"]["acceptance_scope"] is None

    key = _key()
    body = await _ok(await _post(client, h, [w], version, key=key, settled=False))
    assert body["test_only"] is False and body["pilot"] is False and (await _links(body["request_id"])).acceptance_id is None
    again = await _ok(await _post(client, h, [w], version, key=key, settled=False), 200)          # a lost answer: same request
    assert again["replayed"] and again["request_id"] == body["request_id"]
    await _ok(await _hand_over(client, h, body["request_id"]), 200)
    r = await _post(client, h, [w], version, settled=False)                     # what came out is still asked
    assert (r.status_code, r.json()["code"]) == (409, "print_outcome_unresolved"), r.text
    await _ok(await _report(client, h, body["request_id"], "printed"))
    second = await _ok(await _post(client, h, [w], version))
    assert second["labels"][0]["action"] == "reprint"
    assert await _log_rows(w) == [("print", body["request_id"]), ("reprint", second["request_id"])]


async def test_old_version_permission_and_text_that_does_not_fit_still_refuse(client, admin_token):
    h = _h(admin_token)
    version = await _prepare(client, h)
    [w] = await _weight(client, h)
    _uid, nobody = await _employee(client, h, ["tag_print_settings:manage"])
    before = await _counts()
    r = await _post(client, h, [w], version - 1)
    assert (r.status_code, r.json()["code"]) == (409, "config_version_stale")
    r = await _post(client, nobody, [w], version)
    assert r.status_code == 403
    with synthetic_metrics(5000):
        r = await _post(client, h, [w], version)
        assert r.json()["code"] == "label_content_overflow", r.text
    assert await _counts() == before


async def test_a_limited_acceptance_limits_nothing_until_p6_is_required(client, admin_token, monkeypatch):
    name_the_owner(monkeypatch)
    d = await _desk(client, admin_token)
    many = await _weight(client, d.h, p6_rules.PILOT_LABELS + 1)
    key = _key()
    body = await _ok(await d.print(many[:1], key=key, settled=False))
    acceptance = (await d.accepted())["id"]
    r = await _ok(await d.print(many[1:]))                                      # 20 labels, not counted as a pilot
    assert r["pilot"] is False and (await _links(r["request_id"])).acceptance_id is None
    await _ok(await d.print(many[1:3]))                                         # nor does the database limit them

    monkeypatch.setattr(settings, "tag_print_require_p6", True)                 # the whole gate is back
    ready = await readiness(client, d.h)
    assert (ready["p6_required"], ready["acceptance"]["id"], ready["pilot"]["requested"]) == (True, acceptance, 0)
    r = await d.print(many, settled=False)
    assert (r.status_code, r.json()["code"]) == (409, "pilot_verification_pending"), r.text
    # A request made without an acceptance cannot be sent or opened under the required gate
    for r in (await d.print(many[:1], key=key, settled=False), await _hand_over(client, d.h, body["request_id"])):
        assert (r.status_code, r.json()["code"]) == (409, "tag_print_physical_unaccepted"), r.text

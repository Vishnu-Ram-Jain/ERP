"""P5 increment 1: the V2 physical readiness gate (P0 V2 design r11 sections 14-16).

Three states, derived on the server after the guard: BLOCKED (no valid configuration or no
valid P0), TEST_ONLY_ALLOWED (P0 valid, layout fits) and REAL_PRINT_ALLOWED (also a P6 acceptance
for the current F2). Every print path shares the gate: real labels, TEST ONLY labels and replays.

All geometry here is ARBITRARY test data (``tests._tag_physical``), not the shop's P0
measurements; P6 acceptances are test fixtures inserted into this throw-away test database (no P6
endpoint exists in increment 1); content fit runs on SYNTHETIC metrics. Nothing here is evidence of
physical printing.
"""
import json

import pytest
from sqlalchemy import select, text

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.audit.models import AuditLog
from app.rbac.models import Role, User
from app.modules.tag_print import catalog, physical, printing, renderer, service
from app.modules.tag_print.models import TagPrintConfigVersion, TagPrintRequest
from app.modules.tag_print.owner import OwnerProof
from app.modules.tag_print.physical_models import (
    TagPrintPhysicalConfirmation, TagPrintPhysicalRevocation, TagPrintRequestPhysical,
)
from tests._tag_physical import (
    ENV, MEASURED, TILE, accept_p6_for_tests, confirm_p0, m, readiness, synthetic_metrics,
)
from tests.test_purchase_transaction_type import _h
from tests.test_tag_print_config import _admin_id, _fields, _get, _put, _save
from tests.test_tag_print_requests import URL, _configure, _counts, _key, _ok, _post, _post_test, _weight
from tests.test_tagging_hardening import _employee

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("p6_required")]


@pytest.fixture(autouse=True)
def _synthetic_font_metrics():
    with synthetic_metrics():
        yield


_UNIQUE = iter(range(1, 400))


async def _prepare(client, h, *, confirm=True, accept=False) -> int:
    """A fresh measured version (arbitrary test geometry, unique per call so that no earlier test's
    P0 applies: P0 belongs to the values, not to a version) and, optionally, P0 / a P6 fixture."""
    offset = round(2 + next(_UNIQUE) / 100, 2)
    version = await _configure(client, h, measured=False)          # a new version, nothing confirmed yet
    def measured(cfg):
        cfg["template"] = catalog.default_template()               # no layout left over from another test
        MEASURED(cfg)
        TILE(cfg)
        cfg["physical"]["geometry"]["body_offset_x_mm"] = m(offset)
    version = (await _save(client, h, measured))["version"]
    if confirm:
        await confirm_p0(client, h)
    if accept:
        await accept_p6_for_tests()
    return version


async def _links(request_id: int) -> TagPrintRequestPhysical | None:
    async with AsyncSessionLocal() as s:
        return await s.get(TagPrintRequestPhysical, request_id)


async def _generation() -> int:
    async with AsyncSessionLocal() as s:
        return (await s.execute(text("SELECT state_generation FROM tag_print_physical_guard"))).scalar_one()


# --- the three states ----------------------------------------------------------------------------

async def test_unmeasured_configuration_is_blocked_while_editing_and_preview_work(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h, measured=False)
    ready = await readiness(client, h)
    assert (ready["state"], ready["configured"], ready["not_configured_reason"]) == ("BLOCKED", False,
                                                                                    "measurements_missing")
    assert ready["missing_fields"] and ready["test_only_allowed"] is False and ready["real_print_allowed"] is False
    [w] = await _weight(client, h)
    before = await _counts()
    for r in (await _post_test(client, h, version), await _post(client, h, [w], version)):
        assert r.status_code == 409 and r.json()["code"] == "tag_print_not_configured", r.text
        assert r.json()["details"]["reason"] == "measurements_missing"
    assert await _counts() == before
    assert (await client.get("/api/tag-print/config", headers=h)).status_code == 200            # editing
    assert (await client.get(f"{URL}/preview", headers=h, params={"product_id": w})).status_code == 200


async def test_blocked_then_test_only_then_real_print(client, admin_token):
    h = _h(admin_token)
    version = await _prepare(client, h, confirm=False)
    [w] = await _weight(client, h)
    before = await _counts()
    ready = await readiness(client, h)
    assert ready["state"] == "BLOCKED" and [b["code"] for b in ready["blockers"]] == [
        "tag_print_physical_unconfirmed", "tag_print_physical_unaccepted"]
    for r in (await _post_test(client, h, version), await _post(client, h, [w], version)):
        assert r.status_code == 409 and r.json()["code"] == "tag_print_physical_unconfirmed", r.text
    assert await _counts() == before

    await confirm_p0(client, h)                                                  # P0 -> TEST ONLY
    ready = await readiness(client, h)
    assert ready["state"] == "TEST_ONLY_ALLOWED" and ready["test_only_allowed"] and not ready["real_print_allowed"]
    t = await _ok(await _post_test(client, h, version))
    link = await _links(t["request_id"])
    assert link.acceptance_id is None and link.confirmation_id == ready["confirmation"]["id"]
    assert (link.f1e, link.f2, link.config_version) == (ready["f1e"], ready["f2"], version)
    r = await _post(client, h, [w], version)
    assert r.status_code == 409 and r.json()["code"] == "tag_print_physical_unaccepted", r.text

    acc = await accept_p6_for_tests()                                             # P6 (test fixture) -> REAL
    ready = await readiness(client, h)
    assert ready["state"] == "REAL_PRINT_ALLOWED" and ready["acceptance"]["id"] == acc
    body = await _ok(await _post(client, h, [w], version))
    assert body["renderer_version"] == renderer.LABEL_RENDERER_VERSION
    link = await _links(body["request_id"])
    assert link.acceptance_id == acc and link.lineage_id == ready["lineage_id"]


async def test_schema_1_latest_is_blocked_read_as_a_v2_draft_and_can_never_be_confirmed(client, admin_token):
    h = _h(admin_token)
    await _prepare(client, h, accept=True)
    v1 = catalog.default_config()
    v1["schema"] = 1
    v1["physical"] = {"label_width_mm": 60.0, "label_height_mm": 30.0, "flag_split_mm": 30.0, "gap_mm": 3.0,
                      "offset_x_mm": 0.5, "offset_y_mm": 0.0}
    async with AsyncSessionLocal() as s:                                   # a historical schema-1 version
        latest = await service.latest_row(s)
        s.add(TagPrintConfigVersion(version=latest.version + 1, base_version=latest.version, config_schema=1,
                                    config=v1, config_sha256=catalog.sha256(v1), saved_by_user_id=await _admin_id()))
        await s.commit()
    one = (await client.get(f"/api/tag-print/config/versions/{latest.version + 1}", headers=h)).json()
    assert one["config"] == v1 and one["config_sha256"] == catalog.sha256(v1)        # history read exactly
    cur = await _get(client, h)
    assert (cur["config_schema"], cur["upgraded_from_schema"]) == (2, 1)
    assert cur["legacy_physical_v1"] == v1["physical"]
    g = cur["config"]["physical"]["geometry"]
    assert g["gap_mm"]["status"] == "unconfirmed" and g["gap_mm"]["value_mm"] == 3.0       # never assumed measured
    assert cur["config"]["physical"]["printer"]["offset_x_mm"] == 0.5
    ready = await readiness(client, h)
    assert (ready["state"], ready["not_configured_reason"]) == ("BLOCKED", "schema_1")
    r = await client.post(f"{URL}/physical/confirmations", headers=h, json={
        "config_version": latest.version + 1, "f1e": "0" * 64, "basis": "measured",
        "acknowledgement": physical.ACK_MEASURED})
    assert r.status_code == 422 and r.json()["code"] == "config_schema_outdated", r.text
    r = await _put(client, h, v1, latest.version + 1)                                    # schema 1 cannot be saved
    assert r.status_code == 422 and r.json()["code"] == "config_schema_outdated", r.text
    r = await _post_test(client, h, latest.version + 1)
    assert r.status_code == 409 and r.json()["details"]["reason"] == "schema_1"
    # The page can always save: the V2 draft, unchanged, is accepted and stored as schema 2.
    saved = (await _ok(await _put(client, h, cur["config"], latest.version + 1), 200))
    assert (saved["version"], saved["config_schema"], saved["upgraded_from_schema"]) == (latest.version + 2, 2, None)
    assert saved["config"]["physical"]["geometry"]["gap_mm"]["status"] == "unconfirmed"
    assert (await readiness(client, h))["not_configured_reason"] == "measurements_missing"     # still BLOCKED


# --- invalidation ----------------------------------------------------------------------------------

async def test_an_unrelated_save_keeps_p0_and_p6(client, admin_token):
    h = _h(admin_token)
    await _prepare(client, h, accept=True)
    before = await readiness(client, h)
    saved = await _save(client, h, lambda c: c["shop"].update(shop_code="NEWSHOP"))
    after = await readiness(client, h)
    assert after["config_version"] == saved["version"] != before["config_version"]
    assert (after["state"], after["f1e"], after["f2"]) == ("REAL_PRINT_ALLOWED", before["f1e"], before["f2"])
    assert after["confirmation"]["id"] == before["confirmation"]["id"]
    assert after["acceptance"]["id"] == before["acceptance"]["id"]


async def test_a_layout_change_ends_p6_but_keeps_p0_and_is_audited(client, admin_token):
    h = _h(admin_token)
    version = await _prepare(client, h, accept=True)
    [w] = await _weight(client, h)
    k = _key()
    first = await _ok(await _post(client, h, [w], version, key=k))
    before = await readiness(client, h)
    saved = await _save(client, h, lambda c: _fields(c)["tag_number"].update(size_pt=8.0))
    after = await readiness(client, h)
    assert after["state"] == "TEST_ONLY_ALLOWED" and after["f1e"] == before["f1e"] and after["f2"] != before["f2"]
    assert after["confirmation"]["id"] == before["confirmation"]["id"] and after["acceptance"] is None
    async with AsyncSessionLocal() as s:
        audit = (await s.execute(select(AuditLog).where(AuditLog.action == "tag_print_physical.invalidated",
                                                        AuditLog.entity_id == saved["version"]))).scalar_one()
    assert audit.after["invalidated"] == ["p6"]
    count = await _counts()
    r = await _post(client, h, [w], saved["version"], key=_key())
    assert r.status_code == 409 and r.json()["code"] == "tag_print_physical_unaccepted"
    r = await _post(client, h, [w], version, key=k)                         # replay of the earlier request
    assert r.status_code == 409 and r.json()["code"] == "print_request_layout_stale", r.text
    assert r.json()["details"] == {"reason": "layout_changed", "request_id": first["request_id"]}
    assert await _counts() == count


async def test_a_geometry_change_ends_p0(client, admin_token):
    h = _h(admin_token)
    await _prepare(client, h, accept=True)
    saved = await _save(client, h, lambda c: c["physical"]["geometry"].update(gap_mm=m(3.5), pitch_mm=m(21.5)))
    ready = await readiness(client, h)
    assert ready["state"] == "BLOCKED" and ready["confirmation"] is None and ready["acceptance"] is None
    r = await _post_test(client, h, saved["version"])
    assert r.status_code == 409 and r.json()["code"] == "tag_print_physical_unconfirmed"


async def test_revocation_blocks_at_once_and_replays_are_refused(client, admin_token):
    h = _h(admin_token)
    version = await _prepare(client, h, accept=True)
    [w] = await _weight(client, h)
    k, kt = _key(), _key()
    first = await _ok(await _post(client, h, [w], version, key=k))
    await _ok(await _post_test(client, h, version, key=kt))
    assert (await _ok(await _post(client, h, [w], version, key=k), 200))["request_id"] == first["request_id"]
    ready = await readiness(client, h)
    cid, lineage = ready["confirmation"]["id"], ready["lineage_id"]

    r = await client.post(f"{URL}/physical/confirmations/{cid}/revoke", headers=h, json={"reason": "short"})
    assert r.status_code == 422 and r.json()["code"] == "reason_required"
    r = await client.post(f"{URL}/physical/confirmations/{cid}/revoke", headers=h,
                          json={"reason": "Wrong tag stock measured"})
    assert r.status_code == 201, r.text
    r = await client.post(f"{URL}/physical/confirmations/{cid}/revoke", headers=h,
                          json={"reason": "Wrong tag stock measured"})
    assert r.status_code == 409 and r.json()["code"] == "already_revoked"
    assert (await readiness(client, h))["state"] == "BLOCKED"

    count = await _counts()
    for r in (await _post(client, h, [w], version), await _post_test(client, h, version),
              await _post(client, h, [w], version, key=k), await _post_test(client, h, version, key=kt)):
        assert r.status_code == 409 and r.json()["code"] == "tag_print_physical_unconfirmed", r.text
    assert await _counts() == count

    again = await confirm_p0(client, h)                         # the same values: a NEW lineage, P6 not carried
    assert again["kind"] == "initial" and again["lineage_id"] != lineage
    ready = await readiness(client, h)
    assert ready["state"] == "TEST_ONLY_ALLOWED" and ready["acceptance"] is None
    for r in (await _post(client, h, [w], version, key=k), await _post_test(client, h, version, key=kt)):
        assert r.status_code == 409 and r.json()["code"] == "tag_print_physical_unconfirmed", r.text   # old lineage
    history = (await client.get(f"{URL}/physical/history", headers=h)).json()
    statuses = {c["id"]: c["status"] for c in history["confirmations"]}
    assert statuses[cid] == "revoked" and statuses[again["confirmation"]["id"]] == "head"


async def test_an_evidence_only_change_is_a_replacement_that_keeps_the_lineage_and_p6(client, admin_token):
    h = _h(admin_token)
    version = await _prepare(client, h, accept=True)
    [w] = await _weight(client, h)
    k = _key()
    first = await _ok(await _post(client, h, [w], version, key=k))
    before = await readiness(client, h)
    await _save(client, h, lambda c: c["physical"]["geometry"].update(gap_mm=m(3, instrument="vernier_calliper")))
    mid = await readiness(client, h)
    assert mid["f1v"] == before["f1v"] and mid["f2"] == before["f2"] and mid["f1e"] != before["f1e"]
    assert mid["state"] == "BLOCKED" and mid["confirmation"] is None                  # the new evidence needs P0
    rep = await confirm_p0(client, h)
    assert (rep["kind"], rep["lineage_id"], rep["p6_continues"]) == ("evidence_replacement", before["lineage_id"], True)
    assert rep["confirmation"]["replaces_confirmation_id"] == before["confirmation"]["id"]
    after = await readiness(client, h)
    assert after["state"] == "REAL_PRINT_ALLOWED" and after["acceptance"]["id"] == before["acceptance"]["id"]
    assert (await _ok(await _post(client, h, [w], version, key=k), 200))["request_id"] == first["request_id"]
    r = await client.post(f"{URL}/physical/confirmations/{before['confirmation']['id']}/revoke", headers=h,
                          json={"reason": "Trying to revoke a superseded row"})
    assert r.status_code == 409 and r.json()["code"] == "confirmation_superseded"


async def test_a_pre_v2_request_is_never_replayed_or_converted(client, admin_token):
    """A request recorded before P5 has no physical link: its replay is refused and nothing is
    recorded (it is never converted into a new physical request or duplicated)."""
    h = _h(admin_token)
    version = await _prepare(client, h, accept=True)
    [w] = await _weight(client, h)
    k = _key()
    req_hash = printing.fingerprint({"kind": printing.KIND_LABELS, "config_version": version, "product_ids": [w],
                                     "reason": None})
    async with AsyncSessionLocal() as s:
        row = (await s.execute(select(TagPrintConfigVersion).where(TagPrintConfigVersion.version == version))).scalar_one()
        old = TagPrintRequest(id=await printing._next_request_id(s), request_key=k, request_hash=req_hash, kind=printing.KIND_LABELS, config_version=version,
                              config_sha256=row.config_sha256, user_id=await _admin_id(), label_count=1,
                              response={"request_id": 0, "labels": []})
        s.add(old)
        await s.commit()
        old_id = old.id
    count = await _counts()
    r = await _post(client, h, [w], version, key=k)
    assert r.status_code == 409 and r.json()["code"] == "print_request_layout_stale", r.text
    assert r.json()["details"] == {"reason": "no_physical_fingerprint", "request_id": old_id}
    assert await _counts() == count and await _links(old_id) is None


# --- signals, fingerprints, validation ---------------------------------------------------------------

async def test_renderer_and_environment_signals_are_required(client, admin_token):
    h = _h(admin_token)
    version = await _prepare(client, h, accept=True)
    [w] = await _weight(client, h)
    count = await _counts()
    body = {"config_version": version, "product_ids": [w]}
    cases = [({physical.ENV_HEADER: ENV}, "renderer_version_required"),
             ({renderer.HEADER: "0", physical.ENV_HEADER: ENV}, "renderer_version_mismatch"),
             ({renderer.HEADER: str(renderer.LABEL_RENDERER_VERSION)}, "print_environment_unsupported"),
             ({renderer.HEADER: str(renderer.LABEL_RENDERER_VERSION), physical.ENV_HEADER: "not json"}, "print_environment_unsupported"),
             ({renderer.HEADER: str(renderer.LABEL_RENDERER_VERSION), physical.ENV_HEADER: json.dumps({"brands": [{"brand": "Firefox"}],
                                                                       "mobile": False})},
              "print_environment_unsupported"),
             ({renderer.HEADER: str(renderer.LABEL_RENDERER_VERSION), physical.ENV_HEADER: json.dumps({"brands": [{"brand": "Google Chrome"}],
                                                                       "mobile": True})},
              "print_environment_unsupported")]
    for headers, code in cases:
        for path, payload in ((f"{URL}/requests", body), (f"{URL}/requests/test", {"config_version": version})):
            r = await client.post(path, headers={**h, **headers, "Idempotency-Key": _key()}, json=payload)
            assert r.status_code == 409 and r.json()["code"] == code, (headers, path, r.text)
    edge = json.dumps({"brands": [{"brand": "Microsoft Edge"}], "mobile": False})
    assert await _counts() == count
    await _ok(await client.post(f"{URL}/requests/test", json={"config_version": version},
                                headers={**h, renderer.HEADER: str(renderer.LABEL_RENDERER_VERSION), physical.ENV_HEADER: edge,
                                         "Idempotency-Key": _key()}))


async def test_confirmation_rules(client, admin_token):
    h = _h(admin_token)
    version = await _prepare(client, h, confirm=False)
    ready = await readiness(client, h)
    good = {"config_version": version, "f1e": ready["f1e"], "basis": "measured",
            "acknowledgement": physical.ACK_MEASURED}

    async def post(**over):
        return await client.post(f"{URL}/physical/confirmations", headers=h, json={**good, **over})
    for over, status, code in (
            ({"f1e": "f" * 64}, 409, "physical_fingerprint_mismatch"),            # a client F1e is never proof
            ({"config_version": version - 1}, 409, "config_version_stale"),
            ({"acknowledgement": "ok"}, 422, "acknowledgement_required"),
            ({"basis": "guess"}, 422, None),                                     # refused by the request model
            ({"basis": "owner_baseline", "decision_ref": "D8",
              "acknowledgement": physical.ACK_OWNER_BASELINE}, 422, "physical_basis_invalid"),   # nothing estimated
            ({"decision_ref": "D8"}, 422, "physical_basis_invalid")):
        r = await post(**over)
        assert (r.status_code, r.json().get("code")) == (status, code), (over, r.text)
    assert (await readiness(client, h))["confirmation"] is None
    r = await post()
    assert r.status_code == 201 and r.json()["created"] is True and r.json()["kind"] == "initial"
    r = await post()                                                     # the same F1e again: a no-op
    assert r.status_code == 200 and r.json()["created"] is False
    assert r.json()["confirmation"]["id"] == (await readiness(client, h))["confirmation"]["id"]

    await _save(client, h, lambda c: c["physical"]["geometry"].update(                # an estimate
        gap_mm=m(3, status="estimated", instrument="photo_estimate")))
    ready = await readiness(client, h)
    r = await post(config_version=ready["config_version"], f1e=ready["f1e"])
    assert r.status_code == 422 and r.json()["code"] == "estimate_requires_owner_baseline"
    r = await post(config_version=ready["config_version"], f1e=ready["f1e"], basis="owner_baseline",
                   decision_ref="D8", acknowledgement=physical.ACK_OWNER_BASELINE)
    assert r.status_code == 422 and r.json()["code"] == "estimate_not_owner_approved"   # not a D8 value
    assert r.json()["details"]["fields"] == ["gap_mm"]

    await _save(client, h, lambda c: c["physical"]["geometry"].update(
        gap_mm={"value_mm": 3, "unit": "mm", "status": "unconfirmed"}))
    ready = await readiness(client, h)
    r = await post(config_version=ready["config_version"], f1e=ready["f1e"])
    assert r.status_code == 422 and r.json()["code"] == "unconfirmed_measurement"


async def test_a_geometry_inconsistency_blocks_confirmation(client, admin_token):
    h = _h(admin_token)
    await _prepare(client, h, confirm=False)
    saved = await _save(client, h, lambda c: c["physical"]["geometry"].update(pitch_mm=m(25)))   # 18 + 3 != 25
    assert "pitch_mismatch" in [w["code"] for w in saved["warnings"]]                   # a warning when saved
    ready = await readiness(client, h)
    r = await client.post(f"{URL}/physical/confirmations", headers=h, json={
        "config_version": ready["config_version"], "f1e": ready["f1e"], "basis": "measured",
        "acknowledgement": physical.ACK_MEASURED})
    assert r.status_code == 422 and r.json()["code"] == "physical_geometry_inconsistent", r.text


async def test_a_layout_that_does_not_fit_blocks_test_only_printing(client, admin_token):
    h = _h(admin_token)
    await _prepare(client, h)
    saved = await _save(client, h, lambda c: _fields(c)["mrp"].update(flag="right", x=3.0, y=0.0, w=94.0, h=24.0))
    ready = await readiness(client, h)                                   # MRP now overlaps the Tag Number
    assert ready["state"] == "BLOCKED" and ready["confirmation"] is not None
    assert {i["issue"] for i in ready["blockers"] if i["code"] == "tag_print_layout_invalid"} == {"fields_overlap"}
    r = await _post_test(client, h, saved["version"])
    assert r.status_code == 409 and r.json()["code"] == "tag_print_layout_invalid", r.text


async def test_content_fit_fails_closed_without_font_metrics(client, admin_token):
    h = _h(admin_token)
    version = await _prepare(client, h)
    fonts, metrics = renderer.MANIFEST["fonts"], dict(renderer.METRICS)
    renderer.MANIFEST["fonts"], _ = [], renderer.METRICS.clear()
    try:
        count = await _counts()
        r = await _post_test(client, h, version)
        assert r.status_code == 422 and r.json()["code"] == "label_font_unavailable", r.text
        assert r.json()["details"]["text_fit_validated"] is False
        assert await _counts() == count
        assert (await readiness(client, h))["renderer"]["text_fit_validated"] is False
    finally:
        renderer.MANIFEST["fonts"] = fonts
        renderer.METRICS.update(metrics)


async def test_overflowing_content_is_refused_for_the_whole_batch(client, admin_token):
    h = _h(admin_token)
    version = await _prepare(client, h, accept=True)
    [a, b] = await _weight(client, h, 2)
    count = await _counts()
    with synthetic_metrics(advance=2000):                                  # absurdly wide synthetic glyphs
        r = await _post(client, h, [a, b], version)
    assert r.status_code == 422 and r.json()["code"] == "label_content_overflow", r.text
    assert {f["product_id"] for f in r.json()["details"]["failures"]} == {a, b}
    assert await _counts() == count


# --- permissions and owner authority ---------------------------------------------------------------

async def test_physical_permissions(client, admin_token):
    h = _h(admin_token)
    version = await _prepare(client, h, confirm=False)
    ready = await readiness(client, h)
    body = {"config_version": version, "f1e": ready["f1e"], "basis": "measured", "acknowledgement": physical.ACK_MEASURED}
    _uid, none = await _employee(client, h, [])
    _uid, printer = await _employee(client, h, ["tag_print:print"])
    _uid, logr = await _employee(client, h, ["tag_print_log:read"])
    _uid, acceptor = await _employee(client, h, ["tag_print_physical:accept"])
    uid, confirmer = await _employee(client, h, ["tag_print_physical:confirm"])
    for eh in (none, printer, logr, acceptor):
        r = await client.post(f"{URL}/physical/confirmations", headers=eh, json=body)
        assert r.status_code == 403, r.text
    assert (await client.get(f"{URL}/physical/readiness", headers=none)).status_code == 403
    assert (await client.get(f"{URL}/physical/readiness", headers=printer)).status_code == 200
    assert (await client.get(f"{URL}/physical/history", headers=printer)).status_code == 403
    assert (await client.get(f"{URL}/physical/history", headers=logr)).status_code == 200
    r = await client.post(f"{URL}/physical/confirmations", headers=confirmer, json=body)
    assert r.status_code == 201 and r.json()["confirmation"]["confirmed_by_user_id"] == uid, r.text


async def test_owner_authority_needs_exactly_one_active_admin_and_the_owner_passphrase():
    async with AsyncSessionLocal() as s:
        admin = (await s.execute(select(User).where(User.username == settings.seed_admin_username))).scalar_one()
        assert await physical.active_admin_count(s) == 1
        await physical.require_sole_admin(s, admin)
        proof = OwnerProof(user_id=admin.id, key_id="test")
        await physical.require_owner_authority(s, admin, proof)
        for none in (None, OwnerProof(user_id=admin.id + 1, key_id="test")):   # the only Admin is not enough
            with pytest.raises(physical.OwnerVerificationRequired):
                await physical.require_owner_authority(s, admin, none)
        emp = (await s.execute(select(User).join(Role, Role.id == User.role_id)
                               .where(Role.is_superuser.is_(False)).limit(1))).scalar_one_or_none()
        if emp is not None:
            with pytest.raises(physical.OwnerAuthorityRequired):
                await physical.require_owner_authority(s, emp, proof)
        s.add(User(username="second_admin_tmp", full_name="Second Admin", password_hash="x", role_id=admin.role_id,
                   is_active=True))
        await s.flush()                                                        # never committed
        assert await physical.active_admin_count(s) == 2
        with pytest.raises(physical.OwnerAuthorityAmbiguous) as exc:
            await physical.require_owner_authority(s, admin, proof)
        assert exc.value.details == {"active_admins": 2}
        await s.rollback()
        assert await physical.active_admin_count(s) == 1


# --- atomicity and database backstops ----------------------------------------------------------------

async def test_a_failure_after_the_request_row_records_nothing(client, admin_token, monkeypatch):
    h = _h(admin_token)
    version = await _prepare(client, h, accept=True)
    [w] = await _weight(client, h)
    count = await _counts()

    def broken(*a, **kw):
        raise RuntimeError("simulated failure while linking")
    monkeypatch.setattr(physical, "link_row", broken)
    k = _key()
    with pytest.raises(RuntimeError):
        await _post(client, h, [w], version, key=k)
    monkeypatch.undo()
    assert await _counts() == count
    await _ok(await _post(client, h, [w], version, key=k))                   # the key stayed unused


async def test_backstops_refuse_a_stale_or_revoked_link():
    async with AsyncSessionLocal() as s:
        req = (await s.execute(select(TagPrintRequest).order_by(TagPrintRequest.id.desc()).limit(1))).scalar_one()
        conf = (await s.execute(select(TagPrintPhysicalConfirmation).order_by(
            TagPrintPhysicalConfirmation.id.desc()).limit(1))).scalar_one()
        gen = (await s.execute(text("SELECT state_generation FROM tag_print_physical_guard"))).scalar_one()
        base = dict(f1v="v", f1e="e", f2="f", config_version=req.config_version, layout_sha256="l",
                    renderer_version=1, confirmation_id=conf.id, lineage_id=conf.lineage_id)
        req_ids = [r for r in (await s.execute(select(TagPrintRequest.id))).scalars()]
        linked = set((await s.execute(select(TagPrintRequestPhysical.request_id))).scalars())
        free = next((i for i in req_ids if i not in linked), None)
        if free is None:
            pytest.skip("no unlinked request row in this database")
        s.add(TagPrintRequestPhysical(request_id=free, guard_generation=gen + 7, **base))
        with pytest.raises(Exception, match="generation changed"):
            await s.flush()
        await s.rollback()
        revoked = (await s.execute(select(TagPrintPhysicalRevocation.confirmation_id)
                                   .where(TagPrintPhysicalRevocation.confirmation_id.is_not(None)).limit(1))).scalar()
        if revoked is not None:
            lin = (await s.get(TagPrintPhysicalConfirmation, revoked)).lineage_id
            s.add(TagPrintRequestPhysical(request_id=free, guard_generation=gen,
                                          **{**base, "confirmation_id": revoked, "lineage_id": lin}))
            with pytest.raises(Exception, match="lineage is revoked"):
                await s.flush()
            await s.rollback()


async def test_readiness_reports_owner_authority_and_no_unvalidated_text_fit_claim(client, admin_token):
    h = _h(admin_token)
    ready = await readiness(client, h)
    assert ready["owner_authority"] == {"active_admins": 1, "unambiguous": True, "identity_configured": False,
                                        "you_are_owner": False}                  # nobody is named by default
    assert ready["environment_status"]["version_change_policy"] == "O-10 open"
    assert ready["acknowledgements"] == {"measured": physical.ACK_MEASURED, "owner_baseline": physical.ACK_OWNER_BASELINE}

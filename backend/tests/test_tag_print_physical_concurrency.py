"""P5 increment 1: the physical guard (owner clarification 1, 2026-12-17).

* Locking and invalidation are separate: a print or replay takes the guard WITHOUT advancing the
  generation, so prints never invalidate P0, P6, other prints or replays.
* Every readiness-changing write takes the guard first and advances the generation; it is
  serialised with printing in both directions (lock order: guard, then purchases, then items).
* The guard is the FIRST statement of each print / readiness transaction.

On SQLite (the local runs) the guard is the database write lock; on PostgreSQL a row lock. The
PostgreSQL-only test is skipped locally and must be reported NOT_RUN until a PostgreSQL CI job
passes. Geometry and P6 acceptances are test fixtures (see ``tests._tag_physical``).
"""
import pytest
from sqlalchemy import event, text

from app.core.database import AsyncSessionLocal, engine
from app.modules.tag_print import catalog, physical
from app.modules.tag_print.physical_models import TagPrintRequestPhysical
from tests._tag_physical import MEASURED, TILE, accept_p6_for_tests, confirm_p0, m, readiness, synthetic_metrics
from tests.test_purchase_transaction_type import _h
from tests.test_tag_print_config import _fields, _save
from tests.test_tag_print_requests import (
    IS_POSTGRES, URL, Gate, _configure, _counts, _key, _ok, _post, _post_test, _weight,
)

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("p6_required")]

_UNIQUE = iter(range(1, 400))


@pytest.fixture(autouse=True)
def _synthetic_font_metrics():
    with synthetic_metrics():
        yield


async def _prepare(client, h, *, accept=True) -> int:
    """A version with a geometry no earlier test confirmed, P0 and (by default) a P6 test fixture."""
    await _configure(client, h, measured=False)
    offset = round(4 + next(_UNIQUE) / 100, 2)

    def measured(cfg):
        cfg["template"] = catalog.default_template()               # no layout left over from another test
        MEASURED(cfg)
        TILE(cfg)
        cfg["physical"]["geometry"]["body_offset_x_mm"] = m(offset)
    version = (await _save(client, h, measured))["version"]
    await confirm_p0(client, h)
    if accept:
        await accept_p6_for_tests()
    return version


async def _generation() -> int:
    async with AsyncSessionLocal() as s:
        return (await s.execute(text("SELECT state_generation FROM tag_print_physical_guard"))).scalar_one()


async def _link(request_id: int) -> TagPrintRequestPhysical:
    async with AsyncSessionLocal() as s:
        return await s.get(TagPrintRequestPhysical, request_id)


@pytest.fixture
def guard_gate(monkeypatch):
    """Pauses the first armed transaction right after it has taken the physical guard."""
    g = Gate()
    real = physical.acquire_guard

    async def acquire(session, *, bump):
        generation = await real(session, bump=bump)
        await g.pause()
        return generation
    monkeypatch.setattr(physical, "acquire_guard", acquire)
    return g


# --- prints never invalidate ----------------------------------------------------------------------

async def test_consecutive_prints_share_one_acceptance_and_never_advance_the_generation(client, admin_token):
    h = _h(admin_token)
    version = await _prepare(client, h)
    [a, b, c] = await _weight(client, h, 3)
    ready = await readiness(client, h)
    g0 = await _generation()
    first = await _ok(await _post(client, h, [a], version))
    second = await _ok(await _post(client, h, [b], version))
    test = await _ok(await _post_test(client, h, version))
    third = await _ok(await _post(client, h, [c, a], version))                 # c first print, a reprint
    assert await _generation() == g0                                            # no print bumped it
    links = [await _link(x["request_id"]) for x in (first, second, third)]
    assert {lk.acceptance_id for lk in links} == {ready["acceptance"]["id"]}
    assert {lk.guard_generation for lk in links} | {(await _link(test["request_id"])).guard_generation} == {g0}
    after = await readiness(client, h)
    assert (after["state"], after["acceptance"]["id"], after["confirmation"]["id"]) == (
        "REAL_PRINT_ALLOWED", ready["acceptance"]["id"], ready["confirmation"]["id"])


async def test_an_earlier_key_replays_after_unrelated_prints(client, admin_token):
    h = _h(admin_token)
    version = await _prepare(client, h)
    [a, b, c] = await _weight(client, h, 3)
    k, kt = _key(), _key()
    first = await _ok(await _post(client, h, [a], version, key=k))
    test = await _ok(await _post_test(client, h, version, key=kt))
    for item in (b, c):
        await _ok(await _post(client, h, [item], version))
    await _ok(await _post_test(client, h, version))
    count = await _counts()
    again = await _ok(await _post(client, h, [a], version, key=k), 200)
    assert again["request_id"] == first["request_id"] and again["labels"] == first["labels"]
    assert (await _ok(await _post_test(client, h, version, key=kt), 200))["request_id"] == test["request_id"]
    assert await _counts() == count                                             # replays record nothing


async def test_a_save_that_keeps_readiness_does_not_disturb_replays(client, admin_token):
    """The generation advances on every save, but validity depends on fingerprints only: a Shop
    Code change keeps P0, P6 and the earlier request replayable."""
    h = _h(admin_token)
    version = await _prepare(client, h)
    [a] = await _weight(client, h)
    k = _key()
    first = await _ok(await _post(client, h, [a], version, key=k))
    g0 = await _generation()
    await _save(client, h, lambda cfg: cfg["shop"].update(shop_code="GEN"))
    assert await _generation() == g0 + 1
    assert (await _ok(await _post(client, h, [a], version, key=k), 200))["request_id"] == first["request_id"]


async def test_a_genuine_readiness_change_still_invalidates(client, admin_token):
    h = _h(admin_token)
    version = await _prepare(client, h)
    [a] = await _weight(client, h)
    k = _key()
    await _ok(await _post(client, h, [a], version, key=k))
    saved = await _save(client, h, lambda cfg: _fields(cfg)["mrp"].update(size_pt=7.0))      # F2 changes
    assert (await readiness(client, h))["state"] == "TEST_ONLY_ALLOWED"
    r = await _post(client, h, [a], version, key=k)
    assert r.status_code == 409 and r.json()["code"] == "print_request_layout_stale"
    r = await _post(client, h, [a], saved["version"])
    assert r.status_code == 409 and r.json()["code"] == "tag_print_physical_unaccepted"


# --- serialisation with readiness changes ------------------------------------------------------------

async def test_a_print_holding_the_guard_delays_a_revocation(client, admin_token, guard_gate):
    h = _h(admin_token)
    version = await _prepare(client, h)
    [a] = await _weight(client, h)
    cid = (await readiness(client, h))["confirmation"]["id"]
    rp, rr, early = await guard_gate.race(
        _post(client, h, [a], version),
        client.post(f"{URL}/physical/confirmations/{cid}/revoke", headers=h, json={"reason": "Revoked during a print"}))
    assert not early, "the revocation finished while the print held the guard"
    assert (rp.status_code, rr.status_code) == (201, 201), (rp.text, rr.text)
    assert (await _link(rp.json()["request_id"])).confirmation_id == cid          # accepted before the revocation
    assert (await readiness(client, h))["state"] == "BLOCKED"


async def test_a_revocation_holding_the_guard_delays_a_print_which_is_then_refused(client, admin_token, guard_gate):
    h = _h(admin_token)
    version = await _prepare(client, h)
    [a] = await _weight(client, h)
    cid = (await readiness(client, h))["confirmation"]["id"]
    count = await _counts()
    rr, rp, early = await guard_gate.race(
        client.post(f"{URL}/physical/confirmations/{cid}/revoke", headers=h, json={"reason": "Revoked before a print"}),
        _post(client, h, [a], version))
    assert not early, "the print finished while the revocation held the guard"
    assert rr.status_code == 201, rr.text
    assert rp.status_code == 409 and rp.json()["code"] == "tag_print_physical_unconfirmed", rp.text
    assert await _counts() == count


async def test_a_save_holding_the_guard_delays_a_print_which_then_sees_the_new_version(client, admin_token, guard_gate):
    h = _h(admin_token)
    version = await _prepare(client, h)
    [a] = await _weight(client, h)
    count = await _counts()
    rs, rp, early = await guard_gate.race(
        _save(client, h, lambda cfg: _fields(cfg)["mrp"].update(size_pt=7.5)), _post(client, h, [a], version))
    assert not early
    assert rs["version"] == version + 1
    assert rp.status_code == 409 and rp.json()["code"] == "config_version_stale", rp.text
    assert await _counts() == count


async def test_a_print_holding_the_guard_delays_a_save(client, admin_token, guard_gate):
    h = _h(admin_token)
    version = await _prepare(client, h)
    [a] = await _weight(client, h)
    rp, rs, early = await guard_gate.race(
        _post(client, h, [a], version), _save(client, h, lambda cfg: cfg["shop"].update(shop_code="AFTER")))
    assert not early
    assert rp.status_code == 201 and rs["version"] == version + 1, rp.text
    assert (await _link(rp.json()["request_id"])).config_version == version


# --- the guard is the first statement -----------------------------------------------------------------

def _first_guarded_statement(statements: list[str]) -> str:
    """The first statement touching any table the gate depends on (the auth lookup of the user is
    the only thing allowed before the guard)."""
    watched = ("tag_print", "products", "purchase", "audit_logs")
    return next(s for s in statements if any(w in s for w in watched))


@pytest.fixture
def captured():
    out: list[str] = []

    def before(conn, cursor, statement, parameters, context, executemany):
        out.append(" ".join(statement.split()))
    event.listen(engine.sync_engine, "before_cursor_execute", before)
    yield out
    event.remove(engine.sync_engine, "before_cursor_execute", before)


async def test_the_guard_is_the_first_statement_of_every_gated_transaction(client, admin_token, captured):
    h = _h(admin_token)
    version = await _prepare(client, h, accept=True)
    [a] = await _weight(client, h)
    ready = await readiness(client, h)

    async def first(call) -> str:
        captured.clear()
        r = await call
        assert r.status_code in (200, 201), r.text
        return _first_guarded_statement(captured)
    lock = "UPDATE tag_print_physical_guard SET state_generation=tag_print_physical_guard.state_generation WHERE"
    bump = "UPDATE tag_print_physical_guard SET state_generation=(tag_print_physical_guard.state_generation +"
    k = _key()
    assert (await first(_post(client, h, [a], version, key=k, settled=False))).startswith(lock)
    assert (await first(_post(client, h, [a], version, key=k, settled=False))).startswith(lock)    # the replay
    assert (await first(_post_test(client, h, version))).startswith(lock)
    cur = (await client.get("/api/tag-print/config", headers=h)).json()
    cfg = cur["config"]
    cfg["shop"]["shop_code"] = "FIRST"
    assert (await first(client.put("/api/tag-print/config", headers=h,
                                   json={"base_version": cur["version"], "config": cfg}))).startswith(bump)
    ready = await readiness(client, h)
    assert (await first(client.post(f"{URL}/physical/confirmations/{ready['confirmation']['id']}/revoke", headers=h,
                                    json={"reason": "First-statement check"}))).startswith(bump)
    ready = await readiness(client, h)
    assert (await first(client.post(f"{URL}/physical/confirmations", headers=h, json={
        "config_version": ready["config_version"], "f1e": ready["f1e"], "basis": "measured",
        "acknowledgement": physical.ACK_MEASURED}))).startswith(bump)


# --- PostgreSQL only -----------------------------------------------------------------------------------

@pytest.mark.skipif(not IS_POSTGRES, reason="NOT_RUN locally: PostgreSQL row-lock behaviour (set TEST_POSTGRES_URL)")
async def test_postgresql_guard_row_lock_blocks_a_second_writer():
    async with AsyncSessionLocal() as s1, AsyncSessionLocal() as s2:
        await physical.acquire_guard(s1, bump=False)
        await s2.execute(text("SET LOCAL lock_timeout = '300ms'"))
        with pytest.raises(Exception, match="(?i)lock"):
            await physical.acquire_guard(s2, bump=True)
        await s2.rollback()
        await s1.rollback()

"""One manual silver rate per day (99.9 purity); every other purity is calculated.

rate(99.9) = base rate exactly (never base x 0.999)
rate(p)    = base x p / 100, rounded half-up to the stored two decimals
"""
import asyncio
import datetime as dt
from decimal import ROUND_HALF_UP, Decimal

import pytest
from sqlalchemy import Date, bindparam, select, text

from app.audit.models import AuditLog
from app.common.dates import business_today
from app.core.database import AsyncSessionLocal
from app.modules.metal_rates import service as rate_service
from app.modules.metal_rates.models import DailyRate
from tests.test_purchase_lifecycle import _employee_token, _h, _posted

pytestmark = pytest.mark.asyncio

EXPECTED_AT_250 = {  # (group, purity) -> rate, for the seeded purities
    ("Silver", "99.9"): "250.00", ("Silver", "96.8"): "242.00", ("Silver", "92.5"): "231.25",
    ("Silver", "90"): "225.00", ("Silver", "80"): "200.00", ("Silver", "70"): "175.00",
    ("Silver", "65"): "162.50", ("Silver Articles", "90"): "225.00",
    ("Silver Articles", "85"): "212.50", ("Silver Articles", "80"): "200.00",
}


async def _save(client, h, day, base):
    return await client.put("/api/metal-rates/daily", headers=h,
                            json={"rate_date": day, "base_rate": base})


async def _rates(client, h, day):
    rows = (await client.get(f"/api/metal-rates/daily?date={day}", headers=h)).json()
    return {(r["group_name"], r["purity_label"]): r for r in rows}


async def _db_rows(day) -> list[dict]:
    async with AsyncSessionLocal() as s:
        return [dict(r) for r in (await s.execute(text(
            "SELECT * FROM daily_rates WHERE rate_date = :d ORDER BY purity_id").bindparams(bindparam("d", type_=Date)),
            {"d": dt.date.fromisoformat(str(day))})).mappings()]


async def _active_purity_count(client, h) -> int:
    groups = (await client.get("/api/metal-rates/groups", headers=h)).json()
    return sum(len(g["purities"]) for g in groups)


# ------------------------------------------------------------------ 1-6: the calculation
async def test_base_rate_250_calculates_every_configured_purity(client, admin_token):
    h = _h(admin_token)
    r = await _save(client, h, "2026-03-02", "250")
    assert r.status_code == 200, r.text
    rates = await _rates(client, h, "2026-03-02")
    got = {k: v["rate_per_gram"] for k, v in rates.items()}
    for key, want in EXPECTED_AT_250.items():
        assert got[key] == want, (key, got[key], want)
    assert rates[("Silver", "99.9")]["rate_per_gram"] == "250.00"   # exactly, not x 0.999
    # every active purity was processed, from the configuration (not a fixed list)
    assert len(rates) == await _active_purity_count(client, h)
    assert all(v["rate_per_gram"] is not None for v in rates.values())
    # only 99.9 is the entered rate; the rest are calculated
    assert {k for k, v in rates.items() if v["is_base"]} == {("Silver", "99.9")}
    # the extra rate columns follow the calculated rate (as they defaulted before)
    r90 = rates[("Silver", "90")]
    assert r90["online_rate"] == r90["exchange_rate"] == r90["cash_rate"] == "225.00"


async def test_calculated_rates_round_half_up_to_two_decimals(client, admin_token):
    h = _h(admin_token)
    assert (await _save(client, h, "2026-03-03", "95.37")).status_code == 200
    got = {k: v["rate_per_gram"] for k, v in (await _rates(client, h, "2026-03-03")).items()}
    assert got[("Silver", "99.9")] == "95.37"
    assert got[("Silver", "96.8")] == "92.32"   # 92.31816
    assert got[("Silver", "92.5")] == "88.22"   # 88.21725
    assert got[("Silver", "65")] == "61.99"     # 61.9905
    assert got[("Silver Articles", "85")] == "81.06"  # 81.0645
    assert (await _save(client, h, "2026-03-04", "250.10")).status_code == 200
    got = {k: v["rate_per_gram"] for k, v in (await _rates(client, h, "2026-03-04")).items()}
    assert got[("Silver", "65")] == "162.57"    # 162.565: a tie rounds UP


async def test_preview_matches_save_and_saves_nothing(client, admin_token):
    h = _h(admin_token)
    today = business_today().isoformat()
    before = await _db_rows(today)
    p = await client.post("/api/metal-rates/daily/preview", headers=h, json={"base_rate": "250.00"})
    assert p.status_code == 200, p.text
    preview = {(r["group_name"], r["purity_label"]): r["rate_per_gram"] for r in p.json()}
    for key, want in EXPECTED_AT_250.items():
        assert preview[key] == want
    assert await _db_rows(today) == before          # nothing written


# ------------------------------------------------------------------ 7: validation
@pytest.mark.parametrize("bad", [0, "0", "-1", "-0.01", "abc", "", "250.123", "NaN", "Infinity",
                                 None, "1000000000000000"])
async def test_invalid_base_rates_are_rejected(client, admin_token, bad):
    h = _h(admin_token)
    r = await _save(client, h, "2026-03-05", bad)
    assert r.status_code == 422, (bad, r.text)
    assert await _db_rows("2026-03-05") == []


async def test_missing_base_rate_is_rejected(client, admin_token):
    r = await client.put("/api/metal-rates/daily", headers=_h(admin_token), json={"rate_date": "2026-03-05"})
    assert r.status_code == 422
    assert await _db_rows("2026-03-05") == []


async def test_per_purity_manual_rates_are_no_longer_accepted(client, admin_token):
    h = _h(admin_token)
    r = await client.put("/api/metal-rates/daily", headers=h,
                         json={"rate_date": "2026-03-06", "rates": [{"purity_id": 1, "rate_per_gram": "99"}]})
    assert r.status_code == 422
    assert await _db_rows("2026-03-06") == []


# ------------------------------------------------------------------ 8: permissions
async def test_only_rate_managers_can_set_or_preview(client, admin_token):
    h = _h(admin_token)
    assert (await client.put("/api/metal-rates/daily",
                             json={"rate_date": "2026-03-07", "base_rate": "250"})).status_code == 401
    reader = {"Authorization": f"Bearer {await _employee_token(client, h, ['metal_rate:read'])}"}
    assert (await _save(client, reader, "2026-03-07", "250")).status_code == 403
    assert (await client.post("/api/metal-rates/daily/preview", headers=reader,
                              json={"base_rate": "250"})).status_code == 403
    assert (await client.get("/api/metal-rates/live", headers=reader)).status_code == 200
    assert await _db_rows("2026-03-07") == []
    manager = {"Authorization": f"Bearer {await _employee_token(client, h, ['metal_rate:manage'])}"}
    assert (await _save(client, manager, "2026-03-07", "250")).status_code == 200


# ------------------------------------------------------------------ 9: no duplicates
async def test_repeated_and_concurrent_saves_never_duplicate_rows(client, admin_token):
    h = _h(admin_token)
    n = await _active_purity_count(client, h)
    for base in ("250", "250", "260.50"):
        assert (await _save(client, h, "2026-03-08", base)).status_code == 200
    rows = await _db_rows("2026-03-08")
    assert len(rows) == n
    ids = [r["id"] for r in rows]
    assert [r["id"] for r in await _db_rows("2026-03-08")] == ids    # updated in place
    async with AsyncSessionLocal() as s:                               # one audit entry per save
        afters = (await s.execute(select(AuditLog.after).where(AuditLog.action == "set_base_rate"))).scalars()
        assert sum(1 for a in afters if (a or {}).get("date") == "2026-03-08") == 3


async def test_simultaneous_first_saves_are_serialised(client, admin_token, monkeypatch):
    """Two saves of a day that has no rates yet, forced to overlap: the first is paused
    after it has read the (empty) day; the second must wait for it rather than insert the
    same rows (which would fail on the unique constraint), then update them."""
    h = _h(admin_token)
    n = await _active_purity_count(client, h)
    day = "2026-03-13"
    holding, release, state = asyncio.Event(), asyncio.Event(), {"armed": True}
    orig = rate_service._rows_for_date

    async def gated(session, on_date):
        rows = await orig(session, on_date)
        if state["armed"] and on_date == dt.date.fromisoformat(day):
            state["armed"] = False
            holding.set()
            await release.wait()
        return rows

    monkeypatch.setattr(rate_service, "_rows_for_date", gated)
    first = asyncio.create_task(_save(client, h, day, "270"))
    await asyncio.wait_for(holding.wait(), 10)
    second = asyncio.create_task(_save(client, h, day, "280"))
    await asyncio.sleep(0.6)
    second_finished_early = second.done()
    release.set()
    r1, r2 = await asyncio.wait_for(asyncio.gather(first, second), 20)

    assert not second_finished_early, "the second save ran while the first held the day"
    assert (r1.status_code, r2.status_code) == (200, 200), (r1.text, r2.text)
    rows = await _db_rows(day)
    assert len(rows) == n                                          # no duplicates
    rates = await _rates(client, h, day)
    base = Decimal(rates[("Silver", "99.9")]["rate_per_gram"])
    assert base == Decimal("280.00")                               # last save wins, whole day
    for (_, label), row in rates.items():
        want = base if label == "99.9" else (base * Decimal(label) / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)
        assert Decimal(row["rate_per_gram"]) == want


# ------------------------------------------------------------------ 10: history untouched
async def test_updating_todays_rate_never_alters_history(client, admin_token):
    h = _h(admin_token)
    today = business_today().isoformat()
    past = "2026-03-09"
    assert (await _save(client, h, past, "240")).status_code == 200
    past_rows = await _db_rows(past)
    posted = await _posted(client, h)                      # a completed transaction
    async with AsyncSessionLocal() as s:
        purchase_before = dict((await s.execute(text("SELECT * FROM purchases WHERE id=:i"),
                                                {"i": posted["id"]})).mappings().one())
    for base in ("250", "275.25"):
        assert (await _save(client, h, today, base)).status_code == 200
    assert await _db_rows(past) == past_rows               # earlier day's rates unchanged
    async with AsyncSessionLocal() as s:
        purchase_after = dict((await s.execute(text("SELECT * FROM purchases WHERE id=:i"),
                                               {"i": posted["id"]})).mappings().one())
    assert purchase_after == purchase_before               # its rate snapshot unchanged


# ------------------------------------------------------------------ purity configuration changes
async def test_purity_added_or_changed_today_follows_todays_base_only(client, admin_token):
    h = _h(admin_token)
    today = business_today().isoformat()
    past = "2026-03-10"
    assert (await _save(client, h, past, "240")).status_code == 200
    assert (await _save(client, h, today, "250")).status_code == 200
    past_rows = await _db_rows(past)
    types = (await client.get("/api/product-types", headers=h)).json()
    silver = next(t["id"] for t in types if t["name"] == "Silver")
    pu = await client.post("/api/metal-rates/purities", headers=h,
                           json={"product_type_id": silver, "value": "75.5", "label": "75.5"})
    assert pu.status_code == 201, pu.text
    pid = pu.json()["id"]
    try:
        assert (await _rates(client, h, today))[("Silver", "75.5")]["rate_per_gram"] == "188.75"
        r = await client.put(f"/api/metal-rates/purities/{pid}", headers=h,
                             json={"product_type_id": silver, "value": "76", "label": "76", "is_active": True})
        assert r.status_code == 200, r.text
        assert (await _rates(client, h, today))[("Silver", "76")]["rate_per_gram"] == "190.00"
        assert await _db_rows(past) == past_rows           # earlier day untouched
    finally:
        await client.delete(f"/api/metal-rates/purities/{pid}", headers=h)


async def test_saving_requires_an_active_99_9_purity(client, admin_token):
    h = _h(admin_token)
    groups = (await client.get("/api/metal-rates/groups", headers=h)).json()
    silver = next(g for g in groups if g["name"] == "Silver")
    p999 = next(p for p in silver["purities"] if p["label"] == "99.9")
    body = {"product_type_id": silver["id"], "value": p999["value"], "label": p999["label"]}
    assert (await client.put(f"/api/metal-rates/purities/{p999['id']}", headers=h,
                             json={**body, "is_active": False})).status_code == 200
    try:
        r = await _save(client, h, "2026-03-11", "250")
        assert r.status_code == 422 and "99.9" in r.json()["message"], r.text
        assert await _db_rows("2026-03-11") == []
    finally:
        assert (await client.put(f"/api/metal-rates/purities/{p999['id']}", headers=h,
                                 json={**body, "is_active": True})).status_code == 200


# ------------------------------------------------------------------ 11: branches
async def test_rates_are_shared_by_all_branches_as_before(client, admin_token):
    """There is no branch dimension on daily rates (the header branch selector is
    display-only): one set of rates per date serves every branch. This pins that
    existing behaviour; per-branch rates would be a separate feature."""
    assert "branch_id" not in DailyRate.__table__.columns
    h = _h(admin_token)
    assert (await _save(client, h, "2026-03-12", "250")).status_code == 200
    rows = await _db_rows("2026-03-12")
    assert len({r["purity_id"] for r in rows}) == len(rows)    # exactly one row per purity


# ------------------------------------------------------------------ history, audit, business date
async def test_correcting_a_past_date_changes_only_that_date(client, admin_token):
    h = _h(admin_token)
    for day, base in (("2026-03-14", "240"), ("2026-03-15", "245"), ("2026-03-16", "250")):
        assert (await _save(client, h, day, base)).status_code == 200
    before_14, before_16 = await _db_rows("2026-03-14"), await _db_rows("2026-03-16")
    assert (await _save(client, h, "2026-03-15", "246.40")).status_code == 200   # correction
    assert await _db_rows("2026-03-14") == before_14 and await _db_rows("2026-03-16") == before_16
    corrected = await _rates(client, h, "2026-03-15")
    assert corrected[("Silver", "99.9")]["rate_per_gram"] == "246.40"
    assert corrected[("Silver", "92.5")]["rate_per_gram"] == "227.92"   # 227.92


async def test_every_successful_save_writes_one_complete_audit_record(client, admin_token):
    h = _h(admin_token)
    day = "2026-03-17"

    async def audits():
        async with AsyncSessionLocal() as s:
            rows = (await s.execute(select(AuditLog).where(AuditLog.action == "set_base_rate")
                                    .order_by(AuditLog.id))).scalars().all()
            return [a for a in rows if (a.after or {}).get("date") == day]

    assert (await _save(client, h, day, "250")).status_code == 200
    assert (await _save(client, h, day, "0")).status_code == 422          # rejected: no audit
    assert (await _save(client, h, day, "260")).status_code == 200
    first, second = await audits()
    assert first.actor_user_id == second.actor_user_id and first.actor_user_id is not None
    assert first.entity_type == "daily_rate" and first.before is None
    assert first.after["base_rate"] == "250.00" and first.after["rates"]["Silver 92.5"] == "231.25"
    assert len(first.after["rates"]) == await _active_purity_count(client, h)
    assert second.before == {"date": day, "base_rate": "250.00"}
    assert second.after["base_rate"] == "260.00"


async def test_today_is_the_configured_business_date(client, admin_token):
    from app.common.dates import business_tz
    from app.core.config import settings

    assert settings.timezone == "Asia/Kolkata"
    now = dt.datetime.now(business_tz())
    assert now.utcoffset() == dt.timedelta(hours=5, minutes=30)
    utc = dt.datetime.now(dt.timezone.utc)
    assert business_today() == (utc + dt.timedelta(hours=5, minutes=30)).date()
    live = (await client.get("/api/metal-rates/live", headers=_h(admin_token))).json()
    assert {r["rate_date"] for r in live} == {business_today().isoformat()}


# ------------------------------------------------------------------ locking: purity master untouched
async def test_rate_save_does_not_modify_the_purity_master(client, admin_token):
    """The lock is a true no-op write: no purity field (incl. updated_at) changes."""
    from sqlalchemy import event

    from app.core.database import engine

    h = _h(admin_token)
    async with AsyncSessionLocal() as s:   # a known, old timestamp so any change is visible
        await s.execute(text("UPDATE purities SET updated_at = '2001-01-01 00:00:00'"))
        await s.commit()

    async def purities():
        async with AsyncSessionLocal() as s:
            return [dict(r) for r in (await s.execute(text("SELECT * FROM purities ORDER BY id"))).mappings()]

    before = await purities()
    statements: list[str] = []

    def capture(conn, cursor, statement, params, context, executemany):
        if "purities" in statement and statement.lstrip().upper().startswith("UPDATE"):
            statements.append(" ".join(statement.split()))

    event.listen(engine.sync_engine, "before_cursor_execute", capture)
    try:
        assert (await _save(client, h, "2026-03-18", "250")).status_code == 200
        assert (await _save(client, h, "2026-03-18", "255")).status_code == 200   # update path too
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", capture)

    assert await purities() == before
    marker = "$1::INTEGER" if engine.dialect.name == "postgresql" else "?"       # how each database writes the id
    assert statements and all(
        s == f"UPDATE purities SET updated_at=purities.updated_at WHERE purities.id = {marker}" for s in statements
    ), statements


async def test_a_failed_save_rolls_back_completely(client, admin_token, monkeypatch):
    h = _h(admin_token)
    day = dt.date(2026, 3, 19)

    async def half_then_fail(session, on_date, base_rate, actor):
        purities = await rate_service._active_purities(session)
        for p in purities[: len(purities) // 2]:
            session.add(DailyRate(purity_id=p.id, rate_date=on_date, rate_per_gram=base_rate))
        await session.flush()
        raise RuntimeError("simulated failure mid-save")

    monkeypatch.setattr(rate_service, "_apply_base_rate", half_then_fail)
    with pytest.raises(RuntimeError):
        async with AsyncSessionLocal() as s:
            await rate_service.set_base_rate(s, day, Decimal("250"), actor_user_id=1)
    assert await _db_rows(day.isoformat()) == []                 # nothing half-written
    async with AsyncSessionLocal() as s:
        afters = (await s.execute(select(AuditLog.after).where(AuditLog.action == "set_base_rate"))).scalars()
        assert not any((a or {}).get("date") == day.isoformat() for a in afters)   # no audit either


# ------------------------------------------------------------------ separate backend processes
_WORKER = r'''
import asyncio, datetime as dt, json, os, pathlib, sys, time, warnings
warnings.simplefilter("ignore")
role, base, day, marker = sys.argv[1], sys.argv[2], sys.argv[3], pathlib.Path(sys.argv[4])
from decimal import Decimal
from app.core.database import AsyncSessionLocal, engine
from app.modules.metal_rates import service

if os.environ.get("SILVIX_TEST_DISABLE_RATE_LOCK"):   # negative control only
    async def _no_lock(*a, **k):
        return None
    service.lock_row = _no_lock

if role == "first":   # read the (empty) day, signal, then keep the transaction open
    orig, held = service._rows_for_date, []
    async def holding(session, on_date):
        rows = await orig(session, on_date)
        if not held:
            held.append(1)
            marker.write_text("holding")
            await asyncio.sleep(3)
        return rows
    service._rows_for_date = holding
else:                 # start only once the first process is inside its save
    deadline = time.time() + 60
    while not marker.exists():
        if time.time() > deadline:
            print(json.dumps({"result": "no-marker", "seconds": 0})); sys.exit(0)
        time.sleep(0.05)

async def main():
    t0 = time.perf_counter()
    try:
        async with AsyncSessionLocal() as s:
            await service.set_base_rate(s, dt.date.fromisoformat(day), Decimal(base), actor_user_id=1)
        result = "ok"
    except Exception as e:
        result = type(e).__name__
    print(json.dumps({"result": result, "seconds": round(time.perf_counter() - t0, 2)}))
    await engine.dispose()

asyncio.run(main())
'''


async def test_first_saves_from_separate_processes_are_serialised(client, admin_token, tmp_path):
    """Two independent OS processes (like two backend workers) save the FIRST rate of a
    day at the same time. The database lock makes the second wait for the first, then
    update its rows: both succeed, no duplicates, one consistent set."""
    import json
    import os
    import pathlib
    import subprocess
    import sys

    h = _h(admin_token)
    n = await _active_purity_count(client, h)
    day = "2026-03-20"
    assert await _db_rows(day) == []
    marker = tmp_path / "first-holds-lock"
    backend = pathlib.Path(__file__).resolve().parents[1]
    cmd = lambda role, base: [sys.executable, "-c", _WORKER, role, base, day, str(marker)]
    first = subprocess.Popen(cmd("first", "270"), cwd=backend, env=dict(os.environ),
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    second = subprocess.Popen(cmd("second", "280"), cwd=backend, env=dict(os.environ),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    out1, err1 = await asyncio.to_thread(first.communicate, timeout=120)
    out2, err2 = await asyncio.to_thread(second.communicate, timeout=120)
    r1 = json.loads(out1.strip().splitlines()[-1]) if out1.strip() else {"result": err1[-300:]}
    r2 = json.loads(out2.strip().splitlines()[-1]) if out2.strip() else {"result": err2[-300:]}

    assert (r1["result"], r2["result"]) == ("ok", "ok"), (r1, r2)
    assert r2["seconds"] >= 1.5, f"second process did not wait for the first: {r2}"
    rows = await _db_rows(day)
    assert len(rows) == n and len({r["purity_id"] for r in rows}) == n      # no duplicates
    rates = await _rates(client, h, day)
    base = Decimal(rates[("Silver", "99.9")]["rate_per_gram"])
    assert base == Decimal("280.00")                                          # second saved last
    for (_, label), row in rates.items():
        want = base if label == "99.9" else (base * Decimal(label) / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)
        assert Decimal(row["rate_per_gram"]) == want

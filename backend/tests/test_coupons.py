"""Coupon Code phases 5 and 6 (ERP-DEV-094): the code format, the printed design, generating lots and reading them."""
import asyncio
import datetime as dt
import json
import re

import pytest
from sqlalchemy import select

from app.common.money import money
from app.core.database import AsyncSessionLocal
from app.modules.coupons import codes, lots
from app.modules.coupons.models import Coupon, CouponFormatVersion, CouponLot, CouponLotTerms
from app.modules.coupons.router import router
from app.modules.coupons.schemas import CodeFormat
from app.modules.print_settings.models import PrintSetting
from app.rbac.models import Permission, Role
from tests._coupons import (
    TODAY, UNTIL, URL, audit, body, count, counts, coupons, key, lot, post, printed, reload, stored,
)
from tests.test_inventory_edit import _user
from tests.test_purchase_transaction_type import _h

DEFAULT = re.compile(r"^SLV-[2-9A-HJKMNP-Z]{4}-[2-9A-HJKMNP-Z]{4}$")


async def _format(client, h) -> dict:
    r = await client.get(f"{URL}/format", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def _save_format(client, h, **change):
    now = await _format(client, h)
    b = {k: now[k] for k in ("prefix", "random_length", "charset", "separator", "group_size")}
    return await client.put(f"{URL}/format", headers=h, json={**b, "base_version": now["version"], **change})


# ================================================================= the code format
def test_the_shape_of_a_code():
    assert len(codes.ALPHABETS["mixed"]) == 31 and not set("01OIL") & set(codes.ALPHABETS["mixed"])
    assert codes.combinations(CodeFormat()) == 852_891_037_441                    # the 853 billion of the plan
    assert codes.build(CodeFormat(), "7K4MQ9XT") == "SLV-7K4M-Q9XT"
    assert codes.build(CodeFormat(prefix="", separator=""), "7K4MQ9XT") == "7K4MQ9XT"
    assert codes.build(CodeFormat(random_length=10, group_size=4), "7K4MQ9XT22") == "SLV-7K4M-Q9XT-22"
    assert codes.key_of(" slv-7k4m q9xt ") == "SLV7K4MQ9XT"
    assert codes.masked("SLV-7K4M-Q9XT") == "•••-••••-••XT"
    assert all(DEFAULT.match(codes.build(CodeFormat(), codes.random_part(CodeFormat()))) for _ in range(200))


async def test_a_saved_format_is_for_new_lots_only(client, admin_token):
    h = _h(admin_token)
    old = await lot(client, h, 2)                                                  # also saves the defaults, if none yet
    start = await _format(client, h)
    assert start["version"] >= 1 and start["issued"] >= 2
    try:
        r = await _save_format(client, h, prefix="GIFT", random_length=10, charset="digits", separator="")
        assert r.status_code == 200, r.text
        assert r.json()["version"] == start["version"] + 1 and r.json()["combinations"] == 10 ** 10
        new = await lot(client, h, 2)
        assert all(re.fullmatch(r"GIFT\d{10}", c.code) for c in await stored(new["id"]))
        assert all(c.code.startswith("SLV-") for c in await stored(old["id"]))
        async with AsyncSessionLocal() as s:                                       # both lots can still be explained
            f = {x.id: x for x in (await s.execute(select(CouponLot).where(CouponLot.id.in_([old["id"], new["id"]])))).scalars()}
            assert f[old["id"]].format_version_id != f[new["id"]].format_version_id
            newest = (await s.execute(select(CouponFormatVersion).order_by(CouponFormatVersion.version.desc()))).scalars().first()
        log = (await audit("coupon_format.update", newest.id))[0]
        assert log.before["prefix"] == "SLV" and log.after["prefix"] == "GIFT"
        # A second person who opened the page before that save.
        r = await _save_format(client, h, base_version=start["version"], prefix="XX")
        assert r.status_code == 409 and "Reload" in r.text
        r = await _save_format(client, h)
        assert r.status_code == 422 and "Nothing was changed" in r.text
    finally:
        r = await _save_format(client, h, **{k: start[k] for k in ("prefix", "random_length", "charset", "separator")})
        assert r.status_code == 200, r.text


@pytest.mark.parametrize("change", [{"prefix": "slv"}, {"prefix": "SL V"}, {"prefix": "SILVERX"}, {"random_length": 7},
                                    {"random_length": 17}, {"charset": "digits"}, {"charset": "hex"}, {"separator": "/"},
                                    {"group_size": 1}, {"weight": 1}])
async def test_a_bad_format_is_refused(client, admin_token, change):
    r = await _save_format(client, _h(admin_token), **change)
    assert r.status_code == 422, r.text


async def test_a_format_needs_a_million_combinations_for_each_code(client, admin_token, monkeypatch):
    h = _h(admin_token)

    async def many(_session):
        return 852_892                                                             # one code too many for the default
    async def fewer(_session):
        return 852_891 - 5
    monkeypatch.setattr(codes, "_issued", many)
    r = await _save_format(client, h, group_size=2)
    assert r.status_code == 422 and "too few" in r.text
    monkeypatch.setattr(codes, "_issued", fewer)
    before = await count(CouponLot)
    r = await post(client, h, "/lots", body(6))                                    # generating counts its own codes too
    assert r.status_code == 422 and "too few" in r.text and await count(CouponLot) == before
    assert (await post(client, h, "/lots", body(5))).status_code == 201


# ================================================================= the printed design
async def test_the_design_is_its_own_setting(client, admin_token):
    h = _h(admin_token)
    invoice = (await client.get("/api/print-settings/sale_invoice", headers=h)).json()
    d = (await client.get(f"{URL}/design", headers=h)).json()
    assert d["shop_name"] == invoice["settings"]["general"]["company_name"] and d["has_logo"] == invoice["has_logo"]
    new = {**d["design"], "title": "Festival Coupon", "accent": "#8a1c1c"}
    r = await client.put(f"{URL}/design", headers=h, json={"base_version": d["version"], "design": new})
    assert r.status_code == 200 and r.json()["design"] == new and r.json()["version"] == d["version"] + 1
    r = await client.put(f"{URL}/design", headers=h, json={"base_version": d["version"], "design": new})
    assert r.status_code == 409 and "Reload" in r.text
    for bad in ({"accent": "red"}, {"title": ""}, {"terms": "x" * 201}, {"grams": 5}):
        r = await client.put(f"{URL}/design", headers=h, json={"base_version": d["version"] + 1, "design": {**new, **bad}})
        assert r.status_code == 422, r.text
    async with AsyncSessionLocal() as s:
        row = (await s.execute(select(PrintSetting).where(PrintSetting.document_type == "coupon"))).scalar_one()
    assert (await audit("coupon_design.update", row.id))[-1].after["settings"] == new
    # The Bill Print Configuration is not touched, and does not know the coupon.
    assert (await client.get("/api/print-settings/sale_invoice", headers=h)).json() == invoice
    assert (await client.get("/api/print-settings/coupon", headers=h)).status_code == 404


# ================================================================= generating
async def test_100_coupons_of_500(client, admin_token):
    h = _h(admin_token)
    d = await lot(client, h, 100, min_bill="2000", note="For the festival")
    assert re.fullmatch(r"CL\d{3,}", d["lot_no"]) and d["quantity"] == 100 and d["status"] == "unprinted"
    assert counts(d) == (0, 0, 100, 0) and d["changeable"] == 100 and d["prints"] == []
    t = d["terms"][0]
    assert (t["amount"], t["min_bill"], t["valid_from"], t["valid_until"], t["description"], t["count"]) == (
        "500.00", "2000.00", TODAY.isoformat(), UNTIL.isoformat(), "Festival Special Offer", 100)
    rows = await stored(d["id"])
    assert [c.serial for c in rows] == list(range(1, 101)) and all(DEFAULT.match(c.code) for c in rows)
    assert len({c.code_key for c in rows}) == 100
    assert all(c.print_state == "unprinted" and c.printed_at is None and c.cancelled_at is None for c in rows)
    log = await audit("coupon_lot.generate", d["id"])
    assert len(log) == 1 and log[0].after["quantity"] == 100 and log[0].after["amount"] == "500.00"
    text = json.dumps(log[0].after)
    assert not any(c.code in text or c.code_key in text for c in rows)             # no code in the audit log
    nxt = await lot(client, h, 1)
    assert int(nxt["lot_no"][2:]) == int(d["lot_no"][2:]) + 1


async def test_1000_codes_are_all_different(client, admin_token):
    d = await lot(client, _h(admin_token), 1000)
    rows = await stored(d["id"])
    assert len(rows) == 1000 and len({c.code_key for c in rows}) == 1000


async def test_the_same_key_returns_the_same_lot(client, admin_token):
    h, k = _h(admin_token), key()
    first = await post(client, h, "/lots", body(3), k)
    before = await count(Coupon)
    again = await post(client, h, "/lots", body(3), k)
    assert (first.status_code, again.status_code) == (201, 200) and again.json()["id"] == first.json()["id"]
    r = await post(client, h, "/lots", body(4), k)
    assert r.status_code == 409 and r.json()["code"] == "idempotency_conflict"
    assert (await client.post(f"{URL}/lots", headers=h, json=body(3))).status_code == 422      # a key is needed
    assert (await post(client, h, "/lots", body(3), "k" * 81)).status_code == 422
    other = await _user(client, h, ["coupon:generate"])
    assert (await post(client, other, "/lots", body(3), k)).status_code == 409
    assert await count(Coupon) == before


async def test_two_people_generate_at_once(client, admin_token):
    h, k = _h(admin_token), key()
    a, b, c, c2 = await asyncio.gather(*(post(client, h, "/lots", body(n), kk)
                                         for n, kk in ((5, None), (6, None), (7, k), (7, k))))
    assert sorted(r.status_code for r in (a, b, c, c2)) == [200, 201, 201, 201], [r.text[:200] for r in (a, b, c, c2)]
    assert c.json()["id"] == c2.json()["id"] and len({r.json()["lot_no"] for r in (a, b, c)}) == 3
    assert [len(await stored(r.json()["id"])) for r in (a, b, c)] == [5, 6, 7]


async def test_a_clash_is_drawn_again(client, admin_token, monkeypatch):
    h = _h(admin_token)
    taken = (await stored((await lot(client, h, 1))["id"]))[0].code_key[3:]
    draws = [taken, "AAAA2222", "AAAA2222", taken, "BBBB3333", "CCCC4444"]
    real = codes.random_part
    monkeypatch.setattr(codes, "random_part", lambda f: draws.pop(0) if draws else real(f))
    d = await lot(client, h, 3)
    got = {c.code_key for c in await stored(d["id"])}
    assert len(got) == 3 and f"SLV{taken}" not in got and "SLVAAAA2222" in got
    # Nothing but clashes: refused, and nothing is left behind.
    before = await count(CouponLot)
    monkeypatch.setattr(codes, "random_part", lambda f: taken)
    r = await post(client, h, "/lots", body(1))
    assert r.status_code == 409 and await count(CouponLot) == before


async def test_a_failure_leaves_nothing(client, admin_token, monkeypatch):
    h = _h(admin_token)
    before = [await count(m) for m in (CouponLot, CouponLotTerms, Coupon)]

    async def broken(*_a, **_k):
        raise RuntimeError("the last step failed")
    monkeypatch.setattr(lots, "record_audit", broken)
    with pytest.raises(RuntimeError):
        await post(client, h, "/lots", body(20))
    monkeypatch.undo()
    assert [await count(m) for m in (CouponLot, CouponLotTerms, Coupon)] == before


YESTERDAY = (TODAY - dt.timedelta(days=1)).isoformat()


@pytest.mark.parametrize("change,field", [
    ({"quantity": 0}, None), ({"quantity": 1001}, None), ({"amount": "0"}, "amount"), ({"amount": "-5"}, "amount"),
    ({"amount": "0.004"}, "amount"), ({"amount": "1" * 13}, None), ({"min_bill": "0"}, "min_bill"),
    ({"valid_from": YESTERDAY}, "valid_from"), ({"valid_until": YESTERDAY}, "valid_until"), ({"valid_until": None}, None),
    ({"description": "x" * 121}, None), ({"weight": "5"}, None), ({"type": "percent"}, None)])
async def test_a_bad_lot_is_refused(client, admin_token, change, field):
    before = await count(CouponLot)
    r = await post(client, _h(admin_token), "/lots", body(**{"quantity": 2, **change}))
    assert r.status_code == 422 and await count(CouponLot) == before, r.text
    if field:
        assert field in r.json()["details"]["field_errors"]


async def test_one_day_and_a_later_start_are_allowed(client, admin_token):
    h = _h(admin_token)
    today = await lot(client, h, 1, valid_until=TODAY.isoformat())                 # valid to the end of today
    later = await lot(client, h, 1, valid_from=(TODAY + dt.timedelta(days=5)).isoformat())
    for d, status in ((today, "valid"), (later, "not_started")):
        await printed(client, h, d["id"], 1)
        assert [c["status"] for c in await coupons(client, h, d["id"])] == [status]
    assert (await reload(client, h, later["id"]))["counts"]["valid"] == 0


async def test_expired_is_worked_out_from_the_date(client, admin_token, monkeypatch):
    h = _h(admin_token)
    d = await lot(client, h, 3)
    await printed(client, h, d["id"], 1)
    assert (await reload(client, h, d["id"]))["counts"]["valid"] == 1
    monkeypatch.setattr(lots, "business_today", lambda: UNTIL)
    assert (await reload(client, h, d["id"]))["counts"]["valid"] == 1              # the expiry day itself still counts
    monkeypatch.setattr(lots, "business_today", lambda: UNTIL + dt.timedelta(days=1))
    after = await reload(client, h, d["id"])
    assert after["status"] == "expired" and after["counts"]["valid"] == 0 and counts(after) == (1, 0, 2, 0)
    assert {c["status"] for c in await coupons(client, h, d["id"])} == {"expired"}


# ================================================================= reading
async def test_the_lots_list(client, admin_token):
    h = _h(admin_token)
    word = key()[-12:]
    a = await lot(client, h, 3, amount="100", description=f"{word} one")
    b = await lot(client, h, 5, amount="900", note=f"{word} two")
    await printed(client, h, a["id"], 2)

    async def ids(**p):
        r = await client.get(f"{URL}/lots", headers=h, params={"search": word, **p})
        assert r.status_code == 200, r.text
        return [x["id"] for x in r.json()["items"]]
    assert await ids() == [b["id"], a["id"]]                                       # newest first
    for column, first in (("lot_no", a), ("quantity", a), ("amount", a), ("printed", b), ("remaining", a)):
        other = b if first is a else a
        assert await ids(sort_by=column) == [first["id"], other["id"]], column
        assert await ids(sort_by=column, sort_dir="desc") == [other["id"], first["id"]], column
    assert await ids(date_from=TODAY.isoformat(), date_to=TODAY.isoformat()) == [b["id"], a["id"]]
    assert await ids(date_to=YESTERDAY) == [] and await ids(search=a["lot_no"], page_size=1) == [a["id"]]
    row = (await client.get(f"{URL}/lots", headers=h, params={"search": f"{word} one"})).json()["items"][0]
    assert counts(row) == (2, 0, 1, 0) and row["status"] == "partly_printed" and row["terms"][0]["amount"] == "100.00"
    assert (await client.get(f"{URL}/lots/999999", headers=h)).status_code == 404


async def test_codes_are_hidden_without_the_print_permission(client, admin_token):
    h = _h(admin_token)
    d = await lot(client, h, 5)
    real = [c.code for c in await stored(d["id"])]
    assert [c["code"] for c in await coupons(client, h, d["id"])] == real
    reader = await _user(client, h, ["coupon:read"])
    seen = await coupons(client, reader, d["id"])
    assert [c["code"] for c in seen] == [codes.masked(c) for c in real]
    text = json.dumps([seen, await reload(client, reader, d["id"])])
    assert not any(c in text for c in real)
    assert [c["serial"] for c in await coupons(client, reader, d["id"], sort_by="code", sort_dir="desc")] == [1, 2, 3, 4, 5]
    printer = await _user(client, h, ["coupon:print"])
    assert [c["code"] for c in await coupons(client, printer, d["id"])] == real


async def test_every_address_needs_its_permission(client, admin_token):
    h = _h(admin_token)
    d = await lot(client, h, 2)
    await printed(client, h, d["id"], 1)
    c = (await coupons(client, h, d["id"]))[0]["id"]
    r = d["id"]
    terms = {**body(), "base_version": 1, "expected_count": 1, "reason": "A valid reason"}
    del terms["quantity"]
    design = (await client.get(f"{URL}/design", headers=h)).json()["design"]
    fmt = {"base_version": 0, "prefix": "SLV", "random_length": 8, "charset": "mixed", "separator": "-", "group_size": 4}
    lot_codes = {"coupon:read", "coupon:generate", "coupon:print", "coupon:edit", "coupon:cancel", "coupon:cancel_printed"}
    calls = [
        ("GET", "/format", None, {"coupon_settings:manage"}), ("PUT", "/format", fmt, {"coupon_settings:manage"}),
        ("GET", "/design", None, {"print_settings:manage", "coupon:print"}),
        ("GET", "/logo", None, {"print_settings:manage", "coupon:print"}),
        ("PUT", "/design", {"base_version": 0, "design": design}, {"print_settings:manage"}),
        ("GET", "/lots", None, lot_codes), ("GET", f"/lots/{r}", None, lot_codes),
        ("GET", f"/lots/{r}/coupons", None, lot_codes), ("POST", "/lots", body(1), {"coupon:generate"}),
        ("PUT", f"/lots/{r}/terms", terms, {"coupon:edit"}), ("PUT", f"/lots/{r}/note", {"note": "x"}, {"coupon:edit"}),
        ("POST", f"/lots/{r}/cancel-remaining", {"expected_count": 9, "reason": "A valid reason"}, {"coupon:cancel"}),
        ("POST", f"/{c}/cancel", {"reason": "A valid reason"}, {"coupon:cancel_printed"}),
        ("GET", f"/{c}/history", None, {"coupon_history:read"}),
        ("POST", f"/lots/{r}/print-preview", {"quantity": 1}, {"coupon:print"}),
        ("POST", f"/lots/{r}/print-requests", {"quantity": 1}, {"coupon:print"}),
        ("GET", "/print-requests/999999", None, {"coupon:print"}),
        ("GET", "/find?search=CL001", None, lot_codes | {"coupon_history:read"}),
        ("GET", f"/report?date_from={TODAY}&date_to={TODAY}", None, lot_codes),
        ("GET", f"/redemptions?date_from={TODAY}&date_to={TODAY}", None, {"coupon_history:read"}),
        ("POST", "/print-requests/999999/handover", {"page_token": "a" * 16}, {"coupon:print"}),
        ("POST", "/print-requests/999999/outcome", {"result": "none"}, {"coupon:print"}),
    ]
    # No address is left out; those of a sales bill are tested in test_coupons_redemption.py.
    on_bills = {("POST", "/check"), ("POST", "/bills"), ("GET", "/by-bill/{sale_id}")}
    assert {(m, re.sub(r"\{\w+\}", "#", x.path.removeprefix("/coupons"))) for x in router.routes for m in x.methods} == {
        (m, re.sub(r"\{\w+\}|\d+", "#", path.split("?")[0])) for m, path in on_bills | {(m, path) for m, path, *_ in calls}}
    every = lot_codes | {"coupon:redeem", "coupon_history:read", "coupon_settings:manage", "print_settings:manage"}
    nobody = await _user(client, h, ["sale:read", "sale:create"])
    for method, path, json_, allowed in calls:                                     # refused with every OTHER permission
        others = await _user(client, h, sorted(every - allowed))
        for who in (nobody, others):
            res = await client.request(method, f"{URL}{path}", headers={**who, "Idempotency-Key": key()}, json=json_)
            assert res.status_code == 403, (method, path, res.status_code)
        assert (await client.request(method, f"{URL}{path}", json=json_)).status_code == 401
    assert counts(await reload(client, h, r)) == (1, 0, 1, 0)                      # nothing got through


async def test_nobody_but_the_admin_has_a_coupon_permission_at_first(client, admin_token):
    """Decision H: nine permissions; employees get them one by one, by name, in the user access screen."""
    h = _h(admin_token)
    listed = {p["code"] for p in (await client.get("/api/rbac/permissions", headers=h)).json() if p["module"] == "coupons"}
    assert listed == {f"coupon:{x}" for x in ("read", "generate", "print", "edit", "cancel", "cancel_printed", "redeem")} | {
        "coupon_history:read", "coupon_settings:manage"}
    async with AsyncSessionLocal() as s:
        given = set((await s.execute(select(Permission.code).join(Role.permissions).where(Role.name == "Employee"))).scalars())
    assert not listed & given
    plain = await _user(client, h, [])
    assert (await client.get(f"{URL}/lots", headers=plain)).status_code == 403
    granted = await _user(client, h, ["coupon:read"])
    assert (await client.get(f"{URL}/lots", headers=granted)).status_code == 200


def test_amounts_are_rupees_only():
    """No weight, gram or type field anywhere (owner 2026-12-21)."""
    names = {c.name for m in (CouponLot, CouponLotTerms, Coupon) for c in m.__table__.columns}
    assert not [n for n in names if re.search(r"weight|gram|type|percent|unit", n)]
    assert money("500") == money("500.00")

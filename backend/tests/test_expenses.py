"""Expenses (owner 2026-12-18): configuration, the fully-paid rule with exact split-payment
reconciliation, numbering, idempotency, edit / cancel with reason and audit history, the receipt
attachment, list filters and totals, and the permissions on every endpoint."""
import datetime as dt
import uuid
from decimal import Decimal as D

import pytest

from app.common.dates import business_today
from app.modules.purchases.receipts import fy_code
from tests._unique import uniq
from tests.test_inventory_edit import _user
from tests.test_purchase_terminal_state import _png
from tests.test_purchase_transaction_type import _h

TODAY = business_today()


def _k() -> str:
    return f"exp-{uuid.uuid4().hex}"


# Subcategory is mandatory (owner 2026-12-20): every category made here gets a default subcategory, which
# body() uses when a test does not name one.
_DEFAULT_SUB: dict[int, int] = {}


async def category(client, h, name=None, **kw):
    r = await client.post("/api/expense-categories", headers=h,
                          json={"name": name or f"Cat {uuid.uuid4().hex[:8]}", **kw})
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    _DEFAULT_SUB[cid] = await subcategory(client, h, cid, "General")
    return cid


async def subcategory(client, h, cid, name=None, **kw):
    r = await client.post("/api/expense-subcategories", headers=h,
                          json={"category_id": cid, "name": name or f"Sub {uuid.uuid4().hex[:8]}", **kw})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def body(cid, sid=None, amount="1000.00", payments=None, **kw):
    sid = sid if sid is not None else _DEFAULT_SUB.get(cid)
    return {"expense_date": TODAY.isoformat(), "category_id": cid, "subcategory_id": sid, "amount": amount,
            "paid_to": "Landlord", "description": "December rent", "bill_no": "R-12",
            "payments": payments or [{"mode": "Cash", "amount": amount}], **kw}


async def add(client, h, b, key=None):
    return await client.post("/api/expenses", headers={**h, "Idempotency-Key": key or _k()}, json=b)


async def added(client, h, b):
    r = await add(client, h, b)
    assert r.status_code == 201, r.text
    return r.json()


async def test_configuration(client, admin_token):
    h = _h(admin_token)
    name = f"Rent {uniq(6)}"
    cid = await category(client, h, name)
    r = await client.post("/api/expense-categories", headers=h, json={"name": name.upper()})
    assert r.status_code == 422 and "already exists" in r.text                      # names are unique, any case
    sid = await subcategory(client, h, cid, "Shop")
    r = await client.post("/api/expense-subcategories", headers=h, json={"category_id": cid, "name": "shop"})
    assert r.status_code == 422
    other = await category(client, h)
    await subcategory(client, h, other, "Shop")                                     # same name, other category: fine
    subs = (await client.get("/api/expense-subcategories", headers=h)).json()
    assert next(s for s in subs if s["id"] == sid)["category"] == {"id": cid, "name": name}
    # A subcategory in use cannot move to another category.
    await added(client, h, body(cid, sid))
    r = await client.put(f"/api/expense-subcategories/{sid}", headers=h, json={"category_id": other, "name": "Shop 2"})
    assert r.status_code == 422 and "cannot move" in r.text
    r = await client.put(f"/api/expense-categories/{cid}", headers=h, json={"name": name, "is_active": False})
    assert r.status_code == 200 and r.json()["is_active"] is False
    r = await client.get("/api/expense-categories/999999", headers=h)
    assert r.status_code in (404, 405)


@pytest.mark.parametrize("change,field,text", [
    ({"amount": "0", "payments": [{"mode": "Cash", "amount": "1"}]}, "amount", "greater than 0"),
    ({"amount": "-5", "payments": [{"mode": "Cash", "amount": "5"}]}, "amount", "greater than 0"),
    ({"payments": [{"mode": "Cash", "amount": "600"}, {"mode": "UPI", "amount": "399.99"}]}, "payments",
     "add up to 999.99"),
    ({"payments": [{"mode": "Cash", "amount": "500"}, {"mode": "Cash", "amount": "500"}]}, "payments", "once"),
    ({"payments": [{"mode": "Gold", "amount": "1000"}]}, "payments", "Unknown payment mode"),
    ({"payments": [{"mode": "Cash", "amount": "1000"}, {"mode": "UPI", "amount": "0"}]}, "payments", "greater than 0"),
    ({"expense_date": (TODAY + dt.timedelta(days=1)).isoformat()}, "expense_date", "future"),
])
async def test_refusals(client, admin_token, change, field, text):
    h = _h(admin_token)
    cid = await category(client, h)
    r = await add(client, h, {**body(cid), **change})
    assert r.status_code == 422, r.text
    err = r.json()
    assert text in err["message"] and field in err["details"]["fields"], err


async def test_category_rules(client, admin_token):
    h = _h(admin_token)
    cid, other = await category(client, h), await category(client, h)
    foreign = await subcategory(client, h, other)
    r = await add(client, h, body(cid, foreign))
    assert r.status_code == 422 and "does not belong" in r.text
    r = await add(client, h, body(999999))
    assert r.status_code == 422 and "category_id" in r.json()["details"]["fields"]
    off = await category(client, h, is_active=False)
    r = await add(client, h, body(off))
    assert r.status_code == 422 and "inactive" in r.text
    sid_off = await subcategory(client, h, cid, is_active=False)
    r = await add(client, h, body(cid, sid_off))
    assert r.status_code == 422 and "inactive" in r.text
    r = await add(client, h, {**body(cid), "subcategory_id": None})                 # subcategory is mandatory
    assert r.status_code == 422 and r.json()["details"]["fields"]["subcategory_id"] == "Choose a subcategory."
    r = await add(client, h, {**body(cid), "extra": 1})                              # unknown fields refused
    assert r.status_code == 422


async def test_split_payment_numbering_and_idempotency(client, admin_token):
    h = _h(admin_token)
    cid = await category(client, h)
    sid = await subcategory(client, h, cid)
    pays = [{"mode": "Cash", "amount": "250.50"}, {"mode": "UPI", "amount": "500", "reference": "UTR123"},
            {"mode": "Cheque", "amount": "249.50", "reference": "000123"}]
    key = _k()
    r = await add(client, h, body(cid, sid, payments=pays), key)
    assert r.status_code == 201, r.text
    e = r.json()
    assert e["expense_no"].startswith(f"EXP{fy_code(TODAY)}-") and len(e["expense_no"].split("-")[1]) == 5
    assert (e["amount"], e["modes"], e["version"], e["status"]) == ("1000.00", "Cash, UPI, Cheque", 1, "active")
    assert [(p["mode"], p["amount"], p["reference"]) for p in e["payments"]] == [
        ("Cash", "250.50", ""), ("UPI", "500.00", "UTR123"), ("Cheque", "249.50", "000123")]
    assert [x["action"] for x in e["history"]] == ["create"]
    again = await add(client, h, body(cid, sid, payments=pays), key)                 # a retry: same expense
    assert again.status_code == 200 and again.json()["id"] == e["id"]
    r = await add(client, h, body(cid, sid, amount="5", payments=[{"mode": "Cash", "amount": "5"}]), key)
    assert r.status_code == 409                                                     # same key, other expense
    r = await client.post("/api/expenses", headers=h, json=body(cid))
    assert r.status_code == 422                                                     # the key is required
    n2 = (await added(client, h, body(cid)))["expense_no"]
    assert int(n2.split("-")[1]) == int(e["expense_no"].split("-")[1]) + 1


async def test_edit_cancel_and_history(client, admin_token):
    h = _h(admin_token)
    cid = await category(client, h)
    e = await added(client, h, body(cid))
    upd = {**body(cid, amount="1200", payments=[{"mode": "Cash", "amount": "200"}, {"mode": "UPI", "amount": "1000"}]),
           "version": 1, "reason": "Bill corrected"}
    r = await client.put(f"/api/expenses/{e['id']}", headers=h, json={**upd, "reason": "abc"})
    assert r.status_code == 422                                                     # a reason is required
    r = await client.put(f"/api/expenses/{e['id']}", headers=h, json={**body(cid), "version": 1, "reason": "No change"})
    assert r.status_code == 422 and "Nothing was changed" in r.text
    r = await client.put(f"/api/expenses/{e['id']}", headers=h, json=upd)
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["amount"], d["version"], d["modes"]) == ("1200.00", 2, "Cash, UPI")
    assert d["history"][-1]["action"] == "update" and d["history"][-1]["reason"] == "Bill corrected"
    assert d["history"][-1]["before"]["amount"] == "1000.00" and d["history"][-1]["after"]["amount"] == "1200.00"
    r = await client.put(f"/api/expenses/{e['id']}", headers=h, json=upd)          # stale version
    assert r.status_code == 409 and "changed by someone else" in r.text
    r = await client.post(f"/api/expenses/{e['id']}/cancel", headers=h, json={"version": 2, "reason": "x"})
    assert r.status_code == 422
    r = await client.post(f"/api/expenses/{e['id']}/cancel", headers=h,
                          json={"version": 2, "reason": "Entered twice"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["status"], d["cancel_reason"]) == ("cancelled", "Entered twice") and d["cancelled_at"]
    assert [x["action"] for x in d["history"]] == ["create", "update", "cancel"]
    r = await client.put(f"/api/expenses/{e['id']}", headers=h, json={**upd, "version": 2})
    assert r.status_code == 409 and "cancelled" in r.text
    r = await client.post(f"/api/expenses/{e['id']}/cancel", headers=h,
                          json={"version": 2, "reason": "Entered twice"})
    assert r.status_code == 409


async def test_list_filters_and_totals(client, admin_token):
    h = _h(admin_token)
    cid = await category(client, h)
    sid = await subcategory(client, h, cid)
    a = await added(client, h, body(cid, sid, amount="300", payments=[{"mode": "Cash", "amount": "300"}],
                                    paid_to=f"Vendor {cid}"))
    await added(client, h, body(cid, amount="700", payments=[{"mode": "UPI", "amount": "400"},
                                                              {"mode": "Cash", "amount": "300"}]))
    c = await added(client, h, body(cid, amount="50", payments=[{"mode": "Cash", "amount": "50"}]))
    await client.post(f"/api/expenses/{c['id']}/cancel", headers=h, json={"version": 1, "reason": "Duplicate entry"})

    async def ls(**params):
        r = await client.get("/api/expenses", headers=h, params={"category_id": cid, **params})
        assert r.status_code == 200, r.text
        return r.json()
    all_ = await ls()
    assert all_["total"] == 3                                                       # cancelled ones are listed
    t = all_["totals"]
    assert (t["count"], t["amount"]) == (2, "1000.00")                              # but never added up
    assert t["by_mode"] == [{"mode": "Cash", "amount": "600.00"}, {"mode": "UPI", "amount": "400.00"}]
    assert (await ls(subcategory_id=sid))["total"] == 1
    assert (await ls(mode="UPI"))["total"] == 1
    assert (await ls(status="cancelled"))["total"] == 1
    assert [i["id"] for i in (await ls(search=f"Vendor {cid}"))["items"]] == [a["id"]]
    assert [i["id"] for i in (await ls(search=a["expense_no"]))["items"]] == [a["id"]]
    future = (TODAY + dt.timedelta(days=1)).isoformat()
    assert (await ls(date_from=future))["total"] == 0
    r = await client.get("/api/expenses", headers=h, params={"date_from": future, "date_to": TODAY.isoformat()})
    assert r.status_code == 422


async def test_receipt_attachment(client, admin_token):
    h = _h(admin_token)
    cid = await category(client, h)
    e = await added(client, h, body(cid))
    url = f"/api/expenses/{e['id']}/attachment"
    assert (await client.get(url, headers=h)).status_code == 404
    r = await client.post(url, headers=h, files={"file": ("bill.png", _png(), "image/png")})
    assert r.status_code == 200, r.text
    assert r.json()["has_attachment"] and r.json()["history"][-1]["action"] == "attachment"
    got = await client.get(url, headers=h)
    assert got.status_code == 200 and got.headers["content-type"].startswith("image/")
    assert got.headers["x-content-type-options"] == "nosniff"
    r = await client.post(url, headers=h, files={"file": ("bill.png", _png(), "image/png")})
    assert r.status_code == 422 and "reason" in r.text                              # replacing needs a reason
    r = await client.post(url, headers=h, files={"file": ("x.png", b"<html>", "image/png")})
    assert r.status_code in (415, 422)                                              # not an image: refused
    await client.post(f"/api/expenses/{e['id']}/cancel", headers=h, json={"version": 1, "reason": "Wrong entry"})
    r = await client.post(url, headers=h, data={"reason": "Better photo"},
                          files={"file": ("bill.png", _png(), "image/png")})
    assert r.status_code == 409


async def test_permissions(client, admin_token):
    h = _h(admin_token)
    cid = await category(client, h)
    e = await added(client, h, body(cid))
    none = await _user(client, h, [])
    reader = await _user(client, h, ["expense:read"])
    creator = await _user(client, h, ["expense:create"])
    editor = await _user(client, h, ["expense:read", "expense:edit"])
    for uh in (none, creator):
        assert (await client.get("/api/expenses", headers=uh)).status_code == 403
        assert (await client.get(f"/api/expenses/{e['id']}", headers=uh)).status_code == 403
    assert (await client.get("/api/expense-categories", headers=none)).status_code == 403
    assert (await client.get("/api/expense-categories", headers=creator)).status_code == 200   # to fill the form
    assert (await client.get("/api/expenses", headers=reader)).status_code == 200
    assert (await add(client, reader, body(cid))).status_code == 403
    assert (await add(client, creator, body(cid))).status_code == 201
    for uh in (reader, creator):
        r = await client.post("/api/expense-categories", headers=uh, json={"name": f"N {uniq(6)}"})
        assert r.status_code == 403
    upd = {**body(cid, amount="10", payments=[{"mode": "Cash", "amount": "10"}]), "version": 1, "reason": "Fix amount"}
    assert (await client.put(f"/api/expenses/{e['id']}", headers=reader, json=upd)).status_code == 403
    assert (await client.post(f"/api/expenses/{e['id']}/cancel", headers=editor,
                              json={"version": 1, "reason": "Not allowed"})).status_code == 403
    assert (await client.put(f"/api/expenses/{e['id']}", headers=editor, json=upd)).status_code == 200
    r = await client.post(f"/api/expenses/{e['id']}/attachment", headers=reader,
                          files={"file": ("b.png", _png(), "image/png")})
    assert r.status_code == 403
    assert (await client.get(f"/api/expenses/{e['id']}/attachment", headers=none)).status_code == 403
    assert D((await client.get(f"/api/expenses/{e['id']}", headers=reader)).json()["amount"]) == D("10")


@pytest.mark.asyncio
async def test_default_categories_seeded_once(client, admin_token):
    """The default categories and subcategories (owner 2026-12-20) are seeded, and re-seeding adds no duplicates."""
    from app.seed import EXPENSE_CATEGORIES, seed
    h = _h(admin_token)

    async def listed():
        cats = {c["name"]: c["id"] for c in (await client.get("/api/expense-categories", headers=h)).json()}
        subs = [(s["category"]["id"], s["name"]) for s in (await client.get("/api/expense-subcategories", headers=h)).json()]
        return cats, subs

    await seed()
    cats, subs = await listed()
    for name, sub_names in EXPENSE_CATEGORIES:
        assert name in cats
        assert sorted(n for cid, n in subs if cid == cats[name]) == sorted(sub_names)
    assert len(EXPENSE_CATEGORIES) == 9
    assert ("Establishment", ["Rent", "Electricity", "Water", "Internet"]) in EXPENSE_CATEGORIES
    await seed()                                                    # idempotent: nothing added twice
    again, again_subs = await listed()
    assert again == cats and sorted(again_subs) == sorted(subs)

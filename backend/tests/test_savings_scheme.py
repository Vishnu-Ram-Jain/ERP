"""Savings Scheme, Batch A (owner approval 2026-12-23): scheme types, enrolment, collections,
versioned corrections, receipts, passbook, gifts, credibility, Update Due No and permissions."""
import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.common.dates import business_today
from app.core.database import AsyncSessionLocal
from app.modules.customers.ledger import CustomerLedgerEntry
from app.modules.schemes import rules
from tests._idem import new_key
from tests.test_purchase_transaction_type import _h
from tests.test_qa_regressions import _staff_login
from tests.test_sales import customer

pytestmark = pytest.mark.asyncio
D = Decimal
TODAY = business_today()
PAST = dt.date(2025, 6, 2)          # an enrolment of an existing chit (scheme:import)


def code() -> str:
    return "T" + uuid.uuid4().hex[:5].upper().replace("0", "A")


def k(h, key=None):
    return {**h, "Idempotency-Key": key or new_key()}


async def stype(client, h, **kw):
    body = {"name": f"Scheme {uuid.uuid4().hex[:6]}", "group_code": code(), "kind": "money", "months": 5,
            "min_due": "1000", "max_due": "500000", "adjustment_type": "INR", "status": "active", **kw}
    r = await client.post("/api/schemes/types", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def enrol(client, h, t, cust=None, key=None, **kw):
    cust = cust or await customer(client, h, name="Scheme Customer")
    r = await client.post("/api/schemes/chits", headers=k(h, key),
                          json={"scheme_type_id": t["id"], "customer_id": cust, "instalment": "2000", **kw})
    return r


async def chit(client, h, t=None, **kw):
    t = t or await stype(client, h)
    r = await enrol(client, h, t, **kw)
    assert r.status_code == 201, r.text
    return r.json()


async def pay(client, h, c, key=None, **kw):
    body = {"amount": "2000", "mode": "Cash", **kw}
    return await client.post(f"/api/schemes/chits/{c['id']}/payments", headers=k(h, key), json=body)


async def ok_pay(client, h, c, **kw):
    r = await pay(client, h, c, **kw)
    assert r.status_code == 201, r.text
    return r.json()


async def set_rate(client, h, day, base):
    r = await client.put("/api/metal-rates/daily", headers=h, json={"rate_date": day.isoformat(), "base_rate": base})
    assert r.status_code in (200, 201), r.text


# ------------------------------------------------------------------ rules
async def test_rules_numbers_dates_and_grams():
    assert rules.chit_no("WS5", 2) == "WS50002"
    assert rules.chit_no("WS5", 9999) == "WS59999"
    with pytest.raises(ValueError):
        rules.chit_no("WS5", 10000)
    assert rules.group_code_error("WS5") is None
    assert rules.group_code_error("5WS") and rules.group_code_error("W") and rules.group_code_error("WS-5")
    # 16-11-2026, 5 months: dues 16-11 ... 16-03, matures 16-04-2027 (the owner's WS50002).
    e = dt.date(2026, 11, 16)
    assert [rules.due_date(e, n) for n in (1, 5)] == [e, dt.date(2027, 3, 16)]
    assert rules.maturity_date(e, 5) == dt.date(2027, 4, 16)
    assert rules.add_months(dt.date(2027, 1, 31), 1) == dt.date(2027, 2, 28)
    # Grams once per receipt, 3 dp half-up (P5): ₹2,000 at 140.01; ₹10,000 at 140.01.
    assert rules.grams_for(D("2000"), D("140.01")) == D("14.285")
    assert rules.grams_for(D("10000"), D("140.01")) == D("71.423")
    assert rules.rounding_bound(12) == D("0.0060")
    assert rules.instalment_error(D("4000"), D("2000"), 2) is None
    assert "exactly" in rules.instalment_error(D("3000"), D("2000"), 2)


async def test_rules_bonus():
    assert rules.bonus("money", "flat", D("500"), 5, D("10000"), None, D("2000")) == D("500.00")
    assert rules.bonus("money", "percent", D("10"), 5, D("10000"), None, D("2000")) == D("1000.00")
    assert rules.bonus("money", "instalments", D("1"), 11, D("22000"), None, D("2000")) == D("2000.00")
    assert rules.bonus("weight", "flat", D("1"), 5, D("10000"), D("60.665"), D("2000")) == D("1.000")
    assert rules.bonus("weight", "percent", D("2"), 5, D("10000"), D("60.665"), D("2000")) == D("1.213")
    assert rules.bonus("weight", "instalments", D("1"), 5, D("10000"), D("60.665"), D("2000")) == D("12.133")
    assert rules.bonus("money", "none", D("0"), 5, D("10000"), None, D("2000")) == D("0")


# ------------------------------------------------------------------ scheme types
async def test_scheme_type_rules_and_term_lock(client, admin_token):
    h = _h(admin_token)
    purities = (await client.get("/api/metal-rates/purities", headers=h)).json()
    pid = purities[0]["id"]
    base = {"name": f"Bad {uuid.uuid4().hex[:5]}", "group_code": code(), "kind": "money", "months": 5,
            "min_due": "1000", "max_due": "500000", "status": "active"}
    for extra, field in (({"adjustment_type": "WEIGHT"}, "adjustment_type"),
                         ({"adjustment_type": "INR", "max_due": "500"}, "max_due"),
                         ({"adjustment_type": "INR", "late_rule": "within_days"}, "late_days"),
                         ({"adjustment_type": "INR", "bonus_type": "percent", "bonus_value": "101"}, "bonus_value"),
                         ({"adjustment_type": "INR", "bonus_type": "instalments", "bonus_value": "6"}, "bonus_value"),
                         ({"adjustment_type": "INR", "waive_purchase_wastage": True}, "waive_purchase_wastage"),
                         ({"adjustment_type": "INR", "adjustments": [{"purity_id": pid}]}, "adjustments"),
                         ({"adjustment_type": "NO_WA_MC", "adjustments": [{"purity_id": pid, "wastage_charge": "101"}]},
                          "adjustments.0.wastage_charge"),
                         ({"adjustment_type": "NO_WA_MC", "group_code": "9AB"}, "group_code")):
        r = await client.post("/api/schemes/types", headers=h, json={**base, **extra})
        assert r.status_code == 422, (extra, r.text)
        assert field in r.json()["details"]["field_errors"], (extra, r.json())
    t = await stype(client, h, kind="weight", adjustment_type="NO_WT_WA_MC", waive_purchase_wastage=True,
                    bonus_type="flat", bonus_value="1", adjustments=[
                        {"purity_id": pid, "wastage_charge": "2", "wastage_charge_type": "%", "mc_charge": "5",
                         "mc_charge_type": "flat"}])
    assert (t["capacity_left"], t["terms_locked"], t["adjustments"][0]["mc_charge"]) == (9999, False, "5.000")
    dup = await client.post("/api/schemes/types", headers=h, json={**base, "adjustment_type": "INR",
                                                                   "group_code": t["group_code"]})
    assert dup.status_code == 422 and "group_code" in dup.json()["details"]["field_errors"]
    c = await chit(client, h, t)
    assert c["chit_no"] == f"{t['group_code']}0001"
    # Terms copied into the chit, purity table included.
    assert (c["kind"], c["adjustment_type"], c["waive_purchase_wastage"], c["adjustments"][0]["wastage_charge"]) == (
        "weight", "NO_WT_WA_MC", True, "2.000")
    body = {k2: t[k2] for k2 in ("name", "group_code", "kind", "months", "min_due", "max_due", "bonus_type",
                                 "bonus_value", "late_rule", "late_days", "adjustment_type", "waive_purchase_wastage",
                                 "refund_allowed", "status", "remark")}
    body["adjustments"] = [{k2: a[k2] for k2 in ("purity_id", "wastage_charge", "wastage_charge_type", "mc_charge",
                                                  "mc_charge_type")} for a in t["adjustments"]]
    r = await client.put(f"/api/schemes/types/{t['id']}", headers=h, json={**body, "months": 11})
    assert r.status_code == 409 and "months" in r.json()["details"]["fields"]
    r = await client.put(f"/api/schemes/types/{t['id']}", headers=h,
                         json={**body, "adjustments": [{**body["adjustments"][0], "mc_charge": "0"}]})
    assert r.status_code == 409 and "purity table" in r.json()["details"]["fields"]
    r = await client.put(f"/api/schemes/types/{t['id']}", headers=h, json={**body, "status": "stopped", "name": t["name"] + " old"})
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["terms_locked"], r.json()["capacity_left"]) == ("stopped", True, 9998)
    stopped = await enrol(client, h, t)
    assert stopped.status_code == 422 and "scheme_type_id" in stopped.json()["details"]["field_errors"]
    # The chit keeps its own terms.
    again = (await client.get(f"/api/schemes/chits/{c['id']}", headers=h)).json()
    assert (again["months"], again["scheme_name"]) == (5, t["name"])


async def test_enrolment_rules_and_numbering(client, admin_token):
    h = _h(admin_token)
    t = await stype(client, h, min_due="1000", max_due="5000")
    cust = await customer(client, h)
    low = await enrol(client, h, t, cust, instalment="500")
    assert low.status_code == 422 and "instalment" in low.json()["details"]["field_errors"]
    future = await enrol(client, h, t, cust, enrol_date=(TODAY + dt.timedelta(days=1)).isoformat())
    assert future.status_code == 422
    key = new_key()
    a = await enrol(client, h, t, cust, key=key)
    assert a.status_code == 201
    replay = await enrol(client, h, t, cust, key=key)
    assert (replay.status_code, replay.json()["id"]) == (200, a.json()["id"])
    b = (await enrol(client, h, t, cust)).json()
    assert [a.json()["chit_no"], b["chit_no"]] == [f"{t['group_code']}0001", f"{t['group_code']}0002"]
    assert a.json()["maturity_date"] == rules.maturity_date(TODAY, 5).isoformat()
    assert (a.json()["status"], a.json()["progress"], a.json()["dues_paid"]) == ("active", "On schedule", 0)


async def test_group_capacity_is_enforced(client, admin_token):
    from app.modules.schemes.models import SchemeChit
    h = _h(admin_token)
    t = await stype(client, h)
    c = await chit(client, h, t)
    async with AsyncSessionLocal() as s:       # pretend the group has used its last Chit ID
        row = await s.get(SchemeChit, c["id"])
        row.serial = 9999
        await s.commit()
    assert (await client.get(f"/api/schemes/types/{t['id']}", headers=h)).json()["capacity_left"] == 0
    r = await enrol(client, h, t)
    assert r.status_code == 409 and "9,999" in r.json()["message"]


# ------------------------------------------------------------------ payments
async def test_money_payments_dues_and_receipts(client, admin_token):
    h = _h(admin_token)
    c = await chit(client, h)
    bad = await pay(client, h, c, amount="3000")
    assert bad.status_code == 422 and "amount" in bad.json()["details"]["field_errors"]
    bad = await pay(client, h, c, mode="Customer Balance")
    assert bad.status_code == 422 and "mode" in bad.json()["details"]["field_errors"]
    bad = await pay(client, h, c, rate="150")
    assert bad.status_code == 422
    key = new_key()
    d = (await pay(client, h, c, key=key)).json()
    replay = await pay(client, h, c, key=key)
    assert replay.status_code == 201 and len(replay.json()["payments"]) == 1
    d = await ok_pay(client, h, c, instalments=3, amount="6000", mode="UPI", reference="UTR1")
    assert (d["dues_paid"], d["principal"], d["grams"], d["receipts"]) == (4, "8000.00", None, 2)
    p1, p2 = d["payments"]
    assert (p1["due_from"], p1["due_to"], p2["due_from"], p2["due_to"]) == (1, 1, 2, 4)
    fy = "".join(f"{y % 100:02d}" for y in ((TODAY.year, TODAY.year + 1) if TODAY.month >= 4 else (TODAY.year - 1, TODAY.year)))
    assert p1["receipt_no"].startswith(f"M{fy}CPY") and len(p1["receipt_no"]) >= 12
    assert int(p2["receipt_no"][-4:]) == int(p1["receipt_no"][-4:]) + 1
    assert (p1["entry_kind"], p1["posting_date"]) == ("current", TODAY.isoformat())
    over = await pay(client, h, c, instalments=2, amount="4000")
    assert over.status_code == 422 and "1 of the 5" in over.json()["details"]["field_errors"]["instalments"]
    d = await ok_pay(client, h, c)
    assert (d["dues_paid"], d["instalments_complete"], d["progress"], d["next_due_no"]) == (
        5, True, "Fully paid – awaiting maturity", None)
    assert (await pay(client, h, c)).status_code == 422
    rc = (await client.get(f"/api/schemes/payments/{p2['id']}/receipt", headers=h)).json()
    assert (rc["receipt_no"], rc["due_from"], rc["due_to"], rc["principal"], rc["months"]) == (
        p2["receipt_no"], 2, 4, "8000.00", 5)
    pb = (await client.get(f"/api/schemes/chits/{c['id']}/passbook", headers=h)).json()
    assert [r["cumulative_amount"] for r in pb["rows"]] == ["2000.00", "8000.00", "10000.00"]
    assert (pb["principal"], pb["dues_paid"]) == ("10000.00", 5)
    # Money held, not revenue: nothing in the customer ledger.
    async with AsyncSessionLocal() as s:
        n = (await s.execute(select(func.count(CustomerLedgerEntry.id))
                             .where(CustomerLedgerEntry.customer_id == c["customer_id"]))).scalar_one()
    assert n == 0


async def test_weight_payments_rate_and_grams(client, admin_token):
    h = _h(admin_token)
    t = await stype(client, h, kind="weight", adjustment_type="WEIGHT")
    c = await chit(client, h, t, enrol_date=PAST.isoformat())
    day = PAST + dt.timedelta(days=3)
    await set_rate(client, h, day, "140.01")
    # A late entry at the day's rate: grams once per receipt.
    d = await ok_pay(client, h, c, entry_kind="late", payment_date=day.isoformat(), instalments=5, amount="10000")
    p = d["payments"][0]
    assert (p["rate"], p["grams"], p["entry_kind"], p["posting_date"], p["payment_date"]) == (
        "140.01", "71.423", "late", TODAY.isoformat(), day.isoformat())
    assert (d["grams"], d["rounding_bound"]) == ("71.423", "0.0005")
    # Grams are never typed in, except for imported history.
    c2 = await chit(client, h, t, enrol_date=PAST.isoformat())
    r = await pay(client, h, c2, entry_kind="late", payment_date=day.isoformat(), grams="14.000")
    assert r.status_code == 422 and "grams" in r.json()["details"]["field_errors"]
    imp = await ok_pay(client, h, c2, entry_kind="imported", payment_date=PAST.isoformat(), rate="140", grams="14.300",
                       source_ref="ZG-0001")
    ip = imp["payments"][0]
    assert (ip["receipt_no"], ip["grams"], ip["posting_date"], ip["source_ref"]) == (None, "14.300", None, "ZG-0001")
    # No rate set for the day: the rate must be entered.
    nr = await pay(client, h, c2, entry_kind="late", payment_date=(PAST + dt.timedelta(days=1)).isoformat())
    assert nr.status_code == 422 and "rate" in nr.json()["details"]["field_errors"]
    cur = await pay(client, h, c2, payment_date=day.isoformat())
    assert cur.status_code == 422 and "Late entry" in cur.json()["message"]


async def test_entry_kinds_and_rate_override_need_permissions(client, admin_token):
    h = _h(admin_token)
    t = await stype(client, h, kind="weight", adjustment_type="WEIGHT")
    c = await chit(client, h, t, enrol_date=PAST.isoformat())
    m = await chit(client, h)
    day = PAST + dt.timedelta(days=3)
    await set_rate(client, h, day, "140.01")
    staff = await _staff_login(client, h, ["scheme:read", "scheme:collect"], name="Scheme Staff")
    sh = _h(staff["access"])
    assert (await client.get("/api/schemes/chits", headers=sh)).status_code == 200
    late = await pay(client, sh, c, entry_kind="late", payment_date=day.isoformat())
    assert late.status_code == 403 and "scheme:backdate" in late.json()["message"]
    imp = await pay(client, sh, c, entry_kind="imported", payment_date=day.isoformat())
    assert imp.status_code == 403 and "scheme:import" in imp.json()["message"]
    assert (await enrol(client, sh, t, cust=c["customer_id"])).status_code == 403
    assert (await client.post("/api/schemes/types", headers=sh, json={})).status_code == 403
    staff2 = await _staff_login(client, h, ["scheme:read", "scheme:collect", "scheme:backdate"], name="Scheme Late")
    sh2 = _h(staff2["access"])
    over = await pay(client, sh2, c, entry_kind="late", payment_date=day.isoformat(), rate="150")
    assert over.status_code == 422 and "scheme:rate_override" in over.json()["details"]["field_errors"]["rate"]
    ok = await pay(client, sh2, c, entry_kind="late", payment_date=day.isoformat())
    assert ok.status_code == 201 and ok.json()["payments"][0]["rate"] == "140.01"
    # A Money chit's current payment needs only scheme:collect.
    assert (await pay(client, sh, m)).status_code == 201
    pid = ok.json()["payments"][0]["id"]
    assert (await client.post(f"/api/schemes/payments/{pid}/void", headers=k(sh2),
                              json={"reason": "Entered by mistake"})).status_code == 403


async def test_corrections_are_versioned(client, admin_token):
    h = _h(admin_token)
    t = await stype(client, h, kind="weight", adjustment_type="WEIGHT")
    c = await chit(client, h, t, enrol_date=PAST.isoformat())
    day = PAST + dt.timedelta(days=5)
    await set_rate(client, h, day, "155")
    p = (await ok_pay(client, h, c, entry_kind="late", payment_date=day.isoformat()))["payments"][0]
    assert p["grams"] == "12.903"
    body = {f: p[f] for f in ("payment_date", "instalments", "amount", "rate", "mode", "reference", "agent_id",
                              "counter_no", "collection_type", "remarks")}
    same = await client.post(f"/api/schemes/payments/{p['id']}/correct", headers=k(h), json={**body, "reason": "Nothing"})
    assert same.status_code == 422
    # Rate only (Weight): grams recalculated, ₹ unchanged (₹2,000: 12.903 g at 155 -> 12.121 g at 165).
    r = await client.post(f"/api/schemes/payments/{p['id']}/correct", headers=k(h),
                          json={**body, "rate": "165", "reason": "Wrong rate typed"})
    assert r.status_code == 200, r.text
    q = r.json()["payments"][0]
    assert (q["rate"], q["grams"], q["amount"], q["version"], q["receipt_no"], q["entry_kind"]) == (
        "165.00", "12.121", "2000.00", 2, p["receipt_no"], "late")
    vs = (await client.get(f"/api/schemes/payments/{p['id']}/versions", headers=h)).json()
    assert [(v["version"], v["grams"], v["reason"]) for v in vs] == [(1, "12.903", ""), (2, "12.121", "Wrong rate typed")]
    late_bad = await client.post(f"/api/schemes/payments/{p['id']}/correct", headers=k(h),
                                 json={**body, "rate": "165", "payment_date": TODAY.isoformat(), "reason": "Date fix"})
    assert late_bad.status_code == 422
    v = await client.post(f"/api/schemes/payments/{p['id']}/void", headers=k(h), json={"reason": "Wrong chit"})
    assert v.status_code == 200
    d = v.json()
    assert (d["payments"][0]["status"], d["dues_paid"], d["grams"], d["principal"]) == ("cancelled", 0, "0.000", "0.00")
    again = await client.post(f"/api/schemes/payments/{p['id']}/correct", headers=k(h),
                              json={**body, "rate": "160", "reason": "After void"})
    assert again.status_code == 409


async def test_due_offset_credibility_gifts_and_cancel(client, admin_token):
    h = _h(admin_token)
    c = await chit(client, h, enrol_date=PAST.isoformat(), source_ref="WS50002")
    d = (await client.post(f"/api/schemes/chits/{c['id']}/due-offset", headers=k(h),
                           json={"due_offset": 2, "reason": "Two dues paid in the old system"})).json()
    assert (d["due_offset"], d["dues_paid"], d["next_due_no"]) == (2, 2, 3)
    d = await ok_pay(client, h, c)
    assert (d["payments"][0]["due_from"], d["dues_paid"]) == (3, 3)
    too = await client.post(f"/api/schemes/chits/{c['id']}/due-offset", headers=k(h),
                            json={"due_offset": 5, "reason": "Too many dues"})
    assert too.status_code == 422
    d = (await client.post(f"/api/schemes/chits/{c['id']}/credibility", headers=k(h),
                           json={"credibility": "good", "reason": "Pays on time"})).json()
    assert d["credibility"] == "good"
    assert [e["kind"] for e in d["events"]] == ["enrolled", "due_updated", "payment", "credibility"]
    g = await client.post(f"/api/schemes/chits/{c['id']}/gifts", headers=k(h), json={"item": "Silver coin", "quantity": 1})
    assert g.status_code == 201 and g.json()["gift_status"] == "Issued"
    gid = g.json()["gifts"][0]["id"]
    gc = await client.post(f"/api/schemes/gifts/{gid}/cancel", headers=k(h), json={"reason": "Given by mistake"})
    assert gc.status_code == 200 and gc.json()["gifts"][0]["status"] == "cancelled" and gc.json()["gift_status"] == "Not issued"
    # A chit with money is never cancelled.
    cx = await client.post(f"/api/schemes/chits/{c['id']}/cancel", headers=k(h), json={"reason": "Mistake here"})
    assert cx.status_code == 409
    empty = await chit(client, h)
    cx = await client.post(f"/api/schemes/chits/{empty['id']}/cancel", headers=k(h), json={"reason": "Wrong customer"})
    assert cx.status_code == 200 and cx.json()["status"] == "cancelled"
    assert (await pay(client, h, empty)).status_code == 409


async def test_list_filters_and_summary(client, admin_token):
    h = _h(admin_token)
    t = await stype(client, h)
    cust = await customer(client, h, name="Listed Member")
    a = await chit(client, h, t, cust=cust)
    await ok_pay(client, h, a)
    late = await chit(client, h, t, cust=cust, enrol_date=PAST.isoformat())   # every due before today is open
    r = (await client.get("/api/schemes/chits", headers=h, params={"scheme_type_id": t["id"]})).json()
    assert r["total"] == 2 and r["summary"]["principal"] == "2000.00"
    od = (await client.get("/api/schemes/chits", headers=h,
                           params={"scheme_type_id": t["id"], "progress": "overdue"})).json()
    assert [x["id"] for x in od["items"]] == [late["id"]]
    assert od["items"][0]["progress"].startswith("Maturity reached")
    s = (await client.get("/api/schemes/chits", headers=h,
                          params={"customer_id": cust, "sort_by": "principal", "sort_dir": "desc"})).json()
    assert [x["id"] for x in s["items"]] == [a["id"], late["id"]]
    q = (await client.get("/api/schemes/chits", headers=h, params={"search": a["chit_no"]})).json()
    assert [x["id"] for x in q["items"]] == [a["id"]]


async def test_day_book_lists_collections_by_entry_kind(client, admin_token):
    h = _h(admin_token)
    cust = await customer(client, h, name="Day Book Member")
    m = await chit(client, h, cust=cust)
    cur = (await ok_pay(client, h, m, mode="UPI"))["payments"][0]
    t = await stype(client, h, kind="weight", adjustment_type="WEIGHT")
    w = await chit(client, h, t, cust=cust, enrol_date=PAST.isoformat())
    late = (await ok_pay(client, h, w, entry_kind="late", payment_date=(PAST + dt.timedelta(days=1)).isoformat(),
                         rate="150"))["payments"][0]
    await ok_pay(client, h, w, entry_kind="imported", payment_date=PAST.isoformat(), rate="140")
    gone = (await ok_pay(client, h, m))["payments"][1]
    await client.post(f"/api/schemes/payments/{gone['id']}/void", headers=k(h), json={"reason": "Wrong chit"})

    async def rows(day):
        r = await client.get("/api/reports/day-book", headers=h, params={
            "date_from": day.isoformat(), "date_to": day.isoformat(), "source": "scheme", "search": "Day Book Member"})
        assert r.status_code == 200, r.text
        return [(x["doc_no"], x["txn_type"], x["money_in"], x["mode"]) for x in r.json()["rows"]]
    # The late entry is money in today (the day it was entered); the imported row and the void never count.
    assert sorted(await rows(TODAY)) == sorted([(cur["receipt_no"], "Scheme payment", "2000.00", "UPI"),
                                                (late["receipt_no"], "Scheme payment (entered later)", "2000.00", "Cash")])
    assert await rows(PAST + dt.timedelta(days=1)) == []
    # A staff member without scheme:read sees neither the rows nor the source.
    staff = await _staff_login(client, h, ["sale:read"], name="Day Book Staff")
    r = (await client.get("/api/reports/day-book", headers=_h(staff["access"]), params={
        "date_from": TODAY.isoformat(), "date_to": TODAY.isoformat()})).json()
    assert "Savings Scheme" in r["hidden_sources"]

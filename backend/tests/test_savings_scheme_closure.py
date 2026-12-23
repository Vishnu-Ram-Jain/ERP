"""Savings Scheme, Batch B (owner approval 2026-12-23): bonus eligibility, maturity and early closure,
the disbursement (Dis. ID), cancelling an unused closure, the refund exception and the Day Book."""
import datetime as dt
from decimal import Decimal

import pytest

from app.modules.schemes import rules
from tests._idem import new_key
from tests.test_purchase_transaction_type import _h
from tests.test_qa_regressions import _staff_login
from tests.test_sales import customer
from tests.test_savings_scheme import TODAY, chit, k, ok_pay, set_rate, stype

pytestmark = pytest.mark.asyncio
D = Decimal


def months_ago(n: int) -> dt.date:
    return rules.add_months(TODAY, -n)


async def matured(client, h, t, *, pays, cust=None):
    """A chit enrolled ``months`` months ago (so matured today), with late entries on the given days."""
    c = await chit(client, h, t, cust=cust, enrol_date=months_ago(t["months"]).isoformat())
    for day, kw in pays:
        await ok_pay(client, h, c, entry_kind="late", payment_date=day.isoformat(), **kw)
    return c


async def close(client, h, c, key=None, **kw):
    body = {"closure_type": "maturity", "basis": "INR", **kw}
    return await client.post(f"/api/schemes/chits/{c['id']}/close", headers=k(h, key), json=body)


async def test_rules_lateness_split_and_cost():
    e = dt.date(2026, 1, 10)
    assert rules.late_dues(e, None, [(dt.date(2026, 5, 1), 1, 1)]) == []
    assert rules.late_dues(e, 5, [(dt.date(2026, 1, 15), 1, 1), (dt.date(2026, 2, 16), 2, 3)]) == [2]
    assert rules.late_dues(e, 0, [(dt.date(2026, 1, 1), 1, 3)]) == []                 # paid in advance
    assert rules.split_out(D("150"), D("100"), D("30"), D("500")) == (D("100"), D("30"), D("20"))
    assert rules.split_out(D("900"), D("0"), D("30"), D("500")) == (D("0"), D("30"), D("500"))
    # Cost basis of principal grams, the owner's reconciliation: 27.582 g of 60.665 g bought for ₹10,000.
    assert rules.cost_share(D("27.582"), D("60.665"), D("10000")) == D("4546.61")
    assert rules.cost_share(D("4.500"), D("4.500"), D("741.78")) == D("741.78")


async def test_money_maturity_closure_with_bonus_and_offer(client, admin_token):
    h = _h(admin_token)
    t = await stype(client, h, months=3, bonus_type="instalments", bonus_value="1")
    c = await matured(client, h, t, pays=[(months_ago(3), {}), (months_ago(2), {}), (months_ago(1), {})])
    p = (await client.get(f"/api/schemes/chits/{c['id']}/closure", headers=h)).json()
    assert (p["closure_type"], p["bonus_eligible"], p["bonus"], p["principal_cost"], p["blocked"]) == (
        "maturity", True, "2000.00", "6000.00", "")
    assert p["options"][0]["value_inr"] == "8000.00"
    bad = await close(client, h, c, closure_type="early")
    assert bad.status_code == 409 and bad.json()["details"]["closure_type"] == "maturity"
    assert (await close(client, h, c, basis="WEIGHT")).status_code == 422
    no_reason = await close(client, h, c, offer_amount="250")
    assert no_reason.status_code == 422 and "offer_reason" in no_reason.json()["details"]["field_errors"]
    key = new_key()
    r = await close(client, h, c, key, offer_amount="250", offer_reason="Festival offer")
    assert r.status_code == 200, r.text
    again = await close(client, h, c, key, offer_amount="250", offer_reason="Festival offer")
    assert again.status_code == 200 and again.json()["disbursement"]["id"] == r.json()["disbursement"]["id"]
    d = r.json()
    ds = d["disbursement"]
    assert (d["status"], d["progress"], d["disb_no"]) == ("closed", "Completed", ds["disb_no"])
    assert ds["disb_no"].startswith("M") and "DISB" in ds["disb_no"] and len(ds["disb_no"]) >= 13
    assert (ds["closure_type"], ds["basis"], ds["principal_left"], ds["bonus_left"], ds["offer_left"], ds["available_inr"],
            ds["bonus_value"], ds["cost_left"], ds["refundable"]) == (
        "maturity", "INR", "6000.00", "2000.00", "250.00", "8250.00", "2000.00", "6000.00", None)
    # A closed chit takes no payment and keeps its receipts.
    assert (await client.post(f"/api/schemes/chits/{c['id']}/payments", headers=k(h), json={"amount": "2000", "mode": "Cash"})).status_code == 409
    pid = d["payments"][0]["id"]
    assert (await client.post(f"/api/schemes/payments/{pid}/void", headers=k(h), json={"reason": "Too late now"})).status_code == 409
    lst = (await client.get("/api/schemes/chits", headers=h, params={"status": "closed", "search": c["chit_no"]})).json()
    assert [(x["progress"], x["disb_no"]) for x in lst["items"]] == [("Completed", ds["disb_no"])]


async def test_late_payment_forfeits_the_bonus(client, admin_token):
    h = _h(admin_token)
    t = await stype(client, h, months=2, bonus_type="flat", bonus_value="300", late_rule="within_days", late_days=3)
    # Due 2 falls one month after enrolment; it is paid 10 days later.
    c = await matured(client, h, t, pays=[(months_ago(2), {}), (months_ago(1) + dt.timedelta(days=10), {})])
    p = (await client.get(f"/api/schemes/chits/{c['id']}/closure", headers=h)).json()
    assert (p["closure_type"], p["bonus_eligible"], p["late_dues"], p["bonus"]) == ("maturity", False, [2], "0.00")
    d = (await close(client, h, c)).json()["disbursement"]
    assert (d["bonus_left"], d["bonus_value"], d["available_inr"]) == ("0.00", "0.00", "4000.00")


async def test_weight_closure_bases_and_early_closure(client, admin_token):
    h = _h(admin_token)
    t = await stype(client, h, kind="weight", adjustment_type="NO_WT_WA_MC", months=2, bonus_type="flat", bonus_value="1")
    d1, d2 = months_ago(2), months_ago(1)
    await set_rate(client, h, d1, "160")
    await set_rate(client, h, d2, "170")
    pays = [(d1, {}), (d2, {})]                       # 12.500 g + 11.765 g = 24.265 g for ₹4,000
    w = await matured(client, h, t, pays=pays)
    p = (await client.get(f"/api/schemes/chits/{w['id']}/closure", headers=h)).json()
    assert (p["principal_grams"], p["bonus"], [o["basis"] for o in p["options"]]) == ("24.265", "1.000", ["WEIGHT", "INR"])
    r = await close(client, h, w, basis="WEIGHT", rate="172.87")
    assert r.status_code == 200, r.text
    d = r.json()["disbursement"]
    assert (d["basis"], d["principal_left"], d["bonus_left"], d["available_grams"], d["rate"], d["bonus_value"],
            d["cost_left"], d["principal_cost"]) == (
        "WEIGHT", "24.265", "1.000", "25.265", "172.87", "172.87", "4000.00", "4000.00")
    # The same chit taken in rupees: principal and bonus valued apart at the closing rate.
    x = await matured(client, h, t, pays=pays)
    d = (await close(client, h, x, basis="INR", rate="172.87")).json()["disbursement"]
    # 24.265 x 172.87 = 4,194.69; 25.265 x 172.87 = 4,367.56; bonus 172.87.
    assert (d["principal_left"], d["bonus_left"], d["available_inr"], d["bonus_value"], d["cost_left"]) == (
        "4194.69", "172.87", "4367.56", "172.87", "4000.00")
    # Early: one of two instalments, enrolled today. The money paid in, as rupees; no grams, bonus or offer.
    e = await chit(client, h, t)
    await ok_pay(client, h, e, rate="150.50")
    p = (await client.get(f"/api/schemes/chits/{e['id']}/closure", headers=h)).json()
    assert (p["closure_type"], p["bonus_reason"], len(p["options"])) == ("early", "Early closure: principal only", 1)
    assert (await close(client, h, e, closure_type="early", basis="WEIGHT")).status_code == 422
    assert (await close(client, h, e, closure_type="early", offer_amount="50", offer_reason="Not allowed")).status_code == 422
    assert (await close(client, h, e, closure_type="early", rate="150")).status_code == 422
    d = (await close(client, h, e, closure_type="early")).json()["disbursement"]
    assert (d["closure_type"], d["basis"], d["available_inr"], d["principal_grams"], d["bonus_value"]) == (
        "early", "INR", "2000.00", "13.289", "0.00")


async def test_closure_cancel_and_refund(client, admin_token):
    h = _h(admin_token)
    t = await stype(client, h, months=3, refund_allowed=True, bonus_type="flat", bonus_value="500")
    cust = await customer(client, h, name="Refund Member")
    c = await chit(client, h, t, cust=cust)
    await ok_pay(client, h, c)
    d = (await close(client, h, c, closure_type="early")).json()["disbursement"]
    assert d["can_cancel"] and d["refundable"] == "2000.00"
    r = await client.post(f"/api/schemes/disbursements/{d['id']}/cancel", headers=k(h), json={"reason": "Closed by mistake"})
    assert r.status_code == 200 and r.json()["status"] == "active" and r.json()["disbursement"] is None
    assert r.json()["past_disbursements"] == [d["disb_no"]]
    await ok_pay(client, h, c)                                      # active again: takes payments
    d2 = (await close(client, h, c, closure_type="early")).json()["disbursement"]
    assert d2["disb_no"] != d["disb_no"] and d2["available_inr"] == "4000.00"     # never reused
    staff = await _staff_login(client, h, ["scheme:read"], name="Refund Staff")
    assert (await client.post(f"/api/schemes/disbursements/{d2['id']}/refund", headers=k(_h(staff["access"])),
                              json={"mode": "Cash", "reason": "Customer moving away"})).status_code == 403
    bad = await client.post(f"/api/schemes/disbursements/{d2['id']}/refund", headers=k(h),
                            json={"mode": "Customer Balance", "reason": "Customer moving away"})
    assert bad.status_code == 422
    rf = await client.post(f"/api/schemes/disbursements/{d2['id']}/refund", headers=k(h),
                           json={"mode": "UPI", "reference": "UTR9", "reason": "Customer moving away"})
    assert rf.status_code == 200, rf.text
    x = rf.json()["disbursement"]
    assert (x["use_status"], x["available_inr"], x["refundable"], x["can_cancel"], x["entries"][0]["amount"]) == (
        "Refunded", "0.00", "0.00", False, "4000.00")
    assert rf.json()["progress"] == "Refunded"
    assert (await client.post(f"/api/schemes/disbursements/{d2['id']}/cancel", headers=k(h),
                              json={"reason": "Too late now"})).status_code == 409
    assert (await client.post(f"/api/schemes/disbursements/{d2['id']}/refund", headers=k(h),
                              json={"mode": "Cash", "reason": "Second time"})).status_code == 409
    # Day Book: the collections in, the refund out (closure itself is not money).
    db = (await client.get("/api/reports/day-book", headers=h, params={
        "date_from": TODAY.isoformat(), "date_to": TODAY.isoformat(), "source": "scheme", "search": "Refund Member"})).json()
    assert sorted((x["txn_type"], x["money_in"], x["money_out"]) for x in db["rows"]) == sorted([
        ("Scheme payment", "2000.00", "0.00"), ("Scheme payment", "2000.00", "0.00"), ("Scheme refund", "0.00", "4000.00")])
    # No refunds unless the scheme allows them.
    t2 = await stype(client, h, months=3)
    c2 = await chit(client, h, t2)
    await ok_pay(client, h, c2)
    d3 = (await close(client, h, c2, closure_type="early")).json()["disbursement"]
    assert d3["refundable"] is None
    no = await client.post(f"/api/schemes/disbursements/{d3['id']}/refund", headers=k(h), json={"mode": "Cash", "reason": "Not allowed"})
    assert no.status_code == 409


async def test_weight_refund_pays_the_cost_basis(client, admin_token):
    h = _h(admin_token)
    t = await stype(client, h, kind="weight", adjustment_type="WEIGHT", months=2, refund_allowed=True)
    d1, d2 = months_ago(2), months_ago(1)
    await set_rate(client, h, d1, "160")
    await set_rate(client, h, d2, "170")
    w = await matured(client, h, t, pays=[(d1, {}), (d2, {})])
    d = (await close(client, h, w, basis="WEIGHT", rate="150")).json()["disbursement"]
    assert (d["refundable"], d["available_grams"]) == ("4000.00", "24.265")      # P10: what was paid, not 24.265 x 150
    x = (await client.post(f"/api/schemes/disbursements/{d['id']}/refund", headers=k(h),
                           json={"mode": "Cash", "reason": "Customer request"})).json()["disbursement"]
    e = x["entries"][0]
    assert (e["principal"], e["cost"], e["amount"], x["available_grams"]) == ("24.265", "4000.00", "4000.00", "0.000")


async def test_closure_permissions(client, admin_token):
    h = _h(admin_token)
    t = await stype(client, h, months=3)
    c = await chit(client, h, t)
    await ok_pay(client, h, c)
    staff = await _staff_login(client, h, ["scheme:read", "scheme:close"], name="Close Staff")
    sh = _h(staff["access"])
    assert (await close(client, sh, c, closure_type="early", offer_amount="10", offer_reason="Not mine")).status_code == 403
    r = await close(client, sh, c, closure_type="early")
    assert r.status_code == 200
    did = r.json()["disbursement"]["id"]
    assert (await client.post(f"/api/schemes/disbursements/{did}/cancel", headers=k(sh), json={"reason": "No right"})).status_code == 403
    empty = await chit(client, h, t)
    assert (await close(client, h, empty, closure_type="early")).status_code == 409

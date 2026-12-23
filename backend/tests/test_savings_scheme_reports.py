"""Savings Scheme, Batch D (owner approval 2026-12-23): the ten scheme reports, the Scheme Liability as of a date,
the scheme lines of the Profit & Loss (P7), the customer's scheme statement, the dashboard and the permissions.

The test database is shared by the whole run, so each test reads its own chits (search) or the change it made.
"""
import datetime as dt
from decimal import Decimal

import pytest

from app.modules.schemes import rules
from tests.test_purchase_transaction_type import _ctx, _h
from tests.test_qa_regressions import _staff_login
from tests.test_sales import cancel, customer, save
from tests.test_savings_scheme import PAST, TODAY, chit, k, ok_pay, set_rate, stype
from tests.test_savings_scheme_closure import close, matured, months_ago
from tests.test_savings_scheme_redemption import closed, ring, scheme_bill

pytestmark = pytest.mark.asyncio
D = Decimal
YESTERDAY = TODAY - dt.timedelta(days=1)


async def rep(client, h, name, **params):
    r = await client.get(f"/api/reports/scheme/{name}", headers=h, params=params)
    assert r.status_code == 200, r.text
    return r.json()


async def liab(client, h, chit_no, as_of=TODAY, **kw):
    r = await rep(client, h, "liability", as_of=as_of.isoformat(), search=chit_no, **kw)
    return r["items"][0] if r["items"] else None


async def pl(client, h):
    r = await client.get("/api/reports/profit-loss", headers=h,
                         params={"date_from": TODAY.isoformat(), "date_to": TODAY.isoformat()})
    assert r.status_code == 200, r.text
    return r.json()


async def test_collections_report_entry_kinds_voids_and_posting_basis(client, admin_token):
    h = _h(admin_token)
    c = await chit(client, h, enrol_date=PAST.isoformat())
    await ok_pay(client, h, c, entry_kind="imported", payment_date=PAST.isoformat(), source_ref="Z-1")
    await ok_pay(client, h, c, entry_kind="late", payment_date=(PAST + dt.timedelta(days=31)).isoformat())
    cur = (await ok_pay(client, h, c, mode="UPI"))["payments"]
    void = [p for p in cur if p["entry_kind"] == "current"][0]
    await ok_pay(client, h, c)
    await client.post(f"/api/schemes/payments/{void['id']}/void", headers=k(h), json={"reason": "Wrong chit entered"})
    r = await rep(client, h, "collections", date_from=PAST.isoformat(), date_to=TODAY.isoformat(), search=c["chit_no"])
    s = r["summary"]
    assert (r["total"], s["receipts"], s["amount"], s["voided"]) == (4, 3, "6000.00", 1)
    assert (s["current_receipts"], s["late_receipts"], s["imported_receipts"]) == (1, 1, 1)
    assert [m["mode"] for m in s["by_mode"]] == ["Cash"]
    # The Day Book basis: imported history is never posted; the late entry posts today (its entry day).
    p = await rep(client, h, "collections", date_from=TODAY.isoformat(), date_to=TODAY.isoformat(), basis="posting",
                  search=c["chit_no"], status="active")
    assert sorted(x["entry_kind"] for x in p["items"]) == ["current", "late"]
    assert (await client.get("/api/reports/scheme/collections", headers=h, params={
        "date_from": TODAY.isoformat(), "date_to": (TODAY + dt.timedelta(days=1)).isoformat()})).status_code == 422


async def test_liability_as_of_a_date_rebuilds_versions_voids_and_closures(client, admin_token):
    h = _h(admin_token)
    # Weight: a late receipt corrected today (rate 155 -> 165) and then voided.
    t = await stype(client, h, kind="weight", adjustment_type="WEIGHT")
    w = await chit(client, h, t, enrol_date=PAST.isoformat())
    day = PAST + dt.timedelta(days=5)
    await set_rate(client, h, day, "155")
    p = (await ok_pay(client, h, w, entry_kind="late", payment_date=day.isoformat()))["payments"][0]
    body = {f: p[f] for f in ("payment_date", "instalments", "amount", "rate", "mode", "reference", "agent_id",
                              "counter_no", "collection_type", "remarks")}
    r = await client.post(f"/api/schemes/payments/{p['id']}/correct", headers=k(h), json={**body, "rate": "165",
                                                                                          "reason": "Wrong rate typed"})
    assert r.status_code == 200, r.text
    await set_rate(client, h, TODAY, "150.50")
    now = await liab(client, h, w["chit_no"])
    assert (now["state"], now["principal_cost"], now["principal_grams"], now["available_grams"], now["value_inr"],
            now["unrealised"]) == ("open", "2000.00", "12.121", "12.121", "1824.21", "-175.79")
    before = await liab(client, h, w["chit_no"], as_of=day)        # the books on that day: the version then known
    assert (before["principal_grams"], before["available_inr"]) == ("12.903", "0.00")
    assert await liab(client, h, w["chit_no"], as_of=day - dt.timedelta(days=1)) is None    # not paid yet
    await client.post(f"/api/schemes/payments/{p['id']}/void", headers=k(h), json={"reason": "Wrong chit entered"})
    assert await liab(client, h, w["chit_no"]) is None
    assert (await liab(client, h, w["chit_no"], as_of=YESTERDAY))["principal_grams"] == "12.903"

    # Money, matured not closed (P11): principal + earned bonus, bonus not yet in the P&L.
    mt = await stype(client, h, months=3, bonus_type="instalments", bonus_value="1")
    m = await matured(client, h, mt, pays=[(months_ago(3), {}), (months_ago(2), {}), (months_ago(1), {})])
    x = await liab(client, h, m["chit_no"])
    assert (x["state"], x["state_label"], x["principal_cost"], x["bonus"], x["bonus_unrecognised"], x["available_inr"]) == (
        "matured", "Matured – not closed", "6000.00", "2000.00", "2000.00", "8000.00")
    y = await liab(client, h, m["chit_no"], as_of=YESTERDAY)
    if YESTERDAY < dt.date.fromisoformat(m["maturity_date"]):
        assert (y["state"], y["bonus"], y["available_inr"]) == ("open", "0.00", "6000.00")
    pl0 = await pl(client, h)
    d = (await close(client, h, m, offer_amount="250", offer_reason="Festival offer")).json()["disbursement"]
    x = await liab(client, h, m["chit_no"])
    assert (x["state"], x["disb_no"], x["opening_inr"], x["bonus_unrecognised"], x["available_inr"]) == (
        "closed", d["disb_no"], "8250.00", "0.00", "8250.00")
    assert (await liab(client, h, m["chit_no"], as_of=YESTERDAY))["state"] != "closed"
    pl1 = await pl(client, h)
    assert D(pl1["scheme_benefits"]) - D(pl0["scheme_benefits"]) == D("2250.00")
    assert D(pl0["net_profit"]) - D(pl1["net_profit"]) == D("2250.00")
    month = [x for x in pl1["by_month"] if x["month"] == TODAY.strftime("%Y-%m")][0]
    assert (month["scheme_costs"], month["net_profit"]) == (pl1["scheme_costs"], pl1["net_profit"])
    # Cancelling the unused closure the same day takes the benefit back out and the chit is matured again.
    await client.post(f"/api/schemes/disbursements/{d['id']}/cancel", headers=k(h), json={"reason": "Closed by mistake"})
    assert D((await pl(client, h))["scheme_benefits"]) == D(pl0["scheme_benefits"])
    assert (await liab(client, h, m["chit_no"]))["state"] == "matured"
    c = await rep(client, h, "closures", date_from=TODAY.isoformat(), date_to=TODAY.isoformat(), search=m["chit_no"])
    assert (c["total"], c["summary"]["closures"], c["summary"]["cancelled"], c["items"][0]["status"]) == (1, 0, 1, "cancelled")


async def test_uses_register_unused_liability_pl_and_statement(client, admin_token):
    h = _h(admin_token)
    ctx = await _ctx(client, h)
    await set_rate(client, h, TODAY, "150.50")
    cust = await customer(client, h, name="Scheme Report Buyer")
    did = await closed(client, h, cust)
    from tests.test_savings_scheme_redemption import disb
    disb_no = (await disb(client, h, did)).disb_no
    pl0 = await pl(client, h)
    s = await save(client, h, scheme_bill(cust, [await ring(client, h, ctx)], did))
    assert s.status_code == 201, s.text
    sale = s.json()
    mv = await rep(client, h, "disbursements", date_from=TODAY.isoformat(), date_to=TODAY.isoformat(), search=disb_no)
    u = mv["items"][0]
    assert (mv["total"], u["kind"], u["source_type"], u["reference"], u["amount"], u["grams"], u["waiver"], u["rounding"],
            u["reversed"]) == (1, "use", "sale", sale["bill_no"], "1433.86", "9.527", "320.40", "0.05", False)
    un = await rep(client, h, "unused", search=disb_no)
    assert (un["items"][0]["available_grams"], un["items"][0]["value_today"], un["items"][0]["age_days"]) == (
        "0.440", "66.22", 0)
    cost_left = D("1500") - rules.cost_share(D("9.527"), D("9.967"), D("1500"))
    li = await liab(client, h, (await disb(client, h, did)).disb_no)
    assert (li["state"], li["available_grams"], li["principal_cost"], li["used_inr"], li["value_inr"]) == (
        "closed", "0.440", str(cost_left), "1433.86", "66.22")
    # P&L (P7): the rate difference of the principal grams used, and the stored rounding; the waiver is a
    # sales discount only.
    pl1 = await pl(client, h)
    used_cost = rules.cost_share(D("9.527"), D("9.967"), D("1500"))
    rate_diff = (D("9.527") * D("150.50")).quantize(D("0.01")) - used_cost
    assert D(pl1["scheme_rate_difference"]) - D(pl0["scheme_rate_difference"]) == rate_diff
    assert D(pl1["scheme_rounding"]) - D(pl0["scheme_rounding"]) == D("0.05")
    assert D(pl1["discount"]) - D(pl0["discount"]) == D("320.40")
    x = await cancel(client, h, sale["id"], items_returned=True)
    assert x.status_code == 200, x.text
    mv = await rep(client, h, "disbursements", date_from=TODAY.isoformat(), date_to=TODAY.isoformat(), search=disb_no)
    assert sorted((i["kind"], i["reversed"]) for i in mv["items"]) == [("reversal", False), ("use", True)]
    assert (mv["summary"]["net_used"], mv["summary"]["waiver"], mv["summary"]["rounding"]) == ("0.00", "0.00", "0.00")
    pl2 = await pl(client, h)
    assert (pl2["scheme_rate_difference"], pl2["scheme_rounding"]) == (pl0["scheme_rate_difference"], pl0["scheme_rounding"])
    assert (await liab(client, h, disb_no))["available_grams"] == "9.967"


async def test_customer_statement_follows_every_movement(client, admin_token):
    h = _h(admin_token)
    ctx = await _ctx(client, h)
    cust = await customer(client, h, name="Statement Member")
    t = await stype(client, h, months=3, bonus_type="instalments", bonus_value="1", refund_allowed=True)
    m = await matured(client, h, t, cust=cust, pays=[(months_ago(3), {}), (months_ago(2), {}), (months_ago(1), {})])
    d = (await close(client, h, m, offer_amount="250", offer_reason="Festival offer")).json()["disbursement"]
    s = await save(client, h, scheme_bill(cust, [await ring(client, h, ctx)], d["id"]))
    assert s.status_code == 201, s.text
    st = (await client.get(f"/api/schemes/customers/{cust}/statement", headers=h)).json()
    rows = [(r["document"], r["cash"], r["inr"], r["balance_inr"]) for r in st["rows"]]
    assert rows[:3] == [(rows[0][0], "2000.00", "2000.00", "2000.00"), (rows[1][0], "2000.00", "2000.00", "4000.00"),
                        (rows[2][0], "2000.00", "2000.00", "6000.00")]
    assert rows[3] == (d["disb_no"], "0.00", "2250.00", "8250.00")
    assert rows[4][1:] == ("0.00", "-1763.88", "6486.12")
    assert (st["received"], st["refunded"], st["available_inr"]) == ("6000.00", "0.00", "6486.12")
    assert [c["chit_no"] for c in st["chits"]] == [m["chit_no"]]
    rf = await client.post(f"/api/schemes/disbursements/{d['id']}/refund", headers=k(h),
                           json={"mode": "Cash", "reason": "Customer moving away"})
    assert rf.status_code == 200, rf.text
    st = (await client.get(f"/api/schemes/customers/{cust}/statement", headers=h)).json()
    last = st["rows"][-1]
    assert (st["refunded"], st["available_inr"], last["balance_inr"]) == (rf.json()["disbursement"]["entries"][-1]["amount"],
                                                                          "0.00", "0.00")
    # The bill used the offer, then the bonus (250 + 1,513.88); the refund pays the principal and forfeits the
    # 486.12 of bonus left.
    li = await liab(client, h, m["chit_no"], settled="true")
    assert (li["available_inr"], li["refunded_inr"], li["forfeited_inr"], li["used_inr"]) == (
        "0.00", "6000.00", "486.12", "1763.88")


async def test_chit_views_gifts_employees_dashboard_and_permissions(client, admin_token):
    h = _h(admin_token)
    staff = await _staff_login(client, h, ["scheme:read"], name="Scheme Agent")
    sh = _h(staff["access"])
    dash0 = (await client.get("/api/schemes/dashboard", headers=h,
                              params={"date_from": TODAY.isoformat(), "date_to": TODAY.isoformat()})).json()
    t = await stype(client, h, months=6)
    late = await chit(client, h, t, enrol_date=PAST.isoformat(), employee_id=staff["emp_id"])
    fresh = await chit(client, h, t, employee_id=staff["emp_id"])
    await ok_pay(client, h, fresh, agent_id=staff["emp_id"])
    pend = await rep(client, h, "chits", view="pending", search=late["chit_no"])
    row = pend["items"][0]
    assert row["dues_overdue"] >= 1 and D(row["overdue_amount"]) == D("2000") * row["dues_overdue"]
    assert {"pending_chits", "pending_dues", "pending_amount"} <= set(pend["summary"])
    mat = await rep(client, h, "chits", view="maturity", maturity_from=fresh["maturity_date"],
                    maturity_to=fresh["maturity_date"], search=fresh["chit_no"])
    assert [r["chit_no"] for r in mat["items"]] == [fresh["chit_no"]]
    assert (await rep(client, h, "chits", view="gifts_pending", search=fresh["chit_no"]))["total"] == 1
    g = await client.post(f"/api/schemes/chits/{fresh['id']}/gifts", headers=k(h), json={"item": "Silver coin"})
    assert g.status_code == 201, g.text
    assert (await rep(client, h, "chits", view="gifts_pending", search=fresh["chit_no"]))["total"] == 0
    gr = await rep(client, h, "gifts", date_from=TODAY.isoformat(), date_to=TODAY.isoformat(), search=fresh["chit_no"])
    assert (gr["total"], gr["items"][0]["item"], gr["summary"]["quantity"]) == (1, "Silver coin", 1)
    emp = await rep(client, h, "employees", date_from=PAST.isoformat(), date_to=TODAY.isoformat())
    mine = [e for e in emp if e["employee"].startswith("Scheme Agent")][0]
    assert (mine["enrolments"], mine["enrolled_instalment"], mine["receipts"], mine["collected"]) == (2, "4000.00", 1, "2000.00")
    dash = (await client.get("/api/schemes/dashboard", headers=sh,
                             params={"date_from": TODAY.isoformat(), "date_to": TODAY.isoformat()})).json()
    assert dash["active_chits"] - dash0["active_chits"] == 2
    assert D(dash["today_amount"]) - D(dash0["today_amount"]) == D("2000.00")
    assert D(dash["money_held"]) - D(dash0["money_held"]) == D("2000.00")
    assert dash["pending_gifts"] - dash0["pending_gifts"] == 1          # the late chit has no gift
    assert dash["overdue_chits"] - dash0["overdue_chits"] == 1
    # Permissions: reports need report:scheme (never given automatically); the statement and dashboard scheme:read.
    for name in ("collections", "closures", "disbursements", "gifts", "employees"):
        assert (await client.get(f"/api/reports/scheme/{name}", headers=sh, params={
            "date_from": TODAY.isoformat(), "date_to": TODAY.isoformat()})).status_code == 403
    for name, params in (("unused", {}), ("liability", {"as_of": TODAY.isoformat()}), ("chits", {"view": "active"})):
        assert (await client.get(f"/api/reports/scheme/{name}", headers=sh, params=params)).status_code == 403
    assert (await client.get(f"/api/schemes/customers/{late['customer_id']}/statement", headers=sh)).status_code == 200
    none = await _staff_login(client, h, ["customer:read"], name="No Scheme")
    nh = _h(none["access"])
    assert (await client.get("/api/schemes/dashboard", headers=nh, params={
        "date_from": TODAY.isoformat(), "date_to": TODAY.isoformat()})).status_code == 403
    assert (await client.get(f"/api/schemes/customers/{late['customer_id']}/statement", headers=nh)).status_code == 403
    me = (await client.get("/api/auth/me", headers=sh)).json()
    assert "report:scheme" not in me.get("permissions", me.get("permission_codes", []))

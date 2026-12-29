"""Who can be named on a record of a branch: only the employees who work there (owner 2026-12-29)."""
import pytest

from tests import _employee
from tests._branches import at, first_id, login, two  # noqa: F401
from tests.test_product_orders import order, post as order_post, SOON
from tests.test_purchase_transaction_type import _ctx, _h
from tests.test_sales import bill, customer, save, saved, weight_pieces
from tests.test_savings_scheme import chit, enrol, ok_pay, pay, stype

pytestmark = pytest.mark.asyncio


async def _options(client, h, **params) -> set[int]:
    r = await client.get("/api/employees/options", headers=h, params=params)
    assert r.status_code == 200, r.text
    return {e["id"] for e in r.json()}


async def _on_the_sale(client, h) -> set[int]:
    return {e["id"] for e in (await client.get("/api/sales/context", headers=h)).json()["employees"]}


async def test_the_lists_offer_the_people_of_the_branch(client, admin_token, two):  # noqa: F811
    h = _h(admin_token)
    here, there, both = [(await login(client, h, ["sale:read"], *b)).employee_id for b in ((two.one,), (two.two,), (two.one, two.two))]
    people = {here, there, both}
    for read in (_on_the_sale, lambda c, x: _options(c, x, here=True)):
        assert await read(client, at(h, two.one)) & people == {here, both}
        assert await read(client, at(h, two.two)) & people == {there, both}
    assert people <= await _options(client, at(h, two.one))                                      # Reports To, the filter of a report


async def test_with_one_branch_in_use_everybody_is_offered(client, admin_token):
    h = _h(admin_token)
    who = (await login(client, h, ["sale:read"], await first_id())).employee_id
    assert {who, _employee.ID} <= await _on_the_sale(client, h) and {who, _employee.ID} <= await _options(client, h, here=True)


async def test_a_person_of_another_branch_is_refused_everywhere(client, admin_token, two):  # noqa: F811
    h = _h(admin_token)
    one, other = at(h, two.one), at(h, two.two)
    away = (await login(client, h, ["sale:read"], two.two)).employee_id
    c = await _ctx(client, one)
    cust, [a, b] = await customer(client, one), await weight_pieces(client, one, c, 2)

    def refused(r):
        assert r.status_code == 422 and "active employee of this branch" in r.text, r.text
    refused(await save(client, one, bill(cust, [a], employee_id=away)))
    booked = await order(client, one, c)
    body = {"customer_id": booked["customer_id"], "delivery_date": SOON, "employee_id": away, "payments": [{"mode": "Cash", "amount": "500"}],
            "items": [{k: v for k, v in booked["items"][0].items() if k in ("description", "category_id", "subcategory_id", "qty", "estimate", "approx_wt")}]}
    refused(await order_post(client, one, "", body))
    t = await stype(client, one)
    refused(await enrol(client, one, t, cust, employee_id=away))
    member = await chit(client, one, t)
    refused(await pay(client, one, member, agent_id=away))
    refused(await client.post(f"/api/schemes/chits/{member['id']}/gifts", headers={**one, "Idempotency-Key": "gift-of-another-branch"},
                              json={"item": "Pouch", "quantity": 1, "employee_id": away, "issue_date": None, "remarks": ""}))
    # there the same person sells
    there = await _ctx(client, other)
    sold = await saved(client, other, bill(cust, await weight_pieces(client, other, there, 1), employee_id=away))
    assert sold["employee_id"] == away


async def test_a_record_keeps_who_is_on_it_after_they_left_the_branch(client, admin_token, two):  # noqa: F811
    from sqlalchemy import update

    from app.modules.branches.models import EmployeeBranch
    from tests._branches import db
    h = _h(admin_token)
    one = at(h, two.one)
    who = (await login(client, h, ["sale:read"], two.one)).employee_id
    member = await chit(client, one, employee_id=who)
    member = await ok_pay(client, one, member, agent_id=who)
    await db(lambda s: s.execute(update(EmployeeBranch).where(EmployeeBranch.employee_id == who).values(is_active=False)))

    async def details(**kw):
        return await client.put(f"/api/schemes/chits/{member['id']}", headers={**one, "Idempotency-Key": f"details-{len(str(kw))}-{member['id']}"}, json={
            "employee_id": who, "enrolment_type": member["enrolment_type"], "collection_type": member["collection_type"],
            "source_ref": "", "remark": "Moved", **kw})
    r = await details()
    assert r.status_code == 200 and (r.json()["employee_id"], r.json()["remark"]) == (who, "Moved"), r.text
    assert r.json()["employee_name"] == member["employee_name"] != ""
    r = await details(employee_id=None, remark="Nobody")
    assert r.status_code == 200 and r.json()["employee_id"] is None
    assert (await details(remark="Back again")).status_code == 422                               # chosen anew: no longer possible

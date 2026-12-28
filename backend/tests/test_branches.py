"""Branches (owner approval 2026-12-28): who may work where, checked at every request; the branch of every payment and ledger
entry; opening, pausing and closing a branch."""
import datetime as dt

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import DBAPIError

from app.audit.models import AuditLog
from app.core.exceptions import ValidationError
from app.modules.branches import manage, service, stamp
from app.modules.branches.models import Branch, EmployeeBranch
from app.modules.customers.ledger import CustomerLedgerEntry
from app.modules.customers.models import Customer
from app.modules.gst.models import GstRegistration
from app.modules.instance.models import NumberSeries
from app.modules.metal_stock.models import ShopMetalStock
from app.modules.metal_stock import service as metal_stock
from tests._branches import at, db, first_id, login, two, two_clean  # noqa: F401
from tests._required import employee_required

pytestmark = pytest.mark.asyncio
ADD = {"direction": "add", "pure_wt": "1", "reason": "Counted again"}
ADDRESS = {"address_line1": "1 Main Road", "city": "Hyderabad", "state_code": "36", "pincode": "500001", "phone": "9000000000"}


@pytest.fixture
def h(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


async def _customer() -> int:
    async def add(s):
        c = Customer(code=f"T{dt.datetime.now().timestamp()}", name="Branch customer", mobile="9876500000")
        s.add(c)
        await s.flush()
        return c.id
    return await db(add)


async def _metal(branch: int, grams: str) -> None:
    """The branch's metal stock, corrected by ``grams``."""
    async def adjust(s):
        await metal_stock.adjust(s, direction="reduce" if grams.startswith("-") else "add", pure=grams.lstrip("-"), gross=None,
                                 purity=None, day=None, reason="Counted for the test", actor=1)
    await db(adjust, branch)


def _entry(customer_id: int, amount="10.00", **kw) -> CustomerLedgerEntry:
    return CustomerLedgerEntry(customer_id=customer_id, entry_date=dt.date(2026, 5, 1), source_type="test", source_id=1,
                               operation="test", amount=amount, created_by=1, **kw)


# ------------------------------------------------------------------ one branch: nothing changes
async def test_with_one_branch_everybody_works_there_and_nothing_is_asked(client, h):
    one = await first_id()
    u = await login(client, h, ["employee:read"], linked=False)
    mine = (await client.get("/api/branches", headers=u.h)).json()
    assert [(b["id"], b["status"], b["is_default"]) for b in mine] == [(one, "open", True)]
    assert (await client.get("/api/employees", headers=u.h)).status_code == 200
    assert (await client.get("/api/employees", headers=at(u.h, "all"))).status_code == 200    # an old choice does no harm


# ------------------------------------------------------------------ two branches: checked at every request
async def test_a_person_works_only_in_their_own_branches(client, h, two):  # noqa: F811
    a = await login(client, h, ["employee:read"], two.one)
    both = await login(client, h, ["employee:read"], two.two, two.one)
    assert [b["id"] for b in (await client.get("/api/branches", headers=a.h)).json()] == [two.one]
    assert [(b["id"], b["is_default"]) for b in (await client.get("/api/branches", headers=both.h)).json()] == [
        (two.one, False), (two.two, True)]
    for who, branch, want in ((a, two.one, 200), (a, two.two, 403), (a, 999999, 403), (a, "x", 403), (a, "-1", 403),
                              (both, two.one, 200), (both, two.two, 200), (both, "all", 403), (a, "", 200), (both, "", 200)):
        r = await client.get("/api/employees", headers=at(who.h, branch))
        assert r.status_code == want, (branch, r.text)
        if want == 403:
            assert r.json()["details"] == {"branch": "not_allowed"}
    # The list and the login itself always answer, so the page can recover from an old choice.
    assert (await client.get("/api/branches", headers=at(a.h, two.two))).status_code == 200
    assert (await client.get("/api/auth/me", headers=at(a.h, two.two))).status_code == 200


async def test_a_branch_taken_away_stops_at_the_next_click(client, h, two):  # noqa: F811
    u = await login(client, h, ["employee:read"], two.one, two.two)
    assert (await client.get("/api/employees", headers=at(u.h, two.two))).status_code == 200
    await db(lambda s: s.execute(update(EmployeeBranch).where(
        EmployeeBranch.employee_id == u.employee_id, EmployeeBranch.branch_id == two.two).values(is_active=False)))
    assert (await client.get("/api/employees", headers=at(u.h, two.two))).status_code == 403


async def test_permissions_open_every_branch_and_the_figures_together(client, h, two):  # noqa: F811
    everywhere = await login(client, h, ["employee:read", "branch:all"], linked=False)
    together = await login(client, h, ["employee:read", "report:all_branches"], two.one, two.two)
    nowhere = await login(client, h, ["employee:read", "report:all_branches"], linked=False)
    assert (await client.get("/api/employees", headers=at(everywhere.h, two.two))).status_code == 200
    assert (await client.get("/api/employees", headers=at(everywhere.h, "all"))).status_code == 403
    assert (await client.get("/api/employees", headers=at(together.h, "all"))).status_code == 200
    r = await client.get("/api/employees", headers=nowhere.h)
    assert r.status_code == 403 and "No branch is assigned" in r.json()["message"]


async def test_nothing_is_saved_for_all_branches_together(client, h, two):  # noqa: F811
    r = await client.post("/api/shop-metal/adjustments", headers=at(h, "all"), json=ADD)
    assert r.status_code == 422 and "Choose one branch" in r.text


# ------------------------------------------------------------------ the branch of every payment, entry and event
async def test_each_entry_gets_the_branch_the_person_works_in(two):  # noqa: F811
    cid = await _customer()

    async def add(s):
        e = _entry(cid)
        s.add(e)
        await s.flush()
        return e.id
    first, second = await db(add, two.one), await db(add, two.two)
    got = dict((await db(lambda s: s.execute(select(CustomerLedgerEntry.id, CustomerLedgerEntry.branch_id).where(
        CustomerLedgerEntry.customer_id == cid)))).all())
    assert got == {first: two.one, second: two.two}

    async def back(s):                                      # taken back while working elsewhere: where the entry was made
        e = _entry(cid, "-10.00", reverses_id=second)
        s.add(e)
        await s.flush()
        return e.branch_id
    assert await db(back, two.one) == two.two
    with pytest.raises(ValidationError, match="Choose one branch"):                        # two branches and nobody chose
        await db(add)
    with pytest.raises(DBAPIError, match="branch of a saved record cannot be changed"):
        await db(lambda s: s.execute(update(CustomerLedgerEntry).where(CustomerLedgerEntry.id == first).values(branch_id=two.two)))


async def test_every_money_table_and_ledger_has_the_rule():
    """A new table with a branch of its own must join the list (or be named here with its reason)."""
    from app.common.models import OfBranchMixin
    not_fixed = {"old_silver_items", "shop_metal_stock"}      # goods that may move; the balance row of a branch
    fixed = {t for t, name, *_ in stamp.REFUSED_UPDATES}
    assert {m.__tablename__ for m in OfBranchMixin.__subclasses__()} - not_fixed == fixed
    assert len(stamp.MONEY) == 9


async def test_the_history_names_the_branch(client, h, two):  # noqa: F811
    r = await client.put(f"/api/branches/{two.two}", headers=at(h, two.two), json={"name": "Second", **ADDRESS})
    assert r.status_code == 200, r.text
    got = await db(lambda s: s.scalar(select(AuditLog.branch_id).where(
        AuditLog.entity_type == "branch", AuditLog.entity_id == two.two).order_by(AuditLog.id.desc()).limit(1)))
    assert got == two.two


async def test_each_branch_has_its_own_metal_stock(two):  # noqa: F811
    async def balances(s):
        return dict((await s.execute(select(ShopMetalStock.branch_id, ShopMetalStock.balance))).all())
    before = await db(balances)

    await _metal(two.two, "2.500")
    after = await db(balances)
    assert after[two.two] - before[two.two] == 2.5 and after[two.one] == before[two.one]


async def test_each_branch_has_its_own_numbers(two):  # noqa: F811
    from app.modules.instance import numbers

    async def issue(s):
        return await numbers.issue(s, numbers.EXPENSE, dt.date(2084, 4, 1), await service.current_id(s))
    made = [await db(issue, b) for b in (two.one, two.two, two.two, two.one)]
    assert made == ["EXP8485-00001", "EXP8485-02-00001", "EXP8485-02-00002", "EXP8485-00002"]
    assert await db(lambda s: numbers.last_numbers(s, [numbers.EXPENSE], "8485")) == {"EXP8485": 2, "EXP8485-02": 2}


# ------------------------------------------------------------------ employees
async def _employee(client, h, branch: int, **kw) -> dict:
    return {**await employee_required(client, h), "name": "Branch Employee", "contact_number": "9999900000", "branch_id": branch,
            "default_branch_id": branch, "designation_id": (await client.get("/api/lookups/designation", headers=h)).json()[0]["id"],
            "doj": "2026-09-13", "address1": "Manikonda", **kw}


async def test_an_employee_gets_branches_and_only_a_manager_changes_them(client, h, two):  # noqa: F811
    body = await _employee(client, h, two.one, branch_ids=[two.one, two.two])
    r = await client.post("/api/employees", headers=h, json=body)
    assert r.status_code == 201 and r.json()["branch_ids"] == [two.one, two.two], r.text
    emp = r.json()["id"]
    hr = await login(client, h, ["employee:create", "employee:update", "employee:read"], two.one)
    # HR may change everything else, and may add a person to the branch where HR works.
    r = await client.put(f"/api/employees/{emp}", headers=hr.h, json={**body, "name": "New name"})
    assert r.status_code == 200 and r.json()["branch_ids"] == [two.one, two.two], r.text
    assert (await client.post("/api/employees", headers=hr.h, json=await _employee(client, h, two.one))).status_code == 201
    for bad in ({"branch_ids": [two.one]}, {"branch_id": two.two, "default_branch_id": two.two, "branch_ids": [two.two]}):
        r = await client.put(f"/api/employees/{emp}", headers=hr.h, json={**body, **bad})
        assert r.status_code == 403 and "manage branches" in r.text
    assert (await client.post("/api/employees", headers=hr.h, json=await _employee(client, h, two.two))).status_code == 403
    r = await client.put(f"/api/employees/{emp}", headers=h, json={**body, "branch_ids": [two.one]})
    assert r.status_code == 200 and r.json()["branch_ids"] == [two.one]
    kept = await db(lambda s: s.scalar(select(func.count()).select_from(EmployeeBranch).where(EmployeeBranch.employee_id == emp)))
    assert kept == 2                                                                       # taken away, not deleted
    r = await client.put(f"/api/employees/{emp}", headers=h, json={**body, "branch_ids": [two.one, 999999]})
    assert r.status_code == 422 and "does not exist" in r.text


# ------------------------------------------------------------------ Settings → Branches
async def _named(client, h, branch_id: int) -> dict:
    return next(b for b in (await client.get("/api/branches/manage", headers=h)).json()["items"] if b["id"] == branch_id)


async def test_only_a_manager_sees_and_changes_the_branches(client, h):
    one = await first_id()
    u = await login(client, h, ["branch:read", "employee:read"], one)
    assert (await client.get("/api/branches/names", headers=u.h)).status_code == 200
    for method, path, body in (("get", "/manage", None), ("post", "", {"name": "X", **ADDRESS}), ("put", f"/{one}", {"name": "X", **ADDRESS}),
                               ("post", f"/{one}/status", {"status": "paused"}), ("delete", f"/{one}", None)):
        r = await client.request(method.upper(), f"/api/branches{path}", headers=u.h, **({"json": body} if body else {}))
        assert r.status_code == 403, (path, r.text)


async def test_the_only_open_branch_stays_open(client, h):
    one = await first_id()
    for status in ("paused", "closed"):
        r = await client.post(f"/api/branches/{one}/status", headers=h, json={"status": status})
        assert r.status_code == 409 and "only open branch" in r.text
    assert (await client.delete(f"/api/branches/{one}", headers=h)).status_code == 409


async def test_a_prepared_branch_changes_nothing_until_it_opens(client, h):
    """Added, given its people, refused while a login has no branch, opened, and never removed once used."""
    one = await first_id()
    loose = await login(client, h, ["employee:read"], linked=False)
    r = await client.post("/api/branches", headers=h, json={"name": "Third", **ADDRESS})
    assert r.status_code == 201, r.text
    new = next(b for b in r.json()["items"] if b["name"] == "Third")
    assert (new["status"], new["state"], new["number_code"]) == ("prepared", "Telangana", new["code"]) and int(new["code"]) > 1
    try:
        assert [b["id"] for b in (await client.get("/api/branches", headers=h)).json()] == [one]        # still one branch
        assert (await client.get("/api/employees", headers=loose.h)).status_code == 200
        r = await client.post(f"/api/branches/{new['id']}/status", headers=h, json={"status": "open"})
        assert r.status_code == 409 and loose.username in r.text and "every login needs a branch" in r.text
        assert loose.username in [u["username"] for u in (await client.get("/api/branches/manage", headers=h)).json()["logins_without_branch"]]
        assert (await client.post("/api/branches", headers=h, json={"name": "THIRD", **ADDRESS})).status_code == 422
    finally:
        r = await client.delete(f"/api/branches/{new['id']}", headers=h)
    assert r.status_code == 204, r.text
    row = await db(lambda s: s.get(Branch, new["id"]))
    assert row.is_deleted and row.name == f"Third (removed {new['number_code']})"            # its number is never given again
    r = await client.post("/api/branches", headers=h, json={"name": "Third", **ADDRESS})
    again = next(b for b in r.json()["items"] if b["name"] == "Third")
    assert int(again["code"]) == int(new["code"]) + 1
    assert (await client.delete(f"/api/branches/{again['id']}", headers=h)).status_code == 204


async def test_a_branch_in_another_state_is_refused(client, h):
    async def register(s):
        s.add(GstRegistration(gstin="36ABCDE1234F1Z1", legal_name="T", trade_name="T", address="A", pincode="500001",
                              state_code="36", registered_on=dt.date(2020, 1, 1), valid_from=dt.date(2020, 1, 1), change_reason="Test"))
    try:
        await db(register)
        r = await client.post("/api/branches", headers=h, json={"name": "Pune", **ADDRESS, "state_code": "27"})
        assert r.status_code == 422 and "registration" in r.text
    finally:
        await db(lambda s: s.execute(text("DELETE FROM gst_registrations WHERE change_reason = 'Test'")))


async def _nobody(_session) -> list:
    return []


async def test_pause_close_and_open_again(client, h, two_clean, monkeypatch):  # noqa: F811
    two = two_clean
    path = f"/api/branches/{two.two}/status"

    async def change(status, headers=h):
        return await client.post(path, headers=headers, json={"status": status})
    assert (await change("paused")).status_code == 200
    with pytest.raises(Exception, match="is paused"):
        await db(service.new_work_id, two.two)
    assert await db(service.current_id, two.two) == two.two                                  # begun work can be finished
    manager = await login(client, h, ["branch:manage"], two.one)
    r = await change("closed", manager.h)
    assert r.status_code == 403 and "Only the Admin" in r.text
    await _metal(two.two, "1.000")
    r = await change("closed")
    assert r.status_code == 409 and "Shop Metal Stock" in r.text, r.text
    await _metal(two.two, str(-await db(metal_stock.balance, two.two)))
    r = await change("closed")
    assert r.status_code == 200, r.text
    assert (await _named(client, h, two.two))["closed_on"]
    # Closed: still readable by the Admin, nothing can be saved there; everybody else works in the one that is left.
    assert (await client.get("/api/employees", headers=at(h, two.two))).status_code == 200
    r = await client.post("/api/shop-metal/adjustments", headers=at(h, two.two), json=ADD)
    assert r.status_code == 409 and "is closed" in r.text
    u = await login(client, h, ["employee:read"], two.two)
    assert [(b["id"], b["is_default"]) for b in (await client.get("/api/branches", headers=u.h)).json()] == [(two.one, True), (two.two, False)]
    monkeypatch.setattr(manage, "logins_without_branch", _nobody)                           # other tests leave such logins
    assert (await change("open")).status_code == 200
    assert (await _named(client, h, two.two))["closed_on"] is None


async def test_the_last_number_part_of_the_tags_is_announced(client, h):
    from app.modules.inventory.models import TagNumberCounter
    out = (await client.get("/api/branches/manage", headers=h)).json()
    assert out["tags_warning"] is False and 0 < out["tags_left"] <= 1_000_000
    assert await db(lambda s: s.scalar(select(func.count()).select_from(TagNumberCounter))) == 1
    assert await db(lambda s: s.scalar(select(func.count()).select_from(NumberSeries))) > 0

"""Cash Book and Cash Transfer (ERP-DEV-099, checkpoint 5): one drawer for each branch, nothing entered twice, no rupee lost or
counted twice between two branches."""
import asyncio
import datetime as dt
import uuid
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import select, text

from app.common.dates import business_today
from app.modules.cash_book import balance
from app.modules.cash_book.models import CashBookEntry, CashCount
from tests import _branch_records
from tests._branches import at, db, login, two  # noqa: F401
from tests.test_expenses import added, body as expense_body, category
from tests.test_purchase_transaction_type import _h
from tests.test_sales import cancel
from tests.test_sales_stage4 import collect, unpaid_bill

pytestmark = pytest.mark.asyncio
TODAY = business_today()
YESTERDAY = TODAY - dt.timedelta(days=1)
WHY = "Counted twice by two people"


async def post(client, h, path, body, *, key=None, status=(200, 201)):
    r = await client.post("/api" + path, headers={**h, "Idempotency-Key": key or uuid.uuid4().hex}, json=body)
    assert r.status_code in (status if isinstance(status, tuple) else (status,)), (path, r.status_code, r.text)
    return r.json()


async def now(client, h):
    r = await client.get("/api/cash-book/now", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def cash(client, h):
    return D((await now(client, h))["cash"])


async def book(client, h, first=TODAY, last=TODAY):
    r = await client.get("/api/cash-book", headers=h, params={"date_from": str(first), "date_to": str(last)})
    assert r.status_code == 200, r.text
    return r.json()


async def opening(client, h, amount="0", day=TODAY, **kw):
    return await post(client, h, "/cash-book/opening", {"day": str(day), "amount": str(amount), "reason": WHY}, **kw)


async def entry(client, h, kind, amount, day=TODAY, **kw):
    return await post(client, h, "/cash-book/entries", {"kind": kind, "amount": str(amount), "day": str(day), "reference": "slip 7"}, **kw)


async def fill(client, h, amount):
    """The drawer of the branch holds exactly ``amount``, whatever the other tests of the run did there today."""
    await opening(client, h)
    if missing := D(amount) - await cash(client, h):
        await entry(client, h, "owner_in" if missing > 0 else "owner_out", abs(missing))
    assert await cash(client, h) == D(amount)


async def count(client, h, counted, reason=WHY, **kw):
    return await post(client, h, "/cash-book/counts", {"counted": str(counted), "reason": reason}, **kw)


async def spend(client, h, amount, day=TODAY, mode="Cash"):
    return await added(client, h, expense_body(await category(client, h), amount=str(amount), expense_date=str(day),
                                               payments=[{"mode": mode, "amount": str(amount), "reference": "" if mode == "Cash" else "ref"}]))


async def send(client, h, to, amount, *, method="Cash", day=TODAY, **kw):
    return await post(client, h, "/cash-transfers", {"to_branch_id": to, "amount": str(amount), "method": method, "day": str(day),
                                                     "reference": "" if method == "Cash" else "UTR 1"}, **kw)


async def step(client, h, t, name, **body):
    kw = {k: body.pop(k) for k in ("key", "status") if k in body}
    if "amount" not in body:
        body.setdefault("reason", WHY)
    return await post(client, h, f"/cash-transfers/{t['id']}/{name}", {"version": t["version"], **body}, **kw)


async def _forget_openings():
    """The drawers of this test are put away: other tests of the run open, pause and close these branches."""
    async def work(s):
        for e in (await s.execute(select(CashBookEntry).where(CashBookEntry.kind == "opening", CashBookEntry.reverses_id.is_(None),
                                                              CashBookEntry.is_reversed.is_(False)))).scalars().all():
            e.is_reversed = True
            s.add(CashBookEntry(branch_id=e.branch_id, entry_date=e.entry_date, kind=e.kind, amount=-e.amount, reason="Test over", reverses_id=e.id,
                                idempotency_key=uuid.uuid4().hex, request_hash="x", created_by=e.created_by))
    await db(work)


@pytest_asyncio.fixture
async def w(client, admin_token, two):  # noqa: F811
    h = _h(admin_token)
    await _forget_openings()
    yield SimpleNamespace(h=h, one=at(h, two.one), other=at(h, two.two), b=two)
    await _forget_openings()


# ------------------------------------------------------------------ opening cash
async def test_there_is_no_balance_before_the_opening_cash(client, w):
    n = await now(client, w.one)
    assert (n["cash"], n["opening_day"], n["below_zero"]) == (None, None, False)
    b = await book(client, w.one)
    assert (b["start"], b["end"], b["days"], b["totals"]) == (None, None, [], None)
    assert "opening cash of this branch first" in (await entry(client, w.one, "owner_in", 5, status=409))["message"]
    assert "opening cash" in (await count(client, w.one, 5, status=409))["message"]
    await opening(client, w.one, 10000, YESTERDAY)
    b = await book(client, w.one, YESTERDAY - dt.timedelta(days=5))
    assert D(b["start"]) == 10000 and min(d["day"] for d in b["days"] or [{"day": str(TODAY)}]) >= str(YESTERDAY)
    b = await book(client, w.one, YESTERDAY - dt.timedelta(days=5), YESTERDAY - dt.timedelta(days=3))
    assert (b["start"], b["end"], b["days"]) == (None, None, [])                          # no balance is claimed for earlier days
    await opening(client, w.one, 1, TODAY + dt.timedelta(days=1), status=422)


async def test_the_opening_is_corrected_by_a_reversal_and_a_new_entry(client, w):
    first = await opening(client, w.one, 10000)
    r = await post(client, w.one, "/cash-book/opening", {"day": str(TODAY), "amount": "9000"}, status=422)
    assert "already has its opening cash" in r["message"]
    key = uuid.uuid4().hex
    second = await opening(client, w.one, 9000, key=key)
    assert D(first["cash"]) - D(second["cash"]) == 1000 and await opening(client, w.one, 9000, key=key) == second
    rows = [e for e in (await book(client, w.one))["entries"] if e["kind"] == "opening"][:3]
    assert [(D(e["amount"]), e["is_reversed"], e["reverses_id"] is not None) for e in rows] == [
        (9000, False, False), (-10000, False, True), (10000, True, False)]
    assert {e["reason"] for e in rows[:2]} == {WHY} and not any(e["can_reverse"] for e in rows)
    await post(client, w.one, f"/cash-book/entries/{rows[0]['id']}/reverse", {"reason": WHY}, status=409)


# ------------------------------------------------------------------ what goes in and out
async def test_the_cash_comes_from_the_payments_of_every_module_by_branch(client, w):
    """The Cash Book and the Day Book read the same rows: the cash of both branches is the cash of the shop."""
    await opening(client, w.one)
    await opening(client, w.other)
    params = {"date_from": str(TODAY), "date_to": str(TODAY), "mode": "Cash"}

    async def day_book():
        r = (await client.get("/api/reports/day-book", headers=at(w.h, "all"), params=params)).json()
        return D(r["net"]), {s["source"] for s in r["by_source"]}
    before = (await cash(client, w.one), await cash(client, w.other), (await day_book())[0])
    await _branch_records.make(client, w.other)
    await spend(client, w.other, 70)
    await spend(client, w.other, 900, mode="UPI")
    after = (await cash(client, w.one), await cash(client, w.other), (await day_book())[0])
    assert after[0] == before[0] and after[1] - before[1] == after[2] - before[2] != 0
    assert {"order", "expense", "scheme", "dealer_transaction"} <= (await day_book())[1]
    b = await book(client, w.other)
    t = b["totals"]
    assert D(t["opening"]) + D(t["received"]) - D(t["paid"]) + sum(D(t[k]) for k in ("transfers", "bank", "owner", "difference")) == D(t["closing"])
    assert D(t["closing"]) == after[1] == D(b["end"])
    assert D(next(m for m in b["other_modes"] if m["mode"] == "UPI")["money_out"]) >= 900      # beside the drawer, never in it
    rows = (await client.get("/api/cash-book/day", headers=w.other, params={"day": str(TODAY)})).json()
    assert sum(D(r["money_in"]) - D(r["money_out"]) for r in rows if r["mode"] == "Cash") == D(t["closing"]) - D(t["opening"])


async def test_bank_and_owners_money_and_a_balance_below_zero(client, w):
    await fill(client, w.one, 10000)
    await entry(client, w.one, "bank_deposit", 8000)
    await entry(client, w.one, "bank_withdrawal", 500)
    assert await cash(client, w.one) == 2500
    key = uuid.uuid4().hex
    await entry(client, w.one, "owner_out", 100, key=key)
    await entry(client, w.one, "owner_out", 100, key=key)                                   # the same save twice
    assert await cash(client, w.one) == 2400
    e = (await book(client, w.one))["entries"][0]
    assert (e["kind"], D(e["amount"]), e["can_reverse"]) == ("owner_out", -100, True)
    await post(client, w.one, f"/cash-book/entries/{e['id']}/reverse", {"reason": WHY})
    assert await cash(client, w.one) == 2500
    await post(client, w.one, f"/cash-book/entries/{e['id']}/reverse", {"reason": WHY}, status=409)
    for bad in ({"amount": "0"}, {"amount": "-5"}, {"kind": "count_difference"}, {"kind": "opening"}, {"day": str(YESTERDAY)},
                {"day": str(TODAY + dt.timedelta(days=1))}):
        await post(client, w.one, "/cash-book/entries", {"kind": "owner_in", "amount": "5", "day": str(TODAY), **bad}, status=422)
    # more goes out than is there: allowed, and shown
    await spend(client, w.one, 3000)
    n = await now(client, w.one)
    assert (D(n["cash"]), n["below_zero"]) == (-500, True)


# ------------------------------------------------------------------ the evening count
async def test_the_example_of_one_evening(client, w):
    await fill(client, w.one, 16500)
    r = await post(client, w.one, "/cash-book/counts", {"counted": "16450"}, status=422)
    assert (r["details"]["expected"], r["details"]["difference"]) == ("16500.00", "-50.00")
    n = await count(client, w.one, 16450)
    assert D(n["open_difference"]) == -50 and D(n["cash"]) == 16500                           # nothing changes until it is accepted
    c = (await book(client, w.one))["counts"][0]
    assert (c["state"], D(c["expected"]), D(c["counted"]), D(c["difference"])) == ("open", 16500, 16450, -50)
    path = f"/cash-book/counts/{c['id']}/accept"
    assert "is ₹-50.00 now" in (await post(client, w.one, path, {"difference": "-60", "reason": WHY}, status=409))["message"]
    done = await asyncio.gather(*(client.post("/api" + path, headers={**w.one, "Idempotency-Key": uuid.uuid4().hex},
                                              json={"difference": "-50", "reason": WHY}) for _ in range(3)))
    assert sorted(r.status_code for r in done) == [200, 409, 409], [r.text for r in done]
    n, b = await now(client, w.one), await book(client, w.one)
    assert (D(n["cash"]), n["open_difference"], b["counts"][0]["state"]) == (16450, None, "accepted")
    assert D(b["totals"]["difference"]) == -50
    # taken back, and the count is open again; accepted once more it is the same amount
    e = b["entries"][0]
    await post(client, w.one, f"/cash-book/entries/{e['id']}/reverse", {"reason": WHY})
    assert D((await now(client, w.one))["open_difference"]) == -50
    await post(client, w.one, path, {"difference": "-50", "reason": WHY})
    assert await cash(client, w.one) == 16450
    # an exact count needs no reason and stays quiet while the evening goes on
    await count(client, w.one, 16450, reason="")
    await spend(client, w.one, 10)
    assert (await now(client, w.one))["open_difference"] is None
    e = next(x for x in (await book(client, w.one))["entries"] if x["kind"] == "count_difference" and not x["is_reversed"] and not x["reverses_id"])
    assert not e["can_reverse"]
    r = await post(client, w.one, f"/cash-book/entries/{e['id']}/reverse", {"reason": WHY}, status=409)
    assert "counted again" in r["message"]                                                   # the later count already includes it


async def test_only_the_newest_count_and_only_when_nothing_moved_since(client, w):
    await fill(client, w.one, 1000)
    await count(client, w.one, 990)
    old = (await book(client, w.one))["counts"][0]
    await spend(client, w.one, 100)                                                          # after the count, or forgotten before it? nobody knows
    c = (await book(client, w.one))["counts"][0]
    assert (c["state"], c["count_again"], D(c["expected_now"])) == ("open", True, 900)
    for d in ("-10", "90"):
        r = await post(client, w.one, f"/cash-book/counts/{old['id']}/accept", {"difference": d, "reason": WHY}, status=409)
        assert "Count the drawer again" in r["message"]
    await count(client, w.one, 890)
    new = (await book(client, w.one))["counts"]
    assert [(x["id"] == old["id"], x["state"]) for x in new[:2]] == [(False, "open"), (True, "replaced")]
    r = await post(client, w.one, f"/cash-book/counts/{old['id']}/accept", {"difference": "-10", "reason": WHY}, status=409)
    assert "Only the newest count" in r["message"]
    await post(client, w.one, f"/cash-book/counts/{new[0]['id']}/accept", {"difference": "-10", "reason": WHY})
    assert await cash(client, w.one) == 890


async def test_an_entry_written_down_a_day_later_is_taken_into_account_first(client, w):
    """Yesterday's count was 50 short. An expense of 30 for yesterday is entered today: 20 are left to correct, not 50."""
    await opening(client, w.other, 1000, YESTERDAY)

    async def counted_yesterday(s):
        d = await balance.drawer(s, w.b.two, YESTERDAY)
        expected = d.at_end_of(YESTERDAY)
        user = d.opening.created_by
        c = CashCount(branch_id=w.b.two, count_date=YESTERDAY, count_no=90 + uuid.uuid4().int % 10**6, expected=expected, counted=expected - 50, difference=-50,
                      reason=WHY, idempotency_key=uuid.uuid4().hex, request_hash="x", created_by=user)
        s.add(c)
        await s.flush()
        return c.id, expected
    count_id, expected = await db(counted_yesterday)
    await spend(client, w.other, 30, YESTERDAY)
    c = next(x for x in (await book(client, w.other, YESTERDAY))["counts"] if x["id"] == count_id)
    assert (c["state"], c["count_again"], D(c["expected_now"]), D(c["difference_now"])) == ("open", False, expected - 30, -20)
    path = f"/cash-book/counts/{count_id}/accept"
    assert "is ₹-20.00 now" in (await post(client, w.other, path, {"difference": "-50", "reason": WHY}, status=409))["message"]
    await post(client, w.other, path, {"difference": "-20", "reason": WHY})
    b = await book(client, w.other, YESTERDAY, YESTERDAY)
    assert D(b["end"]) == expected - 50 == D(c["counted"])


# ------------------------------------------------------------------ cash between branches
async def test_the_table_of_the_approved_design(client, w):
    await fill(client, w.one, 60000)
    await fill(client, w.other, 10000)

    async def both():
        return await cash(client, w.one), await cash(client, w.other)
    key = uuid.uuid4().hex
    t = await send(client, w.one, w.b.two, 25000, key=key)
    assert (await send(client, w.one, w.b.two, 25000, key=key))["id"] == t["id"]              # the same form saved twice
    assert t["transfer_no"].startswith("CT") and (t["status"], D(t["left"])) == ("in_transit", 25000)
    assert await both() == (35000, 10000)
    r = await send(client, w.one, w.b.two, 40000, status=409)
    assert "has ₹35,000.00 in cash" in r["message"]
    t = await step(client, w.other, t, "receive", amount="24500")
    assert (t["status"], D(t["left"])) == ("in_transit", 500) and await both() == (35000, 34500)
    await step(client, w.other, t, "receive", amount="500.01", status=422)
    t = await step(client, w.other, t, "receive", amount="500")
    assert t["status"] == "completed" and await both() == (35000, 35000)
    await step(client, w.other, t, "receive", amount="1", status=409)
    rows = (await client.get("/api/reports/day-book", headers=at(w.h, "all"), params={
        "date_from": str(TODAY), "date_to": str(TODAY), "source": "cash_transfer", "search": t["transfer_no"]})).json()
    assert (D(rows["money_in"]), D(rows["money_out"]), rows["count"]) == (25000, 25000, 3)


async def test_called_back_money_is_in_the_drawer_only_when_it_was_counted(client, w):
    await fill(client, w.one, 1000)
    await fill(client, w.other, 0)
    t = await send(client, w.one, w.b.two, 600)
    assert "called back" not in t["status"]
    await step(client, w.one, t, "return", amount="600", status=409)
    await step(client, w.other, t, "call-back", status=409)                                  # only the sender
    t = await step(client, w.one, t, "call-back")
    assert (t["status"], await cash(client, w.one)) == ("coming_back", 400)
    r = await step(client, w.other, t, "receive", amount="600", status=409)
    assert "is called back" in r["message"]
    t = await step(client, w.one, t, "return", amount="550")
    assert (t["status"], D(t["left"]), await cash(client, w.one)) == ("coming_back", 50, 950)
    t = await step(client, w.one, t, "difference")
    assert (t["status"], D(t["difference"]), await cash(client, w.one)) == ("completed", 50, 950)
    assert D((await book(client, w.one))["never_found"]) >= 50
    t = await step(client, w.one, t, "found")
    assert (t["status"], D(t["left"]), await cash(client, w.one)) == ("coming_back", 50, 950)  # on the way, not in the drawer
    await step(client, w.one, t, "found", status=409)
    t = await step(client, w.one, t, "return", amount="50")
    assert t["status"] == "completed" and await cash(client, w.one) == 1000
    assert [e["kind"] for e in t["events"]] == ["sent", "called_back", "returned", "difference", "difference_reversed", "returned"]


async def test_two_transfers_at_the_same_moment_never_send_more_than_there_is(client, w):
    await fill(client, w.one, 1000)
    await fill(client, w.other, 0)
    body = {"to_branch_id": w.b.two, "amount": "700", "method": "Cash", "day": str(TODAY)}
    done = await asyncio.gather(*(client.post("/api/cash-transfers", headers={**w.one, "Idempotency-Key": uuid.uuid4().hex}, json=body)
                                  for _ in range(3)))
    assert sorted(r.status_code for r in done) == [201, 409, 409], [r.text for r in done]
    t = next(r.json() for r in done if r.status_code == 201)
    got = await asyncio.gather(*(client.post(f"/api/cash-transfers/{t['id']}/receive", headers={**w.other, "Idempotency-Key": uuid.uuid4().hex},
                                             json={"version": t["version"], "amount": "700"}) for _ in range(3)))
    assert sorted(r.status_code for r in got) == [200, 409, 409]
    assert (await cash(client, w.one), await cash(client, w.other)) == (300, 700)


async def test_a_bank_transfer_never_touches_a_drawer(client, w):
    t = await send(client, w.one, w.b.two, 5000, method="UPI")                               # no opening cash is needed for it
    await fill(client, w.one, 100)
    await fill(client, w.other, 100)
    await step(client, w.other, t, "receive", amount="5000")
    u = await send(client, w.one, w.b.two, 9000, method="Bank Transfer")
    assert (await cash(client, w.one), await cash(client, w.other)) == (100, 100)
    await step(client, w.other, u, "receive", amount="9000")
    assert D(next(m for m in (await book(client, w.other))["other_modes"] if m["mode"] == "Bank Transfer")["money_in"]) >= 9000
    r = await post(client, w.one, "/cash-transfers", {"to_branch_id": w.b.two, "amount": "5", "method": "UPI", "day": str(TODAY)}, status=422)
    assert "reference" in r["message"]


async def test_cash_needs_the_opening_of_both_branches_and_the_money_on_its_day(client, w):
    await fill(client, w.one, 1000)
    assert "opening cash of Second" in (await send(client, w.one, w.b.two, 10, status=409))["message"]
    await fill(client, w.other, 0)
    await send(client, w.one, w.b.two, 10, day=YESTERDAY, status=422)                         # before the opening day
    await send(client, w.one, w.b.two, 10, day=TODAY + dt.timedelta(days=1), status=422)
    await send(client, w.one, w.b.one, 10, status=422)
    await send(client, w.one, w.b.two, "0", status=422)
    # yesterday the drawer had 40, today it has 1,000
    await opening(client, w.one, 40, YESTERDAY)
    more = 1000 - await cash(client, w.one)
    await entry(client, w.one, "owner_in" if more > 0 else "owner_out", abs(more))
    then = D((await book(client, w.one, YESTERDAY, YESTERDAY))["end"])
    r = await send(client, w.one, w.b.two, then + 1, day=YESTERDAY, status=409)
    assert f"₹{then:,.2f} in cash" in r["message"]


# ------------------------------------------------------------------ who may do what
async def test_each_step_has_its_permission_and_each_branch_its_own_drawer(client, w):
    await fill(client, w.one, 500)
    await fill(client, w.other, 700)
    there = await login(client, w.h, ["cash_book:read", "cash_transfer:read", "cash_transfer:receive"], w.b.two)
    assert D((await now(client, there.h))["cash"]) == 700
    assert (await client.get("/api/cash-book/now", headers=at(there.h, w.b.one))).status_code == 403
    await count(client, there.h, 700, status=403)
    await entry(client, there.h, "owner_in", 5, status=403)
    await opening(client, there.h, status=403)
    await send(client, there.h, w.b.one, 5, status=403)
    t = await send(client, w.one, w.b.two, 100)
    waiting = (await client.get("/api/stock-transfers/waiting", headers=there.h)).json()
    assert (waiting["cash_to_receive"], waiting["to_receive"]) == (1, 0)
    await step(client, there.h, t, "difference", status=403)
    assert (await step(client, there.h, t, "receive", amount="100"))["status"] == "completed"
    stranger = await login(client, w.h, ["cash_transfer:read", "cash_book:read", "cash_book:count"], w.b.one)
    assert (await client.get(f"/api/cash-transfers/{t['id']}", headers=stranger.h)).status_code == 200       # a record of both branches
    await entry(client, w.other, "owner_in", 5)
    e = (await book(client, w.other))["entries"][0]
    await post(client, stranger.h, f"/cash-book/entries/{e['id']}/reverse", {"reason": WHY}, status=404)
    await post(client, w.one, f"/cash-book/entries/{e['id']}/reverse", {"reason": WHY}, status=409)          # of another branch of the person
    r = await client.get("/api/cash-book/now", headers=at(w.h, "all"))
    assert r.status_code == 422 and "Choose one branch" in r.text
    # what the person may not read is an amount without names
    await spend(client, w.other, 33)
    rows = (await client.get("/api/cash-book/day", headers=there.h, params={"day": str(TODAY)})).json()
    x = next(r for r in rows if r["source"] == "expense" and D(r["money_out"]) == 33)
    assert (x["hidden"], x["doc_no"], x["party"], x["doc_id"]) == (True, "", "", None)


async def test_a_branch_with_cash_or_money_on_the_way_is_not_closed(client, w):
    await fill(client, w.other, 250)
    await fill(client, w.one, 100)
    t = await send(client, w.one, w.b.two, 50)
    r = await client.post(f"/api/branches/{w.b.two}/status", headers=w.h, json={"status": "closed"})
    assert r.status_code == 409 and "₹250.00 in the Cash Book" in r.text and "1 cash transfer(s) on the way" in r.text, r.text
    await step(client, w.other, t, "receive", amount="50")


async def test_the_database_keeps_counts_and_entries_as_they_were(client, w):
    await fill(client, w.one, 10)
    await count(client, w.one, 10, reason="")
    for sql in ("UPDATE cash_counts SET counted = 11", "DELETE FROM cash_counts", "UPDATE cash_book_entries SET amount = amount + 1",
                "DELETE FROM cash_book_entries"):
        with pytest.raises(Exception, match="cannot be changed|cannot be deleted"):
            await db(lambda s, sql=sql: s.execute(text(sql)))


async def test_a_balance_collected_at_another_branch_stays_in_its_drawer(client, w):
    """The approved example: the billing branch refunds the whole bill, the other branch keeps what it collected."""
    await fill(client, w.one, 5000)
    await fill(client, w.other, 0)
    s, _, _, _ = await unpaid_bill(client, w.one)
    for h, amount in ((w.one, "400"), (w.other, "600")):
        r = await collect(client, h, s["id"], [{"mode": "Cash", "amount": amount}])
        assert r.status_code in (200, 201), r.text
    assert (await cash(client, w.one), await cash(client, w.other)) == (5400, 600)
    r = await cancel(client, w.one, s["id"], settlement="refund", refunds=[{"mode": "Cash", "amount": "1000"}])
    assert r.status_code == 200, r.text
    assert (await cash(client, w.one), await cash(client, w.other)) == (4400, 600)

"""Coupon Code phase 12 (ERP-DEV-093): finding a coupon, the Coupon Report and the redemption history."""
import datetime as dt
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import event

from app.core.database import engine
from app.modules.coupons import reports
from app.modules.coupons.schemas import ReportFigures
from tests import _coupons as cp
from tests import _employee
from tests.test_inventory_edit import _user
from tests.test_purchase_transaction_type import _ctx, _h
from tests.test_sales import _key, bill, cancel, customer, piece_piece

pytestmark = pytest.mark.asyncio
DAY = {"date_from": cp.TODAY.isoformat(), "date_to": cp.TODAY.isoformat()}
COLUMNS = ("unprinted", "waiting", "unused", "redeemed", "expired", "cancelled")


class Mixed:
    """A lot of ten 500 coupons in every state, and a plain lot of three 200 coupons, both with one word in their note."""


@pytest_asyncio.fixture
async def mixed(client, admin_token):
    m = Mixed()
    m.h, m.word = _h(admin_token), f"mix{uuid.uuid4().hex[:8]}"
    m.name = f"Buyer {m.word}"
    m.lot = await cp.lot(client, m.h, 10, note=m.word)
    m.plain = await cp.lot(client, m.h, 3, amount="200", note=m.word)
    await cp.printed(client, m.h, m.lot["id"], 5)                                  # 1 to 5
    m.c = await cp.stored(m.lot["id"])
    ctx, who = await _ctx(client, m.h), await customer(client, m.h, name=m.name)
    pieces = [await piece_piece(client, m.h, ctx, price="3000", purchase_value="2000") for _ in range(2)]
    m.bills = []
    for coupon, piece in zip(m.c, pieces):
        r = await client.post("/api/coupons/bills", headers={**m.h, "Idempotency-Key": _key()},
                              json={"code": coupon.code, "bill": bill(who, [piece])})
        assert r.status_code == 201, r.text
        m.bills.append(r.json())
    assert (await cancel(client, m.h, m.bills[1]["id"], items_returned=True)).status_code == 200      # 2 is valid again
    r = await client.post(f"{cp.URL}/{m.c[2].id}/cancel", headers=m.h, json={"reason": cp.REASON})     # 3 cancelled
    assert r.status_code == 200, r.text
    waiting = await cp.request(client, m.h, m.lot["id"], 2)                        # 6 and 7 wait for an answer
    assert (await cp.handover(client, m.h, waiting["id"])).status_code == 200
    return m


async def get(client, h, path, **params):
    r = await client.get(f"{cp.URL}/{path}", headers=h, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def figures(row) -> tuple:
    """(unprinted, waiting, unused, redeemed, expired, cancelled); they always add up to the quantity generated."""
    out = tuple(row[c] for c in COLUMNS)
    assert sum(out) == row["generated"]
    return out


# ================================================================= the report
async def test_the_report_agrees_with_the_coupons(client, mixed, monkeypatch):
    m = mixed
    r = await get(client, m.h, "report", search=m.word, **DAY)
    plain, row = r["items"]                                                        # newest first
    assert figures(row) == (3, 2, 3, 1, 0, 1) and figures(plain) == (3, 0, 0, 0, 0, 0)
    assert (row["printed"], row["discount"], row["lot_no"], row["lot_id"]) == (5, "500.00", m.lot["lot_no"], m.lot["id"])
    # The same as counting the coupons of the lot page one by one.
    as_column = {"valid": "unused", "not_started": "unused"}
    status = [as_column.get(c["status"], c["status"]) for c in await cp.coupons(client, m.h, m.lot["id"])]
    assert {c: status.count(c) for c in COLUMNS} == {c: row[c] for c in COLUMNS}
    # Totals are the sum of the rows; the rows of the days are the same coupons.
    assert (r["total"], r["lots"], figures(r["totals"])) == (2, 2, (6, 2, 3, 1, 0, 1))
    by_day = await get(client, m.h, "report", search=m.word, by="day", **DAY)
    day, = by_day["items"]
    assert by_day["totals"] == r["totals"] == {k: day[k] for k in ReportFigures.model_fields}
    assert (day["day"], day["lots"], day["lot_id"]) == (cp.TODAY.isoformat(), 2, None)
    # After the expiry date only used and cancelled coupons, and those in an open print, are not expired.
    late = cp.UNTIL + dt.timedelta(days=1)
    monkeypatch.setattr(reports, "business_today", lambda: late)
    r = await get(client, m.h, "report", search=m.word, **DAY)
    assert figures(r["items"][1]) == (0, 2, 0, 1, 6, 1) and figures(r["items"][0]) == (0, 0, 0, 0, 3, 0)


async def test_report_period_paging_and_sorting(client, mixed):
    m = mixed
    yesterday = (cp.TODAY - dt.timedelta(days=1)).isoformat()
    assert (await get(client, m.h, "report", search=m.word, date_from=yesterday, date_to=yesterday))["items"] == []

    async def lots(**kw):
        r = await get(client, m.h, "report", search=m.word, **DAY, **kw)
        assert r["total"] == 2 and figures(r["totals"]) == (6, 2, 3, 1, 0, 1)      # totals never follow the page
        return [x["lot_id"] for x in r["items"]]
    big, small = m.lot["id"], m.plain["id"]
    assert await lots(page_size=1) == [small] and await lots(page_size=1, page=2) == [big]
    for column in ("lot_no", "description", "day"):
        assert sorted(await lots(sort_by=column)) == [big, small]
    assert await lots(sort_by="lot_no") == [big, small]
    for column in ("generated", "waiting", "unused", "redeemed", "cancelled", "printed", "discount"):
        assert await lots(sort_by=column) == [small, big], column
        assert await lots(sort_by=column, sort_dir="desc", page_size=1) == [big], column
    for wrong in ({"date_from": cp.TODAY.isoformat(), "date_to": yesterday},
                  {"date_from": cp.TODAY.isoformat(), "date_to": (cp.TODAY + dt.timedelta(days=1)).isoformat()},
                  {"date_from": "2020-01-01", "date_to": cp.TODAY.isoformat()}):
        for path in ("report", "redemptions"):
            assert (await client.get(f"{cp.URL}/{path}", headers=m.h, params=wrong)).status_code == 422, (path, wrong)


# ================================================================= finding a coupon
async def test_a_used_code_shows_its_whole_life(client, mixed):
    m, first = mixed, mixed.bills[0]
    for typed in (m.c[0].code, m.c[0].code.lower().replace("-", " ")):
        r = await get(client, m.h, "find", search=typed)
        c, = r["items"]
        assert (c["id"], c["code"], c["status"], c["lot_no"], c["serial"]) == (
            m.c[0].id, m.c[0].code, "redeemed", m.lot["lot_no"], 1)
        assert c["generated_at"] and c["generated_by_name"] and c["printed_at"] and r["details_hidden"] is False
        use = c["last_use"]
        assert (use["bill_no"], use["sale_id"], use["customer"], use["employee"]) == (
            first["bill_no"], first["id"], m.name, _employee.NAME)
        assert (use["amount"], use["eligible_amount"], use["reversed_at"]) == ("500.00", "3000.00", None)
    given_back = (await get(client, m.h, "find", search=m.c[1].code))["items"][0]
    assert given_back["status"] == "valid" and given_back["last_use"]["reversed_at"] and given_back["last_use"]["reversal_reason"]
    history = await get(client, m.h, f"{m.c[0].id}/history")
    assert [x["what"].split(" ")[0] for x in history] == ["Generated", "Print", "Printed:", "Used"]
    assert history[-1]["note"] == f"{m.name} · sold by {_employee.NAME}"


async def test_a_lot_number_finds_its_coupons(client, mixed):
    m = mixed
    r = await get(client, m.h, "find", search=f" {m.lot['lot_no'].lower()} ", page_size=4)
    assert (r["total"], [c["serial"] for c in r["items"]]) == (10, [1, 2, 3, 4])
    assert [c["serial"] for c in (await get(client, m.h, "find", search=m.lot["lot_no"], page_size=4, page=3))["items"]] == [9, 10]
    down = await get(client, m.h, "find", search=m.lot["lot_no"], sort_by="serial", sort_dir="desc")
    assert [c["serial"] for c in down["items"]] == list(range(10, 0, -1))
    assert {c["lot_id"] for c in down["items"]} == {m.lot["id"]}
    # Part of a code or of a lot number, or signs alone, find nothing.
    for part in (m.c[0].code[:-1], m.c[0].code[-4:], m.lot["lot_no"][:-1] + "x", "-", "%"):
        assert (await get(client, m.h, "find", search=part))["items"] == [], part


async def test_bills_customers_and_codes_are_hidden_without_permission(client, mixed):
    m = mixed
    counter = await _user(client, m.h, ["coupon:read"])                            # no history, no codes
    for typed in (m.c[0].code, m.lot["lot_no"]):
        r = await client.get(f"{cp.URL}/find", headers=counter, params={"search": typed})
        assert r.status_code == 200 and r.json()["details_hidden"] is True
        assert all(c["last_use"] is None for c in r.json()["items"]) and r.json()["items"][0]["status"] == "redeemed"
        assert not any(x in r.text for x in (m.name, m.bills[0]["bill_no"], _employee.NAME, *[c.code for c in m.c]))
    assert (await client.get(f"{cp.URL}/redemptions", headers=counter, params=DAY)).status_code == 403
    assert (await client.get(f"{cp.URL}/{m.c[0].id}/history", headers=counter)).status_code == 403
    # The order of hidden codes is not given away.
    assert [c["serial"] for c in (await get(client, counter, "find", search=m.lot["lot_no"], sort_by="code", sort_dir="desc"))[
        "items"]] == list(range(1, 11))
    office = await _user(client, m.h, ["coupon_history:read"])                     # bills and customers, but no codes
    r = await client.get(f"{cp.URL}/redemptions", headers=office, params={**DAY, "search": m.name})
    assert r.json()["items"][0]["customer"] == m.name and not any(c.code in r.text for c in m.c)
    assert (await get(client, office, "find", search=m.c[0].code))["items"][0]["last_use"]["customer"] == m.name
    assert (await client.get(f"{cp.URL}/report", headers=office, params=DAY)).status_code == 403


# ================================================================= the redemption history
async def test_redemption_history(client, mixed):
    m, (first, second) = mixed, mixed.bills

    async def bills(**kw):
        r = await get(client, m.h, "redemptions", **{"search": m.name, **DAY, **kw})
        return [x["bill_no"] for x in r["items"]], (r["total"], r["used"], r["reversed"], r["discount"])
    both = [second["bill_no"], first["bill_no"]]
    assert await bills() == (both, (2, 1, 1, "500.00"))                            # newest first; a reversed use gave nothing
    assert await bills(state="used") == ([first["bill_no"]], (1, 1, 0, "500.00"))
    assert await bills(state="reversed") == ([second["bill_no"]], (1, 0, 1, "0.00"))
    assert await bills(page_size=1, page=2) == ([first["bill_no"]], (2, 1, 1, "500.00"))
    for column in ("redeemed_at", "bill_no", "serial"):
        assert (await bills(sort_by=column))[0] == both[::-1] and (await bills(sort_by=column, sort_dir="desc"))[0] == both
    for column in ("lot_no", "customer", "employee", "amount", "eligible_amount", "redeemed_by_name", "reversed_at",
                   "reversal_reason"):
        assert sorted((await bills(sort_by=column))[0]) == sorted(both), column
    for typed, found in ((first["bill_no"], both[1:]), (m.lot["lot_no"], both), (m.c[1].code, both[:1]), (m.c[1].code[:-1], [])):
        assert (await bills(search=typed))[0] == found, typed
    row = (await get(client, m.h, "redemptions", search=second["bill_no"], **DAY))["items"][0]
    assert row["reversed_at"] and row["reversed_by_name"] and row["reversal_reason"] and row["code"] == m.c[1].code
    yesterday = (cp.TODAY - dt.timedelta(days=1)).isoformat()
    assert await bills(date_from=yesterday, date_to=yesterday) == ([], (0, 0, 0, "0.00"))


async def test_the_number_of_queries_does_not_grow(client, mixed):
    m, seen = mixed, []

    def note(conn, cursor, statement, *_):
        seen.append(statement)
    event.listen(engine.sync_engine, "before_cursor_execute", note)
    try:
        async def queries(path, **kw) -> int:
            seen.clear()
            await get(client, m.h, path, **kw)
            assert not [s for s in seen if not s.lstrip().upper().startswith("SELECT")]                # read only
            return len(seen)
        for path, kw in (("find", {"search": m.lot["lot_no"]}), ("report", {"search": m.word, **DAY}),
                         ("redemptions", {"search": m.name, **DAY})):
            assert await queries(path, page_size=1, **kw) == await queries(path, page_size=50, **kw), path
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", note)

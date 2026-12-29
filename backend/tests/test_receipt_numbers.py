"""Receipt No format (owner decision 2026-12-09, ERP-DEV-006).

``Y`` + Indian financial year + first three letters of the dealer's Short Code + ONE
counter per branch and financial year (at least 4 digits), e.g. ``Y2627AMA0001``. Issued on
posting, never changed or reused afterwards. Rules: ``app/modules/instance/numbers.py``.

Each test posts in a financial year of its own (far in the future), so the counters it sees
are its own.
"""
import asyncio
import datetime as dt
import re
import uuid

import pytest
from sqlalchemy import text

from app.core.database import engine
from app.common.dates import fy_code
from app.modules.instance import numbers
from tests._required import dealer_required
from tests._unique import uniq
from tests.migration_db import migration
from tests.test_purchase_transaction_type import _create, _ctx, _h, _post, _resubmit, payload, piece_line

# ------------------------------------------------------------------ the format itself
@pytest.mark.parametrize("day, fy", [
    (dt.date(2026, 4, 1), "2627"), (dt.date(2027, 3, 31), "2627"),      # first and last day of FY 2026-27
    (dt.date(2026, 3, 31), "2526"), (dt.date(2027, 4, 1), "2728"),
    (dt.date(2099, 6, 1), "9900"),                                     # century wrap stays 4 digits
])
def test_financial_year_boundaries(day, fy):
    assert fy_code(day) == fy


@pytest.mark.parametrize("short_code, code", [
    ("Amar", "AMA"), ("amar", "AMA"), ("XYZ", "XYZ"), ("Ab", "ABX"), ("A", "AXX"),
    ("", "XXX"), (None, "XXX"), ("  sri  ram", "SRI"), ("A.B-C D", "ABC"), ("1A2B", "ABX"),
    ("12345", "XXX"), ("శ్రీ", "XXX"), ("Él", "LXX"),
])
def test_dealer_code_takes_three_letters(short_code, code):
    assert numbers.dealer_code(short_code) == code


def test_counter_has_four_digits_and_grows_past_9999():
    def no(counter):
        return numbers.build(numbers.PURCHASE, "2627", counter, short_code="Amar")
    assert no(1) == "Y2627AMA0001"
    assert no(9999) == "Y2627AMA9999"
    assert no(10000) == "Y2627AMA10000"                                    # widened, never truncated
    form = next(f for kind, *_, f in migration("c1a7e4f9b2d6").YEARLY if kind == "purchase")

    def counter_of(receipt_no):                                            # how the series started from the old numbers
        m = re.fullmatch(form, receipt_no)
        return m and (m[1], int(m[2]))
    assert counter_of("Y2627AMA10000") == ("2627", 10000)
    assert counter_of("Y2627AMA0042") == ("2627", 42)
    assert counter_of("M2627RMO0001") is None                              # the old format
    assert counter_of("Y2627AMA12") is None


# ------------------------------------------------------------------ issuing on posting
async def _dealer(client, h, short_code: str) -> int:
    r = await client.post("/api/dealers", headers=h, json={
        "name": f"Receipt Dealer {uniq(6)}", "short_code": short_code,
        "contact_number": "9000000456", **await dealer_required(client, h)})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _code(prefix: str) -> str:
    """A unique Short Code starting with ``prefix`` (letters only, so the code is predictable)."""
    tail = "".join(chr(65 + int(ch, 16) % 26) for ch in uniq(6))
    return f"{prefix}{tail}"


async def _posted(client, h, c, dealer_id, day: str):
    p = await _create(client, h, payload(c, [piece_line(c)], txn_adjust_type="Bill Value", dealer_id=dealer_id,
                                         transaction_date=day, credit_date=day))
    assert p["receipt_no"] is None                                     # a draft has none
    return await _post(client, h, p["id"])


@pytest.mark.asyncio
async def test_one_shop_wide_counter_per_financial_year(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    ama, xyz = await _dealer(client, h, _code("AMA")), await _dealer(client, h, _code("XYZ"))
    a = await _posted(client, h, c, ama, "2041-04-01")                 # FY 2041-42
    b = await _posted(client, h, c, xyz, "2041-12-31")
    d = await _posted(client, h, c, ama, "2042-03-31")
    assert [a["receipt_no"], b["receipt_no"], d["receipt_no"]] == ["Y4142AMA0001", "Y4142XYZ0002", "Y4142AMA0003"]
    # The next financial year restarts at 0001.
    e = await _posted(client, h, c, xyz, "2042-04-01")
    assert e["receipt_no"] == "Y4243XYZ0001"


@pytest.mark.asyncio
async def test_short_codes_with_few_letters_or_symbols(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h, f"K-9 {uuid.uuid4().int % 10**6:06d}")   # one letter only
    p = await _posted(client, h, c, dealer, "2043-05-05")
    assert p["receipt_no"] == "Y4344KXX0001"


@pytest.mark.asyncio
async def test_cancelled_numbers_are_never_reused(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h, _code("CAN"))
    a = await _posted(client, h, c, dealer, "2044-06-01")
    r = await client.post(f"/api/purchases/{a['id']}/cancel", headers=h, json={"reason": "Returned"})
    assert r.status_code == 200 and r.json()["receipt_no"] == "Y4445CAN0001", r.text
    b = await _posted(client, h, c, dealer, "2044-06-02")
    assert b["receipt_no"] == "Y4445CAN0002"


@pytest.mark.asyncio
async def test_number_is_fixed_after_posting(client, admin_token):
    """A later change of the dealer, or of its Short Code, does not alter the number."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    first, second = await _dealer(client, h, _code("FIX")), await _dealer(client, h, _code("OTH"))
    p = await _posted(client, h, c, first, "2045-07-01")
    assert p["receipt_no"] == "Y4546FIX0001"
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE dealers SET short_code=:s WHERE id=:i"), {"s": _code("NEW"), "i": first})
    assert (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()["receipt_no"] == "Y4546FIX0001"
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h,
                         json=_resubmit(p, dealer_id=second, reason="Wrong dealer"))
    assert r.status_code == 200, r.text
    assert (r.json()["dealer_id"], r.json()["receipt_no"]) == (second, "Y4546FIX0001")


@pytest.mark.asyncio
async def test_old_and_new_numbers_are_both_searchable(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, await _dealer(client, h, _code("SRC")), "2046-08-01")
    async with engine.begin() as conn:                                 # as renumbered by the migration
        await conn.execute(text("UPDATE purchases SET original_receipt_no='M4647RMO0007' WHERE id=:i"),
                           {"i": p["id"]})
    for term in (p["receipt_no"], "M4647RMO0007", "m4647rmo0007", "RMO0007"):
        r = await client.get("/api/purchases", headers=h, params={"search": term})
        assert [x["id"] for x in r.json()["items"]] == [p["id"]], term
        assert r.json()["items"][0]["original_receipt_no"] == "M4647RMO0007"
    # Receipt tagging finds the purchase by either number.
    for term in (p["receipt_no"], "M4647RMO0007", " m4647rmo0007 "):
        r = await client.get(f"/api/inventory/receipt/{term}", headers=h)
        assert r.status_code == 200 and r.json()["receipt_no"] == p["receipt_no"], (term, r.text)


@pytest.mark.asyncio
async def test_simultaneous_posts_get_different_numbers(client, admin_token, monkeypatch):
    """Two posts forced to overlap: the first pauses after taking its number; the
    second must wait for it (branch and series lock) and take the next number."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h, _code("CON"))
    day = "2047-09-01"
    drafts = [await _create(client, h, payload(c, [piece_line(c)], txn_adjust_type="Bill Value",
                                               dealer_id=dealer, transaction_date=day, credit_date=day))
              for _ in range(2)]
    holding, release, state = asyncio.Event(), asyncio.Event(), {"armed": True}
    orig = numbers.issue

    async def gated(*a, **kw):
        no = await orig(*a, **kw)
        if state["armed"]:
            state["armed"] = False
            holding.set()
            await release.wait()
        return no

    monkeypatch.setattr(numbers, "issue", gated)
    first = asyncio.create_task(client.post(f"/api/purchases/{drafts[0]['id']}/post", headers=h))
    await asyncio.wait_for(holding.wait(), 10)
    second = asyncio.create_task(client.post(f"/api/purchases/{drafts[1]['id']}/post", headers=h))
    await asyncio.sleep(0.6)
    second_finished_early = second.done()
    release.set()
    r1, r2 = await asyncio.wait_for(asyncio.gather(first, second), 20)
    assert not second_finished_early, "the second post read the counter while the first held it"
    assert (r1.status_code, r2.status_code) == (200, 200), (r1.text, r2.text)
    assert sorted([r1.json()["receipt_no"], r2.json()["receipt_no"]]) == ["Y4748CON0001", "Y4748CON0002"]


@pytest.mark.asyncio
async def test_overflow_above_9999_continues_without_truncation(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h, _code("OVR"))
    first = await _posted(client, h, c, dealer, "2048-10-01")
    async with engine.begin() as conn:                                 # pretend 9999 were issued
        await conn.execute(text("UPDATE purchases SET receipt_no='Y4849OVR9999' WHERE id=:i"), {"i": first["id"]})
        await conn.execute(text("UPDATE number_series SET last_no = 9999 WHERE kind = 'purchase' AND fy = '4849'"))
    nxt = await _posted(client, h, c, dealer, "2048-10-02")
    assert nxt["receipt_no"] == "Y4849OVR10000"
    after = await _posted(client, h, c, dealer, "2048-10-03")
    assert after["receipt_no"] == "Y4849OVR10001"

"""Who the instance is, and its numbers (database design version 2, owner 2026-12-28): the formats, the year change, two saves
at the same moment, no gap after a failed save, and what the database refuses. Runs on SQLite and PostgreSQL."""
import asyncio
import datetime as dt

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.modules.branches import service as branches
from app.modules.instance import identity, numbers
from app.modules.instance.models import KINDS, LETTERS, InstanceIdentity, NumberSeries
from app.modules.inventory import numbering
from app.modules.inventory.models import TagNumberCounter

K = numbers
# kind: Main branch 1, Main branch 02, Secondary branch 1, Secondary branch 02 (the table the owner approved)
APPROVED = {
    K.SALE: ("S2627-00001", "S2627-02-00001", "BS2627-00001", "BS2627-02-00001"),
    K.PURCHASE: ("Y2627AMA0001", "Y2627-02-AMA0001", "BY2627AMA0001", "BY2627-02-AMA0001"),
    K.DEALER_TXN: ("DT2627AMA0001", "DT2627-02-AMA0001", "BDT2627AMA0001", "BDT2627-02-AMA0001"),
    K.PURCHASE_RETURN: ("PR2627AMA0001", "PR2627-02-AMA0001", "BPR2627AMA0001", "BPR2627-02-AMA0001"),
    K.ORDER: ("O2627-00001", "O2627-02-00001", "BO2627-00001", "BO2627-02-00001"),
    K.EXPENSE: ("EXP2627-00001", "EXP2627-02-00001", "BEXP2627-00001", "BEXP2627-02-00001"),
    K.MELTING: ("ML2627-0001", "ML2627-02-0001", "BML2627-0001", "BML2627-02-0001"),
    K.OLD_SILVER: ("OS2627-0001", "OS2627-02-0001", "BOS2627-0001", "BOS2627-02-0001"),
    K.CREDIT_NOTE: ("CN2627-00001", "CN2627-02-00001", "BCN2627-00001", "BCN2627-02-00001"),
    K.DEBIT_NOTE: ("DN2627-00001", "DN2627-02-00001", "BDN2627-00001", "BDN2627-02-00001"),
    K.PAYMENT_VOUCHER: ("PV2627-00001", "PV2627-02-00001", "BPV2627-00001", "BPV2627-02-00001"),
    K.METAL_INVOICE: ("MI2627-00001", "MI2627-02-00001", "BMI2627-00001", "BMI2627-02-00001"),
    K.SELF_INVOICE: ("SI2627-00001", "SI2627-02-00001", "BSI2627-00001", "BSI2627-02-00001"),
    K.STOCK_TRANSFER: ("ST2627-00001", "ST2627-02-00001", "BST2627-00001", "BST2627-02-00001"),
    K.CASH_TRANSFER: ("CT2627-00001", "CT2627-02-00001", "BCT2627-00001", "BCT2627-02-00001"),
    K.SCHEME_RECEIPT: ("M2627CPY0001", "M2627-02-CPY0001", "B2627CPY0001", "B2627-02-CPY0001"),
    K.SCHEME_PAYOUT: ("M2627DISB0001", "M2627-02-DISB0001", "B2627DISB0001", "B2627-02-DISB0001"),
}
DAY = dt.date(2085, 5, 1)                                   # a year no other test uses


# ------------------------------------------------------------------ the formats
@pytest.mark.parametrize("kind", numbers.FORMATS)
def test_the_approved_formats(kind):
    made = tuple(numbers.build(kind, "2627", 1, letter=x, branch_code=b, short_code="Amar") for x in ("", "B") for b in ("01", "02"))
    assert made == APPROVED[kind]


def test_every_kind_has_a_format_and_the_codes_carry_the_letter():
    assert {*numbers.FORMATS, *numbers.CODES} == set(KINDS) and set(APPROVED) == set(numbers.FORMATS)
    joined = dt.date(2026, 9, 13)
    for kind, main, second in ((K.CUSTOMER, "MCUST000001", "BCUST000001"), (K.DEALER, "MDLR000001", "BDLR000001"),
                               (K.COUPON_LOT, "CL001", "BCL001")):
        assert (numbers.build_code(kind, 1), numbers.build_code(kind, 1, letter="B")) == (main, second)
    assert numbers.build_code(K.EMPLOYEE, 1, joined=joined) == "M0926emp001"
    assert numbers.build_code(K.EMPLOYEE, 1, letter="B", joined=joined) == "B0926emp001"


def test_a_tax_number_never_breaks_the_legal_length():
    tax = [k for k, f in numbers.FORMATS.items() if f.tax]
    assert set(tax) == {K.SALE, K.CREDIT_NOTE, K.DEBIT_NOTE, K.METAL_INVOICE, K.PAYMENT_VOUCHER, K.SELF_INVOICE, K.STOCK_TRANSFER,
                        K.CASH_TRANSFER}
    for kind in tax:
        assert len(numbers.build(kind, "2627", 99_999, letter="B", branch_code="02")) <= numbers.TAX_NUMBER_LENGTH
        with pytest.raises(numbers.NumbersUsedUp, match="99,999"):
            numbers.build(kind, "2627", 100_000)
    assert numbers.build(K.ORDER, "2627", 100_000) == "O2627-100000"        # no tax document: it grows, never cut


def test_one_million_tag_numbers_for_each_instance():
    ranges = [identity.TAG_RANGES[x] for x in LETTERS]
    assert [(numbering.tag_number_for(a), numbering.tag_number_for(b)) for a, b in ranges] == [
        ("10000008", "19999994"), ("20000006", "29999992"), ("30000004", "39999990"), ("40000002", "49999998")]
    assert all(b < c for (_, b), (c, _) in zip(ranges, ranges[1:]))


def test_a_tag_of_another_instance_says_so(monkeypatch):
    assert numbering.lookup_miss_message("10000008", "Not found") == "Not found"
    assert "belongs to the ERP with the letter B" in numbering.lookup_miss_message(" 20000006 ", "Not found")
    assert numbering.lookup_miss_message("50000009", "Not found").startswith(("Not found", "Tag Number 50000009 is not valid"))
    monkeypatch.setattr(settings, "instance_letter", "B")
    assert "belongs to the Main ERP" in numbering.lookup_miss_message("10000008", "Not found")
    assert numbering.lookup_miss_message("20000006", "Not found") == "Not found"


# ------------------------------------------------------------------ the series
async def _issue(kind=K.SALE, day=DAY, **kw) -> str:
    async with AsyncSessionLocal() as s:
        no = await numbers.issue(s, kind, day, await branches.current_id(s), **kw)
        await s.commit()
        return no


@pytest.mark.asyncio
async def test_each_year_has_its_own_series_also_side_by_side():
    march, april = dt.date(2087, 3, 31), dt.date(2087, 4, 1)
    assert [await _issue(day=d) for d in (march, april, march, april)] == [
        "S8687-00001", "S8788-00001", "S8687-00002", "S8788-00002"]


@pytest.mark.asyncio
async def test_kinds_do_not_share_a_series_but_dealers_do():
    assert await _issue(K.EXPENSE) == "EXP8586-00001" and await _issue(K.ORDER) == "O8586-00001"
    assert [await _issue(K.PURCHASE, short_code=c) for c in ("Amar", "Xy")] == ["Y8586AMA0001", "Y8586XYX0002"]


@pytest.mark.asyncio
async def test_a_failed_save_gives_its_number_back():
    first = await _issue(K.MELTING)
    async with AsyncSessionLocal() as s:
        assert await numbers.issue(s, K.MELTING, DAY, await branches.current_id(s)) == "ML8586-0002"
        await s.rollback()
    assert (first, await _issue(K.MELTING)) == ("ML8586-0001", "ML8586-0002")


@pytest.mark.asyncio
async def test_saves_at_the_same_moment_get_different_numbers_without_a_gap():
    """The first number of a new year, asked for by eight saves at once: one row, eight numbers."""
    day = dt.date(2089, 4, 1)

    async def one():
        async with AsyncSessionLocal() as s:
            no = await numbers.issue(s, K.STOCK_TRANSFER, day, bid)
            await asyncio.sleep(0.02)                       # the row stays locked until the save ends
            await s.commit()
            return no
    async with AsyncSessionLocal() as s:
        bid = await branches.current_id(s)
    made = await asyncio.gather(*(one() for _ in range(8)))
    assert sorted(made) == [f"ST8990-{n:05d}" for n in range(1, 9)]
    async with AsyncSessionLocal() as s:
        rows = (await s.execute(select(NumberSeries.last_no).where(NumberSeries.fy == "8990"))).scalars().all()
    assert rows == [8]


@pytest.mark.asyncio
async def test_a_series_is_of_a_branch_or_of_the_whole_instance():
    async with AsyncSessionLocal() as s:
        with pytest.raises(ValueError, match="needed"):
            await numbers.take(s, K.SALE, fy="8586")
        with pytest.raises(ValueError, match="not needed"):
            await numbers.take(s, K.CUSTOMER, branch_id=await branches.current_id(s))


# ------------------------------------------------------------------ what the database refuses
@pytest.mark.asyncio
@pytest.mark.parametrize("change", [
    lambda: update(NumberSeries).where(NumberSeries.fy == "8182").values(last_no=4),
    lambda: update(NumberSeries).where(NumberSeries.fy == "8182").values(fy="8283"),
    lambda: update(NumberSeries).where(NumberSeries.fy == "8182").values(kind=K.EXPENSE),
    lambda: delete(NumberSeries).where(NumberSeries.fy == "8182"),
    lambda: update(InstanceIdentity).values(letter="B"),
    lambda: update(InstanceIdentity).values(name="Other"),
    lambda: delete(InstanceIdentity),
    lambda: update(TagNumberCounter).values(last_value=2_999_999),
    lambda: update(TagNumberCounter).values(first_value=1_000_001),
    lambda: update(TagNumberCounter).values(next_value=1_000_000 - 1),
    lambda: delete(TagNumberCounter),
], ids=["lower", "year", "kind", "delete series", "letter", "name", "delete identity", "range end", "range start", "tag back",
        "delete counter"])
async def test_the_database_refuses(change):
    async with AsyncSessionLocal() as s:
        s.add(NumberSeries(kind=K.SALE, branch_id=(bid := await branches.current_id(s)), scope=bid, fy="8182", last_no=5))
        await s.flush()
        with pytest.raises(IntegrityError):
            await s.execute(change())
        await s.rollback()


@pytest.mark.asyncio
async def test_the_database_allows_one_series_of_a_kind_and_one_identity():
    async with AsyncSessionLocal() as s:
        bid = await branches.current_id(s)
    for row in (dict(kind="other", branch_id=bid, scope=bid), dict(kind=K.SALE, branch_id=None, scope=bid),
                dict(kind=K.SALE, branch_id=bid, scope=0), dict(kind=K.SALE, branch_id=bid, scope=bid, last_no=-1)):
        async with AsyncSessionLocal() as s:
            s.add(NumberSeries(**{"last_no": 1, **row}, fy="8182"))
            with pytest.raises(IntegrityError):
                await s.flush()
            await s.rollback()
    async with AsyncSessionLocal() as s:
        s.add(InstanceIdentity(id=2, instance_uid="x", letter="B", name="B", tag_first=2_000_000, tag_last=2_999_999))
        with pytest.raises(IntegrityError):
            await s.flush()
        await s.rollback()


# ------------------------------------------------------------------ the start
@pytest.mark.asyncio
@pytest.mark.parametrize(("setting", "value", "message"), [
    ("instance_letter", "B", "letter: the database has '', the server settings 'B'"),
    ("instance_name", "Secondary", "name: the database has 'Main'"),
    ("instance_uid", "another-database", "instance_uid: the database has"),
    ("instance_letter", "O", "It must be empty"), ("instance_letter", "M", "It must be empty")])
async def test_the_erp_does_not_start_on_the_database_of_another_instance(monkeypatch, setting, value, message):
    await identity.at_start()                               # the test database is Main's
    monkeypatch.setattr(settings, setting, value)
    with pytest.raises(identity.InstanceError) as e:
        await identity.at_start()
    assert message in e.value.message

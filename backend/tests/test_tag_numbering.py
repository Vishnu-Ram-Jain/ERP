"""Tag Printing P1: the Tag Number generator itself (inventory/numbering.py).

Owner-approved format (2026-12-16): a 7-digit shop-wide serial (1000000-9999999) from one counter
row, then its standard Luhn check digit; the first number is 10000008. Allocation runs inside the
caller's transaction under the counter's row lock, skips numbers already on a product and gives
its numbers back on rollback. Receipt tagging and Non-Tag Entry are covered in
test_tag_number_integration.py.

The test database is shared by the whole session, so every test reads the counter first and
asserts relative to it, and every test here rolls its allocations back.
"""
import asyncio

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from app.core.database import AsyncSessionLocal
from app.modules.inventory import numbering
from app.modules.inventory.models import TAG_SERIAL_FIRST, Product, TagNumberCounter
from app.modules.inventory.numbering import (
    is_valid_tag_number,
    luhn_check_digit,
    luhn_valid,
    tag_number_for,
)
from tests._tag_counter import LAST

pytestmark = pytest.mark.asyncio

APPROVED = [(1000000, "10000008"), (1000001, "10000016"), (1000002, "10000024"),
            (1234567, "12345674"), (9999999, "99999997")]


# ------------------------------------------------------------------ helpers
async def _counter() -> int:
    async with AsyncSessionLocal() as s:
        return (await s.execute(select(TagNumberCounter.next_value).where(TagNumberCounter.id == 1))).scalar_one()


def _expected(start: int, n: int) -> list[str]:
    return [tag_number_for(s) for s in range(start, start + n)]



# ------------------------------------------------------------------ Luhn
@pytest.mark.parametrize("serial,tag", APPROVED)
async def test_approved_examples(serial, tag):
    assert tag_number_for(serial) == tag
    assert luhn_check_digit(str(serial)) == int(tag[-1])
    assert is_valid_tag_number(tag) and luhn_valid(tag)


async def test_luhn_matches_the_standard_algorithm():
    # Independent reference values of the standard Luhn algorithm (ISO/IEC 7812-1 examples).
    assert luhn_check_digit("7992739871") == 3            # 79927398713
    assert luhn_valid("79927398713") and not luhn_valid("79927398710")
    assert luhn_valid("4539578763621486")                   # a well-known valid test card number
    assert luhn_check_digit("0") == 0 and luhn_check_digit("1") == 8
    # Leading zeros do not change a Luhn check digit (computed from the right).
    assert luhn_check_digit("0001234567") == luhn_check_digit("1234567") == 4


async def test_lengths_characters_and_leading_zero():
    for bad in ("", "1000000", "100000088", "1000000a", "1000 008", "١٠٠٠٠٠٠٨", " 10000008", None, 10000008):
        assert not is_valid_tag_number(bad), bad
    # Zero-padded: 8 digits with a correct check digit but a leading 0 is not a new Tag Number.
    padded = "0" + "123456" + str(luhn_check_digit("0123456"))
    assert luhn_valid(padded) and not is_valid_tag_number(padded)
    for serial in (0, 999_999, 10_000_000, -1000000, True):
        with pytest.raises(ValueError):
            tag_number_for(serial)
    for payload in ("", "12a", "１２"):
        with pytest.raises(ValueError):
            luhn_check_digit(payload)


async def test_every_single_digit_change_is_detected():
    for _, tag in APPROVED:
        for pos in range(8):
            for d in "0123456789":
                if d != tag[pos]:
                    assert not is_valid_tag_number(tag[:pos] + d + tag[pos + 1:]), (tag, pos, d)


async def test_adjacent_transpositions_are_detected():
    # Standard Luhn catches every adjacent swap EXCEPT 0<->9 (see the next test); none of the
    # approved numbers has an adjacent 0/9 pair, so every swap of them is caught.
    for _, tag in APPROVED:
        for pos in range(7):
            a, b = tag[pos], tag[pos + 1]
            if a == b:
                continue
            swapped = tag[:pos] + b + a + tag[pos + 2:]
            assert not is_valid_tag_number(swapped), (tag, swapped)
    assert not is_valid_tag_number("10000080") and not is_valid_tag_number("10000018")


async def test_09_90_transposition_is_a_known_luhn_limitation():
    """Swapping an adjacent "09" and "90" leaves the Luhn sum unchanged (0 and 9 contribute 0 and
    9 in either position: 9 doubled is 18 -> 9), so the swapped number is ALSO valid. The check
    digit cannot catch this typo; only the exact lookup (no such piece) can."""
    pairs = [(tag_number_for(1000009), "10000909"),       # 10000099 <-> 10000909
             (tag_number_for(1234509), "12345906")]       # 12345096 <-> 12345906
    for original, swapped in pairs:
        assert is_valid_tag_number(original) and is_valid_tag_number(swapped), (original, swapped)
        assert sorted(original) == sorted(swapped) and original != swapped
        diff = [i for i in range(8) if original[i] != swapped[i]]
        assert len(diff) == 2 and diff[1] == diff[0] + 1                    # one adjacent swap
        assert {original[diff[0]], original[diff[1]]} == {"0", "9"}
    assert pairs[0][0] == "10000099"
    # Every other adjacent swap of these numbers IS detected.
    for original, _ in pairs:
        for pos in range(7):
            a, b = original[pos], original[pos + 1]
            if a != b and {a, b} != {"0", "9"}:
                assert not is_valid_tag_number(original[:pos] + b + a + original[pos + 2:])


# ------------------------------------------------------------------ counter
async def test_sequential_allocation_and_several_in_one_transaction():
    start = await _counter()
    async with AsyncSessionLocal() as s:
        assert await numbering.allocate(s, 1) == _expected(start, 1)
        assert await numbering.allocate(s, 3) == _expected(start + 1, 3)          # one transaction
        await s.rollback()                                                       # gives them back
    assert await _counter() == start


async def test_allocation_skips_numbers_already_on_a_product():
    start = await _counter()
    async with AsyncSessionLocal() as s:
        from app.modules.branches.models import Branch
        branch = (await s.execute(select(Branch.id).order_by(Branch.id).limit(1))).scalar_one()
        # e.g. an all-digit Tag Number typed in the past that equals the next serials
        s.add_all([Product(branch_id=branch, name="Historical", tag_number=tag_number_for(start)),
                   Product(branch_id=branch, name="Historical", tag_number=tag_number_for(start + 2))])
        await s.flush()
        assert await numbering.allocate(s, 3) == [tag_number_for(start + 1)] + _expected(start + 3, 2)
        counter = (await s.execute(select(TagNumberCounter.next_value))).scalar_one()
        assert counter == start + 5
        await s.rollback()
    assert await _counter() == start


async def test_range_exhaustion_fails_clearly_and_issues_nothing():
    start = await _counter()
    async with AsyncSessionLocal() as s:
        await s.execute(update(TagNumberCounter).values(next_value=LAST))
        with pytest.raises(numbering.TagNumbersExhausted) as e:
            await numbering.allocate(s, 2)
        assert "used up" in e.value.message and e.value.details["remaining"] == 1
        assert await numbering.allocate(s, 1) == ["19999994"]                      # the very last of Main
        with pytest.raises(numbering.TagNumbersExhausted):
            await numbering.allocate(s, 1)
        assert (await s.execute(select(TagNumberCounter.next_value))).scalar_one() == LAST + 1
        await s.rollback()
    assert await _counter() == start


async def test_database_constraints_protect_the_counter():
    for value in (TAG_SERIAL_FIRST - 1, LAST + 2):
        async with AsyncSessionLocal() as s:
            with pytest.raises(IntegrityError):
                await s.execute(update(TagNumberCounter).values(next_value=value))
            await s.rollback()
    async with AsyncSessionLocal() as s:
        s.add(TagNumberCounter(id=2, next_value=TAG_SERIAL_FIRST, first_value=TAG_SERIAL_FIRST, last_value=LAST))                 # one row only
        with pytest.raises(IntegrityError):
            await s.flush()
        await s.rollback()
    async with AsyncSessionLocal() as s:
        assert (await s.execute(select(func.count()).select_from(TagNumberCounter))).scalar_one() == 1


async def test_rolled_back_allocation_consumes_nothing():
    start = await _counter()
    async with AsyncSessionLocal() as s:
        lost = await numbering.allocate(s, 2)
        await s.rollback()
    async with AsyncSessionLocal() as s:
        again = await numbering.allocate(s, 2)
        await s.rollback()
    assert lost == again == _expected(start, 2)
    assert await _counter() == start


async def test_concurrent_allocations_never_share_a_number():
    """B waits for A's counter lock; it then continues after A's committed numbers. B's own
    rollback gives its numbers back."""
    start = await _counter()
    a = AsyncSessionLocal()
    b = AsyncSessionLocal()
    try:
        got_a = await numbering.allocate(a, 3)
        task = asyncio.create_task(numbering.allocate(b, 2))
        await asyncio.sleep(0.5)
        assert not task.done(), "a second allocation ran while the first held the counter lock"
        await a.commit()
        got_b = await asyncio.wait_for(task, 10)
        assert got_a == _expected(start, 3) and got_b == _expected(start + 3, 2)
        await b.rollback()
    finally:
        await a.close()
        await b.close()
    assert await _counter() == start + 3      # A's numbers stay issued (never reused), B's came back

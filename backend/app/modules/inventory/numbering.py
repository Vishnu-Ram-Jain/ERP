"""Tag Numbers: the one place new Tag Numbers come from (owner-approved format, 2026-12-16).

A new Tag Number is exactly 8 digits: a 7-digit shop-wide serial (1000000-9999999, so the first
digit is never 0) followed by its standard Luhn check digit. Serial 1000000 is Tag Number
10000008. Each instance has its own million serials (Main 1000000-1999999), so the first digit says
which instance made the piece. No prefix, purity or category is part of it.

Receipt tagging, Non-Tag Entry and Old Silver Receipt tagging take their numbers from
``allocate``; nothing else creates Tag Numbers, and a client can never choose one. Printing never
creates or changes a number.

Allocation (``allocate``) runs inside the caller's transaction, after the caller's other locks:

1. Lock the counter row (``lock_row``: a real write lock on SQLite and PostgreSQL). Lock order
   everywhere is: the purchase row (receipt tagging) or the Old Silver Receipt, THEN the
   counter. After taking the counter a caller only writes rows of its own, already locked purchase
   or receipt and rows it inserts, so it never waits for a transaction that is itself waiting for the counter: no deadlock cycle can form.
2. Read ``next_value`` and build candidates from it. A candidate already used by any product
   (live, sold, reversed or voided; e.g. an all-digit number typed in the past) is skipped, never
   overwritten.
3. Write the advanced ``next_value``. The counter update commits or rolls back WITH the pieces:
   a failed creation consumes no number (a database sequence would, which is why a table is
   used).

The unique index on ``products.tag_number`` remains the final guard against duplicates.

What the check digit guarantees (standard Luhn): it detects EVERY single-digit substitution and
every swap of two adjacent digits EXCEPT 0<->9 ("09" <-> "90", e.g. 10000099 and 10000909 are
both valid). It does not detect every error (for example some twin or jump errors). A failed check
therefore proves a number was mistyped; a passed check does not prove it was typed correctly.

Tag Numbers issued before this format (e.g. ``SBB-925-000123``) are never renumbered and stay
valid everywhere: lookups match the stored number exactly, whatever its format. The check digit
is only used to explain why an 8-digit number that matches nothing was probably mistyped
(``lookup_miss_message``).
"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.locking import lock_row
from app.core.exceptions import AppError
from app.modules.instance import identity
from app.modules.inventory.models import (
    TAG_SERIAL_FIRST,
    TAG_SERIAL_LAST,
    Product,
    TagNumberCounter,
)

COUNTER_ID = 1
TAG_LENGTH = 8


class TagNumbersExhausted(AppError):
    status_code = 409
    code = "tag_numbers_exhausted"


class TagCounterMissing(AppError):
    status_code = 500
    code = "tag_counter_missing"


def luhn_check_digit(payload: str) -> int:
    """The standard Luhn (mod 10) check digit for a string of decimal digits.

    Starting from the rightmost payload digit, every second digit is doubled (9 subtracted
    when the result exceeds 9); the check digit brings the total to a multiple of 10."""
    if not payload or not payload.isascii() or not payload.isdigit():
        raise ValueError("The Luhn payload must be a non-empty string of digits 0-9.")
    total = 0
    for i, ch in enumerate(reversed(payload)):
        d = int(ch)
        if i % 2 == 0:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return (10 - total % 10) % 10


def luhn_valid(number: str) -> bool:
    """True when the last digit of ``number`` is the Luhn check digit of the rest."""
    if not isinstance(number, str) or len(number) < 2 or not number.isascii() or not number.isdigit():
        return False
    return luhn_check_digit(number[:-1]) == int(number[-1])


def tag_number_for(serial: int) -> str:
    """The Tag Number of a 7-digit serial: the serial followed by its check digit."""
    if isinstance(serial, bool) or not isinstance(serial, int) or not TAG_SERIAL_FIRST <= serial <= TAG_SERIAL_LAST:
        raise ValueError(f"A Tag Number serial must be an integer from {TAG_SERIAL_FIRST} to {TAG_SERIAL_LAST}.")
    payload = str(serial)
    return f"{payload}{luhn_check_digit(payload)}"


def is_valid_tag_number(value: str) -> bool:
    """True for a well-formed new-format Tag Number: exactly 8 ASCII digits, first digit not 0,
    correct check digit. Historical Tag Numbers are NOT expected to pass (they need not)."""
    return (
        isinstance(value, str) and len(value) == TAG_LENGTH and value.isascii() and value.isdigit()
        and value[0] != "0" and luhn_valid(value)
    )


def looks_like_mistyped_tag(value: str) -> bool:
    """8 digits that are not a valid new-format Tag Number (wrong check digit or a leading 0)."""
    v = (value or "").strip()
    return len(v) == TAG_LENGTH and v.isascii() and v.isdigit() and not is_valid_tag_number(v)


def instance_of(value: str) -> str | None:
    """The letter of the instance whose range a valid Tag Number is in; None when no instance has it."""
    serial = int(value[:-1])
    return next((x for x, (first, last) in identity.TAG_RANGES.items() if first <= serial <= last), None)


def lookup_miss_message(value: str, default: str) -> str:
    """Message for a Tag Number that matched NO record (call only after the exact lookup).

    An 8-digit input that fails the check digit was almost certainly mistyped or misread, so say
    so; anything else (including historical formats) gets the caller's normal not-found text."""
    v = (value or "").strip()
    if looks_like_mistyped_tag(v):
        return (f"Tag Number {v} is not valid: its check digit does not match, so it was probably "
                "mistyped or misread. Check the number and scan or enter it again.")
    if is_valid_tag_number(v) and (owner := instance_of(v)) not in (None, identity.configured()["letter"]):
        return (f"Tag Number {v} belongs to {f'the ERP with the letter {owner}' if owner else 'the Main ERP'}, not to this one. "
                "Its piece can only be found there.")
    return default


async def allocate(session: AsyncSession, count: int) -> list[str]:
    """Issue ``count`` new Tag Numbers inside the caller's transaction (see the module notes).

    The caller must create the pieces in the same transaction and must already hold any
    purchase lock it needs. Raises TagNumbersExhausted when fewer than ``count`` serials remain
    (nothing is issued then)."""
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise ValueError("count must be a positive integer")
    await lock_row(session, TagNumberCounter, COUNTER_ID, column="next_value")
    counter = (
        await session.execute(
            select(TagNumberCounter)
            .where(TagNumberCounter.id == COUNTER_ID)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if counter is None:
        raise TagCounterMissing(
            "The Tag Number counter is not set up in this database. Apply the database "
            "migrations (alembic upgrade head) and run the setup (python -m app.seed) before creating inventory."
        )
    serial = int(counter.next_value)
    tags: list[str] = []
    while len(tags) < count:
        need = count - len(tags)
        if serial + need - 1 > counter.last_value:
            raise TagNumbersExhausted(
                f"Cannot issue {count} new Tag Number(s): the Tag Number range "
                f"({counter.first_value}-{counter.last_value}) is used up. Nothing was created.",
                details={"remaining": max(0, counter.last_value - int(counter.next_value) + 1)},
            )
        batch = [tag_number_for(s) for s in range(serial, serial + need)]
        taken = set(
            (await session.execute(select(Product.tag_number).where(Product.tag_number.in_(batch)))).scalars()
        )
        tags.extend(t for t in batch if t not in taken)
        serial += need
    counter.next_value = serial
    await session.flush()
    return tags

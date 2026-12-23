"""Savings Scheme rules that need no database (mirrored in frontend/src/features/schemes/schemeRules.ts).

Money: 2 dp ROUND_HALF_UP. Grams: 3 dp ROUND_HALF_UP, once per receipt (P5): a receipt of n
instalments converts its whole amount at its rate, never instalment by instalment.
"""
import calendar
import datetime as dt
from decimal import Decimal

from app.common.money import money
from app.modules.sales.pricing import w3
from app.modules.schemes.models import (
    BONUS_FLAT, BONUS_INSTALMENTS, BONUS_NONE, BONUS_PERCENT, MONEY, SERIAL_DIGITS, SERIAL_MAX, WEIGHT,
)

GROUP_CODE_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"


def group_code_error(code: str) -> str | None:
    """2-8 capital letters / digits, starting with a letter. The Chit ID is the code plus EXACTLY 4
    digits, so two different codes can never give the same Chit ID: IDs of equal length come from
    codes of equal length, which then must be the same code (unique). WS5 + 0002 = WS50002."""
    if not (2 <= len(code) <= 8):
        return "The Group Code must be 2-8 characters."
    if not code[0].isalpha():
        return "The Group Code must start with a letter."
    if any(ch not in GROUP_CODE_CHARS for ch in code):
        return "The Group Code may contain only capital letters and digits."
    return None


def chit_no(group_code: str, serial: int) -> str:
    if not (1 <= serial <= SERIAL_MAX):
        raise ValueError("serial out of range")
    return f"{group_code}{serial:0{SERIAL_DIGITS}d}"


def add_months(day: dt.date, months: int) -> dt.date:
    m = day.month - 1 + months
    y, m = day.year + m // 12, m % 12 + 1
    return dt.date(y, m, min(day.day, calendar.monthrange(y, m)[1]))


def maturity_date(enrol: dt.date, months: int) -> dt.date:
    """The expected completion date: the last instalment falls due ``months - 1`` months after
    enrolment; the scheme matures one month after enrolment + (months - 1), i.e. enrol + months."""
    return add_months(enrol, months)


def due_date(enrol: dt.date, due_no: int) -> dt.date:
    """Instalment n (1-based) falls due n - 1 months after enrolment."""
    return add_months(enrol, due_no - 1)


def grams_for(amount: Decimal, rate: Decimal) -> Decimal:
    """Grams of one receipt: round3(amount / rate), once per receipt (P5)."""
    return w3(Decimal(amount) / Decimal(rate))


def rounding_bound(receipts: int) -> Decimal:
    """Most a chit's grams can differ from the unrounded total: 0.0005 g per receipt (P5)."""
    return Decimal("0.0005") * receipts


def bonus(kind: str, bonus_type: str, value: Decimal, months: int, principal: Decimal, grams: Decimal | None,
          instalment: Decimal) -> Decimal:
    """The maturity bonus earned by a complete chit (₹ for Money, grams for Weight).

    flat: the value (₹ or g). percent: value % of the principal (₹ or g). instalments: Money ->
    value x instalment; Weight -> value x the average grams per instalment."""
    value = Decimal(value)
    if bonus_type == BONUS_NONE or value <= 0:
        return Decimal("0") if kind == MONEY else Decimal("0.000")
    if kind == MONEY:
        if bonus_type == BONUS_FLAT:
            return money(value)
        if bonus_type == BONUS_PERCENT:
            return money(Decimal(principal) * value / 100)
        return money(Decimal(instalment) * value)
    g = Decimal(grams or 0)
    if bonus_type == BONUS_FLAT:
        return w3(value)
    if bonus_type == BONUS_PERCENT:
        return w3(g * value / 100)
    if bonus_type == BONUS_INSTALMENTS:
        return w3(g / months * value)
    return Decimal("0.000")


def instalment_error(amount: Decimal, instalment: Decimal, n: int) -> str | None:
    """A receipt pays whole instalments of the chit's fixed amount."""
    if n < 1:
        return "Pay at least one instalment."
    if money(amount) != money(Decimal(instalment) * n):
        return (f"{n} instalment{'s' if n > 1 else ''} of ₹{money(instalment)} is ₹{money(Decimal(instalment) * n)}; "
                f"the amount must be exactly that.")
    return None


def is_weight(kind: str) -> bool:
    return kind == WEIGHT


def late_dues(enrol: dt.date, late_days: int | None, receipts: list[tuple[dt.date, int, int]]) -> list[int]:
    """Dues paid after due date + ``late_days`` ("within N days" rule). ``receipts``: (payment date,
    first due, last due) of each active receipt. Paying in advance is never late."""
    if late_days is None:
        return []
    out = []
    for day, first, last in receipts:
        for k in range(first, last + 1):
            if day > due_date(enrol, k) + dt.timedelta(days=late_days):
                out.append(k)
    return out


def split_out(want: Decimal, offer: Decimal, bonus: Decimal, principal: Decimal) -> tuple[Decimal, Decimal, Decimal]:
    """Take ``want`` from a disbursement in the order offer -> bonus -> principal (all in the same unit).
    Returns the (offer, bonus, principal) parts; their sum is min(want, offer + bonus + principal)."""
    o = min(want, offer)
    b = min(want - o, bonus)
    p = min(want - o - b, principal)
    return o, b, p


def cost_share(principal_used: Decimal, principal_left: Decimal, cost_left: Decimal) -> Decimal:
    """Cost basis of principal used: proportional, 2 dp; the last use takes all that is left, so the
    shares add up to exactly the ₹ collected."""
    if principal_used >= principal_left:
        return money(cost_left)
    if principal_left <= 0:
        return Decimal("0.00")
    return money(Decimal(cost_left) * Decimal(principal_used) / Decimal(principal_left))

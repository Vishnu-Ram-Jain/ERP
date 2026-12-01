"""Money convention: two decimal places, nearest paisa, ROUND_HALF_UP.

Every currency figure — an amount a user enters and every amount calculated from it —
goes through :func:`money`, so a stored value, the API response and any later
recalculation agree (an unchanged re-save never changes a figure). Weights and
percentages are NOT money and keep their own precision rules.
"""
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated

from pydantic import AfterValidator

MONEY_Q = Decimal("0.01")


def money(value) -> Decimal:
    """``value`` rounded to the nearest paisa, halves away from zero (ROUND_HALF_UP)."""
    if value is None:
        value = 0
    if isinstance(value, float):  # never let a binary float decide a half-paisa case
        value = repr(value)
    return Decimal(value).quantize(MONEY_Q, rounding=ROUND_HALF_UP)


# A money input: normalised to the nearest paisa as soon as it is received, so the
# rounded value is the one that is calculated with, stored and returned.
Money = Annotated[Decimal, AfterValidator(money)]

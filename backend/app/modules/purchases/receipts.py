"""Purchase Receipt No (owner decision 2026-12-09, ERP-DEV-006).

Format: ``Y`` + financial year + dealer code + counter, e.g. ``Y2627AMA0001``.

* Financial year: the Indian FY (April-March) of the purchase's Transaction Date, as four
  digits: FY 2026-27 -> ``2627``.
* Dealer code: the first three LETTERS (A-Z) of the dealer's Short Code, in upper case.
  Anything else (spaces, digits, punctuation, non-Latin letters) is skipped. A Short Code
  with fewer than three letters is padded with ``X`` ("Ab 1" -> ``ABX``); no dealer or no
  letter at all gives ``XXX``.
* Counter: ONE shop-wide running counter per financial year (not per dealer, not per
  branch), restarting at 0001 each year: Y2627AMA0001, Y2627XYZ0002, Y2627AMA0003. At least
  four digits; above 9999 it simply grows (Y2627AMA10000): it is never truncated or reused.

A number is issued once, when the purchase is POSTED, and never changes after that: a later
change of the purchase's dealer, or of the dealer's Short Code, does not alter it. A
cancelled purchase keeps its number, so a number is never issued twice.

Concurrency: posting takes the branch row lock before reading the highest counter
(``service.post_purchase``), and ``purchases.receipt_no`` is unique, so two simultaneous
posts can never get the same number. The shop has one branch; a second branch would need a
shop-wide lock for the shared counter.

Receipts issued before this format (e.g. ``M2627RMO0001``) were renumbered by migration
``f6d2b8e4a7c1``; their earlier number is kept in ``purchases.original_receipt_no`` and is
still searchable.
"""
import datetime as dt

PREFIX = "Y"
CODE_LEN = 3
COUNTER_MIN_DIGITS = 4
NO_CODE = "X"


def fy_code(day: dt.date) -> str:
    """Indian financial year (Apr-Mar) as a 4-digit code, e.g. FY2026-27 -> '2627'."""
    start = day.year if day.month >= 4 else day.year - 1
    return f"{start % 100:02d}{(start + 1) % 100:02d}"


def dealer_code(short_code: str | None) -> str:
    letters = "".join(ch for ch in (short_code or "").upper() if "A" <= ch <= "Z")
    return letters[:CODE_LEN].ljust(CODE_LEN, NO_CODE)


def year_prefix(day: dt.date) -> str:
    return f"{PREFIX}{fy_code(day)}"


def counter_of(receipt_no: str | None, prefix: str) -> int | None:
    """The counter of a receipt number in this format and year, else None."""
    if not receipt_no or not receipt_no.startswith(prefix):
        return None
    tail = receipt_no[len(prefix) + CODE_LEN:]
    if len(tail) < COUNTER_MIN_DIGITS or not tail.isdigit():
        return None
    return int(tail)


def build(day: dt.date, short_code: str | None, counter: int) -> str:
    return f"{year_prefix(day)}{dealer_code(short_code)}{counter:0{COUNTER_MIN_DIGITS}d}"

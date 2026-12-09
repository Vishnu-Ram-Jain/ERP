"""Customer mobile numbers: one normalised form, used for uniqueness (Phase 3, item 7).

Owner decision 2026-12-09: "+91 98480 12345", "098480 12345", "98480-12345" and
"9848012345" are the same number. The number is stored as entered (for display) and,
next to it, in this normalised form (``customers.mobile_normalized``), which is unique
across customers that are not deleted (active and inactive customers both keep theirs).

The migration ``a7c3e9d1b5f2`` holds a frozen copy of ``normalise_mobile``; the two must
give the same result for the same input.
"""
import re

_NON_DIGIT = re.compile(r"\D+")


def normalise_mobile(raw: str | None) -> str | None:
    """The digits of an Indian mobile number without its country prefix or trunk zero.

    * formatting is ignored: everything but digits (spaces, dashes, dots, brackets, ``+``);
    * then a country prefix is removed from what would otherwise be a 10-digit number:
      ``0091`` + 10 digits, ``91`` + 10 digits, or a trunk ``0`` + 10 digits;
    * any other length is kept as its digits (nothing is guessed);
    * no digit at all gives ``None`` (such a value reserves nothing).
    """
    digits = _NON_DIGIT.sub("", raw or "")
    if not digits:
        return None
    if len(digits) == 14 and digits.startswith("0091"):
        return digits[4:]
    if len(digits) == 12 and digits.startswith("91"):
        return digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        return digits[1:]
    return digits

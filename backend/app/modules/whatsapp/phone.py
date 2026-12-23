"""WhatsApp recipient numbers: one international form (E.164, e.g. ``+919848012345``).

The customer's registered mobile is stored as typed and normalised without a country code
(``customers/mobile.py``, owner decision 2026-12-09). A WhatsApp number needs its country, so:

* without ``+``: an Indian mobile, the same forms the customer master accepts ("98480 12345", "098480-12345",
  "+91 98480 12345", "0091 ..."), normalised by ``normalise_mobile`` and then required to be 10 digits starting 6-9;
* with ``+``: any country, 8 to 15 digits in all; ``+91`` must still be a valid Indian mobile.

Nothing is guessed: a landline, a short number or a 10-digit number not starting 6-9 is refused, and the registered
mobile is suggested only when it passes these rules. The frontend mirror is ``features/whatsapp/phoneRules.ts``.
"""
import re

from app.core.exceptions import ValidationError
from app.modules.customers.mobile import normalise_mobile

INVALID = ("Enter a 10-digit Indian mobile number, or a number of another country starting with + and its "
           "country code.")
_FORMATTING = re.compile(r"[\s\-().]+")
_INDIAN = re.compile(r"^[6-9]\d{9}$")


def parse(raw: str | None) -> str | None:
    """The E.164 form of ``raw``, or None when it is not a valid WhatsApp number."""
    text = _FORMATTING.sub("", raw or "")
    if not text:
        return None
    if text.startswith("+"):
        digits = text[1:]
        if not digits.isdigit() or not 8 <= len(digits) <= 15:
            return None
        if digits.startswith("91"):
            return f"+{digits}" if _INDIAN.match(digits[2:]) else None
        return f"+{digits}"
    if not text.isdigit():
        return None
    national = normalise_mobile(text)
    return f"+91{national}" if national and _INDIAN.match(national) else None


def require(raw: str | None, field: str = "recipient") -> str:
    """``parse`` or a field-specific 422."""
    number = parse(raw)
    if number is None:
        raise ValidationError(INVALID, details={"field": field})
    return number


def from_registered_mobile(mobile: str | None) -> str | None:
    """The registered mobile as a WhatsApp suggestion, only when it is a valid Indian mobile. A foreign or unclear
    mobile is not suggested: its country cannot be known (the master keeps no country code)."""
    text = _FORMATTING.sub("", mobile or "")
    if text.startswith("+") and not text.startswith("+91"):
        return None
    return parse(text)


def display(number: str) -> str:
    """``+91 98480 12345`` for an Indian number, the E.164 form otherwise."""
    if number.startswith("+91") and len(number) == 13:
        return f"+91 {number[3:8]} {number[8:]}"
    return number


def mask(number: str | None) -> str:
    """For audit rows and readers without customer rights: ``+91 98XXX XX345``."""
    if not number:
        return ""
    if number.startswith("+91") and len(number) == 13:
        return f"+91 {number[3:5]}XXX XX{number[10:]}"
    return number[:4] + "X" * max(len(number) - 7, 0) + number[-3:]

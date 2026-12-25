"""GSTIN format check (Sales Stage 3, owner approval 2026-12-11).

A GSTIN is 15 characters: 2-digit state code, 10-character PAN (5 letters, 4 digits,
1 letter), entity number (1-9 or A-Z), the letter Z, and a check character. ``check`` looks at
the FORMAT only and is used wherever an old value may be sent back unchanged; ``problem`` also
checks the last character and is used for a new or changed number (GST Phase 1A). Whether the
number is registered is not something Silvix can know.
Values are stored in upper case without spaces.
"""
import re

from app.common.gst_states import STATES

GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
GSTIN_LEN = 15


_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def check_character(first14: str) -> str:
    """The 15th character that belongs to the first 14 (weights 1 and 2 in turn, base 36)."""
    total = 0
    for n, c in enumerate(first14):
        value = _CHARS.index(c) * (1 + n % 2)
        total += value // 36 + value % 36
    return _CHARS[-total % 36]


def problem(value: str | None) -> str | None:
    """Why a new or changed GSTIN cannot be saved; None when it is empty or correct."""
    v = normalise(value)
    if not v:
        return None
    if not GSTIN_RE.match(v):
        return "GSTIN must be 15 characters in the GST format, e.g. 36ABCDE1234F1Z1"
    if v[-1] != check_character(v[:14]):
        return "GSTIN is not correct: its last character does not match the rest. Check it against the certificate"
    if v[:2] not in STATES:
        return f"GSTIN starts with {v[:2]}, which is not a State code"
    return None


def normalise(value: str | None) -> str:
    return (value or "").replace(" ", "").strip().upper()


def check(value: str | None, *, required: bool = False) -> str:
    """The normalised GSTIN, or "" when empty and not required. Raises ValueError (for a
    Pydantic validator) when the format is wrong."""
    v = normalise(value)
    if not v:
        if required:
            raise ValueError("GSTIN is required")
        return ""
    if not GSTIN_RE.match(v):
        raise ValueError("GSTIN must be 15 characters in the GST format, e.g. 36ABCDE1234F1Z5")
    return v

"""GSTIN format check (Sales Stage 3, owner approval 2026-12-11).

A GSTIN is 15 characters: 2-digit state code, 10-character PAN (5 letters, 4 digits,
1 letter), entity number (1-9 or A-Z), the letter Z, and a check character. Only the
FORMAT is checked here; whether the number is registered is not something Silvix can know.
Values are stored in upper case without spaces.
"""
import re

GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
GSTIN_LEN = 15


def normalise(value: str | None) -> str:
    return (value or "").replace(" ", "").strip().upper()


def is_valid(value: str | None) -> bool:
    return bool(GSTIN_RE.match(normalise(value)))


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

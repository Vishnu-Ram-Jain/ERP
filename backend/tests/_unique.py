"""Short test codes that can never clash inside one test run.

``uuid4().hex[:6]`` looks unique but is not: with a few hundred codes in one database two of them
are sometimes equal, and an unrelated test then fails with "Short code … is already in use".
``uniq(n)`` counts instead. Every code of one length is different until all of them have been used,
and the same tests in the same order always get the same codes.
"""
from __future__ import annotations

from collections import defaultdict
from itertools import count

HEX = "0123456789abcdef"
_STEP = 1_000_003            # prime, so it shares no factor with any alphabet used here
_counters: dict[tuple[int, str], count] = defaultdict(count)


def uniq(length: int, alphabet: str = HEX) -> str:
    """The next unused code of ``length`` characters. The digits are spread out, so that a search
    for one code does not find its neighbours."""
    base = len(alphabet)
    size = base ** length
    n = next(_counters[length, alphabet])
    if n >= size:
        raise RuntimeError(f"all {size} codes of {length} characters are used")
    value = (n * _STEP + size // 3) % size
    digits = []
    for _ in range(length):
        value, d = divmod(value, base)
        digits.append(alphabet[d])
    return "".join(reversed(digits))

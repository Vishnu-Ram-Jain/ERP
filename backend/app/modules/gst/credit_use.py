"""Which credit pays which tax (GST Phase 2, section 10 of the design; CGST Act s.49, 49A, rule 88A, Circular 98/17/2019 and
the GSTN advisory of February 2026).

* Integrated tax credit pays integrated tax first, then central and state tax in any split. It is used up before central or
  state credit is touched.
* Central credit pays central tax, then integrated tax; state credit pays state tax, then integrated tax. Neither ever pays
  the other.
* Reverse charge, interest and late fee are paid in cash: they are not part of ``due`` here.

Only calculation: no database, nothing is saved here.
"""
from decimal import ROUND_DOWN, Decimal

from pydantic import BaseModel

from app.modules.itc.amounts import NONE, Tax

_ZERO = Decimal("0")
_PAISA = Decimal("0.01")
# field -> (credit used, tax paid)
WAYS = {"igst_igst": ("igst", "igst"), "igst_cgst": ("igst", "cgst"), "igst_sgst": ("igst", "sgst"), "cgst_cgst": ("cgst", "cgst"),
        "cgst_igst": ("cgst", "igst"), "sgst_sgst": ("sgst", "sgst"), "sgst_igst": ("sgst", "igst")}
NAMES = {"igst": "integrated tax", "cgst": "central tax", "sgst": "state tax"}


class Use(BaseModel):
    """``igst_cgst``: integrated tax credit used for central tax."""
    igst_igst: Decimal = _ZERO
    igst_cgst: Decimal = _ZERO
    igst_sgst: Decimal = _ZERO
    cgst_cgst: Decimal = _ZERO
    cgst_igst: Decimal = _ZERO
    sgst_sgst: Decimal = _ZERO
    sgst_igst: Decimal = _ZERO

    def _sum(self, side: int) -> Tax:
        out = dict.fromkeys(("cgst", "sgst", "igst"), _ZERO)
        for way, ends in WAYS.items():
            out[ends[side]] += getattr(self, way)
        return Tax(**out)

    @property
    def used(self) -> Tax:
        """The credit used, by its kind."""
        return self._sum(0)

    @property
    def paid(self) -> Tax:
        """The tax paid with credit, by its kind."""
        return self._sum(1)


def _split(amount: Decimal, one: Decimal, two: Decimal) -> tuple[Decimal, Decimal]:
    """``amount`` over two needs as evenly as they allow. It is never more than both together."""
    half = (amount / 2).quantize(_PAISA, rounding=ROUND_DOWN)
    b = min(half, two)
    a = min(amount - b, one)
    return a, amount - a


def propose(available: Tax, due: Tax) -> Use:
    """The use that needs the least cash."""
    igst_igst = min(available.igst, due.igst)
    left, still = available.igst - igst_igst, due.igst - igst_igst
    need_c, need_s = max(due.cgst - available.cgst, _ZERO), max(due.sgst - available.sgst, _ZERO)
    if left <= need_c + need_s:
        to_c, to_s = _split(left, need_c, need_s)
    else:                                      # more than is needed: it still goes first, before central and state credit
        more_c, more_s = _split(min(left, due.cgst + due.sgst) - need_c - need_s, due.cgst - need_c, due.sgst - need_s)
        to_c, to_s = need_c + more_c, need_s + more_s
    own_c, own_s = min(available.cgst, due.cgst - to_c), min(available.sgst, due.sgst - to_s)
    from_c = min(available.cgst - own_c, still)
    from_s = min(available.sgst - own_s, still - from_c)
    return Use(igst_igst=igst_igst, igst_cgst=to_c, igst_sgst=to_s, cgst_cgst=own_c, cgst_igst=from_c, sgst_sgst=own_s, sgst_igst=from_s)


def problems(use: Use, available: Tax, due: Tax) -> list[str]:
    """Why this use is not allowed; empty = it is."""
    out = [f"The {NAMES[ends[0]]} credit for {NAMES[ends[1]]} is below zero." for way, ends in WAYS.items() if getattr(use, way) < 0]
    used, paid = use.used, use.paid
    for k, name in NAMES.items():
        if getattr(used, k) > getattr(available, k):
            out.append(f"More {name} credit is used ({getattr(used, k):,.2f}) than there is ({getattr(available, k):,.2f}).")
        if getattr(paid, k) > getattr(due, k):
            out.append(f"More {name} is paid ({getattr(paid, k):,.2f}) than is due ({getattr(due, k):,.2f}).")
    igst_left = available.igst - used.igst
    if igst_left > 0 and (use.igst_cgst or use.igst_sgst) and use.igst_igst < due.igst:
        out.append("Integrated tax credit pays integrated tax first.")
    elif (use.igst_cgst or use.igst_sgst) and use.igst_igst < min(due.igst, available.igst):
        out.append("Integrated tax credit pays integrated tax first.")
    if igst_left > 0 and (used.cgst or used.sgst):
        out.append("Integrated tax credit is used up before central or state credit.")
    if use.cgst_igst and use.cgst_cgst + use.igst_cgst < due.cgst:
        out.append("Central credit pays central tax before integrated tax.")
    if use.sgst_igst and use.sgst_sgst + use.igst_sgst < due.sgst:
        out.append("State credit pays state tax before integrated tax.")
    return out


def cash(use: Use, due: Tax) -> Tax:
    return due.minus(use.paid)


def available(opening: Tax, net: Tax) -> tuple[Tax, Tax]:
    """(credit that can be used, tax to add): a net credit below the opening balance is owed to the government."""
    whole = opening.plus(net)
    return whole.above_zero(), NONE.minus(whole).above_zero()

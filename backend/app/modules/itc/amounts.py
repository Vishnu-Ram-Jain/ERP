"""An amount of GST in its three parts. Every limit of the credit register is checked for each part separately."""
from collections.abc import Callable
from decimal import Decimal
from typing import NamedTuple

from pydantic import BaseModel

from app.common.money import money

_ZERO = Decimal("0")


class Tax(NamedTuple):
    cgst: Decimal = _ZERO
    sgst: Decimal = _ZERO
    igst: Decimal = _ZERO

    @classmethod
    def of(cls, row) -> "Tax":
        return cls(Decimal(row.cgst), Decimal(row.sgst), Decimal(row.igst))

    @property
    def total(self) -> Decimal:
        return self.cgst + self.sgst + self.igst

    def _with(self, other: "Tax", f: Callable) -> "Tax":
        return Tax(*(f(a, b) for a, b in zip(self, other)))

    def plus(self, other: "Tax") -> "Tax":
        return self._with(other, lambda a, b: a + b)

    def minus(self, other: "Tax") -> "Tax":
        return self._with(other, lambda a, b: a - b)

    def lower(self, other: "Tax") -> "Tax":
        return self._with(other, min)

    def higher(self, other: "Tax") -> "Tax":
        return self._with(other, max)

    def above_zero(self) -> "Tax":
        return self.higher(NONE)

    def share(self, part: Decimal, whole: Decimal) -> "Tax":
        """``part`` ÷ ``whole`` of each part, to the paisa."""
        return Tax(*(money(a * part / whole) for a in self)) if whole else NONE

    def within(self, other: "Tax") -> bool:
        return all(a <= b for a, b in zip(self, other))

    def heads(self) -> dict[str, Decimal]:
        return self._asdict()

    def text(self) -> dict[str, str]:
        return {k: f"{v:.2f}" for k, v in self._asdict().items()}

    def out(self) -> "TaxOut":
        return TaxOut(**{k: money(v) for k, v in self._asdict().items()}, total=money(self.total))


NONE = Tax()


class TaxOut(BaseModel):
    cgst: Decimal = _ZERO
    sgst: Decimal = _ZERO
    igst: Decimal = _ZERO
    total: Decimal = _ZERO

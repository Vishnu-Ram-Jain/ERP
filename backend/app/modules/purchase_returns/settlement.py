"""Purchase Return settlement rules (owner-approved 2026-12-16). Pure functions; the browser
mirrors them in ``frontend/src/features/purchaseReturns/returnRules.ts``.

Per dealer, one method:

* **Gross Weight** — metal = the items' current Gross Wt, treated as pure metal for the dealer
  ledger (no purity applied; explicit owner rule); no money.
* **Pure Weight** — metal = the items' current Pure Wt; no money (MC is NOT recovered).
* **Value** — money = the agreed amount, default = the items' original Purchase Value (no GST,
  never today's Silver Rate); no metal.
* **Metal + Value** — metal = Gross or Pure Wt (the chosen basis) and money = the agreed
  amount, default = the recoverable Purchase MC of weighed items + the Purchase Value of
  weightless (piece-priced) items, which already includes everything they cost (no double
  counting).

Gross and Pure Weight cannot be used when a dealer's items include a weightless item (D2):
no weight is invented. The method never changes any inventory weight, purity or cost.

The agreed amount is ONE figure per dealer (D6), shared over the items by their default
amounts: share = round2(amount x default / total default), the paisa left over to the item
with the largest default (the first of equal ones), so the shares add up exactly to the
agreed amount. When every default is 0, the amount is shared equally (same remainder rule).
"""
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from app.common.money import money
from app.modules.purchase_returns.models import GROSS, METAL_VALUE, PURE, VALUE

_WT_Q = Decimal("0.001")
_ZERO = Decimal("0")

METHOD_LABELS = {GROSS: "Gross Weight", PURE: "Pure Weight", VALUE: "Value", METAL_VALUE: "Metal + Value"}
BASIS_LABELS = {GROSS: "Gross Weight", PURE: "Pure Weight"}


def w3(v) -> Decimal:
    return Decimal(v or 0).quantize(_WT_Q, rounding=ROUND_HALF_UP)


@dataclass
class ItemFigures:
    """What one item brings to its dealer's settlement."""
    weighted: bool
    gross_wt: Decimal
    pure_wt: Decimal
    mc_amount: Decimal
    purchase_value: Decimal | None


def method_label(method: str, basis: str | None) -> str:
    if method == METAL_VALUE and basis:
        return f"{BASIS_LABELS[basis]} + Value"
    return METHOD_LABELS.get(method, method)


def item_metal(item: ItemFigures, method: str, basis: str | None) -> Decimal:
    """Metal (ledger grams) one item settles."""
    if not item.weighted:
        return _ZERO.quantize(_WT_Q)
    use = method if method in (GROSS, PURE) else basis if method == METAL_VALUE else None
    if use == GROSS:
        return w3(item.gross_wt)
    if use == PURE:
        return w3(item.pure_wt)
    return _ZERO.quantize(_WT_Q)


def item_default_amount(item: ItemFigures, method: str) -> Decimal:
    """Default financial amount of one item."""
    pv = money(item.purchase_value or 0)
    if method == VALUE:
        return pv
    if method == METAL_VALUE:
        return money(item.mc_amount) if item.weighted else pv
    return money(0)


def method_problem(items: list[ItemFigures], method: str, basis: str | None) -> str | None:
    """Why ``method`` cannot settle these items, or None."""
    if method not in METHOD_LABELS:
        return "Choose a settlement method: Gross Weight, Pure Weight, Value or Metal + Value."
    if method == METAL_VALUE and basis not in BASIS_LABELS:
        return "Metal + Value: choose Gross Weight or Pure Weight as the metal basis."
    if method in (GROSS, PURE) and any(not i.weighted for i in items):
        return (f"{METHOD_LABELS[method]} cannot be used: some items are priced per piece and have no recorded "
                "weight. Use Value or Metal + Value.")
    return None


def share(total: Decimal, weights: list[Decimal]) -> list[Decimal]:
    """Share ``total`` exactly over ``weights`` (see the module notes)."""
    total = money(total)
    if not weights:
        return []
    base = sum((Decimal(w) for w in weights), _ZERO)
    if base <= 0:
        weights = [Decimal(1)] * len(weights)
        base = Decimal(len(weights))
    shares = [money(total * Decimal(w) / base) for w in weights]
    rest = total - sum(shares, _ZERO)
    if rest:
        largest = min(range(len(weights)), key=lambda i: (-Decimal(weights[i]), i))
        shares[largest] += rest
    return shares

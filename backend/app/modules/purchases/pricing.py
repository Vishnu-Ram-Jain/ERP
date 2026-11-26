"""Purchase pricing selectors: the line-level Transaction Type and the header-level
Txn Adjust Type. Kept apart on purpose — they are different controls.

Transaction Type (per Received Metal Details line)
--------------------------------------------------
* ``piece`` — the line is priced per piece: Tot P.Rate = Piece Rate x Pcs. None of
  the weight-based inputs (weights, purity, wastage, touch, making charge, misc cost,
  rate per gram) may be given, and PR Units is always per piece (stored ``flat``).
* ``gm`` — the line is priced by weight with the existing formulas. Piece Rate may
  not be given.
* ``None`` — a LEGACY line saved before Transaction Type existed that combined both
  methods. It keeps the original combined calculation unchanged until a user
  converts it by choosing Piece or gm. New lines can never be legacy.

The rules are enforced here, at the service layer, for every save (draft, post and
amendment) — not only by the form disabling fields.

Txn Adjust Type (purchase header)
---------------------------------
The options offered for each Txn Type (Value / Metal). "Bill Value" and "Bill Value
With Tax" are offered for both Txn Types and every Business Model. The value is
recorded on the purchase; no figure is calculated from it today (see the bill value
and total-with-tax maths in ``service._compute_header``).
"""
from decimal import Decimal

PIECE = "piece"
GM = "gm"
TRANSACTION_TYPES = (PIECE, GM)

# The per-piece PR Units value (displayed as "Piece"; historical rows store "flat").
PR_PER_PIECE = "flat"

TXN_TYPES = ("Value", "Metal")
BILL_VALUE = "Bill Value"
BILL_VALUE_WITH_TAX = "Bill Value With Tax"
ADJUST_TYPES_BY_TXN_TYPE: dict[str, tuple[str, ...]] = {
    "Value": (BILL_VALUE, BILL_VALUE_WITH_TAX, "Direct Receipt In Value"),
    "Metal": (
        "Pure Wt", "Pure Wt With Mc(Value)", "Pure Wt With Mc&Tax",
        "Pure Wt With Charges As Wt", "Pure Wt Mc Add.ch & Tax",
        BILL_VALUE, BILL_VALUE_WITH_TAX,
    ),
}

# Inputs that belong to weight-based pricing, with their labels for messages.
WEIGHT_INPUTS: dict[str, str] = {
    "gross_wt": "Gross Wt", "net_wt": "Net Wt", "purity": "Purity %",
    "misc_cost": "Misc Cost", "wastage": "Wastage", "touch_pct": "Touch %",
    "mc_value": "MC Value", "rate_per_gram": "Rate/Grm",
}
PIECE_INPUTS: dict[str, str] = {"piece_rate": "Piece Rate"}

_LABEL = {PIECE: "Piece", GM: "gm"}


def _nonzero(v) -> bool:
    return Decimal(v or 0) != 0


def line_pricing_problems(item) -> list[str]:
    """Conflicting pricing inputs on one line (empty for legacy lines)."""
    tt = item.transaction_type
    if tt is None:
        return []
    if tt not in TRANSACTION_TYPES:
        return [f"Line {item.line_no}: Transaction Type '{tt}' is not supported"]
    out: list[str] = []
    if tt == PIECE:
        given = [label for f, label in WEIGHT_INPUTS.items() if _nonzero(getattr(item, f))]
        if given:
            out.append(
                f"Line {item.line_no}: {', '.join(given)} cannot be used on a Piece row "
                "(it is priced per piece)"
            )
        if item.piece_rate_units != PR_PER_PIECE:
            out.append(f"Line {item.line_no}: PR Units must be Piece on a Piece row")
    else:
        given = [label for f, label in PIECE_INPUTS.items() if _nonzero(getattr(item, f))]
        if given:
            out.append(
                f"Line {item.line_no}: {', '.join(given)} cannot be used on a gm row "
                "(it is priced by weight)"
            )
    return out


def adjust_type_problems(purchase) -> list[str]:
    """Txn Type must be known and Txn Adjust Type (when chosen) must be offered for it."""
    if purchase.txn_type not in TXN_TYPES:
        return [f"Txn Type '{purchase.txn_type}' is not supported"]
    adj = purchase.txn_adjust_type or ""
    if adj and adj not in ADJUST_TYPES_BY_TXN_TYPE[purchase.txn_type]:
        return [f"Txn Adjust Type '{adj}' is not available for Txn Type {purchase.txn_type}"]
    return []


def label(tt: str | None) -> str:
    return _LABEL.get(tt, "Legacy") if tt else "Legacy"

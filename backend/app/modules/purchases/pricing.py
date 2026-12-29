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
With Tax" are offered for both Txn Types and every Business Model. On a purchase saved
under the settlement rules (``CALC_SETTLEMENT``) it decides what is settled in metal and
what in money — see "Settlement" below. Historical purchases (saved before those rules)
keep their original calculation, in which it decided no figure.

Settlement (owner decisions, 2026-12-04)
-----------------------------------------
Per line, from the line figures (``service._compute_item``; owner decisions 2026-12-05):

* Metal Value  MV = stored Pure Wt (3 dp, ROUND_HALF_UP) x that line's Rate/Grm, to the
                    paisa (gm and legacy lines; 0 on a Piece line);
* Piece Value  PV = Tot P.Rate = Piece Rate x Pcs: the full value of piece-priced goods.
                    It is NOT a charge;
* Other Charges C = MC Amt + Misc Cost + Stone Cost (the charge components; Stone Cost is
                    historical only and must be 0 on a purchase under these rules);
* Sub Total       = MV + PV + C.

Per Txn Adjust Type (``SETTLEMENT``):

* Pure Wt                    — metal: Pure Wt; money: none. Posting is refused while any
                               non-metal value (MC, Piece Value, Misc, Stone) exists, so
                               nothing is silently dropped.
* Pure Wt With Mc(Value)     — metal: Pure Wt; money: Piece Value + Other Charges.
* Pure Wt With Charges As Wt — metal: Pure Wt + sum(C / that line's Rate/Grm) per gm
                               line (3 dp, ROUND_HALF_UP); money: none. Piece lines are
                               refused (they have no Rate/Grm).
* Bill Value                 — metal: none; money: MV + PV + C. No purchase tax.
* Bill Value With Tax        — metal: none; money: MV + PV + C; purchase-level tax
                               mandatory.

Tax is purchase-level only (Tax Details), calculated once on the chosen basis: the whole
purchase (MV + PV + C), or Other Charges only (C: metal value and Piece Value excluded).
Only Tax master rows whose purpose is "Purchase" may be used; CGST and SGST rates must
be equal. TDS is deducted only from the monetary settlement and never from metal.
"""
from decimal import ROUND_HALF_UP, Decimal

from app.common.money import money

PIECE = "piece"
GM = "gm"
TRANSACTION_TYPES = (PIECE, GM)

# The per-piece PR Units value (displayed as "Piece"; historical rows store "flat").
PR_PER_PIECE = "flat"

TXN_TYPES = ("Value", "Metal")
BILL_VALUE = "Bill Value"
BILL_VALUE_WITH_TAX = "Bill Value With Tax"
PURE_WT = "Pure Wt"
PURE_WT_MC = "Pure Wt With Mc(Value)"
PURE_WT_CHARGES_AS_WT = "Pure Wt With Charges As Wt"
# The Txn Adjust Types that can be chosen.
ADJUST_TYPES_BY_TXN_TYPE: dict[str, tuple[str, ...]] = {
    "Value": (BILL_VALUE, BILL_VALUE_WITH_TAX),
    "Metal": (PURE_WT, PURE_WT_MC, PURE_WT_CHARGES_AS_WT, BILL_VALUE, BILL_VALUE_WITH_TAX),
}
# Withdrawn by the owner: no longer offered for any new choice, but a purchase that
# already holds one keeps it (readable, editable and amendable as long as the value
# itself is not changed to it again). It has no settlement mapping, so a purchase under
# the settlement rules cannot be POSTED with one; historical purchases keep theirs.
LEGACY_ADJUST_TYPES: dict[str, tuple[str, ...]] = {
    "Value": ("Direct Receipt In Value",),
    "Metal": ("Pure Wt With Mc&Tax", "Pure Wt Mc Add.ch & Tax"),
}

# Business Model: a Cash and Carry purchase has no credit period.
CASH_AND_CARRY = "Cash and Carry"
# A Credit purchase has no Payment Mode: it is always stored blank (owner decision 2026-12-09,
# ERP-DEV-007/008). Payment happens later, through the dealer ledger.
CREDIT = "Credit"

# Split payments of a Cash and Carry purchase (owner decision 2026-12-08). "Credit" is not a
# way of paying and is not offered; Credit purchases keep their single Payment Mode.
PAYMENT_MODES = ("Cash", "Bank Transfer", "UPI", "Cheque")
# purchases.payment_mode of a Cash and Carry purchase with two or more payment rows.
SPLIT_PAYMENT = "Split"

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


def adjust_type_problems(purchase, *, kept: str | None = None) -> list[str]:
    """Txn Type must be known and Txn Adjust Type (when chosen) must be offered for it.

    A withdrawn (legacy) Txn Adjust Type is accepted only when it is ``kept`` — the
    value the purchase already held before this save — so historical purchases stay
    usable while nobody can choose a withdrawn type again."""
    if purchase.txn_type not in TXN_TYPES:
        return [f"Txn Type '{purchase.txn_type}' is not supported"]
    adj = purchase.txn_adjust_type or ""
    if not adj or adj in ADJUST_TYPES_BY_TXN_TYPE[purchase.txn_type]:
        return []
    if adj in LEGACY_ADJUST_TYPES.get(purchase.txn_type, ()):
        if adj == kept:
            return []
        return [f"Txn Adjust Type '{adj}' is no longer available; choose another type"]
    return [f"Txn Adjust Type '{adj}' is not available for Txn Type {purchase.txn_type}"]


def label(tt: str | None) -> str:
    return _LABEL.get(tt, "Legacy") if tt else "Legacy"


# ---------------------------------------------------------------- settlement rules
# calc_version of a purchase saved under the settlement rules. NULL = historical: saved
# before them, it keeps its original calculation (Bill Value / Charges, line tax) and
# never enters the dealer ledger.
CALC_SETTLEMENT = 2

# What each Txn Adjust Type settles: (metal, money).
#   metal: "pure" = Pure Wt; "pure+charges" = Pure Wt + converted charge weight; "" = none
#   money: "non_metal" = Piece Value + Other Charges; "full" = Metal Value + Piece Value +
#          Other Charges; "" = none
SETTLEMENT: dict[str, tuple[str, str]] = {
    PURE_WT: ("pure", ""),
    PURE_WT_MC: ("pure", "non_metal"),
    PURE_WT_CHARGES_AS_WT: ("pure+charges", ""),
    BILL_VALUE: ("", "full"),
    BILL_VALUE_WITH_TAX: ("", "full"),
}

# Purchase-level tax (Tax Details): the basis and the tax type.
TAX_BASIS_WHOLE = "Whole Purchase"          # metal value + Piece Value + other charges
TAX_BASIS_CHARGES = "Other Charges Only"    # other charges; metal value and Piece Value excluded
TAX_BASES = (TAX_BASIS_WHOLE, TAX_BASIS_CHARGES)
TAX_TYPE_IGST = "IGST"                      # one IGST row of the Tax master
TAX_TYPE_CGST_SGST = "CGST + SGST"          # one CGST row and one SGST row
TAX_TYPES = (TAX_TYPE_IGST, TAX_TYPE_CGST_SGST)
# The Tax master component (taxes.tax_type) each selected row must be.
TAX_COMPONENTS: dict[str, tuple[str, str | None]] = {
    TAX_TYPE_IGST: ("IGST", None),
    TAX_TYPE_CGST_SGST: ("CGST", "SGST"),
}
# Only Tax master rows of this purpose may be used as purchase tax.
TAX_PURPOSE = "Purchase"

_WT_Q = Decimal("0.001")


def line_charges(item) -> Decimal:
    """Other Charges of one line: MC Amt + Misc Cost + Stone Cost. Piece Value (Tot P.Rate)
    is not a charge (see ``line_piece_value``)."""
    return money(item.mc_amt) + money(item.misc_cost) + money(item.stone_cost)


def line_piece_value(item) -> Decimal:
    """Piece Value of one line: Tot P.Rate (Piece Rate x Pcs), the full value of
    piece-priced goods."""
    return money(item.tot_piece_rate)


def two_sales(purchase) -> bool:
    """A Cash and Carry purchase under "silver settlement counts as two sales", as saved when it was posted."""
    return bool(purchase.calc_version == CALC_SETTLEMENT and purchase.business_model == CASH_AND_CARRY
                and purchase.metal_two_supply)


def invoice_total(purchase) -> Decimal:
    """The dealer's invoice in money, GST included: Gross Value + Tax + TCS - Round Off - TDS (owner 2026-12-26). It is
    what a Cash and Carry purchase is worth while silver settlement counts as two sales, whatever its Txn Adjust Type."""
    return (money(purchase.gross_value) + money(purchase.tax_amount) + money(purchase.tcs_collected)
            - money(purchase.round_off) - money(purchase.tds_amount))


def round_weight(value) -> Decimal:
    """The approved weight rule for purchases under the settlement rules: 3 dp,
    ROUND_HALF_UP (2.4845 -> 2.485). Historical purchases keep their original rounding."""
    return Decimal(value or 0).quantize(_WT_Q, rounding=ROUND_HALF_UP)


def charge_weight(charges: Decimal, rate_per_gram) -> Decimal:
    """Charges converted to weight at the line's own Rate/Grm: 3 dp, ROUND_HALF_UP.
    0 when there is nothing to convert or no rate (posting refuses the latter)."""
    rate = Decimal(rate_per_gram or 0)
    if charges <= 0 or rate <= 0:
        return round_weight(0)
    return round_weight(charges / rate)


def settles(adjust_type: str | None) -> tuple[str, str] | None:
    """(metal, money) settled by the Txn Adjust Type; None when it has no settlement
    (blank, withdrawn or unknown): such a purchase cannot be posted."""
    return SETTLEMENT.get(adjust_type or "")


def tax_is_complete(p) -> bool:
    """Purchase-level tax is fully chosen: basis, type and its Tax master row(s)."""
    if p.tax_basis not in TAX_BASES or p.tax_type not in TAX_TYPES or not p.tax_detail_id:
        return False
    return p.tax_type != TAX_TYPE_CGST_SGST or bool(p.tax_detail_sgst_id)


def tax_selected(p) -> bool:
    """Any part of the purchase-level tax has been chosen."""
    return bool(p.tax_basis or p.tax_type or p.tax_detail_id or p.tax_detail_sgst_id)


def tax_row_ids(p) -> list[int]:
    """The Tax master rows of the purchase-level tax: IGST, or CGST then SGST."""
    ids = [p.tax_detail_id]
    if p.tax_type == TAX_TYPE_CGST_SGST:
        ids.append(p.tax_detail_sgst_id)
    return [i for i in ids if i]


def has_monetary_settlement(p) -> bool:
    """Money changes hands (so Round Off and TDS apply): Total Cost, tax or TCS is non-zero."""
    return (money(p.total_cost_value) + money(p.tax_amount) + money(p.tcs_collected)) != 0

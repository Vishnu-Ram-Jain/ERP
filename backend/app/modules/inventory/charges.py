"""Purchase and sale charges of an inventory piece (owner 2026-12-12, decisions D and E).

Purchase side (decision D): a piece tagged from a purchase line takes its making charge and
wastage from that line; they are never typed at tagging or in an edit. With G = the piece's
Gross Wt (its Net Wt: tagging has no Less Wt) and L = the line's Gross Wt:

* line MC per gram (``mc_units = gm``):  P.MC = the line's MC, P.MC Type /gm,
                                         Total P.MC = round2(P.MC x G)
* line MC for the whole line (flat):     P.MC = round2(line MC amount x G / L), P.MC Type /pcs,
                                         Total P.MC = P.MC   (shared by weight)
* line wastage %, /gm or /pcs:           P.Wst = the line's wastage, same type
* line wastage for the whole line (flat): P.Wst = round3(line Tot Wst x G / L), type /pcs

P.Wst (g) = G x % / 100 (%) | G x value (/gm) | value (/pcs), 3 dp.

Sale side (decision E): Sale MC with its own Sale MC Type (/gm, /pcs, or % of the metal value
at sale) and Sale Wastage with its own type (%, /gm, /pcs), entered per piece; they price the
piece at sale when its Sale Rate is 0 (``sales/pricing.py``).

The browser mirrors these rules in ``frontend/src/features/inventory/pieceCharges.ts``.
"""
from decimal import ROUND_HALF_UP, Decimal

from app.common.money import money

SALE_MC_TYPES = ("/gm", "/pcs", "%")
SALE_WASTAGE_TYPES = ("%", "/gm", "/pcs")
PURCHASE_MC_TYPES = ("/gm", "/pcs")

_WT_Q = Decimal("0.001")
_ZERO = Decimal("0")
_HUNDRED = Decimal("100")


def w3(v) -> Decimal:
    return Decimal(v or 0).quantize(_WT_Q, rounding=ROUND_HALF_UP)


def purchase_charges(line, gross) -> dict:
    """The purchase-side charges of a weight piece of ``line`` weighing ``gross`` grams."""
    g = w3(gross)
    basis = w3(line.gross_wt)
    if (line.mc_units or "flat") == "gm":
        mc = money(line.mc_value)
        mc_type = "/gm"
        net_mc = money(mc * g)
    else:
        mc = money(Decimal(line.mc_amt or 0) * g / basis) if basis > 0 else _ZERO
        mc_type = "/pcs"
        net_mc = mc
    wst_type = line.wst_type or "%"
    if wst_type in ("%", "/gm", "/pcs"):
        wastage = Decimal(line.wastage or 0)
    else:  # flat: the line's total wastage, shared by weight
        wastage = w3(Decimal(line.tot_wst or 0) * g / basis) if basis > 0 else _ZERO
        wst_type = "/pcs"
    return {"mc": mc, "mc_type": mc_type, "net_mc": net_mc, "wastage": wastage, "wastage_type": wst_type}


SILVER_ARTICLES = "Silver Articles"

# Non-Tag Entry purchase side (owner 2026-12-22, item 9): the MC Types and the Purchase Wastage
# type (the formula adds the wastage to the purity, so it is a percentage).
NON_TAG_MC_TYPES = ("/gm", "/pcs", "%")


def non_tag_cost(*, gross, purity, wastage, rate, mc, mc_type: str, pcs: int) -> dict:
    """Purchase Value of a Non-Tag Entry (owner 2026-12-22), the whole entry (all its pieces):

    * Chargeable Metal Weight = Net Wt x (Purity + Purchase Wastage) / 100, 3 dp ROUND_HALF_UP;
    * Metal Value = Chargeable Metal Weight x Purchase Silver Rate, to the paisa;
    * Purchase MC: /gm = MC x Net Wt; /pcs = MC x Pieces; % = Metal Value x MC / 100 (to the paisa);
    * Purchase Value = Metal Value + Purchase MC.

    Net Wt = Gross Wt (Less Wt is no longer entered). Example: 10 g, 92.5 + 3 %, Rs 95/g,
    MC Rs 20/g -> 9.550 g, Rs 907.25 + Rs 200.00 = Rs 1,107.25."""
    net = w3(gross)
    chargeable = w3(net * (Decimal(purity or 0) + Decimal(wastage or 0)) / _HUNDRED)
    metal = money(chargeable * Decimal(rate or 0))
    m = Decimal(mc or 0)
    if mc_type == "/gm":
        mc_amt = money(m * net)
    elif mc_type == "/pcs":
        mc_amt = money(m * Decimal(pcs or 0))
    elif mc_type == "%":
        mc_amt = money(metal * m / _HUNDRED)
    else:
        raise ValueError(f"unknown MC Type {mc_type!r}")
    return {"net_wt": net, "chargeable_wt": chargeable, "metal_value": metal, "mc_amount": mc_amt,
            "purchase_value": metal + mc_amt}


PIECE = "piece"


def non_tag_piece_errors(*, purchase_value, sale_value, pcs) -> dict[str, str]:
    """A Piece Rate Non-Tag Entry (owner 2026-12-24): the Purchase Value and the Sale Value are typed, each the total
    of the whole entry (all its Pcs); weight, purity, silver rate, wastage and MC are not used. Mirrored by
    ``nonTagCost.ts`` (``nonTagPieceProblems``)."""
    errors: dict[str, str] = {}
    if purchase_value is None or Decimal(purchase_value) <= 0:
        errors["purchase_value"] = "Purchase Value is required and must be greater than 0 (the total of the entry)."
    if sale_value is None or Decimal(sale_value) <= 0:
        errors["sale_price"] = "Sale Value is required and must be greater than 0 (the total of the entry)."
    if pcs is None or int(pcs) < 1:
        errors["pcs"] = "Pcs must be at least 1."
    return errors


def piece_rate_of(purchase_value, pcs) -> Decimal:
    """The Purchase Piece Price shown on a Piece Rate Non-Tag Entry: Purchase Value / Pcs, to the paisa (display only;
    the Purchase Value itself is stored exactly as entered, so no rounding reaches any total)."""
    return money(Decimal(purchase_value) / Decimal(max(int(pcs or 1), 1)))


def non_tag_sale_wastage(purity, wastage) -> Decimal | None:
    """Default Sale Wastage of a Non-Tag Entry, every product type (owner 2026-12-22): 100 - (Purity + Purchase
    Wastage), 3 dp. ``None`` when Purity + Wastage is above 100: there is no default then (no negative value and no
    silent 0, owner's final review), and the user enters the Sale Wastage. Mirrored by ``nonTagCost.ts``."""
    left = _HUNDRED - Decimal(purity or 0) - Decimal(wastage or 0)
    return None if left < 0 else w3(left)


def default_sale_wastage(product_type_name: str | None, purity, wastage, wastage_type: str) -> tuple[Decimal, str]:
    """ERP-DEV-066 (owner 2026-12-12): the Sale Wastage a piece gets at tagging when none is
    entered. Silver Articles: Sale Wst Type = the purchase Wst Type, and with a % purchase
    wastage above 0, Sale Wastage = max(0, 100 - purity - purchase wastage) (the purity
    points that make the piece up to fine silver). Otherwise 0 (and type % for other
    Product Types). Always editable; a piece already tagged is never changed."""
    if (product_type_name or "").strip().lower() != SILVER_ARTICLES.lower():
        return _ZERO, "%"
    w = Decimal(wastage or 0)
    if wastage_type == "%" and w > 0:
        return w3(max(_ZERO, _HUNDRED - Decimal(purity or 0) - w)), "%"
    return _ZERO, wastage_type if wastage_type in SALE_WASTAGE_TYPES else "%"


def wastage_grams(wastage, wastage_type: str, net) -> Decimal:
    w = Decimal(wastage or 0)
    n = w3(net)
    if wastage_type == "/gm":
        return w3(n * w)
    if wastage_type == "/pcs":
        return w3(w)
    return w3(n * w / _HUNDRED)


def sale_mc_error(sale_mc, sale_value) -> str | None:
    """Sale MC of a weight piece or direct entry (Phase 3 item 9; owner 2026-12-17, item 6).

    Never negative. Required and > 0 when the piece is priced at sale (Sale Value 0), since
    the Sale MC is part of that price; it may be 0 when a Sale Value > 0 is set, because that
    value is the piece's whole sale price and the Sale MC is not used. Piece-line pieces
    (Piece Rate) keep their own rule and are not checked here.
    """
    if sale_mc is None or Decimal(sale_mc) < 0:
        return "Sale MC cannot be negative." if sale_mc is not None else SALE_MC_REQUIRED
    if Decimal(sale_mc) == 0 and not (sale_value and Decimal(sale_value) > 0):
        return SALE_MC_REQUIRED
    return None


SALE_MC_REQUIRED = "Sale MC is required and must be greater than 0 (it may be 0 only when a Sale Value is set)."


def sale_mc_amount(sale_mc, sale_mc_type: str, net) -> Decimal:
    """The Sale MC amount known before the sale (internal ``net_sale_mc``). A % Sale MC is a
    share of the metal value at sale, unknown before it: 0."""
    mc = money(sale_mc or 0)
    if sale_mc_type == "/pcs":
        return mc
    if sale_mc_type == "/gm":
        return money(mc * w3(net))
    return _ZERO

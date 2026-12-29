"""Sale pricing (Sales Stage 3, owner approval 2026-12-11). Pure functions, no database.

Money: 2 dp, weights: 3 dp, ROUND_HALF_UP, rounded where each figure is produced. The
browser mirrors these rules in ``frontend/src/features/sales/saleRules.ts`` for display;
the server's figures are the ones saved.

Sale Value of a line
--------------------
* Fixed: the piece's Sale Rate (weight piece) or Sale Piece Price (Piece line) > 0 is the
  whole Sale Value; wastage and Sale MC are not added again.
* Calculated (weight piece, Sale Rate 0), purity points (ERP-DEV-068, owner 2026-12-12,
  replacing "% wastage adds weight"):
    pricing purity = purity + purchase wastage (if %) + Sale Wastage (if %)   (not capped)
    line rate      = round2(Silver Rate x pricing purity / 100)
    wastage grams  = Net Wt x value (/gm Sale Wastage) | value (/pcs) | 0 (% Sale Wastage)  (3 dp)
    metal value    = round2((Net Wt + wastage grams) x line rate)
  A /gm or /pcs purchase wastage adds nothing. The piece's purity is never changed.
    Sale MC       = round2(Sale MC x Net Wt) (/gm) | Sale MC (/pcs) | round2(metal value x % / 100) (%)
    Sale Value    = metal value + Sale MC
  H/M charge, stone cost and Purchase MC are never part of the Sale Value (decision 6).

Edited Sale MC / Sale Value (owner 2026-12-24, ``reprice``): for that sale only, never on the asset.
* Calculated: the metal value stays. A new Sale MC (in the line's MC type, >= 0) gives the MC value by
  the formula above and Sale Value = metal + MC. A new Sale Value (>= metal value) gives MC value =
  Sale Value - metal value exactly, and the Sale MC shown is worked back from it: MC value (/pcs),
  round2(MC value / Net Wt) (/gm), round2(MC value x 100 / metal value) (%).
* Fixed: only the Sale Value (> 0) changes; there is no metal / MC breakdown.

Discounts (one mode per bill)
-----------------------------
* line:    every line has % or amount (0 allowed); amount <= Sale Value.
* percent: bill discount = round2(Subtotal x % / 100).
* final:   a GST-inclusive Final Amount F; GST is worked back from F so the bill ends
           exactly at F: CGST = round2(F x c / (100 + c + s)), SGST likewise, IGST =
           round2(F x i / (100 + i)), Taxable = F - GST, bill discount = Subtotal - Taxable.

GST (normal bills): each component = round2(Taxable x rate / 100). Bill Total = Taxable + GST.
Net Payable = max(Bill Total - Exchange, 0); the excess of the exchange goes to the party's
balance as a credit. No round off.
"""
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from app.common.money import money

_ZERO = Decimal("0")
_HUNDRED = Decimal("100")
_WT_Q = Decimal("0.001")
_PCT_Q = Decimal("0.01")

FIXED = "fixed"
CALCULATED = "calculated"
PIECE = "piece"
PCT = "pct"
AMOUNT = "amount"


def w3(v) -> Decimal:
    return Decimal(v or 0).quantize(_WT_Q, rounding=ROUND_HALF_UP)


class PricingError(ValueError):
    """A line or the bill cannot be priced; the message is shown to the user."""


@dataclass
class PieceInput:
    """What pricing needs from an inventory piece."""
    tag: str
    transaction_type: str | None
    sale_price: Decimal | None
    purity: Decimal | None
    net_wt: Decimal
    wastage: Decimal              # Sale Wastage
    wastage_type: str
    sale_mc: Decimal
    mc_type: str
    purchase_wastage: Decimal = _ZERO
    purchase_wastage_type: str = "%"


@dataclass
class LinePrice:
    pricing: str
    line_rate: Decimal | None
    wastage_wt: Decimal
    metal_value: Decimal
    mc_value: Decimal
    sale_value: Decimal
    silver_rate: Decimal | None = None
    pricing_purity: Decimal | None = None


def pricing_purity(purity, wastage, wastage_type: str, purchase_wastage=_ZERO, purchase_wastage_type: str = "%") -> Decimal:
    """Purity points (ERP-DEV-068): purity + each % wastage (purchase, then Sale)."""
    pts = Decimal(purity)
    if purchase_wastage_type == "%":
        pts += Decimal(purchase_wastage or 0)
    if wastage_type not in ("/gm", "/pcs"):
        pts += Decimal(wastage or 0)
    return pts


def price_line(p: PieceInput, silver_rate: Decimal | None) -> LinePrice:
    price = Decimal(p.sale_price) if p.sale_price is not None else None
    if price is not None and price > 0:
        return LinePrice(FIXED, None, _ZERO, _ZERO, _ZERO, money(price))
    if p.transaction_type == PIECE:
        raise PricingError(f"{p.tag}: its Sale Piece Price is not set. Set it on the asset before selling it.")
    if p.purity is None or Decimal(p.purity) <= 0:
        raise PricingError(f"{p.tag}: it has no purity, so its price cannot be calculated. Set a Sale Value "
                           "or the purity on the asset.")
    net = w3(p.net_wt)
    if net <= 0:
        raise PricingError(f"{p.tag}: its Net Wt is 0, so its price cannot be calculated. Set a Sale Value.")
    if silver_rate is None or Decimal(silver_rate) <= 0:
        raise PricingError(f"{p.tag}: enter the Silver Rate; this piece is priced from it (its Sale Value is 0).")
    pts = pricing_purity(p.purity, p.wastage, p.wastage_type, p.purchase_wastage, p.purchase_wastage_type)
    rate = money(Decimal(silver_rate) * pts / _HUNDRED)
    wastage = Decimal(p.wastage or 0)
    if p.wastage_type == "/gm":
        wastage_wt = w3(net * wastage)
    elif p.wastage_type == "/pcs":
        wastage_wt = w3(wastage)
    else:
        wastage_wt = _ZERO            # a % Sale Wastage is purity points, never weight too
    metal = money((net + wastage_wt) * rate)
    mc_value = mc_amount(p.mc_type, p.sale_mc, metal, net)
    return LinePrice(CALCULATED, rate, wastage_wt, metal, mc_value, metal + mc_value,
                     silver_rate=money(silver_rate), pricing_purity=pts.quantize(_WT_Q, rounding=ROUND_HALF_UP))


def mc_amount(mc_type: str, sale_mc, metal: Decimal, net_wt) -> Decimal:
    """The making charge of a calculated line: round2(Sale MC x Net Wt) (/gm) | Sale MC (/pcs) | round2(metal x %)."""
    mc = Decimal(sale_mc or 0)
    if mc_type == "/pcs":
        return money(mc)
    if mc_type == "%":
        return money(metal * mc / _HUNDRED)
    return money(mc * w3(net_wt))


def reprice(lp: LinePrice, *, tag: str, mc_type: str, net_wt, sale_mc: Decimal | None = None,
            sale_value: Decimal | None = None) -> tuple[LinePrice, Decimal | None]:
    """A line's Sale MC or Sale Value edited for this sale (owner 2026-12-24; module doc). Returns the new price and
    the Sale MC to keep on the line (None: the piece's own, for a fixed line). At most one of the two is sent."""
    if sale_mc is not None and sale_value is not None:
        raise PricingError(f"{tag}: edit either the Sale MC or the Sale Value, not both.")
    if lp.pricing != CALCULATED:
        if sale_mc is not None:
            raise PricingError(f"{tag}: it has a fixed Sale Value, so it has no making charge to edit. Edit its "
                               "Sale Value.")
        v = money(sale_value)
        if v <= 0:
            raise PricingError(f"{tag}: the Sale Value must be greater than 0.")
        return LinePrice(lp.pricing, None, _ZERO, _ZERO, _ZERO, v), None
    metal = money(lp.metal_value)
    if sale_mc is not None:
        mc = money(sale_mc)
        if mc < 0:
            raise PricingError(f"{tag}: the Sale MC cannot be negative.")
        mc_value = mc_amount(mc_type, mc, metal, net_wt)
    else:
        v = money(sale_value)
        if v < metal:
            raise PricingError(f"{tag}: the Sale Value {v:,.2f} is below its metal value {metal:,.2f}; the making "
                               "charge cannot be negative.")
        mc_value = v - metal
        if mc_type == "/pcs":
            mc = mc_value
        elif mc_type == "%":
            mc = money(mc_value * _HUNDRED / metal) if metal > 0 else _ZERO
        else:
            mc = money(mc_value / w3(net_wt))
    return LinePrice(CALCULATED, lp.line_rate, lp.wastage_wt, metal, mc_value, metal + mc_value,
                     silver_rate=lp.silver_rate, pricing_purity=lp.pricing_purity), mc


def allocate(total: Decimal, values: list[Decimal]) -> list[Decimal]:
    """ERP-DEV-074: share a bill discount over the lines by Sale Value. Each share =
    round2(total x value / sum); the paisa left over goes to the largest line (the first of
    equal ones). Lines of value 0 get nothing; the shares add up exactly to ``total`` and no
    share is above its line's value."""
    total = money(total)
    base = sum((Decimal(v) for v in values), _ZERO)
    if total <= 0 or base <= 0:
        return [_ZERO for _ in values]
    shares = [money(total * Decimal(v) / base) if Decimal(v) > 0 else _ZERO for v in values]
    rest = total - sum(shares, _ZERO)
    for i in sorted(range(len(values)), key=lambda i: (-Decimal(values[i]), i)):
        if not rest:
            break
        # The whole remainder on the largest line that can take it (any line, near 100 %).
        take = min(max(rest, -shares[i]), Decimal(values[i]) - shares[i])
        shares[i] += take
        rest -= take
    return shares


def line_discount(sale_value: Decimal, kind: str, value: Decimal) -> Decimal:
    """The discount amount of one line (line mode)."""
    v = Decimal(value)
    if v < 0:
        raise PricingError("A discount cannot be negative.")
    if kind == PCT:
        if v > _HUNDRED:
            raise PricingError("A discount cannot be more than 100 %.")
        amount = money(sale_value * v / _HUNDRED)
    elif kind == AMOUNT:
        amount = money(v)
    else:
        raise PricingError("Choose % or ₹ for the discount.")
    if amount > sale_value:
        raise PricingError(f"The discount {amount:,.2f} is more than the Sale Value {sale_value:,.2f}.")
    return amount


def markup(line_value: Decimal, purchase_value: Decimal | None, gst_cost: Decimal = _ZERO) -> tuple[Decimal | None, Decimal | None]:
    """(markup, markup %) after the line discount, on the Purchase Value + GST in cost; None when the cost is unknown or 0
    (GST alone never makes a cost)."""
    if purchase_value is None or Decimal(purchase_value) <= 0:
        return None, None
    cost = Decimal(purchase_value) + Decimal(gst_cost or 0)
    m = money(line_value - cost)
    pct = (m * _HUNDRED / cost).quantize(_PCT_Q, rounding=ROUND_HALF_UP)
    return m, pct


@dataclass
class TaxRates:
    cgst: Decimal = _ZERO
    sgst: Decimal = _ZERO
    igst: Decimal = _ZERO


@dataclass
class Totals:
    subtotal: Decimal
    line_discount: Decimal
    bill_discount: Decimal
    taxable: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    bill_total: Decimal
    exchange_value: Decimal
    net_payable: Decimal
    exchange_excess: Decimal

    @property
    def tax_total(self) -> Decimal:
        return self.cgst + self.sgst + self.igst


def _gst(taxable: Decimal, r: TaxRates) -> tuple[Decimal, Decimal, Decimal]:
    return (money(taxable * r.cgst / _HUNDRED), money(taxable * r.sgst / _HUNDRED),
            money(taxable * r.igst / _HUNDRED))


def max_final_amount(subtotal: Decimal, r: TaxRates) -> Decimal:
    """The highest Final Amount allowed: the bill total with no discount (no surcharge)."""
    c, s, i = _gst(subtotal, r)
    return subtotal + c + s + i


def totals(sale_values: list[Decimal], line_discounts: list[Decimal], *, mode: str, rates: TaxRates,
           discount_pct: Decimal | None = None, final_amount: Decimal | None = None,
           exchange_value: Decimal = _ZERO) -> Totals:
    subtotal = money(sum(sale_values, _ZERO))
    line_disc = money(sum(line_discounts, _ZERO))
    bill_disc = _ZERO
    if mode == "percent":
        pct = Decimal(discount_pct if discount_pct is not None else 0)
        if pct <= 0 or pct > _HUNDRED:
            raise PricingError("Enter a bill discount % greater than 0 and at most 100.")
        bill_disc = money(subtotal * pct / _HUNDRED)
    if mode == "final":
        f = money(final_amount if final_amount is not None else 0)
        cap = max_final_amount(subtotal, rates)
        if f <= 0:
            raise PricingError("Enter a Final Amount greater than 0.")
        if f > cap:
            raise PricingError(f"The Final Amount {f:,.2f} is more than the bill total without discount "
                               f"({cap:,.2f}). A Final Amount can only give a discount.")
        denominator = _HUNDRED + rates.cgst + rates.sgst + rates.igst
        cgst = money(f * rates.cgst / denominator)
        sgst = money(f * rates.sgst / denominator)
        igst = money(f * rates.igst / denominator)
        taxable = f - cgst - sgst - igst
        bill_disc = subtotal - taxable
        if bill_disc < 0:
            raise PricingError(f"The Final Amount {f:,.2f} is more than the bill total without discount "
                               f"({cap:,.2f}). A Final Amount can only give a discount.")
    else:
        taxable = subtotal - line_disc - bill_disc
        if taxable < 0:
            raise PricingError("The discounts are more than the Subtotal.")
        cgst, sgst, igst = _gst(taxable, rates)
    bill_total = taxable + cgst + sgst + igst
    exchange = money(exchange_value)
    net = bill_total - exchange
    return Totals(subtotal=subtotal, line_discount=line_disc, bill_discount=money(bill_disc), taxable=money(taxable),
                  cgst=cgst, sgst=sgst, igst=igst, bill_total=money(bill_total), exchange_value=exchange,
                  net_payable=money(max(net, _ZERO)), exchange_excess=money(max(-net, _ZERO)))


def order_totals(prices: list[Decimal], *, rates: TaxRates, exchange_value: Decimal = _ZERO) -> tuple[list[Decimal], Totals]:
    """A Product Order bill (owner 2026-12-21): each piece has a final price INCLUDING GST. GST is
    worked back once, on their total F, as for a Final Amount: each tax = round2(F x rate / (100 +
    all rates)); taxable = F - taxes. The taxable value is shared over the pieces by price (the
    paisa left over on the largest): those shares are the line values. There is no upper limit and
    no discount. Returns (line values, totals); ``bill_total`` is exactly F."""
    f = money(sum(prices, _ZERO))
    if any(p <= 0 for p in prices) or f <= 0:
        raise PricingError("Enter the final price of each piece (greater than 0).")
    denominator = _HUNDRED + rates.cgst + rates.sgst + rates.igst
    cgst, sgst, igst = (money(f * r / denominator) for r in (rates.cgst, rates.sgst, rates.igst))
    taxable = money(f - cgst - sgst - igst)
    exchange = money(exchange_value)
    return allocate(taxable, prices), Totals(
        subtotal=taxable, line_discount=_ZERO, bill_discount=_ZERO, taxable=taxable, cgst=cgst, sgst=sgst, igst=igst,
        bill_total=f, exchange_value=exchange, net_payable=money(max(f - exchange, _ZERO)),
        exchange_excess=money(max(exchange - f, _ZERO)))


@dataclass
class ExchangeRow:
    gross_wt: Decimal
    less_wt: Decimal
    net_wt: Decimal
    purity: Decimal
    rate: Decimal
    pure_wt: Decimal
    value: Decimal


def default_exchange_rate(silver_rate: Decimal, purity: Decimal) -> Decimal:
    return money(Decimal(silver_rate) * Decimal(purity) / _HUNDRED)


def exchange_row(gross, less, purity, rate) -> ExchangeRow:
    g, l_ = w3(gross), w3(less)
    if g <= 0:
        raise PricingError("Gross Wt must be greater than 0.")
    if l_ < 0 or l_ >= g:
        raise PricingError("Less Wt cannot be negative and must be less than the Gross Wt.")
    p = Decimal(purity)
    if p <= 0 or p > _HUNDRED:
        raise PricingError("Purity must be greater than 0 and at most 100.")
    r = money(rate)
    if r <= 0:
        raise PricingError("Rate/g must be greater than 0.")
    net = g - l_
    return ExchangeRow(g, l_, net, p, r, w3(net * p / _HUNDRED), money(net * r))


@dataclass
class PaymentStatus:
    amount_due: Decimal
    payment_status: str = field(default="")


def payment_status(net_payable: Decimal, paid: Decimal, credit: Decimal) -> PaymentStatus:
    """``paid`` includes a Product Order's advance applied to the bill."""
    due = money(net_payable - paid - credit)
    if due <= 0:
        return PaymentStatus(_ZERO, "paid")
    if paid + credit <= 0:
        return PaymentStatus(due, "unpaid")
    return PaymentStatus(due, "partly_paid")


def delivery_status(flags: list[bool]) -> str:
    if flags and all(flags):
        return "delivered"
    if any(flags):
        return "partly_delivered"
    return "not_delivered"

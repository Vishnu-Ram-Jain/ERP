"""Edit a saved bill (owner decision 2026-12-12).

What can change: remove one or more items, add in-stock items (ERP-DEV-070, owner 2026-12-12,
superseding "items are never added"), re-set the bill discount, the employee, the Due Date and
the Remark. The party never changes (that is cancel and rebill). The Bill No is kept. One
transaction does all of it; any failure rolls everything back.

Added items are priced like a new line at today's Silver Rate (the one sent, else today's 99.9
rate; never an older day's), each keeping its own rate (``sale_items.silver_rate``); a
line-discount bill needs each added line's discount. The bill % / Final Amount discount is
shared again over every line by Sale Value (ERP-DEV-074). A line whose piece was taken back in
an own-product exchange (ERP-DEV-075) cannot be removed and its value cannot change.

Edited Sale MC / Sale Value (owner 2026-12-24, D4): a line on the bill may be re-priced by its Sale MC or Sale Value
(``reprice``), from its own saved metal value and MC type (``pricing.reprice``); an added piece likewise. Not on a
Product Order or Repair bill, nor a line taken back in an exchange. Its line discount (% or ₹, a coupon's share) is
applied again to the new Sale Value; a scheme waiver is worked out again from the revised making charge. The asset never
changes; the original and edited figures are kept in the edit event.

Recalculation, from the bill's own copies (nothing else is re-priced):

* the remaining lines keep their saved Sale Values; a line-discount bill keeps each line's
  discount; a bill % is applied again to the new Subtotal; a Final Amount is entered again
  for what remains (or the discount removed);
* the bill's saved GST rates and exchange are used; ``pricing.totals`` gives the new totals.

Money already on the bill:

* Customer Balance used comes back first (its entry is re-posted smaller), then money:
  money paid above the new Net Payable is refunded (rows by mode, adding up exactly, no
  mode above what was paid in it) or kept as credit (``edit_credit``, Cr);
* a new exchange excess is kept as credit or paid out (Cash / UPI / Bank Transfer); an
  excess the bill already had keeps its settlement: credit grows, a cash payout pays the
  extra in the same mode. An excess paid out in cash can never shrink.

Savings scheme (owner-approved 2026-12-23): when the goods or discount of a bill paid from a scheme change, its use is
returned exactly (stored parts, rounding, waiver) and reapplied to the edited bill in the same transaction: money
already paid stays first, the scheme pays only the rest, at most its original amount and the balance (B1; so a lower
bill returns the scheme before any money is refunded); grams at the original bill's rate (A1);
the waiver worked out again under the chit's own terms on the revised lines. What is no longer used goes back to the
disbursement, never as money or Customer Balance; money above the new bill is refunded or kept as credit as above. A
Product Order bill's scheme sits on the order: an edit may not bring its advance below the transfer.

Ledger: when the bill's ledger figures change, every open entry the bill posted (balance
due, credit used, exchange credit) is reversed (``edit_reversal``) and the new figures are
posted. Money kept as credit by an earlier edit stays.

Removed pieces go ``sold -> in_stock`` (the same asset row; audit "returned_to_stock"); a
delivered piece must be confirmed back in the shop. Refused when: the bill is cancelled; the
edit would remove every item; a piece is no longer sold on this bill; nothing changes; the
credit this bill created has been spent.
"""
import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.locking import lock_row
from app.common.money import money
from app.common.references import raise_field_errors
from app.core.exceptions import ConflictError, ValidationError
from app.modules.coupons import hooks as coupon_hooks
from app.modules.customers import ledger as cledger
from app.modules.customers.models import Customer
from app.modules.dealer_transactions import guards
from app.modules.dealers import ledger as dledger
from app.modules.dealers.models import Dealer
from app.modules.gst import sale_documents as tax_docs
from app.modules.gst import service as gst
from app.modules.hsn_codes import service as hsn_codes
from app.modules.inventory import service as inventory
from app.modules.inventory.models import Product
from app.modules.dealer_transactions.service import today_rate
from app.modules.purchases.models import Purchase
from app.modules.orders.reservations import refuse_reserved
from app.modules.sales import pricing, service
from app.modules.sales.cancel import _active_items, _amount, _open_entries, _paid_by_mode, _scheme_sources
from app.modules.schemes import redemption as scheme
from app.modules.schemes.models import DISB_ACTIVE, SRC_SALE
from app.modules.sales.models import (
    CANCELLED,
    CUSTOMER,
    D_FINAL,
    D_LINE,
    D_NONE,
    D_PERCENT,
    DISC_BILL,
    DISC_SCHEME,
    EV_EDIT,
    EXCESS_CASH,
    EXCESS_CREDIT,
    K_PAYOUT,
    K_REFUND,
    Sale,
    SaleEvent,
    SaleItem,
    SalePayment,
)
from app.modules.sales.schemas import (
    AddedLineOut,
    CancelPiece,
    EditAddLine,
    EditLineOut,
    EditRepriceLine,
    EditPreview,
    SaleEdit,
    SaleEditDraft,
)
from app.rbac.models import User

_ZERO = Decimal("0")
REFUND = "refund"
CREDIT = "credit"
# The entries a bill's own figures post; re-posted by an edit. Money kept as credit by a
# cancellation or an earlier edit is not one of them.
_BILL_OPS = (cledger.OP_SALE_DUE, cledger.OP_CREDIT_USED, cledger.OP_EXCHANGE_CREDIT)


@dataclass
class Addition:
    """An in-stock piece added by the edit, priced (ERP-DEV-070)."""
    product: Product
    lp: pricing.LinePrice
    hsn: str
    line: EditAddLine
    discount: Decimal             # its line discount (line-discount bills), else 0
    sale_mc: Decimal = _ZERO      # the Sale MC kept on its line (owner 2026-12-24: an edited one)
    price_edit: dict | None = None


@dataclass
class Reprice:
    """A line on the bill re-priced by its Sale MC or Sale Value (owner 2026-12-24)."""
    lp: pricing.LinePrice
    sale_mc: Decimal
    record: dict


@dataclass
class Plan:
    """The bill as the edit leaves it (computed; nothing written)."""
    keep: list[SaleItem]
    removed: list[SaleItem]
    added: list[Addition]
    # Each kept line, then each added one: (discount, line value) after the edit.
    shares: list[tuple[Decimal, Decimal]]
    mode: str
    discount_pct: Decimal | None
    final_amount: Decimal | None
    t: pricing.Totals
    paid: Decimal                 # money still applied to the bill
    advance: Decimal              # a Product Order's advance still applied
    credit: Decimal               # Customer Balance still used
    due: Decimal
    status: pricing.PaymentStatus
    money_excess: Decimal         # money to refund or keep as credit
    credit_returned: Decimal
    excess_settlement: str
    payout_mode: str
    extra_payout: Decimal
    errors: dict[str, str] = field(default_factory=dict)
    # Savings scheme reapplied (owner 2026-12-23): the amount it pays now, its split and the waived lines.
    scheme_amount: Decimal | None = None
    scheme_take: scheme.Take | None = None
    scheme_covers: list[scheme.Cover] = field(default_factory=list)
    scheme_waivers: list[Decimal] = field(default_factory=list)     # each kept, then added line
    repriced: dict[int, Reprice] = field(default_factory=dict)       # kept lines, by product id


def _rates(sale: Sale) -> pricing.TaxRates:
    return pricing.TaxRates(cgst=Decimal(sale.cgst_rate), sgst=Decimal(sale.sgst_rate), igst=Decimal(sale.igst_rate))


async def additions(session: AsyncSession, sale: Sale, draft: SaleEditDraft) -> tuple[list[Addition], Decimal | None]:
    """Price the pieces the edit adds (ERP-DEV-070) and the Silver Rate they use. Raises
    ``ValidationError`` (field errors) when one cannot be added."""
    if not draft.add_lines:
        return [], None
    if sale.order_id is not None:
        raise ValidationError("Cannot edit this bill: it delivers a Product Order, so no other piece can be added. Bill "
                              "other goods separately.",
                              details={"field_errors": {"add_lines": "Bill other goods on a separate bill."}})
    errors: dict[str, str] = {}
    ids = [a.product_id for a in draft.add_lines]
    if len(set(ids)) != len(ids):
        raise ValidationError("Cannot edit this bill: the same piece is added more than once.",
                              details={"field_errors": {"add_lines": "Each piece is added once."}})
    on_bill = {i.product_id for i in _active_items(sale) if not i.exchanged}
    pieces = {p.id: p for p in (await session.execute(
        select(Product).where(Product.id.in_(ids)).execution_options(populate_existing=True))).unique().scalars()}
    for n, a in enumerate(draft.add_lines):
        p = pieces.get(a.product_id)
        if a.product_id in on_bill:
            errors[f"add_lines.{n}"] = f"{p.tag_number if p else a.product_id} is already on this bill."
            continue
        reason = await service.not_sellable_reason(session, p, f"#{a.product_id}")
        if reason:
            errors[f"add_lines.{n}"] = reason
    raise_field_errors(errors, "Cannot edit this bill: ")
    needs_rate = any(not (pieces[i].sale_price and Decimal(pieces[i].sale_price) > 0) for i in ids)
    rate = draft.silver_rate
    if rate is not None and rate <= 0:
        errors["silver_rate"] = "The Silver Rate must be greater than 0."
    elif rate is None and needs_rate:
        today = business_today()
        rate = await today_rate(session, today)
        if rate is None:
            errors["silver_rate"] = (f"Enter the Silver Rate: no 99.9 rate is set for {today:%d-%m-%Y}, and an added "
                                     "piece is priced from it.")
    raise_field_errors(errors, "Cannot edit this bill: ")
    hsn = await hsn_codes.for_pieces(session, pieces.values())
    out: list[Addition] = []
    for n, a in enumerate(draft.add_lines):
        p = pieces[a.product_id]
        code = hsn[p.id]
        if not code:
            errors[f"add_lines.{n}"] = f"{p.tag_number}: its category has no HSN code."
            continue
        try:
            lp, kept_mc, rec = service.price_request_line(p, rate, a)
        except pricing.PricingError as e:
            errors[f"add_lines.{n}"] = str(e)
            continue
        disc = _ZERO
        if sale.discount_mode == D_LINE:
            if a.discount_type is None or a.discount_value is None:
                errors[f"add_lines.{n}.discount"] = f"{p.tag_number}: enter its line discount (0 allowed)."
            else:
                try:
                    disc = pricing.line_discount(lp.sale_value, a.discount_type, a.discount_value)
                except pricing.PricingError as e:
                    errors[f"add_lines.{n}.discount"] = f"{p.tag_number}: {e}"
                if disc > 0 and await coupon_hooks.on_bill(session, sale):      # ERP-DEV-094
                    errors[f"add_lines.{n}.discount"] = (f"{p.tag_number}: this bill has a coupon, so an added item "
                                                         "cannot have its own discount. Enter 0.")
        elif a.discount_type is not None or a.discount_value is not None:
            errors[f"add_lines.{n}.discount"] = "This bill has no line discounts; the bill discount applies."
        out.append(Addition(product=p, lp=lp, hsn=code, line=a, discount=disc, sale_mc=kept_mc, price_edit=rec))
    r = _rates(sale)
    await tax_docs.check_rates(session, business_today(), {f"add_lines.{n}": hsn[a.product_id] for n, a in
                                                           enumerate(draft.add_lines) if hsn[a.product_id]},
                               r.cgst + r.sgst + r.igst, errors)
    raise_field_errors(errors, "Cannot edit this bill: ")
    return out, (money(rate) if needs_rate and rate is not None else None)


def saved_price(i: SaleItem) -> pricing.LinePrice:
    """A saved line's price, from its own copies."""
    return pricing.LinePrice(i.pricing, i.line_rate, Decimal(i.wastage_wt), money(i.metal_value), money(i.mc_value),
                             money(i.sale_value), silver_rate=i.silver_rate, pricing_purity=i.pricing_purity)


def reprices(sale: Sale, draft: SaleEditDraft, keep: list[SaleItem]) -> dict[int, Reprice]:
    """The kept lines re-priced by the edit (owner 2026-12-24, D4). A line sent with its saved figures is no change.
    Raises ``ValidationError`` (field errors)."""
    if not draft.reprice:
        return {}
    errors: dict[str, str] = {}
    by_product = {i.product_id: i for i in keep}
    out: dict[int, Reprice] = {}
    seen: set[int] = set()
    for n, r in enumerate(draft.reprice):
        f = f"reprice.{n}"
        i = by_product.get(r.product_id)
        if r.product_id in seen:
            errors[f] = "Each item is re-priced once."
        elif sale.order_id is not None:
            errors[f] = "This bill delivers a Product Order: its pieces keep their final prices."
        elif sale.repair_charge is not None:
            errors[f] = "A Repair bill keeps its Amount Charged."
        elif i is None:
            errors[f] = f"Item #{r.product_id} is not on this bill after the edit."
        elif i.exchanged:
            errors[f] = f"{i.tag_number} was taken back in an exchange; its value cannot change."
        elif r.sale_mc is None and r.sale_value is None:
            errors[f] = f"{i.tag_number}: enter the new Sale MC or Sale Value."
        elif _as_saved(i, r):
            pass        # the saved figures sent back (the rounded Sale MC shown, or the Sale Value): no change
        else:
            before = saved_price(i)
            try:
                lp, mc = pricing.reprice(before, tag=i.tag_number, mc_type=i.mc_type, net_wt=i.net_wt,
                                         sale_mc=r.sale_mc, sale_value=r.sale_value)
            except pricing.PricingError as e:
                errors[f] = str(e)
            else:
                mc = Decimal(i.sale_mc) if mc is None else mc
                if lp.sale_value != before.sale_value or money(mc) != money(i.sale_mc):
                    out[i.product_id] = Reprice(lp, mc, service.price_edit(i.tag_number, before, i.sale_mc, lp, mc))
        seen.add(r.product_id)
    raise_field_errors(errors, "Cannot edit this bill: ")
    return out


def _as_saved(i: SaleItem, r) -> bool:
    """A kept line sent back with its own saved Sale MC or Sale Value. The Sale MC kept after a Sale Value edit is
    rounded (6.67 /gm of 40.00 on 6 g), so sending it back must not re-price the line (owner 2026-12-24)."""
    if i.pricing == pricing.CALCULATED and r.sale_value is None and r.sale_mc is not None:
        return money(r.sale_mc) == money(i.sale_mc)
    return r.sale_mc is None and r.sale_value is not None and money(r.sale_value) == money(i.sale_value)


def _kept_discount(i: SaleItem, value: Decimal) -> Decimal:
    """A kept line's own discount on its (new) Sale Value: a % again, a ₹ amount (or a coupon's share) as entered."""
    if i.discount_type == pricing.PCT and i.discount_input is not None:
        return pricing.line_discount(value, pricing.PCT, Decimal(i.discount_input))
    return pricing.line_discount(value, pricing.AMOUNT, Decimal(i.discount_amount))


def plan(sale: Sale, draft: SaleEditDraft, *, added: list[Addition] | None = None,
         excess_settlement: str | None = None, excess_payout_mode: str = "",
         sch: scheme.EditUse | None = None) -> Plan:
    """Price the edit. Raises ``ValidationError`` (field errors) when it cannot be priced."""
    errors: dict[str, str] = {}
    added = added or []
    items = _active_items(sale)
    by_product = {i.product_id: i for i in items}
    remove = list(dict.fromkeys(draft.remove_product_ids))
    for n, pid in enumerate(remove):
        if pid not in by_product:
            errors[f"remove_product_ids.{n}"] = f"Item #{pid} is not on this bill (or was already removed)."
    removed = [by_product[p] for p in remove if p in by_product]
    for n, i in enumerate(removed):
        if i.exchanged:
            errors[f"remove_product_ids.{n}"] = (f"{i.tag_number} was taken back in an exchange; it stays on this "
                                                 "bill.")
    keep = [i for i in items if i.product_id not in set(remove)]
    if items and not keep and not added:
        errors["remove_product_ids"] = ("A bill must keep at least one item. To take every item back, cancel "
                                        "the bill instead.")
    # Discount. A Product Order bill has none: each remaining piece keeps its entered final price.
    mode = draft.discount_mode
    if sale.order_id is not None and (mode != D_NONE or draft.discount_pct is not None
                                      or draft.final_amount is not None):
        errors["discount_mode"] = "This bill delivers a Product Order: its pieces keep their final prices, no discount."
    if sale.discount_mode == D_LINE and mode != D_LINE:
        errors["discount_mode"] = ("This bill has line discounts: each remaining line keeps its discount. They "
                                   "cannot be changed to a bill discount in an edit.")
    elif sale.discount_mode != D_LINE and mode == D_LINE:
        errors["discount_mode"] = "Line discounts cannot be added in an edit; use a bill % or a Final Amount."
    elif mode == D_NONE and (draft.discount_pct is not None or draft.final_amount is not None):
        errors["discount_mode"] = "Choose the bill discount type (% or Final Amount)."
    elif mode == D_PERCENT and draft.final_amount is not None:
        errors["discount_mode"] = "Use either a discount % or a Final Amount, not both."
    elif mode == D_FINAL and draft.discount_pct is not None:
        errors["discount_mode"] = "Use either a discount % or a Final Amount, not both."
    elif mode == D_LINE and (draft.discount_pct is not None or draft.final_amount is not None):
        errors["discount_mode"] = "Line discounts and a bill discount cannot be used together."
    raise_field_errors(errors, "Cannot edit this bill: ")
    rep = reprices(sale, draft, keep)

    values = ([rep[i.product_id].lp.sale_value if i.product_id in rep else Decimal(i.sale_value) for i in keep]
              + [a.lp.sale_value for a in added])
    line_disc = [_ZERO for _ in values]
    if mode == D_LINE:
        line_disc = [Decimal(i.discount_amount) for i in keep] + [a.discount for a in added]
        for n, i in enumerate(keep):
            if i.product_id in rep and i.discount_type != DISC_SCHEME:
                try:
                    line_disc[n] = _kept_discount(i, values[n])
                except pricing.PricingError as e:
                    errors[f"reprice.{i.tag_number}"] = f"{i.tag_number}: {e}"
        raise_field_errors(errors, "Cannot edit this bill: ")
    def bill_totals(discounts: list[Decimal]) -> pricing.Totals:
        return pricing.totals(values, discounts, mode=mode, rates=_rates(sale), discount_pct=draft.discount_pct,
                              final_amount=draft.final_amount, exchange_value=Decimal(sale.exchange_value))

    old_paid, old_credit = money(sale.amount_paid), money(sale.credit_used)
    settled = money(sale.dealer_settled or 0)
    sch_amount, sch_take, sch_covers, sch_waivers = None, None, [], []
    try:
        if sale.repair_charge is not None:
            # A Repair bill keeps its Amount Charged; an edit changes its payments and details only.
            t = pricing.totals([Decimal(sale.repair_charge)], [_ZERO], mode=D_NONE, rates=_rates(sale))
        elif sale.order_id is not None:
            values, t = pricing.order_totals([Decimal(i.order_price) for i in keep], rates=_rates(sale),
                                             exchange_value=Decimal(sale.exchange_value))
        elif sch is not None:
            line_disc, t, sch_covers, sch_amount = _scheme_replan(sch, keep, added, line_disc, bill_totals,
                                                                  old_credit, settled, old_paid, errors, rep)
            sch_waivers = [_ZERO for _ in values]
            for c in sch_covers:
                sch_waivers[c.index] = c.waiver
            if sch_amount > 0 and "scheme" not in errors:
                try:
                    sch_take = scheme.take(sch.restored, sch_amount, sch.rate)
                except ConflictError as e:
                    errors["scheme"] = e.message
        else:
            t = bill_totals(line_disc)
    except pricing.PricingError as e:
        raise ValidationError(f"Cannot edit this bill: {e}", details={"field_errors": {"discount_mode": str(e)}})
    raise_field_errors(errors, "Cannot edit this bill: ")
    # ERP-DEV-074: a bill % / Final Amount discount is shared again over every line.
    discs = pricing.allocate(t.bill_discount, values) if mode in (D_PERCENT, D_FINAL) else line_disc
    shares = [(money(d), money(v - d)) for v, d in zip(values, discs)]
    for i, (_, lv) in zip(keep, shares):
        if i.exchanged and lv != money(i.line_value):
            errors["discount_mode"] = (f"{i.tag_number} was taken back in an exchange valued from its line value "
                                       f"{money(i.line_value):,.2f}; this edit would change it to {lv:,.2f}. Keep "
                                       "the discount so that line keeps its value.")

    # Money: Customer Balance comes back first, then money paid on the bill, then a Product Order's
    # advance (also money paid). What Dealer Transactions settle on
    # a dealer bill (Stage 5) stays applied: an edit below it is refused (``_blockers``).
    credit = min(old_credit, t.net_payable)
    old_advance = money(sale.order_advance or 0)
    advance = min(old_advance, max(money(t.net_payable - credit - settled), _ZERO))
    # Savings scheme: reapplied above when the goods or discount change (money kept first, B1), else unchanged.
    scheme_paid = sch_amount if sch_amount is not None else money(sale.scheme_paid or 0)
    paid = min(old_paid, max(money(t.net_payable - credit - settled - advance - scheme_paid), _ZERO))
    status = pricing.payment_status(t.net_payable, money(paid + advance + settled + scheme_paid), credit)

    # Exchange excess.
    old_e, new_e = money(sale.exchange_excess), t.exchange_excess
    setl, payout_mode, extra = "", "", _ZERO
    if new_e > 0:
        if old_e > 0:
            setl, payout_mode = sale.excess_settlement, sale.excess_payout_mode
        else:
            setl = excess_settlement or ""
            payout_mode = excess_payout_mode if setl == EXCESS_CASH else ""
        if setl == EXCESS_CASH:
            extra = money(new_e - (old_e if sale.excess_settlement == EXCESS_CASH else _ZERO))
    if sale.excess_settlement == EXCESS_CASH and old_e > 0 and new_e < old_e:
        errors["discount_mode"] = (f"{old_e:,.2f} was paid out ({sale.excess_payout_mode}) for the exchange excess; "
                                   f"this edit would lower the excess to {new_e:,.2f}. An excess paid out cannot be "
                                   "reduced.")
    raise_field_errors(errors, "Cannot edit this bill: ")
    return Plan(keep=keep, removed=removed, added=added, shares=shares, mode=mode,
                discount_pct=draft.discount_pct if mode == D_PERCENT else None,
                final_amount=draft.final_amount if mode == D_FINAL else None, t=t, paid=paid,
                advance=advance, credit=credit, due=status.amount_due, status=status,
                money_excess=money(old_paid - paid + old_advance - advance),
                credit_returned=money(old_credit - credit), excess_settlement=setl, payout_mode=payout_mode,
                extra_payout=extra, scheme_amount=sch_amount, scheme_take=sch_take, scheme_covers=sch_covers,
                scheme_waivers=sch_waivers, repriced=rep)


def _scheme_replan(sch: scheme.EditUse, keep: list[SaleItem], added: list[Addition], line_disc: list[Decimal],
                   bill_totals, old_credit: Decimal, settled: Decimal, old_paid: Decimal, errors: dict[str, str],
                   rep: dict[int, Reprice] | None = None):
    """Reapply a bill's scheme use to the edited lines (owner-approved 2026-12-23), from the balance after its
    exact return (``sch.restored``):

    * the amount (B1, settlement priority confirmed by the owner 2026-12-23): money already paid stays on the bill
      first (up to what is left to pay); the scheme pays only what money does not cover, at most its original
      amount and the balance. So a lower bill returns the scheme first and refunds money only above the new bill;
      a higher bill never raises the scheme (the rest is due);
    * the waiver (NO_WA_MC / NO_WT_WA_MC): the lines covered before (from their stored figures: kept lines keep
      their saved prices, or a re-priced line's new making charge) and added calculated lines without their own
      discount, in bill order, under the chit's
      own terms (purity table, purchase-wastage choice); the grams it covers are those the amount pays for at the
      original bill's rate (A1), so the covered metal is always paid from the chit. More cover lowers the bill and
      so the scheme amount: the largest cover (in milligrams) that the resulting amount still pays for is taken.

    Returns (line discounts, totals, covers, amount)."""
    rate, b = sch.rate, sch.restored
    value = scheme.value_of(b, rate)
    cands = []
    if sch.waives:
        for n, i in enumerate(keep):
            c = sch.stored.get(i.tag_number)
            if c is not None:
                mc = rep[i.product_id].lp.mc_value if rep and i.product_id in rep else Decimal(c["mc"])
                cands.append((n, i.tag_number, Decimal(c["base"]), Decimal(c["sale_wastage"]),
                              Decimal(c["purchase_wastage"]), mc, sch.table.get(i.purity_id),
                              Decimal(i.net_wt), rate))
        for m, a in enumerate(added):
            if a.lp.pricing != pricing.CALCULATED or a.discount > 0 or a.lp.silver_rate is None:
                continue
            pin = service.piece_input(a.product)
            base = pricing.w3(Decimal(pin.net_wt) * Decimal(pin.purity) / Decimal("100"))
            if base <= 0:
                continue
            sw, pw, mc = scheme.line_values(pin, a.lp, a.lp.silver_rate, sch.chit.waive_purchase_wastage)
            cands.append((len(keep) + m, a.product.tag_number, base, sw, pw, mc, sch.table.get(a.product.purity_id),
                          Decimal(pin.net_wt), a.lp.silver_rate))
    def priced(budget: Decimal):
        covers, left = [], budget
        for idx, tag, base, sw, pw, mc, row, net, r in cands:
            if left <= 0:
                break
            c = scheme.cover_line(idx, tag, base=base, budget=left, sw=sw, pw=pw, mc=mc, row=row, net_wt=net, rate=r)
            covers.append(c)
            left = pricing.w3(left - c.covered)
        discounts = list(line_disc)
        for n, i in enumerate(keep):
            if i.tag_number in sch.stored:
                discounts[n] = _ZERO            # its waiver is worked out again
        for c in covers:
            discounts[c.index] = c.waiver
        t = bill_totals(discounts)
        payable = max(money(t.net_payable - min(old_credit, t.net_payable) - settled), _ZERO)
        kept_money = min(old_paid, payable)                      # money stays first
        amount = min(sch.amount, money(payable - kept_money), value)
        try:
            grams = scheme.grams_paid(b, amount, rate)
        except ConflictError:                   # too little to use a milligram: left to be paid in money
            amount, grams = _ZERO, _ZERO
        return discounts, t, covers, amount, grams

    try:
        hi = min(scheme.cover_budget(b, rate), scheme.grams_paid(b, sch.amount, rate)) if cands else _ZERO
        out = priced(hi)
        if out[4] < hi:
            # The cover the amount pays for falls as the cover grows: the largest milligram cover still paid for.
            lo_mg, hi_mg = 0, int(hi * 1000)
            while lo_mg < hi_mg:
                mid = (lo_mg + hi_mg + 1) // 2
                if priced(Decimal(mid) / 1000)[4] >= Decimal(mid) / 1000:
                    lo_mg = mid
                else:
                    hi_mg = mid - 1
            out = priced(Decimal(lo_mg) / 1000)
        discounts, t, covers, amount, _ = out
        return discounts, t, covers, amount
    except ConflictError as e:
        errors["scheme"] = e.message
        return line_disc, bill_totals(line_disc), [], _ZERO


def _collected(entries: list) -> Decimal:
    """Money collected later on the bill (Stage 4): its open ``collection`` entries (Cr). They
    stay open through an edit; the re-posted balance due includes them, so the bill's open
    effect is still -(amount due)."""
    return money(sum((_amount(e) for e in entries if e.operation == cledger.OP_COLLECTION), _ZERO))


def _new_entries(sale: Sale, p: Plan, collected: Decimal = _ZERO) -> list[tuple[str, Decimal, str]]:
    """The ledger figures the edited bill posts (signed; same rules as a new bill). The balance
    due is posted before later collections and Dealer Transaction settlements (whose own
    entries stay open), as at the sale: amount due + collected + dealer settled."""
    rows: list[tuple[str, Decimal, str]] = []
    settled = money(sale.dealer_settled or 0)
    due = money(p.due + collected + settled)
    if due > 0:
        rows.append((cledger.OP_SALE_DUE, -due, f"Balance due on bill {sale.bill_no} (edited"
                     + (", before later collections)" if collected > 0 else
                        ", before Dealer Transaction settlements)" if settled > 0 else ")")))
    if p.credit > 0:
        rows.append((cledger.OP_CREDIT_USED, -p.credit, f"Customer Balance used on bill {sale.bill_no} (edited)"))
    if p.t.exchange_excess > 0 and p.excess_settlement == EXCESS_CREDIT:
        rows.append((cledger.OP_EXCHANGE_CREDIT, p.t.exchange_excess,
                     f"Exchange worth more than bill {sale.bill_no} (edited)"))
    return rows


def _bill_entries(entries: list) -> list:
    return [e for e in entries if e.operation in _BILL_OPS]


def _same_figures(old: list, new: list[tuple[str, Decimal, str]]) -> bool:
    return sorted((e.operation, _amount(e)) for e in old) == sorted((op, money(a)) for op, a, _ in new)


async def _blockers(session: AsyncSession, sale: Sale, p: Plan, entries: list, *, credit_kept: Decimal,
                    sch: scheme.EditUse | None = None) -> list[str]:
    out: list[str] = []
    if sale.status == CANCELLED:
        return [f"Bill {sale.bill_no} is cancelled; it cannot be edited."]
    if sch is not None and sch.restored.status != DISB_ACTIVE:
        out.append(f"Disbursement {sch.restored.disb_no} that paid this bill is cancelled; the bill cannot be "
                   "re-priced. Change its details only, or cancel the bill.")
    if (why := await _order_scheme_blocker(session, sale, p)) is not None:
        out.append(why)
    if p.removed:
        rows = (await session.execute(select(Product.id, Product.tag_number, Product.status)
                                      .where(Product.id.in_([i.product_id for i in p.removed])))).all()
        for r in rows:
            if r.status != service.STATUS_SOLD:
                out.append(f"{r.tag_number} is no longer sold ({r.status}); it cannot be taken off this bill.")
    blocker = await guards.sale_edit_blocker(session, sale, p.t.net_payable, p.t.exchange_excess)
    if blocker:
        out.append(blocker)
    if sale.party_type == CUSTOMER and sale.customer_id:
        old = _bill_entries(entries)
        new = _new_entries(sale, p, _collected(entries))
        effect = money(sum((money(a) for _, a, _ in new), _ZERO) - sum((_amount(e) for e in old), _ZERO))
        after = money(await cledger.balance(session, sale.customer_id) + effect + credit_kept)
        dues = await service.open_dues(session, sale.customer_id, exclude_sale_id=sale.id) + p.due
        if after < -dues:
            out.append(f"The credit this bill gave the customer has already been spent ({-(after + dues):,.2f} of "
                       "it). Cancel or adjust the bills that used it first.")
    return out


async def _order_scheme_blocker(session: AsyncSession, sale: Sale, p: Plan) -> str | None:
    """A Product Order bill: the scheme transferred to the order stays a part of its advance; the delivery rule (the
    transfer never above the bill) holds after an edit too. It is never refunded as money."""
    if sale.order_id is None:
        return None
    from app.modules.schemes import transfers
    held = await transfers.held(session, sale.order_id)
    if held > 0 and p.advance < held:
        return (f"{held:,.2f} of this bill's advance came from a savings scheme transferred to its order; the edit "
                f"would leave only {p.advance:,.2f} of the advance applied. A scheme transfer is never refunded as "
                "money: keep enough items on the bill, or cancel it.")
    return None


def _changes_money(sale: Sale, draft: SaleEditDraft) -> bool:
    def same(a, b) -> bool:
        return (a is None and b is None) or (a is not None and b is not None and Decimal(a) == Decimal(b))
    return bool(draft.remove_product_ids or draft.add_lines or draft.reprice or draft.discount_mode != sale.discount_mode
                or not same(draft.discount_pct, sale.discount_pct) or not same(draft.final_amount, sale.final_amount))


async def preview(session: AsyncSession, sale_id: int, draft: SaleEditDraft, user: User) -> EditPreview:
    sale = await service.load(session, sale_id)
    items = _active_items(sale)
    paid_modes = await _paid_by_mode(session, sale)
    base = dict(sale_id=sale.id, bill_no=sale.bill_no, discount_mode=draft.discount_mode,
                pieces=[CancelPiece(product_id=i.product_id, tag_number=i.tag_number, item_name=i.item_name,
                                    delivered=i.delivered, delivered_at=i.delivered_at) for i in items],
                old_bill_total=sale.bill_total, old_net_payable=sale.net_payable, old_amount_due=sale.amount_due,
                paid_by_mode=paid_modes, refund_modes=list(service.MONEY_MODES),
                payout_modes=list(service.PAYOUT_MODES), order_id=sale.order_id)
    if sale.status == CANCELLED:
        return _unpriced(sale, base, [f"Bill {sale.bill_no} is cancelled; it cannot be edited."], "")
    if (why := await tax_docs.import_blocker(session, sale.id)) is not None:
        return _unpriced(sale, base, [why], "")
    try:
        sch = await scheme.edit_use(session, sale) if _changes_money(sale, draft) else None
        added, add_rate = await additions(session, sale, draft)
        p = plan(sale, draft, added=added, excess_settlement=EXCESS_CREDIT, sch=sch)
    except ValidationError as e:
        errs = (e.details or {}).get("field_errors") or {}
        return _unpriced(sale, base, [], " ".join(errs.values()) or e.message)
    except ConflictError as e:
        return _unpriced(sale, base, [e.message], "")
    entries = await _open_entries(session, sale)
    blocked = await _blockers(session, sale, p, entries, credit_kept=_ZERO, sch=sch)
    try:
        planned, warnings = await tax_docs.preview(session, sale, await tax_docs.planned_bill(session, sale, p))
    except ConflictError as e:
        planned, warnings, blocked = [], [], [*blocked, e.message]
    keep_setl = sale.exchange_excess > 0 and p.t.exchange_excess > 0
    return EditPreview(
        **base, can_edit=not blocked, blocked=blocked, removed=[i.tag_number for i in p.removed],
        removed_delivered=any(i.delivered for i in p.removed), subtotal=p.t.subtotal,
        line_discount=p.t.line_discount, bill_discount=p.t.bill_discount, taxable_value=p.t.taxable,
        cgst=p.t.cgst, sgst=p.t.sgst, igst=p.t.igst, bill_total=p.t.bill_total, exchange_value=p.t.exchange_value,
        net_payable=p.t.net_payable, exchange_excess=p.t.exchange_excess,
        max_final_amount=pricing.max_final_amount(p.t.subtotal, _rates(sale)),
        amount_paid=p.paid, order_advance=p.advance, credit_used=p.credit, amount_due=p.due, money_excess=p.money_excess,
        credit_returned=p.credit_returned,
        excess_settlement=sale.excess_settlement if keep_setl else "",
        excess_payout_mode=sale.excess_payout_mode if keep_setl else "",
        extra_payout=p.extra_payout if keep_setl else _ZERO,
        added=[AddedLineOut(product_id=a.product.id, tag_number=a.product.tag_number, item_name=a.product.name or "",
                            pricing=a.lp.pricing, line_rate=a.lp.line_rate, sale_value=a.lp.sale_value)
               for a in p.added], silver_rate=add_rate, lines=_lines_out(p), documents=planned, warnings=warnings,
        **_scheme_out(sale, sch, p))


def _scheme_out(sale: Sale, sch: scheme.EditUse | None, p: Plan) -> dict:
    if sch is None:
        return {}
    t = p.scheme_take
    weight = sch.restored.basis == "WEIGHT"
    return dict(scheme_disb_no=sch.restored.disb_no, scheme_before=money(sch.entry.amount),
                scheme_paid=p.scheme_amount, scheme_returned=money(sch.amount - (p.scheme_amount or _ZERO)),
                scheme_waiver_before=money(sch.entry.waiver),
                scheme_waiver=money(sum((c.waiver for c in p.scheme_covers), _ZERO)),
                scheme_rate=sch.rate, scheme_grams_before=(pricing.w3(Decimal(sch.entry.bonus) + Decimal(sch.entry.principal))
                                                           if weight else None),
                scheme_grams=(t.grams if t is not None else Decimal("0.000")) if weight else None)


def _waiver(p: Plan, index: int) -> Decimal:
    return p.scheme_waivers[index] if index < len(p.scheme_waivers) else _ZERO


def _lines_out(p: Plan) -> list[EditLineOut]:
    # An order line's value is its share of the bill's taxable value, worked out again.
    rows = []
    for i, (_, lv) in zip(p.keep, p.shares):
        r = p.repriced.get(i.product_id)
        lp = r.lp if r is not None else saved_price(i)
        rows.append((i.product_id, i.tag_number, lv if i.order_price is not None else lp.sale_value, False, lp,
                     r.sale_mc if r is not None else Decimal(i.sale_mc), r is not None))
    rows += [(a.product.id, a.product.tag_number, a.lp.sale_value, True, a.lp, a.sale_mc, a.price_edit is not None)
             for a in p.added]
    return [EditLineOut(product_id=pid, tag_number=tag, sale_value=v, discount_amount=d, line_value=lv, added=new,
                        pricing=lp.pricing, mc_value=money(lp.mc_value),
                        sale_mc=money(mc) if lp.pricing == pricing.CALCULATED else None, repriced=changed)
            for (pid, tag, v, new, lp, mc, changed), (d, lv) in zip(rows, p.shares)]


def _unpriced(sale: Sale, base: dict, blocked: list[str], error: str) -> EditPreview:
    z = _ZERO
    return EditPreview(**base, can_edit=False, blocked=blocked, error=error, subtotal=sale.subtotal,
                       line_discount=sale.line_discount, bill_discount=sale.bill_discount,
                       taxable_value=sale.taxable_value, cgst=sale.cgst, sgst=sale.sgst, igst=sale.igst,
                       bill_total=sale.bill_total, exchange_value=sale.exchange_value, net_payable=sale.net_payable,
                       exchange_excess=sale.exchange_excess, max_final_amount=z, amount_paid=sale.amount_paid,
                       order_advance=sale.order_advance,
                       credit_used=sale.credit_used, amount_due=sale.amount_due, money_excess=z, credit_returned=z)


async def _replay(session: AsyncSession, key: str, req_hash: str, actor: int) -> int | None:
    ev = (await session.execute(select(SaleEvent).where(SaleEvent.idempotency_key == key))).scalar_one_or_none()
    if ev is None:
        return None
    if ev.created_by != actor or ev.request_hash != req_hash or ev.kind != EV_EDIT:
        raise service.IdempotencyConflictError(
            "This request key was already used for a different action. Nothing was done by this request.",
            details={"saved": False})
    return ev.sale_id


def _snapshot(sale: Sale) -> dict:
    return {k: (str(getattr(sale, k)) if getattr(sale, k) is not None else None) for k in (
        "subtotal", "discount_mode", "discount_pct", "final_amount", "line_discount", "bill_discount",
        "taxable_value", "cgst", "sgst", "igst", "bill_total", "net_payable", "exchange_excess", "amount_paid",
        "order_advance", "scheme_paid", "credit_used", "amount_due", "payment_status", "delivery_status", "due_date", "remark", "employee_name")}


async def edit(session: AsyncSession, sale_id: int, body: SaleEdit, actor: User, *,
               idempotency_key: str | None) -> tuple[int, bool]:
    key = service.check_key(idempotency_key)
    req_hash = service.request_hash(body)
    done = await _replay(session, key, req_hash, actor.id)
    if done is not None:
        return done, True
    sale = await service.load(session, sale_id)
    for pid in await service._purchase_ids(session, [a.product_id for a in body.add_lines]):
        await lock_row(session, Purchase, pid, "updated_at")
    await lock_row(session, Sale, sale.id)
    await scheme.lock_sources(session, [(SRC_SALE, sale.id)])     # lock order: sale bill -> chit -> disbursement
    if await tax_docs.active(session):
        await gst.lock_branch(session, sale.branch_id)                            # an added invoice takes the next bill number
    await lock_row(session, Customer if sale.party_type == CUSTOMER else Dealer,
                   sale.customer_id if sale.party_type == CUSTOMER else sale.dealer_id, "updated_at")
    done = await _replay(session, key, req_hash, actor.id)          # re-checked under the locks
    if done is not None:
        await session.rollback()
        await session.refresh(actor)                 # expired by the rollback; the answer needs their rights
        return done, True
    sale = await service.load(session, sale_id)
    if sale.status == CANCELLED:
        raise ConflictError(f"Bill {sale.bill_no} is cancelled; it cannot be edited.")
    await tax_docs.import_guard(session, sale.id)                    # GST Phase 1A: reported or unclassified import
    # Savings scheme (owner-approved 2026-12-23): when the goods or discount change, the bill's use is returned
    # exactly and reapplied to the edited bill, in this same transaction.
    sch = await scheme.edit_use(session, sale) if _changes_money(sale, body) else None

    added, add_rate = await additions(session, sale, body)
    p = plan(sale, body, added=added, excess_settlement=body.excess_settlement,
             excess_payout_mode=body.excess_payout_mode, sch=sch)
    settled_blocker = await guards.sale_edit_blocker(session, sale, p.t.net_payable, p.t.exchange_excess)
    if settled_blocker:                       # Stage 5: before any confirmation is asked for
        raise ConflictError("Cannot edit this bill: " + settled_blocker, details={"blocked": [settled_blocker]})
    if (why := await _order_scheme_blocker(session, sale, p)) is not None:
        raise ConflictError("Cannot edit this bill: " + why, details={"blocked": [why]})
    errors: dict[str, str] = {}
    # ERP-DEV-067: the employee may be changed (audited).
    employee = None
    if body.employee_id is not None and body.employee_id != sale.employee_id:
        employee = await service.employee_for(session, body.employee_id, errors, branch_id=sale.branch_id)
    # Due date: required when an amount is left due, on or after the bill date.
    due_date = None
    if p.due > 0:
        if body.due_date is None:
            errors["due_date"] = f"Choose the due date for the {p.due:,.2f} left due."
        elif body.due_date < sale.bill_date:
            errors["due_date"] = "The due date cannot be before the bill date."
        else:
            due_date = body.due_date
    if any(i.delivered for i in p.removed) and not body.items_returned:
        errors["items_returned"] = ("Some items taken off were delivered. Confirm that each of them is physically "
                                    "back in the shop.")
    # Money paid above the new Net Payable.
    paid_modes = {m.mode: m.amount for m in await _paid_by_mode(session, sale)}
    settlement = body.settlement if p.money_excess > 0 else None
    if p.money_excess > 0 and settlement is None:
        errors["settlement"] = (f"{p.money_excess:,.2f} paid is more than the new Net Payable: choose to refund it "
                                "or keep it as credit.")
    if settlement != REFUND and body.refunds:
        errors["refunds"] = "Refund rows are entered only when money is refunded."
    if settlement == REFUND:
        seen: set[str] = set()
        total = _ZERO
        for i, r in enumerate(body.refunds):
            if r.mode not in service.MONEY_MODES:
                errors[f"refunds.{i}"] = f"Choose a refund mode: {', '.join(service.MONEY_MODES)}."
            elif r.mode in seen:
                errors[f"refunds.{i}"] = f"{r.mode} is entered twice; enter one amount per mode."
            elif r.amount <= 0:
                errors[f"refunds.{i}"] = f"{r.mode}: the amount must be greater than 0."
            elif r.amount > paid_modes.get(r.mode, _ZERO):
                errors[f"refunds.{i}"] = (f"{r.mode}: {r.amount:,.2f} is more than was paid in it "
                                          f"({paid_modes.get(r.mode, _ZERO):,.2f}).")
            seen.add(r.mode)
            total += r.amount
        if money(total) != p.money_excess and not errors:
            errors["refunds"] = (f"The refund rows must add up to {p.money_excess:,.2f}; they add up to "
                                 f"{money(total):,.2f}.")
    # A new exchange excess.
    if p.t.exchange_excess > 0 and sale.exchange_excess <= 0:
        if body.excess_settlement is None:
            errors["excess_settlement"] = (f"The exchange is now worth {p.t.exchange_excess:,.2f} more than the bill: "
                                           "keep it as credit or pay it out.")
        elif body.excess_settlement == EXCESS_CASH and body.excess_payout_mode not in service.PAYOUT_MODES:
            errors["excess_payout_mode"] = (f"Choose how the excess {p.t.exchange_excess:,.2f} is paid out: "
                                            f"{', '.join(service.PAYOUT_MODES)}.")
    if p.extra_payout > 0 and settlement == REFUND and any(r.mode == p.payout_mode for r in body.refunds):
        errors["refunds"] = (f"{p.payout_mode} is used both to refund and to pay out the exchange excess; refund in "
                             "another mode or keep the money as credit.")
    raise_field_errors(errors, "Cannot edit this bill: ")

    remark = body.remark
    removed_ids = {i.product_id for i in p.removed}
    unchanged = (not p.removed and not p.added and not p.repriced and employee is None and p.mode == sale.discount_mode
                 and p.t.bill_total == money(sale.bill_total) and due_date == sale.due_date
                 and remark == (sale.remark or "")
                 and p.discount_pct == sale.discount_pct and money(p.final_amount or 0) == money(sale.final_amount or 0))
    if unchanged:
        raise ValidationError("No changes to save.")

    credit_kept = p.money_excess if settlement == CREDIT else _ZERO
    entries = await _open_entries(session, sale)
    blocked = await _blockers(session, sale, p, entries, credit_kept=credit_kept, sch=sch)
    if blocked:
        raise ConflictError("Cannot edit this bill: " + " ".join(blocked), details={"blocked": blocked})

    today = business_today()
    if p.extra_payout > 0:
        await tax_docs.check_cash(session, sale.party_type, sale.customer_id or sale.dealer_id, today, p.extra_payout,
                                  p.payout_mode)
    issued = await tax_docs.before(session, sale, today)
    before = _snapshot(sale)
    event_no = (max((e.event_no for e in await service.events_of(session, sale.id)), default=0)) + 1
    event = SaleEvent(sale_id=sale.id, event_no=event_no, kind=EV_EDIT, event_date=today, idempotency_key=key,
                      request_hash=req_hash, reason=body.reason, created_by=actor.id)
    session.add(event)
    await session.flush()

    # Pieces taken off: back to stock, the same rows.
    restored = []
    for i in p.removed:
        res = await session.execute(
            update(Product).where(Product.id == i.product_id, Product.status == service.STATUS_SOLD)
            .values(status=inventory.STATUS_IN_STOCK, updated_by=actor.id)
            .execution_options(synchronize_session=False))
        if res.rowcount != 1:
            raise ConflictError(f"{i.tag_number} is no longer sold on this bill. Nothing was changed.")
        i.is_active = False
        restored.append({"product_id": i.product_id, "tag": i.tag_number, "line_value": str(i.line_value)})
        await record_audit(session, actor_user_id=actor.id, action="returned_to_stock", entity_type="product",
                           entity_id=i.product_id, before={"status": service.STATUS_SOLD},
                           after={"status": inventory.STATUS_IN_STOCK, "bill_no": sale.bill_no, "sale_id": sale.id,
                                  "reason": body.reason, "by": "bill edit"})

    # Pieces added (ERP-DEV-070): in_stock -> sold, each a new line priced at today's rate.
    added_out = []
    next_line = max((i.line_no for i in sale.items), default=0)
    now = dt.datetime.now(dt.timezone.utc)
    for n, (a, (disc, line_value)) in enumerate(zip(p.added, p.shares[len(p.keep):]), start=1):
        pc = a.product
        res = await session.execute(
            update(Product).where(Product.id == pc.id, Product.status == inventory.STATUS_IN_STOCK,
                                  Product.gst_cost == pc.gst_cost, Product.is_deleted.is_(False))
            .values(status=service.STATUS_SOLD, updated_by=actor.id).execution_options(synchronize_session=False))
        if res.rowcount != 1:
            raise ConflictError(f"{pc.tag_number} is no longer in stock. Nothing was changed.")
        await refuse_reserved(session, [pc.id])
        m, pct = pricing.markup(line_value, pc.purchase_value, pc.gst_cost)
        session.add(SaleItem(
            sale_id=sale.id, line_no=next_line + n, product_id=pc.id, is_active=True, tag_number=pc.tag_number,
            item_name=pc.name or "", transaction_type=pc.transaction_type, category_id=pc.category_id,
            category_name=pc.category.name if pc.category else "", subcategory_id=pc.subcategory_id,
            subcategory_name=pc.subcategory.name if pc.subcategory else "", hsn_code=a.hsn,
            purity_id=pc.purity_id, purity=Decimal(pc.purity.value) if pc.purity else None, pcs=int(pc.pcs or 1),
            gross_wt=Decimal(pc.gross_wt or 0), net_wt=Decimal(pc.net_wt or 0), wastage=Decimal(pc.sale_wastage or 0),
            wastage_type=pc.sale_wastage_type or "%", wastage_wt=a.lp.wastage_wt, sale_mc=a.sale_mc,
            mc_type=pc.sale_mc_type or "/gm", pricing=a.lp.pricing, sale_price=pc.sale_price,
            line_rate=a.lp.line_rate, silver_rate=a.lp.silver_rate, pricing_purity=a.lp.pricing_purity,
            metal_value=a.lp.metal_value, mc_value=a.lp.mc_value, sale_value=a.lp.sale_value,
            discount_type=(DISC_SCHEME if _waiver(p, len(p.keep) + n - 1) > 0 else a.line.discount_type
                           if p.mode == D_LINE else DISC_BILL if p.mode in (D_PERCENT, D_FINAL) else None),
            discount_input=(_waiver(p, len(p.keep) + n - 1) if _waiver(p, len(p.keep) + n - 1) > 0 else
                            (money(a.line.discount_value) if a.line.discount_type == pricing.AMOUNT
                             else a.line.discount_value) if p.mode == D_LINE else None),
            discount_amount=disc, line_value=line_value, purchase_value=pc.purchase_value, gst_cost=pc.gst_cost, markup=m,
            markup_pct=pct,
            delivered=a.line.delivered, delivered_at=now if a.line.delivered else None,
            delivered_by=actor.id if a.line.delivered else None))
        added_out.append({"product_id": pc.id, "tag": pc.tag_number, "sale_value": str(a.lp.sale_value),
                          "silver_rate": str(a.lp.silver_rate) if a.lp.silver_rate is not None else None,
                          **({"price_edit": a.price_edit} if a.price_edit else {})})
        await record_audit(session, actor_user_id=actor.id, action="sold", entity_type="product", entity_id=pc.id,
                           before={"status": inventory.STATUS_IN_STOCK},
                           after={"status": service.STATUS_SOLD, "bill_no": sale.bill_no, "sale_id": sale.id,
                                  "by": "bill edit"})
    # Kept lines: their share of the bill discount (ERP-DEV-074); prices never change. A line the scheme covered
    # takes its reworked waiver.
    for n, (i, (disc, line_value)) in enumerate(zip(p.keep, p.shares)):
        if sch is not None and p.mode == D_LINE and (i.discount_type == DISC_SCHEME or p.scheme_waivers[n] > 0):
            w = p.scheme_waivers[n]
            i.discount_type, i.discount_input = (DISC_SCHEME, w) if w > 0 else (pricing.AMOUNT, _ZERO)
            i.discount_amount, i.line_value = disc, line_value
            i.markup, i.markup_pct = pricing.markup(line_value, i.purchase_value, i.gst_cost)
        elif p.mode != D_LINE:
            i.discount_type = DISC_BILL if p.mode in (D_PERCENT, D_FINAL) else None
            i.discount_input = None
            i.discount_amount, i.line_value = disc, line_value
            if i.order_price is not None:
                i.sale_value = i.sale_price = line_value
            i.markup, i.markup_pct = pricing.markup(line_value, i.purchase_value, i.gst_cost)
        if (r := p.repriced.get(i.product_id)) is not None:      # owner 2026-12-24: this sale's line only
            i.sale_mc, i.mc_value, i.sale_value = r.sale_mc, r.lp.mc_value, r.lp.sale_value
            i.discount_amount, i.line_value = disc, line_value
            i.markup, i.markup_pct = pricing.markup(line_value, i.purchase_value, i.gst_cost)
    await session.flush()

    # Savings scheme: return the old use exactly, then take the reapplied amount from the same disbursement.
    scheme_details = None
    if sch is not None:
        back = await scheme.reverse(session, sch.entry, reason=f"Bill {sale.bill_no} edited: {body.reason}",
                                    actor=actor.id, day=today)
        new_use = None
        if p.scheme_amount and p.scheme_amount > 0:
            chit, d = await scheme.locked(session, sch.disb.id)
            t = scheme.take(d, p.scheme_amount, sch.rate)
            if (t.offer, t.bonus, t.principal) != (p.scheme_take.offer, p.scheme_take.bonus, p.scheme_take.principal):
                raise ConflictError(f"Disbursement {d.disb_no} changed while the bill was being edited. Nothing was "
                                    "changed: try again.")
            use = scheme.BillUse(chit, d, sch.kind, sch.rate, covers=p.scheme_covers, taken=t)
            new_use = await scheme.record_bill(session, use, sale, actor.id, day=today,
                                               extra={"edit_event": event.event_no, "replaces": sch.entry.id})
        sale.scheme_paid = p.scheme_amount or _ZERO
        scheme_details = {"disb_no": sch.restored.disb_no, "returned_entry": back.id,
                          "amount_before": str(money(sch.entry.amount)), "waiver_before": str(money(sch.entry.waiver)),
                          "amount": str(p.scheme_amount or _ZERO),
                          "waiver": str(money(sum((c.waiver for c in p.scheme_covers), _ZERO))),
                          "rate": str(sch.rate) if sch.rate is not None else None,
                          "entry": new_use.id if new_use is not None else None}

    # Ledger.
    ledger_ids: list[int] = []
    old = _bill_entries(entries)
    new = _new_entries(sale, p, _collected(entries))
    cust = sale.party_type == CUSTOMER

    async def _add(op: str, amount: Decimal, narration: str, reverses: int | None = None) -> None:
        if cust:
            e = cledger.CustomerLedgerEntry(
                customer_id=sale.customer_id, entry_date=today, source_type=service.SOURCE, source_id=sale.id,
                source_ref=sale.bill_no, event_id=event.id, operation=op, amount=amount, reverses_id=reverses,
                narration=narration, created_by=actor.id)
        else:
            e = dledger.DealerLedgerEntry(
                dealer_id=sale.dealer_id, entry_date=today, source_type=service.SOURCE, source_id=sale.id,
                source_ref=sale.bill_no, operation=op, value=amount, metal=_ZERO, reverses_id=reverses,
                narration=narration, created_by=actor.id)
        session.add(e)
        await session.flush()
        ledger_ids.append(e.id)

    credit_entry = None
    if not _same_figures(old, new):
        for e in old:
            await _add(cledger.OP_EDIT_REVERSAL, -_amount(e),
                       f"Reversal of \"{cledger.OPERATION_LABELS.get(e.operation, e.operation)}\" (entry #{e.id}); "
                       f"bill {sale.bill_no} edited", reverses=e.id)
        for op, amount, narration in new:
            await _add(op, money(amount), narration)
            if op == cledger.OP_CREDIT_USED:
                credit_entry = ledger_ids[-1]
    if credit_kept > 0:
        await _add(cledger.OP_EDIT_CREDIT, credit_kept,
                   f"Money paid above edited bill {sale.bill_no} kept as credit")
    if settlement == REFUND:
        for r in body.refunds:
            session.add(SalePayment(sale_id=sale.id, event_id=event.id, kind=K_REFUND, mode=r.mode, amount=r.amount,
                                    reference=r.reference))
    if p.credit_returned > 0:
        session.add(SalePayment(sale_id=sale.id, event_id=event.id, kind=K_REFUND, mode=service.CUSTOMER_BALANCE,
                                amount=p.credit_returned, reference="", ledger_entry_id=credit_entry))
    if p.extra_payout > 0:
        session.add(SalePayment(sale_id=sale.id, event_id=event.id, kind=K_PAYOUT, mode=p.payout_mode,
                                amount=p.extra_payout, reference=""))

    # The bill. Line values carry the bill discount share: the markup is their sum.
    if p.added:
        await session.refresh(sale, ["items"])
    lines_after = [i for i in sale.items if i.is_active] if p.added else p.keep
    markups = [i.markup for i in lines_after]
    known = all(m is not None for m in markups)
    t = p.t
    sale.subtotal, sale.line_discount, sale.bill_discount = t.subtotal, t.line_discount, t.bill_discount
    sale.taxable_value, sale.cgst, sale.sgst, sale.igst = t.taxable, t.cgst, t.sgst, t.igst
    sale.bill_total, sale.net_payable, sale.exchange_excess = t.bill_total, t.net_payable, t.exchange_excess
    sale.discount_mode, sale.discount_pct, sale.final_amount = p.mode, p.discount_pct, p.final_amount
    sale.purchase_value = (money(sum((Decimal(i.purchase_value) for i in lines_after), _ZERO)) if known else None)
    sale.gst_cost = money(sum((Decimal(i.gst_cost) for i in lines_after), _ZERO))
    sale.markup = money(sum(markups, _ZERO)) if known else None
    if sale.repair_charge is not None:
        sale.markup = t.taxable          # no stock piece: no cost of goods (as when the bill was saved)
    sale.amount_paid, sale.credit_used, sale.amount_due = p.paid, p.credit, p.due
    sale.order_advance = p.advance
    sale.payment_status = p.status.payment_status
    sale.due_date = due_date
    sale.excess_settlement = p.excess_settlement
    sale.excess_payout_mode = p.payout_mode
    sale.delivery_status = pricing.delivery_status([i.delivered for i in lines_after])
    if employee is not None:
        sale.employee_id, sale.employee_name = employee.id, employee.name
    sale.remark = remark
    sale.updated_by = actor.id

    after = _snapshot(sale)
    event.details = {
        "removed": restored, "added": added_out,
        **({"price_edits": [r.record for r in p.repriced.values()]} if p.repriced else {}),
        "silver_rate": str(add_rate) if add_rate is not None else None,
        "employee": employee.name if employee is not None else None,
        "previous": before, "new": after, "settlement": settlement or "",
        "money_excess": str(p.money_excess), "refunds": [{"mode": r.mode, "amount": str(r.amount)} for r in body.refunds],
        "credit_kept": str(credit_kept), "credit_returned": str(p.credit_returned),
        "extra_payout": str(p.extra_payout), "items_returned": body.items_returned, "ledger_entries": ledger_ids,
        **({"scheme": scheme_details} if scheme_details is not None else {})}
    await record_audit(session, actor_user_id=actor.id, action="edit", entity_type=service.ENTITY,
                       entity_id=sale.id, before=before,
                       after={"bill_no": sale.bill_no, "reason": body.reason,
                              **{k: v for k, v in event.details.items() if k != "previous"}})
    await tax_docs.on_changed(session, issued, sale, event, actor.id, reason=body.reason)
    await session.commit()
    return sale.id, False

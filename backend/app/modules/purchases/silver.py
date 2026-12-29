"""Silver given to the dealer on a Cash and Carry purchase, while silver settlement counts as two sales (owner
2026-12-26, option 1).

    Net Payable = the dealer's invoice (GST included) - the shop's Metal Invoice (GST included)

The silver is one entry of the approved Dealer Transactions, owned by the purchase and written in the same save: that
entry moves the Shop Metal Stock, makes the Metal Invoice and posts the dealer ledger. The purchase posts the part of its
invoice that was not paid in money (``ledger.outstanding_for``), so both meet at zero, or at what the dealer owes when the
silver is worth more than the invoice. Nothing here has figures or tables of its own.
"""
import datetime as dt
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.common.money import money
from app.core.exceptions import ConflictError, ValidationError
from app.modules.dealer_transactions import guards
from app.modules.dealer_transactions import service as dt_service
from app.modules.dealer_transactions.models import (
    ACTIVE,
    METAL,
    PAY,
    PURCHASE,
    DealerTransaction,
    DealerTransactionExchange,
)
from app.modules.dealers import ledger
from app.modules.dealers.models import Dealer
from app.modules.gst import metal as metal_gst
from app.modules.gst import periods
from app.modules.gst.dealer_models import DealerTransactionGst
from app.modules.gst.document_models import MI, GstDocument
from app.modules.branches import service as branches
from app.modules.metal_stock import service as metal_stock
from app.modules.purchases import pricing
from app.modules.purchases.models import Purchase

_WT = Decimal("0.001")
_ZERO = Decimal("0")
T, X, G = DealerTransaction, DealerTransactionExchange, DealerTransactionGst


def w3(v) -> Decimal:
    return Decimal(v or 0).quantize(_WT, rounding=ROUND_HALF_UP)


def describe(rows) -> str:
    """The silver in words, for the change history and the messages."""
    return ", ".join(f"{w3(r['gross_wt']):,.3f} g of {Decimal(r['purity_pct']).normalize():f}%" for r in rows)


@dataclass
class Given:
    """The silver a save leaves on the purchase. ``txn`` is the entry that holds it now, ``m`` its new figures when this
    save writes them."""
    rows: list[dict] = field(default_factory=list)
    total: Decimal = _ZERO                     # the Metal Invoice, GST included
    hsn: str = ""
    txn: DealerTransaction | None = None
    day: dt.date | None = None
    plan: dt_service.Plan | None = None
    m: metal_gst.MetalGst | None = None
    changed: bool = False


# ------------------------------------------------------------------ reading
def _owned(purchase_id: int):
    return T.idempotency_key.like(f"{guards.OWN_KEY}{purchase_id}:%")


async def entries(session: AsyncSession, purchase_id: int) -> list[DealerTransaction]:
    """Every silver entry the purchase ever owned, oldest first; at most one is active."""
    return list((await session.execute(select(T).where(_owned(purchase_id)).order_by(T.id)
                                       .execution_options(populate_existing=True))).unique().scalars())


async def _rows(session: AsyncSession, txn: DealerTransaction) -> list[dict]:
    return [{"gross_wt": w3(x.gross_wt), "purity_pct": Decimal(x.purity_pct), "pure_wt": w3(x.pure_wt)}
            for x in (await session.execute(select(X).where(
                X.transaction_id == txn.id, X.version == txn.version, X.kind == METAL).order_by(X.line_no))).scalars()]


async def current(session: AsyncSession, purchase_id: int) -> Given:
    """The silver on the purchase as saved."""
    txn = next((t for t in await entries(session, purchase_id) if t.status == ACTIVE), None)
    if txn is None:
        return Given()
    g = await metal_gst.current(session, txn.id, txn.version)
    return Given(await _rows(session, txn), money(g.taxable + g.gst), g.hsn_code, txn, txn.txn_date)


async def movement(session: AsyncSession, purchase_id: int, dealer_id: int) -> tuple[Decimal, Decimal]:
    """What the purchase's silver entries hold in the dealer ledger."""
    E = ledger.DealerLedgerEntry
    value, metal = (await session.execute(
        select(func.coalesce(func.sum(E.value), 0), func.coalesce(func.sum(E.metal), 0))
        .where(E.source_type == dt_service.SOURCE, E.dealer_id == dealer_id,
               E.source_id.in_(select(T.id).where(_owned(purchase_id)))))).one()
    return money(value), w3(metal)


async def detail(session: AsyncSession, purchase: Purchase) -> dict | None:
    """The silver on a posted or cancelled purchase, for its screen."""
    txns = await entries(session, purchase.id)
    if not txns:
        return None
    txn = txns[-1]
    g = await metal_gst.current(session, txn.id, txn.version)
    total = money(g.taxable + g.gst)
    owed = total + money(purchase.pay_amount) - pricing.invoice_total(purchase) if txn.status == ACTIVE else _ZERO
    invoice = (await session.execute(select(GstDocument.doc_no).where(
        GstDocument.dealer_transaction_id == txn.id, GstDocument.doc_type == MI).order_by(GstDocument.id.desc())
        .limit(1))).scalar_one_or_none()
    return {"transaction_id": txn.id, "txn_no": txn.txn_no, "txn_date": txn.txn_date, "status": txn.status,
            "rows": await _rows(session, txn), "invoice_no": invoice or "", "dealer_owes": owed, **_figures(g, total)}


# ------------------------------------------------------------------ the rule
def set_net_payable(purchase: Purchase, two: bool | None, total: Decimal = _ZERO) -> None:
    """After the purchase's own figures are worked out: its Net Payable is what is left to pay in money. More silver than
    the invoice leaves 0 to pay; the rest stays owed by the dealer and is never refunded here."""
    if not (two and purchase.is_settlement and purchase.business_model == pricing.CASH_AND_CARRY):
        return
    invoice = pricing.invoice_total(purchase)
    purchase.pay_amount = purchase.curr_txn_value = invoice - total if invoice < 0 else max(invoice - total, _ZERO)


def remaining(purchase: Purchase, total: Decimal) -> tuple[Decimal, Decimal]:
    """What the posted purchase leaves on the dealer's balance once its own silver is counted."""
    value, metal = ledger.outstanding_for(purchase)
    return money(value - total), metal


def refuse_unless_allowed(purchase: Purchase, two: bool | None, rows) -> None:
    if rows and not (two and purchase.is_settlement and purchase.business_model == pricing.CASH_AND_CARRY):
        raise ValidationError(
            "Silver given is entered here only on a Cash and Carry purchase, from the date silver settlement counts as two "
            "sales. Otherwise record it as a Dealer Transaction. Nothing was saved.",
            details={"field_errors": {"silver": "not used on this purchase"}})


def _key(rows) -> list[tuple]:
    return sorted((w3(r["gross_wt"]), Decimal(r["purity_pct"]).normalize()) for r in rows)


def same_rows(a, b) -> bool:
    return _key(a) == _key(b)


async def work_out(session: AsyncSession, purchase: Purchase, rows: list[dict], held: Given, day: dt.date,
                   hsn: str | None = None) -> Given:
    """The Metal Invoice of ``rows``: grams x the ERP's 99.9 rate of the day, by the approved rules (``gst.metal``). A
    correction that keeps the date keeps the rate the silver was first valued at. ``hsn``: the code chosen; None keeps the
    saved one, or takes the one in Settings."""
    if not rows:
        return Given(txn=held.txn, changed=held.txn is not None)
    dealer = await session.get(Dealer, purchase.dealer_id, populate_existing=True)
    if dealer is None:
        raise ValidationError("Choose the dealer first.", details={"field_errors": {"dealer_id": "required"}})
    prev = (await metal_gst.current(session, held.txn.id, held.txn.version)
            if held.txn is not None and day == held.txn.txn_date else None)
    rate = Decimal(prev.rate_per_gram) if prev is not None else await dt_service.today_rate(session, day)
    if rate is None:
        raise ValidationError(f"There is no 99.9 silver rate for {day:%d-%m-%Y}. Enter the day's rate first: it is the value "
                              "of the silver given.", details={"field_errors": {"silver": "no rate for this day"}})
    metals = [{"gross_wt": w3(r["gross_wt"]), "purity_pct": Decimal(r["purity_pct"]),
               "pure_wt": w3(r["gross_wt"] * r["purity_pct"] / 100)} for r in rows]
    pure = sum((x["pure_wt"] for x in metals), _ZERO)
    if pure <= 0:
        raise ValidationError("The silver given has no pure weight. Check its weight and purity.",
                              details={"field_errors": {"silver": "no pure weight"}})
    value = money(pure * rate)
    p = dt_service.Plan(rate=money(rate), metals=metals, metal_total=pure, allocations=[{
        "target": PURCHASE, "purchase_id": purchase.id, "sale_id": None, "purchase_return_id": None, "gst_txn_id": None,
        "ref": purchase.receipt_no or f"#{purchase.id}", "value_by_money": _ZERO, "value_by_metal": value,
        "metal_by_metal": _ZERO, "metal_by_money": _ZERO, "conversion_rate": money(rate), "move": (-value, w3(0)),
        # The whole GST belongs to this purchase, also what exceeds its invoice: the dealer then owes it on the same row.
        "left": Decimal("Infinity"), "value_by_gst": _ZERO}])
    m = await metal_gst.work_out(session, dealer, PAY, day, p, prev=prev, code=metal_gst.chosen_code(hsn, held.hsn))
    m.rate = money(rate)
    return Given(metals, money(m.taxable + m.gst), m.hsn, held.txn, day, p, m, changed=True)


async def for_posting(session: AsyncSession, purchase: Purchase, two: bool | None, rows: list[dict],
                      hsn: str | None = None) -> Given:
    refuse_unless_allowed(purchase, two, rows)
    if not rows:
        return Given()
    await metal_gst.check_dates(session, two, purchase.transaction_date)
    return await work_out(session, purchase, rows, Given(), purchase.transaction_date, hsn)


async def for_amendment(session: AsyncSession, purchase: Purchase, rows: list[dict] | None, held: Given,
                        date_before: dt.date | None, *, refresh: bool, hsn: str | None = None) -> Given:
    """``rows`` None keeps the silver as saved. Silver added when the purchase's month has ended is given today. The silver
    follows a new Transaction Date while both months are open; afterwards it keeps the day it was given."""
    two = purchase.metal_two_supply
    rows = held.rows if rows is None else rows
    refuse_unless_allowed(purchase, two, rows)
    today = business_today()

    def is_open(day: dt.date) -> bool:
        return not periods.ended(periods.month_of(day), today)

    day = purchase.transaction_date
    if held.txn is None:
        if not rows:
            return Given()
        day = day if is_open(day) else today
        await metal_gst.check_dates(session, two, day)
    else:
        if not (held.day == date_before and is_open(held.day) and is_open(day)):
            day = held.day
        if day != held.day:
            await metal_gst.check_dates(session, two, day, held.day)
        if same_rows(rows, held.rows) and day == held.day and hsn in (None, held.hsn):
            if not refresh:
                return held
            g = await work_out(session, purchase, rows, held, day)       # the dealer's GST details may have changed
            same = metal_gst.same(g.m, await metal_gst.current(session, held.txn.id, held.txn.version),
                                  await metal_gst.last_invoice(session, held.txn.id),
                                  await session.get(Dealer, purchase.dealer_id))
            return held if same else g
    return await work_out(session, purchase, rows, held, day, hsn)


def guard_owner(purchase: Purchase, held: Given, *, dealer_before: int | None, model_before: str) -> None:
    """The dealer and Business Model of a purchase stay while silver was given on it."""
    if held.txn is None or (purchase.dealer_id == dealer_before and purchase.business_model == model_before):
        return
    raise ConflictError(
        f"Silver was given to the dealer on this purchase ({describe(held.rows)}, {held.txn.txn_no}), so its dealer and "
        "Business Model cannot change. First save an amendment without the silver. Nothing was saved.",
        details={"silver": held.txn.txn_no})


async def preview(session: AsyncSession, g: Given, dealer: Dealer) -> dict:
    """The figures and documents of a save, for the form."""
    if not g.changed:
        r = await metal_gst.current(session, g.txn.id, g.txn.version) if g.txn is not None else None
        return {"figures": _figures(r, g.total) if r is not None else None, "txn_date": g.day}
    documents, warnings = await metal_gst.preview(session, g.txn, dealer, PAY, g.m, g.rows)
    if g.m is None:
        return {"documents": documents, "warnings": warnings}
    held = sum((r["pure_wt"] for r in await _rows(session, g.txn)), _ZERO) if g.txn is not None else _ZERO
    here = g.txn.branch_id if g.txn is not None else await branches.current_id(session)
    if g.m.pure > (await metal_stock.stock(session, here)).balance + held:
        warnings.append("The Shop Metal Stock has less silver than this, so the purchase cannot be saved.")
    return {"figures": _figures(g.m, g.total), "txn_date": g.day, "documents": documents, "warnings": warnings}


def _figures(x, total: Decimal) -> dict:
    """``x``: the figures worked out now, or the saved record."""
    m = isinstance(x, metal_gst.MetalGst)
    return {"hsn_code": x.hsn if m else x.hsn_code, "rate_per_gram": x.rate if m else x.rate_per_gram, "pure_wt": x.pure if m else x.pure_wt, "tax_rate": x.tax_rate,
            "supply": x.supply, "taxable": x.taxable, "cgst": x.cgst, "sgst": x.sgst, "igst": x.igst, "total": total}


# ------------------------------------------------------------------ writing
async def write(session: AsyncSession, purchase: Purchase, g: Given, actor: int, *, reason: str = "") -> None:
    """Save what changed: a new entry, its next version, or its cancellation. The caller holds the purchase, branch and
    dealer locks, and commits."""
    if not g.changed:
        return
    if g.m is None:
        await dt_service.write_cancelled(session, g.txn, reason=reason, actor=actor)
        return
    dealer = await session.get(Dealer, purchase.dealer_id)
    for a in g.plan.allocations:
        a["ref"] = purchase.receipt_no             # issued by this save when it posts the purchase
    remark = f"Silver given on the Cash and Carry purchase {purchase.receipt_no}"
    if g.txn is None:
        n = len(await entries(session, purchase.id)) + 1
        await dt_service.write_new(session, purchase.branch_id, dealer, PAY, g.day, g.plan, g.m, True, remark=remark, actor=actor,
                                   key=f"{guards.OWN_KEY}{purchase.id}:{n}")
    else:
        await dt_service.write_amended(session, g.txn, dealer, g.plan, g.m, g.day, True, remark=remark, reason=reason,
                                       actor=actor)


async def cancel(session: AsyncSession, purchase: Purchase, actor: int, *, reason: str) -> DealerTransaction | None:
    """The purchase is cancelled: its silver comes back into stock, the Metal Invoice is cancelled or credited."""
    held = await current(session, purchase.id)
    if held.txn is not None:
        await dt_service.write_cancelled(session, held.txn, reason=reason, actor=actor)
    return held.txn

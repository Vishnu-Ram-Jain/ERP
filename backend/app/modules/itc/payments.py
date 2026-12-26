"""How much of a supplier's document is still unpaid on a day (GST Phase 2, section 5: the 180-day rule).

Read only, from the records that already exist: the purchase, the Dealer Transactions allocated to it (each on its own
date) and the Purchase Returns. No payment is stored a second time and today's balance is never used for an earlier day.

* The invoice value is what the dealer's invoice says in money, GST included.
* Money, silver given for money owed and a set-off count with their rupees. A bill settled in grams counts by the share of
  the grams still open, on the invoice value of that silver; never by a silver rate of today.
* Goods sent back leave both sides: the value of the goods kept, and what is unpaid of it.
* Cash and Carry, expenses and pieces bought for an order are paid when they are entered.
"""
import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.money import money
from app.modules.dealer_transactions.models import METAL_GST, PURCHASE, DealerTransaction, DealerTransactionAllocation
from app.modules.dealer_transactions.models import ACTIVE as TXN_ACTIVE
from app.modules.dealers import ledger
from app.modules.gst.dealer_models import DealerTransactionGst, PurchaseReturnCreditNote
from app.modules.gst.document_models import DN
from app.modules.itc.amounts import NONE, Tax
from app.modules.itc.models import ACTIVE, STOCK, ItcDocument, SupplierBill
from app.modules.purchase_returns import credit_notes
from app.modules.purchases.models import Purchase
from app.modules.purchases.pricing import invoice_total

_ZERO = Decimal("0")
A, T, G = DealerTransactionAllocation, DealerTransaction, DealerTransactionGst


@dataclass
class Paid:
    """One settlement of the document."""
    day: dt.date
    ref: str
    value: Decimal                             # rupees
    metal: Decimal                             # pure grams
    how: str                                   # pay, receive or adjust


@dataclass
class Standing:
    """The document on one day."""
    day: dt.date
    invoice: Decimal
    returned: Decimal                          # goods sent back, with their GST
    unpaid: Decimal
    waiting: Tax                               # GST of goods sent back whose credit note has not come

    @property
    def kept(self) -> Decimal:
        return self.invoice - self.returned

    def hold(self, in_play: Tax) -> Tax:
        """The part of the GST that may not stand as credit while this much is unpaid. The GST of returned goods waits for
        its credit note instead."""
        if self.kept <= 0 or self.unpaid <= 0:
            return NONE
        return in_play.minus(self.waiting).above_zero().share(self.unpaid, self.kept)

    def target(self, in_play: Tax, held: Tax) -> Tax:
        """What an open 180-day reason that holds ``held`` should hold now. The GST of returned goods already given back is not
        claimed again while its credit note is awaited."""
        hold = self.hold(in_play)
        return held.lower(hold.plus(self.waiting)).higher(hold).lower(in_play)

    def json(self) -> dict:
        return {"as_of": self.day.isoformat(), "invoice": f"{self.invoice:.2f}", "returned": f"{self.returned:.2f}",
                "kept": f"{self.kept:.2f}", "unpaid": f"{self.unpaid:.2f}", "waiting_for_note": f"{self.waiting.total:.2f}"}


@dataclass
class Account:
    """Everything needed to say what is unpaid on any day."""
    invoice: Decimal = _ZERO
    due_value: Decimal = _ZERO                 # what was to be paid in money
    due_metal: Decimal = _ZERO                 # what was to be paid in grams, worth ``due_metal_value``
    due_metal_value: Decimal = _ZERO
    paid: list[Paid] = field(default_factory=list)
    returns: list[credit_notes.Returned] = field(default_factory=list)

    def on(self, day: dt.date) -> Standing:
        done = [p for p in self.paid if p.day <= day]
        back = [r for r in self.returns if r.day <= day]
        value = max(self.due_value - sum((p.value for p in done), _ZERO), _ZERO)
        grams = max(self.due_metal - sum((p.metal for p in done), _ZERO), _ZERO)
        if self.due_metal > 0:
            value += money(self.due_metal_value * grams / self.due_metal)
        returned = min(sum((r.value + r.tax.total for r in back), _ZERO), self.invoice)
        kept = self.invoice - returned
        waiting = NONE
        for r in back:
            waiting = waiting.plus(r.waiting)
        return Standing(day, self.invoice, returned, money(min(max(value - returned, _ZERO), kept)), waiting)


async def _settlements(session: AsyncSession, column, target: str, ids: Iterable[int]) -> dict[int, list[Paid]]:
    out: dict[int, list[Paid]] = {}
    ids = sorted(ids)
    for n in range(0, len(ids), 500):
        for i, day, no, how, value, metal in (await session.execute(
                select(column, T.txn_date, T.txn_no, T.direction,
                       func.sum(A.value_by_money + A.value_by_metal + A.value_by_gst), func.sum(A.metal_by_metal + A.metal_by_money))
                .join(A, (A.transaction_id == T.id) & (A.version == T.version))
                .where(A.target == target, column.in_(ids[n:n + 500]), T.status == TXN_ACTIVE, T.is_deleted.is_(False))
                .group_by(column, T.id, T.txn_date, T.txn_no, T.direction).order_by(T.txn_date, T.id))).all():
            out.setdefault(i, []).append(Paid(day, no, money(value), Decimal(metal), how))
    return out


async def accounts(session: AsyncSession, docs: Iterable[ItcDocument]) -> dict[int, Account]:
    """{credit record id: its account}, read once for many. A document paid when it was entered has nothing due."""
    docs = list(docs)
    out = {d.id: Account(invoice=money(d.taxable + Tax.of(d).total)) for d in docs}
    bought = {d.purchase_id: d.id for d in docs if d.purchase_id}
    if bought:
        paid = await _settlements(session, A.purchase_id, PURCHASE, bought)
        returns = await credit_notes.returned(session, bought)
        for p in (await session.execute(select(Purchase).where(Purchase.id.in_(bought)).execution_options(populate_existing=True)
                                        )).unique().scalars():
            a = out[bought[p.id]]
            value, grams = ledger.outstanding_for(p)
            a.invoice = invoice_total(p)
            a.due_value, a.due_metal = max(money(value), _ZERO), max(Decimal(grams), _ZERO)
            a.due_metal_value = max(a.invoice - a.due_value, _ZERO) if a.due_metal else _ZERO
            a.paid, a.returns = paid.get(p.id, []), returns.get(p.id, [])
    # A debit note raises the price of a purchase: it is paid as far as that purchase is.
    raised = {d.credit_note_id: d for d in docs if d.credit_note_id and d.doc_type == DN}
    if raised:
        of = dict((await session.execute(select(PurchaseReturnCreditNote.id, PurchaseReturnCreditNote.purchase_id).where(
            PurchaseReturnCreditNote.id.in_(raised)))).all())
        whole = list((await session.execute(select(ItcDocument).where(
            ItcDocument.purchase_id.in_(of.values()), ItcDocument.status == ACTIVE))).scalars())
        found = await accounts(session, whole)
        by_purchase = {d.purchase_id: found[d.id] for d in whole}
        for note_id, d in raised.items():
            out[d.id] = by_purchase.get(of.get(note_id), out[d.id])
    received = {d.dealer_transaction_id: d.id for d in docs if d.dealer_transaction_id}
    if received:
        # Silver a dealer gave: its value settled what the dealer owed. Only GST left open is unpaid.
        used = (select(func.coalesce(func.sum(A.value_by_gst), 0)).where(A.transaction_id == T.id, A.version == T.version)
                .correlate(T).scalar_subquery())
        paid = await _settlements(session, A.gst_txn_id, METAL_GST, received)
        for i, g, taken in (await session.execute(select(T.id, G, used).join(G, (G.transaction_id == T.id) & (G.version == T.version))
                                                  .where(T.id.in_(received)))).all():
            a = out[received[i]]
            a.invoice, a.due_value, a.paid = money(g.taxable + g.gst), money(g.gst - Decimal(taken)), paid.get(i, [])
    bills = {d.supplier_bill_id: d.id for d in docs if d.supplier_bill_id}
    if bills:
        for b in (await session.execute(select(SupplierBill).where(SupplierBill.id.in_(bills), or_(
                SupplierBill.kind == STOCK, SupplierBill.reverse_charge_case != "")))).scalars():
            a = out[bills[b.id]]
            a.invoice = a.due_value = money(b.total)
            if b.paid_on is not None:
                a.paid = [Paid(b.paid_on, "", a.due_value, _ZERO, "pay")]
    return out

"""Dealer sale bills settled by Dealer Transactions (Stage 5, ERP-DEV-042; owner 2026-12-12).

A dealer bill that leaves an amount due posts a money Debit (Dr) to the dealer ledger
(source "sale"). A Receive transaction can settle it, partly or fully, with money and/or
metal at the conversion rate, exactly like a purchase: its allocation (target "sale",
``sale_id``) posts its own Credit movement (source "dealer_txn"). Never an advance, never
a Pay, never metal (a bill is owed in money only).

Figures of one active dealer bill (all money, 2 dp):

* due before settlements = Net Payable - money paid at the counter (payments less refunds,
  ``amount_paid``) - Customer Balance used (always 0 on dealer bills). Net Payable already
  has the exchange taken off; nothing is deducted twice.
* ``dealer_settled`` = sum of (value settled with money + value settled with metal) of the
  ACTIVE allocations against the bill (current version of active transactions). The
  allocations are authoritative; this column is a maintained aggregate, recomputed from
  them by ``refresh`` after every create, edit and cancel of a transaction touching the bill.
* amount due = due before settlements - ``dealer_settled``; the payment status follows.

The Due Date is kept as it is: a cancelled settlement brings the amount due back.
"""
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.money import money
from app.core.exceptions import ConflictError
from app.modules.dealer_transactions.guards import active_join
from app.modules.dealer_transactions.models import SALE, DealerTransaction, DealerTransactionAllocation
from app.modules.sales import pricing
from app.modules.sales.models import Sale

A = DealerTransactionAllocation
_ZERO = Decimal("0")


def due_before_settlements(sale: Sale) -> Decimal:
    return money(Decimal(sale.net_payable) - Decimal(sale.amount_paid) - Decimal(sale.credit_used))


async def settled_by_allocations(session: AsyncSession, sale_ids) -> dict[int, Decimal]:
    """{sale_id: value settled by active allocations} (authoritative)."""
    ids = sorted({i for i in sale_ids if i})
    if not ids:
        return {}
    rows = (await session.execute(
        select(A.sale_id, func.coalesce(func.sum(A.value_by_money + A.value_by_metal + A.value_by_gst), 0))
        .join(DealerTransaction, active_join())
        .where(A.target == SALE, A.sale_id.in_(ids))
        .group_by(A.sale_id))).all()
    out = {i: _ZERO for i in ids}
    out.update({sid: money(v) for sid, v in rows})
    return out


async def refresh(session: AsyncSession, sale_ids, *, actor: int, txn_no: str, action: str) -> list[dict]:
    """Recompute ``dealer_settled``, the amount due and the payment status of each bill from
    its active allocations (the caller holds the bill locks). Raises ConflictError (so the
    whole transaction rolls back) if a bill would be settled beyond what it owes."""
    await session.flush()
    settled = await settled_by_allocations(session, sale_ids)
    changes = []
    for sid, value in settled.items():
        sale = (await session.execute(select(Sale).where(Sale.id == sid)
                                      .execution_options(populate_existing=True))).unique().scalar_one()
        if due_before_settlements(sale) - value < 0:
            raise ConflictError(f"Bill {sale.bill_no} would be settled by more than it owes. Nothing was saved.")
        before = {"dealer_settled": str(money(sale.dealer_settled)), "amount_due": str(money(sale.amount_due)),
                  "payment_status": sale.payment_status}
        status = pricing.payment_status(Decimal(sale.net_payable), money(Decimal(sale.amount_paid) + value),
                                        Decimal(sale.credit_used))
        sale.dealer_settled = value
        sale.amount_due = status.amount_due
        sale.payment_status = status.payment_status
        after = {"dealer_settled": str(value), "amount_due": str(status.amount_due),
                 "payment_status": status.payment_status}
        if after != before:
            await record_audit(session, actor_user_id=actor, action="dealer_settlement", entity_type="sale",
                               entity_id=sid, before=before,
                               after={**after, "bill_no": sale.bill_no, "txn_no": txn_no, "by": action})
            changes.append({"sale_id": sid, "bill_no": sale.bill_no, **after})
    await session.flush()
    return changes

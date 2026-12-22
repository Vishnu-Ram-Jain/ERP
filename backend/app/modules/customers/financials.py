"""Customer financials, calculated live from the bills and the customer ledger (owner
2026-12-12, decision C). Nothing is stored, so they follow every sale and cancellation:

* No of Sales     active (not cancelled) bills of the customer;
* Sales Value     the sum of their Bill Totals;
* Last Purchase   the bill date of the latest active bill;
* Txn Value       money received less money given back: payments (not Customer Balance)
                  - refunds - exchange excess paid out + payouts paid back, over every bill,
                  plus Product Order advances received less refunded;
* Credit Value    the customer's balance when the shop owes them (> 0), else 0;
* Debit Value     what the customer owes (balance < 0, shown positive), else 0;
* Last Visit      not recorded yet (no Visits module): empty.
"""
from decimal import Decimal

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.money import money
from app.modules.customers.ledger import CustomerLedgerEntry

_ZERO = Decimal("0")


async def financials(session: AsyncSession, customer_ids: list[int]) -> dict[int, dict]:
    from app.modules.orders.models import K_ADVANCE, ProductOrder, ProductOrderPayment
    from app.modules.sales.models import (
        ACTIVE,
        K_PAID_BACK,
        K_PAYMENT,
        K_PAYOUT,
        K_REFUND,
        Sale,
        SalePayment,
    )
    from app.modules.sales.service import CUSTOMER_BALANCE

    ids = sorted(set(customer_ids))
    out = {i: {"no_of_sales": 0, "sales_value": _ZERO, "last_purchase_date": None, "txn_value": _ZERO,
               "credit_value": _ZERO, "debit_value": _ZERO} for i in ids}
    if not ids:
        return out
    for cid, n, total, last in (await session.execute(
            select(Sale.customer_id, func.count(), func.coalesce(func.sum(Sale.bill_total), 0),
                   func.max(Sale.bill_date))
            .where(Sale.customer_id.in_(ids), Sale.status == ACTIVE, Sale.is_deleted.is_(False))
            .group_by(Sale.customer_id))).all():
        out[cid].update(no_of_sales=int(n), sales_value=money(total), last_purchase_date=last)
    signed = case((SalePayment.kind == K_PAYMENT, SalePayment.amount),
                  (SalePayment.kind == K_PAID_BACK, SalePayment.amount),
                  (SalePayment.kind.in_([K_REFUND, K_PAYOUT]), -SalePayment.amount), else_=0)
    for cid, txn in (await session.execute(
            select(Sale.customer_id, func.coalesce(func.sum(signed), 0))
            .join(SalePayment, SalePayment.sale_id == Sale.id)
            .where(Sale.customer_id.in_(ids), Sale.is_deleted.is_(False), SalePayment.mode != CUSTOMER_BALANCE)
            .group_by(Sale.customer_id))).all():
        out[cid]["txn_value"] = money(txn)
    held = case((ProductOrderPayment.kind == K_ADVANCE, ProductOrderPayment.amount), else_=-ProductOrderPayment.amount)
    for cid, adv in (await session.execute(
            select(ProductOrder.customer_id, func.coalesce(func.sum(held), 0))
            .join(ProductOrderPayment, ProductOrderPayment.order_id == ProductOrder.id)
            .where(ProductOrder.customer_id.in_(ids)).group_by(ProductOrder.customer_id))).all():
        out[cid]["txn_value"] = money(out[cid]["txn_value"] + adv)
    for cid, bal in (await session.execute(
            select(CustomerLedgerEntry.customer_id, func.coalesce(func.sum(CustomerLedgerEntry.amount), 0))
            .where(CustomerLedgerEntry.customer_id.in_(ids))
            .group_by(CustomerLedgerEntry.customer_id))).all():
        b = money(bal)
        out[cid]["credit_value"] = b if b > 0 else _ZERO
        out[cid]["debit_value"] = -b if b < 0 else _ZERO
    return out


def sort_expressions(customer_id) -> dict:
    """The same figures as ``financials`` as correlated sub-queries, so the Customer List can sort by
    them (owner 2026-12-20). Same rules: active bills; payments other than Customer Balance; the ledger."""
    from app.modules.orders.models import K_ADVANCE, ProductOrder, ProductOrderPayment
    from app.modules.sales.models import ACTIVE, K_PAID_BACK, K_PAYMENT, K_PAYOUT, K_REFUND, Sale, SalePayment
    from app.modules.sales.service import CUSTOMER_BALANCE

    bills = (Sale.customer_id == customer_id, Sale.status == ACTIVE, Sale.is_deleted.is_(False))
    signed = case((SalePayment.kind == K_PAYMENT, SalePayment.amount),
                  (SalePayment.kind == K_PAID_BACK, SalePayment.amount),
                  (SalePayment.kind.in_([K_REFUND, K_PAYOUT]), -SalePayment.amount), else_=0)
    held = case((ProductOrderPayment.kind == K_ADVANCE, ProductOrderPayment.amount), else_=-ProductOrderPayment.amount)
    advances = (select(func.coalesce(func.sum(held), 0)).select_from(ProductOrder)
                .join(ProductOrderPayment, ProductOrderPayment.order_id == ProductOrder.id)
                .where(ProductOrder.customer_id == customer_id).scalar_subquery())
    balance = (select(func.coalesce(func.sum(CustomerLedgerEntry.amount), 0))
               .where(CustomerLedgerEntry.customer_id == customer_id).scalar_subquery())
    return {
        "no_of_sales": select(func.count()).select_from(Sale).where(*bills).scalar_subquery(),
        "sales_value": select(func.coalesce(func.sum(Sale.bill_total), 0)).where(*bills).scalar_subquery(),
        "last_purchase_date": select(func.max(Sale.bill_date)).where(*bills).scalar_subquery(),
        "txn_value": (select(func.coalesce(func.sum(signed), 0)).select_from(Sale)
                      .join(SalePayment, SalePayment.sale_id == Sale.id)
                      .where(Sale.customer_id == customer_id, Sale.is_deleted.is_(False),
                             SalePayment.mode != CUSTOMER_BALANCE).scalar_subquery()) + advances,
        "credit_value": case((balance > 0, balance), else_=0),
        "debit_value": case((balance < 0, -balance), else_=0),
    }


async def apply(session: AsyncSession, rows: list) -> list:
    """Set the live financials on customer rows / details (pydantic models with an ``id``)."""
    values = await financials(session, [r.id for r in rows])
    for r in rows:
        for k, v in values.get(r.id, {}).items():
            setattr(r, k, v)
    return rows

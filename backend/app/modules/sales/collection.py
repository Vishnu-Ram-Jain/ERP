"""Sales Stage 4 (owner approval 2026-12-12): delivery tracking, payment collection and the
Sold Items list.

Delivery (ERP-DEV-040)
    Marks active, undelivered lines of active bills delivered. Nothing financial changes:
    no amount, ledger entry or balance moves. Delivery is independent of payment: an unpaid
    or partly paid bill can be delivered. Each bill touched gets one ``delivery`` event (who,
    when, which assets and tags, previous and new status) and an audit record; the bill's
    delivery status is derived again from its active lines.

Collection (ERP-DEV-041)
    Money received later against the outstanding amount of an ACTIVE CUSTOMER bill (dealer
    bills are settled through Dealer Transactions). One collection event per request with
    payment rows by mode (money modes only, each once, amounts > 0, adding up to at most the
    amount due, recomputed under the lock; Customer Balance is not offered in this release),
    one append-only customer-ledger Credit entry (``collection``) for the total, and the
    bill's paid amount, amount due and payment status updated. Items may be delivered in the
    same transaction. The original sale's payment rows are never changed.

Ledger arithmetic (unchanged conventions, + Cr / - Dr): the sale posted ``sale_due`` (-D);
each collection posts ``collection`` (+c). The bill's open effect is -D + Σc = -(amount due).
A cancellation reverses every open entry (the collections too) and refunds or keeps as credit
all the money paid, collections included. A bill edit keeps the collections open and posts
``sale_due`` for the new amount due plus what was collected (``edit.py``).

Locks: the bill, then the customer (the order used by cancellation and the bill edit), taken
before anything is validated. Every write needs an ``Idempotency-Key``.
"""
import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.list_query import ListParams, apply_list_query, ilike, paginate, user_name_of
from app.common.locking import lock_row
from app.common.money import money
from app.common.references import raise_field_errors
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.branches import service as branches
from app.modules.customers import ledger as cledger
from app.modules.customers.models import Customer
from app.modules.print_settings import service as print_settings
from app.modules.sales import pricing, service
from app.modules.sales.models import (
    ACTIVE,
    CANCELLED,
    CUSTOMER,
    EV_COLLECTION,
    EV_DELIVERY,
    K_PAYMENT,
    Sale,
    SaleEvent,
    SaleItem,
    SalePayment,
)
from app.modules.sales.schemas import (
    CollectIn, CollectionReceipt, DeliverIn, InvoiceSeller, OpenBill, PaymentIn, SoldItemRow, SoldItemSummary,
)
from app.rbac.models import User

_ZERO = Decimal("0")
DELIVERED = "delivered"
NOT_DELIVERED = "not_delivered"


# ------------------------------------------------------------------ idempotency
async def _replay(session: AsyncSession, key: str, req_hash: str, actor: int, kind: str) -> int | None:
    ev = (await session.execute(select(SaleEvent).where(SaleEvent.idempotency_key == key))).scalar_one_or_none()
    if ev is None:
        return None
    if ev.created_by != actor or ev.request_hash != req_hash or ev.kind != kind:
        raise service.IdempotencyConflictError(
            "This request key was already used for a different action. Nothing was done by this request.",
            details={"saved": False})
    return ev.sale_id


async def _next_event_no(session: AsyncSession, sale_id: int) -> int:
    return int((await session.execute(select(func.coalesce(func.max(SaleEvent.event_no), 0))
                                      .where(SaleEvent.sale_id == sale_id))).scalar_one()) + 1


# ------------------------------------------------------------------ delivery
async def _deliver_lines(session: AsyncSession, sale: Sale, lines: list[SaleItem], event: SaleEvent,
                         actor: int, now: dt.datetime) -> list[dict]:
    """Mark ``lines`` (active, undelivered, of ``sale``) delivered; re-derive the bill's status."""
    done = []
    for i in lines:
        i.delivered, i.delivered_at, i.delivered_by = True, now, actor
        done.append({"sale_item_id": i.id, "product_id": i.product_id, "tag": i.tag_number,
                     "previous": NOT_DELIVERED, "new": DELIVERED})
    before = sale.delivery_status
    sale.delivery_status = pricing.delivery_status([i.delivered for i in sale.items if i.is_active])
    sale.updated_by = actor
    for d in done:
        await record_audit(session, actor_user_id=actor, action="delivered", entity_type="product",
                           entity_id=d["product_id"], after={"bill_no": sale.bill_no, "sale_id": sale.id,
                                                             "event_no": event.event_no, "tag": d["tag"]})
    await record_audit(session, actor_user_id=actor, action="deliver", entity_type=service.ENTITY, entity_id=sale.id,
                       before={"delivery_status": before},
                       after={"delivery_status": sale.delivery_status, "bill_no": sale.bill_no, "items": done})
    return done


def _check_deliverable(sale: Sale, line: SaleItem | None, ref: str) -> str | None:
    if line is None:
        return f"{ref} is not an item of this bill."
    if sale.status == CANCELLED:
        return f"Bill {sale.bill_no} is cancelled; its items cannot be delivered."
    if not line.is_active:
        return f"{line.tag_number} was removed from bill {sale.bill_no}; it cannot be delivered."
    if line.delivered:
        return f"{line.tag_number} is already delivered."
    return None


async def deliver(session: AsyncSession, body: DeliverIn, actor: User, *, idempotency_key: str | None) -> list[int]:
    """Mark the chosen lines delivered (one event per bill). Returns the bill ids."""
    key = service.check_key(idempotency_key)
    req_hash = service.request_hash(body)
    ids = list(dict.fromkeys(body.sale_item_ids))
    if await _replay(session, key, req_hash, actor.id, EV_DELIVERY) is not None:
        return await _bills_of_key(session, key)
    rows = (await session.execute(select(SaleItem.id, SaleItem.sale_id).join(Sale, Sale.id == SaleItem.sale_id).where(
        SaleItem.id.in_(ids), Sale.branch_id == await branches.current_id(session)))).all()
    by_line = {r.id: r.sale_id for r in rows}
    missing = [i for i in ids if i not in by_line]
    if missing:
        raise NotFoundError(f"Sold item #{missing[0]} was not found.")
    sale_ids = sorted(set(by_line.values()))
    for sid in sale_ids:                           # bills in ascending id: one lock order
        await lock_row(session, Sale, sid)
    if await _replay(session, key, req_hash, actor.id, EV_DELIVERY) is not None:
        await session.rollback()
        return await _bills_of_key(session, key)
    errors: dict[str, str] = {}
    plan: list[tuple[Sale, list[SaleItem]]] = []
    for sid in sale_ids:
        sale = await service.load(session, sid)
        lines = {i.id: i for i in sale.items}
        chosen = [lines.get(i) for i in ids if by_line[i] == sid]
        for n, line_id in enumerate(ids):
            if by_line[line_id] != sid:
                continue
            reason = _check_deliverable(sale, lines.get(line_id), f"Item #{line_id}")
            if reason:
                errors[f"sale_item_ids.{n}"] = reason
        plan.append((sale, [c for c in chosen if c is not None]))
    if errors:
        raise ConflictError("Cannot deliver: " + " ".join(errors.values()), details={"field_errors": errors})
    now = dt.datetime.now(dt.timezone.utc)
    today = business_today()
    for n, (sale, lines) in enumerate(plan):
        event = SaleEvent(sale_id=sale.id, event_no=await _next_event_no(session, sale.id), kind=EV_DELIVERY,
                          event_date=today, idempotency_key=key if n == 0 else f"{key}#{n + 1}",
                          request_hash=req_hash, created_by=actor.id)
        session.add(event)
        await session.flush()
        done = await _deliver_lines(session, sale, lines, event, actor.id, now)
        event.details = {"items": done, "delivery_status": sale.delivery_status}
    await session.commit()
    return [s.id for s, _ in plan]


async def _bills_of_key(session: AsyncSession, key: str) -> list[int]:
    rows = (await session.execute(select(SaleEvent.sale_id).where(
        (SaleEvent.idempotency_key == key) | SaleEvent.idempotency_key.like(f"{key}#%")))).scalars()
    return sorted(set(rows))


# ------------------------------------------------------------------ collection
async def collect(session: AsyncSession, sale_id: int, body: CollectIn, actor: User, *,
                  idempotency_key: str | None) -> tuple[int, bool]:
    key = service.check_key(idempotency_key)
    req_hash = service.request_hash(body)
    done = await _replay(session, key, req_hash, actor.id, EV_COLLECTION)
    if done is not None:
        return done, True
    sale = await service.load(session, sale_id)
    await lock_row(session, Sale, sale.id)
    if sale.party_type == CUSTOMER:
        await lock_row(session, Customer, sale.customer_id, "updated_at")
    done = await _replay(session, key, req_hash, actor.id, EV_COLLECTION)     # re-checked under the locks
    if done is not None:
        await session.rollback()
        await session.refresh(actor)                 # expired by the rollback; the answer needs their rights
        return done, True
    sale = await service.load(session, sale_id)                               # re-read under the locks
    if sale.status == CANCELLED:
        raise ConflictError(f"Bill {sale.bill_no} is cancelled; no payment can be collected on it.")
    if sale.party_type != CUSTOMER:
        raise ConflictError(f"Bill {sale.bill_no} is a dealer bill: settle it through Dealer Transactions "
                            "(Receive).")
    billed_at = await branches.elsewhere(session, sale.branch_id)              # the name of the bill's branch, when it is another
    if billed_at and body.deliver_product_ids:
        raise ConflictError(f"The goods of bill {sale.bill_no} are given to the customer at {billed_at}. Only money can be collected "
                            "here. Nothing was saved.")
    due = money(sale.amount_due)
    if due <= 0:
        raise ConflictError(f"Bill {sale.bill_no} has nothing outstanding.")

    errors: dict[str, str] = {}
    seen: set[str] = set()
    total = _ZERO
    for i, p in enumerate(body.payments):
        f = f"payments.{i}"
        if p.mode not in service.MONEY_MODES:
            errors[f] = f"Choose a payment mode: {', '.join(service.MONEY_MODES)}."
        elif p.mode in seen:
            errors[f] = f"{p.mode} is entered twice; enter one amount per payment mode."
        elif p.amount <= 0:
            errors[f] = f"{p.mode}: the amount must be greater than 0."
        seen.add(p.mode)
        total += p.amount
    total = money(total)
    if not errors and total > due:
        errors["payments"] = f"The payments ({total:,.2f}) are more than the amount outstanding ({due:,.2f})."
    lines = {i.product_id: i for i in sale.items}
    to_deliver: list[SaleItem] = []
    for n, pid in enumerate(dict.fromkeys(body.deliver_product_ids)):
        reason = _check_deliverable(sale, lines.get(pid), f"Item #{pid}")
        if reason:
            errors[f"deliver_product_ids.{n}"] = reason
        else:
            to_deliver.append(lines[pid])
    raise_field_errors(errors, "Cannot collect this payment: ")

    today = business_today()
    now = dt.datetime.now(dt.timezone.utc)
    before = {"amount_paid": str(sale.amount_paid), "amount_due": str(sale.amount_due),
              "payment_status": sale.payment_status, "due_date": sale.due_date.isoformat() if sale.due_date else None,
              "delivery_status": sale.delivery_status}
    event = SaleEvent(sale_id=sale.id, event_no=await _next_event_no(session, sale.id), kind=EV_COLLECTION,
                      event_date=today, idempotency_key=key, request_hash=req_hash, reason=body.remark,
                      created_by=actor.id)
    session.add(event)
    await session.flush()
    for p in body.payments:
        session.add(SalePayment(sale_id=sale.id, event_id=event.id, kind=K_PAYMENT, mode=p.mode, amount=p.amount,
                                reference=p.reference))
    entry = cledger.CustomerLedgerEntry(
        customer_id=sale.customer_id, entry_date=today, source_type=service.SOURCE, source_id=sale.id,
        source_ref=sale.bill_no, event_id=event.id, operation=cledger.OP_COLLECTION, amount=total,
        narration=f"Payment collected on bill {sale.bill_no}", created_by=actor.id)
    session.add(entry)
    await session.flush()
    sale.amount_paid = money(sale.amount_paid + total)
    status = pricing.payment_status(sale.net_payable, money(sale.amount_paid + (sale.order_advance or 0)),
                                    sale.credit_used)
    sale.amount_due, sale.payment_status = status.amount_due, status.payment_status
    if sale.amount_due <= 0:
        sale.due_date = None          # nothing due: no Due Date (the event keeps the previous one)
    sale.updated_by = actor.id
    delivered = await _deliver_lines(session, sale, to_deliver, event, actor.id, now) if to_deliver else []
    event.details = {"previous": before, "collected": str(total),
                     "payments": [{"mode": p.mode, "amount": str(p.amount), "reference": p.reference}
                                  for p in body.payments],
                     "amount_due": str(sale.amount_due), "payment_status": sale.payment_status,
                     "delivered": delivered, "ledger_entries": [entry.id]}
    await record_audit(session, actor_user_id=actor.id, action="collect", entity_type=service.ENTITY,
                       entity_id=sale.id, before=before,
                       after={"bill_no": sale.bill_no, **({"bill_branch": billed_at} if billed_at else {}),
                              **{k: v for k, v in event.details.items() if k != "previous"}})
    await session.commit()
    return sale.id, False


async def open_bills(session: AsyncSession, customer_id: int) -> list[OpenBill]:
    """The customer's bills with an amount outstanding, of every branch, oldest first: any branch may collect them."""
    names, own = await branches.names(session), await branches.own(session)
    rows = (await session.execute(select(Sale.id, Sale.bill_no, Sale.bill_date, Sale.branch_id, Sale.amount_due).where(
        Sale.customer_id == customer_id, Sale.party_type == CUSTOMER, Sale.status == ACTIVE, Sale.is_deleted.is_(False),
        Sale.amount_due > 0).order_by(Sale.bill_date, Sale.id))).all()
    return [OpenBill(sale_id=r.id, bill_no=r.bill_no, bill_date=r.bill_date, branch_name=names.get(r.branch_id, ""),
                     amount_due=money(r.amount_due), can_open=r.branch_id in own) for r in rows]


async def receipt(session: AsyncSession, sale_id: int, *, event_no: int | None = None, key: str | None = None) -> CollectionReceipt:
    """One collection as it was recorded, for a person of the bill's branch or of the branch that took the money."""
    found = (await session.execute(select(SaleEvent, Sale).join(Sale, SaleEvent.sale_id == Sale.id).where(
        Sale.id == sale_id, SaleEvent.kind == EV_COLLECTION,
        SaleEvent.event_no == event_no if key is None else SaleEvent.idempotency_key == key))).unique().one_or_none()
    if found is None or not {found[0].branch_id, found[1].branch_id} & set(await branches.own(session)):
        raise NotFoundError("No payment was collected with that entry.")
    ev, sale = found
    d, g = ev.details, (await print_settings.current(session, branch_id=ev.branch_id))[0].general
    return CollectionReceipt(
        sale_id=sale.id, event_no=ev.event_no, receipt_no=f"{sale.bill_no}/R{ev.event_no}", date=ev.event_date,
        seller=InvoiceSeller(name=g.company_name, address=g.address, gstin=g.gstin), bill_no=sale.bill_no, bill_date=sale.bill_date,
        bill_branch=(await branches.names(session)).get(sale.branch_id, ""), elsewhere=ev.branch_id != sale.branch_id,
        customer_name=sale.party_name, customer_mobile=sale.party_mobile, payments=[PaymentIn(**p) for p in d["payments"]],
        received=d["collected"], due_before=d["previous"]["amount_due"], due_after=d["amount_due"], cancelled=sale.status == CANCELLED)


# ------------------------------------------------------------------ Sold Items
@dataclass
class SoldItemFilters:
    date_from: dt.date | None = None
    date_to: dt.date | None = None
    bill_no: str | None = None
    party_type: str | None = None
    customer_id: int | None = None
    dealer_id: int | None = None
    party_name: str | None = None
    tag_number: str | None = None
    category_id: int | None = None
    subcategory_id: int | None = None
    payment_status: str | None = None
    delivery: str | None = None          # "delivered" / "not_delivered" (the item's)

    def clauses(self) -> list:
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValidationError(
                f"From date ({self.date_from:%d-%m-%Y}) is after To date ({self.date_to:%d-%m-%Y})",
                details={"date_from": "must be on or before To date"})
        out = []
        if self.date_from:
            out.append(Sale.bill_date >= self.date_from)
        if self.date_to:
            out.append(Sale.bill_date <= self.date_to)
        for value, column in ((self.bill_no, Sale.bill_no), (self.party_name, Sale.party_name),
                              (self.tag_number, SaleItem.tag_number)):
            if value and value.strip():
                out.append(ilike(column, value))
        for value, column in ((self.party_type, Sale.party_type), (self.customer_id, Sale.customer_id),
                              (self.dealer_id, Sale.dealer_id), (self.category_id, SaleItem.category_id),
                              (self.subcategory_id, SaleItem.subcategory_id),
                              (self.payment_status, Sale.payment_status)):
            if value:
                out.append(column == value)
        if self.delivery:
            out.append(SaleItem.delivered.is_(self.delivery == DELIVERED))
        return out


ACTIVE_SOLD = (SaleItem.is_active.is_(True), Sale.status == ACTIVE, Sale.is_deleted.is_(False))


async def sold_items(session: AsyncSession, params: ListParams, panel: SoldItemFilters, user: User):
    """One row per active sold piece. Cancelled bills and lines removed by a bill edit are not
    shown (they stay on the bill and in its history); a piece sold again appears once, on its
    current bill."""
    cost = service.can_view_cost(user)
    stmt = (select(SaleItem).join(Sale, SaleItem.sale_id == Sale.id).options(selectinload(SaleItem.sale))
            .where(*ACTIVE_SOLD, await branches.shown(session, Sale.branch_id), *panel.clauses()))
    stmt = apply_list_query(
        stmt, {"bill_date": Sale.bill_date, "bill_no": Sale.bill_no, "party_name": Sale.party_name,
               "party_type": Sale.party_type, "tag_number": SaleItem.tag_number,
               "category_name": SaleItem.category_name, "subcategory_name": SaleItem.subcategory_name,
               "net_wt": SaleItem.net_wt, "sale_value": SaleItem.sale_value, "line_value": SaleItem.line_value,
               "payment_status": Sale.payment_status, "delivered": SaleItem.delivered},
        params, search_fields=["bill_no", "party_name", "tag_number"],
        default_sort=Sale.bill_date.desc(), tiebreak=SaleItem.id, model=SaleItem,
        # Cost and markup sort only for holders of sale:view_cost (owner 2026-12-20).
        sorts={"employee_name": Sale.employee_name, "party_mobile": Sale.party_mobile,
               "delivered_by_name": user_name_of(SaleItem.delivered_by),
               **({} if cost else {"purchase_value": None, "gst_cost": None, "markup": None, "markup_pct": None})})
    result = await paginate(session, stmt, params.page, params.page_size)
    pairs = [(i, i.sale) for i in result.items]
    names = await service.user_names(session, {i.delivered_by for i, _ in pairs})
    rows = [SoldItemRow(
        sale_item_id=i.id, sale_id=s.id, bill_no=s.bill_no, bill_date=s.bill_date, party_type=s.party_type,
        customer_id=s.customer_id, dealer_id=s.dealer_id, party_name=s.party_name, party_mobile=s.party_mobile,
        product_id=i.product_id, tag_number=i.tag_number, item_name=i.item_name, category_name=i.category_name,
        subcategory_name=i.subcategory_name, purity=i.purity, pcs=i.pcs, net_wt=i.net_wt, sale_value=i.sale_value,
        discount_amount=i.discount_amount, discount_type=i.discount_type, line_value=i.line_value,
        employee_name=s.employee_name or "", exchanged=bool(i.exchanged),
        purchase_value=i.purchase_value if cost else None, gst_cost=i.gst_cost if cost else None, markup=i.markup if cost else None,
        payment_status=s.payment_status, delivered=i.delivered, delivered_at=i.delivered_at,
        delivered_by_name=names.get(i.delivered_by, "")) for i, s in pairs]
    matching = stmt.with_only_columns(SaleItem.id).order_by(None)
    agg = (await session.execute(select(
        func.count(), func.coalesce(func.sum(SaleItem.net_wt), 0), func.coalesce(func.sum(SaleItem.sale_value), 0),
        func.coalesce(func.sum(SaleItem.line_value), 0),
        func.coalesce(func.sum(case((SaleItem.delivered.is_(True), 1), else_=0)), 0),
        func.count(SaleItem.purchase_value), func.coalesce(func.sum(SaleItem.purchase_value), 0),
        func.coalesce(func.sum(SaleItem.markup), 0), func.coalesce(func.sum(SaleItem.gst_cost), 0))
        .where(SaleItem.id.in_(matching)))).one()
    n = int(agg[0])
    known = cost and int(agg[5]) == n
    summary = SoldItemSummary(
        count=n, net_wt=Decimal(agg[1] or 0).quantize(Decimal("0.001")), sale_value=money(agg[2]),
        line_value=money(agg[3]), delivered=int(agg[4]), pending_delivery=n - int(agg[4]),
        purchase_value=money(agg[6]) if known else None, markup=money(agg[7]) if known else None,
        gst_cost=money(agg[8]) if known else None)
    return rows, result.total, summary, cost

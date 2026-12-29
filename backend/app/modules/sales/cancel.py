"""Cancel a bill (Sales Stage 3; owner decision 2026-12-11: also after delivery).

A full cancellation, not a Sales Return. Any active bill can be cancelled, paid or not,
delivered or not; delivery is never a reason to refuse. One transaction does all of it, and
any failure rolls everything back:

1. Lock (bill -> party), re-check the bill is active; a repeated key returns the result.
2. Return every piece: ``sold -> in_stock`` (compare-and-set, only where it is still sold).
   The SAME asset row: id, Tag Number, purchase line, dealer, classification, weights, MCs,
   Sale Rate and Purchase Value are untouched. Its sale line becomes inactive; its delivery
   record is kept.
3. Append a reversal of every open ledger entry of the bill (customer or dealer ledger),
   then either refund rows (by mode, adding up exactly to the money paid) or one entry
   keeping the money paid as credit. Customer Balance that was spent comes back through the
   reversal of its entry, never as cash.
4. Mark the old silver rows cancelled (kept).
5. Mark the bill cancelled (reason, user, time) and record the cancel event: previous
   payment and delivery status, restored ids and tags, refund or credit, confirmations,
   ledger entries.

Refused when: already cancelled; delivered items not confirmed back in the shop; an
exchange excess paid out in cash not confirmed paid back (it is recorded as paid back);
exchange rows not confirmed returned, or an old silver row no longer Received; a piece no longer
sold on this bill; the exchange credit this bill created has been spent (the customer would
owe more than the dues of their other bills).
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.locking import lock_row
from app.common.money import money
from app.common.references import raise_field_errors
from app.core.exceptions import ConflictError
from app.modules.coupons import hooks as coupon_hooks
from app.modules.customers import ledger as cledger
from app.modules.customers.models import Customer
from app.modules.dealer_transactions import guards
from app.modules.dealers import ledger as dledger
from app.modules.dealers.models import Dealer
from app.modules.gst import sale_documents as tax_docs
from app.modules.inventory import costing
from app.modules.inventory import service as inventory
from app.modules.inventory.models import Product
from app.modules.purchases.models import PurchaseItem
from app.modules.orders import billing
from app.modules.orders.models import ProductOrder
from app.modules.sales import own_product, service
from app.modules.schemes import redemption as scheme
from app.modules.schemes.models import SCHEME_MODE, SRC_ORDER, SRC_SALE
from app.modules.transfers import guards as transfer_guards
from app.modules.sales.models import (
    CANCELLED,
    CUSTOMER,
    EV_CANCEL,
    EXCESS_CASH,
    K_PAID_BACK,
    K_PAYMENT,
    K_REFUND,
    OS_CANCELLED,
    OS_RECEIVED,
    Sale,
    SaleEvent,
    SaleItem,
    SalePayment,
)
from app.modules.sales.schemas import CancelPiece, CancelPreview, ExchangeOut, ModeAmount, SaleCancel
from app.modules.whatsapp import guards as whatsapp
from app.rbac.models import User

_ZERO = Decimal("0")
REFUND = "refund"
CREDIT = "credit"


def _active_items(sale: Sale) -> list[SaleItem]:
    return [i for i in sale.items if i.is_active]


async def _open_entries(session: AsyncSession, sale: Sale) -> list:
    if sale.party_type == CUSTOMER:
        return cledger.open_entries(await cledger.source_entries(session, service.SOURCE, sale.id))
    entries = list((await session.execute(
        select(dledger.DealerLedgerEntry).where(dledger.DealerLedgerEntry.source_type == service.SOURCE,
                                                dledger.DealerLedgerEntry.source_id == sale.id)
        .order_by(dledger.DealerLedgerEntry.id))).scalars())
    return dledger._open(entries)


def _amount(e) -> Decimal:
    return money(e.amount if isinstance(e, cledger.CustomerLedgerEntry) else e.value)


async def _paid_by_mode(session: AsyncSession, sale: Sale) -> list[ModeAmount]:
    """Money on the bill (received less refunded), by mode."""
    totals: dict[str, Decimal] = {}
    for p, _ in await service.payments_of(session, sale.id):
        if p.mode == service.CUSTOMER_BALANCE or p.kind not in (K_PAYMENT, K_REFUND):
            continue
        sign = 1 if p.kind == K_PAYMENT else -1
        totals[p.mode] = totals.get(p.mode, _ZERO) + sign * Decimal(p.amount)
    if sale.order_id is not None:
        # The advance applied at delivery is money paid on this bill, by the modes it came in. A savings
        # scheme transfer in it is not money: it goes back to its disbursement (Batch C).
        for mode, amount in (await billing.applied_by_mode(session, sale.order_id)).items():
            if mode != SCHEME_MODE:
                totals[mode] = totals.get(mode, _ZERO) + amount
    return [ModeAmount(mode=m, amount=money(a)) for m, a in totals.items() if a != 0]


def _scheme_sources(sale: Sale) -> list[tuple[str, int]]:
    return [(SRC_SALE, sale.id)] + ([(SRC_ORDER, sale.order_id)] if sale.order_id is not None else [])


async def _scheme_open(session: AsyncSession, sale: Sale) -> Decimal:
    """Savings scheme value on the bill (directly, or through its order) that a cancellation returns."""
    total = _ZERO
    for st, sid in _scheme_sources(sale):
        total += sum((Decimal(e.amount) for e in await scheme.open_uses(session, st, sid)), _ZERO)
    return money(total)


def _paid_out(sale: Sale) -> Decimal:
    """The exchange excess paid out in cash on this bill (to be paid back at cancellation)."""
    return money(sale.exchange_excess) if sale.excess_settlement == EXCESS_CASH else _ZERO


async def _cost_review(session: AsyncSession, items: list[SaleItem]) -> list[str]:
    """Tags whose kept Purchase Value differs from what their purchase line gives now (a
    purchase amendment while they were sold). Reported only; nothing is recalculated."""
    out: list[str] = []
    products = {p.id: p for p in (await session.execute(
        select(Product).where(Product.id.in_([i.product_id for i in items])))).unique().scalars()}
    for line_id in sorted({p.purchase_item_id for p in products.values() if p.purchase_item_id}):
        line = await session.get(PurchaseItem, line_id)
        if line is None:
            continue
        pieces = (await session.execute(
            select(Product).where(Product.purchase_item_id == line_id, Product.is_deleted.is_(False))
            .order_by(Product.id))).unique().scalars().all()
        values = costing.piece_values(line, pieces, await costing.untagged_returns(session, line_id))
        for p, v in zip(pieces, values):
            if p.id in products:
                kept = p.purchase_value
                if (kept is None) != (v is None) or (kept is not None and money(kept) != v):
                    out.append(p.tag_number)
    return sorted(out)


async def _blockers(session: AsyncSession, sale: Sale, entries: list, *, credit_kept: Decimal) -> list[str]:
    """Reasons the bill cannot be cancelled (dependencies), independent of confirmations."""
    out: list[str] = []
    if sale.status == CANCELLED:
        return [f"Bill {sale.bill_no} is already cancelled."]
    if (why := await tax_docs.import_blocker(session, sale.id)) is not None:
        out.append(why)
    out.extend(await transfer_guards.taken_silver(session, sale))
    if any(x.status not in (OS_RECEIVED, *transfer_guards.AWAY) for x in sale.old_silver if not x.own_product):
        out.append("Some old silver from this bill has already been processed; it can no longer be returned.")
    # ERP-DEV-075: a shop piece taken back on this bill must still be in stock to reverse it;
    # a piece sold on this bill and since taken back in an exchange keeps this sale standing.
    out.extend(await own_product.exchange_blockers(session, sale))
    items = _active_items(sale)
    for item_id, bill_no in (await own_product.taken_back(session, [i.id for i in items])).items():
        tag = next(i.tag_number for i in items if i.id == item_id)
        out.append(f"{tag} was taken back in exchange on bill {bill_no}; this bill can no longer be cancelled.")
    items = [i for i in items if not i.exchanged]
    if items:
        rows = (await session.execute(select(Product.id, Product.tag_number, Product.status)
                                      .where(Product.id.in_([i.product_id for i in items])))).all()
        for r in rows:
            if r.status != service.STATUS_SOLD:
                out.append(f"{r.tag_number} is no longer sold ({r.status}); it cannot be returned by this bill.")
    blocker = await guards.sale_cancel_blocker(session, sale)
    if blocker:
        out.append(blocker)
    if sale.party_type == CUSTOMER and sale.customer_id:
        # The bill's own effect on the balance is undone; the rest must still cover the
        # customer's other unpaid bills. Otherwise credit this bill created has been spent.
        bill_effect = money(sum((_amount(e) for e in entries), _ZERO))
        after = money(await cledger.balance(session, sale.customer_id) - bill_effect + credit_kept)
        other_dues = await service.open_dues(session, sale.customer_id, exclude_sale_id=sale.id)
        if after < -other_dues:
            out.append(f"The credit this bill gave the customer has already been spent ({-(after + other_dues):,.2f} "
                       "of it). Cancel or adjust the bills that used it first.")
    return out


async def preview(session: AsyncSession, sale_id: int, user: User) -> CancelPreview:
    sale = await service.load(session, sale_id)
    entries = await _open_entries(session, sale) if sale.status != CANCELLED else []
    items = _active_items(sale)
    paid = await _paid_by_mode(session, sale)
    money_paid = money(sum((p.amount for p in paid), _ZERO))
    # Keeping the money as credit only adds credit, so it never blocks: check with refund.
    blocked = await _blockers(session, sale, entries, credit_kept=_ZERO)
    cost = service.can_view_cost(user)
    planned, warnings = [], []
    if sale.status != CANCELLED:
        try:
            planned, warnings = await tax_docs.preview(session, sale, None)
        except ConflictError as e:
            blocked.append(e.message)
        if await whatsapp.sending_now(session, sale.id):             # ERP-DEV-097: as cancel() refuses it
            blocked.append(whatsapp.SENDING_NOW)
        warnings = [*warnings, *await whatsapp.cancel_warnings(session, sale.id)]
    return CancelPreview(
        documents=planned, warnings=warnings,
        sale_id=sale.id, bill_no=sale.bill_no, party_type=sale.party_type, party_name=sale.party_name,
        can_cancel=not blocked, blocked=blocked,
        pieces=[CancelPiece(product_id=i.product_id, tag_number=i.tag_number, item_name=i.item_name,
                            delivered=i.delivered, delivered_at=i.delivered_at) for i in items],
        any_delivered=any(i.delivered for i in items), money_paid=money_paid, paid_by_mode=paid,
        order_no=(await service.order_nos(session, [sale.order_id])).get(sale.order_id, ""),
        order_advance=sale.order_advance,
        scheme_returned=await _scheme_open(session, sale) if sale.status != CANCELLED else _ZERO,
        credit_used=sale.credit_used, exchange_excess=sale.exchange_excess,
        excess_paid_out=_paid_out(sale), excess_payout_mode=sale.excess_payout_mode if _paid_out(sale) else "",
        exchange=[ExchangeOut.model_validate(x) for x in sale.old_silver],
        needs_settlement=money_paid > 0, refund_modes=list(service.MONEY_MODES),
        cost_review=await _cost_review(session, items) if (cost and items and sale.status != CANCELLED) else [])


async def _replay(session: AsyncSession, key: str, req_hash: str, actor: int) -> int | None:
    ev = (await session.execute(select(SaleEvent).where(SaleEvent.idempotency_key == key))).scalar_one_or_none()
    if ev is None:
        return None
    if ev.created_by != actor or ev.request_hash != req_hash or ev.kind != EV_CANCEL:
        raise service.IdempotencyConflictError(
            "This request key was already used for a different action. Nothing was done by this request.",
            details={"saved": False})
    return ev.sale_id


async def cancel(session: AsyncSession, sale_id: int, body: SaleCancel, actor: User, *,
                 idempotency_key: str | None) -> tuple[int, bool]:
    key = service.check_key(idempotency_key)
    req_hash = service.request_hash(body)
    done = await _replay(session, key, req_hash, actor.id)
    if done is not None:
        return done, True
    sale = await service.load(session, sale_id)
    await lock_row(session, Sale, sale.id)
    if sale.order_id is not None:
        await lock_row(session, ProductOrder, sale.order_id)
    await scheme.lock_sources(session, _scheme_sources(sale))
    await lock_row(session, Customer if sale.party_type == CUSTOMER else Dealer,
                   sale.customer_id if sale.party_type == CUSTOMER else sale.dealer_id, "updated_at")
    done = await _replay(session, key, req_hash, actor.id)          # re-checked under the locks
    if done is not None:
        await session.rollback()
        await session.refresh(actor)                 # expired by the rollback; the answer needs their rights
        return done, True
    sale = await service.load(session, sale_id)
    if sale.status == CANCELLED:
        raise ConflictError(f"Bill {sale.bill_no} is already cancelled.")
    await whatsapp.sending_guard(session, sale.id)                   # ERP-DEV-097: not while its invoice is being sent
    await tax_docs.import_guard(session, sale.id)                    # GST Phase 1A: reported or unclassified import
    items = _active_items(sale)
    entries = await _open_entries(session, sale)
    paid = await _paid_by_mode(session, sale)
    money_paid = money(sum((p.amount for p in paid), _ZERO))

    errors: dict[str, str] = {}
    if any(i.delivered for i in items) and not body.items_returned:
        errors["items_returned"] = ("Some items on this bill were delivered. Confirm that every delivered item is "
                                    "physically back in the shop before cancelling.")
    if sale.old_silver and not body.old_silver_returned:
        errors["old_silver_returned"] = "Confirm that the old silver taken in exchange is returned to the party."
    paid_out = _paid_out(sale)
    if paid_out > 0 and not body.payout_returned:
        errors["payout_returned"] = (f"{paid_out:,.2f} was paid out ({sale.excess_payout_mode}) for the exchange "
                                     "excess. Confirm it has been paid back before cancelling.")
    settlement = body.settlement if money_paid > 0 else None
    if money_paid > 0 and settlement is None:
        errors["settlement"] = (f"{money_paid:,.2f} was paid on this bill: choose to refund it or keep it as "
                                "credit.")
    if settlement != REFUND and body.refunds:
        errors["refunds"] = "Refund rows are entered only when the money is refunded."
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
            seen.add(r.mode)
            total += r.amount
        if money(total) != money_paid and not errors:
            errors["refunds"] = (f"The refund rows must add up to the money paid, {money_paid:,.2f}; they add up "
                                 f"to {money(total):,.2f}.")
    raise_field_errors(errors, "Cannot cancel this bill: ")

    credit_kept = money_paid if settlement == CREDIT else _ZERO
    blocked = await _blockers(session, sale, entries, credit_kept=credit_kept)
    if blocked:
        raise ConflictError("Cannot cancel this bill: " + " ".join(blocked), details={"blocked": blocked})

    today = business_today()
    issued = await tax_docs.before(session, sale, today)
    now = dt.datetime.now(dt.timezone.utc)
    cost_review = await _cost_review(session, items) if items else []
    event_no = (max((e.event_no for e in await service.events_of(session, sale.id)), default=0)) + 1
    event = SaleEvent(sale_id=sale.id, event_no=event_no, kind=EV_CANCEL, event_date=today, idempotency_key=key,
                      request_hash=req_hash, reason=body.reason, created_by=actor.id)
    session.add(event)
    await session.flush()

    # 2. Pieces back to stock: the same rows, only the status changes.
    restored = []
    for i in items:
        res = await session.execute(
            update(Product).where(Product.id == i.product_id, Product.status == service.STATUS_SOLD)
            .values(status=inventory.STATUS_IN_STOCK, updated_by=actor.id)
            .execution_options(synchronize_session=False))
        if res.rowcount != 1:
            raise ConflictError(f"{i.tag_number} is no longer sold on this bill. Nothing was cancelled.")
        i.is_active = False
        restored.append({"product_id": i.product_id, "tag": i.tag_number})
        await record_audit(session, actor_user_id=actor.id, action="returned_to_stock", entity_type="product",
                           entity_id=i.product_id, before={"status": service.STATUS_SOLD},
                           after={"status": inventory.STATUS_IN_STOCK, "bill_no": sale.bill_no, "sale_id": sale.id,
                                  "reason": body.reason})

    # 3. Ledger: reversals, then the money kept as credit.
    ledger_ids = []
    for e in entries:
        if sale.party_type == CUSTOMER:
            r = cledger.CustomerLedgerEntry(
                customer_id=e.customer_id, entry_date=today, source_type=service.SOURCE, source_id=sale.id,
                source_ref=sale.bill_no, event_id=event.id, operation=cledger.OP_CANCEL_REVERSAL,
                amount=-money(e.amount), reverses_id=e.id,
                narration=f"Reversal of \"{cledger.OPERATION_LABELS.get(e.operation, e.operation)}\" (entry #{e.id}); bill {sale.bill_no} cancelled",
                created_by=actor.id)
        else:
            r = dledger.DealerLedgerEntry(
                dealer_id=e.dealer_id, entry_date=today, source_type=service.SOURCE, source_id=sale.id,
                source_ref=sale.bill_no, operation=cledger.OP_CANCEL_REVERSAL, value=-money(e.value),
                metal=-Decimal(e.metal or 0), reverses_id=e.id,
                narration=f"Reversal of \"{cledger.OPERATION_LABELS.get(e.operation, e.operation)}\" (entry #{e.id}); bill {sale.bill_no} cancelled",
                created_by=actor.id)
        session.add(r)
        await session.flush()
        ledger_ids.append(r.id)
    if credit_kept > 0:
        narration = f"Money paid on cancelled bill {sale.bill_no} kept as credit"
        if sale.party_type == CUSTOMER:
            c = cledger.CustomerLedgerEntry(
                customer_id=sale.customer_id, entry_date=today, source_type=service.SOURCE, source_id=sale.id,
                source_ref=sale.bill_no, event_id=event.id, operation=cledger.OP_CANCEL_CREDIT, amount=credit_kept,
                narration=narration, created_by=actor.id)
        else:
            c = dledger.DealerLedgerEntry(
                dealer_id=sale.dealer_id, entry_date=today, source_type=service.SOURCE, source_id=sale.id,
                source_ref=sale.bill_no, operation=cledger.OP_CANCEL_CREDIT, value=credit_kept, metal=_ZERO,
                narration=narration, created_by=actor.id)
        session.add(c)
        await session.flush()
        ledger_ids.append(c.id)
    if settlement == REFUND:
        for r in body.refunds:
            session.add(SalePayment(sale_id=sale.id, event_id=event.id, kind=K_REFUND, mode=r.mode, amount=r.amount,
                                    reference=r.reference))

    if paid_out > 0:
        session.add(SalePayment(sale_id=sale.id, event_id=event.id, kind=K_PAID_BACK, mode=sale.excess_payout_mode,
                                amount=paid_out, reference=""))

    # 4. Old silver. The shop's own pieces go back to sold on their source lines (ERP-DEV-075).
    reversed_own = await own_product.reverse(session, sale, actor.id)
    for x in sale.old_silver:
        x.status = OS_CANCELLED

    # 5. The bill.
    before = {"status": sale.status, "payment_status": sale.payment_status, "delivery_status": sale.delivery_status,
              "amount_paid": str(sale.amount_paid), "credit_used": str(sale.credit_used),
              **({"order_advance": str(sale.order_advance)} if sale.order_id is not None else {}),
              "amount_due": str(sale.amount_due)}
    sale.status = CANCELLED
    sale.cancel_reason = body.reason
    sale.cancelled_at = now
    sale.cancelled_by = actor.id
    sale.cancel_settlement = settlement or ""
    sale.updated_by = actor.id
    event.details = {
        "previous": before, "restored": restored, "settlement": settlement or "",
        "money_paid": str(money_paid), "refunds": [{"mode": r.mode, "amount": str(r.amount)} for r in body.refunds],
        "credit_kept": str(credit_kept), "items_returned": body.items_returned,
        "old_silver_returned": body.old_silver_returned, "exchange_reversed": reversed_own,
        "payout_returned": str(paid_out) if paid_out else "",
        "ledger_entries": ledger_ids,
        "cost_review": cost_review}
    # The Product Order stays Delivered (marked "Bill cancelled"); its pieces are in normal stock.
    await billing.bill_cancelled(session, sale, actor.id, body.reason)
    await record_audit(session, actor_user_id=actor.id, action="cancel", entity_type=service.ENTITY,
                       entity_id=sale.id, before=before,
                       after={"status": CANCELLED, "bill_no": sale.bill_no, "reason": body.reason,
                              **{k: v for k, v in event.details.items() if k != "previous"}})
    await coupon_hooks.release(session, sale, event, body.reason, actor.id)     # ERP-DEV-094
    # Savings Scheme (Batch C): the Chit paid on the bill, and a scheme transfer applied from its order, go back
    # to their disbursements with the exact split stored on each use.
    returned = []
    for st, sid in _scheme_sources(sale):
        returned += await scheme.release_source(session, st, sid, reason=f"Bill {sale.bill_no} cancelled: {body.reason}",
                                                actor=actor.id, day=today)
    if returned:
        event.details = {**event.details, "scheme_returned": [{"entry": r.id, "amount": str(r.amount)} for r in returned]}
    await tax_docs.on_changed(session, issued, sale, event, actor.id, reason=body.reason)
    await session.commit()
    return sale.id, False

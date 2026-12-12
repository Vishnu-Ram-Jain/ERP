"""Edit a saved bill (owner decision 2026-12-12).

What can change: remove one or more items, re-set the bill discount, the Due Date and the
Remark. Items are never added and the party never changes (that is cancel and rebill). The
Bill No is kept. One transaction does all of it; any failure rolls everything back.

Recalculation, from the bill's own copies (nothing is re-priced):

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
from app.modules.customers import ledger as cledger
from app.modules.customers.models import Customer
from app.modules.dealer_transactions import guards
from app.modules.dealers import ledger as dledger
from app.modules.dealers.models import Dealer
from app.modules.inventory import service as inventory
from app.modules.inventory.models import Product
from app.modules.sales import pricing, service
from app.modules.sales.cancel import _active_items, _amount, _open_entries, _paid_by_mode
from app.modules.sales.models import (
    CANCELLED,
    CUSTOMER,
    D_FINAL,
    D_LINE,
    D_NONE,
    D_PERCENT,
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
from app.modules.sales.schemas import CancelPiece, EditPreview, ModeAmount, SaleEdit, SaleEditDraft
from app.rbac.models import User

_ZERO = Decimal("0")
REFUND = "refund"
CREDIT = "credit"
# The entries a bill's own figures post; re-posted by an edit. Money kept as credit by a
# cancellation or an earlier edit is not one of them.
_BILL_OPS = (cledger.OP_SALE_DUE, cledger.OP_CREDIT_USED, cledger.OP_EXCHANGE_CREDIT)


@dataclass
class Plan:
    """The bill as the edit leaves it (computed; nothing written)."""
    keep: list[SaleItem]
    removed: list[SaleItem]
    mode: str
    discount_pct: Decimal | None
    final_amount: Decimal | None
    t: pricing.Totals
    paid: Decimal                 # money still applied to the bill
    credit: Decimal               # Customer Balance still used
    due: Decimal
    status: pricing.PaymentStatus
    money_excess: Decimal         # money to refund or keep as credit
    credit_returned: Decimal
    excess_settlement: str
    payout_mode: str
    extra_payout: Decimal
    errors: dict[str, str] = field(default_factory=dict)


def _rates(sale: Sale) -> pricing.TaxRates:
    return pricing.TaxRates(cgst=Decimal(sale.cgst_rate), sgst=Decimal(sale.sgst_rate), igst=Decimal(sale.igst_rate))


def plan(sale: Sale, draft: SaleEditDraft, *, excess_settlement: str | None = None,
         excess_payout_mode: str = "") -> Plan:
    """Price the edit. Raises ``ValidationError`` (field errors) when it cannot be priced."""
    errors: dict[str, str] = {}
    items = _active_items(sale)
    by_product = {i.product_id: i for i in items}
    remove = list(dict.fromkeys(draft.remove_product_ids))
    for n, pid in enumerate(remove):
        if pid not in by_product:
            errors[f"remove_product_ids.{n}"] = f"Item #{pid} is not on this bill (or was already removed)."
    removed = [by_product[p] for p in remove if p in by_product]
    keep = [i for i in items if i.product_id not in set(remove)]
    if items and not keep:
        errors["remove_product_ids"] = ("A bill must keep at least one item. To take every item back, cancel "
                                        "the bill instead.")
    # Discount.
    mode = draft.discount_mode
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

    try:
        t = pricing.totals([Decimal(i.sale_value) for i in keep],
                           [Decimal(i.discount_amount) if mode == D_LINE else _ZERO for i in keep],
                           mode=mode, rates=_rates(sale), discount_pct=draft.discount_pct,
                           final_amount=draft.final_amount, exchange_value=Decimal(sale.exchange_value))
    except pricing.PricingError as e:
        raise ValidationError(f"Cannot edit this bill: {e}", details={"field_errors": {"discount_mode": str(e)}})

    # Money: Customer Balance comes back first, then money. What Dealer Transactions settle on
    # a dealer bill (Stage 5) stays applied: an edit below it is refused (``_blockers``).
    old_paid, old_credit = money(sale.amount_paid), money(sale.credit_used)
    settled = money(sale.dealer_settled or 0)
    credit = min(old_credit, t.net_payable)
    paid = min(old_paid, max(money(t.net_payable - credit - settled), _ZERO))
    status = pricing.payment_status(t.net_payable, money(paid + settled), credit)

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
    return Plan(keep=keep, removed=removed, mode=mode,
                discount_pct=draft.discount_pct if mode == D_PERCENT else None,
                final_amount=draft.final_amount if mode == D_FINAL else None, t=t, paid=paid, credit=credit,
                due=status.amount_due, status=status, money_excess=money(old_paid - paid),
                credit_returned=money(old_credit - credit), excess_settlement=setl, payout_mode=payout_mode,
                extra_payout=extra)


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


async def _blockers(session: AsyncSession, sale: Sale, p: Plan, entries: list, *, credit_kept: Decimal) -> list[str]:
    out: list[str] = []
    if sale.status == CANCELLED:
        return [f"Bill {sale.bill_no} is cancelled; it cannot be edited."]
    if p.removed:
        rows = (await session.execute(select(Product.id, Product.tag_number, Product.status)
                                      .where(Product.id.in_([i.product_id for i in p.removed])))).all()
        for r in rows:
            if r.status != service.STATUS_SOLD:
                out.append(f"{r.tag_number} is no longer sold ({r.status}); it cannot be taken off this bill.")
    blocker = await guards.sale_edit_blocker(session, sale, p.t.net_payable)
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


async def preview(session: AsyncSession, sale_id: int, draft: SaleEditDraft, user: User) -> EditPreview:
    sale = await service.load(session, sale_id)
    items = _active_items(sale)
    paid_modes = await _paid_by_mode(session, sale)
    base = dict(sale_id=sale.id, bill_no=sale.bill_no, discount_mode=draft.discount_mode,
                pieces=[CancelPiece(product_id=i.product_id, tag_number=i.tag_number, item_name=i.item_name,
                                    delivered=i.delivered, delivered_at=i.delivered_at) for i in items],
                old_bill_total=sale.bill_total, old_net_payable=sale.net_payable, old_amount_due=sale.amount_due,
                paid_by_mode=paid_modes, refund_modes=list(service.MONEY_MODES),
                payout_modes=list(service.PAYOUT_MODES))
    if sale.status == CANCELLED:
        return _unpriced(sale, base, [f"Bill {sale.bill_no} is cancelled; it cannot be edited."], "")
    try:
        p = plan(sale, draft, excess_settlement=EXCESS_CREDIT)
    except ValidationError as e:
        errs = (e.details or {}).get("field_errors") or {}
        return _unpriced(sale, base, [], " ".join(errs.values()) or e.message)
    entries = await _open_entries(session, sale)
    blocked = await _blockers(session, sale, p, entries, credit_kept=_ZERO)
    keep_setl = sale.exchange_excess > 0 and p.t.exchange_excess > 0
    return EditPreview(
        **base, can_edit=not blocked, blocked=blocked, removed=[i.tag_number for i in p.removed],
        removed_delivered=any(i.delivered for i in p.removed), subtotal=p.t.subtotal,
        line_discount=p.t.line_discount, bill_discount=p.t.bill_discount, taxable_value=p.t.taxable,
        cgst=p.t.cgst, sgst=p.t.sgst, igst=p.t.igst, bill_total=p.t.bill_total, exchange_value=p.t.exchange_value,
        net_payable=p.t.net_payable, exchange_excess=p.t.exchange_excess,
        max_final_amount=pricing.max_final_amount(p.t.subtotal, _rates(sale)),
        amount_paid=p.paid, credit_used=p.credit, amount_due=p.due, money_excess=p.money_excess,
        credit_returned=p.credit_returned,
        excess_settlement=sale.excess_settlement if keep_setl else "",
        excess_payout_mode=sale.excess_payout_mode if keep_setl else "",
        extra_payout=p.extra_payout if keep_setl else _ZERO)


def _unpriced(sale: Sale, base: dict, blocked: list[str], error: str) -> EditPreview:
    z = _ZERO
    return EditPreview(**base, can_edit=False, blocked=blocked, error=error, subtotal=sale.subtotal,
                       line_discount=sale.line_discount, bill_discount=sale.bill_discount,
                       taxable_value=sale.taxable_value, cgst=sale.cgst, sgst=sale.sgst, igst=sale.igst,
                       bill_total=sale.bill_total, exchange_value=sale.exchange_value, net_payable=sale.net_payable,
                       exchange_excess=sale.exchange_excess, max_final_amount=z, amount_paid=sale.amount_paid,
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
        "credit_used", "amount_due", "payment_status", "delivery_status", "due_date", "remark")}


async def edit(session: AsyncSession, sale_id: int, body: SaleEdit, actor: User, *,
               idempotency_key: str | None) -> tuple[int, bool]:
    key = service.check_key(idempotency_key)
    req_hash = service.request_hash(body)
    done = await _replay(session, key, req_hash, actor.id)
    if done is not None:
        return done, True
    sale = await service.load(session, sale_id)
    await lock_row(session, Sale, sale.id)
    await lock_row(session, Customer if sale.party_type == CUSTOMER else Dealer,
                   sale.customer_id if sale.party_type == CUSTOMER else sale.dealer_id, "updated_at")
    done = await _replay(session, key, req_hash, actor.id)          # re-checked under the locks
    if done is not None:
        await session.rollback()
        return done, True
    sale = await service.load(session, sale_id)
    if sale.status == CANCELLED:
        raise ConflictError(f"Bill {sale.bill_no} is cancelled; it cannot be edited.")

    p = plan(sale, body, excess_settlement=body.excess_settlement, excess_payout_mode=body.excess_payout_mode)
    settled_blocker = await guards.sale_edit_blocker(session, sale, p.t.net_payable)
    if settled_blocker:                       # Stage 5: before any confirmation is asked for
        raise ConflictError("Cannot edit this bill: " + settled_blocker, details={"blocked": [settled_blocker]})
    errors: dict[str, str] = {}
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
    unchanged = (not p.removed and p.mode == sale.discount_mode
                 and p.t.bill_total == money(sale.bill_total) and due_date == sale.due_date
                 and remark == (sale.remark or "")
                 and p.discount_pct == sale.discount_pct and money(p.final_amount or 0) == money(sale.final_amount or 0))
    if unchanged:
        raise ValidationError("No changes to save.")

    credit_kept = p.money_excess if settlement == CREDIT else _ZERO
    entries = await _open_entries(session, sale)
    blocked = await _blockers(session, sale, p, entries, credit_kept=credit_kept)
    if blocked:
        raise ConflictError("Cannot edit this bill: " + " ".join(blocked), details={"blocked": blocked})

    today = business_today()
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

    # The bill.
    markups = [i.markup for i in p.keep]
    known = all(m is not None for m in markups)
    t = p.t
    sale.subtotal, sale.line_discount, sale.bill_discount = t.subtotal, t.line_discount, t.bill_discount
    sale.taxable_value, sale.cgst, sale.sgst, sale.igst = t.taxable, t.cgst, t.sgst, t.igst
    sale.bill_total, sale.net_payable, sale.exchange_excess = t.bill_total, t.net_payable, t.exchange_excess
    sale.discount_mode, sale.discount_pct, sale.final_amount = p.mode, p.discount_pct, p.final_amount
    sale.purchase_value = (money(sum((Decimal(i.purchase_value) for i in p.keep), _ZERO)) if known else None)
    sale.markup = money(sum(markups, _ZERO) - t.bill_discount) if known else None
    sale.amount_paid, sale.credit_used, sale.amount_due = p.paid, p.credit, p.due
    sale.payment_status = p.status.payment_status
    sale.due_date = due_date
    sale.excess_settlement = p.excess_settlement
    sale.excess_payout_mode = p.payout_mode
    sale.delivery_status = pricing.delivery_status([i.delivered for i in p.keep])
    sale.remark = remark
    sale.updated_by = actor.id

    after = _snapshot(sale)
    event.details = {
        "removed": restored, "previous": before, "new": after, "settlement": settlement or "",
        "money_excess": str(p.money_excess), "refunds": [{"mode": r.mode, "amount": str(r.amount)} for r in body.refunds],
        "credit_kept": str(credit_kept), "credit_returned": str(p.credit_returned),
        "extra_payout": str(p.extra_payout), "items_returned": body.items_returned, "ledger_entries": ledger_ids}
    await record_audit(session, actor_user_id=actor.id, action="edit", entity_type=service.ENTITY,
                       entity_id=sale.id, before=before,
                       after={"bill_no": sale.bill_no, "reason": body.reason,
                              **{k: v for k, v in event.details.items() if k != "previous"}})
    await session.commit()
    return sale.id, False

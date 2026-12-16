"""Dealer ledger history: the Transactions tab of Dealer Details (read-only).

Every entry of ``dealer_ledger_entries`` (purchases, Dealer Transactions, dealer sale bills,
Purchase Returns), reversals and amendments included, in posting order (entry id: the order the
movements were recorded). Running balances are always taken over the complete ledger, from the
dealer master opening, whatever the type filter, search or page: a filter hides rows, never
movements. The posting date is the business date the entry was recorded; the transaction date
(``entry_date``) is the document's own date and is shown when it differs.

Purchases posted before the ledger existed (``calc_version`` NULL) never entered it: their
effect is inside the dealer master opening balance. Nothing here writes or recalculates.
"""
import datetime as dt
from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_tz
from app.common.list_query import MAX_PAGE_SIZE
from app.common.money import money
from app.core.exceptions import ValidationError
from app.modules.dealers import ledger
from app.modules.dealers.service import get_dealer

_ZERO = Decimal("0")
_WT_Q = Decimal("0.001")

SOURCE_LABELS = {
    "purchase": "Purchase",
    "dealer_txn": "Dealer Transaction",
    "sale": "Sale",
    "purchase_return": "Purchase Return",
}

# (source type, operation) -> label. Purchase and sale both use "cancel_reversal".
OPERATION_LABELS = {
    ("purchase", "post"): "Purchase posted",
    ("purchase", "amend"): "Purchase amended",
    ("purchase", "amend_reversal"): "Reversal (purchase amended)",
    ("purchase", "cancel_reversal"): "Reversal (purchase cancelled)",
    ("dealer_txn", "dt_post"): "Dealer Transaction posted",
    ("dealer_txn", "dt_amend"): "Dealer Transaction amended",
    ("dealer_txn", "dt_amend_rev"): "Reversal (Dealer Transaction amended)",
    ("dealer_txn", "dt_cancel_rev"): "Reversal (Dealer Transaction cancelled)",
    ("sale", "sale_due"): "Sale bill balance due",
    ("sale", "exchange_credit"): "Exchange credit",
    ("sale", "credit_used"): "Dealer balance used",
    ("sale", "collection"): "Payment collected",
    ("sale", "cancel_reversal"): "Reversal (bill cancelled)",
    ("sale", "cancel_credit"): "Kept as credit (bill cancelled)",
    ("sale", "edit_reversal"): "Reversal (bill edited)",
    ("sale", "edit_credit"): "Kept as credit (bill edited)",
    ("purchase_return", "pr_post"): "Return note posted",
    ("purchase_return", "pr_amend"): "Return note amended",
    ("purchase_return", "pr_amend_rev"): "Reversal (return note amended)",
    ("purchase_return", "pr_cancel_rev"): "Reversal (return note cancelled)",
}


class LedgerHistoryEntry(BaseModel):
    id: int
    posting_date: dt.date
    transaction_date: dt.date | None
    source_type: str
    source_label: str
    source_id: int
    source_ref: str
    operation: str
    operation_label: str
    amendment_no: int | None
    reverses_id: int | None
    value: Decimal
    metal: Decimal
    running_value: Decimal
    running_metal: Decimal
    narration: str
    actor_name: str
    created_at: dt.datetime


class LedgerHistory(BaseModel):
    dealer_id: int
    # Dealer master opening (Credit - Debit), before any ledger entry.
    opening_value: Decimal
    opening_metal: Decimal
    # The balance before the period (opening + every entry posted before From Date).
    brought_forward_value: Decimal
    brought_forward_metal: Decimal
    # Movements of the rows that match the filters (all pages), as positive Dr / Cr.
    debit_value: Decimal
    credit_value: Decimal
    debit_metal: Decimal
    credit_metal: Decimal
    # The balance at the end of the period (every entry posted up to To Date).
    closing_value: Decimal
    closing_metal: Decimal
    # Today's balance (opening + the whole ledger): ledger.balance().
    current_value: Decimal
    current_metal: Decimal
    total: int
    page: int
    page_size: int
    items: list[LedgerHistoryEntry]


class LedgerHistoryParams(BaseModel):
    date_from: dt.date | None = None
    date_to: dt.date | None = None
    source_type: str | None = None
    search: str | None = None
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=50, ge=1, le=MAX_PAGE_SIZE)


def _w3(v) -> Decimal:
    return Decimal(v).quantize(_WT_Q, rounding=ROUND_HALF_UP)


def posting_date(created_at: dt.datetime) -> dt.date:
    """The shop's business date of a UTC timestamp."""
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=dt.timezone.utc)
    return created_at.astimezone(business_tz()).date()


async def history(session: AsyncSession, dealer_id: int, q: LedgerHistoryParams) -> LedgerHistory:
    from app.modules.sales.service import user_names  # shared actor-name lookup

    dealer = await get_dealer(session, dealer_id)
    if q.date_from and q.date_to and q.date_from > q.date_to:
        raise ValidationError(f"From date ({q.date_from:%d-%m-%Y}) is after To date ({q.date_to:%d-%m-%Y})",
                              details={"field": "date_from"})
    if q.source_type and q.source_type not in SOURCE_LABELS:
        raise ValidationError(f"Unknown document type {q.source_type!r}.", details={"field": "source_type"})

    # One light pass over the dealer's whole ledger, in posting order: running balances,
    # brought forward, closing and the filtered rows all come from it (the complete ledger).
    E = ledger.DealerLedgerEntry
    rows = (await session.execute(
        select(E.id, E.value, E.metal, E.created_at, E.source_type, E.source_ref, E.narration)
        .where(E.dealer_id == dealer_id).order_by(E.id))).all()
    ov, om = ledger.opening_of(dealer)
    ov, om = money(ov), _w3(om)
    run_v, run_m = ov, om
    bf_v, bf_m = ov, om
    close_v, close_m = ov, om
    running: dict[int, tuple[Decimal, Decimal]] = {}
    matched: list[int] = []
    dr_v = cr_v = dr_m = cr_m = _ZERO
    needle = (q.search or "").strip().lower()
    for r in rows:
        v, m = money(r.value), _w3(r.metal)
        run_v, run_m = money(run_v + v), _w3(run_m + m)
        running[r.id] = (run_v, run_m)
        day = posting_date(r.created_at)
        if q.date_from and day < q.date_from:
            bf_v, bf_m = run_v, run_m
        if q.date_to is None or day <= q.date_to:
            close_v, close_m = run_v, run_m
        if (q.date_from and day < q.date_from) or (q.date_to and day > q.date_to):
            continue
        if q.source_type and r.source_type != q.source_type:
            continue
        if needle and needle not in (r.source_ref or "").lower() and needle not in (r.narration or "").lower():
            continue
        matched.append(r.id)
        if v < 0:
            dr_v -= v
        else:
            cr_v += v
        if m < 0:
            dr_m -= m
        else:
            cr_m += m
    if q.date_from is None:
        bf_v, bf_m = ov, om

    start = (q.page - 1) * q.page_size
    page_ids = matched[start:start + q.page_size]
    items: list[LedgerHistoryEntry] = []
    if page_ids:
        entries = (await session.execute(select(E).where(E.id.in_(page_ids)).order_by(E.id))).scalars().all()
        names = await user_names(session, {e.created_by for e in entries})
        for e in entries:
            rv, rm = running[e.id]
            items.append(LedgerHistoryEntry(
                id=e.id, posting_date=posting_date(e.created_at), transaction_date=e.entry_date,
                source_type=e.source_type, source_label=SOURCE_LABELS.get(e.source_type, e.source_type),
                source_id=e.source_id, source_ref=e.source_ref or "", operation=e.operation,
                operation_label=OPERATION_LABELS.get((e.source_type, e.operation), e.operation),
                amendment_no=e.amendment_no, reverses_id=e.reverses_id,
                value=money(e.value), metal=_w3(e.metal), running_value=rv, running_metal=rm,
                narration=e.narration or "", actor_name=names.get(e.created_by, ""), created_at=e.created_at))

    current = await ledger.balance(session, dealer)
    return LedgerHistory(
        dealer_id=dealer_id, opening_value=ov, opening_metal=om,
        brought_forward_value=bf_v, brought_forward_metal=bf_m,
        debit_value=money(dr_v), credit_value=money(cr_v), debit_metal=_w3(dr_m), credit_metal=_w3(cr_m),
        closing_value=close_v, closing_metal=close_m,
        current_value=money(current.value), current_metal=_w3(current.metal),
        total=len(matched), page=q.page, page_size=q.page_size, items=items)

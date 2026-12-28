"""Dealer ledger history: the Transactions tab of Dealer Details (read-only).

Every entry of ``dealer_ledger_entries`` (purchases, Dealer Transactions, dealer sale bills,
Purchase Returns), reversals and amendments included, in posting order (entry id: the order the
movements were recorded). Running balances are always taken over the complete ledger, from the
dealer master opening, whatever the type filter, search or page: a filter hides rows, never
movements. The posting date is the business date the entry was recorded; the transaction date
(``entry_date``) is the document's own date and is shown when it differs.

Information rows (owner 2026-12-17): the dealer's purchases that never posted to the ledger
(Cash and Carry, paid at purchase; historical purchases from before the ledger, whose effect is
inside the opening balance; and such purchases later cancelled) are listed at their posting time
with "no balance effect". They carry no Dr / Cr, never change a running balance, a total, the
brought forward, the closing or the Current Balance, and nothing is posted for them. Nothing here
writes or recalculates.
"""
import datetime as dt
from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_tz
from app.common.list_query import MAX_PAGE_SIZE, SortParams, sort_items
from app.common.money import money
from app.core.exceptions import ValidationError
from app.modules.branches import service as branches
from app.modules.dealers import ledger
from app.modules.dealers.service import get_dealer
from app.modules.purchases.models import STATUS_CANCELLED, STATUS_POSTED, Purchase, PurchasePayment

_ZERO = Decimal("0")
_WT_Q = Decimal("0.001")
_W0 = Decimal("0.000")
_M0 = Decimal("0.00")
LEDGER = "ledger"
INFO = "info"
CASH_AND_CARRY = "Cash and Carry"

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
    ("dealer_txn", "dt_gst"): "GST on silver",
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
    ("purchase_return", "pr_note"): "GST of the dealer's credit note",
    ("purchase_return", "pr_note_rev"): "Reversal (credit note cancelled)",
}


class LedgerHistoryEntry(BaseModel):
    key: str                      # "L<entry id>" or "P<purchase id>" (information row)
    kind: str                     # ledger | info
    id: int | None                # ledger entry id; None for an information row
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
    # Information rows only: the purchase's Net Payable and the money paid at purchase.
    info_amount: Decimal | None = None
    info_paid: Decimal | None = None
    branch_name: str = ""          # with several branches
    can_open: bool = True          # its document is of a branch of the person


class LedgerHistory(BaseModel):
    dealer_id: int
    # Dealer master opening (Credit - Debit), before any ledger entry.
    opening_value: Decimal
    opening_metal: Decimal
    # The balance before the period (opening + every entry posted before From Date).
    brought_forward_value: Decimal
    brought_forward_metal: Decimal
    # Movements of the ledger rows that match the filters (all pages), as positive Dr / Cr.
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
    # Header sort (owner 2026-12-20). Only the order of the rows changes: running balances, brought
    # forward, closing and totals are computed in posting order first and never from the sorted view.
    sort_by: str | None = Field(default=None, max_length=40)
    sort_dir: str = Field(default="asc", pattern="^(asc|desc)$")


def _w3(v) -> Decimal:
    return Decimal(v).quantize(_WT_Q, rounding=ROUND_HALF_UP)


def posting_date(created_at: dt.datetime) -> dt.date:
    """The shop's business date of a UTC timestamp."""
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=dt.timezone.utc)
    return created_at.astimezone(business_tz()).date()


def _aware(ts: dt.datetime) -> dt.datetime:
    return ts if ts.tzinfo else ts.replace(tzinfo=dt.timezone.utc)


def info_label(business_model: str, calc_version: int | None, status: str) -> str:
    if calc_version is None:
        label = "Historical purchase (before ledger tracking; inside the opening balance)"
    elif business_model == CASH_AND_CARRY:
        label = "Cash and Carry purchase (paid at purchase)"
    else:
        label = "Purchase with no ledger posting"
    return f"Cancelled · {label}" if status == STATUS_CANCELLED else label


async def _unposted_purchases(session: AsyncSession, dealer_id: int):
    """The dealer's posted or cancelled purchases with no ledger entry for this dealer."""
    E = ledger.DealerLedgerEntry
    posted = select(E.source_id).where(E.dealer_id == dealer_id, E.source_type == ledger.SOURCE_PURCHASE)
    return (await session.execute(
        select(Purchase.id, Purchase.receipt_no, Purchase.status, Purchase.business_model, Purchase.calc_version,
               Purchase.pay_amount, Purchase.transaction_date, Purchase.posted_at, Purchase.created_at,
               Purchase.posted_by, Purchase.branch_id)
        .where(Purchase.dealer_id == dealer_id, Purchase.is_deleted.is_(False),
               Purchase.status.in_((STATUS_POSTED, STATUS_CANCELLED)), Purchase.id.not_in(posted))
        .order_by(Purchase.id))).all()


async def _sorted(session: AsyncSession, keys: list[str], light: dict, running: dict, sort: SortParams) -> list[str]:
    """The matching entries in the order of a header sort; ``keys`` arrive in posting order (the tie-break)."""
    from app.modules.sales.service import user_names  # shared actor-name lookup
    names = await user_names(session, {light[k][8] for k in keys}) if sort.sort_by == "actor_name" else {}

    def part(i: int, sign: int):
        """Dr (sign -1) or Cr (+1) side of a value (i=5) or metal (i=6); the other side is empty."""
        return lambda k: (light[k][i] * sign) if light[k][i] * sign > 0 else None
    return sort_items(keys, sort, {
        "posting_date": lambda k: light[k][0], "transaction_date": lambda k: light[k][1],
        "type": lambda k: SOURCE_LABELS.get(light[k][2], light[k][2]), "doc": lambda k: light[k][3],
        "entry": lambda k: light[k][4], "dr_value": part(5, -1), "cr_value": part(5, 1), "dr_metal": part(6, -1),
        "cr_metal": part(6, 1), "running_value": lambda k: running[k][0], "running_metal": lambda k: running[k][1],
        "narration": lambda k: light[k][7], "actor_name": lambda k: names.get(light[k][8], "")})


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
        select(E.id, E.value, E.metal, E.created_at, E.source_type, E.source_ref, E.narration, E.entry_date,
               E.operation, E.created_by)
        .where(E.dealer_id == dealer_id).order_by(E.id))).all()
    light: dict[str, tuple] = {}         # key -> (posting time, txn date, type, ref, entry, value, metal, narration, actor)
    infos = sorted(await _unposted_purchases(session, dealer_id),
                   key=lambda p: (_aware(p.posted_at or p.created_at), p.id))
    ov, om = ledger.opening_of(dealer)
    ov, om = money(ov), _w3(om)
    run_v, run_m = ov, om
    bf_v, bf_m = ov, om
    close_v, close_m = ov, om
    running: dict[str, tuple[Decimal, Decimal]] = {}
    matched: list[str] = []
    dr_v = cr_v = dr_m = cr_m = _ZERO
    needle = (q.search or "").strip().lower()

    def in_period(day: dt.date) -> bool:
        return not ((q.date_from and day < q.date_from) or (q.date_to and day > q.date_to))

    def wanted(source_type: str, ref: str, narration: str) -> bool:
        if q.source_type and source_type != q.source_type:
            return False
        return not needle or needle in (ref or "").lower() or needle in (narration or "").lower()

    def emit_infos(before: dt.datetime | None) -> None:
        """Information rows posted before ``before`` (all that remain when None)."""
        while infos and (before is None or _aware(infos[0].posted_at or infos[0].created_at) < _aware(before)):
            p = infos.pop(0)
            key = f"P{p.id}"
            running[key] = (run_v, run_m)
            label = info_label(p.business_model, p.calc_version, p.status)
            if in_period(posting_date(p.posted_at or p.created_at)) and wanted("purchase", p.receipt_no or "", label):
                matched.append(key)
            info_rows[key] = (p, label)
            light[key] = (_aware(p.posted_at or p.created_at), p.transaction_date, "purchase", p.receipt_no or "",
                          label, _ZERO, _ZERO, "No balance effect", p.posted_by)

    info_rows: dict[str, tuple] = {}
    for r in rows:
        emit_infos(r.created_at)
        v, m = money(r.value), _w3(r.metal)
        run_v, run_m = money(run_v + v), _w3(run_m + m)
        key = f"L{r.id}"
        running[key] = (run_v, run_m)
        light[key] = (_aware(r.created_at), r.entry_date, r.source_type, r.source_ref or "",
                      OPERATION_LABELS.get((r.source_type, r.operation), r.operation), v, m, r.narration or "",
                      r.created_by)
        day = posting_date(r.created_at)
        if q.date_from and day < q.date_from:
            bf_v, bf_m = run_v, run_m
        if q.date_to is None or day <= q.date_to:
            close_v, close_m = run_v, run_m
        if not in_period(day) or not wanted(r.source_type, r.source_ref, r.narration):
            continue
        matched.append(key)
        if v < 0:
            dr_v -= v
        else:
            cr_v += v
        if m < 0:
            dr_m -= m
        else:
            cr_m += m
    emit_infos(None)
    if q.date_from is None:
        bf_v, bf_m = ov, om

    if q.sort_by:
        matched = await _sorted(session, matched, light, running, SortParams(sort_by=q.sort_by, sort_dir=q.sort_dir))
    start = (q.page - 1) * q.page_size
    page_keys = matched[start:start + q.page_size]
    ledger_ids = [int(k[1:]) for k in page_keys if k[0] == "L"]
    info_ids = [int(k[1:]) for k in page_keys if k[0] == "P"]
    entries = {e.id: e for e in (await session.execute(
        select(E).where(E.id.in_(ledger_ids)))).scalars()} if ledger_ids else {}
    paid: dict[int, Decimal] = {}
    if info_ids:
        paid = dict((await session.execute(
            select(PurchasePayment.purchase_id, func.coalesce(func.sum(PurchasePayment.amount), 0))
            .where(PurchasePayment.purchase_id.in_(info_ids), PurchasePayment.is_deleted.is_(False))
            .group_by(PurchasePayment.purchase_id))).all())
    actors = {e.created_by for e in entries.values()} | {info_rows[f"P{i}"][0].posted_by for i in info_ids}
    names = await user_names(session, actors)

    items: list[LedgerHistoryEntry] = []
    places, own = await branches.names(session), await branches.own(session)
    for key in page_keys:
        rv, rm = running[key]
        if key[0] == "L":
            e = entries[int(key[1:])]
            items.append(LedgerHistoryEntry(
                key=key, kind=LEDGER, id=e.id, posting_date=posting_date(e.created_at), transaction_date=e.entry_date,
                source_type=e.source_type, source_label=SOURCE_LABELS.get(e.source_type, e.source_type),
                source_id=e.source_id, source_ref=e.source_ref or "", operation=e.operation,
                operation_label=OPERATION_LABELS.get((e.source_type, e.operation), e.operation),
                amendment_no=e.amendment_no, reverses_id=e.reverses_id,
                value=money(e.value), metal=_w3(e.metal), running_value=rv, running_metal=rm,
                narration=e.narration or "", actor_name=names.get(e.created_by, ""), created_at=e.created_at,
                branch_name=places.get(e.branch_id, ""), can_open=e.branch_id in own))
            continue
        p, label = info_rows[key]
        ts = p.posted_at or p.created_at
        items.append(LedgerHistoryEntry(
            key=key, kind=INFO, id=None, posting_date=posting_date(ts), transaction_date=p.transaction_date,
            source_type="purchase", source_label="Purchase", source_id=p.id, source_ref=p.receipt_no or "",
            operation="info", operation_label=label, amendment_no=None, reverses_id=None,
            value=_M0, metal=_W0, running_value=rv, running_metal=rm,
            narration="No balance effect", actor_name=names.get(p.posted_by, ""), created_at=ts,
            info_amount=money(p.pay_amount or 0), info_paid=money(paid.get(p.id, 0)),
            branch_name=places.get(p.branch_id, ""), can_open=p.branch_id in own))

    current = await ledger.balance(session, dealer)
    return LedgerHistory(
        dealer_id=dealer_id, opening_value=ov, opening_metal=om,
        brought_forward_value=bf_v, brought_forward_metal=bf_m,
        debit_value=money(dr_v), credit_value=money(cr_v), debit_metal=_w3(dr_m), credit_metal=_w3(cr_m),
        closing_value=close_v, closing_metal=close_m,
        current_value=money(current.value), current_metal=_w3(current.metal),
        total=len(matched), page=q.page, page_size=q.page_size, items=items)


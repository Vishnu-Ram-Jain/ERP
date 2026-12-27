"""Dealer Transactions (ERP-DEV-034): settle a dealer's opening balance and posted Credit
purchases with money and/or metal, in either direction, and post it to the dealer ledger.
Stage 5 (ERP-DEV-042, owner 2026-12-12): a Receive also settles the amount due on the
dealer's active sale bills (``sale_bills.py``).
Purchase Return (owner 2026-12-16): a Receive also settles what an active Purchase Return Note
leaves owed by the dealer (``purchase_returns.service.refresh_settled``); a purchase row shows
what active returns took off it (``returned``), so its remaining amount is never counted twice.

Owner rules (2026-12-09; design: docs/proposals/DEALER_TRANSACTIONS_DESIGN.md)
------------------------------------------------------------------------------
* A transaction is a Pay (the shop pays money / gives metal; settles Credit balances) or a
  Receive (the shop receives; settles Debit balances), chosen by the user (D-C, D8). The
  payment mode never decides the direction.
* Each allocation settles part of one row: the opening balance or one posted Credit
  purchase. Per row, value (Rs) and metal (pure g) are settled separately, each with money
  or with metal. Partial and full settlement; never more than is outstanding, never an
  advance, never across sides.
* Conversion rate R (Rs per ledger gram; D-B: today's 99.9 rate applied as it is,
  editable, > 0, stored and never recalculated): metal settled with money costs
  round2(g x R); value settled with metal costs round3(Rs / R) of pure metal.
* An Adjust (set-off, GST Phase 2, owner decision 4) settles Credit rows against Debit rows of
  the same dealer: equal rupees and equal grams on both sides, no money, no metal, no
  conversion. The dealer's total stays the same.
* The money rows (existing payment modes, one per mode, reference <= 60) add up exactly
  to the money that changes hands; the metal rows' pure weight (gross x purity / 100,
  3 dp) adds up exactly to the metal that changes hands.
* No TDS at settlement (D9): TDS is deducted on the purchase only.
* Every allocation posts one append-only ledger entry (source "dealer_txn"). An edit
  appends reversals of the open entries plus new entries (a new version); a cancellation
  appends reversals. History is never rewritten.

Concurrency: every write locks the purchases it touches (ascending id), then the sale bills
(ascending id), then the Purchase Return Notes (ascending id), then the branch (numbering,
create only), then the dealer — the order used
by purchases and by bill edits / cancellations (bill, then party) — and re-reads
and re-validates the outstanding amounts under those locks. A create needs an
Idempotency-Key; an edit or cancel names the version it changes.
"""
import datetime as dt
import hashlib
import json
import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.audit.models import AuditLog
from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.list_query import ListParams, apply_list_query, ilike, paginate, user_name_of
from app.common.locking import lock_row
from app.common.money import money
from app.common.references import raise_field_errors
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.branches.models import Branch
from app.modules.dealer_transactions import guards, sale_bills
from app.modules.dealer_transactions.models import (
    ACTIVE,
    ADJUST,
    CANCELLED,
    CREDIT_SIDE,
    DEBIT_SIDE,
    METAL,
    METAL_GST,
    MONEY,
    OPENING,
    PAY,
    PURCHASE,
    PURCHASE_RETURN,
    RECEIVE,
    SALE,
    SALE_CREDIT,
    DealerTransaction,
    DealerTransactionAllocation,
    DealerTransactionExchange,
)
from app.modules.dealer_transactions.schemas import (
    AllocationOut,
    DealerOutstanding,
    DealerTxnAmend,
    DealerTxnCancel,
    DealerTxnCreate,
    DealerTxnDetail,
    DealerTxnListRow,
    DealerTxnSummary,
    ExchangeOut,
    GstOut,
    GstPreview,
    HistoryOut,
    OutstandingRow,
    SupplierInvoice,
    VersionOut,
)
from app.modules.dealers import ledger
from app.modules.dealers.models import Dealer
from app.modules.gst import metal as metal_gst
from app.modules.gst.dealer_models import DealerTransactionGst
from app.modules.metal_rates.models import DailyRate, Purity
from app.modules.metal_rates.service import BASE_PURITY
from app.modules.metal_stock import service as metal_stock
from app.modules.purchase_returns import queries as pr_queries
from app.modules.purchase_returns.models import ACTIVE as PR_ACTIVE
from app.modules.purchase_returns.models import PurchaseReturn
from app.modules.purchases import receipts
from app.modules.purchases.models import Purchase
from app.modules.purchases.pricing import PAYMENT_MODES
from app.modules.sales.models import DEALER as SALE_DEALER
from app.modules.sales.models import CANCELLED as SALE_CANCELLED
from app.modules.sales.models import Sale
from app.rbac.models import User

SOURCE = "dealer_txn"
OP_POST = "dt_post"
OP_AMEND = "dt_amend"
OP_AMEND_REVERSAL = "dt_amend_rev"
OP_CANCEL_REVERSAL = "dt_cancel_rev"
PREFIX = "DT"   # D-A: DT + FY + dealer code + one shop-wide counter per FY, e.g. DT2627AMA0001
ENTITY = "dealer_transaction"
OPENING_REF = "Opening Balance"
_SALE_SOURCE = "sale"     # dealer-ledger source of a sale bill (app.modules.sales.service.SOURCE)

_WT_Q = Decimal("0.001")
_ZERO = Decimal("0")
A = DealerTransactionAllocation
X = DealerTransactionExchange
T = DealerTransaction


def _w(v) -> Decimal:
    return Decimal(v or 0).quantize(_WT_Q, rounding=ROUND_HALF_UP)


def _cr(v: Decimal, metal: bool = False) -> str:
    side = "Cr" if v > 0 else "Dr" if v < 0 else ""
    return (f"{abs(v):,.3f} g" if metal else f"{abs(v):,.2f}") + (f" {side}" if side else "")


# ------------------------------------------------------------------ numbering
def year_prefix(day: dt.date) -> str:
    return f"{PREFIX}{receipts.fy_code(day)}"


async def _next_txn_no(session: AsyncSession, day: dt.date, short_code: str | None) -> str:
    """The caller holds the branch lock, so the highest counter cannot change underneath it;
    ``txn_no`` is unique as well."""
    prefix = year_prefix(day)
    rows = (await session.execute(select(T.txn_no).where(T.txn_no.like(f"{prefix}%")))).scalars().all()
    counters = [c for c in (receipts.counter_of(no, prefix) for no in rows) if c is not None]
    return f"{prefix}{receipts.dealer_code(short_code)}{max(counters, default=0) + 1:0{receipts.COUNTER_MIN_DIGITS}d}"


# ------------------------------------------------------------------ outstanding
async def today_rate(session: AsyncSession, day: dt.date) -> Decimal | None:
    """The 99.9 rate of ``day`` (the default conversion rate), or None when not set."""
    return (await session.execute(
        select(DailyRate.rate_per_gram).join(Purity, DailyRate.purity_id == Purity.id)
        .where(DailyRate.rate_date == day, Purity.value == BASE_PURITY, Purity.is_deleted.is_(False))
        .order_by(Purity.product_type_id, Purity.id).limit(1))).scalar_one_or_none()


@dataclass
class Row:
    target: str
    purchase_id: int | None
    ref: str
    date: dt.date | None
    adjust: str
    original: tuple[Decimal, Decimal]
    settled: tuple[Decimal, Decimal]
    sale_id: int | None = None
    due_date: dt.date | None = None
    net_payable: Decimal | None = None     # sale bills: Net Payable (exchange already taken off)
    paid: Decimal | None = None            # sale bills: money paid at the counter, net of refunds
    purchase_return_id: int | None = None
    gst_txn_id: int | None = None          # the silver entry whose GST is still open (GST Phase 1B)
    # Purchases: what active Purchase Returns took off it (signed movement, toward zero).
    returned: tuple[Decimal, Decimal] = (_ZERO, _ZERO)

    @property
    def remaining(self) -> tuple[Decimal, Decimal]:
        return (money(self.original[0] + self.settled[0] + self.returned[0]),
                _w(self.original[1] + self.settled[1] + self.returned[1]))


async def _dealer(session: AsyncSession, dealer_id: int) -> Dealer:
    d = (await session.execute(select(Dealer).where(Dealer.id == dealer_id, Dealer.is_deleted.is_(False))
                               .execution_options(populate_existing=True))).scalar_one_or_none()
    if d is None:
        raise NotFoundError("Dealer not found")
    return d


async def rows_of(session: AsyncSession, dealer: Dealer, *, exclude_txn_id: int | None = None,
                  exclude_return_id: int | None = None) -> dict:
    """Every liability of the dealer, keyed ("opening", None) / ("purchase", id) / ("sale",
    id) / ("purchase_return", id): its original amount (the opening balance; a purchase's open
    ledger entries; a sale bill's amount due before settlements, as a Debit; what a Purchase
    Return Note leaves owed, as a Debit; ("sale_credit", id): credit a dealer sale bill left
    the dealer, as a Credit), what active settlements moved, what active Purchase
    Returns took off a purchase, and what remains. Computed from the authoritative records.
    ``exclude_return_id``: as if that return did not exist (its own edit)."""
    where = [T.dealer_id == dealer.id]
    if exclude_txn_id is not None:
        where.append(T.id != exclude_txn_id)
    moves = await guards.moves(session, *where)
    applied = await pr_queries.applied_for_dealer(session, dealer.id, exclude_return_id=exclude_return_id)
    zero = (_ZERO, _ZERO)
    out = {(OPENING, None): Row(OPENING, None, OPENING_REF, None, "", ledger.opening_of(dealer),
                                moves.get((OPENING, None), zero))}
    sums = (await session.execute(
        select(ledger.DealerLedgerEntry.source_id,
               func.coalesce(func.sum(ledger.DealerLedgerEntry.value), 0),
               func.coalesce(func.sum(ledger.DealerLedgerEntry.metal), 0))
        .where(ledger.DealerLedgerEntry.source_type == ledger.SOURCE_PURCHASE,
               ledger.DealerLedgerEntry.dealer_id == dealer.id)
        .group_by(ledger.DealerLedgerEntry.source_id))).all()
    ids = {pid for pid, _, _ in sums} | {pid for (t, pid) in moves if t == PURCHASE} | set(applied)
    # Only the columns a row shows: loading whole Purchase objects also loaded their joined
    # dealer, product type, taxes and every purchase line (ERP-DEV-062).
    purchases = {p.id: p for p in (await session.execute(
        select(Purchase.id, Purchase.receipt_no, Purchase.transaction_date, Purchase.txn_adjust_type)
        .where(Purchase.id.in_(ids)))).all()} if ids else {}
    by_id = {pid: (money(v), _w(m)) for pid, v, m in sums}
    for pid in sorted(ids):
        p = purchases.get(pid)
        av, am = applied.get(pid, zero)
        out[(PURCHASE, pid)] = Row(PURCHASE, pid, (p.receipt_no if p else None) or f"#{pid}",
                                   p.transaction_date if p else None, p.txn_adjust_type if p else "",
                                   by_id.get(pid, zero), moves.get((PURCHASE, pid), zero),
                                   returned=(money(-av), _w(-am)))
    # Stage 5: the dealer's active sale bills with an amount due before settlements.
    settled_ids = [sid for (t, sid) in moves if t == SALE]
    sales = (await session.execute(
        select(Sale).where(Sale.party_type == SALE_DEALER, Sale.dealer_id == dealer.id, Sale.is_deleted.is_(False),
                           Sale.status != SALE_CANCELLED,
                           or_(Sale.amount_due > 0, Sale.dealer_settled > 0, Sale.id.in_(settled_ids or [0])))
        .execution_options(populate_existing=True))).unique().scalars().all()
    for sale in sorted(sales, key=lambda x: x.id):
        if sale_bills.due_before_settlements(sale) <= 0 and (SALE, sale.id) not in moves:
            continue
        out[(SALE, sale.id)] = Row(SALE, None, sale.bill_no, sale.bill_date, "",
                                   (-sale_bills.due_before_settlements(sale), _ZERO),
                                   moves.get((SALE, sale.id), zero), sale_id=sale.id, due_date=sale.due_date,
                                   net_payable=money(sale.net_payable), paid=money(sale.amount_paid))
    # Purchase Return Notes: what each active note leaves owed by the dealer (a Debit).
    settled_returns = [rid for (t, rid) in moves if t == PURCHASE_RETURN]
    notes = (await session.execute(
        select(PurchaseReturn.id, PurchaseReturn.return_no, PurchaseReturn.return_date, PurchaseReturn.due_value,
               PurchaseReturn.due_metal)
        .where(PurchaseReturn.dealer_id == dealer.id, PurchaseReturn.is_deleted.is_(False),
               PurchaseReturn.status == PR_ACTIVE,
               or_(PurchaseReturn.due_value > 0, PurchaseReturn.due_metal > 0,
                   PurchaseReturn.id.in_(settled_returns or [0]))))).all()
    for rid, no, day, due_v, due_m in sorted(notes):
        if rid == exclude_return_id:
            continue
        out[(PURCHASE_RETURN, rid)] = Row(PURCHASE_RETURN, None, no, day, "", (money(-due_v), _w(-due_m)),
                                          moves.get((PURCHASE_RETURN, rid), zero), purchase_return_id=rid)
    # Credit a sale bill left the dealer (owner 2026-12-19): money kept as credit when the bill
    # was cancelled, or an exchange excess kept as credit. It is what the bill's own ledger
    # entries leave beyond the bill's open item above (an active bill: minus its amount due
    # before settlements; a cancelled bill: nothing).
    for sale_id, (bill_no, day, credit) in (await bill_credits(session, dealer.id)).items():
        mv = moves.get((SALE_CREDIT, sale_id), zero)
        if credit <= 0 and mv == zero:
            continue
        out[(SALE_CREDIT, sale_id)] = Row(SALE_CREDIT, None, f"Credit from bill {bill_no}", day, "",
                                          (money(max(credit, _ZERO)), _w(0)), (money(mv[0]), _w(mv[1])),
                                          sale_id=sale_id)
    # GST on silver that was more than the money open on the rows it settled (GST Phase 1B).
    settled_gst = {tid for (t, tid) in moves if t == METAL_GST}
    for tid, (value, name, day) in (await metal_gst.open_items(session, dealer.id, settled_gst,
                                                               exclude_txn_id=exclude_txn_id)).items():
        out[(METAL_GST, tid)] = Row(METAL_GST, None, name, day, "", (money(value), _w(0)),
                                    moves.get((METAL_GST, tid), zero), gst_txn_id=tid)
    return out


async def bill_credits(session: AsyncSession, dealer_id: int) -> dict[int, tuple]:
    """{sale_id: (bill_no, bill_date, credit)}: what each of the dealer's sale bills posted to
    the dealer ledger beyond its open item. Positive = the shop owes the dealer."""
    E = ledger.DealerLedgerEntry
    stmt = (select(Sale.id, Sale.bill_no, Sale.bill_date, Sale.status, Sale.net_payable, Sale.amount_paid,
                   Sale.credit_used, func.coalesce(func.sum(E.value), 0))
            .join(E, (E.source_type == _SALE_SOURCE) & (E.source_id == Sale.id) & (E.dealer_id == dealer_id))
            .where(Sale.party_type == SALE_DEALER, Sale.dealer_id == dealer_id, Sale.is_deleted.is_(False))
            .group_by(Sale.id, Sale.bill_no, Sale.bill_date, Sale.status, Sale.net_payable, Sale.amount_paid,
                      Sale.credit_used))
    out = {}
    for sid, no, day, status, net, paid, used, posted in (await session.execute(stmt)).all():
        due = _ZERO if status == SALE_CANCELLED else money(Decimal(net) - Decimal(paid) - Decimal(used))
        out[sid] = (no, day, money(Decimal(posted) + due))
    return out


def _ordered(rows: dict) -> list[Row]:
    """Oldest first: the opening balance, then purchases, then sale bills, each by date, then
    id (deterministic)."""
    order = {OPENING: 0, PURCHASE: 1, SALE: 2, SALE_CREDIT: 3, PURCHASE_RETURN: 4, METAL_GST: 5}
    return sorted(rows.values(), key=lambda r: (order.get(r.target, 6), r.date or dt.date.min,
                                                r.purchase_id or r.sale_id or r.purchase_return_id or r.gst_txn_id or 0))


async def outstanding(session: AsyncSession, dealer_id: int, *, exclude_txn_id: int | None = None) -> DealerOutstanding:
    dealer = await _dealer(session, dealer_id)
    rows = await rows_of(session, dealer, exclude_txn_id=exclude_txn_id)
    bal = await ledger.balance(session, dealer)
    today = business_today()
    shown = [OutstandingRow(
        target=r.target, purchase_id=r.purchase_id, sale_id=r.sale_id, purchase_return_id=r.purchase_return_id,
        gst_txn_id=r.gst_txn_id, ref=r.ref, date=r.date,
        txn_adjust_type=r.adjust, due_date=r.due_date, net_payable=r.net_payable, paid=r.paid,
        original_value=r.original[0], original_metal=r.original[1], settled_value=r.settled[0],
        settled_metal=r.settled[1], returned_value=r.returned[0], returned_metal=r.returned[1],
        remaining_value=r.remaining[0], remaining_metal=r.remaining[1],
    ) for r in _ordered(rows) if r.remaining != (_ZERO, _ZERO)]
    return DealerOutstanding(
        dealer_id=dealer.id, dealer_name=dealer.name, short_code=dealer.short_code or "",
        contact_number=dealer.contact_number or "", balance_value=bal.value, balance_metal=_w(bal.metal),
        opening_value=bal.opening_value, opening_metal=_w(bal.opening_metal), rows=shown,
        today_rate=await today_rate(session, today), today_rate_date=today)


# ------------------------------------------------------------------ validation
@dataclass
class Plan:
    """A validated transaction version, ready to write."""
    rate: Decimal | None
    allocations: list[dict] = field(default_factory=list)   # with "ref" and signed "move"
    payments: list[dict] = field(default_factory=list)
    metals: list[dict] = field(default_factory=list)
    money_total: Decimal = _ZERO
    metal_total: Decimal = _ZERO


async def plan(session: AsyncSession, dealer: Dealer, direction: str, body, *,
               exclude_txn_id: int | None = None) -> Plan:
    """Validate one version of a transaction against the dealer's outstanding rows
    (re-read by the caller under the locks). Raises one 422 with every problem."""
    rows = await rows_of(session, dealer, exclude_txn_id=exclude_txn_id)
    errors: dict[str, str] = {}
    if direction == ADJUST:
        return _plan_adjust(rows, body)
    sign = guards.sign_of(direction)
    side = "Cr" if direction == PAY else "Dr"
    # ERP-DEV-076: each converting row converts at its own Silver Rate; a row without one uses
    # the transaction's rate (default: the day's 99.9 rate on a pure gram).
    converting = [a for a in body.allocations if a.value_by_metal > 0 or a.metal_by_money > 0]
    converts = bool(converting)
    rate = body.conversion_rate
    if converts and rate is None:
        rate = await today_rate(session, body.txn_date or business_today())
        if rate is None:
            rate = next((a.conversion_rate for a in converting if a.conversion_rate is not None), None)
            if any(a.conversion_rate is None for a in converting):
                errors["conversion_rate"] = ("Enter a conversion rate: there is no 99.9 rate for this date, and part "
                                             "of this settlement converts between money and metal.")
    out = Plan(rate=money(rate) if rate is not None else None)
    seen = set()
    money_due, metal_due = _ZERO, _ZERO
    for i, a in enumerate(body.allocations):
        key = (a.target, guards.source_id(a.target, a.purchase_id, a.sale_id, a.purchase_return_id, a.gst_txn_id))
        name = f"allocations.{i}"
        if a.target == PURCHASE and not a.purchase_id:
            errors[name] = "Choose the purchase this amount settles."
            continue
        if a.target == SALE and not a.sale_id:
            errors[name] = "Choose the sale bill this amount settles."
            continue
        if a.target == SALE and direction == PAY:
            errors[name] = "A sale bill is money the dealer owes the shop: settle it with a Receive transaction."
            continue
        if a.target == SALE_CREDIT and not a.sale_id:
            errors[name] = "Choose the sale bill whose credit this amount settles."
            continue
        if a.target == SALE_CREDIT and direction != PAY:
            errors[name] = ("Credit from a sale bill is what the shop owes the dealer: settle it with a Pay "
                            "transaction.")
            continue
        if a.target == PURCHASE_RETURN and not a.purchase_return_id:
            errors[name] = "Choose the Purchase Return Note this amount settles."
            continue
        if a.target == PURCHASE_RETURN and direction == PAY:
            errors[name] = ("A Purchase Return Note is what the dealer owes the shop: settle it with a Receive "
                            "transaction.")
            continue
        if a.target == METAL_GST and not a.gst_txn_id:
            errors[name] = "Choose the silver entry whose GST this amount settles."
            continue
        if a.target == METAL_GST and a.value_by_metal > 0:
            errors[name] = "GST on silver is settled with money, not with silver."
            continue
        if key in seen:
            errors[name] = "Each row can be settled only once per transaction."
            continue
        seen.add(key)
        row = rows.get(key)
        if row is None or (row.remaining == (_ZERO, _ZERO)):
            if a.target == SALE:
                errors[name] = await _sale_problem(session, dealer, a.sale_id)
            elif a.target == SALE_CREDIT:
                errors[name] = await _credit_problem(session, dealer, a.sale_id)
            elif a.target == PURCHASE_RETURN:
                errors[name] = await _return_problem(session, dealer, a.purchase_return_id)
            elif a.target == METAL_GST:
                errors[name] = "No GST on silver is open here for this dealer."
            else:
                errors[name] = ("This purchase has nothing outstanding with this dealer. Only posted Credit "
                                "purchases with an outstanding balance can be settled.") if a.target == PURCHASE \
                    else "The opening balance of this dealer has nothing outstanding."
            continue
        value = money(a.value_by_money + a.value_by_metal)
        metal = _w(a.metal_by_metal + a.metal_by_money)
        if value == 0 and metal == 0:
            errors[name] = f"{row.ref}: enter an amount to settle."
            continue
        rem_v, rem_m = row.remaining
        for amount, rem, is_metal, label in ((value, rem_v, False, "value"), (metal, rem_m, True, "metal")):
            if amount == 0:
                continue
            if rem == 0:
                errors[name] = f"{row.ref}: there is no {label} outstanding to settle."
            elif (rem > 0) != (direction == PAY):
                errors[name] = (f"{row.ref}: its {label} outstanding is {_cr(rem, is_metal)}; a "
                                f"{'Pay' if direction == PAY else 'Receive'} transaction settles only {side} balances.")
            elif amount > abs(rem):
                errors[name] = (f"{row.ref}: settling {_cr(amount * (1 if rem > 0 else -1), is_metal)} is more than the "
                                f"{_cr(rem, is_metal)} outstanding. Advances are not allowed.")
        row_converts = a.value_by_metal > 0 or a.metal_by_money > 0
        line_rate = money(a.conversion_rate) if a.conversion_rate is not None else out.rate
        if name in errors or (row_converts and line_rate is None):
            continue
        cash_for_metal = money(a.metal_by_money * line_rate) if a.metal_by_money > 0 else _ZERO
        metal_for_value = _w(a.value_by_metal / line_rate) if a.value_by_metal > 0 else _ZERO
        money_due += money(a.value_by_money) + cash_for_metal
        metal_due += _w(a.metal_by_metal) + metal_for_value
        out.allocations.append({
            "target": a.target, "purchase_id": key[1] if a.target == PURCHASE else None,
            "sale_id": key[1] if a.target in (SALE, SALE_CREDIT) else None,
            "purchase_return_id": key[1] if a.target == PURCHASE_RETURN else None,
            "gst_txn_id": key[1] if a.target == METAL_GST else None, "ref": row.ref,
            # GST Phase 1B: the money still open on the row after this entry's own amounts, and the GST put on it.
            "left": abs(rem_v) - value if rem_v and (rem_v > 0) == (direction == PAY) else _ZERO, "value_by_gst": _ZERO,
            "value_by_money": money(a.value_by_money), "value_by_metal": money(a.value_by_metal),
            "metal_by_metal": _w(a.metal_by_metal), "metal_by_money": _w(a.metal_by_money),
            "conversion_rate": line_rate if row_converts else None,
            "move": (money(sign * value), _w(sign * metal)),
        })
    # Money that changes hands.
    modes = set()
    for i, p in enumerate(body.payments):
        if p.mode not in PAYMENT_MODES:
            errors[f"payments.{i}.mode"] = f"Choose a payment mode: {', '.join(PAYMENT_MODES)}."
        elif p.mode in modes:
            errors[f"payments.{i}.mode"] = f"{p.mode} is entered twice; enter one amount per payment mode."
        modes.add(p.mode)
        out.payments.append({"mode": p.mode, "amount": money(p.amount), "reference": p.reference})
    out.money_total = money(sum((p["amount"] for p in out.payments), _ZERO))
    for i, m in enumerate(body.metals):
        pure = _w(m.gross_wt * m.purity_pct / Decimal(100))
        out.metals.append({"gross_wt": _w(m.gross_wt), "purity_pct": Decimal(m.purity_pct), "pure_wt": pure})
    out.metal_total = _w(sum((m["pure_wt"] for m in out.metals), _ZERO))
    if not any(k.startswith("allocations") or k == "conversion_rate" for k in errors):
        money_due, metal_due = money(money_due), _w(metal_due)
        verb = "paid" if direction == PAY else "received"
        if out.money_total != money_due:
            errors["payments"] = (f"The money {verb} must equal the money this settlement needs: {money_due:,.2f}. "
                                  f"The payment rows add up to {out.money_total:,.2f}.")
        if out.metal_total != metal_due:
            errors["metals"] = (f"The pure metal {'given' if direction == PAY else 'received'} must equal what this "
                                f"settlement needs: {metal_due:,.3f} g. The metal rows add up to "
                                f"{out.metal_total:,.3f} g pure.")
    raise_field_errors(errors, "Cannot save this transaction: ")
    return out


def _plan_adjust(rows: dict, body) -> Plan:
    """A set-off: the rows say themselves which side they are on, and both sides must be equal."""
    errors: dict[str, str] = {}
    out, seen = Plan(rate=None), set()
    sums = {CREDIT_SIDE: [_ZERO, _ZERO], DEBIT_SIDE: [_ZERO, _ZERO]}
    for i, a in enumerate(body.allocations):
        name = f"allocations.{i}"
        source = guards.source_id(a.target, a.purchase_id, a.sale_id, a.purchase_return_id, a.gst_txn_id)
        row = rows.get((a.target, source))
        if (a.target, source) in seen:
            errors[name] = "Each row can be settled only once per transaction."
            continue
        seen.add((a.target, source))
        if row is None or row.remaining == (_ZERO, _ZERO):
            errors[name] = "Nothing is outstanding here with this dealer."
            continue
        value, metal = money(a.value_by_money), _w(a.metal_by_metal)
        if a.value_by_metal > 0 or a.metal_by_money > 0:
            errors[name] = f"{row.ref}: a set-off does not convert between money and metal."
        elif not value and not metal:
            errors[name] = f"{row.ref}: enter an amount to set off."
        rem_v, rem_m = row.remaining
        for amount, rem, is_metal, label in ((value, rem_v, False, "value"), (metal, rem_m, True, "metal")):
            if amount and amount > abs(rem):
                errors[name] = (f"{row.ref}: {_cr(amount, is_metal)} is more than the {label} outstanding "
                                f"({_cr(rem, is_metal)}). Advances are not allowed.")
        if value and metal and (rem_v > 0) != (rem_m > 0):
            errors[name] = f"{row.ref}: its value and its metal are on different sides. Set them off in two transactions."
        if name in errors:
            continue
        side = CREDIT_SIDE if (rem_v if value else rem_m) > 0 else DEBIT_SIDE
        sums[side][0] += value
        sums[side][1] += metal
        sign = guards.sign_of(ADJUST, side)
        out.allocations.append({
            "target": a.target, "purchase_id": a.purchase_id if a.target == PURCHASE else None,
            "sale_id": a.sale_id if a.target in (SALE, SALE_CREDIT) else None,
            "purchase_return_id": a.purchase_return_id if a.target == PURCHASE_RETURN else None,
            "gst_txn_id": a.gst_txn_id if a.target == METAL_GST else None, "ref": row.ref, "left": _ZERO, "value_by_gst": _ZERO,
            "value_by_money": value, "value_by_metal": _ZERO, "metal_by_metal": metal, "metal_by_money": _ZERO,
            "conversion_rate": None, "side": side, "move": (money(sign * value), _w(sign * metal))})
    if body.payments:
        errors["payments"] = "No money changes hands in a set-off."
    if body.metals:
        errors["metals"] = "No metal changes hands in a set-off."
    if not errors:
        (cv, cm), (dv, dm) = sums[CREDIT_SIDE], sums[DEBIT_SIDE]
        if cv != dv or cm != dm:
            errors["allocations"] = (f"Both sides must be equal. What the shop owes: {cv:,.2f} and {cm:,.3f} g. What the dealer "
                                     f"owes: {dv:,.2f} and {dm:,.3f} g.")
    raise_field_errors(errors, "Cannot save this transaction: ")
    return out


async def _sale_problem(session: AsyncSession, dealer: Dealer, sale_id: int) -> str:
    """Why a sale bill cannot be settled by this dealer's transaction."""
    sale = (await session.execute(select(Sale).where(Sale.id == sale_id, Sale.is_deleted.is_(False)))
            ).unique().scalar_one_or_none()
    if sale is None:
        return f"Sale bill #{sale_id} was not found."
    if sale.party_type != SALE_DEALER or sale.dealer_id != dealer.id:
        return f"Bill {sale.bill_no} is not a sale to {dealer.name}; only this dealer's bills can be settled here."
    if sale.status == SALE_CANCELLED:
        return f"Bill {sale.bill_no} is cancelled; there is nothing to settle."
    return f"Bill {sale.bill_no} has nothing outstanding."


async def _credit_problem(session: AsyncSession, dealer: Dealer, sale_id: int) -> str:
    """Why a sale bill's credit cannot be settled by this dealer's transaction."""
    sale = (await session.execute(select(Sale.bill_no, Sale.party_type, Sale.dealer_id)
                                  .where(Sale.id == sale_id, Sale.is_deleted.is_(False)))).first()
    if sale is None:
        return f"Sale bill #{sale_id} was not found."
    if sale.party_type != SALE_DEALER or sale.dealer_id != dealer.id:
        return f"Bill {sale.bill_no} is not a sale to {dealer.name}; only this dealer's bills can be settled here."
    return f"Bill {sale.bill_no} left {dealer.name} no credit to settle."


async def _return_problem(session: AsyncSession, dealer: Dealer, return_id: int) -> str:
    """Why a Purchase Return Note cannot be settled by this dealer's transaction."""
    r = (await session.execute(select(PurchaseReturn.return_no, PurchaseReturn.dealer_id, PurchaseReturn.status)
                               .where(PurchaseReturn.id == return_id, PurchaseReturn.is_deleted.is_(False)))).first()
    if r is None:
        return f"Purchase Return #{return_id} was not found."
    if r.dealer_id != dealer.id:
        return f"Purchase Return {r.return_no} is not a return to {dealer.name}; only this dealer's notes can be settled."
    if r.status != PR_ACTIVE:
        return f"Purchase Return {r.return_no} is cancelled; there is nothing to settle."
    return f"Purchase Return {r.return_no} leaves nothing owed by the dealer."


# ------------------------------------------------------------------ writing
async def _lock(session: AsyncSession, purchase_ids, dealer_id: int, *, branch_id: int | None = None,
                sale_ids=(), return_ids=()) -> None:
    """Lock order: purchases (ascending id) -> sale bills (ascending id) -> Purchase Return Notes
    (ascending id) -> branch -> dealer, as everywhere else (a bill edit / cancellation locks the
    bill, then the party; a return edit / cancellation locks its purchases, then the note)."""
    for pid in sorted({p for p in purchase_ids if p}):
        await lock_row(session, Purchase, pid, "updated_at")
    for sid in sorted({s for s in sale_ids if s}):
        await lock_row(session, Sale, sid)
    for rid in sorted({r for r in return_ids if r}):
        await lock_row(session, PurchaseReturn, rid)
    if branch_id is not None:
        await lock_row(session, Branch, branch_id, "code")
    await lock_row(session, Dealer, dealer_id, "updated_at")


async def _open_entries(session: AsyncSession, txn_id: int) -> list[ledger.DealerLedgerEntry]:
    entries = list((await session.execute(
        select(ledger.DealerLedgerEntry)
        .where(ledger.DealerLedgerEntry.source_type == SOURCE, ledger.DealerLedgerEntry.source_id == txn_id)
        .order_by(ledger.DealerLedgerEntry.id))).scalars())
    return ledger._open(entries)


async def _reverse(session: AsyncSession, txn: T, operation: str, actor: int, version: int) -> list[int]:
    new = [ledger.DealerLedgerEntry(
        dealer_id=e.dealer_id, entry_date=txn.txn_date, source_type=SOURCE, source_id=txn.id,
        source_ref=txn.txn_no, operation=operation, amendment_no=version,
        value=-money(e.value), metal=-Decimal(e.metal), reverses_id=e.id,
        narration=f"Reversal of {e.operation} entry #{e.id} ({txn.txn_no})", created_by=actor,
    ) for e in await _open_entries(session, txn.id)]
    session.add_all(new)
    await session.flush()
    return [e.id for e in new]


_NAMES = {PAY: "Payment", RECEIVE: "Receipt", ADJUST: "Adjustment"}


async def _write_version(session: AsyncSession, txn: T, p: Plan, operation: str, actor: int) -> list[int]:
    """Allocation, exchange and ledger rows of the transaction's current version."""
    entry_ids = []
    for a in p.allocations:
        entry = ledger.DealerLedgerEntry(
            dealer_id=txn.dealer_id, entry_date=txn.txn_date, source_type=SOURCE, source_id=txn.id,
            source_ref=txn.txn_no, operation=operation, amendment_no=txn.version,
            value=a["move"][0], metal=a["move"][1],
            narration=f"{_NAMES[txn.direction]} {txn.txn_no} against {a['ref']}",
            created_by=actor)
        session.add(entry)
        await session.flush()
        entry_ids.append(entry.id)
        session.add(A(transaction_id=txn.id, version=txn.version, target=a["target"], purchase_id=a["purchase_id"],
                      sale_id=a["sale_id"], purchase_return_id=a["purchase_return_id"], gst_txn_id=a["gst_txn_id"],
                      value_by_gst=a["value_by_gst"],
                      value_by_money=a["value_by_money"], value_by_metal=a["value_by_metal"],
                      metal_by_metal=a["metal_by_metal"], metal_by_money=a["metal_by_money"],
                      conversion_rate=a["conversion_rate"], side=a.get("side"), ledger_entry_id=entry.id))
    for n, m in enumerate(p.payments, 1):
        session.add(X(transaction_id=txn.id, version=txn.version, kind=MONEY, line_no=n, mode=m["mode"],
                      amount=m["amount"], reference=m["reference"]))
    for n, m in enumerate(p.metals, 1):
        session.add(X(transaction_id=txn.id, version=txn.version, kind=METAL, line_no=n, gross_wt=m["gross_wt"],
                      purity_pct=m["purity_pct"], pure_wt=m["pure_wt"]))
    await session.flush()
    return entry_ids


def _summary(p: Plan, m: metal_gst.MetalGst | None = None) -> dict:
    gst = {} if m is None else {"gst": {
        "kind": m.kind, "hsn_code": m.hsn, "taxable": str(m.taxable), "cgst": str(m.cgst), "sgst": str(m.sgst), "igst": str(m.igst),
        "round_off": str(m.round_off), "on_rows": [str(a["value_by_gst"]) for a in p.allocations], "open": str(m.open),
        "supplier_invoice_no": m.invoice_no}}
    return {
        **gst,
        "conversion_rate": str(p.rate) if p.rate is not None else None,
        "allocations": [{"ref": a["ref"], "value_by_money": str(a["value_by_money"]),
                         "value_by_metal": str(a["value_by_metal"]), "metal_by_metal": str(a["metal_by_metal"]),
                         "metal_by_money": str(a["metal_by_money"])} for a in p.allocations],
        "payments": [{"mode": m["mode"], "amount": str(m["amount"]), "reference": m["reference"]} for m in p.payments],
        "metals": [{"gross_wt": str(m["gross_wt"]), "purity_pct": str(m["purity_pct"]), "pure_wt": str(m["pure_wt"])}
                   for m in p.metals],
        "money_total": str(p.money_total), "metal_total": str(p.metal_total),
    }


# ------------------------------------------------------------------ idempotency
_KEY_RE = re.compile(r"^[A-Za-z0-9_\-:.]{8,128}$")


class IdempotencyConflictError(ConflictError):
    code = "idempotency_conflict"


def _key(key: str | None) -> str:
    key = (key or "").strip()
    if not key:
        raise ValidationError("An Idempotency-Key header is required: generate one per new transaction and send "
                              "the same key again only when retrying that save.")
    if not _KEY_RE.match(key) or key.startswith(guards.OWN_KEY):
        raise ValidationError("Idempotency-Key must be 8-128 characters: letters, digits, '-', '_', ':' or '.', "
                              f"and not start with '{guards.OWN_KEY}'.")
    return key


def _hash(body: DealerTxnCreate) -> str:
    data = body.model_dump(mode="json")
    # GST fields count only when used, so other bodies hash as they always did.
    for holder, f in [(data, "supplier_gst"), (data, "hsn_code"), *((a, "gst_txn_id") for a in data["allocations"])]:
        if holder.get(f) is None:
            holder.pop(f, None)
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def _replay(session: AsyncSession, key: str, req_hash: str, actor: int) -> int | None:
    txn = (await session.execute(select(T).where(T.idempotency_key == key)
                                 .execution_options(populate_existing=True))).unique().scalar_one_or_none()
    if txn is None:
        return None
    if txn.created_by != actor or txn.request_hash != req_hash:
        raise IdempotencyConflictError(
            "This request key was already used for a different transaction. Nothing was saved by this request.",
            details={"saved": False})
    return txn.id


# ------------------------------------------------------------------ create / edit / cancel
async def create(session: AsyncSession, body: DealerTxnCreate, actor: int, branch_id: int, *,
                 idempotency_key: str | None) -> tuple[int, bool]:
    """Save a new transaction once per idempotency key. Returns (id, replayed)."""
    key = _key(idempotency_key)
    req_hash = _hash(body)
    done = await _replay(session, key, req_hash, actor)
    if done is not None:
        return done, True
    try:
        return await _create(session, body, actor, branch_id, key, req_hash), False
    except _Replayed as r:
        await session.rollback()
        return r.txn_id, True
    except IntegrityError:
        await session.rollback()     # a concurrent request with the same key committed first
        done = await _replay(session, key, req_hash, actor)
        if done is not None:
            return done, True
        raise


async def _gst(session: AsyncSession, dealer: Dealer, direction: str, day: dt.date, body, p: Plan, two: bool | None, *,
               txn: T | None = None, preview: bool = False) -> metal_gst.MetalGst | None:
    """The GST of the silver in this version, shared over the plan's rows; None while the setting is off."""
    if not two:
        if body.supplier_gst is not None:
            raise ValidationError("GST on silver received is recorded only while silver settlement counts as two sales. "
                                  "Nothing was saved.", details={"field_errors": {"supplier_gst": "not used on this date"}})
        if body.hsn_code is not None:
            raise ValidationError("The HSN code of silver is chosen only while silver settlement counts as two sales. "
                                  "Nothing was saved.", details={"field_errors": {"hsn_code": "not used on this date"}})
        return None
    if not preview and direction != PAY and body.metals and body.supplier_gst is None and metal_gst.charges_gst(dealer):
        raise ValidationError("Confirm the taxable value and GST of the dealer's invoice for the silver received. "
                              "Nothing was saved.", details={"field_errors": {"supplier_gst": "confirm the dealer's invoice"}})
    saved = await metal_gst.current(session, txn.id, txn.version) if txn is not None else None
    prev, grams = None, False
    if txn is not None and day == txn.txn_date:
        prev = saved
        grams = bool((await session.execute(select(func.count()).select_from(A).where(
            A.transaction_id == txn.id, A.version == txn.version, A.metal_by_metal > 0))).scalar_one())
    return await metal_gst.work_out(session, dealer, direction, day, p, body.supplier_gst, prev=prev, prev_grams=grams,
                                    day_rate=today_rate, exclude_txn_id=txn.id if txn is not None else None,
                                    code=metal_gst.chosen_code(body.hsn_code, saved.hsn_code if saved is not None else ""))


async def gst_preview(session: AsyncSession, body, *, direction: str | None = None, txn_id: int | None = None) -> GstPreview:
    """What saving this entry would do for GST: the tax, the rows it is taken off, the documents. Writes nothing."""
    txn = await _load(session, txn_id) if txn_id is not None else None
    if txn is not None:
        await _refuse_owned(session, txn)
    dealer = await _dealer(session, txn.dealer_id if txn is not None else body.dealer_id)
    direction = txn.direction if txn is not None else direction
    day = body.txn_date or (txn.txn_date if txn is not None else business_today())
    two = (txn.metal_two_supply if txn is not None and day == txn.txn_date else
           await metal_gst.two_supply(session, day, txn.metal_two_supply if txn is not None else None))
    if not two and (txn is None or await metal_gst.last_invoice(session, txn.id) is None):
        return GstPreview()
    if direction == PAY and (body.metals or txn is not None):
        await metal_gst.check_dates(session, two, day, txn.txn_date if txn is not None else None)
    p = await plan(session, dealer, direction, body, exclude_txn_id=txn_id)
    m = await _gst(session, dealer, direction, day, body, p, two, txn=txn, preview=True)
    if txn is not None:
        await metal_gst.guard_open(session, txn, m.open if m is not None else _ZERO)
    documents, warnings = await metal_gst.preview(session, txn, dealer, direction, m, p.metals)
    return GstPreview(gst=None if m is None else _gst_out(m), charges_gst=metal_gst.charges_gst(dealer),
                      rows=[{"ref": a["ref"], "value": str(a["value_by_gst"])} for a in p.allocations if a["value_by_gst"]],
                      documents=documents, warnings=warnings)


def _gst_out(m: metal_gst.MetalGst) -> GstOut:
    return GstOut(kind=m.kind, hsn_code=m.hsn, pure_wt=m.pure, rate_per_gram=m.rate, tax_rate=m.tax_rate, supply=m.supply,
                  taxable=m.taxable, cgst=m.cgst, sgst=m.sgst, igst=m.igst, round_off=m.round_off, gst=m.gst,
                  supplier_invoice_no=m.invoice_no, supplier_invoice_date=m.invoice_date, open_value=m.open)


async def supplier_invoice(session: AsyncSession, txn_id: int, body: SupplierInvoice, actor: int) -> int:
    """The number and date of the dealer's invoice for silver already received."""
    txn = await _load(session, txn_id)
    await lock_row(session, Dealer, txn.dealer_id, "updated_at")
    txn = await _load(session, txn_id)
    if txn.status == CANCELLED:
        raise ConflictError(f"Dealer Transaction {txn.txn_no} is cancelled.")
    after = await metal_gst.fill_in_invoice(session, txn, body.invoice_no, body.invoice_date, actor)
    await record_audit(session, actor_user_id=actor, action="supplier_invoice", entity_type=ENTITY, entity_id=txn.id,
                       after={"txn_no": txn.txn_no, "version": txn.version, **after})
    await session.commit()
    return txn.id


class _Replayed(Exception):
    def __init__(self, txn_id: int):
        self.txn_id = txn_id


async def _create(session, body: DealerTxnCreate, actor: int, branch_id: int, key: str, req_hash: str) -> int:
    await _dealer(session, body.dealer_id)
    await _lock(session, [a.purchase_id for a in body.allocations if a.target == PURCHASE], body.dealer_id,
                branch_id=branch_id, sale_ids=_sale_ids(body), return_ids=_return_ids(body))
    done = await _replay(session, key, req_hash, actor)          # re-checked under the locks
    if done is not None:
        raise _Replayed(done)
    dealer = await _dealer(session, body.dealer_id)
    day = body.txn_date or business_today()
    two = await metal_gst.two_supply(session, day)
    if body.direction == PAY and body.metals:
        await metal_gst.check_dates(session, two, day)
    p = await plan(session, dealer, body.direction, body)
    m = await _gst(session, dealer, body.direction, day, body, p, two)
    txn = await write_new(session, dealer, body.direction, day, p, m, two, remark=body.remark, key=key, req_hash=req_hash,
                          actor=actor)
    await session.commit()
    return txn.id


async def write_new(session: AsyncSession, dealer: Dealer, direction: str, day: dt.date, p: Plan,
                    m: metal_gst.MetalGst | None, two: bool | None, *, remark: str, key: str, req_hash: str = "", actor: int) -> T:
    """Everything one new, validated entry writes, inside the caller's transaction and under its locks (branch, dealer)."""
    txn = T(txn_no=await _next_txn_no(session, day, dealer.short_code), dealer_id=dealer.id, txn_date=day,
            direction=direction, status=ACTIVE, version=1, conversion_rate=p.rate, remark=remark, metal_two_supply=two,
            idempotency_key=key, request_hash=req_hash, created_by=actor, updated_by=actor)
    session.add(txn)
    await session.flush()
    entries = await _write_version(session, txn, p, OP_POST, actor)
    # ERP-DEV-087: the metal physically paid / received moves the Shop Metal Stock (last lock).
    metal = await metal_stock.dealer_transaction(session, txn, p.metals, actor=actor,
                                                 created_at=dt.datetime.now(dt.timezone.utc))
    bills = await sale_bills.refresh(session, _settled_bills(p.allocations), actor=actor,
                                     txn_no=txn.txn_no, action="create")
    notes = await _refresh_returns(session, [a["purchase_return_id"] for a in p.allocations], actor=actor,
                                   txn_no=txn.txn_no, action="create")
    if m is not None:
        entries += [e for e in [await metal_gst.record(session, txn, dealer, m, p, actor)] if e]
    else:
        await metal_gst.note_excluded(session, txn, p.metal_total, actor)
    await record_audit(session, actor_user_id=actor, action="create", entity_type=ENTITY, entity_id=txn.id,
                       after={"txn_no": txn.txn_no, "version": 1, "direction": txn.direction,
                              "txn_date": day.isoformat(), **_summary(p, m), "ledger_entries": entries,
                              "metal_movements": metal, "sale_bills": bills, "purchase_returns": notes})
    return txn


async def _load(session: AsyncSession, txn_id: int) -> T:
    txn = (await session.execute(select(T).where(T.id == txn_id, T.is_deleted.is_(False))
                                 .execution_options(populate_existing=True))).unique().scalar_one_or_none()
    if txn is None:
        raise NotFoundError("Dealer transaction not found")
    return txn


async def _refuse_owned(session: AsyncSession, txn: T) -> None:
    pid = guards.owner_id(txn)
    if pid is not None:
        no = (await session.execute(select(Purchase.receipt_no).where(Purchase.id == pid))).scalar_one_or_none()
        raise ConflictError(f"{txn.txn_no} is the silver given on the Cash and Carry purchase {no or f'#{pid}'}. Amend or "
                            "cancel that purchase to change it. Nothing was saved.", details={"purchase_id": pid})


def _ensure_current(txn: T, version: int, action: str) -> None:
    if txn.status == CANCELLED:
        raise ConflictError(f"Dealer Transaction {txn.txn_no} is cancelled. A cancelled transaction cannot be "
                            f"{'cancelled again' if action == 'cancel' else 'edited'}.")
    if txn.version != version:
        raise ConflictError(f"Dealer Transaction {txn.txn_no} was changed by someone else (now version "
                            f"{txn.version}). Reload it and try again. Nothing was saved.",
                            details={"version": txn.version})


async def _current_purchase_ids(session: AsyncSession, txn: T) -> list[int]:
    return list((await session.execute(
        select(A.purchase_id).where(A.transaction_id == txn.id, A.version == txn.version,
                                    A.purchase_id.is_not(None)))).scalars())


async def _current_sale_ids(session: AsyncSession, txn: T, *, settled_only: bool = False) -> list[int]:
    """Bills of the current version: all of them (to lock), or (``settled_only``) only those
    whose amount due it settles."""
    where = [A.transaction_id == txn.id, A.version == txn.version, A.sale_id.is_not(None)]
    if settled_only:
        where.append(A.target == SALE)
    return list((await session.execute(select(A.sale_id).where(*where))).scalars())


def _sale_ids(body) -> list[int]:
    """Bills to lock: those settled, and those whose credit is settled."""
    return [a.sale_id for a in body.allocations if a.target in (SALE, SALE_CREDIT) and a.sale_id]


def _settled_bills(allocations) -> list[int]:
    """Bills whose amount due a version settles (their ``dealer_settled`` is refreshed)."""
    return [a["sale_id"] for a in allocations if a["target"] == SALE]


def _return_ids(body) -> list[int]:
    return [a.purchase_return_id for a in body.allocations if a.target == PURCHASE_RETURN and a.purchase_return_id]


async def _current_return_ids(session: AsyncSession, txn: T) -> list[int]:
    return list((await session.execute(
        select(A.purchase_return_id).where(A.transaction_id == txn.id, A.version == txn.version,
                                           A.purchase_return_id.is_not(None)))).scalars())


async def _refresh_returns(session: AsyncSession, return_ids, *, actor: int, txn_no: str, action: str) -> list[dict]:
    from app.modules.purchase_returns.service import refresh_settled   # no import cycle
    return await refresh_settled(session, return_ids, actor=actor, txn_no=txn_no, action=action)


def _same(p: Plan, allocations: list[A], exchanges: list[X], txn: T, body: DealerTxnAmend) -> bool:
    cur_a = sorted((a.target, a.purchase_id or 0, a.sale_id or 0, a.purchase_return_id or 0, a.gst_txn_id or 0,
                    money(a.value_by_money), money(a.value_by_metal),
                    _w(a.metal_by_metal), _w(a.metal_by_money),
                    money(a.conversion_rate) if a.conversion_rate is not None else _ZERO) for a in allocations)
    new_a = sorted((a["target"], a["purchase_id"] or 0, a["sale_id"] or 0, a["purchase_return_id"] or 0, a["gst_txn_id"] or 0,
                    a["value_by_money"], a["value_by_metal"],
                    a["metal_by_metal"], a["metal_by_money"], a["conversion_rate"] or _ZERO) for a in p.allocations)
    cur_x = sorted((x.kind, x.mode, money(x.amount), x.reference, _w(x.gross_wt), Decimal(x.purity_pct).normalize())
                   for x in exchanges)
    new_x = sorted([(MONEY, m["mode"], m["amount"], m["reference"], _w(0), Decimal(0).normalize()) for m in p.payments]
                   + [(METAL, "", money(0), "", m["gross_wt"], Decimal(m["purity_pct"]).normalize()) for m in p.metals])
    return (cur_a == new_a and cur_x == new_x and txn.remark == body.remark
            and (body.txn_date or txn.txn_date) == txn.txn_date
            and (txn.conversion_rate and money(txn.conversion_rate)) == p.rate)


async def amend(session: AsyncSession, txn_id: int, body: DealerTxnAmend, actor: int) -> int:
    """A new version: reversal of the open entries + entries of the new allocations."""
    txn = await _load(session, txn_id)
    await _refuse_owned(session, txn)
    _ensure_current(txn, body.version, "edit")
    old_ids = await _current_purchase_ids(session, txn)
    old_sales = await _current_sale_ids(session, txn)
    old_returns = await _current_return_ids(session, txn)
    await _lock(session, old_ids + [a.purchase_id for a in body.allocations if a.target == PURCHASE], txn.dealer_id,
                sale_ids=old_sales + _sale_ids(body), return_ids=old_returns + _return_ids(body))
    txn = await _load(session, txn_id)                           # re-read under the locks
    _ensure_current(txn, body.version, "edit")
    dealer = await _dealer(session, txn.dealer_id)
    day = body.txn_date or txn.txn_date
    two = txn.metal_two_supply if day == txn.txn_date else await metal_gst.two_supply(session, day, txn.metal_two_supply)
    old_gst = await metal_gst.current(session, txn.id, txn.version)
    if txn.direction == PAY and (body.metals or old_gst is not None):
        await metal_gst.check_dates(session, two or old_gst is not None, day, txn.txn_date)
    p = await plan(session, dealer, txn.direction, body, exclude_txn_id=txn.id)
    m = await _gst(session, dealer, txn.direction, day, body, p, two, txn=txn)
    await metal_gst.guard_open(session, txn, m.open if m is not None else _ZERO)
    cur_alloc, cur_x = await _version_rows(session, txn.id, txn.version)
    if _same(p, cur_alloc, cur_x, txn, body) and metal_gst.same(
            m, old_gst, await metal_gst.last_invoice(session, txn.id), dealer):
        raise ValidationError("Nothing to save: no part of the transaction was changed.")
    await write_amended(session, txn, dealer, p, m, day, two, remark=body.remark, reason=body.reason, actor=actor)
    await session.commit()
    return txn.id


async def write_amended(session: AsyncSession, txn: T, dealer: Dealer, p: Plan, m: metal_gst.MetalGst | None, day: dt.date,
                        two: bool | None, *, remark: str, reason: str, actor: int) -> None:
    """The next version of a validated edit, inside the caller's transaction and under its locks."""
    old_gst = await metal_gst.current(session, txn.id, txn.version)
    _, cur_x = await _version_rows(session, txn.id, txn.version)
    old_settled = await _current_sale_ids(session, txn, settled_only=True)
    old_returns = await _current_return_ids(session, txn)
    before = {"version": txn.version, "txn_date": txn.txn_date.isoformat(), "remark": txn.remark}
    created_at = txn.created_at
    old_metals = [{"gross_wt": x.gross_wt, "purity_pct": x.purity_pct, "pure_wt": x.pure_wt}
                  for x in cur_x if x.kind == METAL]
    new_version = txn.version + 1
    reversed_ids = await _reverse(session, txn, OP_AMEND_REVERSAL, actor, new_version)
    txn.version = new_version
    txn.txn_date, txn.metal_two_supply = day, two
    txn.conversion_rate = p.rate
    txn.remark = remark
    txn.updated_by = actor
    entries = await _write_version(session, txn, p, OP_AMEND, actor)
    metal = await metal_stock.dealer_transaction(session, txn, p.metals, actor=actor, created_at=created_at,
                                                 old=old_metals)
    bills = await sale_bills.refresh(session, old_settled + _settled_bills(p.allocations), actor=actor,
                                     txn_no=txn.txn_no, action="amend")
    notes = await _refresh_returns(session, old_returns + [a["purchase_return_id"] for a in p.allocations],
                                   actor=actor, txn_no=txn.txn_no, action="amend")
    if m is not None or old_gst is not None:
        entries += [e for e in [await metal_gst.record(session, txn, dealer, m, p, actor, reason=reason)] if e]
    await record_audit(session, actor_user_id=actor, action="amend", entity_type=ENTITY, entity_id=txn.id,
                       before=before,
                       after={"txn_no": txn.txn_no, "version": new_version, "txn_date": txn.txn_date.isoformat(),
                              "remark": txn.remark, **_summary(p, m), "reason": reason,
                              "reversed_entries": reversed_ids, "ledger_entries": entries,
                              "metal_movements": metal, "sale_bills": bills, "purchase_returns": notes})


async def cancel(session: AsyncSession, txn_id: int, body: DealerTxnCancel, actor: int) -> int:
    txn = await _load(session, txn_id)
    await _refuse_owned(session, txn)
    _ensure_current(txn, body.version, "cancel")
    await _lock(session, await _current_purchase_ids(session, txn), txn.dealer_id,
                sale_ids=await _current_sale_ids(session, txn), return_ids=await _current_return_ids(session, txn))
    txn = await _load(session, txn_id)
    _ensure_current(txn, body.version, "cancel")
    await write_cancelled(session, txn, reason=body.reason, actor=actor)
    await session.commit()
    return txn.id


async def write_cancelled(session: AsyncSession, txn: T, *, reason: str, actor: int) -> None:
    """The cancellation of an entry, inside the caller's transaction and under its locks."""
    sales = await _current_sale_ids(session, txn, settled_only=True)
    returns = await _current_return_ids(session, txn)
    await metal_gst.guard_open(session, txn, _ZERO)
    created_at = txn.created_at
    reversed_ids = await _reverse(session, txn, OP_CANCEL_REVERSAL, actor, txn.version)
    metal = await metal_stock.dealer_transaction(session, txn, [], actor=actor, created_at=created_at, cancel=True)
    txn.status = CANCELLED
    txn.cancel_reason = reason
    txn.cancelled_at = dt.datetime.now(dt.timezone.utc)
    txn.cancelled_by = actor
    txn.updated_by = actor
    bills = await sale_bills.refresh(session, sales, actor=actor, txn_no=txn.txn_no, action="cancel")
    notes = await _refresh_returns(session, returns, actor=actor, txn_no=txn.txn_no, action="cancel")
    await metal_gst.record(session, txn, await _dealer(session, txn.dealer_id), None, None, actor, reason=reason,
                           cancelled=True)
    await record_audit(session, actor_user_id=actor, action="cancel", entity_type=ENTITY, entity_id=txn.id,
                       before={"status": ACTIVE}, after={"txn_no": txn.txn_no, "status": CANCELLED,
                                                         "reason": reason, "reversed_entries": reversed_ids,
                                                         "metal_movements": metal,
                                                         "sale_bills": bills, "purchase_returns": notes})


# ------------------------------------------------------------------ reading
async def _version_rows(session: AsyncSession, txn_id: int, version: int | None = None):
    wa = [A.transaction_id == txn_id] + ([A.version == version] if version is not None else [])
    wx = [X.transaction_id == txn_id] + ([X.version == version] if version is not None else [])
    allocations = list((await session.execute(select(A).where(*wa).order_by(A.version, A.id))).scalars())
    exchanges = list((await session.execute(select(X).where(*wx).order_by(X.version, X.kind, X.line_no))).scalars())
    return allocations, exchanges


async def _names(session: AsyncSession, ids) -> dict[int, str]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    rows = (await session.execute(select(User.id, User.full_name, User.username).where(User.id.in_(ids)))).all()
    return {r.id: (r.full_name or r.username) for r in rows}


async def _refs(session: AsyncSession, allocations) -> dict[tuple[str, int], str]:
    """{(target, id): the Purchase ID or Bill No} of the purchases and sale bills settled."""
    out: dict[tuple[str, int], str] = {}
    pids = {a.purchase_id for a in allocations if a.purchase_id}
    if pids:
        out.update({(PURCHASE, pid): no or f"#{pid}" for pid, no in (await session.execute(
            select(Purchase.id, Purchase.receipt_no).where(Purchase.id.in_(pids)))).all()})
    sids = {a.sale_id for a in allocations if a.sale_id}
    if sids:
        out.update({(SALE, sid): no for sid, no in (await session.execute(
            select(Sale.id, Sale.bill_no).where(Sale.id.in_(sids)))).all()})
    rids = {a.purchase_return_id for a in allocations if a.purchase_return_id}
    if rids:
        out.update({(PURCHASE_RETURN, rid): no for rid, no in (await session.execute(
            select(PurchaseReturn.id, PurchaseReturn.return_no).where(PurchaseReturn.id.in_(rids)))).all()})
    gids = {a.gst_txn_id for a in allocations if a.gst_txn_id}
    if gids:
        out.update({(METAL_GST, gid): no for gid, no in (await session.execute(
            select(T.id, T.txn_no).where(T.id.in_(gids)))).all()})
        out.update({(METAL_GST, gid): no for gid, no in (await metal_gst.invoice_numbers(session, gids)).items()})
    return out


def _version_out(txn: T, version: int, allocations, exchanges, refs, gst: DealerTransactionGst | None = None) -> VersionOut:
    def signed(a, amount) -> Decimal:
        return guards.sign_of(txn.direction, a.side) * amount
    al = [a for a in allocations if a.version == version]
    ex = [x for x in exchanges if x.version == version]
    outs = []
    for a in al:
        o = AllocationOut.model_validate(a)
        o.ref = (OPENING_REF if a.target == OPENING else
                 refs.get((SALE, a.sale_id), f"Bill #{a.sale_id}") if a.target == SALE else
                 f"Credit from bill {refs.get((SALE, a.sale_id), f'#{a.sale_id}')}" if a.target == SALE_CREDIT else
                 refs.get((PURCHASE_RETURN, a.purchase_return_id), f"Return #{a.purchase_return_id}")
                 if a.target == PURCHASE_RETURN else
                 f"GST on {refs.get((METAL_GST, a.gst_txn_id), f'silver entry #{a.gst_txn_id}')}"
                 if a.target == METAL_GST else
                 refs.get((PURCHASE, a.purchase_id), f"#{a.purchase_id}"))
        outs.append(o)
    pays = [ExchangeOut.model_validate(x) for x in ex if x.kind == MONEY]
    metals = [ExchangeOut.model_validate(x) for x in ex if x.kind == METAL]
    gst_out = GstOut.model_validate(gst) if gst is not None else None
    if gst_out is not None:
        gst_out.open_value = money(gst.gst - sum((a.value_by_gst for a in al), _ZERO))
    rate = next((a.conversion_rate for a in al if a.conversion_rate is not None), None)
    return VersionOut(
        # ERP-DEV-076: rows may carry their own rates; the current version shows the header rate.
        version=version, conversion_rate=txn.conversion_rate if version == txn.version and txn.conversion_rate
        is not None else rate,
        allocations=outs, payments=pays, metals=metals, gst=gst_out,
        money_total=money(sum((money(x.amount) for x in pays), _ZERO)),
        metal_total=_w(sum((_w(x.pure_wt) for x in metals), _ZERO)),
        value_movement=money(sum((signed(a, money(a.value_by_money + a.value_by_metal + a.value_by_gst)) for a in al), _ZERO)),
        metal_movement=_w(sum((signed(a, _w(a.metal_by_metal + a.metal_by_money)) for a in al), _ZERO)),
        value_adjusted=money(sum((money(a.value_by_money) for a in al if a.side == CREDIT_SIDE), _ZERO)),
        metal_adjusted=_w(sum((_w(a.metal_by_metal) for a in al if a.side == CREDIT_SIDE), _ZERO)))


async def detail(session: AsyncSession, txn_id: int) -> DealerTxnDetail:
    txn = await _load(session, txn_id)
    allocations, exchanges = await _version_rows(session, txn.id)
    refs = await _refs(session, allocations)
    gst = {g.version: g for g in (await session.execute(select(DealerTransactionGst).where(
        DealerTransactionGst.transaction_id == txn.id).execution_options(populate_existing=True))).scalars()}
    versions = [_version_out(txn, v, allocations, exchanges, refs, gst.get(v)) for v in range(1, txn.version + 1)]
    logs = list((await session.execute(
        select(AuditLog).where(AuditLog.entity_type == ENTITY, AuditLog.entity_id == txn.id)
        .order_by(AuditLog.id))).scalars())
    names = await _names(session, {log.actor_user_id for log in logs} | {txn.created_by})
    current = versions[-1]
    return DealerTxnDetail(
        **_row_fields(txn, current, names),
        cancel_reason=txn.cancel_reason or "", cancelled_at=txn.cancelled_at,
        metal_two_supply=txn.metal_two_supply, current=current, versions=versions,
        history=[HistoryOut(action=log.action, created_at=log.created_at,
                            actor_name=names.get(log.actor_user_id, ""),
                            reason=(log.after or {}).get("reason", "") if isinstance(log.after, dict) else "",
                            version=(log.after or {}).get("version") if isinstance(log.after, dict) else None)
                 for log in logs])


def _row_fields(txn: T, v: VersionOut, names: dict) -> dict:
    return dict(
        id=txn.id, txn_no=txn.txn_no, txn_date=txn.txn_date, dealer_id=txn.dealer_id,
        dealer_name=txn.dealer.name if txn.dealer else "", short_code=(txn.dealer.short_code or "") if txn.dealer else "",
        direction=txn.direction, status=txn.status, version=txn.version, money_total=v.money_total,
        metal_total=v.metal_total, value_settled=v.value_adjusted or abs(v.value_movement),
        metal_settled=v.metal_adjusted or abs(v.metal_movement),
        conversion_rate=txn.conversion_rate, remark=txn.remark or "", owner_purchase_id=guards.owner_id(txn),
        created_by_name=names.get(txn.created_by, ""), created_at=txn.created_at)


@dataclass
class TxnFilters:
    date_from: dt.date | None = None
    date_to: dt.date | None = None
    txn_no: str | None = None
    dealer_id: int | None = None
    dealer_name: str | None = None
    contact_number: str | None = None
    direction: str | None = None
    status: str | None = None

    def clauses(self, dealer_alias) -> list:
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValidationError(
                f"From date ({self.date_from:%d-%m-%Y}) is after To date ({self.date_to:%d-%m-%Y})",
                details={"date_from": "must be on or before To date"})
        out = []
        if self.date_from:
            out.append(T.txn_date >= self.date_from)
        if self.date_to:
            out.append(T.txn_date <= self.date_to)
        if self.dealer_id:
            out.append(T.dealer_id == self.dealer_id)
        for value, column in ((self.txn_no, T.txn_no), (self.dealer_name, dealer_alias.name),
                              (self.contact_number, dealer_alias.contact_number)):
            if value and value.strip():
                out.append(ilike(column, value))
        if self.direction:
            out.append(T.direction == self.direction)
        if self.status:
            out.append(T.status == self.status)
        return out


# An Adjust settles the same amount on both sides: totals count it once.
_ONCE = or_(A.side.is_(None), A.side == CREDIT_SIDE)


def _list_sorts() -> dict:
    """Sort-only keys of the Dealer Transactions list (owner 2026-12-20): the current version's totals,
    as the rows show them (settled amounts unsigned)."""
    def total(expr, model, *extra):
        return (select(func.coalesce(func.sum(expr), 0))
                .where(model.transaction_id == T.id, model.version == T.version, *extra)
                .correlate(T).scalar_subquery())
    return {
        "money_total": total(X.amount, X, X.kind == MONEY),
        "metal_total": total(X.pure_wt, X, X.kind == METAL),
        "value_settled": total(A.value_by_money + A.value_by_metal + A.value_by_gst, A, _ONCE),
        "metal_settled": total(A.metal_by_metal + A.metal_by_money, A, _ONCE),
        "created_by_name": user_name_of(T.created_by),
    }


async def list_transactions(session: AsyncSession, params: ListParams, panel: TxnFilters):
    d = aliased(Dealer)
    stmt = (select(T).join(d, T.dealer_id == d.id)
            .where(T.is_deleted.is_(False), *panel.clauses(d)))
    stmt = apply_list_query(
        stmt, {"txn_no": T.txn_no, "txn_date": T.txn_date, "dealer": d.name, "direction": T.direction,
               "status": T.status, "short_code": d.short_code, "contact_number": d.contact_number},
        params, search_fields=["txn_no", "dealer", "short_code", "contact_number"],
        default_sort=T.txn_date.desc(), tiebreak=T.id, sorts=_list_sorts(), model=T)
    result = await paginate(session, stmt, params.page, params.page_size)
    txns = list(result.items)
    allocations, exchanges = [], []
    if txns:
        pairs = [(t.id, t.version) for t in txns]
        allocations = list((await session.execute(select(A).where(or_(
            *[(A.transaction_id == i) & (A.version == v) for i, v in pairs])).order_by(A.id))).scalars())
        exchanges = list((await session.execute(select(X).where(or_(
            *[(X.transaction_id == i) & (X.version == v) for i, v in pairs])).order_by(X.id))).scalars())
    names = await _names(session, {t.created_by for t in txns})
    rows = []
    for t in txns:
        v = _version_out(t, t.version, [a for a in allocations if a.transaction_id == t.id],
                         [x for x in exchanges if x.transaction_id == t.id], {})
        rows.append(DealerTxnListRow(**_row_fields(t, v, names)))
    # Totals over every matching ACTIVE transaction (not only the page).
    matching = stmt.with_only_columns(T.id).order_by(None)
    money_total, metal_total = (await session.execute(
        select(func.coalesce(func.sum(X.amount), 0), func.coalesce(func.sum(X.pure_wt), 0))
        .join(T, (X.transaction_id == T.id) & (X.version == T.version))
        .where(T.id.in_(matching), T.status == ACTIVE))).one()
    value_settled, metal_settled = (await session.execute(
        select(func.coalesce(func.sum(A.value_by_money + A.value_by_metal + A.value_by_gst), 0),
               func.coalesce(func.sum(A.metal_by_metal + A.metal_by_money), 0))
        .join(T, (A.transaction_id == T.id) & (A.version == T.version))
        .where(T.id.in_(matching), T.status == ACTIVE, _ONCE))).one()
    count = (await session.execute(select(func.count()).select_from(T).where(T.id.in_(matching), T.status == ACTIVE))
             ).scalar_one()
    summary = DealerTxnSummary(count=count, money_total=money(money_total), metal_total=_w(metal_total),
                               value_settled=money(value_settled), metal_settled=_w(metal_settled))
    return rows, result.total, summary

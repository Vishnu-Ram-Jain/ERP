"""Dealer ledger: append-only money and metal movements against a dealer.

Sign convention (owner-confirmed 2026-12-04)
-------------------------------------------
* Credit (positive) = the shop owes the dealer.
* Debit (negative)  = the dealer owes the shop.

A dealer's balance is reconstructed, never stored:

    balance = opening position on the dealer master + sum of the dealer's entries

The opening position is the dealer's Credit/Debit Value and Metal (``dealers`` table),
which hold the balances imported from the old ERP. Posting never writes to them, so the
opening position is never overwritten and never counted twice.

Entries are never updated or deleted. A purchase posted under the settlement rules
(``Purchase.calc_version == 2``) as **Credit** appends one entry for what it leaves
outstanding (its Net Payable value and its Settlement Pure Wt). A **Cash and Carry**
purchase is settled immediately and appends nothing, unless silver was given on it while
silver settlement counts as two sales (owner 2026-12-26): it then appends the part of the
dealer's invoice not paid in money, which its silver entry settles. A cancellation appends a reversal
of every open entry of the purchase; an amendment that changes what is outstanding (or
the dealer) appends reversals of the open entries and one replacement entry for the
purchase's new state — so a dealer change moves the balance from one dealer to the
other. Historical purchases (saved before the settlement rules) never enter the ledger:
their balances arrive as imported opening balances.

The later Dealer Transaction screen clears balances by appending its own entries
(``source_type`` of its own); nothing here assumes purchases are the only source.
"""
import datetime as dt
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import Date, ForeignKey, Index, Integer, Numeric, String, Text, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.common.money import money
from app.common.models import OfBranchMixin, PKMixin
from app.common.types import UTCDateTime
from app.core.database import Base
from app.modules.dealers.models import Dealer
from app.modules.purchases.pricing import invoice_total, two_sales

_MONEY = Numeric(14, 2)
_METAL = Numeric(12, 3)
_WT_Q = Decimal("0.001")   # weights: 3 dp, ROUND_HALF_UP (the approved rule)
_ZERO = Decimal("0")

SOURCE_PURCHASE = "purchase"
# Operations that create a ledger entry from a purchase.
OP_POST = "post"                        # a Credit purchase was posted
OP_AMEND = "amend"                      # replacement entry after an amendment
OP_AMEND_REVERSAL = "amend_reversal"    # reversal of an open entry, by an amendment
OP_CANCEL_REVERSAL = "cancel_reversal"  # reversal of an open entry, by a cancellation
CREDIT = "Credit"


class DealerLedgerEntry(PKMixin, OfBranchMixin, Base):
    """One movement of a dealer's balance. Append-only."""

    __tablename__ = "dealer_ledger_entries"
    __table_args__ = (Index("ix_dealer_ledger_entries_branch_id_entry_date", "branch_id", "entry_date"),)

    dealer_id: Mapped[int] = mapped_column(ForeignKey("dealers.id"), nullable=False, index=True)
    entry_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    # Where the movement comes from: ("purchase", purchase id, Receipt No).
    source_type: Mapped[str] = mapped_column(String(20), nullable=False)
    source_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    source_ref: Mapped[str] = mapped_column(String(40), default="", server_default="")
    operation: Mapped[str] = mapped_column(String(20), nullable=False)
    # The purchase amendment / cancellation number (purchase_change_logs.amendment_no).
    amendment_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Signed movements: + Credit (shop owes dealer), - Debit (dealer owes shop).
    value: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, nullable=False)
    metal: Mapped[Decimal] = mapped_column(_METAL, default=_ZERO, nullable=False)
    # A reversal points at the entry it cancels out.
    reverses_id: Mapped[int | None] = mapped_column(
        ForeignKey("dealer_ledger_entries.id"), nullable=True, index=True
    )
    narration: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(
        UTCDateTime(), server_default=func.now(), nullable=False
    )


@dataclass(frozen=True)
class Balance:
    """A dealer's position, as signed values (+ Credit / - Debit)."""
    opening_value: Decimal
    opening_metal: Decimal
    ledger_value: Decimal
    ledger_metal: Decimal

    @property
    def value(self) -> Decimal:
        return self.opening_value + self.ledger_value

    @property
    def metal(self) -> Decimal:
        return self.opening_metal + self.ledger_metal


def opening_of(dealer: Dealer | None) -> tuple[Decimal, Decimal]:
    """The imported opening position (Credit - Debit) from the dealer master."""
    if dealer is None:
        return _ZERO, _ZERO
    return (money(dealer.credit_value) - money(dealer.debit_value),
            Decimal(dealer.credit_metal or 0) - Decimal(dealer.debit_metal or 0))


async def balance(session: AsyncSession, dealer: Dealer, *, exclude_purchase_id: int | None = None) -> Balance:
    """Opening + every ledger entry of the dealer (optionally without one purchase's)."""
    stmt = select(func.coalesce(func.sum(DealerLedgerEntry.value), 0),
                  func.coalesce(func.sum(DealerLedgerEntry.metal), 0)).where(
        DealerLedgerEntry.dealer_id == dealer.id)
    if exclude_purchase_id is not None:
        stmt = stmt.where(~((DealerLedgerEntry.source_type == SOURCE_PURCHASE)
                            & (DealerLedgerEntry.source_id == exclude_purchase_id)))
    value, metal = (await session.execute(stmt)).one()
    ov, om = opening_of(dealer)
    return Balance(ov, om, money(value), Decimal(metal).quantize(_WT_Q, rounding=ROUND_HALF_UP))


async def balances_for(session: AsyncSession, dealers) -> dict[int, Balance]:
    """``balance`` of several dealers with ONE grouped query (a list page; no N+1).
    Every dealer given is in the result, with a zero ledger when it has no entry."""
    dealers = list(dealers)
    ids = [d.id for d in dealers]
    sums: dict[int, tuple[Decimal, Decimal]] = {}
    if ids:
        rows = await session.execute(
            select(DealerLedgerEntry.dealer_id,
                   func.coalesce(func.sum(DealerLedgerEntry.value), 0),
                   func.coalesce(func.sum(DealerLedgerEntry.metal), 0))
            .where(DealerLedgerEntry.dealer_id.in_(ids))
            .group_by(DealerLedgerEntry.dealer_id))
        sums = {dealer_id: (value, metal) for dealer_id, value, metal in rows}
    out: dict[int, Balance] = {}
    for d in dealers:
        value, metal = sums.get(d.id, (0, 0))
        ov, om = opening_of(d)
        out[d.id] = Balance(ov, om, money(value), Decimal(metal).quantize(_WT_Q, rounding=ROUND_HALF_UP))
    return out


async def ledger_total(session: AsyncSession, dealer_ids) -> tuple[Decimal, Decimal]:
    """Sum of the ledger entries of the dealers selected by ``dealer_ids`` (a subquery of
    dealer ids, e.g. every dealer matching a list's filters): value, metal."""
    value, metal = (await session.execute(
        select(func.coalesce(func.sum(DealerLedgerEntry.value), 0),
               func.coalesce(func.sum(DealerLedgerEntry.metal), 0))
        .where(DealerLedgerEntry.dealer_id.in_(dealer_ids)))).one()
    return money(value), Decimal(metal).quantize(_WT_Q, rounding=ROUND_HALF_UP)


async def purchase_entries(session: AsyncSession, purchase_id: int) -> list[DealerLedgerEntry]:
    return list((await session.execute(
        select(DealerLedgerEntry)
        .where(DealerLedgerEntry.source_type == SOURCE_PURCHASE, DealerLedgerEntry.source_id == purchase_id)
        .order_by(DealerLedgerEntry.id)
    )).scalars())


def _open(entries: list[DealerLedgerEntry]) -> list[DealerLedgerEntry]:
    """Entries not reversed (and not reversals themselves)."""
    reversed_ids = {e.reverses_id for e in entries if e.reverses_id is not None}
    return [e for e in entries if e.reverses_id is None and e.id not in reversed_ids]


async def purchase_movement(session: AsyncSession, purchase_id: int, dealer_id: int | None) -> tuple[Decimal, Decimal]:
    """Net value and metal this purchase currently contributes to ``dealer_id``."""
    value, metal = _ZERO, _ZERO
    for e in await purchase_entries(session, purchase_id):
        if e.dealer_id == dealer_id:
            value += money(e.value)
            metal += Decimal(e.metal or 0)
    return money(value), metal.quantize(_WT_Q, rounding=ROUND_HALF_UP)


def outstanding_for(purchase) -> tuple[Decimal, Decimal]:
    """(value, metal) a purchase leaves outstanding with its dealer, by the rules:
    a posted Credit purchase under the settlement rules leaves its Net Payable value and
    its Settlement Pure Wt; anything else (Cash and Carry, a draft, a cancelled or a
    historical purchase) leaves nothing. Cash and Carry while silver settlement counts as two
    sales (owner 2026-12-26): the part of the dealer's invoice not paid in money, which the
    silver given on it settles (``purchases.silver``); 0 without silver."""
    if (purchase.calc_version != 2 or purchase.status != "posted"
            or not purchase.dealer_id):
        return _ZERO, _ZERO.quantize(_WT_Q, rounding=ROUND_HALF_UP)
    if purchase.business_model != CREDIT:
        return (money(invoice_total(purchase) - money(purchase.pay_amount)) if two_sales(purchase) else _ZERO), _ZERO.quantize(_WT_Q, rounding=ROUND_HALF_UP)
    return money(purchase.pay_amount), Decimal(purchase.settle_pure_wt or 0).quantize(_WT_Q, rounding=ROUND_HALF_UP)


def would_leave(purchase) -> tuple[Decimal, Decimal]:
    """What the purchase WOULD leave outstanding once posted (for a draft's preview)."""
    if purchase.calc_version != 2 or purchase.business_model != CREDIT:
        return _ZERO, _ZERO.quantize(_WT_Q, rounding=ROUND_HALF_UP)
    return money(purchase.pay_amount), Decimal(purchase.settle_pure_wt or 0).quantize(_WT_Q, rounding=ROUND_HALF_UP)


async def sync_purchase(
    session: AsyncSession, purchase, *, operation: str, actor: int | None, amendment_no: int | None = None,
) -> list[DealerLedgerEntry]:
    """Bring the ledger in line with the purchase's current state by APPENDING entries.

    ``operation``: OP_POST (posting), OP_AMEND (an amendment) or OP_CANCEL_REVERSAL (a
    cancellation; the purchase is already cancelled, so nothing stays outstanding).
    Idempotent: when the open entries already match the target, nothing is written.
    Runs inside the caller's transaction, so the purchase change and its ledger entries
    are committed (or rolled back) together."""
    entries = await purchase_entries(session, purchase.id)
    open_entries = _open(entries)
    value, metal = outstanding_for(purchase)
    target = (purchase.dealer_id, value, metal) if (value != 0 or metal != 0) else None
    current = [(e.dealer_id, money(e.value), Decimal(e.metal).quantize(_WT_Q, rounding=ROUND_HALF_UP)) for e in open_entries]
    if (target is None and not current) or (target is not None and current == [target]):
        return []
    reversal_op = OP_CANCEL_REVERSAL if operation == OP_CANCEL_REVERSAL else OP_AMEND_REVERSAL
    new: list[DealerLedgerEntry] = []
    ref = purchase.receipt_no or ""
    for e in open_entries:
        new.append(DealerLedgerEntry(
            dealer_id=e.dealer_id, entry_date=purchase.transaction_date,
            source_type=SOURCE_PURCHASE, source_id=purchase.id, source_ref=ref,
            operation=reversal_op, amendment_no=amendment_no,
            value=-money(e.value), metal=-Decimal(e.metal), reverses_id=e.id,
            narration=f"Reversal of {e.operation} entry #{e.id} ({ref})", created_by=actor,
        ))
    if target is not None:
        op = OP_POST if operation == OP_POST else OP_AMEND
        new.append(DealerLedgerEntry(
            dealer_id=purchase.dealer_id, entry_date=purchase.transaction_date,
            source_type=SOURCE_PURCHASE, source_id=purchase.id, source_ref=ref,
            operation=op, amendment_no=amendment_no, value=value, metal=metal,
            narration=(f"Credit purchase {ref} ({purchase.txn_adjust_type})" if purchase.business_model == CREDIT
                       else f"Cash and Carry purchase {ref}: the part settled with silver"), created_by=actor,
        ))
    session.add_all(new)
    await session.flush()
    return new

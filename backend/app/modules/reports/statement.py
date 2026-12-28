"""Dealer Ledger Account statement (owner 2026-12-20, point 7 of the Reporting Phase 2 review).

One dealer's ledger for a period (normally a financial year, 1 April to 31 March) in the usual
"Ledger Account" layout: the balance brought forward from before the period, every ledger entry of
the period with To (Debit) / By (Credit), the column totals, the closing balance on the side that
balances the account, and the grand totals.

Read-only. Every figure comes from ``dealers.history.history`` (the Transactions tab of Dealer
Details), so the brought forward, the entries and the closing are exactly the dealer ledger's:
posting date, posting order, reversals and amendments included; information rows (purchases with no
balance effect) are left out. Signs as everywhere in the dealer ledger: + Credit = the shop owes the
dealer, - Debit = the dealer owes the shop. Value (INR, 2 dp) and metal (pure g, 3 dp) are kept apart.
"""
import datetime as dt
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.list_query import MAX_PAGE_SIZE
from app.common.money import money
from app.core.exceptions import ValidationError
from app.modules.dealers import history
from app.modules.dealers.service import get_dealer

_ZERO = Decimal("0")
_WQ = Decimal("0.001")


def _w(v) -> Decimal:
    return Decimal(v or 0).quantize(_WQ)


class StatementLine(BaseModel):
    date: dt.date
    side: str                       # "To" (Debit) or "By" (Credit)
    particulars: str                # what happened ("Purchase posted", "Dealer Transaction posted"…)
    vch_type: str                   # the document type (Purchase, Dealer Transaction, Sale, Purchase Return)
    vch_no: str
    source_type: str
    source_id: int
    debit_value: Decimal
    credit_value: Decimal
    debit_metal: Decimal
    credit_metal: Decimal
    narration: str
    branch: str = ""                # with several branches
    can_open: bool = True


class StatementBalance(BaseModel):
    side: str                       # "To" when it sits in the Debit column, "By" in the Credit column
    value: Decimal                  # always >= 0
    metal: Decimal


class DealerStatement(BaseModel):
    dealer_id: int
    dealer_name: str
    dealer_code: str
    address_lines: list[str]
    gstin: str
    contact: str
    date_from: dt.date
    date_to: dt.date
    opening_value: Decimal          # signed balance brought forward (+ Cr / - Dr)
    opening_metal: Decimal
    closing_value: Decimal          # signed balance at the end of the period
    closing_metal: Decimal
    lines: list[StatementLine]
    # Column totals of the period's lines plus the opening (before the closing balance is added).
    total_debit_value: Decimal
    total_credit_value: Decimal
    total_debit_metal: Decimal
    total_credit_metal: Decimal
    # The closing balance as printed: on the side that makes both columns equal.
    closing_value_side: str
    closing_metal_side: str
    grand_total_value: Decimal
    grand_total_metal: Decimal
    has_metal: bool


def vch_type(source_type: str, source_label: str, value: Decimal, metal: Decimal) -> str:
    """The voucher type as a ledger account names it: a Dealer Transaction that credits the dealer (money or
    metal received from the dealer) is a Receipt, one that debits the dealer a Payment; a dealer sale bill is Sales."""
    if source_type == "dealer_txn":
        return "Receipt" if (value > 0 or (value == 0 and metal > 0)) else "Payment"
    if source_type == "sale":
        return "Sales"
    return source_label


def fy_bounds(day: dt.date) -> tuple[dt.date, dt.date]:
    """The financial year (1 April to 31 March) that ``day`` falls in."""
    start = dt.date(day.year if day.month >= 4 else day.year - 1, 4, 1)
    return start, dt.date(start.year + 1, 3, 31)


def _address(d) -> list[str]:
    parts = [d.address1, d.address2, d.landmark, d.taluk, d.district,
             " ".join(p for p in (d.state, d.pincode) if p)]
    return [p.strip() for p in parts if p and p.strip()]


async def dealer_statement(session: AsyncSession, dealer_id: int, date_from: dt.date,
                           date_to: dt.date) -> DealerStatement:
    if date_from > date_to:
        raise ValidationError(f"From date ({date_from:%d-%m-%Y}) is after To date ({date_to:%d-%m-%Y})",
                              details={"date_from": "From date is after To date."})
    dealer = await get_dealer(session, dealer_id)
    lines: list[StatementLine] = []
    page, first = 1, None
    while True:
        h = await history.history(session, dealer_id, history.LedgerHistoryParams(
            date_from=date_from, date_to=date_to, page=page, page_size=MAX_PAGE_SIZE))
        first = first or h
        for e in h.items:
            if e.kind != history.LEDGER:
                continue                        # information rows carry no Dr / Cr
            v, m = money(e.value), _w(e.metal)
            lines.append(StatementLine(
                date=e.posting_date, side="By" if (v > 0 or (v == 0 and m > 0)) else "To",
                particulars=e.operation_label, vch_type=vch_type(e.source_type, e.source_label, v, m), vch_no=e.source_ref,
                source_type=e.source_type, source_id=e.source_id,
                debit_value=money(-v) if v < 0 else money(0), credit_value=v if v > 0 else money(0),
                debit_metal=_w(-m) if m < 0 else _w(0), credit_metal=m if m > 0 else _w(0),
                narration=e.narration, branch=e.branch_name, can_open=e.can_open))
        if page * MAX_PAGE_SIZE >= h.total:
            break
        page += 1
    ov, om = money(first.brought_forward_value), _w(first.brought_forward_metal)
    cv, cm = money(first.closing_value), _w(first.closing_metal)
    dv = money(sum((x.debit_value for x in lines), _ZERO) + (-ov if ov < 0 else 0))
    cr = money(sum((x.credit_value for x in lines), _ZERO) + (ov if ov > 0 else 0))
    dm = _w(sum((x.debit_metal for x in lines), _ZERO) + (-om if om < 0 else 0))
    cmt = _w(sum((x.credit_metal for x in lines), _ZERO) + (om if om > 0 else 0))
    # The closing balance sits on the smaller side so both columns finish on the same total: a Debit
    # balance (the dealer owes) is written "By Closing Balance" in the Credit column, and the reverse.
    gv, gm = max(dv, cr), max(dm, cmt)
    has_metal = any(x.debit_metal or x.credit_metal for x in lines) or om != 0 or cm != 0
    return DealerStatement(
        dealer_id=dealer.id, dealer_name=dealer.name, dealer_code=dealer.unique_id or "",
        address_lines=_address(dealer), gstin=dealer.gstin_number or "", contact=dealer.contact_number or "",
        date_from=date_from, date_to=date_to, opening_value=ov, opening_metal=om, closing_value=cv,
        closing_metal=cm, lines=lines, total_debit_value=dv, total_credit_value=cr, total_debit_metal=dm,
        total_credit_metal=cmt, closing_value_side="By" if cv < 0 else "To",
        closing_metal_side="By" if cm < 0 else "To", grand_total_value=gv, grand_total_metal=gm,
        has_metal=has_metal)

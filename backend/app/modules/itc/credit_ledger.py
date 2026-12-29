"""The lines of the portal's Electronic Credit Ledger, typed by the Admin. They only show when credit was used (interest,
method B). Each line must follow from the one before; a wrong one is marked corrected and entered again."""
import datetime as dt
from decimal import Decimal

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.gst.service import lock_branch, values
from app.modules.itc.amounts import NONE, Tax
from app.modules.itc.models import ACTIVE, CORRECTED, CREDIT, GstCreditLedgerEntry

G = GstCreditLedgerEntry
ENTITY = "gst_credit_ledger_entry"


class LedgerRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    entry_date: dt.date
    line_no: int
    reference: str
    kind: str
    return_period: str | None
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    balance_cgst: Decimal
    balance_sgst: Decimal
    balance_igst: Decimal
    status: str
    reason: str
    follows: bool = True                       # its balance follows from the line before


async def _rows(session: AsyncSession, *where) -> list[G]:
    return list((await session.execute(select(G).where(*where).order_by(G.entry_date, G.line_no, G.id)
                                       .execution_options(populate_existing=True))).scalars())


def _balance(r: G) -> Tax:
    return Tax(r.balance_cgst, r.balance_sgst, r.balance_igst)


async def listing(session: AsyncSession) -> list[LedgerRow]:
    """The newest first."""
    out, before = [], None
    for r in await _rows(session):
        row = LedgerRow.model_validate(r)
        if r.status == ACTIVE:
            change = Tax.of(r) if r.kind == CREDIT else NONE.minus(Tax.of(r))
            row.follows = before is None or before.plus(change) == _balance(r)
            before = _balance(r)
        out.append(row)
    return out[::-1]


async def add(session: AsyncSession, *, day: dt.date, kind: str, amount: Tax, balance: Tax, reference: str, period: str | None,
              actor: int) -> None:
    await lock_branch(session)
    if day > business_today():
        raise ValidationError("The date cannot be in the future.", details={"field_errors": {"entry_date": "in the future"}})
    same = await _rows(session, G.entry_date == day)
    row = G(entry_date=day, line_no=max((r.line_no for r in same), default=0) + 1, reference=reference.strip(), kind=kind,
            return_period=period, **amount.heads(), **{f"balance_{k}": v for k, v in balance.heads().items()}, status=ACTIVE,
            created_by=actor)
    session.add(row)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError("A line of this day was entered at the same time. Load the page again.") from exc
    await record_audit(session, actor_user_id=actor, action="create", entity_type=ENTITY, entity_id=row.id, after=values(row))
    await session.commit()


async def correct(session: AsyncSession, entry_id: int, reason: str, actor: int) -> None:
    await lock_branch(session)
    row = await session.get(G, entry_id, populate_existing=True)
    if row is None or row.status != ACTIVE:
        raise NotFoundError("This line is not in force any more.")
    before = values(row)
    row.status, row.reason = CORRECTED, reason.strip()
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="correct", entity_type=ENTITY, entity_id=row.id, before=before,
                       after=values(row))
    await session.commit()

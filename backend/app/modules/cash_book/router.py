"""Cash Book and Cash Transfer endpoints. ``branches/guard.py``: a cash transfer is a record of both of its branches."""
import datetime as dt
from typing import Literal

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.list_query import MAX_PAGE_SIZE, SortParams
from app.core.database import get_session
from app.modules.cash_book import service, transfers, views
from app.modules.cash_book.schemas import (
    BelowZero,
    AcceptIn,
    AmountIn,
    CashBookOut,
    CashRow,
    CashTransferOut,
    CashTransferPage,
    CountIn,
    EntryIn,
    NowOut,
    OpeningIn,
    ReasonIn,
    SendIn,
    StepIn,
)
from app.modules.reports.service import period
from app.rbac.models import User

book_router = APIRouter(prefix="/cash-book", tags=["cash-book"])
transfer_router = APIRouter(prefix="/cash-transfers", tags=["cash-transfers"])

KEY = Header(None, alias="Idempotency-Key")
SETTLE_CODE = "cash_book:settle"
READ, COUNT, SETTLE = require_permission("cash_book:read"), require_permission("cash_book:count"), require_permission(SETTLE_CODE)
SEE, SEND, RECEIVE, CALL_BACK, CLOSE = (require_permission(f"cash_transfer:{x}") for x in ("read", "send", "receive", "call_back", "settle"))


# ------------------------------------------------------------------ Cash Book
@book_router.get("", response_model=CashBookOut)
async def cash_book(date_from: dt.date, date_to: dt.date, session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await views.book(session, date_from, date_to)


@book_router.get("/now", response_model=NowOut)
async def cash_now(session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await views.now(session)


@book_router.get("/below-zero", response_model=list[BelowZero])
async def cash_below_zero(session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    """For the dashboard: the drawers of the branches shown that are below zero."""
    return await views.below_zero(session)


@book_router.get("/day", response_model=list[CashRow])
async def cash_day(day: dt.date, session: AsyncSession = Depends(get_session), user: User = Depends(READ)):
    period(day, day)
    return await views.day(session, day, user.effective_permission_codes)


@book_router.post("/opening", response_model=NowOut)
async def set_opening(body: OpeningIn, key: str | None = KEY, session: AsyncSession = Depends(get_session), user: User = Depends(SETTLE)):
    """The opening cash of the branch, once; later only its correction, with a reason."""
    await service.set_opening(session, body, user, key=key)
    return await views.now(session)


@book_router.post("/entries", response_model=NowOut)
async def add_entry(body: EntryIn, key: str | None = KEY, session: AsyncSession = Depends(get_session), user: User = Depends(COUNT)):
    await service.add_entry(session, body, user, key=key)
    return await views.now(session)


@book_router.post("/entries/{entry_id}/reverse", response_model=NowOut)
async def reverse_entry(entry_id: int, body: ReasonIn, key: str | None = KEY, session: AsyncSession = Depends(get_session),
                        user: User = Depends(COUNT)):
    await service.reverse_entry(session, entry_id, body, user, settle=bool({"*", SETTLE_CODE} & user.effective_permission_codes), key=key)
    return await views.now(session)


@book_router.post("/counts", response_model=NowOut)
async def add_count(body: CountIn, key: str | None = KEY, session: AsyncSession = Depends(get_session), user: User = Depends(COUNT)):
    """The drawer as counted now, beside what the ERP shows."""
    await service.add_count(session, body, user, key=key)
    return await views.now(session)


@book_router.post("/counts/{count_id}/accept", response_model=NowOut)
async def accept_count(count_id: int, body: AcceptIn, key: str | None = KEY, session: AsyncSession = Depends(get_session),
                       user: User = Depends(SETTLE)):
    await service.accept(session, count_id, body, user, key=key)
    return await views.now(session)


# ------------------------------------------------------------------ Cash Transfer
@transfer_router.get("", response_model=CashTransferPage)
async def list_transfers(tab: Literal["open", "all"] = "all", search: str | None = Query(None, max_length=100), page: int = Query(1, ge=1),
                         page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE), sort: SortParams = Depends(),
                         session: AsyncSession = Depends(get_session), _: User = Depends(SEE)):
    return await transfers.page(session, open_only=tab == "open", search=search, sort=sort, number=page, size=page_size)


@transfer_router.get("/{transfer_id}", response_model=CashTransferOut)
async def get_transfer(transfer_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(SEE)):
    return await transfers.detail(session, transfer_id)


@transfer_router.post("", response_model=CashTransferOut, status_code=201)
async def send(body: SendIn, key: str | None = KEY, session: AsyncSession = Depends(get_session), user: User = Depends(SEND)):
    return await transfers.detail(session, await transfers.send(session, body, user, key=key))


@transfer_router.post("/{transfer_id}/receive", response_model=CashTransferOut)
async def receive(transfer_id: int, body: AmountIn, key: str | None = KEY, session: AsyncSession = Depends(get_session),
                  user: User = Depends(RECEIVE)):
    return await transfers.detail(session, await transfers.receive(session, transfer_id, body, user, key=key))


@transfer_router.post("/{transfer_id}/call-back", response_model=CashTransferOut)
async def call_back(transfer_id: int, body: StepIn, key: str | None = KEY, session: AsyncSession = Depends(get_session),
                    user: User = Depends(CALL_BACK)):
    return await transfers.detail(session, await transfers.call_back(session, transfer_id, body, user, key=key))


@transfer_router.post("/{transfer_id}/return", response_model=CashTransferOut)
async def take_back(transfer_id: int, body: AmountIn, key: str | None = KEY, session: AsyncSession = Depends(get_session),
                    user: User = Depends(CALL_BACK)):
    """The money is back at the sending branch, as counted there."""
    return await transfers.detail(session, await transfers.take_back(session, transfer_id, body, user, key=key))


@transfer_router.post("/{transfer_id}/difference", response_model=CashTransferOut)
async def never_found(transfer_id: int, body: StepIn, key: str | None = KEY, session: AsyncSession = Depends(get_session),
                      user: User = Depends(CLOSE)):
    return await transfers.detail(session, await transfers.never_found(session, transfer_id, body, user, key=key))


@transfer_router.post("/{transfer_id}/found", response_model=CashTransferOut)
async def found(transfer_id: int, body: StepIn, key: str | None = KEY, session: AsyncSession = Depends(get_session), user: User = Depends(CLOSE)):
    return await transfers.detail(session, await transfers.found(session, transfer_id, body, user, key=key))

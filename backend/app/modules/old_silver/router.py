"""Old Silver Process and Shop Metal Stock endpoints (ERP-DEV-087, owner-approved 2026-12-17).
Exchange values and Purchase Values are sent only to holders of ``sale:view_cost``."""
import datetime as dt
from typing import Literal

from fastapi import APIRouter, Depends, Header, Query, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.list_query import MAX_PAGE_SIZE, SortParams, order_for, user_name_of
from app.core.database import get_session
from app.modules.branches import service as branches
from app.modules.metal_stock import service as metal
from app.modules.old_silver import service
from app.modules.old_silver.models import MELTING, RECEIPT
from app.modules.old_silver.schemas import (
    BatchCancel,
    BatchCreate,
    BatchDetail,
    ExchangeList,
    LineClose,
    MeltingProcess,
    MetalAdjust,
    MetalEntry,
    MetalSummary,
    MovementOut,
    OldSilverTagRequest,
    OldSilverTagResult,
    PagedBatches,
    PagedMovements,
    ProcessStatus,
)
from app.rbac.models import User

router = APIRouter(prefix="/old-silver", tags=["old-silver"])
metal_router = APIRouter(prefix="/shop-metal", tags=["shop-metal"])

CAN_READ = require_permission("old_silver:read", "old_silver:process")
CAN_PROCESS = require_permission("old_silver:process")
CAN_READ_METAL = require_permission("shop_metal:read", "shop_metal:adjust")
CAN_ADJUST_METAL = require_permission("shop_metal:adjust")


def _cost(user: User) -> bool:
    codes = user.effective_permission_codes
    return "*" in codes or "sale:view_cost" in codes


def _hide_values(out: ExchangeList, user: User) -> ExchangeList:
    if not _cost(user):
        for x in out.items:
            x.value = None
        for t in out.totals.values():
            t.value = None
    return out


@router.get("/items", response_model=ExchangeList)
async def items(status: ProcessStatus | None = None, date_from: dt.date | None = None, date_to: dt.date | None = None,
                search: str | None = None, page: int = Query(1, ge=1),
                page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE), sort: SortParams = Depends(),
                session: AsyncSession = Depends(get_session), user: User = Depends(CAN_READ)):
    """Exchange old silver of active bills (not the shop's own pieces), with its process status."""
    out = await service.exchange_items(session, status=status, date_from=date_from, date_to=date_to, search=search,
                                       page=page, page_size=page_size, sort=sort, cost=_cost(user))
    return _hide_values(out, user)


@router.get("/batches", response_model=PagedBatches)
async def batches(kind: Literal["melting", "receipt"] | None = None, status: str | None = None,
                  date_from: dt.date | None = None, date_to: dt.date | None = None, search: str | None = None,
                  page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
                  sort: SortParams = Depends(),
                  session: AsyncSession = Depends(get_session), user: User = Depends(CAN_READ)):
    rows, total = await service.list_batches(session, kind=kind, status=status, date_from=date_from, date_to=date_to,
                                             search=search, page=page, page_size=page_size, can_cost=_cost(user),
                                             sort=sort)
    return PagedBatches(items=rows, total=total, page=page, page_size=page_size)


@router.get("/batches/{batch_id}", response_model=BatchDetail)
async def batch(batch_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(CAN_READ)):
    return await service.detail(session, batch_id, can_cost=_cost(user))


async def _create(kind: str, body: BatchCreate, response: Response, session: AsyncSession, user: User,
                  key: str | None) -> BatchDetail:
    batch_id, replayed = await service.create_batch(session, kind, body, user.id, await branches.current_id(session),
                                                    idempotency_key=key)
    response.status_code = 200 if replayed else 201
    return await service.detail(session, batch_id, can_cost=_cost(user))


@router.post("/melting", response_model=BatchDetail, status_code=201)
async def create_melting(body: BatchCreate, response: Response, session: AsyncSession = Depends(get_session),
                         user: User = Depends(CAN_PROCESS),
                         idempotency_key: str | None = Header(None, alias="Idempotency-Key")):
    """A Melting entry of the selected exchange items (Processing Pending until processed)."""
    return await _create(MELTING, body, response, session, user, idempotency_key)


@router.post("/receipts", response_model=BatchDetail, status_code=201)
async def create_receipt(body: BatchCreate, response: Response, session: AsyncSession = Depends(get_session),
                         user: User = Depends(CAN_PROCESS),
                         idempotency_key: str | None = Header(None, alias="Idempotency-Key")):
    """An Old Silver Receipt: the selected exchange items, to be retagged for sale."""
    return await _create(RECEIPT, body, response, session, user, idempotency_key)


@router.post("/melting/{batch_id}/process", response_model=BatchDetail)
async def process(batch_id: int, body: MeltingProcess, session: AsyncSession = Depends(get_session),
                  user: User = Depends(CAN_PROCESS)):
    """Confirm the recovered Pure Weight: the items become Processed and the metal enters the stock."""
    await service.process_melting(session, batch_id, body, user.id)
    return await service.detail(session, batch_id, can_cost=_cost(user))


@router.post("/batches/{batch_id}/cancel", response_model=BatchDetail)
async def cancel(batch_id: int, body: BatchCancel, session: AsyncSession = Depends(get_session),
                 user: User = Depends(CAN_PROCESS)):
    """Cancel (reason required): its items are released for processing again."""
    await service.cancel_batch(session, batch_id, body, user.id)
    return await service.detail(session, batch_id, can_cost=_cost(user))


@router.post("/receipts/{batch_id}/lines/{line_id}/tag", response_model=OldSilverTagResult, status_code=201)
async def tag(batch_id: int, line_id: int, body: OldSilverTagRequest, response: Response,
              session: AsyncSession = Depends(get_session), user: User = Depends(CAN_PROCESS),
              idempotency_key: str | None = Header(None, alias="Idempotency-Key")):
    result, replayed = await service.tag_line(session, batch_id, line_id, body, user.id, await branches.current_id(session),
                                              idempotency_key=idempotency_key, can_cost=_cost(user))
    response.status_code = 200 if replayed else 201
    return result


@router.post("/receipts/{batch_id}/lines/{line_id}/close", response_model=BatchDetail)
async def close(batch_id: int, line_id: int, body: LineClose, session: AsyncSession = Depends(get_session),
                user: User = Depends(CAN_PROCESS)):
    """Close a line with weight left untagged (reason required)."""
    await service.close_line(session, batch_id, line_id, body, user.id)
    return await service.detail(session, batch_id, can_cost=_cost(user))


# ------------------------------------------------------------------ Shop Metal Stock
@metal_router.get("", response_model=MetalSummary)
async def metal_summary(session: AsyncSession = Depends(get_session), _: User = Depends(CAN_READ_METAL)):
    s = await metal.summary(session)
    return MetalSummary(balance=s["balance"], activated_at=s["activated_at"], opening_set=s["opening_set"])


@metal_router.get("/movements", response_model=PagedMovements)
async def movements(date_from: dt.date | None = None, date_to: dt.date | None = None,
                    source_type: Literal["opening", "adjustment", "melting", "dealer_transaction"] | None = None,
                    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
                    sort: SortParams = Depends(),
                    session: AsyncSession = Depends(get_session), _: User = Depends(CAN_READ_METAL)):
    M = metal.M
    rows, total = await metal.movements(session, date_from=date_from, date_to=date_to, source_type=source_type,
                                        page=page, page_size=page_size, order=order_for(sort, {
                                            "movement_date": M.movement_date, "source": M.source_type,
                                            "reference": M.reference, "gross_wt": M.gross_wt,
                                            "purity_pct": M.purity_pct, "pure_wt": M.pure_wt,
                                            "balance_after": M.balance_after, "reason": M.reason,
                                            "created_by_name": user_name_of(M.created_by)}, [M.id.desc()], [M.id]))
    ids = {m.created_by for m in rows if m.created_by}
    names = dict((await session.execute(select(User.id, User.full_name).where(User.id.in_(ids)))).all()) if ids else {}
    items = [MovementOut.model_validate(m).model_copy(update={"created_by_name": names.get(m.created_by, "")})
             for m in rows]
    return PagedMovements(items=items, total=total, page=page, page_size=page_size)


@metal_router.post("/opening", response_model=MovementOut, status_code=201)
async def opening(body: MetalEntry, session: AsyncSession = Depends(get_session),
                  user: User = Depends(CAN_ADJUST_METAL)):
    """The opening Shop Metal Stock (once; reason required)."""
    m = await metal.set_opening(session, pure=body.pure_wt, gross=body.gross_wt, purity=body.purity_pct,
                                day=body.movement_date, reason=body.reason, actor=user.id)
    return MovementOut.model_validate(m)


@metal_router.post("/adjustments", response_model=MovementOut, status_code=201)
async def adjustment(body: MetalAdjust, session: AsyncSession = Depends(get_session),
                     user: User = Depends(CAN_ADJUST_METAL)):
    """An audited addition or reduction (reason required); never below zero."""
    m = await metal.adjust(session, direction=body.direction, pure=body.pure_wt, gross=body.gross_wt,
                           purity=body.purity_pct, day=body.movement_date, reason=body.reason, actor=user.id)
    return MovementOut.model_validate(m)

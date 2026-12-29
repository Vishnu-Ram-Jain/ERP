"""Stock Transfer endpoints. ``branches/guard.py``: a transfer is a record of the sending and of the receiving branch."""
from typing import Literal

from fastapi import APIRouter, Depends, Header, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.list_query import MAX_PAGE_SIZE, SortParams
from app.core.database import get_session
from app.core.exceptions import PermissionDeniedError
from app.modules.branches import service as branches
from app.modules.inventory.service import can_view_cost
from app.modules.transfers import goods, loss, service, views
from app.modules.transfers.models import DRAFT, METAL, OLD_SILVER, PIECE, REPAIR
from app.modules.transfers.schemas import (
    ArrivedIn,
    ChallanOut,
    CheckOut,
    DraftIn,
    DraftUpdate,
    GoodsOut,
    LinesIn,
    PurchaseHere,
    ReasonIn,
    RequestIn,
    SettleRepairIn,
    TransferOut,
    TransferPage,
    VersionIn,
    Waiting,
)
from app.rbac.models import User

router = APIRouter(prefix="/stock-transfers", tags=["stock-transfers"])

SETTLE_CODE, DISPATCH_CODE, REQUEST_CODE = "stock_transfer:settle", "stock_transfer:dispatch", "stock_transfer:request"
READ_CODE, CASH_CODE = "stock_transfer:read", "cash_transfer:read"
READ = require_permission(READ_CODE)
REQUEST = require_permission(REQUEST_CODE)
DISPATCH = require_permission(DISPATCH_CODE)
CANCEL = require_permission(REQUEST_CODE, DISPATCH_CODE)
RECEIVE = require_permission("stock_transfer:receive")
CALL_BACK = require_permission("stock_transfer:call_back")
SETTLE = require_permission(SETTLE_CODE)
KEY = Header(None, alias="Idempotency-Key")


def _may(user: User, code: str) -> bool:
    return bool({"*", code} & user.effective_permission_codes)


async def _out(session: AsyncSession, transfer_id: int, user: User) -> TransferOut:
    return await views.detail(session, transfer_id, cost=can_view_cost(user.effective_permission_codes))


@router.get("", response_model=TransferPage)
async def list_transfers(tab: Literal["to_send", "on_the_way", "to_receive", "differences", "all"] = "all", search: str | None = None,
                         sort_by: str | None = None, sort_dir: str = Query("desc", pattern="^(asc|desc)$"), page: int = Query(1, ge=1),
                         page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE), session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    sort = SortParams(sort_by=sort_by, sort_dir=sort_dir) if sort_by else None
    return await views.page(session, tab=tab, search=search, sort=sort, number=page, size=page_size)


@router.get("/waiting", response_model=Waiting)
async def waiting(session: AsyncSession = Depends(get_session), user: User = Depends(require_permission(READ_CODE, CASH_CODE))):
    return await views.waiting(session, goods=_may(user, READ_CODE), cash=_may(user, CASH_CODE))


@router.get("/check", response_model=CheckOut)
async def check(session: AsyncSession = Depends(get_session), _: User = Depends(SETTLE)):
    """The comparison of all branches, on the way and lost with what was purchased."""
    return await views.check(session)


@router.get("/goods", response_model=list[GoodsOut])
async def find_goods(kind: Literal["piece", "untagged", "metal", "old_silver", "repair"], q: str = Query("", max_length=60),
                     session: AsyncSession = Depends(get_session), _: User = Depends(DISPATCH)):
    """What this branch can send: a scanned Tag Number, the untagged lines of a Purchase ID, its silver, old silver or repair items."""
    here = await branches.current_id(session)
    if kind == PIECE:
        return [await goods.piece(session, q.strip(), here)]
    if kind in (METAL, OLD_SILVER, REPAIR):
        return await {METAL: goods.metal, OLD_SILVER: goods.old_silver, REPAIR: goods.repairs}[kind](session, here)
    return await goods.of_purchase(session, q, here)


@router.get("/purchases", response_model=list[PurchaseHere])
async def purchases_here(q: str = Query("", max_length=40), session: AsyncSession = Depends(get_session), _: User = Depends(DISPATCH)):
    """Purchase IDs to choose from: those with untagged goods in this branch."""
    return await goods.purchases(session, q, await branches.current_id(session))


@router.post("/requests", response_model=TransferOut, status_code=201)
async def request(body: RequestIn, response: Response, key: str | None = KEY, session: AsyncSession = Depends(get_session),
                  user: User = Depends(REQUEST)):
    """Ask another branch for goods. No stock changes."""
    transfer_id, again = await service.request(session, body, user, key=key)
    response.status_code = 200 if again else 201
    return await _out(session, transfer_id, user)


@router.post("", response_model=TransferOut, status_code=201)
async def create(body: DraftIn, response: Response, key: str | None = KEY, session: AsyncSession = Depends(get_session),
                 user: User = Depends(DISPATCH)):
    """A draft: no number, no stock change."""
    transfer_id, again = await service.create(session, body, user, key=key)
    response.status_code = 200 if again else 201
    return await _out(session, transfer_id, user)


@router.get("/{transfer_id}", response_model=TransferOut)
async def get_transfer(transfer_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(READ)):
    return await _out(session, transfer_id, user)


@router.get("/{transfer_id}/challan", response_model=ChallanOut)
async def challan(transfer_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await views.challan(session, transfer_id)


@router.put("/{transfer_id}", response_model=TransferOut)
async def update(transfer_id: int, body: DraftUpdate, session: AsyncSession = Depends(get_session), user: User = Depends(DISPATCH)):
    return await _out(session, await service.update_draft(session, transfer_id, body, user), user)


@router.post("/{transfer_id}/cancel", response_model=TransferOut)
async def cancel(transfer_id: int, body: ReasonIn, key: str | None = KEY, session: AsyncSession = Depends(get_session),
                 user: User = Depends(CANCEL)):
    """A request or a draft. After the dispatch the goods are called back instead."""
    if (await service.load(session, transfer_id)).status == DRAFT and not _may(user, DISPATCH_CODE):
        raise PermissionDeniedError("Only a person who may send goods can cancel a draft.")
    return await _out(session, await service.cancel(session, transfer_id, body, user, key=key), user)


@router.post("/{transfer_id}/dispatch", response_model=TransferOut)
async def dispatch(transfer_id: int, body: VersionIn, key: str | None = KEY, session: AsyncSession = Depends(get_session),
                   user: User = Depends(DISPATCH)):
    return await _out(session, await service.dispatch(session, transfer_id, body, user, key=key), user)


@router.post("/{transfer_id}/receive", response_model=TransferOut)
async def receive(transfer_id: int, body: ArrivedIn, key: str | None = KEY, session: AsyncSession = Depends(get_session),
                  user: User = Depends(RECEIVE)):
    return await _out(session, await service.arrive(session, transfer_id, body, user, key=key, settle=_may(user, SETTLE_CODE), back=False), user)


@router.post("/{transfer_id}/call-back", response_model=TransferOut)
async def call_back(transfer_id: int, body: ReasonIn, key: str | None = KEY, session: AsyncSession = Depends(get_session),
                    user: User = Depends(CALL_BACK)):
    return await _out(session, await service.call_back(session, transfer_id, body, user, key=key), user)


@router.post("/{transfer_id}/return", response_model=TransferOut)
async def confirm_return(transfer_id: int, body: ArrivedIn, key: str | None = KEY, session: AsyncSession = Depends(get_session),
                         user: User = Depends(CALL_BACK)):
    """The goods are back at the sending branch: scanned, counted or weighed there."""
    return await _out(session, await service.arrive(session, transfer_id, body, user, key=key, settle=_may(user, SETTLE_CODE), back=True), user)


@router.post("/{transfer_id}/difference", response_model=TransferOut)
async def accept_difference(transfer_id: int, body: LinesIn, key: str | None = KEY, session: AsyncSession = Depends(get_session),
                            user: User = Depends(SETTLE)):
    return await _out(session, await loss.accept_difference(session, transfer_id, body, user, key=key), user)


@router.post("/{transfer_id}/write-off", response_model=TransferOut)
async def write_off(transfer_id: int, body: LinesIn, key: str | None = KEY, session: AsyncSession = Depends(get_session),
                    user: User = Depends(SETTLE)):
    return await _out(session, await loss.write_off(session, transfer_id, body, user, key=key), user)


@router.post("/{transfer_id}/found", response_model=TransferOut)
async def found(transfer_id: int, body: LinesIn, key: str | None = KEY, session: AsyncSession = Depends(get_session),
                user: User = Depends(SETTLE)):
    """A loss is taken back: the goods are on the way again."""
    return await _out(session, await loss.reverse(session, transfer_id, body, user, key=key), user)


@router.post("/{transfer_id}/settle-repair", response_model=TransferOut)
async def settle_repair(transfer_id: int, body: SettleRepairIn, key: str | None = KEY, session: AsyncSession = Depends(get_session),
                        user: User = Depends(SETTLE)):
    return await _out(session, await loss.settle_repair(session, transfer_id, body, user, key=key), user)

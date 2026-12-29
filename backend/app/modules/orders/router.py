"""Product Order endpoints. Tagging an order also needs ``inventory:create``; delivering it is a sale
(``sale:create``, ``POST /sales`` with ``order_id``)."""
import datetime as dt

from fastapi import APIRouter, Depends, File, Header, Query, Response, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.list_query import MAX_PAGE_SIZE, ListParams
from app.core.database import get_session
from app.core.exceptions import PermissionDeniedError
from app.core.uploads import discard, file_response, store_image
from app.modules.branches import service as branches
from app.modules.orders import reservations as res
from app.modules.orders import service, tagging
from app.modules.orders.schemas import (
    AdvanceIn, DeliveryContext, LinkIn, MakerIn, OrderCancel, OrderCreate, OrderDashboard, OrderDetail, OrderReceipt,
    OrderSuggestion, OrderTagRequest, OrderTagResult, OrderTagStatus, OrderUpdate, PagedOrders, ReasonIn, ReleaseIn,
)
from app.rbac.models import User

router = APIRouter(prefix="/orders", tags=["orders"])
READ = require_permission("order:read")
CREATE = require_permission("order:create")
UPDATE = require_permission("order:update")
CANCEL = require_permission("order:cancel")


def needs(user: User, *codes: str) -> None:
    """``require_permission`` accepts any one of its codes; these are ALL needed."""
    have = set(user.effective_permission_codes)
    missing = [c for c in codes if c not in have and "*" not in have]
    if missing:
        raise PermissionDeniedError(f"You also need the permission {', '.join(missing)} for this.")


def Key():
    return Header(default=None, alias="Idempotency-Key")


@router.get("", response_model=PagedOrders)
async def list_orders(
    search: str | None = None, sort_by: str | None = Query(None, max_length=40),
    sort_dir: str = Query("asc", pattern="^(asc|desc)$"),
    status: str | None = Query(None, pattern="^(open|ordered|in_progress|ready|delivered|cancelled)$"),
    due: str | None = Query(None, pattern="^(overdue|today|soon)$"),
    customer_id: int | None = Query(None, ge=1), employee_id: int | None = Query(None, ge=1),
    date_from: dt.date | None = None, date_to: dt.date | None = None,
    order_type: str | None = Query(None, pattern="^(new|repair)$"), from_others: bool = False,
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session), _: User = Depends(READ),
):
    params = ListParams(search=search, sort_by=sort_by, sort_dir=sort_dir, page=page, page_size=page_size)
    rows, total, summary = await service.list_orders(session, params, status=status, due=due, customer_id=customer_id,
                                                     employee_id=employee_id, date_from=date_from, date_to=date_to,
                                                     order_type=order_type, from_others=from_others)
    return PagedOrders(items=rows, total=total, page=page, page_size=page_size, summary=summary)


@router.get("/dashboard", response_model=OrderDashboard)
async def dashboard(session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await service.dashboard(session)


@router.get("/suggestions", response_model=list[OrderSuggestion])
async def suggestions(q: str = Query(..., max_length=20), session: AsyncSession = Depends(get_session),
                      _: User = Depends(READ)):
    """In Progress orders for the Tagging screen's search."""
    return await tagging.suggestions(session, q)


@router.get("/by-number/{order_no}", response_model=OrderDetail)
async def by_number(order_no: str, session: AsyncSession = Depends(get_session), user: User = Depends(READ)):
    return await service.detail(session, await tagging.id_of(session, order_no), user)


@router.post("/tag", response_model=OrderTagResult, status_code=201)
async def tag(body: OrderTagRequest, response: Response, idempotency_key: str | None = Key(),
              session: AsyncSession = Depends(get_session), user: User = Depends(UPDATE)):
    """Tag pieces acquired directly for an order item, with their cost and payment, and reserve them."""
    needs(user, "inventory:create")
    result, replayed = await tagging.tag(session, body, user, await branches.current_id(session),
                                         idempotency_key=idempotency_key)
    if replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return result


@router.get("/tag-requests/{idempotency_key}", response_model=OrderTagStatus)
async def tag_request(idempotency_key: str, session: AsyncSession = Depends(get_session), user: User = Depends(READ)):
    return await tagging.request_status(session, idempotency_key, user.id)


@router.post("", response_model=OrderDetail, status_code=201)
async def create(body: OrderCreate, response: Response, idempotency_key: str | None = Key(),
                 session: AsyncSession = Depends(get_session), user: User = Depends(CREATE)):
    order_id, replayed = await service.create(session, body, user, idempotency_key=idempotency_key)
    if replayed:
        response.status_code = 200
    return await service.detail(session, order_id, user)


@router.get("/{order_id}", response_model=OrderDetail)
async def get(order_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(READ)):
    return await service.detail(session, order_id, user)


@router.put("/{order_id}", response_model=OrderDetail)
async def update(order_id: int, body: OrderUpdate, idempotency_key: str | None = Key(),
                 session: AsyncSession = Depends(get_session), user: User = Depends(UPDATE)):
    await service.update(session, order_id, body, user, idempotency_key=idempotency_key)
    return await service.detail(session, order_id, user)


@router.post("/{order_id}/start", response_model=OrderDetail)
async def start(order_id: int, body: MakerIn, idempotency_key: str | None = Key(),
                session: AsyncSession = Depends(get_session), user: User = Depends(UPDATE)):
    await service.start(session, order_id, body, user, idempotency_key=idempotency_key)
    return await service.detail(session, order_id, user)


@router.post("/{order_id}/advances", response_model=OrderDetail)
async def advance(order_id: int, body: AdvanceIn, idempotency_key: str | None = Key(),
                  session: AsyncSession = Depends(get_session), user: User = Depends(UPDATE)):
    await service.add_advance(session, order_id, body, user, idempotency_key=idempotency_key)
    return await service.detail(session, order_id, user)


@router.post("/{order_id}/link", response_model=OrderDetail)
async def link(order_id: int, body: LinkIn, idempotency_key: str | None = Key(),
               session: AsyncSession = Depends(get_session), user: User = Depends(UPDATE)):
    """Reserve a piece already in stock."""
    needs(user, "inventory:create")
    await service.link_piece(session, order_id, body, user, idempotency_key=idempotency_key)
    return await service.detail(session, order_id, user)


@router.post("/{order_id}/release", response_model=OrderDetail)
async def release(order_id: int, body: ReleaseIn, idempotency_key: str | None = Key(),
                  session: AsyncSession = Depends(get_session), user: User = Depends(UPDATE)):
    await service.release_piece(session, order_id, body, user, idempotency_key=idempotency_key)
    return await service.detail(session, order_id, user)


@router.post("/{order_id}/acquisitions/{acquisition_id}/undo", response_model=OrderDetail)
async def undo_acquisition(order_id: int, acquisition_id: int, body: ReasonIn, idempotency_key: str | None = Key(),
                           session: AsyncSession = Depends(get_session), user: User = Depends(UPDATE)):
    """Correct a direct tagging entered by mistake (its pieces are voided, its payment reversed)."""
    needs(user, "inventory:delete")
    await tagging.undo(session, order_id, acquisition_id, body, user, idempotency_key=idempotency_key)
    return await service.detail(session, order_id, user)


@router.post("/{order_id}/cancel", response_model=OrderDetail)
async def cancel(order_id: int, body: OrderCancel, idempotency_key: str | None = Key(),
                 session: AsyncSession = Depends(get_session), user: User = Depends(CANCEL)):
    await service.cancel(session, order_id, body, user, idempotency_key=idempotency_key)
    return await service.detail(session, order_id, user)


@router.get("/{order_id}/receipt", response_model=OrderReceipt)
async def receipt(order_id: int, event_no: int | None = Query(None, ge=1),
                  session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await service.receipt(session, order_id, event_no)


@router.get("/{order_id}/delivery", response_model=DeliveryContext)
async def delivery(order_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(READ)):
    """Prefill of the Add Sale screen. Changes nothing."""
    needs(user, "sale:create")
    return await service.delivery_context(session, order_id, user)


@router.post("/{order_id}/photo", response_model=OrderDetail)
async def upload_photo(order_id: int, file: UploadFile = File(...), session: AsyncSession = Depends(get_session),
                       user: User = Depends(require_permission("order:create", "order:update"))):
    await res.load(session, order_id)
    key = await store_image(file, "order_photos", order_id)
    try:
        await service.set_photo(session, order_id, key, user.id)
    except Exception:
        discard(key)
        raise
    return await service.detail(session, order_id, user)


@router.get("/{order_id}/photo")
async def get_photo(order_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    o = await res.load(session, order_id)
    return file_response(o.photo_path, download_name=f"{o.order_no}-photo", attachment=False)

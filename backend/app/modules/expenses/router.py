import datetime as dt

from fastapi import APIRouter, Depends, File, Form, Header, Query, Response, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.list_query import MAX_PAGE_SIZE
from app.core.database import get_session
from app.core.uploads import discard, file_response, store_document
from app.modules.expenses import service
from app.modules.expenses.schemas import (
    CategoryIn, CategoryOut, ExpenseCancel, ExpenseDetail, ExpenseIn, ExpenseList, ExpenseUpdate, SubcategoryIn,
    SubcategoryOut,
)
from app.rbac.models import User

router = APIRouter(tags=["expenses"])
READ_META = require_permission("expense:read", "expense:create", "expense:edit", "expense_meta:manage")
MANAGE_META = require_permission("expense_meta:manage")
READ = require_permission("expense:read")
CREATE = require_permission("expense:create")
EDIT = require_permission("expense:edit")
CANCEL = require_permission("expense:cancel")
ATTACH = require_permission("expense:create", "expense:edit")


# ----------------------------------------------------------------- configuration
@router.get("/expense-categories", response_model=list[CategoryOut])
async def list_categories(session: AsyncSession = Depends(get_session), _: User = Depends(READ_META)):
    return await service.list_categories(session)


@router.post("/expense-categories", response_model=CategoryOut, status_code=201)
async def create_category(body: CategoryIn, session: AsyncSession = Depends(get_session),
                          user: User = Depends(MANAGE_META)):
    return await service.save_category(session, body, user.id)


@router.put("/expense-categories/{category_id}", response_model=CategoryOut)
async def update_category(category_id: int, body: CategoryIn, session: AsyncSession = Depends(get_session),
                          user: User = Depends(MANAGE_META)):
    return await service.save_category(session, body, user.id, category_id)


@router.get("/expense-subcategories", response_model=list[SubcategoryOut])
async def list_subcategories(session: AsyncSession = Depends(get_session), _: User = Depends(READ_META)):
    return await service.list_subcategories(session)


@router.post("/expense-subcategories", response_model=SubcategoryOut, status_code=201)
async def create_subcategory(body: SubcategoryIn, session: AsyncSession = Depends(get_session),
                             user: User = Depends(MANAGE_META)):
    return await service.save_subcategory(session, body, user.id)


@router.put("/expense-subcategories/{subcategory_id}", response_model=SubcategoryOut)
async def update_subcategory(subcategory_id: int, body: SubcategoryIn, session: AsyncSession = Depends(get_session),
                             user: User = Depends(MANAGE_META)):
    return await service.save_subcategory(session, body, user.id, subcategory_id)


# ----------------------------------------------------------------- expenses
@router.get("/expenses", response_model=ExpenseList)
async def list_expenses(
    date_from: dt.date | None = None, date_to: dt.date | None = None,
    category_id: int | None = Query(None, ge=1), subcategory_id: int | None = Query(None, ge=1),
    mode: str | None = None, status: str | None = None, search: str | None = None,
    sort_dir: str = Query("desc", pattern="^(asc|desc)$"), sort_by: str | None = Query(None, max_length=40),
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session), _: User = Depends(READ),
):
    return await service.list_expenses(
        session, date_from=date_from, date_to=date_to, category_id=category_id, subcategory_id=subcategory_id,
        mode=mode, status=status, search=search, page=page, page_size=page_size, sort_dir=sort_dir,
        sort_by=sort_by)


@router.get("/expenses/{expense_id}", response_model=ExpenseDetail)
async def get_expense(expense_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await service.detail(session, expense_id)


@router.post("/expenses", response_model=ExpenseDetail, status_code=201)
async def create_expense(
    body: ExpenseIn, response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    session: AsyncSession = Depends(get_session), user: User = Depends(CREATE),
):
    """Save an expense. ``Idempotency-Key`` (required): one key per new expense; a retry with the
    same key returns the saved expense (200) instead of saving it twice."""
    expense_id, replayed = await service.create(session, body, user.id, idempotency_key)
    if replayed:
        response.status_code = 200
    return await service.detail(session, expense_id)


@router.put("/expenses/{expense_id}", response_model=ExpenseDetail)
async def update_expense(expense_id: int, body: ExpenseUpdate, session: AsyncSession = Depends(get_session),
                         user: User = Depends(EDIT)):
    await service.update(session, expense_id, body, user.id)
    return await service.detail(session, expense_id)


@router.post("/expenses/{expense_id}/cancel", response_model=ExpenseDetail)
async def cancel_expense(expense_id: int, body: ExpenseCancel, session: AsyncSession = Depends(get_session),
                         user: User = Depends(CANCEL)):
    await service.cancel(session, expense_id, body, user.id)
    return await service.detail(session, expense_id)


@router.post("/expenses/{expense_id}/attachment", response_model=ExpenseDetail)
async def upload_attachment(
    expense_id: int, file: UploadFile = File(...), reason: str = Form(""),
    session: AsyncSession = Depends(get_session), user: User = Depends(ATTACH),
):
    """The receipt: JPEG / PNG / WebP (re-encoded) or PDF, validated and stored privately."""
    await service.get(session, expense_id)
    key = await store_document(file, "expense_receipts", expense_id)
    try:
        await service.set_attachment(session, expense_id, key, user.id, reason)
    except Exception:
        discard(key)          # refused (cancelled, no reason): don't keep the file
        raise
    return await service.detail(session, expense_id)


@router.get("/expenses/{expense_id}/attachment")
async def get_attachment(expense_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    """The receipt (authenticated; never a public URL)."""
    e = await service.get(session, expense_id)
    return file_response(e.attachment_path, download_name=f"{e.expense_no}-receipt", attachment=False)

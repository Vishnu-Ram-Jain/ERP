"""Reports (owner 2026-12-18). Each report checks its own permission on the server, so a user
without it gets neither the figures nor an export (exports are built from these responses)."""
import datetime as dt

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.core.database import get_session
from app.modules.reports import service
from app.modules.reports.schemas import DealerLedgerReport, ExpenseReport, ProfitLoss, PurchaseReport, SalesReport
from app.rbac.models import User

router = APIRouter(prefix="/reports", tags=["reports"])


def _has(user: User, code: str) -> bool:
    codes = user.effective_permission_codes
    return "*" in codes or code in codes


@router.get("/sales", response_model=SalesReport)
async def sales(date_from: dt.date, date_to: dt.date, group: str = Query("day", pattern="^(day|month)$"),
                session: AsyncSession = Depends(get_session), _: User = Depends(require_permission("sale:read"))):
    return await service.sales_report(session, date_from, date_to, group)


@router.get("/purchases", response_model=PurchaseReport)
async def purchases(date_from: dt.date, date_to: dt.date, dealer_id: int | None = Query(None, ge=1),
                    session: AsyncSession = Depends(get_session),
                    user: User = Depends(require_permission("purchase:read"))):
    return await service.purchase_report(session, date_from, date_to, dealer_id=dealer_id,
                                         with_returns=_has(user, "purchase_return:read"))


@router.get("/dealer-ledger", response_model=DealerLedgerReport)
async def dealer_ledger(date_from: dt.date, date_to: dt.date, session: AsyncSession = Depends(get_session),
                        _: User = Depends(require_permission("dealer:read"))):
    return await service.dealer_ledger_report(session, date_from, date_to)


@router.get("/expenses", response_model=ExpenseReport)
async def expenses(date_from: dt.date, date_to: dt.date, category_id: int | None = Query(None, ge=1),
                   subcategory_id: int | None = Query(None, ge=1), session: AsyncSession = Depends(get_session),
                   _: User = Depends(require_permission("expense:read"))):
    return await service.expense_report(session, date_from, date_to, category_id=category_id,
                                        subcategory_id=subcategory_id)


@router.get("/profit-loss", response_model=ProfitLoss)
async def profit_loss(date_from: dt.date, date_to: dt.date, session: AsyncSession = Depends(get_session),
                      _: User = Depends(require_permission("report:profit_loss"))):
    return await service.profit_loss(session, date_from, date_to)

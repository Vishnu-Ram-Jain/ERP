"""Reports (owner 2026-12-18). Each report checks its own permission on the server, so a user
without it gets neither the figures nor an export (exports are built from these responses)."""
import datetime as dt

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import get_current_user, require_permission
from app.common.list_query import MAX_PAGE_SIZE, ListParams, SortParams
from app.core.database import get_session
from app.core.exceptions import NotFoundError, ValidationError
from app.core.uploads import file_response
from app.modules.branches import service as branches
from app.modules.print_settings import service as print_settings
from app.modules.reports import across, daybook, details, outstanding, registers, service, statement, stock
from app.modules.reports.schemas import (
    AcrossReport, CreditMovements, CustomerOutstanding, ShopHeader, DayBook, DealerOutstandingReport, EmployeeSalesReport, MetalReport,
    OldSilverRegister, OutstandingBills, PurchaseRows, ReturnRows, SaleBillRows, StockReport,
)
from app.modules.sales.service import can_view_cost
from app.modules.reports.schemas import DealerLedgerReport, ExpenseReport, ProfitLoss, PurchaseReport, SalesReport
from app.modules.schemes import reports as scheme_reports
from app.modules.schemes import service as scheme_service
from app.modules.schemes.schemas import EmployeeRow as SchemeEmployeeRow
from app.modules.schemes.schemas import PagedChits, SchemePaged
from app.rbac.models import User

router = APIRouter(prefix="/reports", tags=["reports"])


def _has(user: User, code: str) -> bool:
    codes = user.effective_permission_codes
    return "*" in codes or code in codes


def sale_filter_params(
        party_type: str | None = Query(None, pattern="^(customer|dealer)$"), customer_id: int | None = Query(None, ge=1),
        dealer_id: int | None = Query(None, ge=1), employee_id: int | None = Query(None, ge=1), unassigned: bool = False,
        product_type_id: int | None = Query(None, ge=1), category_id: int | None = Query(None, ge=1),
        subcategory_id: int | None = Query(None, ge=1), section_id: int | None = Query(None, ge=1),
        delivery_status: str | None = Query(None, pattern="^(delivered|partly_delivered|not_delivered)$"),
        payment_status: str | None = Query(None, pattern="^(paid|partly_paid|unpaid)$"),
        status: str = Query("active", pattern="^(active|cancelled)$"), bill_no: str | None = Query(None, max_length=40),
        tag_number: str | None = Query(None, max_length=60), search: str | None = Query(None, max_length=100)) -> dict:
    return {k: v for k, v in locals().items() if v not in (None, "", False)}


@router.get("/sales", response_model=SalesReport)
async def sales(date_from: dt.date, date_to: dt.date, group: str = Query("day", pattern="^(day|month)$"),
                f: dict = Depends(sale_filter_params), session: AsyncSession = Depends(get_session),
                _: User = Depends(require_permission("sale:read"))):
    return await service.sales_report(session, date_from, date_to, group, f)


@router.get("/sales/bills", response_model=SaleBillRows)
async def sale_bills(date_from: dt.date, date_to: dt.date, f: dict = Depends(sale_filter_params),
                     page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
                     sort: SortParams = Depends(), session: AsyncSession = Depends(get_session), user: User = Depends(require_permission("sale:read"))):
    """Cost and markup only for sale:view_cost (also in the totals and the export built from this)."""
    p = service.period(date_from, date_to)
    return await details.sale_bills(session, p.date_from, p.date_to, f, cost=_has(user, "sale:view_cost"),
                                    page=page, page_size=page_size, sort=sort)


@router.get("/employee-sales", response_model=EmployeeSalesReport)
async def employee_sales(date_from: dt.date, date_to: dt.date, f: dict = Depends(sale_filter_params),
                         session: AsyncSession = Depends(get_session),
                         user: User = Depends(require_permission("sale:read"))):
    p = service.period(date_from, date_to)
    where = details.sale_filters(p.date_from, p.date_to, f, await branches.seen(session))
    cost = _has(user, "sale:view_cost")
    bad = await service.incomplete_bill_ids(session, where) if cost else set()
    return await registers.employee_sales(session, p, where, cost=cost, bad_ids=bad)


@router.get("/purchases", response_model=PurchaseReport)
async def purchases(date_from: dt.date, date_to: dt.date, dealer_id: int | None = Query(None, ge=1),
                    session: AsyncSession = Depends(get_session),
                    user: User = Depends(require_permission("purchase:read"))):
    return await service.purchase_report(session, date_from, date_to, dealer_id=dealer_id,
                                         with_returns=_has(user, "purchase_return:read"))


@router.get("/purchases/rows", response_model=PurchaseRows)
async def purchase_rows(date_from: dt.date, date_to: dt.date, dealer_id: int | None = Query(None, ge=1),
                        product_type_id: int | None = Query(None, ge=1), category_id: int | None = Query(None, ge=1),
                        subcategory_id: int | None = Query(None, ge=1), section_id: int | None = Query(None, ge=1),
                        business_model: str | None = Query(None, max_length=20),
                        status: str | None = Query(None, pattern="^(posted|cancelled)$"),
                        search: str | None = Query(None, max_length=100), page: int = Query(1, ge=1),
                        page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE), sort: SortParams = Depends(), session: AsyncSession = Depends(get_session),
                        _: User = Depends(require_permission("purchase:read"))):
    p = service.period(date_from, date_to)
    f = dict(dealer_id=dealer_id, product_type_id=product_type_id, category_id=category_id,
             subcategory_id=subcategory_id, section_id=section_id, business_model=business_model, status=status,
             search=search)
    return await details.purchase_rows(session, p.date_from, p.date_to, f, page=page, page_size=page_size, sort=sort)


@router.get("/purchases/returns", response_model=ReturnRows)
async def purchase_returns(date_from: dt.date, date_to: dt.date, dealer_id: int | None = Query(None, ge=1),
                           status: str | None = Query("active", pattern="^(active|cancelled)$"),
                           search: str | None = Query(None, max_length=100), page: int = Query(1, ge=1),
                           page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
                           sort: SortParams = Depends(), session: AsyncSession = Depends(get_session),
                           _: User = Depends(require_permission("purchase_return:read"))):
    p = service.period(date_from, date_to)
    return await details.return_rows(session, p.date_from, p.date_to,
                                     dict(dealer_id=dealer_id, status=status, search=search), page=page,
                                     page_size=page_size, sort=sort)


@router.get("/dealer-ledger", response_model=DealerLedgerReport)
async def dealer_ledger(date_from: dt.date, date_to: dt.date, dealer_id: int | None = Query(None, ge=1),
                        session: AsyncSession = Depends(get_session),
                        _: User = Depends(require_permission("dealer:read"))):
    """One dealer's entries with running balances: GET /dealers/{id}/ledger (Dealer Details)."""
    return await service.dealer_ledger_report(session, date_from, date_to, dealer_id)


@router.get("/dealer-ledger/statement", response_model=statement.DealerStatement)
async def dealer_ledger_statement(dealer_id: int = Query(ge=1), date_from: dt.date = Query(),
                                  date_to: dt.date = Query(), session: AsyncSession = Depends(get_session),
                                  _: User = Depends(require_permission("dealer:read"))):
    """One dealer's Ledger Account for a period, normally a financial year (owner 2026-12-20)."""
    return await statement.dealer_statement(session, dealer_id, date_from, date_to)


@router.get("/dealer-outstanding", response_model=DealerOutstandingReport)
async def dealer_outstanding(dealer_id: int | None = Query(None, ge=1), search: str | None = Query(None, max_length=100),
                             session: AsyncSession = Depends(get_session),
                             _: User = Depends(require_permission("dealer:read"))):
    """Current position (no as-of date)."""
    return await outstanding.dealer_outstanding(session, dealer_id=dealer_id, search=search)


@router.get("/customer-outstanding", response_model=CustomerOutstanding)
async def customer_outstanding(search: str | None = Query(None, max_length=100),
                               only: str | None = Query(None, pattern="^(receivable|credit)$"),
                               page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
                               sort: SortParams = Depends(), session: AsyncSession = Depends(get_session),
                               _: User = Depends(require_permission("sale:read"))):
    """Current position. Needs sale:read (bills and their amounts due) like the Sales list."""
    return await outstanding.customer_outstanding(session, search=search, only=only, page=page, page_size=page_size, sort=sort)


@router.get("/customer-outstanding/credits", response_model=CreditMovements)
async def customer_outstanding_credits(customer_id: int | None = Query(None, ge=1),
                                       search: str | None = Query(None, max_length=100), page: int = Query(1, ge=1),
                                       page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
                                       sort: SortParams = Depends(), session: AsyncSession = Depends(get_session),
                                       _: User = Depends(require_permission("sale:read"))):
    """Where the credit of customers holding credit came from (owner 2026-12-20). Same permission as the report."""
    return await outstanding.credit_movements(session, customer_id=customer_id, search=search, page=page,
                                              page_size=page_size, sort=sort)


@router.get("/customer-outstanding/bills", response_model=OutstandingBills)
async def customer_outstanding_bills(customer_id: int | None = Query(None, ge=1),
                                     bucket: str | None = Query(None, max_length=40),
                                     search: str | None = Query(None, max_length=100), page: int = Query(1, ge=1),
                                     page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
                                     sort: SortParams = Depends(), session: AsyncSession = Depends(get_session),
                                     _: User = Depends(require_permission("sale:read"))):
    if bucket and bucket not in outstanding.BUCKETS:
        raise ValidationError("Unknown ageing bucket.", details={"bucket": "Unknown ageing bucket."})
    items, total = await outstanding.outstanding_bills(session, customer_id=customer_id, bucket=bucket, search=search,
                                                       page=page, page_size=page_size, sort=sort)
    return OutstandingBills(total=total, items=items)


@router.get("/stock", response_model=StockReport)
async def stock_report(product_type_id: int | None = Query(None, ge=1), category_id: int | None = Query(None, ge=1),
                       subcategory_id: int | None = Query(None, ge=1), section_id: int | None = Query(None, ge=1),
                       purity_id: int | None = Query(None, ge=1), dealer_id: int | None = Query(None, ge=1),
                       source: str | None = Query(None, pattern="^(purchase|non_tag|old_silver|reacquired|order)$"),
                       age_bucket: str | None = Query(None, max_length=20), min_age: int | None = Query(None, ge=0, le=36500),
                       search: str | None = Query(None, max_length=100), page: int = Query(1, ge=1),
                       page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE), sort: SortParams = Depends(), session: AsyncSession = Depends(get_session),
                       user: User = Depends(require_permission("inventory:read"))):
    """Current stock. Cost, values and markup only for sale:view_cost."""
    if age_bucket and age_bucket not in [b[0] for b in stock.AGE_BUCKETS] + [stock.UNKNOWN_AGE]:
        raise ValidationError("Unknown age bucket.", details={"age_bucket": "Unknown age bucket."})
    f = dict(product_type_id=product_type_id, category_id=category_id, subcategory_id=subcategory_id,
             section_id=section_id, purity_id=purity_id, dealer_id=dealer_id, source=source, age_bucket=age_bucket,
             min_age=min_age, search=search)
    return await stock.stock_report(session, user.effective_permission_codes, f, page=page, page_size=page_size, sort=sort)


@router.get("/old-silver", response_model=OldSilverRegister)
async def old_silver_register(date_from: dt.date, date_to: dt.date, kind: str | None = Query(None, pattern="^(own|other)$"),
                              status: str | None = Query(None, pattern="^(received|processing|processed|restocked)$"),
                              search: str | None = Query(None, max_length=100), page: int = Query(1, ge=1),
                              page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
                              sort: SortParams = Depends(), session: AsyncSession = Depends(get_session),
                              user: User = Depends(require_permission("old_silver:read"))):
    """Exchange values and receipt costs only for sale:view_cost (the Old Silver Process rule)."""
    return await registers.old_silver_register(session, service.period(date_from, date_to),
                                               cost=_has(user, "sale:view_cost"), kind=kind, status=status,
                                               search=search, page=page, page_size=page_size, sort=sort)


@router.get("/shop-metal", response_model=MetalReport)
async def shop_metal(date_from: dt.date, date_to: dt.date,
                     source: str | None = Query(None, pattern="^(opening|adjustment|melting|dealer_transaction|transfer_out|transfer_in)$"),
                     page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
                     sort: SortParams = Depends(), session: AsyncSession = Depends(get_session), _: User = Depends(require_permission("shop_metal:read"))):
    return await registers.metal_report(session, service.period(date_from, date_to), source=source, page=page,
                                        page_size=page_size, sort=sort)


@router.get("/expenses", response_model=ExpenseReport)
async def expenses(date_from: dt.date, date_to: dt.date, category_id: int | None = Query(None, ge=1),
                   subcategory_id: int | None = Query(None, ge=1), session: AsyncSession = Depends(get_session),
                   _: User = Depends(require_permission("expense:read"))):
    return await service.expense_report(session, date_from, date_to, category_id=category_id,
                                        subcategory_id=subcategory_id)


@router.get("/shop-header", response_model=ShopHeader)
async def shop_header(session: AsyncSession = Depends(get_session), _: User = Depends(get_current_user)):
    """The header of every printed report and list (owner 2026-12-20): the shop name, address and GSTIN of the
    Bill Print Configuration, as printed on every invoice; the address of the branch shown, if it has its own. Any signed-in user; nothing else is returned."""
    here = await branches.seen(session)
    settings, _version, has_logo = await print_settings.current(session, branch_id=here[0] if len(here) == 1 else None)
    g = settings.general
    return ShopHeader(name=g.company_name, address=g.address, gstin=g.gstin, has_logo=bool(has_logo and g.show_logo), scope=await branches.scope(session))


@router.get("/shop-header/logo")
async def shop_logo(session: AsyncSession = Depends(get_session), _: User = Depends(get_current_user)):
    """The logo printed on every invoice, for the shop's other printed documents (owner 2026-12-22): the image only,
    and only while the Bill Print Configuration shows it. Any signed-in user; no other print setting is returned."""
    settings, _version, has_logo = await print_settings.current(session)
    r = await print_settings.row(session, print_settings.SALE_INVOICE) if has_logo and settings.general.show_logo else None
    if r is None or not r.logo_path:
        raise NotFoundError("No logo is shown on printed documents.")
    return file_response(r.logo_path, download_name="logo", attachment=False)


@router.get("/profit-loss", response_model=ProfitLoss)
async def profit_loss(date_from: dt.date, date_to: dt.date, session: AsyncSession = Depends(get_session),
                      _: User = Depends(require_permission("report:profit_loss"))):
    return await service.profit_loss(session, date_from, date_to)


@router.get("/day-book", response_model=DayBook)
async def day_book(date_from: dt.date, date_to: dt.date,
                   source: str | None = Query(None, pattern="^(sale|dealer_transaction|purchase|expense|order|order_cost|scheme|gst|cash_transfer)$"),
                   mode: str | None = Query(None, max_length=30), direction: str | None = Query(None, pattern="^(in|out)$"),
                   search: str | None = Query(None, max_length=100), page: int = Query(1, ge=1),
                   page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE), sort: SortParams = Depends(), session: AsyncSession = Depends(get_session),
                   user: User = Depends(require_permission(*[perm for _l, perm in daybook.SOURCES.values()]))):
    """Each money source only for a user who may read it (``daybook.SOURCES``)."""
    return await daybook.day_book(session, service.period(date_from, date_to), user.effective_permission_codes,
                                  source=source, mode=mode, search=search, direction=direction, page=page,
                                  page_size=page_size, sort=sort)


@router.get("/across-branches", response_model=AcrossReport)
async def across_branches(date_from: dt.date, date_to: dt.date, way: str = Query("collected", pattern="^(collected|paid)$"),
                          search: str | None = Query(None, max_length=100), page: int = Query(1, ge=1),
                          page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE), sort: SortParams = Depends(), session: AsyncSession = Depends(get_session),
                          user: User = Depends(require_permission(*[daybook.SOURCES[s][1] for s in across.SOURCES]))):
    """Money one branch took or paid for another. Each source as in the Day Book, only for a user who may read it."""
    return await across.across(session, service.period(date_from, date_to), user.effective_permission_codes, way=way, search=search,
                               page=page, page_size=page_size, sort=sort)


# ================================================================== Savings Scheme reports (Batch D, owner 2026-12-23)
SCHEME = require_permission("report:scheme")


def scheme_paging(search: str | None = Query(None, max_length=100), sort_by: str | None = Query(None, max_length=40),
                  sort_dir: str = Query("asc", pattern="^(asc|desc)$"), page: int = Query(1, ge=1),
                  page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE)):
    return ListParams(search=search, sort_by=sort_by, sort_dir=sort_dir, page=page, page_size=page_size)


@router.get("/scheme/collections", response_model=SchemePaged)
async def scheme_collections(date_from: dt.date, date_to: dt.date, basis: str = Query("payment", pattern="^(payment|posting)$"),
                             entry_kind: str | None = Query(None, pattern="^(current|late|imported)$"),
                             mode: str | None = Query(None, max_length=30), kind: str | None = Query(None, pattern="^(money|weight)$"),
                             scheme_type_id: int | None = Query(None, ge=1), agent_id: int | None = Query(None, ge=1),
                             status: str | None = Query(None, pattern="^(active|cancelled)$"), params=Depends(scheme_paging),
                             session: AsyncSession = Depends(get_session), _: User = Depends(SCHEME)):
    return await scheme_reports.collections(session, date_from, date_to, params, basis=basis, entry_kind=entry_kind,
                                            mode=mode, kind=kind, scheme_type_id=scheme_type_id, agent_id=agent_id,
                                            status=status)


@router.get("/scheme/chits", response_model=PagedChits)
async def scheme_chits(view: str = Query(..., pattern="^(active|pending|maturity|gifts_pending)$"),
                       kind: str | None = Query(None, pattern="^(money|weight)$"), scheme_type_id: int | None = Query(None, ge=1),
                       employee_id: int | None = Query(None, ge=1),
                       progress: str | None = Query(None, pattern="^(overdue|awaiting|matured|maturity_passed)$"),
                       maturity_from: dt.date | None = None, maturity_to: dt.date | None = None,
                       params=Depends(scheme_paging), session: AsyncSession = Depends(get_session),
                       _: User = Depends(SCHEME)):
    """Active Schemes, Pending Instalments, Maturity Due and pending gifts: the chit list, active chits only."""
    if view == "pending":
        progress = "overdue"
    rows, total, summary = await scheme_service.list_chits(
        session, params, status="active", kind=kind, scheme_type_id=scheme_type_id, employee_id=employee_id,
        progress=progress, maturity_from=maturity_from if view == "maturity" else None,
        maturity_to=maturity_to if view == "maturity" else None, gift="pending" if view == "gifts_pending" else None,
        here=await branches.seen(session))
    if view == "pending":
        summary = {**summary, **{f"pending_{k}": v for k, v in (await scheme_reports.pending_summary(session)).items()}}
    return PagedChits(items=rows, total=total, page=params.page, page_size=params.page_size, summary=summary)


@router.get("/scheme/closures", response_model=SchemePaged)
async def scheme_closures(date_from: dt.date, date_to: dt.date,
                          closure_type: str | None = Query(None, pattern="^(maturity|early)$"),
                          basis: str | None = Query(None, pattern="^(INR|WEIGHT)$"), kind: str | None = Query(None, pattern="^(money|weight)$"),
                          status: str | None = Query(None, pattern="^(active|cancelled)$"), params=Depends(scheme_paging),
                          session: AsyncSession = Depends(get_session), _: User = Depends(SCHEME)):
    return await scheme_reports.closures(session, date_from, date_to, params, closure_type=closure_type, basis=basis,
                                         kind=kind, status=status)


@router.get("/scheme/disbursements", response_model=SchemePaged)
async def scheme_movements(date_from: dt.date, date_to: dt.date, kind: str | None = Query(None, pattern="^(use|reversal|refund)$"),
                           source_type: str | None = Query(None, pattern="^(sale|order)$"), params=Depends(scheme_paging),
                           session: AsyncSession = Depends(get_session), _: User = Depends(SCHEME)):
    return await scheme_reports.movements(session, date_from, date_to, params, kind=kind, source_type=source_type)


@router.get("/scheme/unused", response_model=SchemePaged)
async def scheme_unused(basis: str | None = Query(None, pattern="^(INR|WEIGHT)$"),
                        closure_type: str | None = Query(None, pattern="^(maturity|early)$"),
                        min_age: int | None = Query(None, ge=1, le=3650), params=Depends(scheme_paging),
                        session: AsyncSession = Depends(get_session), _: User = Depends(SCHEME)):
    return await scheme_reports.unused(session, params, basis=basis, closure_type=closure_type, min_age=min_age)


@router.get("/scheme/gifts", response_model=SchemePaged)
async def scheme_gifts(date_from: dt.date, date_to: dt.date, status: str | None = Query(None, pattern="^(issued|cancelled)$"),
                       source: str | None = Query(None, pattern="^(chit|sale)$"), params=Depends(scheme_paging),
                       session: AsyncSession = Depends(get_session), user: User = Depends(SCHEME)):
    """Every gift, given with a scheme chit or with a sale bill."""
    return await scheme_reports.gifts(session, date_from, date_to, params, status=status, source=source,
                                      can_cost=can_view_cost(user))


@router.get("/scheme/employees", response_model=list[SchemeEmployeeRow])
async def scheme_employees(date_from: dt.date, date_to: dt.date, session: AsyncSession = Depends(get_session),
                           _: User = Depends(SCHEME)):
    return await scheme_reports.employee_performance(session, date_from, date_to)


@router.get("/scheme/liability", response_model=SchemePaged)
async def scheme_liability(as_of: dt.date, kind: str | None = Query(None, pattern="^(money|weight)$"),
                           state: str | None = Query(None, pattern="^(open|matured|closed)$"),
                           scheme_type_id: int | None = Query(None, ge=1), settled: bool = False,
                           params=Depends(scheme_paging), session: AsyncSession = Depends(get_session),
                           _: User = Depends(SCHEME)):
    return await scheme_reports.liability(session, as_of, params, SortParams(sort_by=params.sort_by, sort_dir=params.sort_dir),
                                          kind=kind, state=state, scheme_type_id=scheme_type_id, settled=settled)

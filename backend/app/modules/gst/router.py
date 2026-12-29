"""Settings → GST: registration, code and rate reference, missing details, imported documents (GST Phase 1A)."""
import datetime as dt
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import get_current_user, require_permission
from app.common.dates import business_today
from app.common.gst_states import STATES
from app.common.list_query import MAX_PAGE_SIZE, ListParams
from app.core.database import get_session
from app.core.exceptions import NotFoundError
from app.core.uploads import file_response
from app.modules.customers.models import Customer
from app.modules.dealers.models import Dealer
from app.modules.gst import document_views, imports, metal, options, rate_change, sale_documents, service
from app.modules.gst.document_models import GstOption
from app.modules.gst.models import GstRate, ImportRecord
from app.modules.gst.reference import SILVER_CODES
from app.modules.gst.schemas import (
    AddressIn,
    BuyerState,
    ComparisonRow,
    ImportOut,
    ImportStatusIn,
    MissingOut,
    OptionIn,
    OptionOut,
    RateChangeIn,
    RateEdit,
    RateIn,
    RateOut,
    RegistrationIn,
    RegistrationOut,
    RegisterState,
    SilverCode,
)
from app.modules.schemes import gifts
from app.rbac.models import User

router = APIRouter(prefix="/gst", tags=["gst"])
READ = require_permission("gst:read")
CHANGE = require_permission("gst:settings")


@router.get("/states", response_model=dict[str, str])
async def states(_: User = Depends(get_current_user)):
    return STATES


@router.get("/gift-items", response_model=list[gifts.GiftItemOut])
async def list_gift_items(active_only: bool = False, session: AsyncSession = Depends(get_session),
                          user: User = Depends(require_permission("gst:read", "scheme_gift:issue"))):
    return await gifts.items(session, user, active_only=active_only)


@router.post("/gift-items", response_model=list[gifts.GiftItemOut], status_code=201)
async def add_gift_item(body: gifts.GiftItemIn, session: AsyncSession = Depends(get_session), user: User = Depends(CHANGE)):
    await gifts.save_item(session, body, user.id)
    return await gifts.items(session, user)


@router.put("/gift-items/{item_id}", response_model=list[gifts.GiftItemOut])
async def edit_gift_item(item_id: int, body: gifts.GiftItemIn, session: AsyncSession = Depends(get_session),
                         user: User = Depends(CHANGE)):
    await gifts.save_item(session, body, user.id, item_id)
    return await gifts.items(session, user)


@router.get("/registrations", response_model=list[RegistrationOut])
async def list_registrations(session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await service.registrations(session)


@router.post("/registrations", response_model=list[RegistrationOut], status_code=201)
async def add_registration(body: RegistrationIn, session: AsyncSession = Depends(get_session), user: User = Depends(CHANGE)):
    await service.add_registration(session, body, user.id)
    return await service.registrations(session)


@router.put("/registrations/{row_id}", response_model=list[RegistrationOut])
async def correct_registration(row_id: int, body: RegistrationIn, session: AsyncSession = Depends(get_session),
                               user: User = Depends(CHANGE)):
    await service.correct_registration(session, row_id, body, user.id)
    return await service.registrations(session)


@router.get("/rates", response_model=list[RateOut])
async def list_rates(session: AsyncSession = Depends(get_session), _: User = Depends(require_permission("product_meta:read"))) -> list[GstRate]:
    return await service.rates(session)


@router.post("/rates", response_model=RateOut, status_code=201)
async def add_rate(body: RateIn, session: AsyncSession = Depends(get_session), user: User = Depends(CHANGE)) -> GstRate:
    return await service.add_rate(session, body, user.id)


@router.put("/rates/{row_id}", response_model=RateOut)
async def edit_rate(row_id: int, body: RateEdit, session: AsyncSession = Depends(get_session), user: User = Depends(CHANGE)) -> GstRate:
    return await service.edit_rate(session, row_id, body, user.id)


@router.post("/rates/change", response_model=list[RateOut])
async def change_rate(body: RateChangeIn, session: AsyncSession = Depends(get_session), user: User = Depends(CHANGE)) -> list[GstRate]:
    """A new GST rate of the law, entered once: every code of the group and the tax rates of bills and purchases follow."""
    await rate_change.change(session, body.group, body.rate, body.valid_from, body.reason, body.reference, user.id)
    return await service.rates(session)


@router.get("/comparison", response_model=list[ComparisonRow])
async def comparison(on: dt.date | None = None, session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await service.comparison(session, on or business_today())


@router.get("/missing", response_model=MissingOut)
async def missing(session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await service.missing(session)


@router.get("/imports", response_model=list[ImportOut])
async def list_imports(status: str | None = None, session: AsyncSession = Depends(get_session), _: User = Depends(READ)) -> list[ImportRecord]:
    return await imports.listing(session, status)


@router.put("/imports/{record_id}", response_model=ImportOut)
async def set_import_status(record_id: int, body: ImportStatusIn, session: AsyncSession = Depends(get_session),
                            user: User = Depends(CHANGE)) -> ImportRecord:
    return await imports.set_status(session, record_id, body.gst_status, body.reason, user.id)


# ------------------------------------------------------------------ options (GST Phase 1B)
@router.get("/state", response_model=RegisterState)
async def register_state(on: dt.date | None = None, session: AsyncSession = Depends(get_session),
                         _: User = Depends(get_current_user)):
    """Whether the GST register runs, for the screens that behave differently from its start date on."""
    day = on or business_today()
    reg = await service.registration_on(session, day)
    return RegisterState(
        starts_on=await options.register_start(session), active=await options.register_active(session, day),
        register_on=await options.register_on(session), metal_two_supply=bool(await metal.two_supply(session, day)),
        reverse_charge=await options.reverse_charge_on(session, day), cash_limit=await options.cash_limit(session, day),
        today=business_today(), shop_state=reg.state_code if reg is not None else "",
        silver_codes=[SilverCode(code=r.code, description=r.description) for r in [
            await service.rate_on(session, c, day) for c in SILVER_CODES] if r is not None],
        silver_code=SILVER_CODES[0])


@router.get("/buyer", response_model=BuyerState)
async def buyer_state(party_type: Literal["customer", "dealer"], party_id: int, session: AsyncSession = Depends(get_session),
                      _: User = Depends(require_permission("sale:create"))):
    """The buyer's State and whether the address is recorded: Add Sale fills the tax type in from it."""
    if await session.get(Customer if party_type == "customer" else Dealer, party_id) is None:
        raise NotFoundError("Not found")
    party = await sale_documents.party_details(session, party_type, party_id)
    return BuyerState(state_code=party.state_code or "", address_missing=party.address_missing)


@router.get("/options", response_model=list[OptionOut])
async def list_options(session: AsyncSession = Depends(get_session), _: User = Depends(READ)) -> list[GstOption]:
    return await options.rows(session)


@router.post("/options", response_model=list[OptionOut], status_code=201)
async def set_option(body: OptionIn, session: AsyncSession = Depends(get_session), user: User = Depends(CHANGE)
                     ) -> list[GstOption]:
    await options.set_option(session, body.option_key, body.value, body.reason, user, body.valid_from)
    return await options.rows(session)


@router.get("/options/history", response_model=list[options.OptionChange])
async def option_history(session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await options.history(session)


# ------------------------------------------------------------------ tax documents (GST Phase 1B)
class PagedDocuments(BaseModel):
    items: list[document_views.DocumentRow]
    total: int
    page: int
    page_size: int
    totals: dict[str, Decimal]                 # of the issued documents that match


@router.get("/documents", response_model=PagedDocuments)
async def list_documents(
    search: str | None = None,
    sort_by: str | None = None,
    sort_dir: str = Query("desc", pattern="^(asc|desc)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    period: str | None = Query(None, pattern="^[0-9]{4}-[0-9]{2}$"),
    doc_type: str | None = Query(None, pattern="^(INV|CN|DN|MI|SI|PV)$"),
    status: str | None = Query(None, pattern="^(current|issued|superseded|cancelled)$"),
    statutory: bool | None = None,
    party_name: str | None = None,
    address_missing: bool = False,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(READ),
):
    params = ListParams(search=search, sort_by=sort_by, sort_dir=sort_dir, page=page, page_size=page_size)
    rows, total, totals = await document_views.listing(session, params, document_views.DocumentFilters(
        period=period, doc_type=doc_type, status=status, statutory=statutory, party_name=party_name,
        address_missing=address_missing))
    return PagedDocuments(items=rows, total=total, page=page, page_size=page_size, totals=totals)


@router.get("/documents/{document_id}", response_model=document_views.DocumentPrint)
async def print_document(document_id: int, session: AsyncSession = Depends(get_session),
                         user: User = Depends(get_current_user)):
    """The document as it was issued: its saved copy, never today's settings."""
    d = await document_views.load(session, document_id)
    document_views.may_read(user, d)
    return await document_views.printable(session, d)


@router.get("/documents/{document_id}/files/{kind}")
async def document_file(document_id: int, kind: str, session: AsyncSession = Depends(get_session),
                        user: User = Depends(get_current_user)):
    """The logo, heading or watermark printed on the document."""
    d = await document_views.load(session, document_id)
    document_views.may_read(user, d)
    key = document_views.file_key(d, kind) if kind in document_views.FILES else ""
    if not key:
        raise NotFoundError("This document has no such image.")
    return file_response(key, download_name=kind, attachment=False)


@router.post("/documents/{document_id}/sent", response_model=document_views.DocumentRow)
async def document_sent(document_id: int, session: AsyncSession = Depends(get_session),
                        user: User = Depends(require_permission("sale:edit", "dealer_transaction:update"))):
    d = await document_views.mark_sent(session, document_id, user)
    return (await document_views.rows_out(session, [d]))[0]


@router.post("/documents/{document_id}/address", response_model=document_views.DocumentPrint)
async def document_address(document_id: int, body: AddressIn, session: AsyncSession = Depends(get_session),
                           user: User = Depends(require_permission("customer:update"))):
    """Add the customer's address to a note issued without it (decision D4)."""
    d = await document_views.add_address(session, document_id, body.address, body.state_code, body.reason, user.id)
    return await document_views.printable(session, d)

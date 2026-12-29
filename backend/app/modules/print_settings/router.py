"""Print Configuration endpoints (Sales Stage 3; Purchase Return Note 2026-12-16).

Reading the settings (and the logo) of a document type is allowed to whoever may view or
create that document (sale_invoice: sales; purchase_return: Purchase Returns), since printing
uses them; changing them needs ``print_settings:manage`` (owner decision 5).
"""
from typing import Any

from fastapi import APIRouter, Depends, File, UploadFile
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import get_current_user, require_permission
from app.core.database import get_session
from app.core.exceptions import NotFoundError, PermissionDeniedError
from app.core.uploads import discard, file_response, store_image
from app.modules.gst import service as gst
from app.modules.print_settings import catalog, service
from app.rbac.models import User

router = APIRouter(prefix="/print-settings", tags=["print-settings"])
# Mayuri 360 branding (owner 2026-12-24, D1): the sign-in page and the top bar show the shop logo before anyone signs in.
branding_router = APIRouter(prefix="/branding", tags=["branding"])

CAN_MANAGE = require_permission("print_settings:manage")


def _printed(document_type: str) -> None:
    """Logos belong to printed documents only (Sales Configuration has none)."""
    service.spec(document_type)                        # 404 for an unknown document type
    if document_type not in service.LOGO_TYPES:
        raise NotFoundError(f"'{document_type}' is not a printed document and has no logo.")


async def can_read(document_type: str, user: User = Depends(get_current_user)) -> User:
    readers = service.spec(document_type).readers          # 404 for an unknown document type
    codes = user.effective_permission_codes
    if "*" in codes or "print_settings:manage" in codes or any(c in codes for c in readers):
        return user
    raise PermissionDeniedError("You do not have permission to perform this action.")


class ColumnInfo(BaseModel):
    key: str
    heading: str
    visible: bool
    mandatory: bool


class ArtworkInfo(BaseModel):
    """Which digital-copy images are uploaded (sale invoice; the storage keys are never sent)."""
    heading: bool = False
    watermark: bool = False


class PrintSettingsOut(BaseModel):
    document_type: str
    version: int
    has_logo: bool
    settings: dict[str, Any]      # the document type's settings model (catalog.SPECS)
    defaults: dict[str, Any]
    catalogue: list[ColumnInfo]
    artwork: ArtworkInfo = ArtworkInfo()
    # The shop's letterhead Terms (owner 2026-12-24), offered when the Terms are empty; saved only by a save.
    standard_terms: str = ""
    # The GSTIN comes from Settings → GST and cannot be changed here (GST Phase 1A).
    gstin_from_registration: bool = False


class PrintSettingsIn(BaseModel):
    base_version: int
    settings: dict[str, Any]      # validated against the document type's model


async def _out(session: AsyncSession, document_type: str) -> PrintSettingsOut:
    settings, version, has_logo = await service.current(session, document_type)
    spec = service.spec(document_type)
    invoice = document_type == service.SALE_INVOICE
    keys = service.artwork_keys(settings) if invoice else None
    return PrintSettingsOut(document_type=document_type, version=version, has_logo=has_logo,
                            settings=settings.model_dump(mode="json"),
                            defaults=spec.defaults().model_dump(mode="json"),
                            catalogue=[ColumnInfo(**c) for c in spec.catalogue()],
                            artwork=ArtworkInfo(heading=bool(keys.heading), watermark=bool(keys.watermark))
                            if keys else ArtworkInfo(),
                            standard_terms=catalog.STANDARD_TERMS if invoice else "",
                            gstin_from_registration=document_type in service.LOGO_TYPES and await gst.entered(session))


@router.get("/{document_type}", response_model=PrintSettingsOut)
async def get_settings(document_type: str, session: AsyncSession = Depends(get_session), _: User = Depends(can_read)):
    return await _out(session, document_type)


@router.put("/{document_type}", response_model=PrintSettingsOut)
async def save_settings(document_type: str, body: PrintSettingsIn, session: AsyncSession = Depends(get_session),
                        user: User = Depends(CAN_MANAGE)):
    settings = service.parse(document_type, body.settings)
    await service.save(session, document_type, settings, base_version=body.base_version, actor=user.id)
    return await _out(session, document_type)


@router.post("/{document_type}/logo", response_model=PrintSettingsOut)
async def upload_logo(document_type: str, file: UploadFile = File(...), session: AsyncSession = Depends(get_session),
                      user: User = Depends(CAN_MANAGE)):
    """Image only (JPEG/PNG/WebP), validated and re-encoded; stored privately."""
    _printed(document_type)
    key = await store_image(file, "print_logos", 0)
    try:
        await service.set_logo(session, document_type, key, actor=user.id)
    except Exception:
        discard(key)
        raise
    return await _out(session, document_type)


@router.delete("/{document_type}/logo", response_model=PrintSettingsOut)
async def remove_logo(document_type: str, session: AsyncSession = Depends(get_session),
                      user: User = Depends(CAN_MANAGE)):
    _printed(document_type)
    await service.set_logo(session, document_type, "", actor=user.id)
    return await _out(session, document_type)


@router.get("/{document_type}/logo")
async def get_logo(document_type: str, session: AsyncSession = Depends(get_session), _: User = Depends(can_read)):
    _printed(document_type)
    r = await service.row(session, document_type)
    if r is None or not r.logo_path:
        raise NotFoundError("No logo has been uploaded.")
    return file_response(r.logo_path, download_name="logo", attachment=False)


@router.post("/sale_invoice/artwork/{kind}", response_model=PrintSettingsOut)
async def upload_artwork(kind: str, file: UploadFile = File(...), session: AsyncSession = Depends(get_session),
                         user: User = Depends(CAN_MANAGE)):
    """The digital copy's heading artwork or watermark (owner 2026-12-24): an image only (JPEG/PNG/WebP), validated
    and re-encoded at its own resolution, stored privately (the logo's upload rules)."""
    if kind not in catalog.ARTWORK_KINDS:
        raise NotFoundError(f"'{kind}' is not an artwork of the invoice.")
    key = await store_image(file, "print_artwork", 0)
    try:
        await service.set_artwork(session, kind, key, actor=user.id)
    except Exception:
        discard(key)
        raise
    return await _out(session, service.SALE_INVOICE)


@router.delete("/sale_invoice/artwork/{kind}", response_model=PrintSettingsOut)
async def remove_artwork(kind: str, session: AsyncSession = Depends(get_session), user: User = Depends(CAN_MANAGE)):
    await service.set_artwork(session, kind, "", actor=user.id)
    return await _out(session, service.SALE_INVOICE)


@router.get("/sale_invoice/artwork/{kind}")
async def get_artwork(kind: str, session: AsyncSession = Depends(get_session), user: User = Depends(get_current_user)):
    await can_read(service.SALE_INVOICE, user)
    if kind not in catalog.ARTWORK_KINDS:
        raise NotFoundError(f"'{kind}' is not an artwork of the invoice.")
    settings, _, _ = await service.current(session, service.SALE_INVOICE)
    key = getattr(service.artwork_keys(settings), kind)
    if not key:
        raise NotFoundError("No image has been uploaded.")
    return file_response(key, download_name=kind, attachment=False)


@branding_router.get("/logo")
async def branding_logo(session: AsyncSession = Depends(get_session)):
    """The Bill Print Configuration logo, with no sign-in (owner 2026-12-24, D1). Serves that one image and nothing else:
    no settings, file names or other documents' logos; 404 when none is uploaded (the screens then show "M"). The image
    was validated and re-encoded (JPEG/PNG) when it was uploaded."""
    r = await service.row(session, service.SALE_INVOICE)
    if r is None or not r.logo_path:
        raise NotFoundError("No logo has been uploaded.")
    return file_response(r.logo_path, download_name="logo", attachment=False)

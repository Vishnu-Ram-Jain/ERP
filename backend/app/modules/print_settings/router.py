"""Bill Print Configuration endpoints (Sales Stage 3).

Reading the settings (and the logo) is allowed to whoever may view or create sales, since
printing a bill uses them; changing them needs ``print_settings:manage`` (owner decision 5).
"""
from fastapi import APIRouter, Depends, File, UploadFile
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.core.database import get_session
from app.core.exceptions import NotFoundError
from app.core.uploads import discard, file_response, store_image
from app.modules.print_settings import catalog, service
from app.rbac.models import User

router = APIRouter(prefix="/print-settings", tags=["print-settings"])

CAN_READ = require_permission("sale:read", "sale:create", "print_settings:manage")
CAN_MANAGE = require_permission("print_settings:manage")


class ColumnInfo(BaseModel):
    key: str
    heading: str
    visible: bool
    mandatory: bool


class PrintSettingsOut(BaseModel):
    document_type: str
    version: int
    has_logo: bool
    settings: catalog.InvoiceSettings
    defaults: catalog.InvoiceSettings
    catalogue: list[ColumnInfo]


class PrintSettingsIn(BaseModel):
    base_version: int
    settings: catalog.InvoiceSettings


async def _out(session: AsyncSession, document_type: str) -> PrintSettingsOut:
    settings, version, has_logo = await service.current(session, document_type)
    return PrintSettingsOut(document_type=document_type, version=version, has_logo=has_logo, settings=settings,
                            defaults=catalog.defaults(),
                            catalogue=[ColumnInfo(**c) for c in catalog.catalogue()])


@router.get("/{document_type}", response_model=PrintSettingsOut)
async def get_settings(document_type: str, session: AsyncSession = Depends(get_session), _: User = Depends(CAN_READ)):
    return await _out(session, document_type)


@router.put("/{document_type}", response_model=PrintSettingsOut)
async def save_settings(document_type: str, body: PrintSettingsIn, session: AsyncSession = Depends(get_session),
                        user: User = Depends(CAN_MANAGE)):
    await service.save(session, document_type, body.settings, base_version=body.base_version, actor=user.id)
    return await _out(session, document_type)


@router.post("/{document_type}/logo", response_model=PrintSettingsOut)
async def upload_logo(document_type: str, file: UploadFile = File(...), session: AsyncSession = Depends(get_session),
                      user: User = Depends(CAN_MANAGE)):
    """Image only (JPEG/PNG/WebP), validated and re-encoded; stored privately."""
    await service.row(session, document_type)          # 404 for an unknown document type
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
    await service.set_logo(session, document_type, "", actor=user.id)
    return await _out(session, document_type)


@router.get("/{document_type}/logo")
async def get_logo(document_type: str, session: AsyncSession = Depends(get_session), _: User = Depends(CAN_READ)):
    r = await service.row(session, document_type)
    if r is None or not r.logo_path:
        raise NotFoundError("No logo has been uploaded.")
    return file_response(r.logo_path, download_name="logo", attachment=False)

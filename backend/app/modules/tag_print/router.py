"""Tag Print Configuration settings API (Design v5, Tag Printing P3).

Every endpoint needs ``tag_print_settings:manage`` (Admin holds it). The Bill Print permission
``print_settings:manage`` grants nothing here. Print, reprint and print history are P4.

* ``GET  /tag-print/config``                 current saved configuration (version 0 = defaults,
                                                never saved), the approved default template,
                                                the field catalogue, the warnings and the
                                                (provisional) physical limits
* ``PUT  /tag-print/config``                 Save Settings: ``{base_version, config}`` -> new version
* ``GET  /tag-print/config/defaults``        Restore Defaults preview: the approved template with
                                                the saved Shop Code and physical settings; NOT saved
* ``GET  /tag-print/config/versions``        saved versions, newest first
* ``GET  /tag-print/config/versions/{v}``    one saved version, exactly as stored
"""
import datetime as dt

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.list_query import MAX_PAGE_SIZE
from app.core.database import get_session
from app.modules.tag_print import catalog, service
from app.rbac.models import User

router = APIRouter(prefix="/tag-print", tags=["tag-print"])

CAN_MANAGE = require_permission("tag_print_settings:manage")


class CatalogFieldOut(BaseModel):
    key: str
    label: str
    kind: str
    default_enabled: bool
    default_caption: str
    has_source: bool
    source: str


class WarningOut(BaseModel):
    code: str
    message: str


class TagPrintConfigOut(BaseModel):
    version: int
    saved_at: dt.datetime | None
    saved_by_user_id: int | None
    saved_by_name: str | None
    config_sha256: str | None
    config: dict
    defaults: dict
    catalog: list[CatalogFieldOut]
    warnings: list[WarningOut]
    limits: dict                      # physical limits; flagged provisional until P0/P6


class TagPrintConfigIn(BaseModel):
    base_version: int = Field(ge=0)
    config: dict


class RestoredDefaultsOut(BaseModel):
    base_version: int
    persisted: bool = False
    restored: list[str] = ["template"]
    kept: list[str] = ["shop", "physical"]
    config: dict
    warnings: list[WarningOut]


class VersionSummaryOut(BaseModel):
    version: int
    base_version: int
    saved_at: dt.datetime
    saved_by_user_id: int
    saved_by_name: str | None
    config_sha256: str


class VersionPageOut(BaseModel):
    items: list[VersionSummaryOut]
    total: int
    page: int
    page_size: int


class VersionOut(VersionSummaryOut):
    config_schema: int
    config: dict


async def _out(session: AsyncSession) -> TagPrintConfigOut:
    cur = await service.current(session)
    row = cur.row
    names = await service.user_names(session, {row.saved_by_user_id} if row else set())
    return TagPrintConfigOut(
        version=cur.version, saved_at=row.saved_at if row else None,
        saved_by_user_id=row.saved_by_user_id if row else None,
        saved_by_name=names.get(row.saved_by_user_id) if row else None,
        config_sha256=row.config_sha256 if row else None,
        config=row.config if row else catalog.dump(cur.config),
        defaults={"template": catalog.default_template()},
        catalog=[CatalogFieldOut(**c) for c in catalog.catalog_out()],
        warnings=[WarningOut(**w) for w in catalog.warnings(cur.config)],
        limits=catalog.limits_out())


def _summary(row, names: dict[int, str]) -> dict:
    return {"version": row.version, "base_version": row.base_version, "saved_at": row.saved_at,
            "saved_by_user_id": row.saved_by_user_id, "saved_by_name": names.get(row.saved_by_user_id),
            "config_sha256": row.config_sha256}


@router.get("/config", response_model=TagPrintConfigOut)
async def get_config(session: AsyncSession = Depends(get_session), _: User = Depends(CAN_MANAGE)):
    return await _out(session)


@router.put("/config", response_model=TagPrintConfigOut)
async def save_config(body: TagPrintConfigIn, session: AsyncSession = Depends(get_session),
                      user: User = Depends(CAN_MANAGE)):
    await service.save(session, body.config, base_version=body.base_version, actor=user.id)
    return await _out(session)


@router.get("/config/defaults", response_model=RestoredDefaultsOut)
async def restore_defaults_preview(session: AsyncSession = Depends(get_session), _: User = Depends(CAN_MANAGE)):
    cur = await service.current(session)
    restored = service.restored_defaults(cur)
    return RestoredDefaultsOut(base_version=cur.version, config=catalog.dump(restored),
                               warnings=[WarningOut(**w) for w in catalog.warnings(restored)])


@router.get("/config/versions", response_model=VersionPageOut)
async def list_versions(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=MAX_PAGE_SIZE),
                        session: AsyncSession = Depends(get_session), _: User = Depends(CAN_MANAGE)):
    rows, total = await service.list_versions(session, page, page_size)
    names = await service.user_names(session, {r.saved_by_user_id for r in rows})
    return VersionPageOut(items=[VersionSummaryOut(**_summary(r, names)) for r in rows],
                          total=total, page=page, page_size=page_size)


@router.get("/config/versions/{version}", response_model=VersionOut)
async def get_version(version: int, session: AsyncSession = Depends(get_session), _: User = Depends(CAN_MANAGE)):
    row = await service.get_version(session, version)
    names = await service.user_names(session, {row.saved_by_user_id})
    return VersionOut(**_summary(row, names), config_schema=row.config_schema, config=row.config)

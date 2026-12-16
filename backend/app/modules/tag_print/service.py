"""Read and save the Tag Print Configuration (validated, versioned, immutable, audited).

Concurrency (Design v5, section 5.1): Save Settings sends the version the editor started from
(``base_version``). A save is accepted only if that is still the latest version, and it inserts
``base_version + 1``. Two saves from the same base: the second either sees the newer version and
is refused, or (when both read before either committed) loses on the unique ``version``
constraint and is refused the same way, so version numbers can never be duplicated or skipped.
Nothing is ever updated in place: every save is a new immutable row.

Restore Defaults and Discard Changes never write anything; only ``save`` persists.
"""
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.core.exceptions import ConflictError, NotFoundError
from app.modules.tag_print import catalog
from app.modules.tag_print.models import TagPrintConfigVersion
from app.rbac.models import User

ENTITY = "tag_print_config"
AUDIT_ACTION = "tag_print_config.save"


class ConfigVersionConflict(ConflictError):
    code = "config_version_conflict"


CONFLICT_MESSAGE = ("Someone saved the Tag Print Configuration after you opened it. Reload to see their "
                    "changes. Nothing was saved.")


@dataclass
class Current:
    version: int                          # 0 = never saved (the approved defaults)
    config: catalog.TagPrintConfig
    row: TagPrintConfigVersion | None


async def latest_row(session: AsyncSession) -> TagPrintConfigVersion | None:
    return (await session.execute(
        select(TagPrintConfigVersion).order_by(TagPrintConfigVersion.version.desc()).limit(1)
        .execution_options(populate_existing=True))).scalar_one_or_none()


async def current(session: AsyncSession) -> Current:
    row = await latest_row(session)
    if row is None:
        return Current(0, catalog.TagPrintConfig.model_validate(catalog.default_config()), None)
    return Current(row.version, catalog.TagPrintConfig.model_validate(row.config), row)


async def save(session: AsyncSession, raw_config, *, base_version: int, actor: int) -> TagPrintConfigVersion:
    """Validate and store a new version; commits. 422 on invalid settings (nothing saved),
    409 ``config_version_conflict`` when ``base_version`` is not the latest version."""
    cfg = catalog.validate(raw_config)
    previous = await latest_row(session)
    current_version = previous.version if previous is not None else 0
    if base_version != current_version:
        raise ConfigVersionConflict(CONFLICT_MESSAGE, details={"current_version": current_version})
    stored = catalog.dump(cfg)
    row = TagPrintConfigVersion(version=current_version + 1, base_version=current_version,
                                config_schema=catalog.CONFIG_SCHEMA, config=stored,
                                config_sha256=catalog.sha256(stored), saved_by_user_id=actor)
    session.add(row)
    try:
        await session.flush()
    except IntegrityError as exc:
        # Another save from the same base committed first (unique version).
        await session.rollback()
        if "version" not in str(exc.orig).lower():
            raise
        latest = await latest_row(session)
        raise ConfigVersionConflict(CONFLICT_MESSAGE,
                                    details={"current_version": latest.version if latest else 0}) from None
    await record_audit(
        session, actor_user_id=actor, action=AUDIT_ACTION, entity_type=ENTITY, entity_id=row.version,
        before=None if previous is None else {"version": previous.version, "config": previous.config,
                                              "config_sha256": previous.config_sha256},
        after={"version": row.version, "config": stored, "config_sha256": row.config_sha256})
    await session.commit()
    return row


def restored_defaults(cur: Current) -> catalog.TagPrintConfig:
    """Restore Defaults (D4): the approved template with the saved Shop Code and physical
    settings. Read-only: the caller shows it in the editor; nothing is persisted."""
    return catalog.TagPrintConfig.model_validate(catalog.with_default_template(catalog.dump(cur.config)))


async def user_names(session: AsyncSession, ids: set[int]) -> dict[int, str]:
    if not ids:
        return {}
    rows = (await session.execute(select(User.id, User.full_name, User.username).where(User.id.in_(ids)))).all()
    return {r.id: (r.full_name or r.username) for r in rows}


async def list_versions(session: AsyncSession, page: int, page_size: int) -> tuple[list[TagPrintConfigVersion], int]:
    total = (await session.execute(select(func.count()).select_from(TagPrintConfigVersion))).scalar_one()
    rows = (await session.execute(
        select(TagPrintConfigVersion).order_by(TagPrintConfigVersion.version.desc())
        .offset((page - 1) * page_size).limit(page_size))).scalars().all()
    return list(rows), int(total)


async def get_version(session: AsyncSession, version: int) -> TagPrintConfigVersion:
    row = (await session.execute(
        select(TagPrintConfigVersion).where(TagPrintConfigVersion.version == version))).scalar_one_or_none()
    if row is None:
        raise NotFoundError(f"Tag Print Configuration version {version} does not exist.")
    return row

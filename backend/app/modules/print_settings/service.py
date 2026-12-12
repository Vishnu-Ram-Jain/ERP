"""Read and save the print settings of a document type (validated, versioned, audited)."""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.locking import lock_row
from app.core.exceptions import ConflictError, NotFoundError
from app.modules.print_settings import catalog
from app.modules.print_settings.models import SALE_INVOICE, PrintSetting

DOCUMENT_TYPES = (SALE_INVOICE,)
ENTITY = "print_settings"


def _check_type(document_type: str) -> None:
    if document_type not in DOCUMENT_TYPES:
        raise NotFoundError(f"There are no print settings for '{document_type}'.")


async def row(session: AsyncSession, document_type: str = SALE_INVOICE) -> PrintSetting | None:
    _check_type(document_type)
    return (await session.execute(
        select(PrintSetting).where(PrintSetting.document_type == document_type)
        .execution_options(populate_existing=True))).scalar_one_or_none()


async def current(session: AsyncSession, document_type: str = SALE_INVOICE) -> tuple[catalog.InvoiceSettings, int, bool]:
    """(settings, version, has_logo). Defaults (version 0) until the first save."""
    r = await row(session, document_type)
    if r is None:
        return catalog.defaults(), 0, False
    return catalog.InvoiceSettings.model_validate(r.settings), r.version, bool(r.logo_path)


async def save(session: AsyncSession, document_type: str, body: catalog.InvoiceSettings, *,
               base_version: int, actor: int) -> int:
    """Save the settings. ``base_version`` must be the version the user edited (two people
    editing at once: the second save is refused instead of silently overwriting)."""
    r = await row(session, document_type)
    if r is not None:
        await lock_row(session, PrintSetting, r.id)
        r = await row(session, document_type)
    current_version = r.version if r is not None else 0
    if base_version != current_version:
        raise ConflictError("The print settings were changed by someone else since you opened them. "
                            "Reload the page and make your change again. Nothing was saved.")
    after = body.model_dump(mode="json")
    if r is None:
        r = PrintSetting(document_type=document_type, settings=after, version=1, created_by=actor, updated_by=actor)
        session.add(r)
        before = None
    else:
        before = r.settings
        r.settings = after
        r.version = current_version + 1
        r.updated_by = actor
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="update", entity_type=ENTITY, entity_id=r.id,
                       before=None if before is None else {"settings": before, "version": current_version},
                       after={"settings": after, "version": r.version, "document_type": document_type})
    await session.commit()
    return r.version


async def set_logo(session: AsyncSession, document_type: str, key: str, *, actor: int) -> tuple[str, int]:
    """Store a new logo key; returns (old key, new version). The caller removes the old file
    only after the commit."""
    r = await row(session, document_type)
    if r is None:
        r = PrintSetting(document_type=document_type, settings=catalog.defaults().model_dump(mode="json"),
                         version=1, created_by=actor, updated_by=actor)
        session.add(r)
        old = ""
    else:
        await lock_row(session, PrintSetting, r.id)
        r = await row(session, document_type)
        old = r.logo_path or ""
        r.version += 1
        r.updated_by = actor
    r.logo_path = key
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="logo", entity_type=ENTITY, entity_id=r.id,
                       before={"logo": bool(old)}, after={"logo": bool(key), "version": r.version})
    await session.commit()
    return old, r.version

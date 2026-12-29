"""Non-Tag Entry from Add Sale (owner 2026-12-24, Batch 2; decision D5).

The cashier fills the existing Non-Tag Entry form in a popup on Add Sale. Saving creates the piece exactly as Non-Tag
Entry does (same checks, Purchase Value, Tag Number and audit: ``inventory.service.add_non_tag_product``) and returns
it as a sellable piece, which Add Sale puts on the bill. The piece is in stock from then on: if the bill is abandoned
it stays there, like any Non-Tag Entry. Opening or cancelling the popup creates nothing.

Allowed only while Settings → Sales Configuration → "Allow Non-Tag Entry from Add Sale" is on, and only to a user who
may both create sales and create stock (``sale:create`` and ``inventory:create``).

Retries: one ``Idempotency-Key`` per save. The key and the request hash are written, in the same transaction as the
piece, to an audit row (``action = non_tag_from_sale``) — no new table. The Tag Number counter is locked before the
replay check, so two copies of the same request run one after the other and the second finds the first; the same key
with another body (or by another user) is refused. Keys are honoured for ``REPLAY_WINDOW``.
"""
import datetime as dt
import hashlib
import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.audit.service import record_audit
from app.common.locking import lock_row
from app.core.exceptions import ConflictError, PermissionDeniedError
from app.modules.branches import service as branches
from app.modules.inventory import numbering
from app.modules.inventory import service as inventory
from app.modules.inventory.models import Product, TagNumberCounter
from app.modules.inventory.schemas import ProductCreate
from app.modules.print_settings import service as print_settings
from app.modules.print_settings.models import SALES_CONFIG
from app.modules.sales import service
from app.rbac.models import User

ACTION = "non_tag_from_sale"
REPLAY_WINDOW = dt.timedelta(days=1)
SWITCHED_OFF = ("Non-Tag Entry from Add Sale is switched off. It can be switched on in Settings → Sales "
                "Configuration. Nothing was saved.")


async def enabled(session: AsyncSession) -> bool:
    settings, _version, _logo = await print_settings.current(session, SALES_CONFIG)
    return bool(settings.allow_non_tag_entry)


def _hash(body: ProductCreate) -> str:
    canonical = json.dumps(body.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def _replay(session: AsyncSession, key: str, req_hash: str, actor: int) -> int | None:
    """The piece an earlier save with this key created, or None. Runs under the Tag Number counter lock."""
    since = dt.datetime.now(dt.UTC) - REPLAY_WINDOW
    rows = (await session.execute(
        select(AuditLog).where(AuditLog.action == ACTION, AuditLog.entity_type == "product",
                               AuditLog.created_at >= since))).scalars().all()
    for row in rows:
        after = row.after or {}
        if after.get("idempotency_key") != key:
            continue
        if row.actor_user_id != actor or after.get("request_hash") != req_hash:
            raise service.IdempotencyConflictError(
                "This request key was already used for a different item. Nothing was saved by this request.",
                details={"saved": False})
        return row.entity_id
    return None


async def create(session: AsyncSession, body: ProductCreate, user: User, *, idempotency_key: str | None
                 ) -> tuple[str, bool]:
    """(Tag Number, replayed). Refuses (nothing saved) when the setting is off or the user may not create stock."""
    key = service.check_key(idempotency_key)
    codes = user.effective_permission_codes
    if "*" not in codes and "inventory:create" not in codes:
        raise PermissionDeniedError("Adding a Non-Tag item from Add Sale also needs the permission inventory:create.")
    if not await enabled(session):
        raise ConflictError(SWITCHED_OFF, details={"saved": False})
    req_hash = _hash(body)
    await lock_row(session, TagNumberCounter, numbering.COUNTER_ID, column="next_value")
    prior = await _replay(session, key, req_hash, user.id)
    if prior is not None:
        tag = (await session.execute(select(Product.tag_number).where(Product.id == prior))).scalar_one()
        await session.commit()             # nothing was written; ends the transaction and frees the counter lock
        return tag, True
    product = await inventory.add_non_tag_product(session, body, user.id, await branches.current_id(session))
    await record_audit(session, actor_user_id=user.id, action=ACTION, entity_type="product", entity_id=product.id,
                       after={"idempotency_key": key, "request_hash": req_hash, "tag": product.tag_number})
    tag = product.tag_number
    await session.commit()
    return tag, False

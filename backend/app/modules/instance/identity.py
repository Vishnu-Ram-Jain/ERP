"""The identity of this instance: written once, compared with the server settings at every start."""
import logging
import uuid

from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.exceptions import AppError
from app.modules.instance.models import LETTERS, InstanceIdentity

logger = logging.getLogger(__name__)
ROW = 1
MILLION = 1_000_000
# One million Tag Numbers for each instance, without the check digit. Extending a used-up range is a migration.
TAG_RANGES = {letter: (n * MILLION, (n + 1) * MILLION - 1) for n, letter in enumerate(LETTERS, 1)}


class InstanceError(AppError):
    status_code = 500
    code = "instance_identity"


def configured() -> dict:
    """What the server settings say this instance is."""
    letter = settings.instance_letter.strip()
    if letter not in TAG_RANGES:
        raise InstanceError(f"INSTANCE_LETTER is {letter!r}. It must be empty (Main) or one of "
                            f"{', '.join(x for x in LETTERS if x)}.")
    first, last = TAG_RANGES[letter]
    return {"letter": letter, "name": settings.instance_name.strip(), "tag_first": first, "tag_last": last}


async def current(session: AsyncSession) -> InstanceIdentity:
    row = await session.get(InstanceIdentity, ROW)
    if row is None:
        raise InstanceError("This database does not say which instance it is. Run the setup (python -m app.seed) first.")
    return row


async def ensure(session: AsyncSession) -> InstanceIdentity:
    """The setup of a new database writes the identity once; an existing one is only checked."""
    if await session.get(InstanceIdentity, ROW) is None:
        session.add(InstanceIdentity(id=ROW, instance_uid=settings.instance_uid.strip() or str(uuid.uuid4()), **configured()))
        await session.flush()
    return await check(session)


async def check(session: AsyncSession) -> InstanceIdentity:
    """Refuses a database of another instance, e.g. a backup of Secondary restored into Main."""
    row = await current(session)
    wanted = configured()
    if uid := settings.instance_uid.strip():
        wanted["instance_uid"] = uid
    wrong = [f"{k}: the database has {getattr(row, k)!r}, the server settings {v!r}"
             for k, v in wanted.items() if getattr(row, k) != v]
    if wrong:
        raise InstanceError("The server settings and the database belong to different instances. The ERP does not start:\n  - "
                            + "\n  - ".join(wrong))
    return row


async def at_start() -> None:
    async with AsyncSessionLocal() as session:
        try:
            row = await check(session)
        except DBAPIError as exc:                      # the table is not there yet
            raise InstanceError("The database is not up to date. Apply the migrations (alembic upgrade head) first.") from exc
        logger.info("Instance %s (%s), database %s", row.name, row.letter or "no letter", row.instance_uid)

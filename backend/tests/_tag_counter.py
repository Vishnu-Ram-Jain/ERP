"""The Tag Number counter only grows: the database refuses to turn it back. A test that uses up the range puts it back here."""
from sqlalchemy import text

from app.modules.instance.identity import TAG_RANGES
from app.modules.inventory.models import TagNumberCounter

LAST = TAG_RANGES[""][1]                   # the last serial of Main: 1999999


async def tag_counter_back(session, value: int) -> None:
    """Any value, in the test database only. The caller commits."""
    table = TagNumberCounter.__tablename__
    if session.get_bind().dialect.name == "postgresql":
        await session.execute(text(f"ALTER TABLE {table} DISABLE TRIGGER {table}_forward"))
        await session.execute(text(f"UPDATE {table} SET next_value = {int(value)}"))
        await session.execute(text(f"ALTER TABLE {table} ENABLE TRIGGER {table}_forward"))
        return
    made = (await session.execute(text(f"SELECT sql FROM sqlite_master WHERE name = '{table}_forward'"))).scalar_one()
    await session.execute(text(f"DROP TRIGGER {table}_forward"))
    await session.execute(text(f"UPDATE {table} SET next_value = {int(value)}"))
    await session.execute(text(made.replace(":", "\\:")))

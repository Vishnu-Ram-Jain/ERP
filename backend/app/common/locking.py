"""Row-level write locks.

A check-then-insert (e.g. "pending qty >= n, then create n pieces") can interleave between concurrent requests and
over-commit. Issuing a no-op UPDATE on the row as the FIRST statement of the transaction takes its lock until the commit;
concurrent lockers of the same row wait. Everything read *after* the lock is therefore consistent with every other writer
that takes the same lock. Callers must lock before reading the data they validate.
"""
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession


async def lock_row(session: AsyncSession, model, row_id: int, column: str = "updated_by", *, key: str = "id") -> None:
    """``key``: the unique column that names the row."""
    col = getattr(model, column)
    await session.execute(
        update(model)
        .where(getattr(model, key) == row_id)
        .values({column: col})
        .execution_options(synchronize_session=False)
    )

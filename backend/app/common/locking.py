"""Row-level write locks that work on both SQLite and PostgreSQL.

``SELECT ... FOR UPDATE`` is silently ignored by SQLite, so a check-then-insert
(e.g. "pending qty >= n, then create n pieces") can interleave between concurrent
requests and over-commit. Issuing a no-op UPDATE on the row as the FIRST statement
of the transaction takes a real write lock on both engines:

* PostgreSQL: row lock held until commit; concurrent lockers of the same row wait.
* SQLite: the connection takes the database write lock (busy-waits, no deadlock,
  because it holds no read lock yet); other writers wait until commit.

Everything read *after* the lock is therefore consistent with every other writer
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

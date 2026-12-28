"""A statement that names more records than PostgreSQL takes as values (app/core/database.py). Also run on PostgreSQL."""
import datetime as dt

from sqlalchemy import func, select, update

from app.core.database import MOST_VALUES, AsyncSessionLocal, with_numbers_inside
from app.modules.branches.models import Branch


def test_only_whole_numbers_go_into_the_text():
    day = dt.date(2026, 4, 1)
    statement, values = with_numbers_inside(
        "SELECT $3::INTEGER WHERE a = $1::VARCHAR AND b IN ($2::INTEGER, $4::BIGINT) AND c = $1::VARCHAR AND d > $5::DATE AND e = $6",
        ("it's $2", 7, 0, -9, day, True))
    assert statement == ("SELECT 0::INTEGER WHERE a = $1::VARCHAR AND b IN (7::INTEGER, (-9)::BIGINT) AND c = $1::VARCHAR AND d > $2::DATE AND e = $3")
    assert values == ("it's $2", day, True)


async def test_forty_thousand_records_in_one_statement():
    ids = [*range(1, MOST_VALUES + 8_000)]
    async with AsyncSessionLocal() as s:
        every = await s.scalar(select(func.count()).select_from(Branch))
        found = (await s.execute(select(Branch.name, func.coalesce(func.sum(Branch.id), 0)).where(
            Branch.id.in_(ids), Branch.name != "no 'such' $1 name").group_by(Branch.name))).all()
        assert len(found) == every >= 1
        r = await s.execute(update(Branch).where(Branch.id.in_(ids)).values(phone=Branch.phone).execution_options(synchronize_session=False))
        assert r.rowcount == every
        await s.rollback()

"""A statement that names more records than PostgreSQL takes as values (app/core/database.py). Also run on PostgreSQL."""
import datetime as dt

from sqlalchemy import func, or_, select, update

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


async def test_a_list_is_counted_without_reading_or_sorting_it():
    """The number of rows is that of the whole list, with its filters and joined tables, however it is sorted."""
    from app.common.list_query import count_of
    from app.modules.dealers.models import Dealer
    from app.modules.inventory.models import Product
    stmt = (select(Product).outerjoin(Dealer, Product.dealer_id == Dealer.id).where(or_(Dealer.name != "nobody", Product.id > 0))
            .order_by(Dealer.name, Product.id.desc()))
    text = str(count_of(stmt))
    assert "ORDER BY" not in text and "tag_number" not in text and "LEFT OUTER JOIN dealers" in text
    async with AsyncSessionLocal() as s:
        assert await s.scalar(count_of(stmt)) == await s.scalar(select(func.count()).select_from(stmt.subquery()))


async def test_a_page_sorts_only_the_keys_and_shows_the_same_rows():
    """Whole records are read for the shown page alone; every page has the rows and the order of the whole list."""
    from app.common.list_query import only_keys, paginate
    from app.modules.metal_rates.models import Purity
    from app.modules.product_types.models import ProductType
    stmt = (select(Purity).outerjoin(ProductType, Purity.product_type_id == ProductType.id)
            .order_by(ProductType.name.desc(), Purity.id.desc()))
    text = str(only_keys(stmt))
    assert text.startswith("SELECT purities.id") and "purities.label" not in text and "ORDER BY product_types.name DESC" in text
    async with AsyncSessionLocal() as s:
        whole = [p.id for p in (await s.execute(stmt)).scalars()]
        assert len(whole) >= 4
        size, seen = 3, []
        for page in range(1, len(whole) // size + 2):
            got = await paginate(s, stmt, page, size)
            assert got.total == len(whole)
            seen += [p.id for p in got.items]
        assert seen == whole
        beyond = await paginate(s, stmt, 9_999, size)
        assert (beyond.items, beyond.total) == ([], len(whole))

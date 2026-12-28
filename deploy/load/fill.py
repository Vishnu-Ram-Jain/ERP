"""Three years of made-up records in a throw-away database (docs/SERVER.md §6): the few records that the tests make through the API
are doubled again and again, with new numbers and other dates.

It runs only on a database whose name or file has "load" in it, or on the throw-away machine of the tests. The copied records are good enough to measure speed, not to check
figures: triggers and foreign keys are off while it writes."""
import asyncio
import os
import sys

from sqlalchemy import Date, DateTime, Integer, String, Text, UniqueConstraint, func, select, text

import app.main  # noqa: F401  (knows every table)
from app.core.database import Base, engine

ROOTS = {"customers", "purchases", "products", "sales", "expenses", "dealer_transactions", "product_orders", "dealer_ledger_entries",
         "shop_metal_movements"}
NOT_COPIED = ("tag_print", "tag_physical", "whatsapp", "login_", "user_", "audit_", "gst_document", "coupon_")
DAYS = 1095


def copied_tables() -> list:
    """The roots and every table with a record that cannot exist without one of them, in the order they can be written."""
    chosen = set(ROOTS)
    while True:
        more = {t.name for t in Base.metadata.sorted_tables if t.name not in chosen and not t.name.startswith(NOT_COPIED) and any(
            fk.column.table.name in chosen and not fk.parent.nullable for fk in t.foreign_keys)}
        if not more:
            return [t for t in Base.metadata.sorted_tables if t.name in chosen and "id" in t.c]
        chosen |= more


def unique_texts(table, chosen: set[str]) -> set[str]:
    """Texts that must be different in every record. Not those that are unique only within a record that is itself a new one."""
    sets = [c.columns for c in table.constraints if isinstance(c, UniqueConstraint)] + [i.columns for i in table.indexes if i.unique]
    out = {c.name for c in table.c if c.unique}
    for columns in sets:
        if not any(fk.column.table.name in chosen for c in columns for fk in c.foreign_keys):
            out |= {c.name for c in columns}
    return {n for n in out if isinstance(table.c[n].type, (String, Text)) and not table.c[n].foreign_keys}


def doubling(table, chosen: set[str], tops: dict[str, int], sqlite: bool) -> str:
    """INSERT … SELECT of every record once more, moved behind the last one."""
    q = lambda n: f'"{n}"'  # noqa: E731
    new_id, unique = f"(id + {tops[table.name]})", unique_texts(table, chosen)
    values = []
    for c in table.c:
        ref = next((fk.column.table.name for fk in c.foreign_keys), None)
        if c.name == "id":
            values.append(new_id)
        elif ref in chosen:
            values.append(f"{q(c.name)} + {tops[ref]}")
        elif c.name in unique:
            values.append(f"CASE WHEN {q(c.name)} IS NULL THEN NULL ELSE 'L' || CAST({new_id} AS TEXT) END")
        elif isinstance(c.type, Date) and not isinstance(c.type, DateTime):
            back = f"(({new_id} * 7) % {DAYS})"
            values.append(f"date({q(c.name)}, '-' || {back} || ' days')" if sqlite else f"{q(c.name)} - {back}::int")
        elif isinstance(c.type, Integer) and c.name.endswith("_sequence"):
            values.append(f"{q(c.name)} + {tops[table.name]}")
        else:
            values.append(q(c.name))
    return f"INSERT INTO {q(table.name)} ({', '.join(q(c.name) for c in table.c)}) SELECT {', '.join(values)} FROM {q(table.name)} WHERE id <= {tops[table.name]}"


async def fill(bills: int) -> dict[str, int]:
    if "load" not in str(engine.url.database) and os.environ.get("CI") != "true":
        raise SystemExit("This is not a database for the load test. Nothing was written.")
    sqlite = engine.dialect.name == "sqlite"
    tables = copied_tables()
    chosen = {t.name for t in tables}
    async with engine.connect() as con:
        if sqlite:
            await con.execute(text("PRAGMA foreign_keys = OFF"))
            kept = (await con.execute(text("SELECT name, sql FROM sqlite_master WHERE type = 'trigger'"))).all()
            for name, _ in kept:
                await con.execute(text(f"DROP TRIGGER {name}"))
        else:
            await con.execute(text("SET session_replication_role = replica"))
        while True:
            tops = {t.name: (await con.execute(select(func.coalesce(func.max(t.c.id), 0)))).scalar_one() for t in tables}
            n = (await con.execute(text("SELECT count(*) FROM sales"))).scalar_one()
            if not n or n >= bills:
                break
            for t in tables:
                await con.execute(text(doubling(t, chosen, tops, sqlite)))
        if sqlite:
            for _, sql in kept:
                await con.execute(text(sql))
        else:
            for t in tables:
                await con.execute(text(f"SELECT setval(pg_get_serial_sequence('{t.name}', 'id'), {max(tops[t.name], 1)})"))
            await con.execute(text("SET session_replication_role = origin"))
        counts = {t.name: (await con.execute(select(func.count()).select_from(t))).scalar_one() for t in tables}
        await con.commit()
    async with engine.connect() as con:
        await (await con.execution_options(isolation_level="AUTOCOMMIT")).execute(text("ANALYZE"))
    return counts


if __name__ == "__main__":
    for name, n in asyncio.run(fill(int(sys.argv[1]) if len(sys.argv) > 1 else 25_000)).items():
        print(f"{n:>9}  {name}")

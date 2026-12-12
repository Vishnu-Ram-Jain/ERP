"""Customer mobile numbers are unique, compared in a normalised form (Phase 3, item 7)

Owner decision 2026-12-09: "+91 98480 12345", "098480 12345", "98480-12345" and
"9848012345" are the same number, and no two customers that are not deleted may share
one (active and inactive customers both keep theirs; a deleted customer's number can be
used again).

Upgrade
-------
1. Reads every customer and works out the normalised number of its stored ``mobile``
   (rules: ``app/modules/customers/mobile.py``; a frozen copy is below).
2. If two customers that are not deleted share a normalised number, the upgrade stops
   **before changing anything** and lists them (customer id and code). No customer is
   merged, deleted or changed: the owner resolves them and runs the upgrade again.
3. Adds ``customers.mobile_normalized`` (nullable), fills it for every customer (deleted
   ones too), and adds the unique index ``ux_customers_mobile_normalized_active`` over the
   customers that are not deleted (a partial index, on SQLite and PostgreSQL).
   The entered ``mobile`` is not changed.

Downgrade drops the index and the column. Nothing is lost: the column only holds a value
derived from ``mobile``, which stays.

Revision ID: a7c3e9d1b5f2
Revises: f6d2b8e4a7c1
Create Date: 2026-12-09 18:00:00
"""
import re
from collections import defaultdict
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a7c3e9d1b5f2"
down_revision: Union[str, None] = "f6d2b8e4a7c1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

INDEX = "ux_customers_mobile_normalized_active"
_NON_DIGIT = re.compile(r"\D+")


def _normalise(raw):
    """Frozen copy of app.modules.customers.mobile.normalise_mobile."""
    digits = _NON_DIGIT.sub("", raw or "")
    if not digits:
        return None
    if len(digits) == 14 and digits.startswith("0091"):
        return digits[4:]
    if len(digits) == 12 and digits.startswith("91"):
        return digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        return digits[1:]
    return digits


def upgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(sa.text("SELECT id, code, mobile, is_deleted FROM customers ORDER BY id")).all()
    normalised = {r.id: _normalise(r.mobile) for r in rows}

    # Duplicates among customers that are not deleted stop the upgrade before any change.
    groups = defaultdict(list)
    for r in rows:
        if not r.is_deleted and normalised[r.id] is not None:
            groups[normalised[r.id]].append(f"{r.code} (id {r.id})")
    clashes = {n: c for n, c in groups.items() if len(c) > 1}
    if clashes:
        listing = "; ".join(f"{n}: {', '.join(c)}" for n, c in sorted(clashes.items()))
        raise RuntimeError(
            "Customer mobile numbers are not unique, so the unique rule cannot be added. "
            f"{len(clashes)} number(s) are shared by customers that are not deleted: {listing}. "
            "Nothing was changed. Correct or delete the duplicates, then run the upgrade again."
        )

    with op.batch_alter_table("customers", schema=None) as batch_op:
        batch_op.add_column(sa.Column("mobile_normalized", sa.String(length=20), nullable=True))

    customers = sa.table("customers", sa.column("id", sa.Integer), sa.column("mobile_normalized", sa.String))
    for cid, value in normalised.items():
        if value is not None:
            bind.execute(customers.update().where(customers.c.id == cid).values(mobile_normalized=value))

    op.create_index(
        INDEX, "customers", ["mobile_normalized"], unique=True,
        sqlite_where=sa.text("is_deleted = 0"), postgresql_where=sa.text("is_deleted = false"),
    )


def downgrade() -> None:
    op.drop_index(INDEX, table_name="customers")
    with op.batch_alter_table("customers", schema=None) as batch_op:
        batch_op.drop_column("mobile_normalized")

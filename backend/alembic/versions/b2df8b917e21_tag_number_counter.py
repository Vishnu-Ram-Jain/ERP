"""tag_number_counter: the shop-wide counter of the 8-digit Tag Numbers (owner approval 2026-12-16)

New Tag Numbers are a 7-digit serial (1000000-9999999) followed by its Luhn check digit
(serial 1000000 -> Tag Number 10000008); see app/modules/inventory/numbering.py. Additive:

* table ``tag_number_counter`` with exactly one row (check ``single_row``: id = 1) holding
  ``next_value``, the next serial to issue; check ``next_value_range`` keeps it within
  1000000-10000000 (10000000 = every serial issued).
* the row itself, with ``next_value`` = 1000000.

Existing Tag Numbers are NOT touched: no product is renumbered and nothing is backfilled. A
number already on a product (e.g. an all-digit number typed in the past) is skipped when issued.

DOWNGRADE IS REFUSED once a number has been issued (``next_value`` > 1000000): dropping the counter
would lose the point the sequence reached, which must never move backwards. Restore a backup taken
before this revision instead. Otherwise it drops the table.

Revision ID: b2df8b917e21
Revises: d8e2f4a6b1c3
Create Date: 2026-12-16 10:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b2df8b917e21"
down_revision: Union[str, None] = "d8e2f4a6b1c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

FIRST = 1000000
LAST = 9999999


def upgrade() -> None:
    counter = op.create_table(
        "tag_number_counter",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("next_value", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_tag_number_counter_single_row")),
        sa.CheckConstraint(f"next_value >= {FIRST} AND next_value <= {LAST + 1}",
                           name=op.f("ck_tag_number_counter_next_value_range")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tag_number_counter")),
    )
    op.bulk_insert(counter, [{"id": 1, "next_value": FIRST}])


def downgrade() -> None:
    issued = op.get_bind().execute(
        sa.text(f"SELECT count(*) FROM tag_number_counter WHERE next_value > {FIRST}")).scalar()
    if issued:
        raise RuntimeError(
            "Downgrade refused: Tag Numbers have already been issued from tag_number_counter. Dropping it "
            "would lose the point the sequence reached. Restore a backup taken before revision "
            "b2df8b917e21 instead.")
    op.drop_table("tag_number_counter")

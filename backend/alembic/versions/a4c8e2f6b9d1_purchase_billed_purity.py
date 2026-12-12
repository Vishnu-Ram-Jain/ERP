"""purchase_billed_purity: purity correction on tagged purchase lines (owner decision 2026-12-12)

Additive only: one nullable column, ``purchase_items.billed_purity`` NUMERIC(8,3). NULL on
every existing line (= the same as ``purity``); no existing row is changed.

When the purity of a line that already has tagged pieces is corrected in a Purchase
Amendment, the old purity is kept here and the purchase is calculated from it, so the
Pure Wt, settlement and dealer balance never move because of a correction; ``purity``
then drives the pieces still in stock and future tagging.

DOWNGRADE LOSES DATA: it drops the column. A line that was corrected keeps its new purity
and its stored figures, but its next amendment would recalculate from the new purity.
Development / scratch databases only.

Revision ID: a4c8e2f6b9d1
Revises: c9e5a1f3d7b2
Create Date: 2026-12-12 12:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a4c8e2f6b9d1"
down_revision: Union[str, None] = "c9e5a1f3d7b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("purchase_items") as batch:
        batch.add_column(sa.Column("billed_purity", sa.Numeric(8, 3), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("purchase_items") as batch:
        batch.drop_column("billed_purity")

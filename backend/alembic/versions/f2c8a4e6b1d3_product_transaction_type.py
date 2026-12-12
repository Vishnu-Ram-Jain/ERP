"""products.transaction_type: pricing method a tagged piece inherited from its purchase line

Additive and nullable; nothing else is changed. Backfill copies the method of the
purchase line each receipt-tagged piece came from (set by e4a7c2d9b6f1), so existing
pieces of gm lines become 'gm'. Pieces of legacy lines and direct (Non-Tag) entries
keep NULL. No weight, purity, value or history is touched.

Revision ID: f2c8a4e6b1d3
Revises: e4a7c2d9b6f1
Create Date: 2026-11-25 10:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f2c8a4e6b1d3"
down_revision: Union[str, None] = "e4a7c2d9b6f1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("products", schema=None) as batch_op:
        batch_op.add_column(sa.Column("transaction_type", sa.String(length=10), nullable=True))
    op.execute(
        "UPDATE products SET transaction_type = ("
        "SELECT pi.transaction_type FROM purchase_items pi WHERE pi.id = products.purchase_item_id"
        ") WHERE purchase_item_id IS NOT NULL"
    )


def downgrade() -> None:
    with op.batch_alter_table("products", schema=None) as batch_op:
        batch_op.drop_column("transaction_type")

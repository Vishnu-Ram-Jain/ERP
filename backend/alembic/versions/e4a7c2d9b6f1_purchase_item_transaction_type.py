"""purchase_items.transaction_type: per-line pricing method ("piece" / "gm")

Additive and nullable. Backfill keeps every historical calculation identical:

* lines with no Piece Rate (piece_rate = 0) -> 'gm'. Their piece-rate contribution
  was already 0, so the gm calculation gives exactly the stored figures.
* lines that used a Piece Rate keep NULL = legacy: they combined weight-based and
  piece-based pricing, and keep that original combined calculation until a user
  converts them by choosing Piece or gm.

PR Units values ('flat' / 'gm') are not changed.

Revision ID: e4a7c2d9b6f1
Revises: c5f3a7d9e2b1
Create Date: 2026-11-24 12:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e4a7c2d9b6f1"
down_revision: Union[str, None] = "c5f3a7d9e2b1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("purchase_items", schema=None) as batch_op:
        batch_op.add_column(sa.Column("transaction_type", sa.String(length=10), nullable=True))
    op.execute(
        "UPDATE purchase_items SET transaction_type = 'gm' "
        "WHERE COALESCE(piece_rate, 0) = 0"
    )


def downgrade() -> None:
    with op.batch_alter_table("purchase_items", schema=None) as batch_op:
        batch_op.drop_column("transaction_type")

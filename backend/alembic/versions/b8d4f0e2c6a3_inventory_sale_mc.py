"""Inventory Sale MC (Phase 3, item 9)

Owner decision 2026-12-09: each tagged piece carries a Sale MC next to its Purchase MC
(the existing ``products.mc``, now shown as "Purchase MC"). Sale MC is required (> 0) when
a piece is tagged and follows the piece's MC Type (/gm: x weight, /pcs: flat).

Upgrade adds to ``products``:
* ``sale_mc``      the Sale MC rate entered at tagging (money, 2 dp);
* ``net_sale_mc``  its amount for the piece, calculated like ``net_mc`` (internal; it is
                   what the future Sales module and the dashboard's Expected MC Markup use).
Both are NOT NULL with a server default of 0. Existing pieces get 0, shown as "Not set":
no historical Sale MC is invented, and no other column or row changes.

Downgrade drops both columns. Data-loss risk: the Sale MC of every piece tagged after the
upgrade is lost by a downgrade (it has nowhere else to live); everything else is kept.

Revision ID: b8d4f0e2c6a3
Revises: a7c3e9d1b5f2
Create Date: 2026-12-09 18:30:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b8d4f0e2c6a3"
down_revision: Union[str, None] = "a7c3e9d1b5f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("products", schema=None) as batch_op:
        batch_op.add_column(sa.Column("sale_mc", sa.Numeric(precision=14, scale=2), nullable=False, server_default="0"))
        batch_op.add_column(sa.Column("net_sale_mc", sa.Numeric(precision=14, scale=2), nullable=False, server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("products", schema=None) as batch_op:
        batch_op.drop_column("net_sale_mc")
        batch_op.drop_column("sale_mc")

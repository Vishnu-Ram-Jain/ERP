"""inventory_tag_requests: idempotency keys of completed receipt-tagging operations

New table only; no existing row is read or changed. One row per successful tagging
request, written in the same transaction as the pieces it created. The unique
index on idempotency_key stops a retried or concurrent duplicate from tagging twice.

Revision ID: a9d4e1c7f3b2
Revises: f2c8a4e6b1d3
Create Date: 2026-11-26 10:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a9d4e1c7f3b2"
down_revision: Union[str, None] = "f2c8a4e6b1d3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "inventory_tag_requests",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), nullable=False),
        sa.Column("purchase_item_id", sa.Integer(), nullable=False),
        sa.Column("receipt_no", sa.String(length=60), nullable=False, server_default=""),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("response", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.ForeignKeyConstraint(["purchase_item_id"], ["purchase_items.id"],
                                name=op.f("fk_inventory_tag_requests_purchase_item_id_purchase_items")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inventory_tag_requests")),
    )
    with op.batch_alter_table("inventory_tag_requests", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_inventory_tag_requests_idempotency_key"), ["idempotency_key"], unique=True)
        batch_op.create_index(batch_op.f("ix_inventory_tag_requests_purchase_item_id"), ["purchase_item_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("inventory_tag_requests", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_inventory_tag_requests_purchase_item_id"))
        batch_op.drop_index(batch_op.f("ix_inventory_tag_requests_idempotency_key"))
    op.drop_table("inventory_tag_requests")

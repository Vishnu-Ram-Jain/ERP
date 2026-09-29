"""purchase lifecycle: draft/posted status, posting fields, change log

Existing purchases were all created under the old flow, which issued the Receipt
No at save time, and some already have tagged inventory — so every existing row
is classified as POSTED (locked). New purchases start as DRAFT with no Receipt No.

Revision ID: a3c1f9e2b7d4
Revises: d513b88065b0
Create Date: 2026-09-29 10:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a3c1f9e2b7d4"
down_revision: Union[str, None] = "d513b88065b0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("purchases", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("status", sa.String(length=12), nullable=False, server_default="draft")
        )
        batch_op.add_column(sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("posted_by", sa.Integer(), nullable=True))
        batch_op.alter_column("receipt_no", existing_type=sa.String(length=40), nullable=True)
        batch_op.create_index(batch_op.f("ix_purchases_status"), ["status"], unique=False)

    # Backfill: every pre-existing purchase already carries a Receipt No -> POSTED.
    op.execute(
        "UPDATE purchases SET status = 'posted', posted_at = created_at, "
        "posted_by = created_by WHERE receipt_no IS NOT NULL"
    )

    op.create_table(
        "purchase_change_logs",
        sa.Column("purchase_id", sa.Integer(), nullable=False),
        sa.Column("receipt_no", sa.String(length=40), nullable=False, server_default=""),
        sa.Column("amendment_no", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("purchase_item_id", sa.Integer(), nullable=True),
        sa.Column("line_no", sa.Integer(), nullable=True),
        sa.Column("change_type", sa.String(length=20), nullable=False, server_default="update"),
        sa.Column("field", sa.String(length=60), nullable=False, server_default=""),
        sa.Column("old_value", sa.Text(), nullable=False, server_default=""),
        sa.Column("new_value", sa.Text(), nullable=False, server_default=""),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("changed_by", sa.Integer(), nullable=True),
        sa.Column(
            "changed_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.ForeignKeyConstraint(
            ["purchase_id"], ["purchases.id"],
            name=op.f("fk_purchase_change_logs_purchase_id_purchases"),
        ),
        sa.ForeignKeyConstraint(
            ["purchase_item_id"], ["purchase_items.id"],
            name=op.f("fk_purchase_change_logs_purchase_item_id_purchase_items"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_purchase_change_logs")),
    )
    with op.batch_alter_table("purchase_change_logs", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_purchase_change_logs_purchase_id"), ["purchase_id"])
        batch_op.create_index(
            batch_op.f("ix_purchase_change_logs_purchase_item_id"), ["purchase_item_id"]
        )
        batch_op.create_index(batch_op.f("ix_purchase_change_logs_changed_by"), ["changed_by"])
        batch_op.create_index(batch_op.f("ix_purchase_change_logs_changed_at"), ["changed_at"])


def downgrade() -> None:
    with op.batch_alter_table("purchase_change_logs", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_purchase_change_logs_changed_at"))
        batch_op.drop_index(batch_op.f("ix_purchase_change_logs_changed_by"))
        batch_op.drop_index(batch_op.f("ix_purchase_change_logs_purchase_item_id"))
        batch_op.drop_index(batch_op.f("ix_purchase_change_logs_purchase_id"))
    op.drop_table("purchase_change_logs")
    # Drafts have no Receipt No; they cannot survive the NOT NULL constraint.
    op.execute("DELETE FROM purchase_items WHERE purchase_id IN "
               "(SELECT id FROM purchases WHERE receipt_no IS NULL)")
    op.execute("DELETE FROM purchases WHERE receipt_no IS NULL")
    with op.batch_alter_table("purchases", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_purchases_status"))
        batch_op.alter_column("receipt_no", existing_type=sa.String(length=40), nullable=False)
        batch_op.drop_column("posted_by")
        batch_op.drop_column("posted_at")
        batch_op.drop_column("status")

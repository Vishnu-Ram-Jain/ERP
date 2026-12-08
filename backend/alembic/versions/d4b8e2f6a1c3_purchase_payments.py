"""purchase_payments: split payments of Cash and Carry purchases (owner decision 2026-12-08)

Additive only: one new table, nothing existing is changed or backfilled. A historical
Cash and Carry purchase keeps its single ``purchases.payment_mode`` exactly as recorded;
no payment row is ever created for it by this migration.

* purchase_payments: one row per payment mode of a purchase (Cash / Bank Transfer / UPI /
  Cheque), amount NUMERIC(14,2) >= 0, optional reference; soft delete like every business
  row. A partial unique index allows one ACTIVE row per (purchase, mode).

Downgrade drops the table and with it every payment recorded since the upgrade
(development only; export first anywhere else).

Revision ID: d4b8e2f6a1c3
Revises: c7e2f4a9b1d5
Create Date: 2026-12-08 12:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d4b8e2f6a1c3"
down_revision: Union[str, None] = "c7e2f4a9b1d5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_MONEY = sa.Numeric(14, 2)
_NOW = sa.text("(CURRENT_TIMESTAMP)")


def upgrade() -> None:
    op.create_table(
        "purchase_payments",
        sa.Column("purchase_id", sa.Integer(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("mode", sa.String(length=30), nullable=False),
        sa.Column("amount", _MONEY, nullable=False),
        sa.Column("reference", sa.String(length=60), server_default="", nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("amount >= 0", name=op.f("ck_purchase_payments_amount_not_negative")),
        sa.ForeignKeyConstraint(["purchase_id"], ["purchases.id"],
                                name=op.f("fk_purchase_payments_purchase_id_purchases")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_purchase_payments")),
    )
    op.create_index(op.f("ix_purchase_payments_purchase_id"), "purchase_payments", ["purchase_id"])
    op.create_index(op.f("ix_purchase_payments_is_deleted"), "purchase_payments", ["is_deleted"])
    op.create_index(
        "ux_purchase_payments_active_mode", "purchase_payments", ["purchase_id", "mode"], unique=True,
        sqlite_where=sa.text("is_deleted = 0"), postgresql_where=sa.text("is_deleted = false"),
    )


def downgrade() -> None:
    op.drop_index("ux_purchase_payments_active_mode", table_name="purchase_payments")
    op.drop_index(op.f("ix_purchase_payments_is_deleted"), table_name="purchase_payments")
    op.drop_index(op.f("ix_purchase_payments_purchase_id"), table_name="purchase_payments")
    op.drop_table("purchase_payments")

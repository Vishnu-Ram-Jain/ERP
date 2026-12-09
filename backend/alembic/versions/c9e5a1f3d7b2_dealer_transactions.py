"""dealer_transactions: settlements of dealer balances (ERP-DEV-034, owner decision 2026-12-09)

Additive only: three new tables; no existing table, column or row is changed.

* dealer_transactions: one row per transaction (Transaction ID ``DT`` + FY + dealer code +
  shop-wide counter, unique; dealer; date; direction pay/receive; status active/cancelled;
  current version; conversion rate > 0; idempotency key, unique).
* dealer_transaction_allocations: what each version settles per liability (the opening
  balance, or one purchase), with the ledger entry it posted.
* dealer_transaction_exchanges: the money (per payment mode) and metal (gross, purity,
  pure) that changed hands in each version.

Ledger movements use the existing append-only ``dealer_ledger_entries`` with
``source_type = 'dealer_txn'``. The four ``dealer_transaction:*`` permissions are added
by the seed (``python -m app.seed``), like every other permission.

DOWNGRADE LOSES DATA: it deletes every ``dealer_txn`` ledger entry (otherwise dealer
balances would keep movements whose source no longer exists), the four permission codes
and their grants, and drops the three tables. Every dealer transaction recorded after the
upgrade is lost. Development / scratch databases only; export first anywhere else.

Revision ID: c9e5a1f3d7b2
Revises: b8d4f0e2c6a3
Create Date: 2026-12-09 18:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c9e5a1f3d7b2"
down_revision: Union[str, None] = "b8d4f0e2c6a3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_MONEY = sa.Numeric(14, 2)
_METAL = sa.Numeric(12, 3)
_RATE = sa.Numeric(12, 2)
_NOW = sa.text("(CURRENT_TIMESTAMP)")
_DT = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "dealer_transactions",
        sa.Column("txn_no", sa.String(length=40), nullable=False),
        sa.Column("dealer_id", sa.Integer(), nullable=False),
        sa.Column("txn_date", sa.Date(), nullable=False),
        sa.Column("direction", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("conversion_rate", _RATE, nullable=True),
        sa.Column("remark", sa.Text(), server_default="", nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("request_hash", sa.String(length=64), server_default="", nullable=False),
        sa.Column("cancel_reason", sa.Text(), server_default="", nullable=False),
        sa.Column("cancelled_at", _DT, nullable=True),
        sa.Column("cancelled_by", sa.Integer(), nullable=True),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", _DT, server_default=_NOW, nullable=False),
        sa.Column("updated_at", _DT, server_default=_NOW, nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.Column("deleted_at", _DT, nullable=True),
        sa.CheckConstraint("direction IN ('pay', 'receive')", name=op.f("ck_dealer_transactions_direction_valid")),
        sa.CheckConstraint("status IN ('active', 'cancelled')", name=op.f("ck_dealer_transactions_status_valid")),
        sa.CheckConstraint("conversion_rate IS NULL OR conversion_rate > 0",
                           name=op.f("ck_dealer_transactions_rate_positive")),
        sa.CheckConstraint("version >= 1", name=op.f("ck_dealer_transactions_version_positive")),
        sa.ForeignKeyConstraint(["dealer_id"], ["dealers.id"], name=op.f("fk_dealer_transactions_dealer_id_dealers")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dealer_transactions")),
        sa.UniqueConstraint("txn_no", name=op.f("uq_dealer_transactions_txn_no")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_dealer_transactions_idempotency_key")),
    )
    op.create_index(op.f("ix_dealer_transactions_dealer_id"), "dealer_transactions", ["dealer_id"])
    op.create_index(op.f("ix_dealer_transactions_txn_date"), "dealer_transactions", ["txn_date"])
    op.create_index(op.f("ix_dealer_transactions_status"), "dealer_transactions", ["status"])
    op.create_index(op.f("ix_dealer_transactions_is_deleted"), "dealer_transactions", ["is_deleted"])

    op.create_table(
        "dealer_transaction_allocations",
        sa.Column("transaction_id", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("target", sa.String(length=10), nullable=False),
        sa.Column("purchase_id", sa.Integer(), nullable=True),
        sa.Column("value_by_money", _MONEY, nullable=False),
        sa.Column("value_by_metal", _MONEY, nullable=False),
        sa.Column("metal_by_metal", _METAL, nullable=False),
        sa.Column("metal_by_money", _METAL, nullable=False),
        sa.Column("conversion_rate", _RATE, nullable=True),
        sa.Column("ledger_entry_id", sa.Integer(), nullable=True),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", _DT, server_default=_NOW, nullable=False),
        sa.CheckConstraint("target IN ('opening', 'purchase')", name=op.f("ck_dealer_transaction_allocations_target_valid")),
        sa.CheckConstraint(
            "(target = 'opening' AND purchase_id IS NULL) OR (target = 'purchase' AND purchase_id IS NOT NULL)",
            name=op.f("ck_dealer_transaction_allocations_target_matches_purchase")),
        sa.CheckConstraint("value_by_money >= 0 AND value_by_metal >= 0 AND metal_by_metal >= 0 "
                           "AND metal_by_money >= 0", name=op.f("ck_dealer_transaction_allocations_amounts_not_negative")),
        sa.ForeignKeyConstraint(["transaction_id"], ["dealer_transactions.id"],
                                name=op.f("fk_dealer_transaction_allocations_transaction_id_dealer_transactions")),
        sa.ForeignKeyConstraint(["purchase_id"], ["purchases.id"],
                                name=op.f("fk_dealer_transaction_allocations_purchase_id_purchases")),
        sa.ForeignKeyConstraint(["ledger_entry_id"], ["dealer_ledger_entries.id"],
                                name=op.f("fk_dealer_transaction_allocations_ledger_entry_id_dealer_ledger_entries")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dealer_transaction_allocations")),
    )
    op.create_index(op.f("ix_dealer_transaction_allocations_transaction_id"), "dealer_transaction_allocations",
                    ["transaction_id"])
    op.create_index(op.f("ix_dealer_transaction_allocations_purchase_id"), "dealer_transaction_allocations",
                    ["purchase_id"])
    op.create_index("ix_dealer_transaction_allocations_txn_version", "dealer_transaction_allocations",
                    ["transaction_id", "version"])

    op.create_table(
        "dealer_transaction_exchanges",
        sa.Column("transaction_id", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("mode", sa.String(length=30), server_default="", nullable=False),
        sa.Column("amount", _MONEY, nullable=False),
        sa.Column("reference", sa.String(length=60), server_default="", nullable=False),
        sa.Column("gross_wt", _METAL, nullable=False),
        sa.Column("purity_pct", sa.Numeric(6, 3), nullable=False),
        sa.Column("pure_wt", _METAL, nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", _DT, server_default=_NOW, nullable=False),
        sa.CheckConstraint("kind IN ('money', 'metal')", name=op.f("ck_dealer_transaction_exchanges_kind_valid")),
        sa.CheckConstraint("amount >= 0 AND gross_wt >= 0 AND pure_wt >= 0",
                           name=op.f("ck_dealer_transaction_exchanges_amounts_not_negative")),
        sa.CheckConstraint("purity_pct >= 0 AND purity_pct <= 100",
                           name=op.f("ck_dealer_transaction_exchanges_purity_range")),
        sa.ForeignKeyConstraint(["transaction_id"], ["dealer_transactions.id"],
                                name=op.f("fk_dealer_transaction_exchanges_transaction_id_dealer_transactions")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dealer_transaction_exchanges")),
    )
    op.create_index(op.f("ix_dealer_transaction_exchanges_transaction_id"), "dealer_transaction_exchanges",
                    ["transaction_id"])
    op.create_index("ix_dealer_transaction_exchanges_txn_version", "dealer_transaction_exchanges",
                    ["transaction_id", "version"])


def downgrade() -> None:
    op.drop_index("ix_dealer_transaction_exchanges_txn_version", table_name="dealer_transaction_exchanges")
    op.drop_index(op.f("ix_dealer_transaction_exchanges_transaction_id"), table_name="dealer_transaction_exchanges")
    op.drop_table("dealer_transaction_exchanges")
    op.drop_index("ix_dealer_transaction_allocations_txn_version", table_name="dealer_transaction_allocations")
    op.drop_index(op.f("ix_dealer_transaction_allocations_purchase_id"), table_name="dealer_transaction_allocations")
    op.drop_index(op.f("ix_dealer_transaction_allocations_transaction_id"), table_name="dealer_transaction_allocations")
    op.drop_table("dealer_transaction_allocations")
    # Data loss (see the docstring): the ledger movements of the dropped transactions.
    op.execute("DELETE FROM dealer_ledger_entries WHERE source_type = 'dealer_txn'")
    op.execute("DELETE FROM role_permissions WHERE permission_id IN "
               "(SELECT id FROM permissions WHERE code LIKE 'dealer_transaction:%')")
    op.execute("DELETE FROM user_permissions WHERE permission_id IN "
               "(SELECT id FROM permissions WHERE code LIKE 'dealer_transaction:%')")
    op.execute("DELETE FROM permissions WHERE code LIKE 'dealer_transaction:%'")
    op.drop_index(op.f("ix_dealer_transactions_is_deleted"), table_name="dealer_transactions")
    op.drop_index(op.f("ix_dealer_transactions_status"), table_name="dealer_transactions")
    op.drop_index(op.f("ix_dealer_transactions_txn_date"), table_name="dealer_transactions")
    op.drop_index(op.f("ix_dealer_transactions_dealer_id"), table_name="dealer_transactions")
    op.drop_table("dealer_transactions")

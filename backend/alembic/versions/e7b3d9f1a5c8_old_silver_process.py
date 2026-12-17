"""old_silver_process: Old Silver Process, Melting and Shop Metal Stock (owner-approved 2026-12-17)

Additive:

* ``old_silver_items.status`` also accepts ``processing`` (in an active Melting entry or Old
  Silver Receipt) and ``processed`` (check ``status_valid`` rebuilt; the partial index
  ``uq_old_silver_items_restocked_source`` is dropped before the table rebuild and recreated).
* ``old_silver_batches``: Melting entries and Old Silver Receipts (number, kind, status, totals,
  recovered pure weight, melting %, loss, process / cancel details, unique Idempotency-Key).
* ``old_silver_batch_lines``: one exchange item per line, with a copy of the item and its bill;
  partial unique index ``uq_old_silver_batch_lines_active_item`` (one ACTIVE line per item).
* ``old_silver_tag_requests``: idempotency of Old Silver Receipt tagging.
* ``products.old_silver_line_id`` (nullable, indexed, FK): the receipt line a retagged piece
  came from.
* ``shop_metal_stock`` (one row, inserted here: ``activated_at`` = now, balance 0) and
  ``shop_metal_movements`` (append-only, signed pure grams).

Not a schema change: the four permissions ``old_silver:read``, ``old_silver:process``,
``shop_metal:read`` and ``shop_metal:adjust`` (added by the application's permission catalogue
at start-up; Admin only by default).

Existing rows are unchanged: every exchange item keeps its status, no product gets a receipt
line, and no movement is created for any existing Dealer Transaction (they were all created
before ``activated_at``, so they are historical and never move metal).

DOWNGRADE IS REFUSED as soon as any process data exists (a Melting entry or Old Silver Receipt
of any status, a retagged piece, an exchange item in processing / processed, a tagging request
or a metal movement): removing it would lose the processing history and the metal stock.
Restore a backup taken before the upgrade instead. With no such data the downgrade restores the
previous schema exactly and removes the four permissions with their grants.

Revision ID: e7b3d9f1a5c8
Revises: a9c4e6f8b2d5
Create Date: 2026-12-17 12:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e7b3d9f1a5c8"
down_revision: Union[str, None] = "a9c4e6f8b2d5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_OS = "old_silver_items"
_OLD_STATUS = "status IN ('received', 'cancelled', 'restocked')"
_NEW_STATUS = "status IN ('received', 'cancelled', 'restocked', 'processing', 'processed')"
_RESTOCKED = "status = 'restocked'"
_MONEY = sa.Numeric(14, 2)
_METAL = sa.Numeric(12, 3)
_PERMS = ("old_silver:read", "old_silver:process", "shop_metal:read", "shop_metal:adjust")


def _drop_restocked_index() -> None:
    op.drop_index("uq_old_silver_items_restocked_source", table_name=_OS)


def _create_restocked_index() -> None:
    op.create_index("uq_old_silver_items_restocked_source", _OS, ["source_sale_item_id"], unique=True,
                    sqlite_where=sa.text(_RESTOCKED), postgresql_where=sa.text(_RESTOCKED))


def upgrade() -> None:
    _drop_restocked_index()
    with op.batch_alter_table(_OS, schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("ck_old_silver_items_status_valid"), type_="check")
        batch_op.create_check_constraint("status_valid", _NEW_STATUS)
    _create_restocked_index()

    op.create_table(
        "old_silver_batches",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("batch_no", sa.String(length=40), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("batch_date", sa.Date(), nullable=False),
        sa.Column("branch_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("remark", sa.Text(), nullable=False, server_default=""),
        sa.Column("item_count", sa.Integer(), nullable=False),
        sa.Column("gross_wt", _METAL, nullable=False),
        sa.Column("net_wt", _METAL, nullable=False),
        sa.Column("pure_wt", _METAL, nullable=False),
        sa.Column("value", _MONEY, nullable=False),
        sa.Column("recovered_pure_wt", _METAL, nullable=True),
        sa.Column("melting_pct", sa.Numeric(7, 3), nullable=True),
        sa.Column("loss_wt", _METAL, nullable=True),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("processed_by", sa.Integer(), nullable=True),
        sa.Column("cancel_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_by", sa.Integer(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.CheckConstraint("kind IN ('melting', 'receipt')", name=op.f("ck_old_silver_batches_kind_valid")),
        sa.CheckConstraint("(kind = 'melting' AND status IN ('pending', 'processed', 'cancelled')) OR "
                           "(kind = 'receipt' AND status IN ('open', 'completed', 'cancelled'))",
                           name=op.f("ck_old_silver_batches_status_valid")),
        sa.CheckConstraint("item_count >= 1 AND gross_wt > 0 AND net_wt >= 0 AND pure_wt >= 0 AND value >= 0",
                           name=op.f("ck_old_silver_batches_totals_valid")),
        sa.CheckConstraint("recovered_pure_wt IS NULL OR recovered_pure_wt > 0",
                           name=op.f("ck_old_silver_batches_recovered_positive")),
        sa.ForeignKeyConstraint(["branch_id"], ["branches.id"], name=op.f("fk_old_silver_batches_branch_id_branches")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_old_silver_batches")),
        sa.UniqueConstraint("batch_no", name=op.f("uq_old_silver_batches_batch_no")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_old_silver_batches_idempotency_key")),
    )
    for col in ("kind", "batch_date", "status"):
        op.create_index(op.f(f"ix_old_silver_batches_{col}"), "old_silver_batches", [col], unique=False)

    op.create_table(
        "old_silver_batch_lines",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("batch_id", sa.Integer(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("old_silver_item_id", sa.Integer(), nullable=False),
        sa.Column("sale_id", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("bill_no", sa.String(length=40), nullable=False, server_default=""),
        sa.Column("bill_date", sa.Date(), nullable=True),
        sa.Column("category_id", sa.Integer(), nullable=True),
        sa.Column("category_name", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("subcategory_id", sa.Integer(), nullable=True),
        sa.Column("subcategory_name", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("gross_wt", _METAL, nullable=False),
        sa.Column("net_wt", _METAL, nullable=False),
        sa.Column("purity_pct", sa.Numeric(6, 3), nullable=False),
        sa.Column("pure_wt", _METAL, nullable=False),
        sa.Column("value", _MONEY, nullable=False),
        sa.Column("purity_id", sa.Integer(), nullable=True),
        sa.Column("closed", sa.Boolean(), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_by", sa.Integer(), nullable=True),
        sa.CheckConstraint("gross_wt > 0 AND net_wt >= 0 AND pure_wt >= 0 AND value >= 0",
                           name=op.f("ck_old_silver_batch_lines_amounts_valid")),
        sa.CheckConstraint("purity_pct > 0 AND purity_pct <= 100", name=op.f("ck_old_silver_batch_lines_purity_range")),
        sa.ForeignKeyConstraint(["batch_id"], ["old_silver_batches.id"],
                                name=op.f("fk_old_silver_batch_lines_batch_id_old_silver_batches")),
        sa.ForeignKeyConstraint(["old_silver_item_id"], ["old_silver_items.id"],
                                name=op.f("fk_old_silver_batch_lines_old_silver_item_id_old_silver_items")),
        sa.ForeignKeyConstraint(["sale_id"], ["sales.id"], name=op.f("fk_old_silver_batch_lines_sale_id_sales")),
        sa.ForeignKeyConstraint(["category_id"], ["product_categories.id"],
                                name=op.f("fk_old_silver_batch_lines_category_id_product_categories")),
        sa.ForeignKeyConstraint(["subcategory_id"], ["product_subcategories.id"],
                                name=op.f("fk_old_silver_batch_lines_subcategory_id_product_subcategories")),
        sa.ForeignKeyConstraint(["purity_id"], ["purities.id"], name=op.f("fk_old_silver_batch_lines_purity_id_purities")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_old_silver_batch_lines")),
    )
    for col in ("batch_id", "old_silver_item_id", "sale_id"):
        op.create_index(op.f(f"ix_old_silver_batch_lines_{col}"), "old_silver_batch_lines", [col], unique=False)
    op.create_index("uq_old_silver_batch_lines_active_item", "old_silver_batch_lines", ["old_silver_item_id"],
                    unique=True, sqlite_where=sa.text("is_active = 1"), postgresql_where=sa.text("is_active"))

    op.create_table(
        "old_silver_tag_requests",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), nullable=False),
        sa.Column("line_id", sa.Integer(), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("response", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["line_id"], ["old_silver_batch_lines.id"],
                                name=op.f("fk_old_silver_tag_requests_line_id_old_silver_batch_lines")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_old_silver_tag_requests")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_old_silver_tag_requests_idempotency_key")),
    )
    op.create_index(op.f("ix_old_silver_tag_requests_line_id"), "old_silver_tag_requests", ["line_id"], unique=False)

    with op.batch_alter_table("products", schema=None) as batch_op:
        batch_op.add_column(sa.Column("old_silver_line_id", sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f("ix_products_old_silver_line_id"), ["old_silver_line_id"], unique=False)
        batch_op.create_foreign_key(batch_op.f("fk_products_old_silver_line_id_old_silver_batch_lines"),
                                    "old_silver_batch_lines", ["old_silver_line_id"], ["id"])

    op.create_table(
        "shop_metal_stock",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("balance", _METAL, nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("balance >= 0", name=op.f("ck_shop_metal_stock_balance_not_negative")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_shop_metal_stock")),
    )
    op.create_table(
        "shop_metal_movements",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("movement_date", sa.Date(), nullable=False),
        sa.Column("source_type", sa.String(length=20), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=True),
        sa.Column("source_version", sa.Integer(), nullable=True),
        sa.Column("reference", sa.String(length=40), nullable=False, server_default=""),
        sa.Column("pure_wt", _METAL, nullable=False),
        sa.Column("gross_wt", _METAL, nullable=True),
        sa.Column("purity_pct", sa.Numeric(6, 3), nullable=True),
        sa.Column("balance_after", _METAL, nullable=False),
        sa.Column("reverses_id", sa.Integer(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("source_type IN ('opening', 'adjustment', 'melting', 'dealer_transaction')",
                           name=op.f("ck_shop_metal_movements_source_valid")),
        sa.CheckConstraint("pure_wt <> 0", name=op.f("ck_shop_metal_movements_pure_not_zero")),
        sa.CheckConstraint("balance_after >= 0", name=op.f("ck_shop_metal_movements_balance_not_negative")),
        sa.ForeignKeyConstraint(["reverses_id"], ["shop_metal_movements.id"],
                                name=op.f("fk_shop_metal_movements_reverses_id_shop_metal_movements")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_shop_metal_movements")),
        sa.UniqueConstraint("reverses_id", name=op.f("uq_shop_metal_movements_reverses_id")),
    )
    for col in ("movement_date", "source_type", "source_id"):
        op.create_index(op.f(f"ix_shop_metal_movements_{col}"), "shop_metal_movements", [col], unique=False)
    # Tracking starts now: every existing Dealer Transaction is historical (no movements).
    op.execute(sa.text("INSERT INTO shop_metal_stock (id, activated_at, balance, updated_at) "
                       "VALUES (1, CURRENT_TIMESTAMP, 0, CURRENT_TIMESTAMP)"))


def downgrade() -> None:
    bind = op.get_bind()
    checks = {
        "Melting entr(ies) / Old Silver Receipt(s)": "SELECT count(*) FROM old_silver_batches",
        "retagged old silver piece(s)": "SELECT count(*) FROM products WHERE old_silver_line_id IS NOT NULL",
        "exchange item(s) in processing or processed":
            f"SELECT count(*) FROM {_OS} WHERE status IN ('processing', 'processed')",
        "old silver tagging request(s)": "SELECT count(*) FROM old_silver_tag_requests",
        "Shop Metal Stock movement(s)": "SELECT count(*) FROM shop_metal_movements",
    }
    found = [f"{n} {label}" for label, sql in checks.items() if (n := bind.execute(sa.text(sql)).scalar())]
    if found:
        raise RuntimeError(
            f"Downgrade refused: {', '.join(found)} exist. Removing them would lose the old silver processing "
            "history and the Shop Metal Stock. Restore a backup taken before revision e7b3d9f1a5c8 instead.")
    op.drop_table("shop_metal_movements")
    op.drop_table("shop_metal_stock")
    with op.batch_alter_table("products", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("fk_products_old_silver_line_id_old_silver_batch_lines"),
                                 type_="foreignkey")
        batch_op.drop_index(batch_op.f("ix_products_old_silver_line_id"))
        batch_op.drop_column("old_silver_line_id")
    op.drop_table("old_silver_tag_requests")
    op.drop_table("old_silver_batch_lines")
    op.drop_table("old_silver_batches")
    _drop_restocked_index()
    with op.batch_alter_table(_OS, schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("ck_old_silver_items_status_valid"), type_="check")
        batch_op.create_check_constraint("status_valid", _OLD_STATUS)
    _create_restocked_index()
    # The permissions came from the application catalogue; remove them with their grants
    # (ERP-DEV-052: a downgrade must not leave permission rows of a removed feature).
    codes = ", ".join(f"'{c}'" for c in _PERMS)
    ids = f"SELECT id FROM permissions WHERE code IN ({codes})"
    bind.execute(sa.text(f"DELETE FROM role_permissions WHERE permission_id IN ({ids})"))
    bind.execute(sa.text(f"DELETE FROM user_permissions WHERE permission_id IN ({ids})"))
    bind.execute(sa.text(f"DELETE FROM permissions WHERE code IN ({codes})"))

"""purchase_return: Purchase Return Notes, tagged and untagged returns (owner-approved 2026-12-16)

Additive:

* ``purchase_return_batches``: one row per submission (unique Idempotency-Key, request hash).
* ``purchase_returns``: one return (note) per dealer: method, totals, default and agreed
  amount, ledger effect, part that reduced the source purchases (``applied_*``), part owed by
  the dealer on the note (``due_*``), what Receives settled of it (``dealer_settled_*``),
  balance before / after, frozen dealer details (``document``), cancellation.
* ``purchase_return_items``: the items of each version (tagged piece or untagged quantity /
  weight of a purchase line) with their snapshot and settlement share; partial unique index
  ``uq_purchase_return_items_current_product``: one piece on at most one active return.
* ``purchase_return_applications``: where each version's debit went (``purchase`` / ``return``)
  and the ledger entry it posted.
* ``dealer_transaction_allocations.purchase_return_id`` (nullable, indexed, FK): a Receive may
  settle what a note leaves owed (target ``'purchase_return'``); checks ``target_valid`` and
  ``target_matches_source`` are rebuilt to allow it.

Not a schema change: the inventory status ``returned`` (``products.status`` has no check), the
dealer-ledger source ``purchase_return`` and the four ``purchase_return:*`` permissions (added
by the application's permission catalogue at start-up, like every permission).

Existing rows are unchanged: every existing allocation has ``purchase_return_id`` NULL and a
target that the rebuilt checks still accept. No amount, ledger entry, inventory row or balance
changes.

DOWNGRADE IS REFUSED as soon as any Purchase Return data exists (a return of any status, an
allocation settling a note, a ``returned`` piece or a ``purchase_return`` ledger entry):
dropping it would lose the history of goods sent back and leave ledger entries without their
source. Restore a backup taken before the upgrade instead. With no such data, the downgrade
restores the previous schema exactly and removes the four permissions with their grants.

Revision ID: a9c4e6f8b2d5
Revises: d8e2f4a6b1c3
Create Date: 2026-12-16 12:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a9c4e6f8b2d5"
down_revision: Union[str, None] = "d8e2f4a6b1c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_A = "dealer_transaction_allocations"
_OLD_TARGETS = "target IN ('opening', 'purchase', 'sale')"
_OLD_MATCH = ("(target = 'opening' AND purchase_id IS NULL AND sale_id IS NULL) OR "
              "(target = 'purchase' AND purchase_id IS NOT NULL AND sale_id IS NULL) OR "
              "(target = 'sale' AND sale_id IS NOT NULL AND purchase_id IS NULL)")
_NEW_TARGETS = "target IN ('opening', 'purchase', 'sale', 'purchase_return')"
_NEW_MATCH = ("(target = 'opening' AND purchase_id IS NULL AND sale_id IS NULL AND purchase_return_id IS NULL) OR "
              "(target = 'purchase' AND purchase_id IS NOT NULL AND sale_id IS NULL AND purchase_return_id IS NULL) OR "
              "(target = 'sale' AND sale_id IS NOT NULL AND purchase_id IS NULL AND purchase_return_id IS NULL) OR "
              "(target = 'purchase_return' AND purchase_return_id IS NOT NULL AND purchase_id IS NULL "
              "AND sale_id IS NULL)")
_MONEY = sa.Numeric(14, 2)
_METAL = sa.Numeric(12, 3)
_CURRENT = "is_current = 1 AND product_id IS NOT NULL"
_CURRENT_PG = "is_current AND product_id IS NOT NULL"


def _money(name: str, **kw) -> sa.Column:
    return sa.Column(name, _MONEY, nullable=False, server_default="0", **kw)


def _metal(name: str) -> sa.Column:
    return sa.Column(name, _METAL, nullable=False, server_default="0")


def upgrade() -> None:
    op.create_table(
        "purchase_return_batches",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_purchase_return_batches")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_purchase_return_batches_idempotency_key")),
    )
    op.create_table(
        "purchase_returns",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("return_no", sa.String(length=40), nullable=False),
        sa.Column("batch_id", sa.Integer(), nullable=False),
        sa.Column("branch_id", sa.Integer(), nullable=False),
        sa.Column("dealer_id", sa.Integer(), nullable=False),
        sa.Column("return_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("remark", sa.Text(), nullable=False, server_default=""),
        sa.Column("method", sa.String(length=12), nullable=False),
        sa.Column("metal_basis", sa.String(length=8), nullable=True),
        sa.Column("total_pcs", sa.Integer(), nullable=False, server_default="0"),
        _metal("gross_wt"), _metal("net_wt"), _metal("pure_wt"),
        _money("purchase_value"), _money("mc_total"), _money("default_amount"), _money("settle_amount"),
        sa.Column("amount_reason", sa.Text(), nullable=False, server_default=""),
        _metal("settle_metal"),
        _money("ledger_value"), _metal("ledger_metal"),
        _money("applied_value"), _metal("applied_metal"), _money("due_value"), _metal("due_metal"),
        _money("dealer_settled_value"), _metal("dealer_settled_metal"),
        _money("balance_before_value"), _metal("balance_before_metal"),
        _money("balance_after_value"), _metal("balance_after_metal"),
        sa.Column("document", sa.JSON(), nullable=False),
        sa.Column("cancel_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('active', 'cancelled')", name=op.f("ck_purchase_returns_status_valid")),
        sa.CheckConstraint("method IN ('gross', 'pure', 'value', 'metal_value')",
                           name=op.f("ck_purchase_returns_method_valid")),
        sa.CheckConstraint("(method = 'metal_value' AND metal_basis IS NOT NULL AND metal_basis IN ('gross', 'pure')) OR "
                           "(method <> 'metal_value' AND metal_basis IS NULL)",
                           name=op.f("ck_purchase_returns_basis_matches_method")),
        sa.CheckConstraint("version >= 1", name=op.f("ck_purchase_returns_version_positive")),
        sa.CheckConstraint("applied_value >= 0 AND applied_metal >= 0 AND due_value >= 0 AND due_metal >= 0 "
                           "AND dealer_settled_value >= 0 AND dealer_settled_metal >= 0",
                           name=op.f("ck_purchase_returns_amounts_not_negative")),
        sa.CheckConstraint("dealer_settled_value <= due_value AND dealer_settled_metal <= due_metal",
                           name=op.f("ck_purchase_returns_settled_within_due")),
        sa.ForeignKeyConstraint(["batch_id"], ["purchase_return_batches.id"],
                                name=op.f("fk_purchase_returns_batch_id_purchase_return_batches")),
        sa.ForeignKeyConstraint(["branch_id"], ["branches.id"], name=op.f("fk_purchase_returns_branch_id_branches")),
        sa.ForeignKeyConstraint(["dealer_id"], ["dealers.id"], name=op.f("fk_purchase_returns_dealer_id_dealers")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_purchase_returns")),
        sa.UniqueConstraint("return_no", name=op.f("uq_purchase_returns_return_no")),
    )
    for col in ("batch_id", "dealer_id", "return_date", "status", "is_deleted"):
        op.create_index(op.f(f"ix_purchase_returns_{col}"), "purchase_returns", [col], unique=False)

    op.create_table(
        "purchase_return_items",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("return_id", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=True),
        sa.Column("purchase_id", sa.Integer(), nullable=False),
        sa.Column("purchase_item_id", sa.Integer(), nullable=False),
        sa.Column("qty", sa.Integer(), nullable=False),
        sa.Column("seq_after_product_id", sa.Integer(), nullable=True),
        sa.Column("weighted", sa.Boolean(), nullable=False),
        _metal("gross_wt"), _metal("net_wt"), _metal("pure_wt"), _money("mc_amount"),
        sa.Column("purchase_value", _MONEY, nullable=True),
        sa.Column("cost_discrepancy", _MONEY, nullable=True),
        _money("settle_value"), _money("debit_value"), _metal("debit_metal"),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.CheckConstraint("kind IN ('tagged', 'untagged')", name=op.f("ck_purchase_return_items_kind_valid")),
        sa.CheckConstraint("(kind = 'tagged' AND product_id IS NOT NULL AND qty = 1) OR "
                           "(kind = 'untagged' AND product_id IS NULL AND qty >= 1)",
                           name=op.f("ck_purchase_return_items_kind_matches_source")),
        sa.CheckConstraint("gross_wt >= 0 AND net_wt >= 0 AND pure_wt >= 0 AND mc_amount >= 0 AND settle_value >= 0 "
                           "AND debit_value >= 0 AND debit_metal >= 0",
                           name=op.f("ck_purchase_return_items_amounts_not_negative")),
        sa.ForeignKeyConstraint(["return_id"], ["purchase_returns.id"],
                                name=op.f("fk_purchase_return_items_return_id_purchase_returns")),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], name=op.f("fk_purchase_return_items_product_id_products")),
        sa.ForeignKeyConstraint(["purchase_id"], ["purchases.id"],
                                name=op.f("fk_purchase_return_items_purchase_id_purchases")),
        sa.ForeignKeyConstraint(["purchase_item_id"], ["purchase_items.id"],
                                name=op.f("fk_purchase_return_items_purchase_item_id_purchase_items")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_purchase_return_items")),
    )
    for col in ("return_id", "product_id", "purchase_id", "purchase_item_id"):
        op.create_index(op.f(f"ix_purchase_return_items_{col}"), "purchase_return_items", [col], unique=False)
    op.create_index("ix_purchase_return_items_return_version", "purchase_return_items", ["return_id", "version"],
                    unique=False)
    op.create_index("uq_purchase_return_items_current_product", "purchase_return_items", ["product_id"], unique=True,
                    sqlite_where=sa.text(_CURRENT), postgresql_where=sa.text(_CURRENT_PG))

    op.create_table(
        "purchase_return_applications",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("return_id", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("target", sa.String(length=10), nullable=False),
        sa.Column("purchase_id", sa.Integer(), nullable=True),
        _money("value"), _metal("metal"),
        sa.Column("ledger_entry_id", sa.Integer(), nullable=True),
        sa.CheckConstraint("target IN ('purchase', 'return')", name=op.f("ck_purchase_return_applications_target_valid")),
        sa.CheckConstraint("(target = 'purchase' AND purchase_id IS NOT NULL) OR "
                           "(target = 'return' AND purchase_id IS NULL)",
                           name=op.f("ck_purchase_return_applications_target_matches_source")),
        sa.CheckConstraint("value >= 0 AND metal >= 0", name=op.f("ck_purchase_return_applications_amounts_not_negative")),
        sa.ForeignKeyConstraint(["return_id"], ["purchase_returns.id"],
                                name=op.f("fk_purchase_return_applications_return_id_purchase_returns")),
        sa.ForeignKeyConstraint(["purchase_id"], ["purchases.id"],
                                name=op.f("fk_purchase_return_applications_purchase_id_purchases")),
        sa.ForeignKeyConstraint(["ledger_entry_id"], ["dealer_ledger_entries.id"],
                                name=op.f("fk_purchase_return_applications_ledger_entry_id_dealer_ledger_entries")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_purchase_return_applications")),
    )
    for col in ("return_id", "purchase_id"):
        op.create_index(op.f(f"ix_purchase_return_applications_{col}"), "purchase_return_applications", [col],
                        unique=False)
    op.create_index("ix_purchase_return_applications_return_version", "purchase_return_applications",
                    ["return_id", "version"], unique=False)

    with op.batch_alter_table(_A, schema=None) as batch_op:
        batch_op.add_column(sa.Column("purchase_return_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(batch_op.f("fk_dealer_transaction_allocations_purchase_return_id_purchase_returns"),
                                    "purchase_returns", ["purchase_return_id"], ["id"])
        batch_op.create_index(batch_op.f("ix_dealer_transaction_allocations_purchase_return_id"),
                              ["purchase_return_id"], unique=False)
        batch_op.drop_constraint(batch_op.f("ck_dealer_transaction_allocations_target_valid"), type_="check")
        batch_op.drop_constraint(batch_op.f("ck_dealer_transaction_allocations_target_matches_source"), type_="check")
        batch_op.create_check_constraint("target_valid", _NEW_TARGETS)
        batch_op.create_check_constraint("target_matches_source", _NEW_MATCH)


def downgrade() -> None:
    bind = op.get_bind()
    checks = {
        "purchase return(s)": "SELECT count(*) FROM purchase_returns",
        "Dealer Transaction allocation(s) settling a Purchase Return Note":
            f"SELECT count(*) FROM {_A} WHERE target = 'purchase_return' OR purchase_return_id IS NOT NULL",
        "returned inventory piece(s)": "SELECT count(*) FROM products WHERE status = 'returned'",
        "Purchase Return dealer-ledger entr(ies)":
            "SELECT count(*) FROM dealer_ledger_entries WHERE source_type = 'purchase_return'",
    }
    found = [f"{n} {label}" for label, sql in checks.items() if (n := bind.execute(sa.text(sql)).scalar())]
    if found:
        raise RuntimeError(
            f"Downgrade refused: {', '.join(found)} exist. Removing them would lose the history of goods returned to "
            "dealers and leave ledger entries without their source. Restore a backup taken before revision "
            "a9c4e6f8b2d5 instead.")
    with op.batch_alter_table(_A, schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("ck_dealer_transaction_allocations_target_matches_source"), type_="check")
        batch_op.drop_constraint(batch_op.f("ck_dealer_transaction_allocations_target_valid"), type_="check")
        batch_op.create_check_constraint("target_valid", _OLD_TARGETS)
        batch_op.create_check_constraint("target_matches_source", _OLD_MATCH)
        batch_op.drop_index(batch_op.f("ix_dealer_transaction_allocations_purchase_return_id"))
        batch_op.drop_constraint(batch_op.f("fk_dealer_transaction_allocations_purchase_return_id_purchase_returns"),
                                 type_="foreignkey")
        batch_op.drop_column("purchase_return_id")
    op.drop_table("purchase_return_applications")
    op.drop_table("purchase_return_items")
    op.drop_table("purchase_returns")
    op.drop_table("purchase_return_batches")
    # The permissions came from the application catalogue; remove them with their grants
    # (ERP-DEV-052: a downgrade must not leave permission rows of a removed feature).
    ids = "SELECT id FROM permissions WHERE code LIKE 'purchase\\_return:%' ESCAPE '\\'"
    bind.execute(sa.text(f"DELETE FROM role_permissions WHERE permission_id IN ({ids})"))
    bind.execute(sa.text(f"DELETE FROM user_permissions WHERE permission_id IN ({ids})"))
    bind.execute(sa.text(f"DELETE FROM permissions WHERE code LIKE 'purchase\\_return:%' ESCAPE '\\'"))

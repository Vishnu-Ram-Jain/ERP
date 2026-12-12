"""sales_enhancements: employee on a bill, per-line pricing snapshot, own-product exchange (owner 2026-12-12)

ERP-DEV-067, 068/070 and 075. Additive:

* ``sales.employee_id`` (nullable, indexed, FK ``employees.id``) and ``sales.employee_name``
  (VARCHAR(120), default ''): the employee who made the sale and the name as saved.
* ``sale_items.silver_rate`` NUMERIC(12,2) and ``sale_items.pricing_purity`` NUMERIC(7,3),
  both nullable: the Silver Rate and the pricing purity (purity points) a calculated line was
  priced at, so a line added later by a bill edit keeps its own rate.
* ``sale_items.exchanged`` BOOLEAN NOT NULL DEFAULT false: the line's piece was taken back in
  an own-product exchange. The line stays active on its bill (the sale stands), so the
  one-active-line-per-piece index ``uq_sale_items_active_product`` now leaves such lines out
  (``is_active AND NOT exchanged``) and the piece can be sold again.
* ``old_silver_items.own_product`` BOOLEAN NOT NULL DEFAULT false, ``product_id`` (FK
  ``products.id``), ``source_sale_item_id`` (FK ``sale_items.id``), ``source_value``
  NUMERIC(14,2): an own-product exchange row and its source sale line. Status may now also be
  'restocked'; check ``own_product_source`` ties the columns together; partial unique index
  ``uq_old_silver_items_restocked_source``: a sale line is taken back at most once while that
  exchange stands.

Existing rows are unchanged: bills get employee_id NULL and employee_name ''; sale lines get
NULL rates (their saved figures are never recalculated); every old silver row is an external
receipt (own_product false, no source) with status 'received' or 'cancelled', which satisfies
the new checks.

DOWNGRADE IS REFUSED as soon as any business data of the new rules exists, because dropping or
misreading it would lose history: an own-product exchange row or exchanged sale line (which stock
piece came back on which bill), a bill with an employee, a sale line with a saved Silver Rate or
pricing purity, or a line holding a share of a bill discount (``discount_type 'bill'``, which
the earlier code would read as a line discount). Restore a backup taken before the upgrade
instead. Otherwise (nothing saved since the upgrade) it restores the previous schema exactly.

Revision ID: d8e2f4a6b1c3
Revises: c3e7a9d5f1b4
Create Date: 2026-12-12 23:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d8e2f4a6b1c3"
down_revision: Union[str, None] = "c3e7a9d5f1b4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_OS = "old_silver_items"
_OLD_STATUS = "status IN ('received', 'cancelled')"
_NEW_STATUS = "status IN ('received', 'cancelled', 'restocked')"
_SOURCE = ("(own_product AND product_id IS NOT NULL AND source_sale_item_id IS NOT NULL "
           "AND source_value IS NOT NULL) OR (NOT own_product AND product_id IS NULL "
           "AND source_sale_item_id IS NULL AND status <> 'restocked')")
_WHERE = "status = 'restocked'"


def upgrade() -> None:
    with op.batch_alter_table("sales", schema=None) as batch_op:
        batch_op.add_column(sa.Column("employee_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("employee_name", sa.String(length=120), nullable=False, server_default=""))
        batch_op.create_foreign_key(batch_op.f("fk_sales_employee_id_employees"), "employees", ["employee_id"], ["id"])
        batch_op.create_index(batch_op.f("ix_sales_employee_id"), ["employee_id"], unique=False)

    with op.batch_alter_table("sale_items", schema=None) as batch_op:
        batch_op.add_column(sa.Column("silver_rate", sa.Numeric(12, 2), nullable=True))
        batch_op.add_column(sa.Column("pricing_purity", sa.Numeric(7, 3), nullable=True))
        batch_op.add_column(sa.Column("exchanged", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.drop_index("uq_sale_items_active_product", sqlite_where=sa.text("is_active = 1"),
                            postgresql_where=sa.text("is_active"))
        batch_op.create_index("uq_sale_items_active_product", ["product_id"], unique=True,
                              sqlite_where=sa.text("is_active = 1 AND exchanged = 0"),
                              postgresql_where=sa.text("is_active AND NOT exchanged"))

    with op.batch_alter_table(_OS, schema=None) as batch_op:
        batch_op.add_column(sa.Column("own_product", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column("product_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("source_sale_item_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("source_value", sa.Numeric(14, 2), nullable=True))
        batch_op.create_foreign_key(batch_op.f("fk_old_silver_items_product_id_products"),
                                    "products", ["product_id"], ["id"])
        batch_op.create_foreign_key(batch_op.f("fk_old_silver_items_source_sale_item_id_sale_items"),
                                    "sale_items", ["source_sale_item_id"], ["id"])
        batch_op.create_index(batch_op.f("ix_old_silver_items_product_id"), ["product_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_old_silver_items_source_sale_item_id"), ["source_sale_item_id"],
                              unique=False)
        batch_op.drop_constraint(batch_op.f("ck_old_silver_items_status_valid"), type_="check")
        batch_op.create_check_constraint("status_valid", _NEW_STATUS)
        batch_op.create_check_constraint("own_product_source", _SOURCE)
    op.create_index("uq_old_silver_items_restocked_source", _OS, ["source_sale_item_id"], unique=True,
                    sqlite_where=sa.text(_WHERE), postgresql_where=sa.text(_WHERE))


def downgrade() -> None:
    bind = op.get_bind()
    checks = {
        "own-product exchange row(s)": f"SELECT count(*) FROM {_OS} WHERE own_product OR status = 'restocked'",
        "exchanged sale line(s)": "SELECT count(*) FROM sale_items WHERE exchanged",
        "bill(s) with an employee": "SELECT count(*) FROM sales WHERE employee_id IS NOT NULL OR employee_name <> ''",
        "sale line(s) with a saved Silver Rate or pricing purity":
            "SELECT count(*) FROM sale_items WHERE silver_rate IS NOT NULL OR pricing_purity IS NOT NULL",
        "sale line(s) holding a share of a bill discount": "SELECT count(*) FROM sale_items WHERE discount_type = 'bill'",
    }
    found = [f"{n} {label}" for label, sql in checks.items() if (n := bind.execute(sa.text(sql)).scalar())]
    if found:
        raise RuntimeError(
            f"Downgrade refused: {', '.join(found)} exist. Removing or misreading them would lose sales history. "
            "Restore a backup taken before revision d8e2f4a6b1c3 instead.")
    op.drop_index("uq_old_silver_items_restocked_source", table_name=_OS)
    with op.batch_alter_table(_OS, schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("ck_old_silver_items_own_product_source"), type_="check")
        batch_op.drop_constraint(batch_op.f("ck_old_silver_items_status_valid"), type_="check")
        batch_op.create_check_constraint("status_valid", _OLD_STATUS)
        batch_op.drop_index(batch_op.f("ix_old_silver_items_source_sale_item_id"))
        batch_op.drop_index(batch_op.f("ix_old_silver_items_product_id"))
        batch_op.drop_constraint(batch_op.f("fk_old_silver_items_source_sale_item_id_sale_items"), type_="foreignkey")
        batch_op.drop_constraint(batch_op.f("fk_old_silver_items_product_id_products"), type_="foreignkey")
        batch_op.drop_column("source_value")
        batch_op.drop_column("source_sale_item_id")
        batch_op.drop_column("product_id")
        batch_op.drop_column("own_product")

    with op.batch_alter_table("sale_items", schema=None) as batch_op:
        batch_op.drop_index("uq_sale_items_active_product", sqlite_where=sa.text("is_active = 1 AND exchanged = 0"),
                            postgresql_where=sa.text("is_active AND NOT exchanged"))
        batch_op.create_index("uq_sale_items_active_product", ["product_id"], unique=True,
                              sqlite_where=sa.text("is_active = 1"), postgresql_where=sa.text("is_active"))
        batch_op.drop_column("exchanged")
        batch_op.drop_column("pricing_purity")
        batch_op.drop_column("silver_rate")

    with op.batch_alter_table("sales", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_sales_employee_id"))
        batch_op.drop_constraint(batch_op.f("fk_sales_employee_id_employees"), type_="foreignkey")
        batch_op.drop_column("employee_name")
        batch_op.drop_column("employee_id")

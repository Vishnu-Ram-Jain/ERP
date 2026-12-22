"""repairs_tray_order_types: Repair orders, Tray Number and the Order Type values (owner 2026-12-22)

Additive. New columns, every existing row keeping its meaning:

* ``product_orders.order_type`` ("new" | "repair"): every existing order becomes "new".
* ``sales.repair_charge``: the Amount Charged on a Repair bill (taxable, before GST); NULL (not a
  repair bill) on every existing bill.
* ``products.tray_no``: the Tray Number of a piece; blank on every existing piece.

Data (items 7 and 9):

* Order Type lookup (inventory): Purchase -> Purchases, Order -> Product Orders, Repair -> Repairs
  (same rows, so every piece keeps its classification); Exchange and Return are added. "Approval" has
  no counterpart in the new list: it is not mapped to an unrelated type but made inactive (kept for
  any piece that uses it).
* Tax Master: CGST 9 and SGST 9 with purpose "Repair" and IGST 18 with purpose "Repair_Others" (the
  owner's 18 % on repair charges), unless active rows with those purposes already exist.

DOWNGRADE IS REFUSED once a Repair order or a Tray Number exists (it would lose them). Otherwise it
restores the previous labels, removes Exchange / Return and the Repair tax rows when nothing uses
them, and drops the three columns.

Revision ID: c4e7a1d9b2f6
Revises: b3f9d1e7c5a2
Create Date: 2026-12-22 21:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c4e7a1d9b2f6"
down_revision: Union[str, None] = "b3f9d1e7c5a2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_RENAMES = (("Purchase", "Purchases"), ("Order", "Product Orders"), ("Repair", "Repairs"))
_ADDED = ("Exchange", "Return")
_REPAIR_TAXES = (("CGST - 9 (Repair)", "CGST", "9", "Repair"), ("SGST - 9 (Repair)", "SGST", "9", "Repair"),
                 ("IGST - 18 (Repair_Others)", "IGST", "18", "Repair_Others"))


def upgrade() -> None:
    with op.batch_alter_table("product_orders") as b:
        b.add_column(sa.Column("order_type", sa.String(length=10), server_default="new", nullable=False))
        b.create_index("ix_product_orders_order_type", ["order_type"])
    with op.batch_alter_table("sales") as b:
        b.add_column(sa.Column("repair_charge", sa.Numeric(precision=14, scale=2), nullable=True))
    with op.batch_alter_table("products") as b:
        b.add_column(sa.Column("tray_no", sa.String(length=30), server_default="", nullable=False))

    conn = op.get_bind()
    q = lambda sql, **kw: conn.execute(sa.text(sql), kw)  # noqa: E731
    for old, new in _RENAMES:
        taken = q("SELECT 1 FROM lookup_items WHERE category='order_type' AND label=:n", n=new).first()
        if not taken:
            q("UPDATE lookup_items SET label=:n, value=:n, updated_at=CURRENT_TIMESTAMP "
              "WHERE category='order_type' AND label=:o", n=new, o=old)
    q("UPDATE lookup_items SET is_active=:f, updated_at=CURRENT_TIMESTAMP WHERE category='order_type' AND label='Approval'",
      f=False)
    has_rows = q("SELECT COUNT(*) FROM lookup_items WHERE category='order_type'").scalar()
    if has_rows:
        top = q("SELECT COALESCE(MAX(sort_order), 0) FROM lookup_items WHERE category='order_type'").scalar()
        for n, label in enumerate(_ADDED, start=1):
            if not q("SELECT 1 FROM lookup_items WHERE category='order_type' AND label=:l", l=label).first():
                q("INSERT INTO lookup_items (category, label, value, is_active, sort_order, is_deleted, created_at, updated_at) "
                  "VALUES ('order_type', :l, :l, :t, :s, :f, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
                  l=label, t=True, f=False, s=top + n)

    for label, tax_type, rate, purpose in _REPAIR_TAXES:
        exists = q("SELECT 1 FROM taxes WHERE (purpose=:p AND tax_type=:t AND is_active=:a AND is_deleted=:d) OR label=:l",
                   p=purpose, t=tax_type, a=True, d=False, l=label).first()
        if not exists:
            q("INSERT INTO taxes (label, tax_type, rate, purpose, is_active, is_deleted, created_at, updated_at) "
              "VALUES (:l, :t, :r, :p, :a, :d, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
              l=label, t=tax_type, r=rate, p=purpose, a=True, d=False)


def downgrade() -> None:
    conn = op.get_bind()
    q = lambda sql, **kw: conn.execute(sa.text(sql), kw)  # noqa: E731
    repairs = q("SELECT COUNT(*) FROM product_orders WHERE order_type='repair'").scalar()
    trays = q("SELECT COUNT(*) FROM products WHERE tray_no <> ''").scalar()
    if repairs or trays:
        raise RuntimeError(
            f"Refusing to downgrade: {repairs} Repair order(s) and {trays} piece(s) with a Tray Number would lose "
            "that information. Restore the backup taken before the upgrade instead.")
    for label in _ADDED:
        used = q("SELECT COUNT(*) FROM products p JOIN lookup_items l ON l.id = p.order_type_id "
                 "WHERE l.category='order_type' AND l.label=:l", l=label).scalar()
        if not used:
            q("DELETE FROM lookup_items WHERE category='order_type' AND label=:l", l=label)
    for old, new in _RENAMES:
        if not q("SELECT 1 FROM lookup_items WHERE category='order_type' AND label=:o", o=old).first():
            q("UPDATE lookup_items SET label=:o, value=:o WHERE category='order_type' AND label=:n", o=old, n=new)
    q("UPDATE lookup_items SET is_active=:t WHERE category='order_type' AND label='Approval'", t=True)
    for label, *_ in _REPAIR_TAXES:
        q("DELETE FROM taxes WHERE label=:l", l=label)   # no Repair bill exists (checked above)

    with op.batch_alter_table("products") as b:
        b.drop_column("tray_no")
    with op.batch_alter_table("sales") as b:
        b.drop_column("repair_charge")
    with op.batch_alter_table("product_orders") as b:
        b.drop_index("ix_product_orders_order_type")
        b.drop_column("order_type")

"""Inventory Purchase Value and selling price (Sales Stage 2)

Owner decisions 2026-12-11 (Sales Module Design, Stage 2 technical design, "Approve as
recommended"). Upgrade adds two nullable money columns to ``products``:

* ``purchase_value``  the piece's cost: its share of its purchase line's stored Sub Total
                      (no GST), allocated in tagging order (asset id) as
                      round2(S x W<=i / L) - round2(S x W<i / L), with S = line Sub Total,
                      L = line Gross Wt (Pcs on a Piece line) and W = cumulative gross weight
                      (piece count) of the line's live pieces. NULL = cost unknown;
* ``sale_price``      Sale Rate of a weight piece (0 = priced at sale) or Sale Piece Price of
                      a Piece-line piece (NULL = Not Set).

and three sale-side charge columns (owner 2026-12-12, decision E: the sale charges are
separate from the purchase ones):

* ``sale_mc_type``       /gm, /pcs or % (of the metal value at sale); ``sale_mc`` is in it;
* ``sale_wastage``       wastage added at sale (3 dp);
* ``sale_wastage_type``  %, /gm or /pcs.

Backfill, from stored rows only (nothing is recalculated or invented):

* Purchase Value of every live (not voided) piece tagged from a purchase line, by the rule
  above. Voided pieces, direct entries and pieces of a line whose Sub Total or basis is not
  positive stay NULL (reported).
* Sale MC Type = the piece's MC Type (Sale MC shared it until now); Sale Wastage and its type =
  the piece's Wastage and Wst Type (sale pricing used them until now), so no piece's sale
  price changes.
* Sale Rate of weight pieces and direct entries = their existing Piece Rate (``pcs_rate``,
  owner decision 2: "inventory piece rate is the sale rate"); 0 stays 0. Piece-line pieces:
  NULL (Not Set): the purchase Piece Rate is never treated as a selling price.

No other column or row changes: purchase rows, payments, the dealer ledger, Tag Numbers and
``pcs_rate`` itself are untouched.

Downgrade drops the five columns. Data-loss risk: the backfilled Purchase Values (recomputable)
and every Sale Rate / Sale Piece Price entered after the upgrade are lost.

Revision ID: d2f7b4a9c1e6
Revises: c9e5a1f3d7b2
Create Date: 2026-12-11 12:00:00
"""
from decimal import ROUND_HALF_UP, Decimal
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d2f7b4a9c1e6"
down_revision: Union[str, None] = "c9e5a1f3d7b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CENT = Decimal("0.01")


def _r2(v: Decimal) -> Decimal:
    return v.quantize(_CENT, rounding=ROUND_HALF_UP)


def upgrade() -> None:
    with op.batch_alter_table("products", schema=None) as batch_op:
        batch_op.add_column(sa.Column("purchase_value", sa.Numeric(precision=14, scale=2), nullable=True))
        batch_op.add_column(sa.Column("sale_price", sa.Numeric(precision=14, scale=2), nullable=True))
        batch_op.add_column(sa.Column("sale_mc_type", sa.String(length=10), server_default="/gm", nullable=False))
        batch_op.add_column(sa.Column("sale_wastage", sa.Numeric(precision=12, scale=3), server_default="0",
                                      nullable=False))
        batch_op.add_column(sa.Column("sale_wastage_type", sa.String(length=10), server_default="%",
                                      nullable=False))

    bind = op.get_bind()
    # Sale charges start as the values sale pricing used until now (decision E).
    bind.execute(sa.text(
        "UPDATE products SET sale_mc_type = CASE WHEN mc_type IN ('/gm', '/pcs', '%') THEN mc_type ELSE '/gm' END, "
        "sale_wastage = COALESCE(wastage, 0), "
        "sale_wastage_type = CASE WHEN wastage_type IN ('%', '/gm', '/pcs') THEN wastage_type ELSE '%' END"))
    # Selling price: weight pieces and direct entries keep their Piece Rate as Sale Rate.
    bind.execute(sa.text(
        "UPDATE products SET sale_price = COALESCE(pcs_rate, 0) "
        "WHERE transaction_type IS NULL OR transaction_type <> 'piece'"
    ))

    # Purchase Value of the live pieces of every purchase line.
    lines = bind.execute(sa.text(
        "SELECT id, transaction_type, pcs, gross_wt, sub_total FROM purchase_items "
        "WHERE id IN (SELECT DISTINCT purchase_item_id FROM products "
        "WHERE purchase_item_id IS NOT NULL AND is_deleted = :f)"
    ), {"f": False}).all()
    allocated = unknown = 0
    for line in lines:
        piece = line.transaction_type == "piece"
        s = Decimal(str(line.sub_total or 0))
        basis = Decimal(int(line.pcs or 0)) if piece else Decimal(str(line.gross_wt or 0))
        pieces = bind.execute(sa.text(
            "SELECT id, gross_wt FROM products WHERE purchase_item_id = :lid AND is_deleted = :f "
            "ORDER BY id"
        ), {"lid": line.id, "f": False}).all()
        if s <= 0 or basis <= 0:
            unknown += len(pieces)
            continue
        w = Decimal("0")
        prev = _r2(s * w / basis)
        for p in pieces:
            w += Decimal(1) if piece else Decimal(str(p.gross_wt or 0))
            cur = _r2(s * w / basis)
            bind.execute(sa.text("UPDATE products SET purchase_value = :v WHERE id = :id"),
                         {"v": str(cur - prev), "id": p.id})
            prev = cur
            allocated += 1
    print(f"[d2f7b4a9c1e6] Purchase Value allocated to {allocated} piece(s); "
          f"{unknown} piece(s) on lines with no determinable cost left Not Available.")


def downgrade() -> None:
    with op.batch_alter_table("products", schema=None) as batch_op:
        batch_op.drop_column("sale_wastage_type")
        batch_op.drop_column("sale_wastage")
        batch_op.drop_column("sale_mc_type")
        batch_op.drop_column("sale_price")
        batch_op.drop_column("purchase_value")

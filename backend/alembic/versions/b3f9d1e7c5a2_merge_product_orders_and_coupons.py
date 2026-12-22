"""merge_product_orders_and_coupons: join a8d3f6c1e9b5 and d4b8f1c6a3e9 (2026-12-22)

No schema or data change. Product Orders (a8d3f6c1e9b5) was released while Coupon Code (a7e2c9f4b1d6,
d4b8f1c6a3e9) was developed; both follow f3c6a9d2e7b4. This merge revision joins them into a single
head without changing either one, so a database that already applied one side upgrades cleanly.

Revision ID: b3f9d1e7c5a2
Revises: a8d3f6c1e9b5, d4b8f1c6a3e9
Create Date: 2026-12-22 15:00:00
"""
from typing import Sequence, Union

revision: str = "b3f9d1e7c5a2"
down_revision: Union[str, Sequence[str], None] = ("a8d3f6c1e9b5", "d4b8f1c6a3e9")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass

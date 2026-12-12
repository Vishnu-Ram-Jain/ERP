"""merge_purity_and_inventory_cost: join a4c8e2f6b9d1 and d2f7b4a9c1e6 (integration 2026-12-12)

No schema or data change. The purchase billed-purity migration (a4c8e2f6b9d1, PR #9) and the
inventory Purchase Value / selling-price migration (d2f7b4a9c1e6, PR #10) both follow
c9e5a1f3d7b2. This merge revision joins them into a single head without changing either one,
so a database that already applied one of them still upgrades cleanly.

The two are independent (raw SQL, separate columns), so Alembic may run them in either order.

Revision ID: f1a3c5e7b9d2
Revises: a4c8e2f6b9d1, d2f7b4a9c1e6
Create Date: 2026-12-12 18:00:00
"""
from typing import Sequence, Union

revision: str = "f1a3c5e7b9d2"
down_revision: Union[str, Sequence[str], None] = ("a4c8e2f6b9d1", "d2f7b4a9c1e6")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass

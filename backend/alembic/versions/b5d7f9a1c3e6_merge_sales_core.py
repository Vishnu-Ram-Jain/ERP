"""merge_sales_core: join f1a3c5e7b9d2 and e3b9d5a7c2f4 (integration 2026-12-12)

No schema or data change. The Sales core migration (e3b9d5a7c2f4, PR #11) follows
d2f7b4a9c1e6, which the merge revision f1a3c5e7b9d2 already joined with a4c8e2f6b9d1. This
merge revision joins the two into a single head without changing either one, so a database
that already applied e3b9d5a7c2f4 still upgrades cleanly.

Revision ID: b5d7f9a1c3e6
Revises: f1a3c5e7b9d2, e3b9d5a7c2f4
Create Date: 2026-12-12 19:00:00
"""
from typing import Sequence, Union

revision: str = "b5d7f9a1c3e6"
down_revision: Union[str, Sequence[str], None] = ("f1a3c5e7b9d2", "e3b9d5a7c2f4")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass

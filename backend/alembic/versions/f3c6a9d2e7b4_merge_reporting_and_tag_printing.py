"""merge_reporting_and_tag_printing: join b6d2e8f4a1c7 and c7a4e1d9f3b8 (2026-12-21)

No schema or data change. Expenses, Reporting and dealer bill credit (c4f8a2e6d9b1, b6d2e8f4a1c7)
were developed on the integration branch while Tag Printing went to master (c7a4e1d9f3b8). This
merge revision joins them into a single head without changing either one, so a database that
already applied one side upgrades cleanly.

Revision ID: f3c6a9d2e7b4
Revises: b6d2e8f4a1c7, c7a4e1d9f3b8
Create Date: 2026-12-21 09:00:00
"""
from typing import Sequence, Union

revision: str = "f3c6a9d2e7b4"
down_revision: Union[str, Sequence[str], None] = ("b6d2e8f4a1c7", "c7a4e1d9f3b8")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass

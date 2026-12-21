"""merge_tag_printing: join e7b3d9f1a5c8 and c4f7a2e9d6b1 (2026-12-21)

No schema or data change. Tag Printing (b2df8b917e21 to c4f7a2e9d6b1) and Purchase Return / Old
Silver Process (a9c4e6f8b2d5, e7b3d9f1a5c8) were both developed after d8e2f4a6b1c3. This merge
revision joins them into a single head without changing either one, so a database that already
applied one branch upgrades cleanly.

Revision ID: c7a4e1d9f3b8
Revises: e7b3d9f1a5c8, c4f7a2e9d6b1
Create Date: 2026-12-21 02:00:00
"""
from typing import Sequence, Union

revision: str = "c7a4e1d9f3b8"
down_revision: Union[str, Sequence[str], None] = ("e7b3d9f1a5c8", "c4f7a2e9d6b1")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass

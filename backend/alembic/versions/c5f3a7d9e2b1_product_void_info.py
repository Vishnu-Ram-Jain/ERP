"""voided tags: status 'voided' + voided_at / voided_by / void_reason on products

A voided piece stays soft-deleted (never stock again, Tag Number never reused) but
now keeps its own void record so Find the Asset can show it as VOIDED.

Backfill (only affects rows that were already voided — is_deleted with a real tag):
status -> 'voided', voided_at <- deleted_at, voided_by <- updated_by, and the reason
from that product's 'void' audit-log entry when one exists.

Revision ID: c5f3a7d9e2b1
Revises: b8e2d4f6a1c3
Create Date: 2026-10-04 20:00:00
"""
import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c5f3a7d9e2b1"
down_revision: Union[str, None] = "b8e2d4f6a1c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("products", schema=None) as batch_op:
        batch_op.add_column(sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("voided_by", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("void_reason", sa.Text(), nullable=False, server_default="")
        )

    bind = op.get_bind()
    voided = bind.execute(
        sa.text(
            "SELECT id, deleted_at, updated_by FROM products "
            "WHERE is_deleted = :t AND tag_number NOT LIKE '\\_\\_pending\\_\\_%' ESCAPE '\\'"
        ),
        {"t": True},
    ).all()
    for pid, deleted_at, updated_by in voided:
        row = bind.execute(
            sa.text(
                "SELECT actor_user_id, after FROM audit_logs WHERE entity_type = 'product' "
                "AND entity_id = :pid AND action = 'void' ORDER BY id DESC LIMIT 1"
            ),
            {"pid": pid},
        ).first()
        reason, actor = "", updated_by
        if row is not None:
            actor = row[0] or updated_by
            after = row[1]
            if isinstance(after, str):
                try:
                    after = json.loads(after)
                except ValueError:
                    after = {}
            reason = (after or {}).get("reason", "") if isinstance(after, dict) else ""
        bind.execute(
            sa.text(
                "UPDATE products SET status = 'voided', voided_at = :at, voided_by = :by, "
                "void_reason = :reason WHERE id = :pid"
            ),
            {"at": deleted_at, "by": actor, "reason": reason, "pid": pid},
        )


def downgrade() -> None:
    op.execute("UPDATE products SET status = 'in_stock' WHERE status = 'voided'")
    with op.batch_alter_table("products", schema=None) as batch_op:
        batch_op.drop_column("void_reason")
        batch_op.drop_column("voided_by")
        batch_op.drop_column("voided_at")

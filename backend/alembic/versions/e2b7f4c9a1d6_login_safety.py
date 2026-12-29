"""login safety: who is logged in, the second step, the tries (production readiness, migration 4)

Owner approval 2026-12-28 (database design version 2). Additive:

* ``login_sessions``: one row for each login, so that it can end at once;
* ``user_second_step``: the encrypted secret of a person's phone app and the fingerprints of ten recovery codes;
* ``login_attempts``: right and wrong tries, kept 90 days;
* ``users.must_change_password``: No for everybody present.

No password, user or permission changes. Everybody logs in once again after the upgrade and after a downgrade.

DOWNGRADE IS REFUSED while anybody has a confirmed second step: the version before would let them in with the password alone.

Revision ID: e2b7f4c9a1d6
Revises: a3c9e5d1b7f4
Create Date: 2026-12-28 21:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e2b7f4c9a1d6'
down_revision: Union[str, None] = 'a3c9e5d1b7f4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NEW_TABLES = ("login_sessions", "user_second_step", "login_attempts")


def _all_or_nothing() -> None:
    """SQLite applies each change of a table at once unless a transaction is open; PostgreSQL always has one."""
    bind = op.get_bind()
    if bind.dialect.name == "sqlite" and not bind.connection.driver_connection.in_transaction:
        bind.exec_driver_sql("BEGIN IMMEDIATE")


def upgrade() -> None:
    _all_or_nothing()
    now = sa.text("(CURRENT_TIMESTAMP)")
    op.add_column("users", sa.Column("must_change_password", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.create_table("login_sessions",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("previous_token_hash", sa.String(length=64), nullable=True),
        sa.Column("device_hash", sa.String(length=64), nullable=False),
        sa.Column("device_name", sa.String(length=200), nullable=False),
        sa.Column("ip_address", sa.String(length=45), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_reason", sa.String(length=20), server_default="", nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_login_sessions_user_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_login_sessions")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_login_sessions_token_hash")),
    )
    op.create_index(op.f("ix_login_sessions_user_id"), "login_sessions", ["user_id"])
    op.create_index(op.f("ix_login_sessions_previous_token_hash"), "login_sessions", ["previous_token_hash"])
    op.create_table("user_second_step",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("secret_encrypted", sa.Text(), nullable=False),
        sa.Column("key_version", sa.Integer(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_step", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("recovery_codes", sa.JSON(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_user_second_step_user_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_second_step")),
        sa.UniqueConstraint("user_id", name=op.f("uq_user_second_step_user_id")),
    )
    op.create_table("login_attempts",
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("name_hash", sa.String(length=64), nullable=False),
        sa.Column("ip_address", sa.String(length=45), nullable=False),
        sa.Column("device_hash", sa.String(length=64), nullable=False),
        sa.Column("step", sa.String(length=10), nullable=False),
        sa.Column("result", sa.String(length=10), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.CheckConstraint("step IN ('password', 'code', 'recovery')", name=op.f("ck_login_attempts_step_valid")),
        sa.CheckConstraint("result IN ('ok', 'wrong', 'waiting', 'cleared')", name=op.f("ck_login_attempts_result_valid")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_login_attempts_user_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_login_attempts")),
    )
    for name, column in (("name", "name_hash"), ("address", "ip_address"), ("device", "device_hash")):
        op.create_index(f"ix_login_attempts_{name}_time", "login_attempts", [column, "created_at"])


def downgrade() -> None:
    _all_or_nothing()
    n = op.get_bind().execute(sa.text("SELECT count(*) FROM user_second_step WHERE confirmed_at IS NOT NULL")).scalar_one()
    if n:
        raise RuntimeError(f"Downgrade refused, nothing was changed. {n} person(s) have a second step at login. The version before "
                           "does not ask for it and would let them in with the password alone. Turn it off for them first, or correct "
                           "the problem with a newer version.")
    for table in reversed(NEW_TABLES):
        op.drop_table(table)
    op.drop_column("users", "must_change_password")

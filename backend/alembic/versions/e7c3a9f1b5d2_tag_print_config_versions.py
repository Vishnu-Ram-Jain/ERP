"""tag_print_config_versions: immutable saved versions of the Tag Print Configuration (Tag Printing P3)

Design v5 (owner approvals 2026-12-16). Additive:

* table ``tag_print_config_versions``: one row per successful Save Settings, holding the complete
  configuration snapshot (``config``: template + shop + physical), its SHA-256, the configuration
  schema, the version it was edited from and who saved it when. Checks: ``version >= 1``,
  ``base_version = version - 1``, ``config_schema >= 1``; ``version`` is unique.
* append-only triggers: SQLite aborts any UPDATE or DELETE; PostgreSQL aborts any UPDATE, DELETE or
  TRUNCATE (function ``tag_print_config_versions_append_only``).

No existing table or row is changed. The Bill Print Configuration (``print_settings``) is not
touched. No row is inserted: an empty table means version 0, the approved defaults.

DOWNGRADE IS REFUSED once a version has been saved: dropping the table would destroy the saved
configuration history. Otherwise it drops the table, its triggers and (PostgreSQL) the function.

Revision ID: e7c3a9f1b5d2
Revises: b2df8b917e21
Create Date: 2026-12-16 18:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e7c3a9f1b5d2"
down_revision: Union[str, None] = "b2df8b917e21"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "tag_print_config_versions"
MESSAGE = "tag_print_config_versions is append-only: saved versions cannot be changed or deleted"

SQLITE_TRIGGERS = (
    f"CREATE TRIGGER {TABLE}_no_update BEFORE UPDATE ON {TABLE} "
    f"BEGIN SELECT RAISE(ABORT, '{MESSAGE}'); END",
    f"CREATE TRIGGER {TABLE}_no_delete BEFORE DELETE ON {TABLE} "
    f"BEGIN SELECT RAISE(ABORT, '{MESSAGE}'); END",
)
POSTGRESQL_TRIGGERS = (
    f"CREATE OR REPLACE FUNCTION {TABLE}_append_only() RETURNS trigger LANGUAGE plpgsql AS $$ "
    f"BEGIN RAISE EXCEPTION '{MESSAGE}' USING ERRCODE = 'integrity_constraint_violation'; END $$",
    f"CREATE TRIGGER {TABLE}_no_change BEFORE UPDATE OR DELETE ON {TABLE} "
    f"FOR EACH ROW EXECUTE FUNCTION {TABLE}_append_only()",
    f"CREATE TRIGGER {TABLE}_no_truncate BEFORE TRUNCATE ON {TABLE} "
    f"FOR EACH STATEMENT EXECUTE FUNCTION {TABLE}_append_only()",
)


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("base_version", sa.Integer(), nullable=False),
        sa.Column("config_schema", sa.Integer(), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("config_sha256", sa.String(length=64), nullable=False),
        sa.Column("saved_by_user_id", sa.Integer(), nullable=False),
        sa.Column("saved_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"),
                  nullable=False),
        sa.CheckConstraint("version >= 1", name=op.f("ck_tag_print_config_versions_version_positive")),
        sa.CheckConstraint("base_version = version - 1", name=op.f("ck_tag_print_config_versions_base_is_previous")),
        sa.CheckConstraint("config_schema >= 1", name=op.f("ck_tag_print_config_versions_config_schema_positive")),
        sa.ForeignKeyConstraint(["saved_by_user_id"], ["users.id"],
                                name=op.f("fk_tag_print_config_versions_saved_by_user_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tag_print_config_versions")),
        sa.UniqueConstraint("version", name=op.f("uq_tag_print_config_versions_version")),
    )
    dialect = op.get_bind().dialect.name
    for stmt in SQLITE_TRIGGERS if dialect == "sqlite" else POSTGRESQL_TRIGGERS if dialect == "postgresql" else ():
        op.execute(stmt)


def downgrade() -> None:
    saved = op.get_bind().execute(sa.text(f"SELECT count(*) FROM {TABLE}")).scalar()
    if saved:
        raise RuntimeError(
            "Downgrade refused: the Tag Print Configuration has saved versions. Dropping "
            f"{TABLE} would destroy the saved configuration history. Restore a backup taken before "
            "revision e7c3a9f1b5d2 instead.")
    op.drop_table(TABLE)          # its triggers go with it
    if op.get_bind().dialect.name == "postgresql":
        op.execute(f"DROP FUNCTION IF EXISTS {TABLE}_append_only()")

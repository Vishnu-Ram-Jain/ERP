"""tag_print_requests and tag_print_log: the append-only print audit trail (Tag Printing P4)

Design v5 sections 5.2-5.3 and the owner's P4 decisions (2026-12-17). Additive:

* ``tag_print_requests``: one row per accepted print, reprint or test-label request: its
  ``Idempotency-Key`` (unique), request fingerprint, user, server time, the saved configuration
  version used (FK to ``tag_print_config_versions.version``) and the complete response, replayed
  verbatim on a retry. Checks: ``kind`` in (labels, test); 1-200 labels, exactly 1 for a test.
* ``tag_print_log``: one row per inventory label of a request: Tag Number and exact label data at
  request time, and the server's ``print`` / ``reprint`` classification. Unique (request, position)
  and (request, item); partial unique index ``uq_tag_print_log_first_print``: at most one ``print``
  row per inventory item. Test labels have no row here.
* append-only triggers on both tables: SQLite aborts any UPDATE or DELETE; PostgreSQL aborts any
  UPDATE, DELETE or TRUNCATE (functions ``tag_print_requests_append_only``,
  ``tag_print_log_append_only``).

Foreign keys have no ON DELETE action, so nothing cascades into the history; items, users and
configuration versions are never hard-deleted by the application. No existing table or row is
changed, and no row is inserted.

DOWNGRADE IS REFUSED once a request has been recorded: dropping the tables would destroy the print
history. Otherwise it drops both tables, their triggers and (PostgreSQL) the two functions.

Revision ID: a4d8c2e6f9b3
Revises: e7c3a9f1b5d2
Create Date: 2026-12-17 10:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a4d8c2e6f9b3"
down_revision: Union[str, None] = "e7c3a9f1b5d2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

REQUESTS = "tag_print_requests"
LOG = "tag_print_log"
REQUESTS_MESSAGE = "tag_print_requests is append-only: print requests cannot be changed or deleted"
LOG_MESSAGE = "tag_print_log is append-only: print history cannot be changed or deleted"


def _triggers(table: str, message: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    sqlite = (
        f"CREATE TRIGGER {table}_no_update BEFORE UPDATE ON {table} "
        f"BEGIN SELECT RAISE(ABORT, '{message}'); END",
        f"CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table} "
        f"BEGIN SELECT RAISE(ABORT, '{message}'); END",
    )
    postgresql = (
        f"CREATE OR REPLACE FUNCTION {table}_append_only() RETURNS trigger LANGUAGE plpgsql AS $$ "
        f"BEGIN RAISE EXCEPTION '{message}' USING ERRCODE = 'integrity_constraint_violation'; END $$",
        f"CREATE TRIGGER {table}_no_change BEFORE UPDATE OR DELETE ON {table} "
        f"FOR EACH ROW EXECUTE FUNCTION {table}_append_only()",
        f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} "
        f"FOR EACH STATEMENT EXECUTE FUNCTION {table}_append_only()",
    )
    return sqlite, postgresql


REQUESTS_SQLITE_TRIGGERS, REQUESTS_POSTGRESQL_TRIGGERS = _triggers(REQUESTS, REQUESTS_MESSAGE)
LOG_SQLITE_TRIGGERS, LOG_POSTGRESQL_TRIGGERS = _triggers(LOG, LOG_MESSAGE)
FIRST_PRINT_WHERE = "action = 'print'"


def upgrade() -> None:
    op.create_table(
        REQUESTS,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("request_key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("config_version", sa.Integer(), nullable=False),
        sa.Column("config_sha256", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"),
                  nullable=False),
        sa.Column("reason", sa.String(length=200), nullable=True),
        sa.Column("label_count", sa.Integer(), nullable=False),
        sa.Column("response", sa.JSON(), nullable=False),
        sa.CheckConstraint("kind IN ('labels', 'test')", name=op.f("ck_tag_print_requests_kind_valid")),
        sa.CheckConstraint("(kind = 'labels' AND label_count BETWEEN 1 AND 200) OR (kind = 'test' AND label_count = 1)",
                           name=op.f("ck_tag_print_requests_label_count_valid")),
        sa.ForeignKeyConstraint(["config_version"], ["tag_print_config_versions.version"],
                                name=op.f("fk_tag_print_requests_config_version_tag_print_config_versions")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_tag_print_requests_user_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tag_print_requests")),
        sa.UniqueConstraint("request_key", name=op.f("uq_tag_print_requests_request_key")),
    )
    op.create_index(op.f("ix_tag_print_requests_requested_at"), REQUESTS, ["requested_at"], unique=False)
    op.create_index(op.f("ix_tag_print_requests_user_id"), REQUESTS, ["user_id"], unique=False)

    op.create_table(
        LOG,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("tag_number", sa.String(length=60), nullable=False),
        sa.Column("action", sa.String(length=10), nullable=False),
        sa.Column("printed_values", sa.JSON(), nullable=False),
        sa.CheckConstraint("action IN ('print', 'reprint')", name=op.f("ck_tag_print_log_action_valid")),
        sa.CheckConstraint("position >= 1", name=op.f("ck_tag_print_log_position_positive")),
        sa.ForeignKeyConstraint(["request_id"], ["tag_print_requests.id"],
                                name=op.f("fk_tag_print_log_request_id_tag_print_requests")),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], name=op.f("fk_tag_print_log_product_id_products")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tag_print_log")),
        sa.UniqueConstraint("request_id", "position", name="uq_tag_print_log_request_position"),
        sa.UniqueConstraint("request_id", "product_id", name="uq_tag_print_log_request_product"),
    )
    op.create_index(op.f("ix_tag_print_log_product_id"), LOG, ["product_id"], unique=False)
    op.create_index(op.f("ix_tag_print_log_request_id"), LOG, ["request_id"], unique=False)
    op.create_index(op.f("ix_tag_print_log_tag_number"), LOG, ["tag_number"], unique=False)
    op.create_index("uq_tag_print_log_first_print", LOG, ["product_id"], unique=True,
                    sqlite_where=sa.text(FIRST_PRINT_WHERE), postgresql_where=sa.text(FIRST_PRINT_WHERE))

    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        statements = REQUESTS_SQLITE_TRIGGERS + LOG_SQLITE_TRIGGERS
    elif dialect == "postgresql":
        statements = REQUESTS_POSTGRESQL_TRIGGERS + LOG_POSTGRESQL_TRIGGERS
    else:
        statements = ()
    for stmt in statements:
        op.execute(stmt)


def downgrade() -> None:
    bind = op.get_bind()
    recorded = bind.execute(sa.text(f"SELECT count(*) FROM {REQUESTS}")).scalar()
    recorded += bind.execute(sa.text(f"SELECT count(*) FROM {LOG}")).scalar()
    if recorded:
        raise RuntimeError(
            "Downgrade refused: tag print requests have been recorded. Dropping "
            f"{REQUESTS} and {LOG} would destroy the print history. Restore a backup taken before "
            "revision a4d8c2e6f9b3 instead.")
    op.drop_table(LOG)            # its indexes and triggers go with it
    op.drop_table(REQUESTS)
    if bind.dialect.name == "postgresql":
        op.execute(f"DROP FUNCTION IF EXISTS {LOG}_append_only()")
        op.execute(f"DROP FUNCTION IF EXISTS {REQUESTS}_append_only()")

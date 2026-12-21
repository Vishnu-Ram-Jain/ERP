"""Tag Print Configuration storage (Design v5, Tag Printing P3).

One active configuration, kept as an append-only list of immutable versions: every successful
Save Settings inserts a new row holding the COMPLETE configuration (template + shop + physical),
its SHA-256 and the version it was edited from. The current configuration is the row with the
highest ``version``; no rows = version 0 = the approved defaults, never saved.

Integrity rules, enforced by the database:

* ``version`` is unique and at least 1, and ``base_version`` must be ``version - 1``: two saves
  from the same base cannot both succeed (the second gets a unique violation), and every version
  names its predecessor.
* Rows can never be changed or deleted: triggers abort any UPDATE or DELETE (SQLite) and any
  UPDATE, DELETE or TRUNCATE (PostgreSQL). The same triggers are created by migration
  e7c3a9f1b5d2 and, for schemas built from the models (the tests), by the DDL listeners below.
  They protect against the application and ordinary SQL, not against a database owner who
  deliberately disables triggers or drops the table. PostgreSQL: verified statically (rendered
  SQL); not yet run against a live PostgreSQL server.

Tag Printing P4 adds the print audit trail, append-only in the same way (migration a4d8c2e6f9b3):

* ``tag_print_requests``: one row per accepted print, reprint or test-label request, with its
  ``Idempotency-Key`` (unique), the request fingerprint, the requesting user, the server time,
  the saved configuration version used and the complete response, replayed verbatim on a retry.
* ``tag_print_log``: one row per inventory label of a request, with the Tag Number and the exact
  label data at request time and the server's classification (``print`` / ``reprint``). A partial
  unique index allows at most one ``print`` row per inventory item. Test labels have no log row.

Both record print REQUESTS: nothing here claims that a label was physically printed.

Independent of the Bill Print Configuration (``print_settings``), which is not touched.
"""
import datetime as dt

from sqlalchemy import DDL, CheckConstraint, ForeignKey, Index, Integer, String, UniqueConstraint, event, func, text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from app.common.models import PKMixin
from app.common.types import UTCDateTime
from app.core.database import Base

TABLE = "tag_print_config_versions"
APPEND_ONLY_MESSAGE = "tag_print_config_versions is append-only: saved versions cannot be changed or deleted"


class TagPrintConfigVersion(PKMixin, Base):
    __tablename__ = TABLE
    __table_args__ = (
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("base_version = version - 1", name="base_is_previous"),
        CheckConstraint("config_schema >= 1", name="config_schema_positive"),
    )

    version: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)
    base_version: Mapped[int] = mapped_column(Integer, nullable=False)
    config_schema: Mapped[int] = mapped_column(Integer, nullable=False)
    config: Mapped[dict] = mapped_column(JSON, nullable=False)
    config_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    saved_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    saved_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)


def append_only_triggers(table: str, message: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(SQLite, PostgreSQL) statements that make ``table`` append-only."""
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


def _attach(table, sqlite: tuple[str, ...], postgresql: tuple[str, ...]) -> None:
    for stmt in sqlite:
        event.listen(table, "after_create", DDL(stmt).execute_if(dialect="sqlite"))
    for stmt in postgresql:
        event.listen(table, "after_create", DDL(stmt).execute_if(dialect="postgresql"))


SQLITE_TRIGGERS, POSTGRESQL_TRIGGERS = append_only_triggers(TABLE, APPEND_ONLY_MESSAGE)
_attach(TagPrintConfigVersion.__table__, SQLITE_TRIGGERS, POSTGRESQL_TRIGGERS)


# ---------------------------------------------------------------------------------------------
# P4: print requests and per-label print history
# ---------------------------------------------------------------------------------------------
REQUESTS_TABLE = "tag_print_requests"
LOG_TABLE = "tag_print_log"
REQUESTS_MESSAGE = "tag_print_requests is append-only: print requests cannot be changed or deleted"
LOG_MESSAGE = "tag_print_log is append-only: print history cannot be changed or deleted"

KIND_LABELS = "labels"           # inventory labels (print and/or reprint)
KIND_TEST = "test"               # one TEST ONLY label, no inventory item
ACTION_PRINT = "print"           # the first accepted request for the item
ACTION_REPRINT = "reprint"       # any later request for the item
MAX_LABELS = 200


class TagPrintRequest(PKMixin, Base):
    """One accepted print/reprint/test request. ``id`` is allocated by the service before the
    insert, so ``response`` (written once, never updated) can hold the request id itself."""

    __tablename__ = REQUESTS_TABLE
    __table_args__ = (
        CheckConstraint(f"kind IN ('{KIND_LABELS}', '{KIND_TEST}')", name="kind_valid"),
        CheckConstraint(f"(kind = '{KIND_LABELS}' AND label_count BETWEEN 1 AND {MAX_LABELS}) "
                        f"OR (kind = '{KIND_TEST}' AND label_count = 1)", name="label_count_valid"),
    )

    request_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    config_version: Mapped[int] = mapped_column(ForeignKey("tag_print_config_versions.version"), nullable=False)
    config_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    requested_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False,
                                                      index=True)
    reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    label_count: Mapped[int] = mapped_column(Integer, nullable=False)
    response: Mapped[dict] = mapped_column(JSON, nullable=False)


class TagPrintLog(PKMixin, Base):
    """One inventory label of an accepted request (never a test label)."""

    __tablename__ = LOG_TABLE
    __table_args__ = (
        CheckConstraint(f"action IN ('{ACTION_PRINT}', '{ACTION_REPRINT}')", name="action_valid"),
        CheckConstraint("position >= 1", name="position_positive"),
        UniqueConstraint("request_id", "position", name="uq_tag_print_log_request_position"),
        UniqueConstraint("request_id", "product_id", name="uq_tag_print_log_request_product"),
        # At most one first print per inventory item, whatever the concurrency (owner decision Q4).
        Index("uq_tag_print_log_first_print", "product_id", unique=True,
              sqlite_where=text(f"action = '{ACTION_PRINT}'"), postgresql_where=text(f"action = '{ACTION_PRINT}'")),
    )

    request_id: Mapped[int] = mapped_column(ForeignKey("tag_print_requests.id"), nullable=False, index=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), nullable=False, index=True)
    tag_number: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(10), nullable=False)
    printed_values: Mapped[dict] = mapped_column(JSON, nullable=False)


REQUESTS_SQLITE_TRIGGERS, REQUESTS_POSTGRESQL_TRIGGERS = append_only_triggers(REQUESTS_TABLE, REQUESTS_MESSAGE)
LOG_SQLITE_TRIGGERS, LOG_POSTGRESQL_TRIGGERS = append_only_triggers(LOG_TABLE, LOG_MESSAGE)
_attach(TagPrintRequest.__table__, REQUESTS_SQLITE_TRIGGERS, REQUESTS_POSTGRESQL_TRIGGERS)
_attach(TagPrintLog.__table__, LOG_SQLITE_TRIGGERS, LOG_POSTGRESQL_TRIGGERS)

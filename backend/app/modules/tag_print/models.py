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

Independent of the Bill Print Configuration (``print_settings``), which is not touched.
"""
import datetime as dt

from sqlalchemy import DDL, CheckConstraint, ForeignKey, Integer, String, event, func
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


SQLITE_TRIGGERS = (
    f"CREATE TRIGGER {TABLE}_no_update BEFORE UPDATE ON {TABLE} "
    f"BEGIN SELECT RAISE(ABORT, '{APPEND_ONLY_MESSAGE}'); END",
    f"CREATE TRIGGER {TABLE}_no_delete BEFORE DELETE ON {TABLE} "
    f"BEGIN SELECT RAISE(ABORT, '{APPEND_ONLY_MESSAGE}'); END",
)
POSTGRESQL_TRIGGERS = (
    f"CREATE OR REPLACE FUNCTION {TABLE}_append_only() RETURNS trigger LANGUAGE plpgsql AS $$ "
    f"BEGIN RAISE EXCEPTION '{APPEND_ONLY_MESSAGE}' USING ERRCODE = 'integrity_constraint_violation'; END $$",
    f"CREATE TRIGGER {TABLE}_no_change BEFORE UPDATE OR DELETE ON {TABLE} "
    f"FOR EACH ROW EXECUTE FUNCTION {TABLE}_append_only()",
    f"CREATE TRIGGER {TABLE}_no_truncate BEFORE TRUNCATE ON {TABLE} "
    f"FOR EACH STATEMENT EXECUTE FUNCTION {TABLE}_append_only()",
)

for _stmt in SQLITE_TRIGGERS:
    event.listen(TagPrintConfigVersion.__table__, "after_create", DDL(_stmt).execute_if(dialect="sqlite"))
for _stmt in POSTGRESQL_TRIGGERS:
    event.listen(TagPrintConfigVersion.__table__, "after_create", DDL(_stmt).execute_if(dialect="postgresql"))

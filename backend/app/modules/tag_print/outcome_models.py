"""What became of an accepted print request (owner request 2026-12-20, migration ``c4f7a2e9d6b1``).

* ``tag_print_handovers``: the moment a request's labels were handed to the browser's print dialog, recorded
  BEFORE the dialog opens. One row per request, ever: a request opens the dialog at most once.
* ``tag_print_outcomes``: what a person then saw at the printer, label by label. One row per request, ever.

The server cannot see the printer, so between the two the outcome is unknown, and no other request may print
those items. Both tables are append-only.

The migration adds two rules to tables that already exist, so that the database itself, not only the program,
keeps the pilot's limits (section 20.5.1): at most 20 real labels per limited acceptance until its inspection
has passed, and one acceptance per test run.
"""
import datetime as dt

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Integer, String, event
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from app.common.types import UTCDateTime
from app.core.database import Base
from app.modules.tag_print.models import KIND_LABELS, REQUESTS_TABLE, append_only_triggers
from app.modules.tag_print.physical_models import (
    ACCEPTANCES, LINKS, REVOCATIONS, VERIFICATIONS, _pg_backstop, _sqlite_backstop,
)

HANDOVERS = "tag_print_handovers"
OUTCOMES = "tag_print_outcomes"
TABLES = (HANDOVERS, OUTCOMES)
PILOT_LABELS = 20                          # frozen here as in the migration; a test compares it with p6_rules

PRINTED, NOT_PRINTED, UNKNOWN = "printed", "not_printed", "unknown"
RESULTS = (PRINTED, NOT_PRINTED, UNKNOWN)


class TagPrintHandover(Base):
    __tablename__ = HANDOVERS
    request_id: Mapped[int] = mapped_column(ForeignKey(f"{REQUESTS_TABLE}.id"), primary_key=True, autoincrement=False)
    # Made by the page for this one dialog and kept in its memory only: the same page may repeat a handover whose
    # answer was lost, another page never can.
    page_token: Mapped[str] = mapped_column(String(64), nullable=False)
    handed_over_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    handed_over_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)


class TagPrintOutcome(Base):
    __tablename__ = OUTCOMES
    __table_args__ = (
        CheckConstraint("printed_count >= 0 AND not_printed_count >= 0 AND unknown_count >= 0", name="counts_valid"),
        CheckConstraint("not_printed_count + unknown_count = 0 OR reason IS NOT NULL", name="reason_given"),
    )
    request_id: Mapped[int] = mapped_column(ForeignKey(f"{REQUESTS_TABLE}.id"), primary_key=True, autoincrement=False)
    dialog_opened: Mapped[bool] = mapped_column(Boolean(create_constraint=False), nullable=False)
    results: Mapped[list] = mapped_column(JSON, nullable=False)
    printed_count: Mapped[int] = mapped_column(Integer, nullable=False)
    not_printed_count: Mapped[int] = mapped_column(Integer, nullable=False)
    unknown_count: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    ended_acceptance_id: Mapped[int | None] = mapped_column(ForeignKey(f"{ACCEPTANCES}.id"), nullable=True)
    reported_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    reporter_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    reported_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)


# ---------------------------------------------------------------------------------------------
# Triggers (the migration uses exactly these statements)
# ---------------------------------------------------------------------------------------------
M_CLOSED = "tag_print_handovers: the outcome of this request is already recorded"
M_ENDED = "tag_print_handovers: the acceptance this request relied on is revoked"
M_COUNTS = "tag_print_outcomes: every label of the request needs exactly one result"
M_UNOPENED = "tag_print_outcomes: a request that never opened the print dialog cannot have printed anything"
M_PILOT = "tag_print_request_physical: the pilot of a limited acceptance is at most 20 real labels"
M_RUN_USED = "tag_print_physical_acceptances: a test run supports one acceptance only"

_HANDOVER_COND = (
    (M_CLOSED, f"EXISTS (SELECT 1 FROM {OUTCOMES} o WHERE o.request_id = NEW.request_id)"),
    (M_ENDED, f"EXISTS (SELECT 1 FROM {LINKS} l JOIN {REVOCATIONS} rv ON rv.acceptance_id = l.acceptance_id "
              f"JOIN {REQUESTS_TABLE} r ON r.id = l.request_id "
              f"WHERE l.request_id = NEW.request_id AND r.kind = '{KIND_LABELS}')"),
)
_OUTCOME_COND = (
    (M_COUNTS, f"NEW.printed_count + NEW.not_printed_count + NEW.unknown_count <> "
               f"(SELECT label_count FROM {REQUESTS_TABLE} WHERE id = NEW.request_id)"),
    (M_UNOPENED, f"(NEW.dialog_opened AND NOT EXISTS (SELECT 1 FROM {HANDOVERS} h WHERE h.request_id = NEW.request_id)) "
                 f"OR (NOT NEW.dialog_opened AND (NEW.printed_count + NEW.unknown_count > 0 OR "
                 f"EXISTS (SELECT 1 FROM {HANDOVERS} h WHERE h.request_id = NEW.request_id)))"),
)
_REAL = (f"SELECT COALESCE(SUM(r.label_count), 0) FROM {REQUESTS_TABLE} r WHERE r.kind = '{KIND_LABELS}' AND ")
_PILOT_COND = ((M_PILOT, (
    f"EXISTS (SELECT 1 FROM {ACCEPTANCES} a WHERE a.id = NEW.acceptance_id AND a.scope = 'limited') "
    f"AND NOT EXISTS (SELECT 1 FROM {VERIFICATIONS} v WHERE v.acceptance_id = NEW.acceptance_id AND v.outcome = 'passed') "
    f"AND EXISTS (SELECT 1 FROM {REQUESTS_TABLE} r WHERE r.id = NEW.request_id AND r.kind = '{KIND_LABELS}') "
    f"AND ({_REAL}r.id IN (SELECT l.request_id FROM {LINKS} l WHERE l.acceptance_id = NEW.acceptance_id)) "
    f"+ ({_REAL}r.id = NEW.request_id) > {PILOT_LABELS}")),)
_RUN_COND = ((M_RUN_USED, f"EXISTS (SELECT 1 FROM {ACCEPTANCES} a WHERE a.test_run_id = NEW.test_run_id)"),)

# name -> (table, conditions). The last two are on tables created by migration b8e3d1f5a2c7.
BACKSTOPS = {
    f"{HANDOVERS}_backstop": (HANDOVERS, _HANDOVER_COND),
    f"{OUTCOMES}_backstop": (OUTCOMES, _OUTCOME_COND),
    f"{LINKS}_pilot_limit": (LINKS, _PILOT_COND),
    f"{ACCEPTANCES}_run_once": (ACCEPTANCES, _RUN_COND),
}
ADDED_TO_EXISTING = {f"{LINKS}_pilot_limit": LINKS, f"{ACCEPTANCES}_run_once": ACCEPTANCES}


def _message(table: str) -> str:
    return f"{table} is append-only: print outcomes cannot be changed or deleted"


def sqlite_statements() -> tuple[str, ...]:
    out = tuple(s for t in TABLES for s in append_only_triggers(t, _message(t))[0])
    return out + tuple(_sqlite_backstop(name, table, conds) for name, (table, conds) in BACKSTOPS.items())


def postgresql_statements() -> tuple[str, ...]:
    out = tuple(s for t in TABLES for s in append_only_triggers(t, _message(t))[1])
    return out + tuple(s for name, (table, conds) in BACKSTOPS.items() for s in _pg_backstop(name, table, conds))


@event.listens_for(Base.metadata, "after_create")
def _after_create(target, connection, **kw):
    """Schemas built from the models (tests, fresh installs via create_all). Registered after the physical
    tables' listener, so every table a condition reads exists."""
    tables = kw.get("tables")
    if tables is not None and HANDOVERS not in {t.name for t in tables}:
        return
    statements = {"sqlite": sqlite_statements, "postgresql": postgresql_statements}.get(connection.dialect.name)
    for stmt in (statements() if statements else ()):
        connection.exec_driver_sql(stmt)

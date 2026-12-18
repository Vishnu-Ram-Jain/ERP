"""Physical readiness records: the P0 / P6 gate's storage (P0 V2 design sections 14.2 and 15.3).

Migration ``b8e3d1f5a2c7`` creates the same tables and triggers; for schemas built from the models
(the tests) the DDL listeners below create them.

* ``tag_print_physical_guard`` - ONE row (id 1). Every operation that can change a print-gate
  decision, and every print request, takes it as the FIRST statement of its transaction, so they
  are serialised (PostgreSQL row lock; SQLite database write lock).

  Locking and invalidation are separate (owner clarification 2026-12-17): taking the lock is a
  no-op UPDATE that changes nothing; ``state_generation`` is bumped only by a committed write
  that can change physical readiness (configuration saves, P0 / P6 records and revocations, risk
  records, limit resolutions). Print requests and replays never bump it, so one request can never
  invalidate another request, a replay or an acceptance. Validity itself is decided only by
  fingerprints, lineages and revocations, never by the generation; the generation is an ordering
  witness and the backstop below.
* ``tag_print_physical_confirmations`` (P0), ``..._test_runs``, ``..._acceptances`` (P6),
  ``tag_print_hardware_limit_resolutions``, ``tag_print_owner_risk_acceptances`` (O-8 / O-9),
  ``tag_print_post_acceptance_verifications``, ``tag_print_physical_revocations`` and
  ``tag_print_request_physical`` (what each print request relied on).

All but the guard are append-only (UPDATE / DELETE, and TRUNCATE on PostgreSQL, abort). Backstop
triggers refuse, for a future code path that forgets the guard: a request link whose generation
is stale or that relies on a revoked acceptance or lineage; an acceptance on a revoked lineage, a
non-qualifying run or a revoked risk record; a replacement of a revoked or superseded
confirmation; a second unrevoked lineage for the same F1v. Revocations are rows here: nothing is
ever updated.
"""
import datetime as dt

from sqlalchemy import (
    BigInteger, CheckConstraint, Date, ForeignKey, Integer, Numeric, String, Text, event,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from app.common.models import PKMixin
from app.common.types import UTCDateTime
from app.core.database import Base
from app.modules.tag_print.models import append_only_triggers

GUARD = "tag_print_physical_guard"
CONFIRMATIONS = "tag_print_physical_confirmations"
TEST_RUNS = "tag_print_physical_test_runs"
ACCEPTANCES = "tag_print_physical_acceptances"
RESOLUTIONS = "tag_print_hardware_limit_resolutions"
RISKS = "tag_print_owner_risk_acceptances"
VERIFICATIONS = "tag_print_post_acceptance_verifications"
REVOCATIONS = "tag_print_physical_revocations"
LINKS = "tag_print_request_physical"
APPEND_ONLY_TABLES = (CONFIRMATIONS, TEST_RUNS, ACCEPTANCES, RESOLUTIONS, RISKS, VERIFICATIONS, REVOCATIONS, LINKS)

KIND_INITIAL, KIND_REPLACEMENT = "initial", "evidence_replacement"
BASIS_MEASURED, BASIS_OWNER = "measured", "owner_baseline"
RUN_FULL, RUN_SPOT = "full", "spot_check"
OUTCOMES = ("passed_full", "passed_limited", "incomplete", "failed")


def _users(nullable: bool = False):
    return mapped_column(ForeignKey("users.id"), nullable=nullable)


def _f(**kw):
    return mapped_column(String(64), nullable=False, **kw)


class TagPrintPhysicalGuard(Base):
    __tablename__ = GUARD
    __table_args__ = (CheckConstraint("id = 1", name="single_row"),
                      CheckConstraint("state_generation >= 0", name="generation_non_negative"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    state_generation: Mapped[int] = mapped_column(BigInteger, nullable=False)


class TagPrintPhysicalConfirmation(Base):
    __tablename__ = CONFIRMATIONS
    __table_args__ = (
        CheckConstraint(f"(kind = '{KIND_INITIAL}' AND replaces_confirmation_id IS NULL AND lineage_id = id) OR "
                        f"(kind = '{KIND_REPLACEMENT}' AND replaces_confirmation_id IS NOT NULL)", name="kind_lineage"),
        CheckConstraint("config_schema = 2", name="schema_2"),
        CheckConstraint(f"(basis = '{BASIS_MEASURED}' AND decision_ref IS NULL) OR "
                        f"(basis = '{BASIS_OWNER}' AND decision_ref = 'D8')", name="basis_decision"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)   # allocated: lineage_id = id
    lineage_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    replaces_confirmation_id: Mapped[int | None] = mapped_column(
        ForeignKey(f"{CONFIRMATIONS}.id"), nullable=True, unique=True)
    config_version: Mapped[int] = mapped_column(ForeignKey("tag_print_config_versions.version"), nullable=False)
    config_schema: Mapped[int] = mapped_column(Integer, nullable=False)
    f1v: Mapped[str] = _f(index=True)
    f1e: Mapped[str] = _f(index=True)
    confirmed_values: Mapped[dict] = mapped_column(JSON, nullable=False)
    limit_basis: Mapped[dict] = mapped_column(JSON, nullable=False)
    basis: Mapped[str] = mapped_column(String(16), nullable=False)
    decision_ref: Mapped[str | None] = mapped_column(String(8), nullable=True)
    estimated_keys: Mapped[list] = mapped_column(JSON, nullable=False)
    acknowledgement: Mapped[str] = mapped_column(Text, nullable=False)
    entered_by_user_id: Mapped[int] = _users()
    entered_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    confirmed_by_user_id: Mapped[int] = _users()
    confirmed_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    guard_generation: Mapped[int] = mapped_column(BigInteger, nullable=False)


class TagPrintPhysicalTestRun(PKMixin, Base):
    __tablename__ = TEST_RUNS
    __table_args__ = (
        CheckConstraint(f"kind IN ('{RUN_FULL}', '{RUN_SPOT}')", name="kind_valid"),
        CheckConstraint("outcome IN (" + ", ".join(f"'{o}'" for o in OUTCOMES) + ")", name="outcome_valid"),
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    config_version: Mapped[int] = mapped_column(ForeignKey("tag_print_config_versions.version"), nullable=False)
    f1v: Mapped[str] = _f()
    f2: Mapped[str] = _f(index=True)
    layout_sha256: Mapped[str] = _f()
    layout_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    renderer_version: Mapped[int] = mapped_column(Integer, nullable=False)
    lineage_id: Mapped[int] = mapped_column(Integer, nullable=False)
    printer_serial: Mapped[str | None] = mapped_column(String(64), nullable=True)
    scanner_serial: Mapped[str | None] = mapped_column(String(64), nullable=True)
    environment: Mapped[dict] = mapped_column(JSON, nullable=False)
    checklist: Mapped[list] = mapped_column(JSON, nullable=False)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    test_request_ids: Mapped[list] = mapped_column(JSON, nullable=False)
    recorded_by_user_id: Mapped[int] = _users()
    recorded_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    guard_generation: Mapped[int] = mapped_column(BigInteger, nullable=False)


class TagPrintPhysicalAcceptance(PKMixin, Base):
    __tablename__ = ACCEPTANCES
    __table_args__ = (CheckConstraint("scope IN ('full', 'limited')", name="scope_valid"),)
    confirmation_id: Mapped[int] = mapped_column(ForeignKey(f"{CONFIRMATIONS}.id"), nullable=False)
    lineage_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    test_run_id: Mapped[int] = mapped_column(ForeignKey(f"{TEST_RUNS}.id"), nullable=False)
    config_version: Mapped[int] = mapped_column(ForeignKey("tag_print_config_versions.version"), nullable=False)
    f1v: Mapped[str] = _f()
    f2: Mapped[str] = _f(index=True)
    renderer_version: Mapped[int] = mapped_column(Integer, nullable=False)
    environment: Mapped[dict] = mapped_column(JSON, nullable=False)
    accepted_printer_settings: Mapped[dict] = mapped_column(JSON, nullable=False)
    accepted_placement: Mapped[dict] = mapped_column(JSON, nullable=False)
    accepted_layout: Mapped[dict] = mapped_column(JSON, nullable=False)
    accepted_config_version: Mapped[int] = mapped_column(Integer, nullable=False)
    accepted_rationale: Mapped[dict] = mapped_column(JSON, nullable=False)
    tested_rationale: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    scope: Mapped[str] = mapped_column(String(8), nullable=False)
    limitation: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    risk_acceptance_ids: Mapped[list] = mapped_column(JSON, nullable=False)
    spec_discrepancies: Mapped[list] = mapped_column(JSON, nullable=False)
    evidence: Mapped[dict] = mapped_column(JSON, nullable=False)
    acknowledgement: Mapped[str] = mapped_column(Text, nullable=False)
    layout_acknowledgement: Mapped[str] = mapped_column(Text, nullable=False)
    accepted_by_user_id: Mapped[int] = _users()
    accepted_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    guard_generation: Mapped[int] = mapped_column(BigInteger, nullable=False)


class TagPrintHardwareLimitResolution(PKMixin, Base):
    __tablename__ = RESOLUTIONS
    __table_args__ = (
        CheckConstraint("limit_key IN ('roll_width_max_mm', 'print_width_max_mm')", name="limit_relaxable"),
        CheckConstraint("resolved_value_mm > 0", name="value_positive"),
        CheckConstraint("firmware_scope_kind IN ('listed', 'all_firmware')", name="firmware_scope_valid"),
    )
    limit_key: Mapped[str] = mapped_column(String(32), nullable=False)
    resolved_value_mm: Mapped[float] = mapped_column(Numeric(8, 2), nullable=False)
    printer_model: Mapped[str] = mapped_column(String(64), nullable=False)
    printer_serial: Mapped[str] = mapped_column(String(64), nullable=False)
    firmware_scope_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    firmware_versions: Mapped[list] = mapped_column(JSON, nullable=False)
    statement_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    evidence: Mapped[dict] = mapped_column(JSON, nullable=False)
    acknowledgement: Mapped[str] = mapped_column(Text, nullable=False)
    approved_by_user_id: Mapped[int] = _users()
    approved_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    guard_generation: Mapped[int] = mapped_column(BigInteger, nullable=False)


class TagPrintOwnerRiskAcceptance(PKMixin, Base):
    __tablename__ = RISKS
    __table_args__ = (CheckConstraint("decision_ref IN ('O-8', 'O-9')", name="decision_valid"),)
    decision_ref: Mapped[str] = mapped_column(String(8), nullable=False)
    scope: Mapped[dict] = mapped_column(JSON, nullable=False)
    discrepancy: Mapped[dict] = mapped_column(JSON, nullable=False)
    evidence: Mapped[dict] = mapped_column(JSON, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    acknowledgement: Mapped[str] = mapped_column(Text, nullable=False)
    approved_by_user_id: Mapped[int] = _users()
    approver_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    approved_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    guard_generation: Mapped[int] = mapped_column(BigInteger, nullable=False)


class TagPrintPostAcceptanceVerification(PKMixin, Base):
    __tablename__ = VERIFICATIONS
    __table_args__ = (CheckConstraint("outcome IN ('passed', 'failed')", name="outcome_valid"),)
    acceptance_id: Mapped[int] = mapped_column(ForeignKey(f"{ACCEPTANCES}.id"), nullable=False, index=True)
    results: Mapped[list] = mapped_column(JSON, nullable=False)
    outcome: Mapped[str] = mapped_column(String(8), nullable=False)
    root_cause: Mapped[str | None] = mapped_column(Text, nullable=True)
    recorded_by_user_id: Mapped[int] = _users()
    recorder_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    recorded_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    guard_generation: Mapped[int] = mapped_column(BigInteger, nullable=False)


class TagPrintPhysicalRevocation(PKMixin, Base):
    __tablename__ = REVOCATIONS
    __table_args__ = (
        CheckConstraint("(CASE WHEN confirmation_id IS NULL THEN 0 ELSE 1 END) + "
                        "(CASE WHEN acceptance_id IS NULL THEN 0 ELSE 1 END) + "
                        "(CASE WHEN resolution_id IS NULL THEN 0 ELSE 1 END) + "
                        "(CASE WHEN risk_acceptance_id IS NULL THEN 0 ELSE 1 END) = 1", name="exactly_one_target"),
    )
    confirmation_id: Mapped[int | None] = mapped_column(ForeignKey(f"{CONFIRMATIONS}.id"), nullable=True, unique=True)
    acceptance_id: Mapped[int | None] = mapped_column(ForeignKey(f"{ACCEPTANCES}.id"), nullable=True, unique=True)
    resolution_id: Mapped[int | None] = mapped_column(ForeignKey(f"{RESOLUTIONS}.id"), nullable=True, unique=True)
    risk_acceptance_id: Mapped[int | None] = mapped_column(ForeignKey(f"{RISKS}.id"), nullable=True, unique=True)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    revoked_by_user_id: Mapped[int] = _users()
    revoked_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    guard_generation: Mapped[int] = mapped_column(BigInteger, nullable=False)


class TagPrintRequestPhysical(Base):
    __tablename__ = LINKS
    request_id: Mapped[int] = mapped_column(ForeignKey("tag_print_requests.id"), primary_key=True,
                                            autoincrement=False)
    f1v: Mapped[str] = _f()
    f1e: Mapped[str] = _f()
    f2: Mapped[str] = _f()
    config_version: Mapped[int] = mapped_column(ForeignKey("tag_print_config_versions.version"), nullable=False)
    layout_sha256: Mapped[str] = _f()
    renderer_version: Mapped[int] = mapped_column(Integer, nullable=False)
    confirmation_id: Mapped[int] = mapped_column(ForeignKey(f"{CONFIRMATIONS}.id"), nullable=False)
    lineage_id: Mapped[int] = mapped_column(Integer, nullable=False)
    acceptance_id: Mapped[int | None] = mapped_column(ForeignKey(f"{ACCEPTANCES}.id"), nullable=True)
    environment_run_id: Mapped[int | None] = mapped_column(ForeignKey(f"{TEST_RUNS}.id"), nullable=True)
    guard_generation: Mapped[int] = mapped_column(BigInteger, nullable=False)


# ---------------------------------------------------------------------------------------------
# Triggers (the migration uses exactly these statements)
# ---------------------------------------------------------------------------------------------
def _message(table: str) -> str:
    return f"{table} is append-only: physical readiness records cannot be changed or deleted"


APPEND_ONLY: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    t: append_only_triggers(t, _message(t)) for t in APPEND_ONLY_TABLES}

GUARD_SEED = f"INSERT INTO {GUARD} (id, state_generation) VALUES (1, 0)"
GUARD_MESSAGE = "tag_print_physical_guard holds exactly one row whose generation never decreases"
GUARD_SQLITE = (
    f"CREATE TRIGGER {GUARD}_no_insert BEFORE INSERT ON {GUARD} BEGIN SELECT RAISE(ABORT, '{GUARD_MESSAGE}'); END",
    f"CREATE TRIGGER {GUARD}_no_delete BEFORE DELETE ON {GUARD} BEGIN SELECT RAISE(ABORT, '{GUARD_MESSAGE}'); END",
    f"CREATE TRIGGER {GUARD}_monotonic BEFORE UPDATE ON {GUARD} "
    f"WHEN NEW.state_generation < OLD.state_generation OR NEW.id <> OLD.id "
    f"BEGIN SELECT RAISE(ABORT, '{GUARD_MESSAGE}'); END",
)
GUARD_POSTGRESQL = (
    f"CREATE OR REPLACE FUNCTION {GUARD}_protect() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
    f"IF TG_OP = 'UPDATE' AND NEW.state_generation >= OLD.state_generation AND NEW.id = OLD.id THEN RETURN NEW; END IF; "
    f"RAISE EXCEPTION '{GUARD_MESSAGE}' USING ERRCODE = 'integrity_constraint_violation'; END $$",
    f"CREATE TRIGGER {GUARD}_protect BEFORE INSERT OR UPDATE OR DELETE ON {GUARD} "
    f"FOR EACH ROW EXECUTE FUNCTION {GUARD}_protect()",
    f"CREATE TRIGGER {GUARD}_no_truncate BEFORE TRUNCATE ON {GUARD} "
    f"FOR EACH STATEMENT EXECUTE FUNCTION {GUARD}_protect()",
)

LINEAGE_REVOKED = (f"EXISTS (SELECT 1 FROM {REVOCATIONS} rv JOIN {CONFIRMATIONS} rc ON rc.id = rv.confirmation_id "
                   "WHERE rc.lineage_id = {lineage})")
M_STALE = "tag_print_request_physical: the physical-state generation changed after the gate was evaluated"
M_ACC = "tag_print_request_physical: the acceptance it relies on is revoked"
M_LIN = "physical record refused: the confirmation lineage is revoked"
M_REPL = "tag_print_physical_confirmations: only the unrevoked head of the same lineage and values can be replaced"
M_INIT = "tag_print_physical_confirmations: an unrevoked lineage already exists for these values"
M_RUN = "tag_print_physical_acceptances: the test run does not qualify for this acceptance"
M_RISK = "tag_print_physical_acceptances: a referenced owner risk acceptance is revoked or missing"

_LINK_COND = (
    (M_STALE, f"NEW.guard_generation <> (SELECT state_generation FROM {GUARD} WHERE id = 1)"),
    (M_ACC, f"NEW.acceptance_id IS NOT NULL AND EXISTS (SELECT 1 FROM {REVOCATIONS} WHERE acceptance_id = NEW.acceptance_id)"),
    (M_LIN, LINEAGE_REVOKED.format(lineage="NEW.lineage_id")),
)
_CONF_COND = (
    (M_REPL, f"NEW.kind = '{KIND_REPLACEMENT}' AND (EXISTS (SELECT 1 FROM {REVOCATIONS} WHERE confirmation_id = "
             f"NEW.replaces_confirmation_id) OR EXISTS (SELECT 1 FROM {CONFIRMATIONS} WHERE replaces_confirmation_id = "
             f"NEW.replaces_confirmation_id) OR NOT EXISTS (SELECT 1 FROM {CONFIRMATIONS} p WHERE p.id = "
             f"NEW.replaces_confirmation_id AND p.lineage_id = NEW.lineage_id AND p.f1v = NEW.f1v))"),
    (M_INIT, f"NEW.kind = '{KIND_INITIAL}' AND EXISTS (SELECT 1 FROM {CONFIRMATIONS} c WHERE c.f1v = NEW.f1v AND NOT "
             + LINEAGE_REVOKED.format(lineage="c.lineage_id") + ")"),
)


def _acc_cond(risk_ids: str) -> tuple[tuple[str, str], ...]:
    """``risk_ids``: a dialect-specific set expression of the referenced risk-record ids."""
    return (
        (M_LIN, LINEAGE_REVOKED.format(lineage="NEW.lineage_id")),
        (M_RUN, f"NOT EXISTS (SELECT 1 FROM {TEST_RUNS} t WHERE t.id = NEW.test_run_id AND t.kind = '{RUN_FULL}' "
                "AND t.f2 = NEW.f2 AND t.lineage_id = NEW.lineage_id AND (t.outcome = 'passed_full' OR "
                "(t.outcome = 'passed_limited' AND NEW.scope = 'limited')))"),
        (M_RISK, f"EXISTS (SELECT 1 FROM {REVOCATIONS} WHERE risk_acceptance_id IN ({risk_ids})) OR "
                 f"(NEW.scope = 'limited' AND NOT EXISTS (SELECT 1 FROM {RISKS} o WHERE o.decision_ref = 'O-9' "
                 f"AND o.id IN ({risk_ids})))"),
    )


def _sqlite_backstop(name: str, table: str, conds) -> str:
    body = " ".join(f"SELECT RAISE(ABORT, '{msg}') WHERE {cond};" for msg, cond in conds)
    return f"CREATE TRIGGER {name} BEFORE INSERT ON {table} BEGIN {body} END"


def _pg_backstop(name: str, table: str, conds) -> tuple[str, str]:
    body = " ".join(f"IF {cond} THEN RAISE EXCEPTION '{msg}' USING ERRCODE = 'integrity_constraint_violation'; END IF;"
                    for msg, cond in conds)
    return (f"CREATE OR REPLACE FUNCTION {name}() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN {body} RETURN NEW; END $$",
            f"CREATE TRIGGER {name} BEFORE INSERT ON {table} FOR EACH ROW EXECUTE FUNCTION {name}()")


BACKSTOP_SQLITE = (
    _sqlite_backstop(f"{LINKS}_backstop", LINKS, _LINK_COND),
    _sqlite_backstop(f"{CONFIRMATIONS}_backstop", CONFIRMATIONS, _CONF_COND),
    _sqlite_backstop(f"{ACCEPTANCES}_backstop", ACCEPTANCES,
                     _acc_cond("SELECT CAST(value AS INTEGER) FROM json_each(NEW.risk_acceptance_ids)")),
)
BACKSTOP_POSTGRESQL = (
    *_pg_backstop(f"{LINKS}_backstop", LINKS, _LINK_COND),
    *_pg_backstop(f"{CONFIRMATIONS}_backstop", CONFIRMATIONS, _CONF_COND),
    *_pg_backstop(f"{ACCEPTANCES}_backstop", ACCEPTANCES,
                  _acc_cond("SELECT CAST(x AS INTEGER) FROM json_array_elements_text(NEW.risk_acceptance_ids) AS x")),
)
BACKSTOP_FUNCTIONS = (f"{LINKS}_backstop", f"{CONFIRMATIONS}_backstop", f"{ACCEPTANCES}_backstop")


def sqlite_statements() -> tuple[str, ...]:
    """Everything after the tables exist, in order: seed the guard, then all triggers."""
    out = (GUARD_SEED, *GUARD_SQLITE)
    for t in APPEND_ONLY_TABLES:
        out += APPEND_ONLY[t][0]
    return out + BACKSTOP_SQLITE


def postgresql_statements() -> tuple[str, ...]:
    out = (GUARD_SEED, *GUARD_POSTGRESQL)
    for t in APPEND_ONLY_TABLES:
        out += APPEND_ONLY[t][1]
    return out + BACKSTOP_POSTGRESQL


_TABLES = {t.name for t in (TagPrintPhysicalGuard.__table__, TagPrintRequestPhysical.__table__)}


@event.listens_for(Base.metadata, "after_create")
def _after_create(target, connection, **kw):
    """Schemas built from the models (tests, fresh installs via create_all): seed + triggers, once
    every table exists (the backstops reference several tables)."""
    tables = kw.get("tables")
    if tables is not None and not _TABLES & {t.name for t in tables}:
        return
    statements = {"sqlite": sqlite_statements, "postgresql": postgresql_statements}.get(connection.dialect.name)
    for stmt in (statements() if statements else ()):
        connection.exec_driver_sql(stmt)

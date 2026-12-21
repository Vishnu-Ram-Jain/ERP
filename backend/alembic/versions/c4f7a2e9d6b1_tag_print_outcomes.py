"""Print outcomes: handovers to the print dialog and what came out (Tag Printing)

Owner request and approval 2026-12-20. ADDITIVE: two new tables and two extra rules; no existing row or column
changes.

* ``tag_print_handovers``: a request's labels were handed to the browser's print dialog (at most once, ever).
* ``tag_print_outcomes``: what came out, label by label (one final record per request).
  Both are append-only (UPDATE / DELETE abort; TRUNCATE too on PostgreSQL), with BEFORE INSERT checks.
* ``tag_print_request_physical_pilot_limit``: the database refuses a real label beyond the first 20 of a limited
  acceptance until its inspection has passed.
* ``tag_print_physical_acceptances_run_once``: one acceptance per test run.

Nothing is seeded. Requests recorded before this revision have no handover and no outcome. The trigger SQL is
frozen here (identical to ``app.modules.tag_print.outcome_models`` at this revision; a test compares them).

DOWNGRADE IS REFUSED once any handover or outcome exists: dropping the tables would destroy that history.

Revision ID: c4f7a2e9d6b1
Revises: b8e3d1f5a2c7
Create Date: 2026-12-20 18:30:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c4f7a2e9d6b1"
down_revision: Union[str, None] = "b8e3d1f5a2c7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SQLITE_STATEMENTS = (
    "CREATE TRIGGER tag_print_handovers_no_update BEFORE UPDATE ON tag_print_handovers BEGIN SELECT RAISE(ABORT, 'tag_print_handovers is append-only: print outcomes cannot be changed or deleted'); END",
    "CREATE TRIGGER tag_print_handovers_no_delete BEFORE DELETE ON tag_print_handovers BEGIN SELECT RAISE(ABORT, 'tag_print_handovers is append-only: print outcomes cannot be changed or deleted'); END",
    "CREATE TRIGGER tag_print_outcomes_no_update BEFORE UPDATE ON tag_print_outcomes BEGIN SELECT RAISE(ABORT, 'tag_print_outcomes is append-only: print outcomes cannot be changed or deleted'); END",
    "CREATE TRIGGER tag_print_outcomes_no_delete BEFORE DELETE ON tag_print_outcomes BEGIN SELECT RAISE(ABORT, 'tag_print_outcomes is append-only: print outcomes cannot be changed or deleted'); END",
    "CREATE TRIGGER tag_print_handovers_backstop BEFORE INSERT ON tag_print_handovers BEGIN SELECT RAISE(ABORT, 'tag_print_handovers: the outcome of this request is already recorded') WHERE EXISTS (SELECT 1 FROM tag_print_outcomes o WHERE o.request_id = NEW.request_id); SELECT RAISE(ABORT, 'tag_print_handovers: the acceptance this request relied on is revoked') WHERE EXISTS (SELECT 1 FROM tag_print_request_physical l JOIN tag_print_physical_revocations rv ON rv.acceptance_id = l.acceptance_id JOIN tag_print_requests r ON r.id = l.request_id WHERE l.request_id = NEW.request_id AND r.kind = 'labels'); END",
    "CREATE TRIGGER tag_print_outcomes_backstop BEFORE INSERT ON tag_print_outcomes BEGIN SELECT RAISE(ABORT, 'tag_print_outcomes: every label of the request needs exactly one result') WHERE NEW.printed_count + NEW.not_printed_count + NEW.unknown_count <> (SELECT label_count FROM tag_print_requests WHERE id = NEW.request_id); SELECT RAISE(ABORT, 'tag_print_outcomes: a request that never opened the print dialog cannot have printed anything') WHERE (NEW.dialog_opened AND NOT EXISTS (SELECT 1 FROM tag_print_handovers h WHERE h.request_id = NEW.request_id)) OR (NOT NEW.dialog_opened AND (NEW.printed_count + NEW.unknown_count > 0 OR EXISTS (SELECT 1 FROM tag_print_handovers h WHERE h.request_id = NEW.request_id))); END",
    "CREATE TRIGGER tag_print_request_physical_pilot_limit BEFORE INSERT ON tag_print_request_physical BEGIN SELECT RAISE(ABORT, 'tag_print_request_physical: the pilot of a limited acceptance is at most 20 real labels') WHERE EXISTS (SELECT 1 FROM tag_print_physical_acceptances a WHERE a.id = NEW.acceptance_id AND a.scope = 'limited') AND NOT EXISTS (SELECT 1 FROM tag_print_post_acceptance_verifications v WHERE v.acceptance_id = NEW.acceptance_id AND v.outcome = 'passed') AND EXISTS (SELECT 1 FROM tag_print_requests r WHERE r.id = NEW.request_id AND r.kind = 'labels') AND (SELECT COALESCE(SUM(r.label_count), 0) FROM tag_print_requests r WHERE r.kind = 'labels' AND r.id IN (SELECT l.request_id FROM tag_print_request_physical l WHERE l.acceptance_id = NEW.acceptance_id)) + (SELECT COALESCE(SUM(r.label_count), 0) FROM tag_print_requests r WHERE r.kind = 'labels' AND r.id = NEW.request_id) > 20; END",
    "CREATE TRIGGER tag_print_physical_acceptances_run_once BEFORE INSERT ON tag_print_physical_acceptances BEGIN SELECT RAISE(ABORT, 'tag_print_physical_acceptances: a test run supports one acceptance only') WHERE EXISTS (SELECT 1 FROM tag_print_physical_acceptances a WHERE a.test_run_id = NEW.test_run_id); END",
)
POSTGRESQL_STATEMENTS = (
    "CREATE OR REPLACE FUNCTION tag_print_handovers_append_only() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'tag_print_handovers is append-only: print outcomes cannot be changed or deleted' USING ERRCODE = 'integrity_constraint_violation'; END $$",
    'CREATE TRIGGER tag_print_handovers_no_change BEFORE UPDATE OR DELETE ON tag_print_handovers FOR EACH ROW EXECUTE FUNCTION tag_print_handovers_append_only()',
    'CREATE TRIGGER tag_print_handovers_no_truncate BEFORE TRUNCATE ON tag_print_handovers FOR EACH STATEMENT EXECUTE FUNCTION tag_print_handovers_append_only()',
    "CREATE OR REPLACE FUNCTION tag_print_outcomes_append_only() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'tag_print_outcomes is append-only: print outcomes cannot be changed or deleted' USING ERRCODE = 'integrity_constraint_violation'; END $$",
    'CREATE TRIGGER tag_print_outcomes_no_change BEFORE UPDATE OR DELETE ON tag_print_outcomes FOR EACH ROW EXECUTE FUNCTION tag_print_outcomes_append_only()',
    'CREATE TRIGGER tag_print_outcomes_no_truncate BEFORE TRUNCATE ON tag_print_outcomes FOR EACH STATEMENT EXECUTE FUNCTION tag_print_outcomes_append_only()',
    "CREATE OR REPLACE FUNCTION tag_print_handovers_backstop() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF EXISTS (SELECT 1 FROM tag_print_outcomes o WHERE o.request_id = NEW.request_id) THEN RAISE EXCEPTION 'tag_print_handovers: the outcome of this request is already recorded' USING ERRCODE = 'integrity_constraint_violation'; END IF; IF EXISTS (SELECT 1 FROM tag_print_request_physical l JOIN tag_print_physical_revocations rv ON rv.acceptance_id = l.acceptance_id JOIN tag_print_requests r ON r.id = l.request_id WHERE l.request_id = NEW.request_id AND r.kind = 'labels') THEN RAISE EXCEPTION 'tag_print_handovers: the acceptance this request relied on is revoked' USING ERRCODE = 'integrity_constraint_violation'; END IF; RETURN NEW; END $$",
    'CREATE TRIGGER tag_print_handovers_backstop BEFORE INSERT ON tag_print_handovers FOR EACH ROW EXECUTE FUNCTION tag_print_handovers_backstop()',
    "CREATE OR REPLACE FUNCTION tag_print_outcomes_backstop() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.printed_count + NEW.not_printed_count + NEW.unknown_count <> (SELECT label_count FROM tag_print_requests WHERE id = NEW.request_id) THEN RAISE EXCEPTION 'tag_print_outcomes: every label of the request needs exactly one result' USING ERRCODE = 'integrity_constraint_violation'; END IF; IF (NEW.dialog_opened AND NOT EXISTS (SELECT 1 FROM tag_print_handovers h WHERE h.request_id = NEW.request_id)) OR (NOT NEW.dialog_opened AND (NEW.printed_count + NEW.unknown_count > 0 OR EXISTS (SELECT 1 FROM tag_print_handovers h WHERE h.request_id = NEW.request_id))) THEN RAISE EXCEPTION 'tag_print_outcomes: a request that never opened the print dialog cannot have printed anything' USING ERRCODE = 'integrity_constraint_violation'; END IF; RETURN NEW; END $$",
    'CREATE TRIGGER tag_print_outcomes_backstop BEFORE INSERT ON tag_print_outcomes FOR EACH ROW EXECUTE FUNCTION tag_print_outcomes_backstop()',
    "CREATE OR REPLACE FUNCTION tag_print_request_physical_pilot_limit() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF EXISTS (SELECT 1 FROM tag_print_physical_acceptances a WHERE a.id = NEW.acceptance_id AND a.scope = 'limited') AND NOT EXISTS (SELECT 1 FROM tag_print_post_acceptance_verifications v WHERE v.acceptance_id = NEW.acceptance_id AND v.outcome = 'passed') AND EXISTS (SELECT 1 FROM tag_print_requests r WHERE r.id = NEW.request_id AND r.kind = 'labels') AND (SELECT COALESCE(SUM(r.label_count), 0) FROM tag_print_requests r WHERE r.kind = 'labels' AND r.id IN (SELECT l.request_id FROM tag_print_request_physical l WHERE l.acceptance_id = NEW.acceptance_id)) + (SELECT COALESCE(SUM(r.label_count), 0) FROM tag_print_requests r WHERE r.kind = 'labels' AND r.id = NEW.request_id) > 20 THEN RAISE EXCEPTION 'tag_print_request_physical: the pilot of a limited acceptance is at most 20 real labels' USING ERRCODE = 'integrity_constraint_violation'; END IF; RETURN NEW; END $$",
    'CREATE TRIGGER tag_print_request_physical_pilot_limit BEFORE INSERT ON tag_print_request_physical FOR EACH ROW EXECUTE FUNCTION tag_print_request_physical_pilot_limit()',
    "CREATE OR REPLACE FUNCTION tag_print_physical_acceptances_run_once() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF EXISTS (SELECT 1 FROM tag_print_physical_acceptances a WHERE a.test_run_id = NEW.test_run_id) THEN RAISE EXCEPTION 'tag_print_physical_acceptances: a test run supports one acceptance only' USING ERRCODE = 'integrity_constraint_violation'; END IF; RETURN NEW; END $$",
    'CREATE TRIGGER tag_print_physical_acceptances_run_once BEFORE INSERT ON tag_print_physical_acceptances FOR EACH ROW EXECUTE FUNCTION tag_print_physical_acceptances_run_once()',
)
TABLES = ('tag_print_handovers', 'tag_print_outcomes')
ADDED_TO_EXISTING = {'tag_print_request_physical_pilot_limit': 'tag_print_request_physical', 'tag_print_physical_acceptances_run_once': 'tag_print_physical_acceptances'}
PG_FUNCTIONS = ('tag_print_handovers_append_only', 'tag_print_outcomes_append_only', 'tag_print_handovers_backstop', 'tag_print_outcomes_backstop', 'tag_print_request_physical_pilot_limit', 'tag_print_physical_acceptances_run_once')


def upgrade() -> None:
    op.create_table("tag_print_handovers",
        sa.Column("request_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("page_token", sa.String(length=64), nullable=False),
        sa.Column("handed_over_by_user_id", sa.Integer(), nullable=False),
        sa.Column("handed_over_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["handed_over_by_user_id"], ["users.id"], name=op.f("fk_tag_print_handovers_handed_over_by_user_id_users")),
        sa.ForeignKeyConstraint(["request_id"], ["tag_print_requests.id"], name=op.f("fk_tag_print_handovers_request_id_tag_print_requests")),
        sa.PrimaryKeyConstraint("request_id", name=op.f("pk_tag_print_handovers")))
    op.create_table("tag_print_outcomes",
        sa.Column("request_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("dialog_opened", sa.Boolean(), nullable=False),
        sa.Column("results", sa.JSON(), nullable=False),
        sa.Column("printed_count", sa.Integer(), nullable=False),
        sa.Column("not_printed_count", sa.Integer(), nullable=False),
        sa.Column("unknown_count", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("ended_acceptance_id", sa.Integer(), nullable=True),
        sa.Column("reported_by_user_id", sa.Integer(), nullable=False),
        sa.Column("reporter_snapshot", sa.JSON(), nullable=False),
        sa.Column("reported_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("not_printed_count + unknown_count = 0 OR reason IS NOT NULL", name=op.f("ck_tag_print_outcomes_reason_given")),
        sa.CheckConstraint("printed_count >= 0 AND not_printed_count >= 0 AND unknown_count >= 0", name=op.f("ck_tag_print_outcomes_counts_valid")),
        sa.ForeignKeyConstraint(["ended_acceptance_id"], ["tag_print_physical_acceptances.id"], name=op.f("fk_tag_print_outcomes_ended_acceptance_id_tag_print_physical_acceptances")),
        sa.ForeignKeyConstraint(["reported_by_user_id"], ["users.id"], name=op.f("fk_tag_print_outcomes_reported_by_user_id_users")),
        sa.ForeignKeyConstraint(["request_id"], ["tag_print_requests.id"], name=op.f("fk_tag_print_outcomes_request_id_tag_print_requests")),
        sa.PrimaryKeyConstraint("request_id", name=op.f("pk_tag_print_outcomes")))
    for stmt in {"sqlite": SQLITE_STATEMENTS, "postgresql": POSTGRESQL_STATEMENTS}.get(op.get_bind().dialect.name, ()):
        op.execute(stmt)


def downgrade() -> None:
    bind = op.get_bind()
    if any(bind.execute(sa.text(f"SELECT count(*) FROM {t}")).scalar() for t in TABLES):
        raise RuntimeError(
            "Downgrade refused: print handovers or outcomes exist. Dropping these tables would destroy that "
            "history. Restore a backup taken before revision c4f7a2e9d6b1 instead.")
    postgresql = bind.dialect.name == "postgresql"
    for name, table in ADDED_TO_EXISTING.items():
        op.execute(f"DROP TRIGGER {name}" + (f" ON {table}" if postgresql else ""))
    for table in reversed(TABLES):
        op.drop_table(table)              # its triggers go with the table
    if postgresql:
        for fn in PG_FUNCTIONS:
            op.execute(f"DROP FUNCTION IF EXISTS {fn}()")

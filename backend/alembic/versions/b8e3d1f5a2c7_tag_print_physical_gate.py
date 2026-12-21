"""Physical readiness gate: P0 / P6 records, the guard row and request links (Tag Printing P5)

P0 V2 design (revision r11) sections 14.2 and 15.3, owner authorisation and clarifications
2026-12-17. ADDITIVE: nine new tables; no existing table or row is altered.

* ``tag_print_physical_guard``: exactly one row, seeded here as (id 1, state_generation 0). Every
  print request and every readiness-changing write locks it first; only readiness-changing writes
  advance ``state_generation`` (locking and invalidation are separate). Triggers: no further
  INSERT, no DELETE, no decrease (and no TRUNCATE on PostgreSQL).
* ``tag_print_physical_confirmations`` (P0, lineages), ``tag_print_physical_test_runs``,
  ``tag_print_physical_acceptances`` (P6), ``tag_print_hardware_limit_resolutions``,
  ``tag_print_owner_risk_acceptances`` (O-8 / O-9), ``tag_print_post_acceptance_verifications``,
  ``tag_print_physical_revocations`` and ``tag_print_request_physical`` (what each print request
  relied on): all append-only (UPDATE / DELETE abort; TRUNCATE too on PostgreSQL), plus BEFORE
  INSERT backstops (stale generation, revoked acceptance or lineage, non-qualifying run, revoked
  risk record, replacement of a non-head, a second unrevoked lineage for one F1v).

NOTHING is seeded except the guard row: no confirmation, acceptance or any other record is created,
so every existing configuration starts BLOCKED (a schema-1 latest version can never be confirmed).
The trigger SQL is frozen here (identical to ``app.modules.tag_print.physical_models`` at this
revision; a test compares them).

DOWNGRADE IS REFUSED once any physical record or request link exists: dropping these tables would
destroy the confirmation / acceptance history. Otherwise it drops the nine tables, their triggers
and (PostgreSQL) their functions.

Revision ID: b8e3d1f5a2c7
Revises: a4d8c2e6f9b3
Create Date: 2026-12-17 20:14:23
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b8e3d1f5a2c7"
down_revision: Union[str, None] = "a4d8c2e6f9b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

GUARD_SEED = 'INSERT INTO tag_print_physical_guard (id, state_generation) VALUES (1, 0)'
SQLITE_STATEMENTS = (
    'INSERT INTO tag_print_physical_guard (id, state_generation) VALUES (1, 0)',
    "CREATE TRIGGER tag_print_physical_guard_no_insert BEFORE INSERT ON tag_print_physical_guard BEGIN SELECT RAISE(ABORT, 'tag_print_physical_guard holds exactly one row whose generation never decreases'); END",
    "CREATE TRIGGER tag_print_physical_guard_no_delete BEFORE DELETE ON tag_print_physical_guard BEGIN SELECT RAISE(ABORT, 'tag_print_physical_guard holds exactly one row whose generation never decreases'); END",
    "CREATE TRIGGER tag_print_physical_guard_monotonic BEFORE UPDATE ON tag_print_physical_guard WHEN NEW.state_generation < OLD.state_generation OR NEW.id <> OLD.id BEGIN SELECT RAISE(ABORT, 'tag_print_physical_guard holds exactly one row whose generation never decreases'); END",
    "CREATE TRIGGER tag_print_physical_confirmations_no_update BEFORE UPDATE ON tag_print_physical_confirmations BEGIN SELECT RAISE(ABORT, 'tag_print_physical_confirmations is append-only: physical readiness records cannot be changed or deleted'); END",
    "CREATE TRIGGER tag_print_physical_confirmations_no_delete BEFORE DELETE ON tag_print_physical_confirmations BEGIN SELECT RAISE(ABORT, 'tag_print_physical_confirmations is append-only: physical readiness records cannot be changed or deleted'); END",
    "CREATE TRIGGER tag_print_physical_test_runs_no_update BEFORE UPDATE ON tag_print_physical_test_runs BEGIN SELECT RAISE(ABORT, 'tag_print_physical_test_runs is append-only: physical readiness records cannot be changed or deleted'); END",
    "CREATE TRIGGER tag_print_physical_test_runs_no_delete BEFORE DELETE ON tag_print_physical_test_runs BEGIN SELECT RAISE(ABORT, 'tag_print_physical_test_runs is append-only: physical readiness records cannot be changed or deleted'); END",
    "CREATE TRIGGER tag_print_physical_acceptances_no_update BEFORE UPDATE ON tag_print_physical_acceptances BEGIN SELECT RAISE(ABORT, 'tag_print_physical_acceptances is append-only: physical readiness records cannot be changed or deleted'); END",
    "CREATE TRIGGER tag_print_physical_acceptances_no_delete BEFORE DELETE ON tag_print_physical_acceptances BEGIN SELECT RAISE(ABORT, 'tag_print_physical_acceptances is append-only: physical readiness records cannot be changed or deleted'); END",
    "CREATE TRIGGER tag_print_hardware_limit_resolutions_no_update BEFORE UPDATE ON tag_print_hardware_limit_resolutions BEGIN SELECT RAISE(ABORT, 'tag_print_hardware_limit_resolutions is append-only: physical readiness records cannot be changed or deleted'); END",
    "CREATE TRIGGER tag_print_hardware_limit_resolutions_no_delete BEFORE DELETE ON tag_print_hardware_limit_resolutions BEGIN SELECT RAISE(ABORT, 'tag_print_hardware_limit_resolutions is append-only: physical readiness records cannot be changed or deleted'); END",
    "CREATE TRIGGER tag_print_owner_risk_acceptances_no_update BEFORE UPDATE ON tag_print_owner_risk_acceptances BEGIN SELECT RAISE(ABORT, 'tag_print_owner_risk_acceptances is append-only: physical readiness records cannot be changed or deleted'); END",
    "CREATE TRIGGER tag_print_owner_risk_acceptances_no_delete BEFORE DELETE ON tag_print_owner_risk_acceptances BEGIN SELECT RAISE(ABORT, 'tag_print_owner_risk_acceptances is append-only: physical readiness records cannot be changed or deleted'); END",
    "CREATE TRIGGER tag_print_post_acceptance_verifications_no_update BEFORE UPDATE ON tag_print_post_acceptance_verifications BEGIN SELECT RAISE(ABORT, 'tag_print_post_acceptance_verifications is append-only: physical readiness records cannot be changed or deleted'); END",
    "CREATE TRIGGER tag_print_post_acceptance_verifications_no_delete BEFORE DELETE ON tag_print_post_acceptance_verifications BEGIN SELECT RAISE(ABORT, 'tag_print_post_acceptance_verifications is append-only: physical readiness records cannot be changed or deleted'); END",
    "CREATE TRIGGER tag_print_physical_revocations_no_update BEFORE UPDATE ON tag_print_physical_revocations BEGIN SELECT RAISE(ABORT, 'tag_print_physical_revocations is append-only: physical readiness records cannot be changed or deleted'); END",
    "CREATE TRIGGER tag_print_physical_revocations_no_delete BEFORE DELETE ON tag_print_physical_revocations BEGIN SELECT RAISE(ABORT, 'tag_print_physical_revocations is append-only: physical readiness records cannot be changed or deleted'); END",
    "CREATE TRIGGER tag_print_request_physical_no_update BEFORE UPDATE ON tag_print_request_physical BEGIN SELECT RAISE(ABORT, 'tag_print_request_physical is append-only: physical readiness records cannot be changed or deleted'); END",
    "CREATE TRIGGER tag_print_request_physical_no_delete BEFORE DELETE ON tag_print_request_physical BEGIN SELECT RAISE(ABORT, 'tag_print_request_physical is append-only: physical readiness records cannot be changed or deleted'); END",
    "CREATE TRIGGER tag_print_request_physical_backstop BEFORE INSERT ON tag_print_request_physical BEGIN SELECT RAISE(ABORT, 'tag_print_request_physical: the physical-state generation changed after the gate was evaluated') WHERE NEW.guard_generation <> (SELECT state_generation FROM tag_print_physical_guard WHERE id = 1); SELECT RAISE(ABORT, 'tag_print_request_physical: the acceptance it relies on is revoked') WHERE NEW.acceptance_id IS NOT NULL AND EXISTS (SELECT 1 FROM tag_print_physical_revocations WHERE acceptance_id = NEW.acceptance_id); SELECT RAISE(ABORT, 'physical record refused: the confirmation lineage is revoked') WHERE EXISTS (SELECT 1 FROM tag_print_physical_revocations rv JOIN tag_print_physical_confirmations rc ON rc.id = rv.confirmation_id WHERE rc.lineage_id = NEW.lineage_id); END",
    "CREATE TRIGGER tag_print_physical_confirmations_backstop BEFORE INSERT ON tag_print_physical_confirmations BEGIN SELECT RAISE(ABORT, 'tag_print_physical_confirmations: only the unrevoked head of the same lineage and values can be replaced') WHERE NEW.kind = 'evidence_replacement' AND (EXISTS (SELECT 1 FROM tag_print_physical_revocations WHERE confirmation_id = NEW.replaces_confirmation_id) OR EXISTS (SELECT 1 FROM tag_print_physical_confirmations WHERE replaces_confirmation_id = NEW.replaces_confirmation_id) OR NOT EXISTS (SELECT 1 FROM tag_print_physical_confirmations p WHERE p.id = NEW.replaces_confirmation_id AND p.lineage_id = NEW.lineage_id AND p.f1v = NEW.f1v)); SELECT RAISE(ABORT, 'tag_print_physical_confirmations: an unrevoked lineage already exists for these values') WHERE NEW.kind = 'initial' AND EXISTS (SELECT 1 FROM tag_print_physical_confirmations c WHERE c.f1v = NEW.f1v AND NOT EXISTS (SELECT 1 FROM tag_print_physical_revocations rv JOIN tag_print_physical_confirmations rc ON rc.id = rv.confirmation_id WHERE rc.lineage_id = c.lineage_id)); END",
    "CREATE TRIGGER tag_print_physical_acceptances_backstop BEFORE INSERT ON tag_print_physical_acceptances BEGIN SELECT RAISE(ABORT, 'physical record refused: the confirmation lineage is revoked') WHERE EXISTS (SELECT 1 FROM tag_print_physical_revocations rv JOIN tag_print_physical_confirmations rc ON rc.id = rv.confirmation_id WHERE rc.lineage_id = NEW.lineage_id); SELECT RAISE(ABORT, 'tag_print_physical_acceptances: the test run does not qualify for this acceptance') WHERE NOT EXISTS (SELECT 1 FROM tag_print_physical_test_runs t WHERE t.id = NEW.test_run_id AND t.kind = 'full' AND t.f2 = NEW.f2 AND t.lineage_id = NEW.lineage_id AND (t.outcome = 'passed_full' OR (t.outcome = 'passed_limited' AND NEW.scope = 'limited'))); SELECT RAISE(ABORT, 'tag_print_physical_acceptances: a referenced owner risk acceptance is revoked or missing') WHERE EXISTS (SELECT 1 FROM tag_print_physical_revocations WHERE risk_acceptance_id IN (SELECT CAST(value AS INTEGER) FROM json_each(NEW.risk_acceptance_ids))) OR (NEW.scope = 'limited' AND NOT EXISTS (SELECT 1 FROM tag_print_owner_risk_acceptances o WHERE o.decision_ref = 'O-9' AND o.id IN (SELECT CAST(value AS INTEGER) FROM json_each(NEW.risk_acceptance_ids)))); END",
)
POSTGRESQL_STATEMENTS = (
    'INSERT INTO tag_print_physical_guard (id, state_generation) VALUES (1, 0)',
    "CREATE OR REPLACE FUNCTION tag_print_physical_guard_protect() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF TG_OP = 'UPDATE' AND NEW.state_generation >= OLD.state_generation AND NEW.id = OLD.id THEN RETURN NEW; END IF; RAISE EXCEPTION 'tag_print_physical_guard holds exactly one row whose generation never decreases' USING ERRCODE = 'integrity_constraint_violation'; END $$",
    'CREATE TRIGGER tag_print_physical_guard_protect BEFORE INSERT OR UPDATE OR DELETE ON tag_print_physical_guard FOR EACH ROW EXECUTE FUNCTION tag_print_physical_guard_protect()',
    'CREATE TRIGGER tag_print_physical_guard_no_truncate BEFORE TRUNCATE ON tag_print_physical_guard FOR EACH STATEMENT EXECUTE FUNCTION tag_print_physical_guard_protect()',
    "CREATE OR REPLACE FUNCTION tag_print_physical_confirmations_append_only() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'tag_print_physical_confirmations is append-only: physical readiness records cannot be changed or deleted' USING ERRCODE = 'integrity_constraint_violation'; END $$",
    'CREATE TRIGGER tag_print_physical_confirmations_no_change BEFORE UPDATE OR DELETE ON tag_print_physical_confirmations FOR EACH ROW EXECUTE FUNCTION tag_print_physical_confirmations_append_only()',
    'CREATE TRIGGER tag_print_physical_confirmations_no_truncate BEFORE TRUNCATE ON tag_print_physical_confirmations FOR EACH STATEMENT EXECUTE FUNCTION tag_print_physical_confirmations_append_only()',
    "CREATE OR REPLACE FUNCTION tag_print_physical_test_runs_append_only() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'tag_print_physical_test_runs is append-only: physical readiness records cannot be changed or deleted' USING ERRCODE = 'integrity_constraint_violation'; END $$",
    'CREATE TRIGGER tag_print_physical_test_runs_no_change BEFORE UPDATE OR DELETE ON tag_print_physical_test_runs FOR EACH ROW EXECUTE FUNCTION tag_print_physical_test_runs_append_only()',
    'CREATE TRIGGER tag_print_physical_test_runs_no_truncate BEFORE TRUNCATE ON tag_print_physical_test_runs FOR EACH STATEMENT EXECUTE FUNCTION tag_print_physical_test_runs_append_only()',
    "CREATE OR REPLACE FUNCTION tag_print_physical_acceptances_append_only() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'tag_print_physical_acceptances is append-only: physical readiness records cannot be changed or deleted' USING ERRCODE = 'integrity_constraint_violation'; END $$",
    'CREATE TRIGGER tag_print_physical_acceptances_no_change BEFORE UPDATE OR DELETE ON tag_print_physical_acceptances FOR EACH ROW EXECUTE FUNCTION tag_print_physical_acceptances_append_only()',
    'CREATE TRIGGER tag_print_physical_acceptances_no_truncate BEFORE TRUNCATE ON tag_print_physical_acceptances FOR EACH STATEMENT EXECUTE FUNCTION tag_print_physical_acceptances_append_only()',
    "CREATE OR REPLACE FUNCTION tag_print_hardware_limit_resolutions_append_only() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'tag_print_hardware_limit_resolutions is append-only: physical readiness records cannot be changed or deleted' USING ERRCODE = 'integrity_constraint_violation'; END $$",
    'CREATE TRIGGER tag_print_hardware_limit_resolutions_no_change BEFORE UPDATE OR DELETE ON tag_print_hardware_limit_resolutions FOR EACH ROW EXECUTE FUNCTION tag_print_hardware_limit_resolutions_append_only()',
    'CREATE TRIGGER tag_print_hardware_limit_resolutions_no_truncate BEFORE TRUNCATE ON tag_print_hardware_limit_resolutions FOR EACH STATEMENT EXECUTE FUNCTION tag_print_hardware_limit_resolutions_append_only()',
    "CREATE OR REPLACE FUNCTION tag_print_owner_risk_acceptances_append_only() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'tag_print_owner_risk_acceptances is append-only: physical readiness records cannot be changed or deleted' USING ERRCODE = 'integrity_constraint_violation'; END $$",
    'CREATE TRIGGER tag_print_owner_risk_acceptances_no_change BEFORE UPDATE OR DELETE ON tag_print_owner_risk_acceptances FOR EACH ROW EXECUTE FUNCTION tag_print_owner_risk_acceptances_append_only()',
    'CREATE TRIGGER tag_print_owner_risk_acceptances_no_truncate BEFORE TRUNCATE ON tag_print_owner_risk_acceptances FOR EACH STATEMENT EXECUTE FUNCTION tag_print_owner_risk_acceptances_append_only()',
    "CREATE OR REPLACE FUNCTION tag_print_post_acceptance_verifications_append_only() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'tag_print_post_acceptance_verifications is append-only: physical readiness records cannot be changed or deleted' USING ERRCODE = 'integrity_constraint_violation'; END $$",
    'CREATE TRIGGER tag_print_post_acceptance_verifications_no_change BEFORE UPDATE OR DELETE ON tag_print_post_acceptance_verifications FOR EACH ROW EXECUTE FUNCTION tag_print_post_acceptance_verifications_append_only()',
    'CREATE TRIGGER tag_print_post_acceptance_verifications_no_truncate BEFORE TRUNCATE ON tag_print_post_acceptance_verifications FOR EACH STATEMENT EXECUTE FUNCTION tag_print_post_acceptance_verifications_append_only()',
    "CREATE OR REPLACE FUNCTION tag_print_physical_revocations_append_only() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'tag_print_physical_revocations is append-only: physical readiness records cannot be changed or deleted' USING ERRCODE = 'integrity_constraint_violation'; END $$",
    'CREATE TRIGGER tag_print_physical_revocations_no_change BEFORE UPDATE OR DELETE ON tag_print_physical_revocations FOR EACH ROW EXECUTE FUNCTION tag_print_physical_revocations_append_only()',
    'CREATE TRIGGER tag_print_physical_revocations_no_truncate BEFORE TRUNCATE ON tag_print_physical_revocations FOR EACH STATEMENT EXECUTE FUNCTION tag_print_physical_revocations_append_only()',
    "CREATE OR REPLACE FUNCTION tag_print_request_physical_append_only() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'tag_print_request_physical is append-only: physical readiness records cannot be changed or deleted' USING ERRCODE = 'integrity_constraint_violation'; END $$",
    'CREATE TRIGGER tag_print_request_physical_no_change BEFORE UPDATE OR DELETE ON tag_print_request_physical FOR EACH ROW EXECUTE FUNCTION tag_print_request_physical_append_only()',
    'CREATE TRIGGER tag_print_request_physical_no_truncate BEFORE TRUNCATE ON tag_print_request_physical FOR EACH STATEMENT EXECUTE FUNCTION tag_print_request_physical_append_only()',
    "CREATE OR REPLACE FUNCTION tag_print_request_physical_backstop() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.guard_generation <> (SELECT state_generation FROM tag_print_physical_guard WHERE id = 1) THEN RAISE EXCEPTION 'tag_print_request_physical: the physical-state generation changed after the gate was evaluated' USING ERRCODE = 'integrity_constraint_violation'; END IF; IF NEW.acceptance_id IS NOT NULL AND EXISTS (SELECT 1 FROM tag_print_physical_revocations WHERE acceptance_id = NEW.acceptance_id) THEN RAISE EXCEPTION 'tag_print_request_physical: the acceptance it relies on is revoked' USING ERRCODE = 'integrity_constraint_violation'; END IF; IF EXISTS (SELECT 1 FROM tag_print_physical_revocations rv JOIN tag_print_physical_confirmations rc ON rc.id = rv.confirmation_id WHERE rc.lineage_id = NEW.lineage_id) THEN RAISE EXCEPTION 'physical record refused: the confirmation lineage is revoked' USING ERRCODE = 'integrity_constraint_violation'; END IF; RETURN NEW; END $$",
    'CREATE TRIGGER tag_print_request_physical_backstop BEFORE INSERT ON tag_print_request_physical FOR EACH ROW EXECUTE FUNCTION tag_print_request_physical_backstop()',
    "CREATE OR REPLACE FUNCTION tag_print_physical_confirmations_backstop() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.kind = 'evidence_replacement' AND (EXISTS (SELECT 1 FROM tag_print_physical_revocations WHERE confirmation_id = NEW.replaces_confirmation_id) OR EXISTS (SELECT 1 FROM tag_print_physical_confirmations WHERE replaces_confirmation_id = NEW.replaces_confirmation_id) OR NOT EXISTS (SELECT 1 FROM tag_print_physical_confirmations p WHERE p.id = NEW.replaces_confirmation_id AND p.lineage_id = NEW.lineage_id AND p.f1v = NEW.f1v)) THEN RAISE EXCEPTION 'tag_print_physical_confirmations: only the unrevoked head of the same lineage and values can be replaced' USING ERRCODE = 'integrity_constraint_violation'; END IF; IF NEW.kind = 'initial' AND EXISTS (SELECT 1 FROM tag_print_physical_confirmations c WHERE c.f1v = NEW.f1v AND NOT EXISTS (SELECT 1 FROM tag_print_physical_revocations rv JOIN tag_print_physical_confirmations rc ON rc.id = rv.confirmation_id WHERE rc.lineage_id = c.lineage_id)) THEN RAISE EXCEPTION 'tag_print_physical_confirmations: an unrevoked lineage already exists for these values' USING ERRCODE = 'integrity_constraint_violation'; END IF; RETURN NEW; END $$",
    'CREATE TRIGGER tag_print_physical_confirmations_backstop BEFORE INSERT ON tag_print_physical_confirmations FOR EACH ROW EXECUTE FUNCTION tag_print_physical_confirmations_backstop()',
    "CREATE OR REPLACE FUNCTION tag_print_physical_acceptances_backstop() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF EXISTS (SELECT 1 FROM tag_print_physical_revocations rv JOIN tag_print_physical_confirmations rc ON rc.id = rv.confirmation_id WHERE rc.lineage_id = NEW.lineage_id) THEN RAISE EXCEPTION 'physical record refused: the confirmation lineage is revoked' USING ERRCODE = 'integrity_constraint_violation'; END IF; IF NOT EXISTS (SELECT 1 FROM tag_print_physical_test_runs t WHERE t.id = NEW.test_run_id AND t.kind = 'full' AND t.f2 = NEW.f2 AND t.lineage_id = NEW.lineage_id AND (t.outcome = 'passed_full' OR (t.outcome = 'passed_limited' AND NEW.scope = 'limited'))) THEN RAISE EXCEPTION 'tag_print_physical_acceptances: the test run does not qualify for this acceptance' USING ERRCODE = 'integrity_constraint_violation'; END IF; IF EXISTS (SELECT 1 FROM tag_print_physical_revocations WHERE risk_acceptance_id IN (SELECT CAST(x AS INTEGER) FROM json_array_elements_text(NEW.risk_acceptance_ids) AS x)) OR (NEW.scope = 'limited' AND NOT EXISTS (SELECT 1 FROM tag_print_owner_risk_acceptances o WHERE o.decision_ref = 'O-9' AND o.id IN (SELECT CAST(x AS INTEGER) FROM json_array_elements_text(NEW.risk_acceptance_ids) AS x))) THEN RAISE EXCEPTION 'tag_print_physical_acceptances: a referenced owner risk acceptance is revoked or missing' USING ERRCODE = 'integrity_constraint_violation'; END IF; RETURN NEW; END $$",
    'CREATE TRIGGER tag_print_physical_acceptances_backstop BEFORE INSERT ON tag_print_physical_acceptances FOR EACH ROW EXECUTE FUNCTION tag_print_physical_acceptances_backstop()',
)
RECORD_TABLES = ('tag_print_physical_confirmations', 'tag_print_physical_test_runs', 'tag_print_physical_acceptances', 'tag_print_hardware_limit_resolutions', 'tag_print_owner_risk_acceptances', 'tag_print_post_acceptance_verifications', 'tag_print_physical_revocations', 'tag_print_request_physical')
DROP_ORDER = ("tag_print_request_physical", "tag_print_post_acceptance_verifications", "tag_print_physical_revocations",
              "tag_print_physical_acceptances", "tag_print_physical_test_runs", "tag_print_physical_confirmations",
              "tag_print_owner_risk_acceptances", "tag_print_hardware_limit_resolutions", "tag_print_physical_guard")
PG_FUNCTIONS = ("tag_print_physical_guard_protect", "tag_print_request_physical_backstop",
                "tag_print_physical_confirmations_backstop", "tag_print_physical_acceptances_backstop",
                *(f"{t}_append_only" for t in RECORD_TABLES))


def upgrade() -> None:
    op.create_table('tag_print_physical_guard',
    sa.Column('id', sa.Integer(), autoincrement=False, nullable=False),
    sa.Column('state_generation', sa.BigInteger(), nullable=False),
    sa.CheckConstraint('id = 1', name=op.f('ck_tag_print_physical_guard_single_row')),
    sa.CheckConstraint('state_generation >= 0', name=op.f('ck_tag_print_physical_guard_generation_non_negative')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_tag_print_physical_guard'))
    )
    op.create_table('tag_print_hardware_limit_resolutions',
    sa.Column('limit_key', sa.String(length=32), nullable=False),
    sa.Column('resolved_value_mm', sa.Numeric(precision=8, scale=2), nullable=False),
    sa.Column('printer_model', sa.String(length=64), nullable=False),
    sa.Column('printer_serial', sa.String(length=64), nullable=False),
    sa.Column('firmware_scope_kind', sa.String(length=16), nullable=False),
    sa.Column('firmware_versions', sa.JSON(), nullable=False),
    sa.Column('statement_date', sa.Date(), nullable=False),
    sa.Column('evidence', sa.JSON(), nullable=False),
    sa.Column('acknowledgement', sa.Text(), nullable=False),
    sa.Column('approved_by_user_id', sa.Integer(), nullable=False),
    sa.Column('approved_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('guard_generation', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.CheckConstraint("firmware_scope_kind IN ('listed', 'all_firmware')", name=op.f('ck_tag_print_hardware_limit_resolutions_firmware_scope_valid')),
    sa.CheckConstraint("limit_key IN ('roll_width_max_mm', 'print_width_max_mm')", name=op.f('ck_tag_print_hardware_limit_resolutions_limit_relaxable')),
    sa.CheckConstraint('resolved_value_mm > 0', name=op.f('ck_tag_print_hardware_limit_resolutions_value_positive')),
    sa.ForeignKeyConstraint(['approved_by_user_id'], ['users.id'], name=op.f('fk_tag_print_hardware_limit_resolutions_approved_by_user_id_users')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_tag_print_hardware_limit_resolutions'))
    )
    op.create_table('tag_print_owner_risk_acceptances',
    sa.Column('decision_ref', sa.String(length=8), nullable=False),
    sa.Column('scope', sa.JSON(), nullable=False),
    sa.Column('discrepancy', sa.JSON(), nullable=False),
    sa.Column('evidence', sa.JSON(), nullable=False),
    sa.Column('rationale', sa.Text(), nullable=False),
    sa.Column('acknowledgement', sa.Text(), nullable=False),
    sa.Column('approved_by_user_id', sa.Integer(), nullable=False),
    sa.Column('approver_snapshot', sa.JSON(), nullable=False),
    sa.Column('approved_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('guard_generation', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.CheckConstraint("decision_ref IN ('O-8', 'O-9')", name=op.f('ck_tag_print_owner_risk_acceptances_decision_valid')),
    sa.ForeignKeyConstraint(['approved_by_user_id'], ['users.id'], name=op.f('fk_tag_print_owner_risk_acceptances_approved_by_user_id_users')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_tag_print_owner_risk_acceptances'))
    )
    op.create_table('tag_print_physical_confirmations',
    sa.Column('id', sa.Integer(), autoincrement=False, nullable=False),
    sa.Column('lineage_id', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=24), nullable=False),
    sa.Column('replaces_confirmation_id', sa.Integer(), nullable=True),
    sa.Column('config_version', sa.Integer(), nullable=False),
    sa.Column('config_schema', sa.Integer(), nullable=False),
    sa.Column('f1v', sa.String(length=64), nullable=False),
    sa.Column('f1e', sa.String(length=64), nullable=False),
    sa.Column('confirmed_values', sa.JSON(), nullable=False),
    sa.Column('limit_basis', sa.JSON(), nullable=False),
    sa.Column('basis', sa.String(length=16), nullable=False),
    sa.Column('decision_ref', sa.String(length=8), nullable=True),
    sa.Column('estimated_keys', sa.JSON(), nullable=False),
    sa.Column('acknowledgement', sa.Text(), nullable=False),
    sa.Column('entered_by_user_id', sa.Integer(), nullable=False),
    sa.Column('entered_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('confirmed_by_user_id', sa.Integer(), nullable=False),
    sa.Column('confirmed_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('notes', sa.String(length=500), nullable=True),
    sa.Column('guard_generation', sa.BigInteger(), nullable=False),
    sa.CheckConstraint("(basis = 'measured' AND decision_ref IS NULL) OR (basis = 'owner_baseline' AND decision_ref = 'D8')", name=op.f('ck_tag_print_physical_confirmations_basis_decision')),
    sa.CheckConstraint("(kind = 'initial' AND replaces_confirmation_id IS NULL AND lineage_id = id) OR (kind = 'evidence_replacement' AND replaces_confirmation_id IS NOT NULL)", name=op.f('ck_tag_print_physical_confirmations_kind_lineage')),
    sa.CheckConstraint('config_schema = 2', name=op.f('ck_tag_print_physical_confirmations_schema_2')),
    sa.ForeignKeyConstraint(['config_version'], ['tag_print_config_versions.version'], name=op.f('fk_tag_print_physical_confirmations_config_version_tag_print_config_versions')),
    sa.ForeignKeyConstraint(['confirmed_by_user_id'], ['users.id'], name=op.f('fk_tag_print_physical_confirmations_confirmed_by_user_id_users')),
    sa.ForeignKeyConstraint(['entered_by_user_id'], ['users.id'], name=op.f('fk_tag_print_physical_confirmations_entered_by_user_id_users')),
    sa.ForeignKeyConstraint(['replaces_confirmation_id'], ['tag_print_physical_confirmations.id'], name=op.f('fk_tag_print_physical_confirmations_replaces_confirmation_id_tag_print_physical_confirmations')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_tag_print_physical_confirmations')),
    sa.UniqueConstraint('replaces_confirmation_id', name=op.f('uq_tag_print_physical_confirmations_replaces_confirmation_id'))
    )
    op.create_index(op.f('ix_tag_print_physical_confirmations_f1e'), 'tag_print_physical_confirmations', ['f1e'], unique=False)
    op.create_index(op.f('ix_tag_print_physical_confirmations_f1v'), 'tag_print_physical_confirmations', ['f1v'], unique=False)
    op.create_index(op.f('ix_tag_print_physical_confirmations_lineage_id'), 'tag_print_physical_confirmations', ['lineage_id'], unique=False)
    op.create_table('tag_print_physical_test_runs',
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('config_version', sa.Integer(), nullable=False),
    sa.Column('f1v', sa.String(length=64), nullable=False),
    sa.Column('f2', sa.String(length=64), nullable=False),
    sa.Column('layout_sha256', sa.String(length=64), nullable=False),
    sa.Column('layout_snapshot', sa.JSON(), nullable=False),
    sa.Column('renderer_version', sa.Integer(), nullable=False),
    sa.Column('lineage_id', sa.Integer(), nullable=False),
    sa.Column('printer_serial', sa.String(length=64), nullable=True),
    sa.Column('scanner_serial', sa.String(length=64), nullable=True),
    sa.Column('environment', sa.JSON(), nullable=False),
    sa.Column('checklist', sa.JSON(), nullable=False),
    sa.Column('outcome', sa.String(length=16), nullable=False),
    sa.Column('test_request_ids', sa.JSON(), nullable=False),
    sa.Column('recorded_by_user_id', sa.Integer(), nullable=False),
    sa.Column('recorded_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('guard_generation', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.CheckConstraint("kind IN ('full', 'spot_check')", name=op.f('ck_tag_print_physical_test_runs_kind_valid')),
    sa.CheckConstraint("outcome IN ('passed_full', 'passed_limited', 'incomplete', 'failed')", name=op.f('ck_tag_print_physical_test_runs_outcome_valid')),
    sa.ForeignKeyConstraint(['config_version'], ['tag_print_config_versions.version'], name=op.f('fk_tag_print_physical_test_runs_config_version_tag_print_config_versions')),
    sa.ForeignKeyConstraint(['recorded_by_user_id'], ['users.id'], name=op.f('fk_tag_print_physical_test_runs_recorded_by_user_id_users')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_tag_print_physical_test_runs'))
    )
    op.create_index(op.f('ix_tag_print_physical_test_runs_f2'), 'tag_print_physical_test_runs', ['f2'], unique=False)
    op.create_table('tag_print_physical_acceptances',
    sa.Column('confirmation_id', sa.Integer(), nullable=False),
    sa.Column('lineage_id', sa.Integer(), nullable=False),
    sa.Column('test_run_id', sa.Integer(), nullable=False),
    sa.Column('config_version', sa.Integer(), nullable=False),
    sa.Column('f1v', sa.String(length=64), nullable=False),
    sa.Column('f2', sa.String(length=64), nullable=False),
    sa.Column('renderer_version', sa.Integer(), nullable=False),
    sa.Column('environment', sa.JSON(), nullable=False),
    sa.Column('accepted_printer_settings', sa.JSON(), nullable=False),
    sa.Column('accepted_placement', sa.JSON(), nullable=False),
    sa.Column('accepted_layout', sa.JSON(), nullable=False),
    sa.Column('accepted_config_version', sa.Integer(), nullable=False),
    sa.Column('accepted_rationale', sa.JSON(), nullable=False),
    sa.Column('tested_rationale', sa.JSON(), nullable=True),
    sa.Column('scope', sa.String(length=8), nullable=False),
    sa.Column('limitation', sa.JSON(), nullable=True),
    sa.Column('risk_acceptance_ids', sa.JSON(), nullable=False),
    sa.Column('spec_discrepancies', sa.JSON(), nullable=False),
    sa.Column('evidence', sa.JSON(), nullable=False),
    sa.Column('acknowledgement', sa.Text(), nullable=False),
    sa.Column('layout_acknowledgement', sa.Text(), nullable=False),
    sa.Column('accepted_by_user_id', sa.Integer(), nullable=False),
    sa.Column('accepted_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('guard_generation', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.CheckConstraint("scope IN ('full', 'limited')", name=op.f('ck_tag_print_physical_acceptances_scope_valid')),
    sa.ForeignKeyConstraint(['accepted_by_user_id'], ['users.id'], name=op.f('fk_tag_print_physical_acceptances_accepted_by_user_id_users')),
    sa.ForeignKeyConstraint(['config_version'], ['tag_print_config_versions.version'], name=op.f('fk_tag_print_physical_acceptances_config_version_tag_print_config_versions')),
    sa.ForeignKeyConstraint(['confirmation_id'], ['tag_print_physical_confirmations.id'], name=op.f('fk_tag_print_physical_acceptances_confirmation_id_tag_print_physical_confirmations')),
    sa.ForeignKeyConstraint(['test_run_id'], ['tag_print_physical_test_runs.id'], name=op.f('fk_tag_print_physical_acceptances_test_run_id_tag_print_physical_test_runs')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_tag_print_physical_acceptances'))
    )
    op.create_index(op.f('ix_tag_print_physical_acceptances_f2'), 'tag_print_physical_acceptances', ['f2'], unique=False)
    op.create_index(op.f('ix_tag_print_physical_acceptances_lineage_id'), 'tag_print_physical_acceptances', ['lineage_id'], unique=False)
    op.create_table('tag_print_physical_revocations',
    sa.Column('confirmation_id', sa.Integer(), nullable=True),
    sa.Column('acceptance_id', sa.Integer(), nullable=True),
    sa.Column('resolution_id', sa.Integer(), nullable=True),
    sa.Column('risk_acceptance_id', sa.Integer(), nullable=True),
    sa.Column('reason', sa.String(length=500), nullable=False),
    sa.Column('revoked_by_user_id', sa.Integer(), nullable=False),
    sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('guard_generation', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.CheckConstraint('(CASE WHEN confirmation_id IS NULL THEN 0 ELSE 1 END) + (CASE WHEN acceptance_id IS NULL THEN 0 ELSE 1 END) + (CASE WHEN resolution_id IS NULL THEN 0 ELSE 1 END) + (CASE WHEN risk_acceptance_id IS NULL THEN 0 ELSE 1 END) = 1', name=op.f('ck_tag_print_physical_revocations_exactly_one_target')),
    sa.ForeignKeyConstraint(['acceptance_id'], ['tag_print_physical_acceptances.id'], name=op.f('fk_tag_print_physical_revocations_acceptance_id_tag_print_physical_acceptances')),
    sa.ForeignKeyConstraint(['confirmation_id'], ['tag_print_physical_confirmations.id'], name=op.f('fk_tag_print_physical_revocations_confirmation_id_tag_print_physical_confirmations')),
    sa.ForeignKeyConstraint(['resolution_id'], ['tag_print_hardware_limit_resolutions.id'], name=op.f('fk_tag_print_physical_revocations_resolution_id_tag_print_hardware_limit_resolutions')),
    sa.ForeignKeyConstraint(['revoked_by_user_id'], ['users.id'], name=op.f('fk_tag_print_physical_revocations_revoked_by_user_id_users')),
    sa.ForeignKeyConstraint(['risk_acceptance_id'], ['tag_print_owner_risk_acceptances.id'], name=op.f('fk_tag_print_physical_revocations_risk_acceptance_id_tag_print_owner_risk_acceptances')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_tag_print_physical_revocations')),
    sa.UniqueConstraint('acceptance_id', name=op.f('uq_tag_print_physical_revocations_acceptance_id')),
    sa.UniqueConstraint('confirmation_id', name=op.f('uq_tag_print_physical_revocations_confirmation_id')),
    sa.UniqueConstraint('resolution_id', name=op.f('uq_tag_print_physical_revocations_resolution_id')),
    sa.UniqueConstraint('risk_acceptance_id', name=op.f('uq_tag_print_physical_revocations_risk_acceptance_id'))
    )
    op.create_table('tag_print_post_acceptance_verifications',
    sa.Column('acceptance_id', sa.Integer(), nullable=False),
    sa.Column('results', sa.JSON(), nullable=False),
    sa.Column('outcome', sa.String(length=8), nullable=False),
    sa.Column('root_cause', sa.Text(), nullable=True),
    sa.Column('recorded_by_user_id', sa.Integer(), nullable=False),
    sa.Column('recorder_snapshot', sa.JSON(), nullable=False),
    sa.Column('recorded_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('guard_generation', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.CheckConstraint("outcome IN ('passed', 'failed')", name=op.f('ck_tag_print_post_acceptance_verifications_outcome_valid')),
    sa.ForeignKeyConstraint(['acceptance_id'], ['tag_print_physical_acceptances.id'], name=op.f('fk_tag_print_post_acceptance_verifications_acceptance_id_tag_print_physical_acceptances')),
    sa.ForeignKeyConstraint(['recorded_by_user_id'], ['users.id'], name=op.f('fk_tag_print_post_acceptance_verifications_recorded_by_user_id_users')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_tag_print_post_acceptance_verifications'))
    )
    op.create_index(op.f('ix_tag_print_post_acceptance_verifications_acceptance_id'), 'tag_print_post_acceptance_verifications', ['acceptance_id'], unique=False)
    op.create_table('tag_print_request_physical',
    sa.Column('request_id', sa.Integer(), autoincrement=False, nullable=False),
    sa.Column('f1v', sa.String(length=64), nullable=False),
    sa.Column('f1e', sa.String(length=64), nullable=False),
    sa.Column('f2', sa.String(length=64), nullable=False),
    sa.Column('config_version', sa.Integer(), nullable=False),
    sa.Column('layout_sha256', sa.String(length=64), nullable=False),
    sa.Column('renderer_version', sa.Integer(), nullable=False),
    sa.Column('confirmation_id', sa.Integer(), nullable=False),
    sa.Column('lineage_id', sa.Integer(), nullable=False),
    sa.Column('acceptance_id', sa.Integer(), nullable=True),
    sa.Column('environment_run_id', sa.Integer(), nullable=True),
    sa.Column('guard_generation', sa.BigInteger(), nullable=False),
    sa.ForeignKeyConstraint(['acceptance_id'], ['tag_print_physical_acceptances.id'], name=op.f('fk_tag_print_request_physical_acceptance_id_tag_print_physical_acceptances')),
    sa.ForeignKeyConstraint(['config_version'], ['tag_print_config_versions.version'], name=op.f('fk_tag_print_request_physical_config_version_tag_print_config_versions')),
    sa.ForeignKeyConstraint(['confirmation_id'], ['tag_print_physical_confirmations.id'], name=op.f('fk_tag_print_request_physical_confirmation_id_tag_print_physical_confirmations')),
    sa.ForeignKeyConstraint(['environment_run_id'], ['tag_print_physical_test_runs.id'], name=op.f('fk_tag_print_request_physical_environment_run_id_tag_print_physical_test_runs')),
    sa.ForeignKeyConstraint(['request_id'], ['tag_print_requests.id'], name=op.f('fk_tag_print_request_physical_request_id_tag_print_requests')),
    sa.PrimaryKeyConstraint('request_id', name=op.f('pk_tag_print_request_physical'))
    )

    dialect = op.get_bind().dialect.name
    statements = {"sqlite": SQLITE_STATEMENTS, "postgresql": POSTGRESQL_STATEMENTS}.get(dialect, ())
    if dialect not in ("sqlite", "postgresql"):
        op.execute(GUARD_SEED)
    for stmt in statements:
        op.execute(stmt)


def downgrade() -> None:
    bind = op.get_bind()
    recorded = sum(bind.execute(sa.text(f"SELECT count(*) FROM {t}")).scalar() for t in RECORD_TABLES)
    if recorded:
        raise RuntimeError(
            "Downgrade refused: physical readiness records exist. Dropping these tables would destroy the "
            "P0 / P6 history and the request links. Restore a backup taken before revision b8e3d1f5a2c7 instead.")
    for table in DROP_ORDER:
        op.drop_table(table)              # indexes and triggers go with the table
    if bind.dialect.name == "postgresql":
        for fn in PG_FUNCTIONS:
            op.execute(f"DROP FUNCTION IF EXISTS {fn}()")

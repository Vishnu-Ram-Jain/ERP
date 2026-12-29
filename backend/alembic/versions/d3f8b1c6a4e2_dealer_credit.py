"""dealer_credit: 180 days, dealer credit notes, set-off (GST Phase 2, batch 2)

Owner approval 2026-12-26 (docs/proposals/GST_PHASE_2.md section 12). One new, empty table: the lines of the portal's
Electronic Credit Ledger. ``dealer_transactions`` also accepts ``adjust``, and its allocations get the side an Adjust row
settles. A dealer's credit note carries its kind, dealer and financial year (filled in from its return) and may belong to
an amended purchase instead of a return; the applications of a return can carry the GST of a note. No amount, balance or
stock record changes, and no note recorded earlier is posted.

UPGRADE STOPS, before anything changes, when the same credit note of a dealer is active on two returns.
DOWNGRADE IS REFUSED, before anything changes, once any record of this batch exists.

Revision ID: d3f8b1c6a4e2
Revises: b7d2f4a9c6e1
Create Date: 2026-12-27 10:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd3f8b1c6a4e2'
down_revision: Union[str, None] = 'b7d2f4a9c6e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ("gst_credit_ledger_entries",)
_T, _A, _N, _P = ("dealer_transactions", "dealer_transaction_allocations", "purchase_return_credit_notes",
                  "purchase_return_applications")
_NOTE_COLUMNS = ("kind", "dealer_id", "fy", "purchase_id")
_ONE_SOURCE = ("(purchase_return_id IS NULL) <> (purchase_id IS NULL) AND (kind = 'CN' OR purchase_id IS NOT NULL)")


def changed(*columns: str) -> str:
    return " OR ".join(f"CAST(OLD.{c} AS TEXT) {{ne}} CAST(NEW.{c} AS TEXT)" for c in columns)


REFUSED_UPDATES: tuple[tuple[str, str, str | None, str], ...] = (
    ("gst_credit_ledger_entries", "fixed",
     changed("entry_date", "line_no", "reference", "kind", "return_period", "cgst", "sgst", "igst", "balance_cgst", "balance_sgst",
             "balance_igst", "created_at", "created_by") + " OR (OLD.status = 'corrected' AND (" + changed("status", "reason") + "))",
     "A line of the credit ledger cannot be changed: correct it and enter it again"),
)
NO_DELETE = ("gst_credit_ledger_entries",)
LOOKUPS: tuple = ()


def statements(dialect: str, table: str, refused, lookups, no_delete) -> list[str]:
    """The triggers of one table."""
    out = []
    if dialect == "sqlite":
        for t, name, when, message in refused:
            if t == table:
                cond = f"WHEN {when.format(ne='IS NOT')} " if when else ""
                out.append(f"CREATE TRIGGER {t}_{name} BEFORE UPDATE ON {t} {cond}"
                           f"BEGIN SELECT RAISE(ABORT, '{message}'); END")
        for t, name, what, when, message in lookups:
            if t == table:
                out.append(f"CREATE TRIGGER {t}_{name} BEFORE {what} ON {t} "
                           f"BEGIN SELECT RAISE(ABORT, '{message}') WHERE {when}; END")
        if table in no_delete:
            out.append(f"CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table} "
                       f"BEGIN SELECT RAISE(ABORT, '{table} rows cannot be deleted'); END")
    elif dialect == "postgresql":
        out.append("CREATE OR REPLACE FUNCTION gst_refuse() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
                   "RAISE EXCEPTION USING MESSAGE = TG_ARGV[0], ERRCODE = 'integrity_constraint_violation'; END $$")
        for t, name, when, message in refused:
            if t == table:
                cond = f"WHEN ({when.format(ne='IS DISTINCT FROM')}) " if when else ""
                out.append(f"CREATE TRIGGER {t}_{name} BEFORE UPDATE ON {t} FOR EACH ROW {cond}"
                           f"EXECUTE FUNCTION gst_refuse('{message}')")
        for t, name, what, when, message in lookups:
            if t == table:
                out.append(f"CREATE OR REPLACE FUNCTION {t}_{name}() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
                           f"IF {when} THEN RAISE EXCEPTION USING MESSAGE = '{message}', "
                           f"ERRCODE = 'integrity_constraint_violation'; END IF; RETURN NEW; END $$")
                out.append(f"CREATE TRIGGER {t}_{name} BEFORE {what} ON {t} FOR EACH ROW EXECUTE FUNCTION {t}_{name}()")
        if table in no_delete:
            for what, each in (("DELETE", "ROW"), ("TRUNCATE", "STATEMENT")):
                out.append(f"CREATE TRIGGER {table}_no_{what.lower()} BEFORE {what} ON {table} FOR EACH {each} "
                           f"EXECUTE FUNCTION gst_refuse('{table} rows cannot be deleted')")
    return out


def _content(table: str, columns: list[str]) -> tuple:
    """Every row of a table, as text, in the order of its ids."""
    cols = ", ".join(f"CAST({c} AS TEXT)" for c in columns)
    return tuple(op.get_bind().exec_driver_sql(f"SELECT {cols} FROM {table} ORDER BY id").fetchall())


def _columns(table: str) -> list[str]:
    return [c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)]


def _same(table: str, columns: list[str], before: tuple) -> None:
    if _content(table, columns) != before:
        raise RuntimeError(f"Stopped: the records of {table} are not the same after the change. Nothing is kept: "
                           "the database is still at the revision before.")


def _held_triggers(*tables: str) -> list[str]:
    """SQLite rebuilds a table to change its rules and trips over triggers that read it. They are taken out as they are and
    put back unchanged. PostgreSQL needs none of this."""
    if op.get_bind().dialect.name != "sqlite":
        return []
    named = " OR ".join(f"sql LIKE '%{t}%'" for t in tables)
    rows = op.get_bind().exec_driver_sql(f"SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND ({named}) "
                                         "ORDER BY name").fetchall()
    for name, _ in rows:
        op.get_bind().exec_driver_sql(f"DROP TRIGGER {name}")
    return [sql for _, sql in rows]


def _refuse(what: str, found: list[str]) -> None:
    if found:
        raise RuntimeError(f"{what}\n  - " + "\n  - ".join(found))


def _direction(sql: str) -> None:
    columns = _columns(_T)
    before = _content(_T, columns)
    with op.batch_alter_table(_T, schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f(f"ck_{_T}_direction_valid"), type_="check")
        batch_op.create_check_constraint("direction_valid", sql)
    _same(_T, columns, before)


_ACTIVE_NOTE = dict(unique=True, sqlite_where=sa.text("status = 'active'"), postgresql_where=sa.text("status = 'active'"))


def upgrade() -> None:
    # The financial year of a date: April to March, "2627".
    pg = op.get_bind().dialect.name == "postgresql"
    year = "CAST(EXTRACT(YEAR FROM n.note_date) AS INTEGER)" if pg else "CAST(strftime('%Y', n.note_date) AS INTEGER)"
    month = "CAST(EXTRACT(MONTH FROM n.note_date) AS INTEGER)" if pg else "CAST(strftime('%m', n.note_date) AS INTEGER)"
    rows = op.get_bind().exec_driver_sql(
        f"SELECT n.id, n.note_no, r.dealer_id, r.return_no, n.status, CASE WHEN {month} >= 4 THEN {year} ELSE {year} - 1 END "
        "FROM purchase_return_credit_notes n JOIN purchase_returns r ON r.id = n.purchase_return_id ORDER BY n.id").fetchall()
    seen: dict[tuple, str] = {}
    twice = []
    for _, no, dealer, return_no, status, start in rows:
        key = (dealer, no.lower(), start)
        if status == "active" and key in seen:
            twice.append(f"credit note {no} on {seen[key]} and {return_no}")
        elif status == "active":
            seen[key] = return_no
    _refuse("Upgrade stopped, nothing was changed. The same credit note is entered twice; cancel one of them:", twice)

    op.create_table(
        "gst_credit_ledger_entries",
        sa.Column("entry_date", sa.Date(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("reference", sa.String(60), server_default="", nullable=False),
        sa.Column("kind", sa.String(6), nullable=False),
        sa.Column("return_period", sa.String(7), nullable=True),
        sa.Column("cgst", sa.Numeric(14, 2), server_default="0", nullable=False),
        sa.Column("sgst", sa.Numeric(14, 2), server_default="0", nullable=False),
        sa.Column("igst", sa.Numeric(14, 2), server_default="0", nullable=False),
        sa.Column("balance_cgst", sa.Numeric(14, 2), nullable=False),
        sa.Column("balance_sgst", sa.Numeric(14, 2), nullable=False),
        sa.Column("balance_igst", sa.Numeric(14, 2), nullable=False),
        sa.Column("status", sa.String(10), server_default="active", nullable=False),
        sa.Column("reason", sa.Text(), server_default="", nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=False),
        sa.CheckConstraint("kind IN ('credit', 'debit')", name=op.f("ck_gst_credit_ledger_entries_kind_valid")),
        sa.CheckConstraint("status IN ('active', 'corrected')", name=op.f("ck_gst_credit_ledger_entries_status_valid")),
        sa.CheckConstraint("cgst >= 0 AND sgst >= 0 AND igst >= 0",
                           name=op.f("ck_gst_credit_ledger_entries_amounts_not_negative")),
        sa.CheckConstraint("balance_cgst >= 0 AND balance_sgst >= 0 AND balance_igst >= 0",
                           name=op.f("ck_gst_credit_ledger_entries_balances_not_negative")),
        sa.CheckConstraint("line_no >= 1", name=op.f("ck_gst_credit_ledger_entries_line_no_positive")),
        sa.CheckConstraint("return_period IS NULL OR length(return_period) = 7",
                           name=op.f("ck_gst_credit_ledger_entries_period_length")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gst_credit_ledger_entries")),
    )
    op.create_index("ux_gst_credit_ledger_entries_line", "gst_credit_ledger_entries", ["entry_date", "line_no"], unique=True,
                    sqlite_where=sa.text("status = 'active'"), postgresql_where=sa.text("status = 'active'"))

    held = _held_triggers(_T, _A, _N, _P)
    _direction("direction IN ('pay', 'receive', 'adjust')")

    columns = _columns(_A)
    before = _content(_A, columns)
    with op.batch_alter_table(_A, schema=None) as batch_op:
        batch_op.add_column(sa.Column("side", sa.String(6), nullable=True))
        batch_op.create_check_constraint("side_valid", "side IN ('credit', 'debit')")
    _same(_A, columns, before)

    columns = _columns(_N)
    before = _content(_N, columns)
    op.add_column(_N, sa.Column("kind", sa.String(2), server_default="CN", nullable=False))
    op.add_column(_N, sa.Column("dealer_id", sa.Integer(), nullable=True))
    op.add_column(_N, sa.Column("fy", sa.String(4), nullable=True))
    op.add_column(_N, sa.Column("purchase_id", sa.Integer(), nullable=True))
    for i, _, dealer, _, _, start in rows:
        op.get_bind().execute(sa.text(f"UPDATE {_N} SET dealer_id = :d, fy = :fy WHERE id = :i"),
                              {"d": dealer, "fy": f"{start % 100:02d}{(start + 1) % 100:02d}", "i": i})
    op.drop_index("ux_purchase_return_credit_notes_active", table_name=_N)
    with op.batch_alter_table(_N, schema=None) as batch_op:
        batch_op.alter_column("purchase_return_id", existing_type=sa.Integer(), nullable=True)
        batch_op.alter_column("dealer_id", existing_type=sa.Integer(), nullable=False)
        batch_op.alter_column("fy", existing_type=sa.String(4), nullable=False)
        batch_op.create_foreign_key(batch_op.f(f"fk_{_N}_dealer_id_dealers"), "dealers", ["dealer_id"], ["id"])
        batch_op.create_foreign_key(batch_op.f(f"fk_{_N}_purchase_id_purchases"), "purchases", ["purchase_id"], ["id"])
        batch_op.create_check_constraint("kind_valid", "kind IN ('CN', 'DN')")
        batch_op.create_check_constraint("one_source", _ONE_SOURCE)
    op.create_index(f"ix_{_N}_purchase_id", _N, ["purchase_id"])
    op.create_index(f"ux_{_N}_active", _N, ["dealer_id", "kind", sa.text("lower(note_no)"), "fy"], **_ACTIVE_NOTE)
    _same(_N, columns, before)

    columns = _columns(_P)
    before = _content(_P, columns)
    with op.batch_alter_table(_P, schema=None) as batch_op:
        batch_op.add_column(sa.Column("credit_note_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(batch_op.f(f"fk_{_P}_credit_note_id_{_N}"), _N, ["credit_note_id"], ["id"])
    op.create_index(op.f(f"ix_{_P}_credit_note_id"), _P, ["credit_note_id"])
    _same(_P, columns, before)
    for sql in held:
        op.get_bind().exec_driver_sql(sql)
    for table in TABLES:
        for statement in statements("postgresql" if pg else "sqlite", table, REFUSED_UPDATES, LOOKUPS, NO_DELETE):
            op.get_bind().exec_driver_sql(statement)


def _blockers() -> list[str]:
    """What the downgrade would lose. Reads only."""
    out = []
    for what, sql in (
            ("line(s) of the Electronic Credit Ledger", "SELECT count(*) FROM gst_credit_ledger_entries"),
            ("set-off entr(ies) with a dealer", f"SELECT count(*) FROM {_T} WHERE direction = 'adjust'"),
            ("dealer note(s) for a changed price", f"SELECT count(*) FROM {_N} WHERE purchase_return_id IS NULL"),
            ("credit note(s) posted to a dealer's account", f"SELECT count(*) FROM {_P} WHERE credit_note_id IS NOT NULL"),
            ("credit note(s) in the credit register", "SELECT count(*) FROM itc_documents WHERE credit_note_id IS NOT NULL")):
        if n := op.get_bind().exec_driver_sql(sql).scalar():
            out.append(f"{n} {what}")
    return out


def downgrade() -> None:
    if blockers := _blockers():
        raise RuntimeError(
            "Downgrade refused, nothing was changed. It would lose GST records entered since the release:\n  - "
            + "\n  - ".join(blockers)
            + f"\nRestore the backup taken before revision {revision} instead (owner approval).")
    held = _held_triggers(_T, _A, _N, _P)
    columns = [c for c in _columns(_P) if c != "credit_note_id"]
    before = _content(_P, columns)
    op.drop_index(op.f(f"ix_{_P}_credit_note_id"), table_name=_P)
    with op.batch_alter_table(_P, schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f(f"fk_{_P}_credit_note_id_{_N}"), type_="foreignkey")
        batch_op.drop_column("credit_note_id")
    _same(_P, columns, before)

    columns = [c for c in _columns(_N) if c not in _NOTE_COLUMNS]
    before = _content(_N, columns)
    op.drop_index(f"ux_{_N}_active", table_name=_N)
    op.drop_index(f"ix_{_N}_purchase_id", table_name=_N)
    with op.batch_alter_table(_N, schema=None) as batch_op:
        for name in ("kind_valid", "one_source"):
            batch_op.drop_constraint(batch_op.f(f"ck_{_N}_{name}"), type_="check")
        batch_op.drop_constraint(batch_op.f(f"fk_{_N}_dealer_id_dealers"), type_="foreignkey")
        batch_op.drop_constraint(batch_op.f(f"fk_{_N}_purchase_id_purchases"), type_="foreignkey")
        for column in _NOTE_COLUMNS:
            batch_op.drop_column(column)
        batch_op.alter_column("purchase_return_id", existing_type=sa.Integer(), nullable=False)
    op.create_index(f"ux_{_N}_active", _N, ["purchase_return_id", sa.text("lower(note_no)")], **_ACTIVE_NOTE)
    _same(_N, columns, before)

    columns = [c for c in _columns(_A) if c != "side"]
    before = _content(_A, columns)
    with op.batch_alter_table(_A, schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f(f"ck_{_A}_side_valid"), type_="check")
        batch_op.drop_column("side")
    _same(_A, columns, before)
    _direction("direction IN ('pay', 'receive')")
    for sql in held:
        op.get_bind().exec_driver_sql(sql)
    for table in reversed(TABLES):
        op.drop_table(table)

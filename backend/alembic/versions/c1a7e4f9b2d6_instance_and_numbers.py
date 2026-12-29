"""instance_and_numbers: who this instance is, and one series row for every kind of number (multi-instance, migration 1)

Owner approval 2026-12-28 (database design version 2). Additive:

* ``instance_identity``: one row, written here for an existing database: Main, without a letter, Tag Numbers 1000000-1999999.
  An empty database gets its row from the setup, because it may become another instance.
* ``number_series``: the last number of every kind, branch and financial year. It starts from the highest number in use;
  cancelled documents and invoices added to an older bill count too. ``gst_document_series`` stays and is not used any more.
* ``tag_number_counter``: the range of this instance (``first_value``, ``last_value``).

Triggers refuse a change of the identity and of the range, a lower number and every deletion. No number of a record changes.

CHECKED BEFORE ANYTHING CHANGES: one branch at most, no number that cannot be read, no number twice, and the next Tag
Number inside the range of Main. Otherwise the upgrade stops and names the records.

DOWNGRADE IS REFUSED once the instance has a letter, or a number contains a letter of an instance or a branch: the version
before would repeat or misread it. Otherwise it first writes the last numbers back into ``gst_document_series``.

Revision ID: c1a7e4f9b2d6
Revises: f5b8d2a6c3e1
Create Date: 2026-12-28 14:00:00
"""
import re
import uuid
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c1a7e4f9b2d6'
down_revision: Union[str, None] = 'f5b8d2a6c3e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

FIRST, LAST, OLD_LAST = 1_000_000, 1_999_999, 9_999_999
KINDS = ("sale", "purchase", "dealer_transaction", "purchase_return", "order", "expense", "melting", "old_silver_receipt",
         "credit_note", "debit_note", "metal_invoice", "payment_voucher", "self_invoice", "stock_transfer", "cash_transfer",
         "scheme_receipt", "scheme_payout", "customer", "dealer", "employee", "coupon_lot")
GST_KINDS = {"CN": "credit_note", "DN": "debit_note", "MI": "metal_invoice", "PV": "payment_voucher", "SI": "self_invoice"}
_PARTY = r"[A-Z]{3}"
# (kind, table, column, condition, today's exact format: financial year, counter). M is the shop's own letter.
YEARLY = (
    ("sale", "sales", "bill_no", "", r"S(\d{4})-(\d{5,})"),
    ("sale", "gst_documents", "doc_no", "doc_type = 'INV'", r"S(\d{4})-(\d{5,})"),
    ("purchase", "purchases", "receipt_no", "", rf"Y(\d{{4}}){_PARTY}(\d{{4,}})"),
    ("dealer_transaction", "dealer_transactions", "txn_no", "", rf"DT(\d{{4}}){_PARTY}(\d{{4,}})"),
    ("purchase_return", "purchase_returns", "return_no", "", rf"PR(\d{{4}}){_PARTY}(\d{{4,}})"),
    ("order", "product_orders", "order_no", "", r"O(\d{4})-(\d{5,})"),
    ("expense", "expenses", "expense_no", "", r"EXP(\d{4})-(\d{5,})"),
    ("melting", "old_silver_batches", "batch_no", "kind = 'melting'", r"ML(\d{4})-(\d{4,})"),
    ("old_silver_receipt", "old_silver_batches", "batch_no", "kind <> 'melting'", r"OS(\d{4})-(\d{4,})"),
    ("scheme_receipt", "scheme_payments", "receipt_no", "", r"OWN(\d{4})CPY(\d{4,})"),
    ("scheme_payout", "scheme_disbursements", "disb_no", "", r"OWN(\d{4})DISB(\d{4,})"),
    *((kind, "gst_documents", "doc_no", f"doc_type = '{t}'", rf"{t}(\d{{4}})-(\d{{5,}})") for t, kind in GST_KINDS.items()),
)
# (kind, table, counter column): one series for all years
ONE_SERIES = (("customer", "customers", "cust_seq"), ("dealer", "dealers", "dealer_seq"), ("employee", "employees", "emp_seq"))
INSTANCE = (*(kind for kind, *_ in ONE_SERIES), "coupon_lot")


TABLES = ("instance_identity", "number_series", "tag_number_counter")


def _changed(*columns: str) -> str:
    return " OR ".join(f"CAST(OLD.{c} AS TEXT) {{ne}} CAST(NEW.{c} AS TEXT)" for c in columns)


REFUSED_UPDATES = (
    ("instance_identity", "fixed", None, "The identity of this instance cannot be changed"),
    ("number_series", "forward", "NEW.last_no < OLD.last_no OR " + _changed("kind", "branch_id", "scope", "fy"),
     "A number is never used again"),
    ("tag_number_counter", "forward", "NEW.next_value < OLD.next_value OR " + _changed("first_value", "last_value"),
     "A Tag Number is never used again, and the range of this instance cannot be changed"),
)
LOOKUPS: tuple = ()
NO_DELETE = TABLES


def _q(sql: str, **kw):
    return op.get_bind().execute(sa.text(sql), kw)


def _read(own: str) -> tuple[dict[tuple[str, str], int], list[str]]:
    """The highest counter of every series, and the numbers that are not in today's exact format or are there twice."""
    top: dict[tuple[str, str], int] = {}
    problems: list[str] = []
    for kind, table, column, where, form in YEARLY:
        seen: set[str] = set()
        form = form.replace("OWN", re.escape(own))
        for (no,) in _q(f"SELECT {column} FROM {table} WHERE {column} IS NOT NULL{f' AND {where}' if where else ''} ORDER BY id"):
            m = re.fullmatch(form, no, re.ASCII)
            if m is None:
                problems.append(f"{table}: {no!r} is not a number of today's format")
                continue
            if no in seen and table != "gst_documents":    # a changed GST document keeps its number in each revision
                problems.append(f"{table}: {no!r} is there twice")
            seen.add(no)
            top[kind, m[1]] = max(top.get((kind, m[1]), 0), int(m[2]))
    for kind, table, counter in ONE_SERIES:                # an imported code of another form has no counter
        if n := _q(f"SELECT max({counter}) FROM {table}").scalar_one():
            top[kind, "ALL"] = n
    lots = [re.fullmatch(r"CL(\d{3,})", no, re.ASCII) for (no,) in _q("SELECT lot_no FROM coupon_lots")]
    if any(lots):
        top["coupon_lot", "ALL"] = max(int(m[1]) for m in lots if m)
    return top, problems


def _refuse(what: str, problems: list[str]) -> None:
    more = f"\n  - and {len(problems) - 20} more" if len(problems) > 20 else ""
    raise RuntimeError(f"{what}\n  - " + "\n  - ".join(problems[:20]) + more)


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


def _counter(first: int | None, last: int | None) -> None:
    """``tag_number_counter`` with the range of the instance, or (None) as it was. One row, so it is made again: SQLite
    cannot change a check of an existing table."""
    row = _q("SELECT next_value, created_at, updated_at FROM tag_number_counter WHERE id = 1").one_or_none()
    op.drop_table("tag_number_counter")
    extra = () if first is None else (sa.Column("first_value", sa.Integer(), nullable=False),
                                      sa.Column("last_value", sa.Integer(), nullable=False))
    checks = [(f"next_value >= {FIRST} AND next_value <= {OLD_LAST + 1}", "next_value_range")] if first is None else [
        ("next_value >= first_value AND next_value <= last_value + 1", "next_value_range"),
        (f"first_value >= {FIRST} AND last_value > first_value AND last_value <= {OLD_LAST}", "tag_range")]
    now = sa.text("(CURRENT_TIMESTAMP)")
    op.create_table(
        "tag_number_counter",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("next_value", sa.Integer(), nullable=False),
        *extra,
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_tag_number_counter_single_row")),
        *(sa.CheckConstraint(c, name=op.f(f"ck_tag_number_counter_{n}")) for c, n in checks),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tag_number_counter")),
    )
    if row is not None:
        cols = "id, next_value, created_at, updated_at" + ("" if first is None else ", first_value, last_value")
        _q(f"INSERT INTO tag_number_counter ({cols}) VALUES (1, :n, :c, :u{'' if first is None else ', :f, :l'})",
           n=row[0], c=row[1], u=row[2], **({} if first is None else {"f": first, "l": last}))


def _all_or_nothing() -> None:
    """SQLite applies each change of a table at once unless a transaction is open; PostgreSQL always has one."""
    bind = op.get_bind()
    if bind.dialect.name == "sqlite" and not bind.connection.driver_connection.in_transaction:
        bind.exec_driver_sql("BEGIN IMMEDIATE")


def upgrade() -> None:
    _all_or_nothing()
    branches = _q("SELECT id, code FROM branches ORDER BY id").all()
    problems = [f"{len(branches)} branches: this release expects one"] if len(branches) > 1 else []
    top, unread = _read(branches[0][1] if branches else "M")
    problems += unread
    tag = _q("SELECT next_value FROM tag_number_counter WHERE id = 1").scalar_one_or_none()
    if tag is not None and tag > LAST + 1:
        problems.append(f"tag_number_counter: the next Tag Number {tag} is outside the range of Main ({FIRST}-{LAST})")
    if problems:
        _refuse("The upgrade stopped and NOTHING WAS CHANGED. These records must be looked at first:", problems)

    now = sa.text("(CURRENT_TIMESTAMP)")
    op.create_table(
        "instance_identity",
        sa.Column("instance_uid", sa.String(36), nullable=False),
        sa.Column("letter", sa.String(1), nullable=False),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("tag_first", sa.Integer(), nullable=False),
        sa.Column("tag_last", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_instance_identity_single_row")),
        sa.CheckConstraint("letter IN ('', 'B', 'C', 'D')", name=op.f("ck_instance_identity_letter_valid")),
        sa.CheckConstraint(f"tag_first >= {FIRST} AND tag_last > tag_first AND tag_last <= {OLD_LAST}",
                           name=op.f("ck_instance_identity_tag_range")),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], name=op.f("fk_instance_identity_created_by_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_instance_identity")),
        sa.UniqueConstraint("instance_uid", name=op.f("uq_instance_identity_instance_uid")),
    )
    op.create_table(
        "number_series",
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("branch_id", sa.Integer(), nullable=True),
        sa.Column("scope", sa.Integer(), nullable=False),
        sa.Column("fy", sa.String(4), nullable=False),
        sa.Column("last_no", sa.Integer(), server_default="0", nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.CheckConstraint(f"kind IN ({', '.join(repr(k) for k in KINDS)})", name=op.f("ck_number_series_kind_valid")),
        sa.CheckConstraint("(branch_id IS NULL AND scope = 0) OR (branch_id IS NOT NULL AND scope = branch_id)",
                           name=op.f("ck_number_series_scope_valid")),
        sa.CheckConstraint("last_no >= 0", name=op.f("ck_number_series_last_no_not_negative")),
        sa.ForeignKeyConstraint(["branch_id"], ["branches.id"], name=op.f("fk_number_series_branch_id_branches")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_number_series")),
        sa.UniqueConstraint("kind", "scope", "fy", name=op.f("uq_number_series_kind")),
    )
    for t, fy, n in _q("SELECT doc_type, fy, last_no FROM gst_document_series").all():
        top[GST_KINDS[t], fy] = max(top.get((GST_KINDS[t], fy), 0), n)
    for (kind, fy), n in sorted(top.items()):
        branch = None if kind in INSTANCE else branches[0][0]
        _q("INSERT INTO number_series (kind, branch_id, scope, fy, last_no) VALUES (:k, :b, :s, :f, :n)",
           k=kind, b=branch, s=branch or 0, f=fy, n=n)
    _counter(FIRST, LAST)
    if branches:
        _q("INSERT INTO instance_identity (id, instance_uid, letter, name, tag_first, tag_last) VALUES (1, :u, '', 'Main', :f, :l)",
           u=str(uuid.uuid4()), f=FIRST, l=LAST)
    else:
        _q("DELETE FROM tag_number_counter")               # the setup writes both, with the range of its instance
    for table in TABLES:
        for stmt in statements(op.get_bind().dialect.name, table, REFUSED_UPDATES, LOOKUPS, NO_DELETE):
            op.execute(stmt)


def downgrade() -> None:
    _all_or_nothing()
    branches = _q("SELECT id, code FROM branches ORDER BY id").all()
    letter = _q("SELECT letter FROM instance_identity WHERE id = 1").scalar_one_or_none()
    problems = [f"this instance has the letter {letter}"] if letter else []
    if len(branches) > 1:
        problems.append(f"{len(branches)} branches")
    problems += _read(branches[0][1] if branches else "M")[1]
    if problems:
        _refuse(f"Downgrade refused, nothing was changed. The version before cannot work with these records. Correct the problem "
                f"with a newer version, or restore the backup taken before revision {revision} (owner approval):", problems)
    back = {kind: t for t, kind in GST_KINDS.items()}
    for kind, fy, n in _q("SELECT kind, fy, last_no FROM number_series WHERE last_no > 0").all():
        if kind not in back:
            continue
        old = _q("SELECT last_no FROM gst_document_series WHERE doc_type = :t AND fy = :f", t=back[kind], f=fy).scalar_one_or_none()
        if old is None:
            _q("INSERT INTO gst_document_series (doc_type, fy, last_no) VALUES (:t, :f, :n)", t=back[kind], f=fy, n=n)
        elif old < n:
            _q("UPDATE gst_document_series SET last_no = :n WHERE doc_type = :t AND fy = :f", t=back[kind], f=fy, n=n)
    if op.get_bind().dialect.name == "sqlite":             # dropping a table deletes its rows first
        for table in TABLES:
            op.execute(f"DROP TRIGGER {table}_no_delete")
    _counter(None, None)
    if _q("SELECT count(*) FROM tag_number_counter").scalar_one() == 0:
        _q("INSERT INTO tag_number_counter (id, next_value) VALUES (1, :n)", n=FIRST)
    op.drop_table("number_series")
    op.drop_table("instance_identity")

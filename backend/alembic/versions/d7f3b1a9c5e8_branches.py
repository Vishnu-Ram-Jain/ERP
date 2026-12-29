"""branches: where a person may work, and the branch of every payment and record (multi-branch, migration 2)

Owner approval 2026-12-28 (database design version 2). Additive:

* ``branches``: number code (01 for the present branch), address, phone, opening and closing day, days until the alert for
  goods on the way.
* ``employee_branches``: the branches of an employee. Every employee starts with the branches written on their page.
* ``branch_id`` on the nine money tables, both ledgers, the event tables, GST documents, metal stock and old silver: the
  branch where it really happened. Triggers refuse a later change. Every present record gets the one present branch.
* ``product_orders``: who delivered, and who holds a customer's repair item. ``coupon_lots.all_branches`` (yes for present
  lots). ``print_settings``: own settings of a branch beside the shop's. ``sales.branch_print``: name and address as printed.
* An index on branch and date for the tables that already have a branch.

No amount, number or date of a record changes. SQLite cannot add a compulsory link to a table, so each table is made again
from its own definition, with every row, check, index and trigger as they were.

CHECKED BEFORE ANYTHING CHANGES: one branch at most. DOWNGRADE IS REFUSED once a second branch exists, a coupon lot is
limited, a branch has its own print settings or address, or a bill was printed with the branch's own address.

Revision ID: d7f3b1a9c5e8
Revises: c1a7e4f9b2d6
Create Date: 2026-12-28 16:00:00
"""
from typing import NamedTuple, Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd7f3b1a9c5e8'
down_revision: Union[str, None] = 'c1a7e4f9b2d6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


class Col(NamedTuple):
    name: str
    type: str                     # the same words on SQLite and PostgreSQL
    empty: bool = False           # may be empty
    default: str | None = None    # stays as the default of the column
    value: str | None = None      # what the present rows get; {branch} is the present branch


HERE = "{branch}"
BRANCH = Col("branch_id", "INTEGER", value=HERE)
_TEXT = "''"
MONEY = ("sale_payments", "product_order_payments", "dealer_transactions", "scheme_payments", "scheme_disbursement_entries",
         "purchase_payments", "product_order_acquisition_payments", "expense_payments", "gst_payments")
# table: the date of its index on branch and date
DONE_AT = {"dealer_ledger_entries": "entry_date", "customer_ledger_entries": "entry_date", "sale_events": "event_date",
           "product_order_events": "event_date", "scheme_events": "event_date", "scheme_gift_issues": "issue_date",
           "product_order_acquisitions": "acquired_on", "gst_documents": "document_date", "shop_metal_movements": "movement_date"}
INDEX_ONLY = {"sales": "bill_date", "purchases": "transaction_date", "products": "inward_date", "expenses": "expense_date",
              "purchase_returns": "return_date", "product_orders": "order_date", "scheme_chits": "enrol_date",
              "old_silver_batches": "batch_date"}
COLUMNS: dict[str, tuple[Col, ...]] = {
    **{t: (BRANCH,) for t in (*MONEY, *DONE_AT, "old_silver_items", "shop_metal_stock")},
    "branches": (
        Col("number_code", "VARCHAR(2)", value="'01'"), Col("address_line1", "VARCHAR(200)", default=_TEXT),
        Col("address_line2", "VARCHAR(200)", default=_TEXT), Col("city", "VARCHAR(80)", default=_TEXT),
        Col("state", "VARCHAR(60)", default=_TEXT), Col("state_code", "VARCHAR(2)", default=_TEXT),
        Col("pincode", "VARCHAR(10)", default=_TEXT), Col("phone", "VARCHAR(20)", default=_TEXT),
        Col("email", "VARCHAR(120)", default=_TEXT), Col("opened_on", "DATE", empty=True), Col("closed_on", "DATE", empty=True),
        Col("transit_alert_days", "INTEGER", default="2")),
    "product_orders": (
        Col("delivery_branch_id", "INTEGER", empty=True, value="CASE WHEN status = 'delivered' THEN {branch} END"),
        Col("item_branch_id", "INTEGER", empty=True, value="CASE WHEN order_type = 'repair' THEN {branch} END")),
    "coupon_lots": (Col("all_branches", "BOOLEAN", default="{true}"),),
    "print_settings": (Col("branch_id", "INTEGER", empty=True), Col("scope", "INTEGER", default="0")),
    "sales": (Col("branch_print", "JSON", empty=True),),
    "audit_logs": (Col("branch_id", "INTEGER", empty=True, value=HERE),),
}
_OLD_PRINT = "CONSTRAINT uq_print_settings_document_type UNIQUE (document_type)"
CONSTRAINTS: dict[str, tuple[str, ...]] = {
    "branches": ("CONSTRAINT uq_branches_number_code UNIQUE (number_code)",
                 "CONSTRAINT ck_branches_transit_alert_days_valid CHECK (transit_alert_days BETWEEN 1 AND 60)"),
    "shop_metal_stock": ("CONSTRAINT uq_shop_metal_stock_branch_id UNIQUE (branch_id)",),
    "print_settings": ("CONSTRAINT uq_print_settings_document_type_scope UNIQUE (document_type, scope)",
                       "CONSTRAINT ck_print_settings_scope_valid CHECK ((branch_id IS NULL AND scope = 0) OR "
                       "(branch_id IS NOT NULL AND scope = branch_id))"),
}
INDEXES = {**{t: ("branch_id", day) for t, day in {**DONE_AT, **INDEX_ONLY}.items()},
           "old_silver_items": ("branch_id", "status"), "audit_logs": ("branch_id",)}


def _links(table: str) -> tuple[str, ...]:
    return (*(f"CONSTRAINT fk_{table}_{c.name}_branches FOREIGN KEY({c.name}) REFERENCES branches (id)"
              for c in COLUMNS[table] if c.name.endswith("branch_id")), *CONSTRAINTS.get(table, ()))


FIXED = (*MONEY, *DONE_AT)
REFUSED_UPDATES = tuple((t, "branch_fixed", "CAST(OLD.branch_id AS TEXT) {ne} CAST(NEW.branch_id AS TEXT)",
                         "The branch of a saved record cannot be changed") for t in FIXED)
LOOKUPS: tuple = ()
NO_DELETE: tuple = ()
TABLES = FIXED


def _q(sql: str, **kw):
    return op.get_bind().execute(sa.text(sql), kw)


def _exec(sql: str) -> None:
    op.get_bind().exec_driver_sql(sql)


def _sqlite() -> bool:
    return op.get_bind().dialect.name == "sqlite"


def statements(dialect: str, table: str, refused, lookups, no_delete) -> list[str]:
    """The triggers of one table."""
    out = []
    if dialect == "sqlite":
        for t, name, when, message in refused:
            if t == table:
                out.append(f"CREATE TRIGGER {t}_{name} BEFORE UPDATE ON {t} WHEN {when.format(ne='IS NOT')} "
                           f"BEGIN SELECT RAISE(ABORT, '{message}'); END")
    elif dialect == "postgresql":
        out.append("CREATE OR REPLACE FUNCTION gst_refuse() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
                   "RAISE EXCEPTION USING MESSAGE = TG_ARGV[0], ERRCODE = 'integrity_constraint_violation'; END $$")
        for t, name, when, message in refused:
            if t == table:
                out.append(f"CREATE TRIGGER {t}_{name} BEFORE UPDATE ON {t} FOR EACH ROW "
                           f"WHEN ({when.format(ne='IS DISTINCT FROM')}) EXECUTE FUNCTION gst_refuse('{message}')")
    return out


def _definition(table: str, c: Col) -> str:
    default = "" if c.default is None else f" DEFAULT {c.default.format(true='1' if _sqlite() else 'true')}"
    return f"{c.name} {c.type}{default}{'' if c.empty else ' NOT NULL'}"


def _rebuild(table: str, change, copied: dict[str, str]) -> None:
    """SQLite: the table again, from its own text after ``change``. ``copied``: column -> what its rows get."""
    sql = _q("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = :t", t=table).scalar_one()
    indexes = [s for (s,) in _q("SELECT sql FROM sqlite_master WHERE type = 'index' AND tbl_name = :t AND sql IS NOT NULL "
                                "ORDER BY rowid", t=table)]
    before = _q(f"SELECT count(*) FROM {table}").scalar_one()
    head, body = sql.split("(", 1)
    _exec(f"CREATE TABLE _new_{table} ({change(body)}")
    _exec(f"INSERT INTO _new_{table} ({', '.join(copied)}) SELECT {', '.join(copied.values())} FROM {table} ORDER BY rowid")
    if _q(f"SELECT count(*) FROM _new_{table}").scalar_one() != before:
        raise RuntimeError(f"{table}: not every row was copied")
    _exec(f"DROP TABLE {table}")
    _exec(f"ALTER TABLE _new_{table} RENAME TO {table}")
    for s in indexes:
        _exec(s)


def _swap(body: str, old: str, new: str) -> str:
    if body.count(old) != 1:
        raise RuntimeError(f"Unexpected table definition: {old!r} is there {body.count(old)} times")
    return body.replace(old, new)


def _sqlite_triggers() -> list[str]:
    """Take every trigger away while tables are made again (a rename checks them all) and return them."""
    found = _q("SELECT name, sql FROM sqlite_master WHERE type = 'trigger' ORDER BY rowid").all()
    for name, _ in found:
        _exec(f"DROP TRIGGER {name}")
    return [sql for _, sql in found]


def _added(table: str) -> tuple[str, str]:
    """What the new columns and rules are in the text of a SQLite table: at the beginning, and at the end."""
    return ("".join(f"\n\t{_definition(table, c)}, " for c in COLUMNS[table]),
            "".join(f", \n\t{rule}" for rule in _links(table)))


def _names(table: str) -> list[str]:
    return [c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)]


def _add(table: str, branch: int | None) -> None:
    here = "NULL" if branch is None else str(branch)
    value = {c.name: c.value.format(branch=here) for c in COLUMNS[table] if c.value}
    if _sqlite():
        first, last = _added(table)

        def change(body: str) -> str:
            if table == "print_settings":
                body = _swap(body, f", \n\t{_OLD_PRINT}", "")
            end = body.rindex("\n)")
            return first + body[:end] + last + body[end:]
        _rebuild(table, change, {**{c: c for c in _names(table)}, **value})
        return
    if table == "print_settings":
        _exec("ALTER TABLE print_settings DROP CONSTRAINT uq_print_settings_document_type")
    for c in COLUMNS[table]:
        # A constant default fills the present rows without an UPDATE, which the protection of issued documents refuses.
        fill = c.name in value and not c.empty and branch is not None
        _exec(f"ALTER TABLE {table} ADD COLUMN {_definition(table, c._replace(default=value[c.name]) if fill else c)}")
        if fill:
            _exec(f"ALTER TABLE {table} ALTER COLUMN {c.name} DROP DEFAULT")
        elif c.name in value and branch is not None:
            _exec(f"UPDATE {table} SET {c.name} = {value[c.name]}")
    for rule in _links(table):
        _exec(f"ALTER TABLE {table} ADD {rule}")


def _drop(table: str) -> None:
    if _sqlite():
        first, last = _added(table)

        def change(body: str) -> str:
            for added in filter(None, (first, last)):
                body = _swap(body, added, "")
            return body[:body.rindex("\n)")] + f", \n\t{_OLD_PRINT}\n)" if table == "print_settings" else body
        gone = {c.name for c in COLUMNS[table]}
        _rebuild(table, change, {c: c for c in _names(table) if c not in gone})
        return
    for c in COLUMNS[table]:
        _exec(f"ALTER TABLE {table} DROP COLUMN {c.name}")          # with its links, rules and indexes
    if table == "print_settings":
        _exec(f"ALTER TABLE print_settings ADD {_OLD_PRINT}")


def _refuse(what: str, problems: list[str]) -> None:
    raise RuntimeError(f"{what}\n  - " + "\n  - ".join(problems))


def _all_or_nothing() -> None:
    """SQLite applies each change of a table at once unless a transaction is open; PostgreSQL always has one."""
    bind = op.get_bind()
    if bind.dialect.name == "sqlite" and not bind.connection.driver_connection.in_transaction:
        bind.exec_driver_sql("BEGIN IMMEDIATE")


def upgrade() -> None:
    _all_or_nothing()
    found = [b for (b,) in _q("SELECT id FROM branches ORDER BY id")]
    if len(found) > 1:
        _refuse("The upgrade stopped and NOTHING WAS CHANGED. These records must be looked at first:",
                [f"{len(found)} branches: this release expects one"])
    branch = found[0] if found else None
    if branch is None:                                              # an empty database: the setup makes the row of its branch
        _q("DELETE FROM shop_metal_stock")
    triggers = _sqlite_triggers() if _sqlite() else []
    for table in COLUMNS:
        _add(table, branch)
    for table, columns in INDEXES.items():
        op.create_index(f"ix_{table}_{'_'.join(columns)}", table, list(columns))
    now = sa.text("(CURRENT_TIMESTAMP)")
    op.create_table(
        "employee_branches",
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("branch_id", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=False),
        sa.Column("updated_by", sa.Integer(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"], name=op.f("fk_employee_branches_employee_id_employees")),
        sa.ForeignKeyConstraint(["branch_id"], ["branches.id"], name=op.f("fk_employee_branches_branch_id_branches")),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], name=op.f("fk_employee_branches_created_by_users")),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], name=op.f("fk_employee_branches_updated_by_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_employee_branches")),
        sa.UniqueConstraint("employee_id", "branch_id", name="uq_employee_branches_employee_branch"),
    )
    op.create_index(op.f("ix_employee_branches_branch_id"), "employee_branches", ["branch_id"])
    if (user := _q("SELECT min(id) FROM users").scalar_one()) is not None and branch is not None:
        _q("INSERT INTO employee_branches (employee_id, branch_id, created_by, updated_by) "
           "SELECT id, :b, :u, :u FROM employees ORDER BY id", b=branch, u=user)
    for sql in triggers:
        _exec(sql)
    for table in TABLES:
        for stmt in statements(op.get_bind().dialect.name, table, REFUSED_UPDATES, LOOKUPS, NO_DELETE):
            _exec(stmt)


def downgrade() -> None:
    _all_or_nothing()
    problems = [text.format(n=n) for sql, text in (
        ("SELECT count(*) FROM branches", "{n} branches"),
        ("SELECT count(*) FROM coupon_lots WHERE NOT all_branches", "{n} coupon lot(s) limited to a branch"),
        ("SELECT count(*) FROM print_settings WHERE scope <> 0", "{n} print settings of a branch"),
        ("SELECT count(*) FROM branches WHERE address_line1 <> '' OR phone <> ''", "{n} branch(es) with an own address or phone"),
        ("SELECT count(*) FROM sales WHERE branch_print IS NOT NULL", "{n} bill(s) with the branch's own address"),
    ) if (n := _q(sql).scalar_one()) > (1 if text == "{n} branches" else 0)]
    if problems:
        _refuse(f"Downgrade refused, nothing was changed. The version before cannot work with these records. Correct the problem "
                f"with a newer version, or restore the backup taken before revision {revision} (owner approval):", problems)
    for table in TABLES:
        _exec(f"DROP TRIGGER {table}_branch_fixed" + ("" if _sqlite() else f" ON {table}"))
    triggers = _sqlite_triggers() if _sqlite() else []
    op.drop_table("employee_branches")
    for table, columns in INDEXES.items():
        op.drop_index(f"ix_{table}_{'_'.join(columns)}", table_name=table)
    for table in reversed(COLUMNS):
        _drop(table)
    if _q("SELECT count(*) FROM shop_metal_stock").scalar_one() == 0 and _q("SELECT count(*) FROM branches").scalar_one() == 0:
        _q("INSERT INTO shop_metal_stock (id, activated_at, balance, updated_at) VALUES (1, CURRENT_TIMESTAMP, 0, CURRENT_TIMESTAMP)")
    for sql in triggers:
        _exec(sql)

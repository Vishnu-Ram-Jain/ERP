"""Receipt No format Y + FY + dealer code + counter; renumber existing receipts (ERP-DEV-006)

Owner decision 2026-12-09: Receipt No = ``Y`` + Indian financial year + the first three
letters of the dealer's Short Code + one shop-wide running counter per financial year,
e.g. ``Y2627AMA0001`` (rules: ``app/modules/purchases/receipts.py``). Every database is
renumbered.

Upgrade
-------
1. Adds ``purchases.original_receipt_no`` (nullable, indexed): the number a purchase held
   before. It is the auditable old -> new mapping, and keeps the old number searchable.
2. Renumbers every purchase that holds a Receipt No not already in the new format
   (posted and cancelled purchases alike: a cancelled number is never reused):
   * financial year: of the Transaction Date (as when the number was issued); when there is
     none, the four digits of the old number, else the creation date;
   * order within a financial year: posting time, then purchase id (deterministic; the
     order in which the old numbers were issued). Counters continue after any number
     already in the new format in that year;
   * dealer code: the purchase's dealer's Short Code (``XXX`` without a dealer).
3. Updates every copy of the number, old -> new:
   * ``dealer_ledger_entries.source_ref`` of the purchase's entries (reference only; the
     values of the append-only ledger are not touched);
   * ``purchase_change_logs.receipt_no``, and the number inside ``old_value`` /
     ``new_value`` (e.g. "posted (M2627RMO0001)") of the purchase's history;
   * ``products.receipt_number`` (tagged and non-tag inventory holding the number);
   * ``inventory_tag_requests.receipt_no``.
   Not changed: tag numbers (they never contain the Receipt No), audit_logs (a record of
   the past: an ``renumber_receipt`` audit row per purchase is added instead), and the
   cached responses of completed tagging requests.

Downgrade restores every old number from ``original_receipt_no`` (the same copies,
new -> old), records a ``renumber_receipt_reverted`` audit row, and drops the column.
Receipts issued in the new format after the upgrade keep their numbers.

Revision ID: f6d2b8e4a7c1
Revises: e5c1a7d3f9b2
Create Date: 2026-12-09 15:00:00
"""
import datetime as dt
import re
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f6d2b8e4a7c1"
down_revision: Union[str, None] = "e5c1a7d3f9b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# A frozen copy of the rules in app/modules/purchases/receipts.py (a migration must not
# change when the application code does).
_NEW = re.compile(r"^Y(\d{4})([A-Z]{3})(\d{4,})$")
_OLD_FY = re.compile(r"^[A-Za-z]*(\d{4})")

_audit = sa.table(
    "audit_logs",
    sa.column("actor_user_id", sa.Integer), sa.column("action", sa.String),
    sa.column("entity_type", sa.String), sa.column("entity_id", sa.Integer),
    sa.column("before", sa.JSON), sa.column("after", sa.JSON),
)


def _fy(day: dt.date) -> str:
    start = day.year if day.month >= 4 else day.year - 1
    return f"{start % 100:02d}{(start + 1) % 100:02d}"


def _code(short_code: str | None) -> str:
    letters = "".join(ch for ch in (short_code or "").upper() if "A" <= ch <= "Z")
    return letters[:3].ljust(3, "X")


def _date(value) -> dt.date | None:
    if value is None or value == "":
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    return dt.date.fromisoformat(str(value)[:10])


def _year_of(row) -> str:
    day = _date(row.transaction_date)
    if day is not None:
        return _fy(day)
    m = _OLD_FY.match(row.receipt_no or "")
    if m:
        return m.group(1)
    return _fy(_date(row.created_at) or dt.date.today())


def _copy(bind, purchase_id: int, old: str, new: str) -> None:
    """Every copy of a purchase's Receipt No: old -> new."""
    bind.execute(sa.text(
        "UPDATE dealer_ledger_entries SET source_ref = :new "
        "WHERE source_type = 'purchase' AND source_id = :pid AND source_ref = :old"),
        {"new": new, "old": old, "pid": purchase_id})
    bind.execute(sa.text(
        "UPDATE purchase_change_logs SET receipt_no = :new WHERE purchase_id = :pid AND receipt_no = :old"),
        {"new": new, "old": old, "pid": purchase_id})
    logs = bind.execute(sa.text(
        "SELECT id, old_value, new_value FROM purchase_change_logs WHERE purchase_id = :pid "
        "AND (old_value LIKE :like OR new_value LIKE :like)"),
        {"pid": purchase_id, "like": f"%{old}%"}).all()
    for log in logs:
        bind.execute(sa.text("UPDATE purchase_change_logs SET old_value = :o, new_value = :n WHERE id = :i"),
                     {"o": (log.old_value or "").replace(old, new), "n": (log.new_value or "").replace(old, new),
                      "i": log.id})
    bind.execute(sa.text(
        "UPDATE products SET receipt_number = :new WHERE lower(trim(receipt_number)) = lower(:old)"),
        {"new": new, "old": old})
    bind.execute(sa.text(
        "UPDATE inventory_tag_requests SET receipt_no = :new WHERE lower(trim(receipt_no)) = lower(:old)"),
        {"new": new, "old": old})


def upgrade() -> None:
    with op.batch_alter_table("purchases", schema=None) as batch_op:
        batch_op.add_column(sa.Column("original_receipt_no", sa.String(length=40), nullable=True))
        batch_op.create_index("ix_purchases_original_receipt_no", ["original_receipt_no"], unique=False)

    bind = op.get_bind()
    rows = bind.execute(sa.text(
        "SELECT p.id, p.receipt_no, p.transaction_date, p.posted_at, p.created_at, d.short_code "
        "FROM purchases p LEFT JOIN dealers d ON d.id = p.dealer_id "
        "WHERE p.receipt_no IS NOT NULL AND p.receipt_no <> ''")).all()

    taken: dict[str, int] = {}          # financial year -> highest counter in the new format
    todo: dict[str, list] = {}
    for r in rows:
        m = _NEW.match(r.receipt_no)
        if m:
            taken[m.group(1)] = max(taken.get(m.group(1), 0), int(m.group(3)))
        else:
            todo.setdefault(_year_of(r), []).append(r)

    issued: set[str] = {r.receipt_no for r in rows}
    for year in sorted(todo):
        counter = taken.get(year, 0)
        for r in sorted(todo[year], key=lambda x: (str(x.posted_at or x.created_at or ""), x.id)):
            counter += 1
            new = f"Y{year}{_code(r.short_code)}{counter:04d}"
            if new in issued:
                raise RuntimeError(f"Receipt No {new} would be issued twice (purchase {r.id}); nothing changed")
            issued.add(new)
            bind.execute(sa.text(
                "UPDATE purchases SET receipt_no = :new, original_receipt_no = :old WHERE id = :pid"),
                {"new": new, "old": r.receipt_no, "pid": r.id})
            _copy(bind, r.id, r.receipt_no, new)
            bind.execute(_audit.insert().values(
                actor_user_id=None, action="renumber_receipt", entity_type="purchase", entity_id=r.id,
                before={"receipt_no": r.receipt_no},
                after={"receipt_no": new, "migration": revision, "rule": "ERP-DEV-006"}))


def downgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(sa.text(
        "SELECT id, receipt_no, original_receipt_no FROM purchases "
        "WHERE original_receipt_no IS NOT NULL AND original_receipt_no <> ''")).all()
    for r in rows:
        bind.execute(sa.text(
            "UPDATE purchases SET receipt_no = :old, original_receipt_no = NULL WHERE id = :pid"),
            {"old": r.original_receipt_no, "pid": r.id})
        _copy(bind, r.id, r.receipt_no, r.original_receipt_no)
        bind.execute(_audit.insert().values(
            actor_user_id=None, action="renumber_receipt_reverted", entity_type="purchase", entity_id=r.id,
            before={"receipt_no": r.receipt_no},
            after={"receipt_no": r.original_receipt_no, "migration": revision, "rule": "ERP-DEV-006"}))
    with op.batch_alter_table("purchases", schema=None) as batch_op:
        batch_op.drop_index("ix_purchases_original_receipt_no")
        batch_op.drop_column("original_receipt_no")

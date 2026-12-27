"""one_hsn_list: every goods code once in the HSN list, and one active row per code (GST settings simplification)

Owner approval 2026-12-27. Settings → GST → Codes and rates and Products → HSN Codes become one list:

* ``hsn_codes`` gets a row for each goods code that so far is only in ``gst_rates``. Each is written to the audit log.
* a unique index allows one active, not deleted row per code. Two such rows stop the upgrade before anything changes.

No table or column is added and no existing row is changed: no code of a category, purchase or bill. The columns
``hsn_type``, ``product_type_id``, ``tax_id`` and ``tax_pct`` stay as they are; the application no longer reads them.

DOWNGRADE takes the index and the added rows away again. IT IS REFUSED, before anything changes, once one of those rows is in
use, a code was corrected, or the GST register was switched off: the version before does not know these records.

Revision ID: f5b8d2a6c3e1
Revises: e4a7c1d9f2b8
Create Date: 2026-12-27 23:30:00
"""
import datetime as dt
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f5b8d2a6c3e1'
down_revision: Union[str, None] = 'e4a7c1d9f2b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ACTION_UP, ACTION_DOWN = f"migration:{revision}", f"migration:{revision}:down"
INDEX = "ux_hsn_codes_code"

_audit = sa.table("audit_logs", sa.column("id", sa.Integer), sa.column("action", sa.String), sa.column("entity_type", sa.String),
                  sa.column("entity_id", sa.Integer), sa.column("before", sa.JSON), sa.column("after", sa.JSON))
_codes = sa.table("hsn_codes", sa.column("id", sa.Integer), sa.column("hsn_name", sa.String), sa.column("hsn_code", sa.String),
                  sa.column("hsn_type", sa.String), sa.column("tax_pct", sa.Numeric), sa.column("is_active", sa.Boolean),
                  sa.column("is_deleted", sa.Boolean))


def _q(sql: str, **kw):
    return op.get_bind().execute(sa.text(sql), kw)


def _row(row_id: int) -> dict | None:
    r = _q("SELECT * FROM hsn_codes WHERE id = :i", i=row_id).mappings().one_or_none()
    return None if r is None else {k: v if v is None or isinstance(v, (bool, int, float, str)) else str(v) for k, v in r.items()}


def _record(action: str, row_id: int, before: dict | None, after: dict | None) -> None:
    op.get_bind().execute(_audit.insert().values(action=action, entity_type="hsn_codes", entity_id=row_id, before=before, after=after))


def upgrade() -> None:
    twice = _q("SELECT hsn_code, count(*) FROM hsn_codes WHERE is_active AND NOT is_deleted GROUP BY hsn_code HAVING count(*) > 1 "
               "ORDER BY hsn_code").all()
    if twice:
        raise RuntimeError("The HSN list has a code more than once, so NOTHING WAS CHANGED:\n  - " + "\n  - ".join(
            f"{code}: {n} active rows" for code, n in twice) + "\nSwitch the extra rows off in Products → HSN Codes first.")
    today = dt.date.today().isoformat()
    missing: dict[str, tuple] = {}
    for code, name, rate, _ in _q(                                  # the rate of today, otherwise the latest one
            "SELECT code, description, rate, CASE WHEN CAST(valid_from AS TEXT) <= :d THEN 1 ELSE 0 END AS begun FROM gst_rates r "
            "WHERE kind = 'HSN' AND NOT EXISTS (SELECT 1 FROM hsn_codes h WHERE h.hsn_code = r.code AND NOT h.is_deleted) "
            "ORDER BY code, begun, valid_from, variant DESC", d=today).all():
        missing[code] = (name, rate)
    for code, (name, rate) in missing.items():
        op.get_bind().execute(_codes.insert().values(hsn_name=name[:150], hsn_code=code, hsn_type="Issue", tax_pct=rate, is_active=True,
                                                     is_deleted=False))
        row_id = _q("SELECT id FROM hsn_codes WHERE hsn_code = :c AND NOT is_deleted", c=code).scalar_one()
        _record(ACTION_UP, row_id, None, _row(row_id))
    op.create_index(INDEX, "hsn_codes", ["hsn_code"], unique=True, sqlite_where=sa.text("is_active AND NOT is_deleted"),
                    postgresql_where=sa.text("is_active AND NOT is_deleted"))


def _added() -> list[tuple[int, dict]]:
    """The rows this revision added and that are still there, as they were added."""
    out: dict[int, dict | None] = {}
    for i, action, after in op.get_bind().execute(sa.select(_audit.c.entity_id, _audit.c.action, _audit.c.after).where(
            _audit.c.entity_type == "hsn_codes", _audit.c.action.in_((ACTION_UP, ACTION_DOWN))).order_by(_audit.c.id)):
        out[i] = after if action == ACTION_UP else None
    return [(i, a) for i, a in out.items() if a is not None]


def downgrade() -> None:
    added, used = _added(), []
    for i, before in added:
        n = sum(_q(f"SELECT count(*) FROM {t} WHERE hsn_id = :i", i=i).scalar_one() for t in ("product_categories", "purchase_items"))
        if n:
            used.append(f"{before['hsn_code']}: {n} category or purchase record(s) have it")
        elif _row(i) != before:
            used.append(f"{before['hsn_code']}: its row in the HSN list was changed")
    if n := _q("SELECT count(*) FROM audit_logs WHERE entity_type = 'hsn_code' AND action = 'correct'").scalar_one():
        used.append(f"{n} correction(s) of an HSN code")
    if n := _q("SELECT count(*) FROM gst_options WHERE option_key = 'register' AND value LIKE 'off@%'").scalar_one():
        used.append("the GST register was switched off after it had started")
    if used:
        raise RuntimeError("Downgrade refused, nothing was changed. The version before cannot work with records made since the "
                           "release:\n  - " + "\n  - ".join(used)
                           + f"\nRestore the backup taken before revision {revision} instead (owner approval).")
    op.drop_index(INDEX, table_name="hsn_codes")
    for i, before in added:
        _q("DELETE FROM hsn_codes WHERE id = :i", i=i)
        _record(ACTION_DOWN, i, before, None)

"""gst_late_fee: highest late fee by turnover and for a nil return (GST final enhancements)

Owner approval 2026-12-27. ``gst_options`` accepts four more setting names; nothing else changes. No table or column is added,
no existing row is read into the new rule or changed, and none is created.

DOWNGRADE IS REFUSED, before anything changes, once one of the new settings is saved.

Revision ID: e4a7c1d9f2b8
Revises: c8d2f5a1e7b4
Create Date: 2026-12-27 21:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e4a7c1d9f2b8'
down_revision: Union[str, None] = 'c8d2f5a1e7b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_O, _RULE = "gst_options", "ck_gst_options_option_key_valid"
_OLD_KEYS = ("register", "metal_two_supply", "reverse_charge", "job_work", "cash_limit", "metal_invoice_hsn", "rcm_rent",
             "rcm_transport", "rcm_advocate", "rcm_security", "match_tolerance", "annual_return", "interest_method",
             "reversal_interest", "note_table", "late_interest", "late_fee_day", "late_fee_nil_day", "late_fee_cap")
_NEW_KEYS = ("turnover_band", "late_fee_cap_nil", "late_fee_cap_small", "late_fee_cap_medium")


def _keys(keys: tuple[str, ...]) -> str:
    return "option_key IN (" + ", ".join(f"'{k}'" for k in keys) + ")"


def _content() -> tuple:
    """Every row of the table, as text, in the order of its ids."""
    cols = ", ".join(f"CAST({c['name']} AS TEXT)" for c in sa.inspect(op.get_bind()).get_columns(_O))
    return tuple(op.get_bind().exec_driver_sql(f"SELECT {cols} FROM {_O} ORDER BY id").fetchall())


def _accept(keys: tuple[str, ...]) -> None:
    before = _content()
    with op.batch_alter_table(_O, schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f(_RULE), type_="check")
        batch_op.create_check_constraint("option_key_valid", _keys(keys))
    if _content() != before:
        raise RuntimeError(f"Stopped: the records of {_O} are not the same after the change. Nothing is kept: "
                           "the database is still at the revision before.")


def upgrade() -> None:
    _accept(_OLD_KEYS + _NEW_KEYS)


def downgrade() -> None:
    if n := op.get_bind().exec_driver_sql(f"SELECT count(*) FROM {_O} WHERE {_keys(_NEW_KEYS)}").scalar():
        raise RuntimeError(
            "Downgrade refused, nothing was changed. It would lose GST records entered since the release:\n  - "
            f"{n} setting(s) for the highest late fee\nRestore the backup taken before revision {revision} instead (owner approval).")
    _accept(_OLD_KEYS)

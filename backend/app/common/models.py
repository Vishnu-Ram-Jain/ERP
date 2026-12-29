"""Reusable model mixins shared by every table.

Every business table composes these so behaviour (audit columns, soft delete,
timestamps) stays consistent across the whole ERP.
"""
import datetime as dt

from sqlalchemy import Boolean, ForeignKey, Integer, func
from sqlalchemy.orm import Mapped, mapped_column

from app.common.types import UTCDateTime


class PKMixin:
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)


class TimestampMixin:
    created_at: Mapped[dt.datetime] = mapped_column(
        UTCDateTime(), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        UTCDateTime(),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class AuditMixin:
    """Who created / last updated the row (user id; no FK to avoid load-order coupling)."""

    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_by: Mapped[int | None] = mapped_column(Integer, nullable=True)


class SoftDeleteMixin:
    is_deleted: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, index=True
    )
    deleted_at: Mapped[dt.datetime | None] = mapped_column(
        UTCDateTime(), nullable=True
    )


class OfBranchMixin:
    """The branch where it really happened: where money was taken or paid, where an entry was made or a thing was done.
    Filled when the row is saved (app/modules/branches/stamp.py); the database refuses a later change."""

    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), nullable=False)

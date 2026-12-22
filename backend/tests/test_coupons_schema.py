"""Coupon Code tables (ERP-DEV-094): what the DATABASE refuses on its own, whatever the program does.
Runs on SQLite and, in CI, on PostgreSQL. Everything is rolled back."""
import datetime as dt
import uuid
from decimal import Decimal as D

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.exc import DBAPIError

from app.core.database import AsyncSessionLocal
from app.modules.branches.models import Branch
from app.modules.coupons.models import (
    Coupon, CouponFormatVersion, CouponLot, CouponLotTerms, CouponPrintItem, CouponPrintRequest,
)
from app.rbac.models import User

NOW = dt.datetime(2026, 12, 21, 10, 0, tzinfo=dt.timezone.utc)


class Ctx:
    pass




async def _lot(s) -> Ctx:
    c = Ctx()
    c.user = (await s.execute(select(User.id).order_by(User.id))).scalars().first()
    branch = (await s.execute(select(Branch.id).order_by(Branch.id))).scalars().first()
    c.fmt = CouponFormatVersion(version=90001, prefix="SLV", random_length=8, charset="mixed", separator="-",
                                group_size=4, saved_by=c.user)
    s.add(c.fmt)
    await s.flush()
    c.lot = CouponLot(lot_no="CLTEST", branch_id=branch, quantity=2, format_version_id=c.fmt.id,
                      idempotency_key=uuid.uuid4().hex, request_hash="x", created_by=c.user)
    s.add(c.lot)
    await s.flush()
    c.terms = CouponLotTerms(**terms(c))
    c.terms2 = CouponLotTerms(**terms(c, version=2, reason="New offer"))
    s.add_all([c.terms, c.terms2])
    await s.flush()
    c.a, c.b = (Coupon(lot_id=c.lot.id, serial=n, terms_id=c.terms.id, code=f"T-{n}", code_key=f"TSCHEMA{n}")
                for n in (1, 2))
    s.add_all([c.a, c.b])
    await s.flush()
    return c


def terms(c, **kw):
    return {"lot_id": c.lot.id, "version": 1, "amount": D("500"), "valid_from": dt.date(2026, 12, 21),
            "valid_until": dt.date(2027, 1, 31), "created_by": c.user, **kw}


def request(c, **kw):
    return {"lot_id": c.lot.id, "kind": "print", "quantity": 1, "design": {}, "design_version": 0,
            "idempotency_key": uuid.uuid4().hex, "request_hash": "x", "requested_by": c.user, **kw}


async def _refused(s, stmt_or_row, text: str | None = None):
    with pytest.raises(DBAPIError) as e:
        async with s.begin_nested():
            if hasattr(stmt_or_row, "__table__"):
                s.add(stmt_or_row)
                await s.flush()
            else:
                await s.execute(stmt_or_row.execution_options(synchronize_session=False))
    if text:
        assert text in str(e.value.orig), str(e.value.orig)


def _set(row, **values):
    return update(type(row)).where(type(row).id == row.id).values(**values)


async def test_the_database_refuses_what_must_never_happen():
    async with AsyncSessionLocal() as s:
        c = await _lot(s)
        # Every code is unique for ever; so are the lot number and the serial within a lot.
        await _refused(s, Coupon(lot_id=c.lot.id, serial=3, terms_id=c.terms.id, code="T-1", code_key="TSCHEMA1"))
        await _refused(s, Coupon(lot_id=c.lot.id, serial=1, terms_id=c.terms.id, code="T-9", code_key="TSCHEMA9"))
        # Limits.
        for bad in ({"amount": D("0")}, {"amount": D("-1")}, {"min_bill": D("0")},
                    {"valid_until": dt.date(2026, 12, 20)}, {"version": 1}, {"reason": "  "}):
            await _refused(s, CouponLotTerms(**terms(c, **{"version": 3, "reason": "why", **bad})))
        for bad in ({"random_length": 7}, {"random_length": 17}, {"charset": "digits"}, {"charset": "x"},
                    {"separator": "/"}, {"group_size": 1}):
            await _refused(s, CouponFormatVersion(**{"version": 90002, "prefix": "", "random_length": 8, "charset": "mixed",
                                                     "separator": "-", "group_size": 4, "saved_by": c.user, **bad}))
        await _refused(s, _set(c.lot, quantity=1001))
        # Nothing is deleted or rewritten.
        for row in (c.fmt, c.lot, c.terms, c.a):
            await _refused(s, delete(type(row)).where(type(row).id == row.id), "cannot be deleted")
        await _refused(s, _set(c.fmt, prefix="XX"), "Saved code formats")
        await _refused(s, _set(c.terms, amount=D("900")), "Saved coupon terms")
        await _refused(s, _set(c.lot, quantity=3), "origin of a coupon lot")
        await _refused(s, _set(c.lot, lot_no="CL9"), "origin of a coupon lot")
        for change in ({"code": "X"}, {"code_key": "X"}, {"serial": 9}):
            await _refused(s, _set(c.a, **change), "serial and code")
        # Printing goes only through a print request, and never back.
        await _refused(s, _set(c.a, print_state="printed", printed_at=NOW), "only through a print request")
        await _refused(s, _set(c.a, print_state="in_print", printed_at=NOW))
        await s.execute(_set(c.a, terms_id=c.terms2.id))                       # an unprinted coupon may move
        await s.execute(_set(c.a, print_state="in_print"))
        await _refused(s, _set(c.a, terms_id=c.terms.id), "terms of a printed coupon")
        await _refused(s, _set(c.a, cancelled_at=NOW, cancelled_by=c.user, cancel_reason="why"))
        await _refused(s, _set(c.a, print_state="printed"))                    # printed_at is needed
        await s.execute(_set(c.a, print_state="printed", printed_at=NOW))
        await _refused(s, _set(c.a, print_state="unprinted", printed_at=None), "stays printed")
        # Cancelled: complete, then final.
        await _refused(s, _set(c.b, cancelled_at=NOW, cancelled_by=c.user))
        await _refused(s, _set(c.b, cancelled_at=NOW, cancel_reason="why"))
        await s.execute(_set(c.b, cancelled_at=NOW, cancelled_by=c.user, cancel_reason="why"))
        for change in ({"cancelled_at": None, "cancelled_by": None}, {"cancel_reason": "x"}, {"print_state": "in_print"}):
            await _refused(s, _set(c.b, **change), "cancelled coupon")
        await s.rollback()


async def test_a_print_request_and_its_answer_are_final():
    async with AsyncSessionLocal() as s:
        c = await _lot(s)
        for bad in ({"quantity": 0}, {"quantity": 201}, {"kind": "x"}, {"kind": "reprint"},
                    {"handed_over_at": NOW}, {"page_token": "t"}, {"outcome_at": NOW}):
            await _refused(s, CouponPrintRequest(**request(c, **bad)))
        r, r2 = CouponPrintRequest(**request(c)), CouponPrintRequest(**request(c))
        s.add_all([r, r2])
        await s.flush()
        await _refused(s, CouponPrintRequest(**request(c, idempotency_key=r.idempotency_key)))
        item = CouponPrintItem(request_id=r.id, position=1, coupon_id=c.a.id, printed_values={"code": "T-1"})
        s.add(item)
        await s.flush()
        # One print without an answer per coupon, whatever the program does.
        await _refused(s, CouponPrintItem(request_id=r2.id, position=1, coupon_id=c.a.id, printed_values={}))
        await _refused(s, CouponPrintItem(request_id=r.id, position=1, coupon_id=c.b.id, printed_values={}))
        await _refused(s, _set(item, printed_values={"code": "other"}), "printed coupon record")
        await _refused(s, _set(item, result="maybe"))
        await _refused(s, _set(r, quantity=2), "print request cannot be changed")
        await _refused(s, _set(r, design={"title": "x"}), "print request cannot be changed")
        await s.execute(_set(r, page_token="tab-1", handed_over_by=c.user, handed_over_at=NOW))
        await _refused(s, _set(r, page_token="tab-2"), "print request cannot be changed")
        await s.execute(_set(item, result="printed"))
        await _refused(s, _set(item, result="not_printed"), "printed coupon record")
        await s.execute(_set(r, outcome_by=c.user, outcome_at=NOW))
        await _refused(s, _set(r, outcome_note="changed"), "already recorded")
        for row in (item, r):
            await _refused(s, delete(type(row)).where(type(row).id == row.id), "cannot be deleted")
        # The answer is known: the coupon may be printed again.
        s.add(CouponPrintItem(request_id=r2.id, position=1, coupon_id=c.a.id, printed_values={}))
        await s.flush()
        await s.rollback()

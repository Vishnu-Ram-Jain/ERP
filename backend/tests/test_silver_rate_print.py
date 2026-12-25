"""Show Silver Rate on Invoices / on Savings Scheme Prints (owner 2026-12-24): two independent print settings, on by
default. Presentation only: the saved rates, amounts and staff views never change. Mirrors frontend
tests/invoiceFormat.test.ts."""
import pytest
from sqlalchemy import select

from app.audit.models import AuditLog
from app.core.database import AsyncSessionLocal
from app.modules.print_settings import catalog
from app.modules.whatsapp import documents
from app.modules.whatsapp.models import WhatsAppMessage
from tests.test_inventory_edit import _user
from tests.test_invoice_formats import URL, _cur, _put
from tests.test_purchase_transaction_type import _h
from tests.test_sales import bill, example, saved
from tests.test_savings_scheme import chit, ok_pay, set_rate, stype
from tests.test_savings_scheme_closure import close, matured, months_ago
from tests.test_whatsapp_render import FakeRenderer, _close, _file, _message, _post, _ticket

pytestmark = pytest.mark.asyncio


async def _show(client, h, **sections) -> int:
    cur = await _cur(client, h)
    s = {**cur["settings"], "sections": {**cur["settings"]["sections"], **sections}}
    r = await _put(client, h, s, cur["version"])
    assert r.status_code == 200, r.text
    assert {k: r.json()["settings"]["sections"][k] for k in sections} == sections
    return r.json()["version"]


@pytest.fixture
async def restore(client, admin_token):
    """The test database is shared: both settings go back on."""
    yield
    await _show(client, _h(admin_token), silver_rate=True, scheme_silver_rate=True)


async def test_both_are_on_by_default_and_settings_saved_before_them_stay_on(client, admin_token):
    d = (await _cur(client, _h(admin_token)))["defaults"]["sections"]
    assert d["silver_rate"] is True and d["scheme_silver_rate"] is True
    older = catalog.InvoiceSettings.model_validate({"sections": {"terms": False}}).sections
    assert older["silver_rate"] and older["scheme_silver_rate"] and not older["terms"]


async def test_the_invoice_setting_changes_no_saved_figure_and_not_the_scheme_prints(client, admin_token, restore):
    h = _h(admin_token)
    _, w, _, cust = await example(client, h)
    sale = await saved(client, h, bill(cust, [w]))
    await _show(client, h, silver_rate=True)                                         # so the audit has a "before"
    before = (await client.get(f"/api/sales/{sale['id']}/invoice", headers=h)).json()
    detail = (await client.get(f"/api/sales/{sale['id']}", headers=h)).json()
    assert before["settings"]["sections"]["silver_rate"] is True and before["invoice"]["silver_rate"]
    clerk = await _user(client, h, ["sale:read"])
    cur = await _cur(client, h)
    assert (await _put(client, clerk, cur["settings"], cur["version"])).status_code == 403

    version = await _show(client, h, silver_rate=False)
    after = (await client.get(f"/api/sales/{sale['id']}/invoice", headers=h)).json()
    sec = after["settings"]["sections"]
    assert (sec["silver_rate"], sec["scheme_silver_rate"], after["settings_version"]) == (False, True, version)
    assert after["invoice"] == before["invoice"]                                     # saved rate and figures
    assert after["settings"]["columns"] == before["settings"]["columns"]            # the Item Rate column setting
    assert (await client.get(f"/api/sales/{sale['id']}", headers=h)).json() == detail  # the staff view
    async with AsyncSessionLocal() as s:
        log = (await s.execute(select(AuditLog).where(AuditLog.entity_type == "print_settings")
                               .order_by(AuditLog.id.desc()).limit(1))).scalar_one()
        assert log.before["settings"]["sections"]["silver_rate"] is True
        assert log.after["settings"]["sections"]["silver_rate"] is False


async def test_whatsapp_makes_a_new_pdf_and_keeps_the_one_already_made(client, admin_token, restore):
    h = _h(admin_token)
    _, w, _, cust = await example(client, h)
    sale = await saved(client, h, bill(cust, [w]))
    fake = FakeRenderer()
    m1 = await _message(client, h, sale)
    d1 = await documents.prepare(m1, renderer=fake)
    first = _file(d1)
    version = await _show(client, h, silver_rate=False)
    await _close(m1)
    m2 = await _message(client, h, sale)
    payload = (await _post(client, await _ticket(m2))).json()
    assert payload["settings"]["sections"]["silver_rate"] is False and payload["settings_version"] == version
    d2 = await documents.prepare(m2, renderer=fake)
    assert (d2.revision_no, d2.print_settings_version, fake.calls) == (d1.revision_no + 1, version, 2)
    assert _file(d1) == first and d2.storage_key != d1.storage_key
    async with AsyncSessionLocal() as s:                                            # each send keeps its own PDF
        assert (await s.get(WhatsAppMessage, m1)).document_id == d1.id
        assert (await s.get(WhatsAppMessage, m2)).document_id == d2.id


async def test_the_scheme_setting_covers_receipt_passbook_and_disbursement_only(client, admin_token, restore):
    h = _h(admin_token)
    t = await stype(client, h, kind="weight", adjustment_type="WEIGHT", months=2)
    d1, d2 = months_ago(2), months_ago(1)
    await set_rate(client, h, d1, "160")
    await set_rate(client, h, d2, "170")
    c = await matured(client, h, t, pays=[(d1, {}), (d2, {})])
    r = await close(client, h, c, basis="WEIGHT", rate="172.87")
    assert r.status_code == 200, r.text
    urls = [f"/api/schemes/payments/{r.json()['payments'][0]['id']}/receipt", f"/api/schemes/chits/{c['id']}/passbook",
            f"/api/schemes/disbursements/{r.json()['disbursement']['id']}/voucher"]

    async def prints():
        return [(await client.get(u, headers=h)).json() for u in urls]

    on = await prints()
    assert [p["show_rate"] for p in on] == [True, True, True]
    await _show(client, h, silver_rate=False)                                        # the invoice setting alone
    assert [p["show_rate"] for p in await prints()] == [True, True, True]
    await _show(client, h, silver_rate=True, scheme_silver_rate=False)
    off = await prints()
    assert [p["show_rate"] for p in off] == [False, False, False]
    # Only the print flag differs: rates, grams and amounts are the saved ones.
    assert [{**p, "show_rate": True} for p in off] == on
    assert on[0]["rate"] and on[1]["rows"][0]["rate"] and on[2]["disbursement"]["rate"] == "172.87"
    staff = (await client.get(f"/api/schemes/chits/{c['id']}", headers=h)).json()
    assert staff["payments"][0]["rate"] and staff["disbursement"]["rate"] == "172.87"
    # A money scheme has no rate to print; the setting changes nothing on it.
    m = await ok_pay(client, h, await chit(client, h))
    assert (await client.get(f"/api/schemes/payments/{m['payments'][0]['id']}/receipt", headers=h)).json()["rate"] is None

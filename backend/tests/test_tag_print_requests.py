"""Tag Printing P4: label data, print/reprint/test requests, retry keys and print history.

Design v5 sections 3, 5-7 and the owner's P4 decisions (2026-12-17). The test database is shared
by the whole session, so every test saves its own configuration first (with label measurements:
arbitrary values inside the provisional limits, NOT the shop's P0 measurements).

P5: configurations are schema 2 (``tests._tag_physical``: arbitrary test geometry, NOT the shop's
P0 measurements). Before printing, each saved version is confirmed (P0, through the API) and, for
real labels, given a P6 acceptance inserted directly into this throw-away test database (no P6
endpoint exists yet). Print calls send the renderer and environment headers. Content fit runs
with SYNTHETIC metrics (not a real font). The P5 gate itself is tested in
``test_tag_print_physical_gate.py``.
"""
import ast
import asyncio
import contextlib
import hashlib
import json
import time
import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import event, func, or_, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core.database import AsyncSessionLocal, engine
from app.core.exceptions import is_lock_timeout
from app.modules.inventory import service as inv
from app.modules.sales import service as sales_service
from app.modules.tag_print import catalog, labels, outcomes, physical, printing
from app.modules.tag_print.models import TagPrintLog, TagPrintRequest
from app.modules.tag_print.outcome_models import TagPrintHandover, TagPrintOutcome
from app.modules.tag_print.physical_models import TagPrintPhysicalAcceptance, TagPrintRequestPhysical
from tests._nontag import nontag_refs
from tests.test_purchase_transaction_type import _ctx, _h
from tests.test_sales import bill, cancel, customer, piece_piece, saved, weight_pieces
from tests.test_tag_print_config import MEASURED, _fields, _save
from tests.test_tagging_hardening import _employee, _set_perms
from tests._tag_physical import PRINT_HEADERS, TILE, UNMEASURED, make_ready, synthetic_metrics

pytestmark = pytest.mark.asyncio

URL = "/api/tag-print"
D = Decimal
IS_POSTGRES = engine.dialect.name == "postgresql"
HOLD_SECONDS = 0.6                       # well under SQLite's 5 s busy timeout
ALL = ["qr_code", "shop_code", "product", "pcs", "tag_number", "subproduct", "mrp", "gross_wt",
       "net_wt", "purity", "item_name", "section", "huid"]
PRINT, REPRINT, LOG = "tag_print:print", "tag_print:reprint", "tag_print_log:read"


# ------------------------------------------------------------------ helpers
@pytest.fixture(autouse=True)
def _synthetic_font_metrics():
    with synthetic_metrics():
        yield


def _key() -> str:
    return f"tp-{uuid.uuid4().hex}"


async def _configure(client, h, *, enable=(), disable=(), shop="SMJ", measured=True) -> int:
    def mutate(cfg):
        if measured:
            MEASURED(cfg)
        else:
            UNMEASURED(cfg)
        TILE(cfg)                                    # P5: enabled boxes must not overlap (section 15.2 A)
        cfg["shop"]["shop_code"] = shop
        for k in enable:
            _fields(cfg)[k]["enabled"] = True
        for k in disable:
            _fields(cfg)[k]["enabled"] = False
    version = (await _save(client, h, mutate))["version"]
    if measured:
        await make_ready(client, h)
    return version


async def _default_template(client, h, shop="SMJ") -> int:
    """The approved default template (Restore Defaults), measured, with a Shop Code."""
    def mutate(cfg):
        cfg["template"] = catalog.default_template()
        MEASURED(cfg)
        cfg["shop"]["shop_code"] = shop
    version = (await _save(client, h, mutate))["version"]
    await make_ready(client, h)
    return version


async def settle(*, products=None, keep_key=None) -> None:
    """Throw-away test database only: every open request "came out", written directly, as if a person had reported it.
    ``products``: only the requests that hold one of them, and every open pilot request. A request whose acceptance
    ended before its dialog opened is closed as not printed: the database refuses a handover for it."""
    limited = select(TagPrintPhysicalAcceptance.id).where(TagPrintPhysicalAcceptance.scope == "limited")

    def open_requests():
        q = outcomes._open()
        if products is not None:
            q = q.where(or_(TagPrintRequestPhysical.acceptance_id.in_(limited), TagPrintRequest.id.in_(
                select(TagPrintLog.request_id).where(TagPrintLog.product_id.in_(products)))))
        return q.where(TagPrintRequest.request_key != keep_key) if keep_key is not None else q
    async with AsyncSessionLocal() as s:
        if not (await s.execute(open_requests())).scalars().all():
            return
        await s.rollback()
        await physical.acquire_guard(s, bump=False)          # callers may run at the same time
        for rec in (await s.execute(open_requests())).scalars().all():
            rid, n, at = rec.id, rec.label_count, rec.requested_at
            opened = await s.get(TagPrintHandover, rid) is not None
            if not opened:
                try:
                    async with s.begin_nested():
                        s.add(TagPrintHandover(request_id=rid, page_token="test-fixture-token", handed_over_by_user_id=1,
                                               handed_over_at=at))
                    opened = True
                except IntegrityError:
                    pass
            s.add(TagPrintOutcome(request_id=rid, dialog_opened=opened, results=[{"test_fixture": True}],
                                  printed_count=n if opened else 0, not_printed_count=0 if opened else n, unknown_count=0,
                                  reason=None if opened else "Closed by the test fixture",
                                  reported_by_user_id=1, reporter_snapshot={"test_fixture": True}, reported_at=at))
            await s.flush()
        await s.commit()


async def _post(client, h, ids, version, *, key=None, reason=None, settled=True):
    """``settled``: the earlier requests for these items, and every open pilot request, were reported as printed
    first (``test_tag_print_outcomes.py`` tests what happens when they were not)."""
    if settled:
        await settle(products=ids, keep_key=key)
    body = {"config_version": version, "product_ids": ids}
    if reason is not None:
        body["reason"] = reason
    return await client.post(f"{URL}/requests", headers={**h, **PRINT_HEADERS, "Idempotency-Key": key or _key()}, json=body)


def _post_test(client, h, version, *, key=None):
    return client.post(f"{URL}/requests/test", headers={**h, **PRINT_HEADERS, "Idempotency-Key": key or _key()},
                       json={"config_version": version})


async def _ok(r, status=201) -> dict:
    assert r.status_code == status, r.text
    return r.json()


async def _weight(client, h, n=1, **fields):
    return await weight_pieces(client, h, await _ctx(client, h), n, **fields)


async def _nontag(client, h, **over) -> int:
    body = {**await nontag_refs(client, h), "name": "NT print ring", "gross_wt": "2", "pcs": 1, **over}
    r = await client.post("/api/inventory", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _sql(stmt: str, **params):
    async with AsyncSessionLocal() as s:
        r = await s.execute(text(stmt), params)
        await s.commit()
        return r


async def _product(pid):
    from app.modules.inventory.models import Product
    async with AsyncSessionLocal() as s:
        return (await s.execute(select(Product).where(Product.id == pid))).unique().scalar_one()


async def _counts() -> tuple[int, int]:
    async with AsyncSessionLocal() as s:
        return ((await s.execute(select(func.count()).select_from(TagPrintRequest))).scalar_one(),
                (await s.execute(select(func.count()).select_from(TagPrintLog))).scalar_one())


async def _log_rows(pid) -> list[tuple[str, int]]:
    async with AsyncSessionLocal() as s:
        return [(r.action, r.request_id) for r in (await s.execute(
            select(TagPrintLog).where(TagPrintLog.product_id == pid).order_by(TagPrintLog.id))).scalars()]


SNAPSHOT_TABLES = ["products", "purchases", "purchase_items", "sales", "sale_items", "tag_number_counter",
                   "inventory_tag_requests", "tag_print_config_versions", "print_settings", "audit_logs"]


async def _snapshot() -> dict[str, str]:
    """A fingerprint of every row of the tables printing must never change."""
    out = {}
    async with AsyncSessionLocal() as s:
        for t in SNAPSHOT_TABLES:
            rows = (await s.execute(text(f"SELECT * FROM {t} ORDER BY id"))).all()
            out[t] = hashlib.sha256(repr([tuple(r) for r in rows]).encode()).hexdigest()
    return out


class Gate:
    """Pauses the first armed request at a chosen point while it holds its locks."""

    def __init__(self):
        self.holding, self._release, self._armed = asyncio.Event(), asyncio.Event(), False
        self.released_at = None

    async def pause(self):
        if self._armed:
            self._armed = False
            self.holding.set()
            await self._release.wait()

    async def race(self, first, second):
        self._armed = True
        a = asyncio.create_task(first)
        await asyncio.wait_for(self.holding.wait(), 10)
        b = asyncio.create_task(second)
        await asyncio.sleep(HOLD_SECONDS)
        b_early = b.done()
        self.released_at = time.perf_counter()
        self._release.set()
        ra, rb = await asyncio.wait_for(asyncio.gather(a, b), 30)
        return ra, rb, b_early


@pytest.fixture
def print_gate(monkeypatch):
    """Pauses a print request after it has taken its purchase and item locks."""
    g = Gate()
    orig_lock, orig_replay = printing.lock_row, printing._replay

    async def lock_row(session, model, row_id, column="updated_by"):
        await orig_lock(session, model, row_id, column)
        session.info["tp_locked"] = True

    async def replay(session, key, req_hash, user, *signals):      # P5: + the compatibility signals
        out = await orig_replay(session, key, req_hash, user, *signals)
        if session.info.get("tp_locked"):
            await g.pause()
        return out

    monkeypatch.setattr(printing, "lock_row", lock_row)
    monkeypatch.setattr(printing, "_replay", replay)
    return g


# ================================================================== label data (pure builder)
def _cfg(enable=ALL, shop="SMJ"):
    raw = catalog.default_config()
    for k in ALL:
        raw["template"]["fields"][k]["enabled"] = k in enable
    raw["shop"]["shop_code"] = shop
    return catalog.TagPrintConfig.model_validate(raw)


def _item(**over):
    base = dict(tag_number="10000008", category=SimpleNamespace(name="BANGLES"),
                subcategory=SimpleNamespace(name="Nakas Bangles"), pcs=1, gross_wt=D("12.345"),
                net_wt=D("12.345"), purity=SimpleNamespace(label="92.5", value=D("92.500")), name="Ring 7",
                section=SimpleNamespace(name="Counter A"), huid="AB12CD",
                sale_price=D("987654.32"), purchase_rate=D("876543.21"), purchase_value=D("765432.10"),
                mc=D("654321.09"), net_mc=D("1"), pcs_rate=D("2"), sale_mc=D("3"), total_amount=D("4"))
    base.update(over)
    return SimpleNamespace(**base)


async def test_every_field_maps_to_its_verified_source():
    out = labels.build_label(_item(), _cfg())
    assert out == {"values": {"qr_code": "10000008", "shop_code": "SMJ", "product": "BANGLES", "pcs": "1",
                              "tag_number": "10000008", "subproduct": "Nakas Bangles", "gross_wt": "12.345 g",
                              "net_wt": "12.345 g", "purity": "92.5", "item_name": "Ring 7",
                              "section": "Counter A", "huid": "AB12CD", "mrp": "₹9,87,654.32"},
                   "suppressed": {}}
    assert list(out["values"]) == ALL                                                # catalogue order


async def test_switched_off_fields_are_not_part_of_the_label():
    out = labels.build_label(_item(), _cfg(enable=["tag_number"], shop=""))
    assert out == {"values": {"tag_number": "10000008"}, "suppressed": {}}


@pytest.mark.parametrize("field", [k for k in ALL if k not in ("qr_code", "tag_number")])
async def test_each_optional_field_is_independent(field):
    on = labels.build_label(_item(), _cfg(enable=["qr_code", field]))
    off = labels.build_label(_item(), _cfg(enable=["qr_code"]))
    assert field in on["values"] or field in on["suppressed"]
    assert field not in off["values"] and field not in off["suppressed"]
    assert off["values"] == {"qr_code": "10000008"}


async def test_missing_values_suppress_the_whole_field():
    item = _item(category=None, subcategory=None, purity=None, section=None, name="  ", huid="", pcs=0,
                 sale_price=None)
    out = labels.build_label(item, _cfg(shop="   "))
    assert out["suppressed"] == {"shop_code": "blank", "product": "missing", "pcs": "missing",
                                 "subproduct": "missing", "mrp": "not_set", "purity": "missing",
                                 "item_name": "missing", "section": "missing", "huid": "missing"}
    assert set(out["values"]) == {"qr_code", "tag_number", "gross_wt", "net_wt"}


# ------------------------------------------------------------------ MRP = Sale Rate (P4a)
@pytest.mark.parametrize("sale_rate, printed", [
    (D("10.00"), "₹10.00"),
    (D("10"), "₹10.00"),
    (D("1234567.50"), "₹12,34,567.50"),
    (D("0.01"), "₹0.01"),
    (D("0.00"), "₹0.00"),                 # zero is a stored value: printed, NOT suppressed
    (D("0"), "₹0.00"),
    (D("-0.00"), "₹0.00"),                # never "-0.00"
    (D("999.00"), "₹999.00"),
    (D("100000.00"), "₹1,00,000.00"),
    (D("99999.995"), "₹1,00,000.00"),     # ROUND_HALF_UP (only if a value ever had more decimals)
])
async def test_mrp_is_the_stored_sale_rate_formatted_only(sale_rate, printed):
    out = labels.build_label(_item(sale_price=sale_rate), _cfg(enable=["qr_code", "mrp"]))
    assert out == {"values": {"qr_code": "10000008", "mrp": printed}, "suppressed": {}}


async def test_a_zero_sale_rate_is_not_treated_as_missing():
    """Regression guard: ``Decimal("0.00")`` is falsy in Python; only None means "not set"."""
    assert not D("0.00")                                                 # why the guard is needed
    for zero in (D("0.00"), D("0"), D("0.000")):
        out = labels.build_label(_item(sale_price=zero), _cfg(enable=["mrp"]))
        assert out == {"values": {"mrp": "₹0.00"}, "suppressed": {}}
        assert labels.item_values(_item(sale_price=zero), _cfg())["mrp"] == ("₹0.00", None)
    out = labels.build_label(_item(sale_price=None), _cfg(enable=["mrp"]))
    assert out == {"values": {}, "suppressed": {"mrp": "not_set"}}       # NULL: the whole field, caption too
    assert labels.item_values(_item(sale_price=None), _cfg())["mrp"] == (None, "not_set")


async def test_screenshot_item_10000008_with_sale_rate_zero_prints_mrp_zero():
    out = labels.build_label(_item(tag_number="10000008", sale_price=D("0.00")), _cfg())
    assert out["values"]["mrp"] == "₹0.00" and out["values"]["tag_number"] == "10000008"
    assert "mrp" not in out["suppressed"]
    assert labels.build_label(_item(tag_number="10000009", sale_price=D("10.00")), _cfg())["values"]["mrp"] == "₹10.00"


@pytest.mark.parametrize("pcs, gross, net", [(1, D("6.000"), D("6.000")), (3, D("12.345"), D("11.000")),
                                             (12, D("0.000"), D("0.000"))])
async def test_mrp_is_never_multiplied_by_pcs_or_weight(pcs, gross, net):
    out = labels.build_label(_item(pcs=pcs, gross_wt=gross, net_wt=net, sale_price=D("250.00")), _cfg())
    assert out["values"]["mrp"] == "₹250.00"


@pytest.mark.parametrize("sale_rate, expected", [(D("0.00"), ("₹0.00", None)), (None, (None, "not_set"))])
async def test_mrp_never_uses_another_price(sale_rate, expected):
    """Distinct non-zero purchase and cost figures with a zero or NULL Sale Rate: MRP is still the Sale
    Rate (or suppressed), and none of the other figures appears anywhere in the label data."""
    item = _item(sale_price=sale_rate, purchase_rate=D("876543.21"), purchase_value=D("765432.10"),
                 mc=D("654321.09"), net_mc=D("543210.98"), pcs_rate=D("432109.87"), sale_mc=D("321098.76"),
                 net_sale_mc=D("210987.65"), stone_cost=D("198765.43"), total_amount=D("187654.32"))
    out = labels.build_label(item, _cfg())
    assert (out["values"].get("mrp"), out["suppressed"].get("mrp")) == expected
    dumped = json.dumps(out, ensure_ascii=False) + json.dumps(labels.item_values(item, _cfg()), ensure_ascii=False)
    for figure in ("876543", "8,76,543", "765432", "7,65,432", "654321", "6,54,321", "543210", "5,43,210",
                   "432109", "4,32,109", "321098", "3,21,098", "210987", "2,10,987", "198765", "1,98,765",
                   "187654", "1,87,654"):
        assert figure not in dumped, figure


def _names_used(tree) -> list[str]:
    used = [n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)]
    used += [n.id for n in ast.walk(tree) if isinstance(n, ast.Name)]
    used += [a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names]
    used += [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module]
    return used


async def test_the_label_builder_reads_no_other_price_and_sale_rate_only_for_mrp():
    """Source guard: the builder's code (not its comments) reads ``sale_price`` exactly once, inside
    ``_mrp``, and never another price, cost, metal rate or GST, nor the Tag Number generator."""
    tree = ast.parse(open(labels.__file__, encoding="utf-8").read())
    used = _names_used(tree)
    for forbidden in ("purchase_rate", "purchase_value", "mc", "net_mc", "pcs_rate", "sale_mc", "net_sale_mc",
                      "stone_cost", "total_amount", "sale_wastage", "metal_rates", "rate_per_gram", "gst",
                      "gst_rate", "tax", "numbering", "allocate"):
        assert not [u for u in used if u == forbidden or u.endswith("." + forbidden)], forbidden
    assert used.count("sale_price") == 1
    [mrp_fn] = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_mrp"]
    assert _names_used(mrp_fn).count("sale_price") == 1
    # The None check is explicit (a truthiness test would drop 0.00).
    src = ast.unparse(mrp_fn)
    assert "is None" in src and "if not" not in src


@pytest.mark.parametrize("gross, net, expected", [
    (D("0.000"), D("0.000"), ({}, {"gross_wt": "no_weight", "net_wt": "no_weight"})),         # piece-tagged
    (D("6.000"), D("6.000"), ({"gross_wt": "6.000 g", "net_wt": "6.000 g"}, {})),               # weighed
    (D("2.000"), D("0.000"), ({"gross_wt": "2.000 g", "net_wt": "0.000 g"}, {})),               # Non-Tag Less = Gross
    (D("0.000"), D("1.500"), ({}, {"gross_wt": "no_weight", "net_wt": "no_weight"})),           # D6a: gross decides
    (D("1.2345"), D("1.0005"), ({"gross_wt": "1.235 g", "net_wt": "1.001 g"}, {})),             # 3 dp, half up
])
async def test_gross_and_net_weight_rules_d6_d6a(gross, net, expected):
    out = labels.build_label(_item(gross_wt=gross, net_wt=net), _cfg(enable=["qr_code", "gross_wt", "net_wt"]))
    assert ({k: v for k, v in out["values"].items() if k != "qr_code"}, out["suppressed"]) == expected


@pytest.mark.parametrize("purity, expected", [
    (SimpleNamespace(label="92.5", value=D("92.500")), "92.5"),
    (SimpleNamespace(label="", value=D("99.900")), "99.900"),          # the existing rule: label or str(value)
    (SimpleNamespace(label="  ", value=D("80.000")), "80.000"),
    (None, None),
])
async def test_purity_shows_the_stored_purity_or_is_suppressed(purity, expected):
    out = labels.build_label(_item(purity=purity), _cfg(enable=["qr_code", "purity"]))
    assert out["values"].get("purity") == expected
    assert (out["suppressed"].get("purity") == "missing") == (expected is None)


@pytest.mark.parametrize("tag", ["10000008", "SILV-925-000042", "ITM-PC-000007", "old manual tag 7"])
async def test_the_stored_tag_number_is_the_exact_qr_payload(tag):
    out = labels.build_label(_item(tag_number=tag), _cfg())
    assert out["values"]["qr_code"] == tag and out["values"]["tag_number"] == tag


async def test_the_test_label_is_marked_test_only():
    out = labels.build_test_label(_cfg())
    assert out["values"]["qr_code"] == labels.TEST_LABEL_ID == "TEST ONLY"
    assert out["values"]["tag_number"] == "TEST ONLY" and out["values"]["shop_code"] == "SMJ"
    assert set(v for k, v in out["values"].items() if k != "shop_code") == {"TEST ONLY"}
    assert out["suppressed"] == {"mrp": "test_label"}                  # no item, so no Sale Rate: never invented
    assert labels.build_test_label(_cfg(shop=""))["suppressed"] == {"shop_code": "blank", "mrp": "test_label"}


# ================================================================== requests: happy path and mapping
async def test_default_template_print_returns_the_saved_layout_and_exact_label_data(client, admin_token):
    h = _h(admin_token)
    version = await _default_template(client, h, shop="SMJ")
    [w] = await _weight(client, h)
    p = await _product(w)
    k = _key()
    body = await _ok(await _post(client, h, [w], version, key=k))
    assert body["replayed"] is False and body["kind"] == "labels" and body["test_only"] is False
    assert body["config_version"] == version and body["reason"] is None
    async with AsyncSessionLocal() as s:
        from app.modules.tag_print.models import TagPrintConfigVersion
        row = (await s.execute(select(TagPrintConfigVersion).where(TagPrintConfigVersion.version == version))).scalar_one()
    assert body["config_sha256"] == row.config_sha256
    assert body["layout"] == {"template": row.config["template"], "physical": row.config["physical"]}
    [label] = body["labels"]
    assert (label["position"], label["product_id"], label["tag_number"], label["action"]) == (1, w, p.tag_number, "print")
    assert label["values"] == {"qr_code": p.tag_number, "shop_code": "SMJ", "product": p.category.name, "pcs": "1",
                               "tag_number": p.tag_number, "subproduct": p.subcategory.name, "mrp": "₹0.00",
                               "gross_wt": "6.000 g"}                         # Sale Rate 0.00 prints as ₹0.00
    assert label["suppressed"] == {}
    assert len(p.tag_number) == 8 and p.tag_number.isdigit()                    # a new (P1) Tag Number


async def test_optional_fields_non_tag_entry_and_historical_tag(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h, enable=ALL)
    # Less Wt is no longer entered on a Non-Tag Entry (ERP-DEV-095, owner 2026-12-22): Net Wt = Gross Wt.
    nt = await _nontag(client, h, gross_wt="2", pcs=3, huid="HU1234", name="Anklet pair")
    [w] = await _weight(client, h)
    legacy = f"SILV-925-{uuid.uuid4().int % 10**6:06d}"
    await _sql("UPDATE products SET tag_number = :t WHERE id = :i", t=legacy, i=w)   # a pre-P1 Tag Number
    pc = await piece_piece(client, h, await _ctx(client, h))
    body = await _ok(await _post(client, h, [nt, w, pc], version))
    by_id = {lb["product_id"]: lb for lb in body["labels"]}
    n, p = await _product(nt), await _product(pc)
    assert by_id[nt]["values"] == {
        "qr_code": n.tag_number, "shop_code": "SMJ", "product": n.category.name, "pcs": "3",
        "tag_number": n.tag_number, "subproduct": n.subcategory.name, "mrp": "₹0.00", "gross_wt": "2.000 g",
        "net_wt": "2.000 g",
        "purity": "92.5", "item_name": "Anklet pair", "section": n.section.name, "huid": "HU1234"}
    assert by_id[w]["tag_number"] == legacy and by_id[w]["values"]["qr_code"] == legacy
    assert by_id[w]["values"]["purity"] == "92.5" and by_id[w]["values"]["net_wt"] == "6.000 g"
    # A piece-tagged item: no weight recorded, no purity.
    assert by_id[pc]["values"]["mrp"] == "₹500.00"                          # the Sale Piece Price
    assert by_id[pc]["suppressed"] == {"gross_wt": "no_weight", "net_wt": "no_weight",
                                       "purity": "missing", "huid": "missing"}
    assert by_id[pc]["values"]["item_name"] == p.name
    assert [lb["position"] for lb in body["labels"]] == [1, 2, 3]                 # the order asked for


async def test_blank_shop_code_prints_no_shop_code(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h, shop="")
    [w] = await _weight(client, h)
    [label] = (await _ok(await _post(client, h, [w], version)))["labels"]
    assert "shop_code" not in label["values"] and label["suppressed"]["shop_code"] == "blank"


async def test_mrp_is_the_sale_rate_even_when_other_prices_are_set(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h, enable=ALL)
    [w] = await _weight(client, h, sale_price=D("987654.32"), purchase_rate=D("876543.21"),
                        purchase_value=D("765432.10"), mc=D("654321.09"))
    r = await _post(client, h, [w], version)
    body = await _ok(r)
    assert body["labels"][0]["values"]["mrp"] == "₹9,87,654.32" and "mrp" not in body["labels"][0]["suppressed"]
    for figure in ("876543", "8,76,543", "765432", "7,65,432", "654321", "6,54,321"):
        assert figure not in r.text


# ================================================================== eligibility
async def test_only_in_stock_items_can_be_printed_and_refusals_record_nothing(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h)
    c = await _ctx(client, h)
    ok, sold, voided, reversed_ = await weight_pieces(client, h, c, 4)
    cust = await customer(client, h)
    await saved(client, h, bill(cust, [sold]))
    r = await client.delete(f"/api/inventory/{voided}?reason=Entered by mistake", headers=h)
    assert r.status_code == 204, r.text
    await _sql("UPDATE products SET status = 'reversed' WHERE id = :i", i=reversed_)   # as a cancellation does
    deleted = await _nontag(client, h)
    await _sql("UPDATE products SET is_deleted = 1 WHERE id = :i" if not IS_POSTGRES else
               "UPDATE products SET is_deleted = true WHERE id = :i", i=deleted)
    before, snap = await _counts(), await _snapshot()
    k = _key()
    r = await _post(client, h, [ok, sold, voided, reversed_, deleted, 99999999], version, key=k)
    assert r.status_code == 422 and r.json()["code"] == "labels_not_printable", r.text
    reasons = {x["product_id"]: x["reason"] for x in r.json()["details"]["labels"]}
    tags = {pid: (await _product(pid)).tag_number for pid in (sold, voided, reversed_, deleted)}
    assert reasons == {sold: f"Tag Number {tags[sold]} has been sold.",
                       voided: f"Tag Number {tags[voided]} was voided.",
                       reversed_: f"Tag Number {tags[reversed_]} is not in stock: its purchase was cancelled.",
                       deleted: f"Tag Number {tags[deleted]} has been deleted.",
                       99999999: "Inventory item 99999999 does not exist."}
    assert await _counts() == before and await _snapshot() == snap                  # nothing recorded or changed
    # The refused key was not used up: the same key with a valid request is accepted.
    body = await _ok(await _post(client, h, [ok], version, key=k))
    assert body["labels"][0]["product_id"] == ok


async def test_a_status_change_after_page_load_is_caught_at_acceptance(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h)
    [w] = await _weight(client, h)
    r = await client.get(f"{URL}/candidates", headers=h, params={"product_ids": [w]})
    assert r.json()["items"][0]["printable"] is True and r.json()["items"][0]["would_be"] == "print"
    assert (await client.delete(f"/api/inventory/{w}?reason=Wrong weight entered", headers=h)).status_code == 204
    r = await _post(client, h, [w], version)
    assert r.status_code == 422 and "was voided" in r.json()["message"]
    assert (await client.get(f"{URL}/candidates", headers=h, params={"product_ids": [w]})).json()["items"][0][
        "printable"] is False


async def test_sold_then_sale_cancelled_is_printable_again_as_a_reprint(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h)
    [w] = await _weight(client, h)
    first = await _ok(await _post(client, h, [w], version))
    cust = await customer(client, h)
    sale = await saved(client, h, bill(cust, [w]))
    r = await _post(client, h, [w], version)
    assert r.status_code == 422 and "has been sold" in r.json()["message"]
    r = await cancel(client, h, sale["id"], items_returned=True)
    assert r.status_code in (200, 201), r.text
    assert (await _product(w)).status == "in_stock"
    again = await _ok(await _post(client, h, [w], version))
    assert again["labels"][0]["action"] == "reprint"
    assert [a for a, _ in await _log_rows(w)] == ["print", "reprint"]
    assert first["labels"][0]["tag_number"] == again["labels"][0]["tag_number"]   # never renumbered


# ================================================================== classification and permissions
async def test_first_print_then_reprint_and_mixed_batches(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h)
    a, b = await _weight(client, h, 2)
    assert (await _ok(await _post(client, h, [a], version)))["labels"][0]["action"] == "print"
    body = await _ok(await _post(client, h, [a, b], version, reason="Label torn"))
    assert [(lb["product_id"], lb["action"]) for lb in body["labels"]] == [(a, "reprint"), (b, "print")]
    assert body["reason"] == "Label torn"

    _uid, print_only = await _employee(client, h, [PRINT])
    _uid, reprint_only = await _employee(client, h, [REPRINT])
    c, d = await _weight(client, h, 2)
    before = await _counts()
    r = await _post(client, print_only, [a, c], version)                       # a is a reprint now
    assert r.status_code == 403 and r.json()["details"]["labels"] == [
        {"product_id": a, "tag_number": (await _product(a)).tag_number, "action": "reprint",
         "missing_permission": REPRINT}]
    r = await _post(client, reprint_only, [a, c], version)                     # c would be a first print
    assert r.status_code == 403 and r.json()["details"]["labels"][0]["missing_permission"] == PRINT
    assert await _counts() == before                                            # the whole batch refused
    assert (await _ok(await _post(client, print_only, [c], version)))["labels"][0]["action"] == "print"
    assert (await _ok(await _post(client, reprint_only, [c], version)))["labels"][0]["action"] == "reprint"
    _uid, both = await _employee(client, h, [PRINT, REPRINT])
    body = await _ok(await _post(client, both, [a, d], version))
    assert [lb["action"] for lb in body["labels"]] == ["reprint", "print"]


async def test_a_client_cannot_choose_the_classification_or_label_data(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h)
    [w] = await _weight(client, h)
    r = await client.post(f"{URL}/requests", headers={**h, "Idempotency-Key": _key()},
                          json={"config_version": version, "product_ids": [w], "action": "print",
                                "labels": [{"tag_number": "99999999"}]})
    assert r.status_code == 422 and await _log_rows(w) == []


async def test_request_validation(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h)
    [w] = await _weight(client, h)
    cases = [
        ({"config_version": version, "product_ids": []}, "product_ids"),
        ({"config_version": version, "product_ids": [w, w]}, "product_ids"),
        ({"config_version": version, "product_ids": list(range(1, 202))}, "product_ids"),
        ({"config_version": version, "product_ids": [0]}, "product_ids"),
        ({"config_version": version, "product_ids": [w], "reason": "x" * 201}, "reason"),
        ({"config_version": version, "product_ids": [w], "reason": "bad\x07bell"}, "reason"),
        ({"config_version": -1, "product_ids": [w]}, "config_version"),
    ]
    before = await _counts()
    for body, field in cases:
        r = await client.post(f"{URL}/requests", headers={**h, "Idempotency-Key": _key()}, json=body)
        assert r.status_code == 422 and field in r.json()["details"]["field_errors"], (body, r.text)
    for hdr in ({}, {"Idempotency-Key": "short"}, {"Idempotency-Key": "has space in it"}):
        r = await client.post(f"{URL}/requests", headers={**h, **hdr}, json={"config_version": version,
                                                                            "product_ids": [w]})
        assert r.status_code == 422 and "Idempotency-Key" in r.json()["details"]["field_errors"], r.text
    assert await _counts() == before
    body = await _ok(await _post(client, h, [w], version, reason="   "))
    assert body["reason"] is None


async def test_permissions_per_endpoint(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h)
    [w] = await _weight(client, h)
    accepted = await _ok(await _post(client, h, [w], version))
    rid = accepted["request_id"]
    reads = [("GET", f"{URL}/requests"), ("GET", f"{URL}/requests/{rid}"), ("GET", f"{URL}/log"),
             ("GET", "/api/tag-print/config/versions"), ("GET", f"/api/tag-print/config/versions/{version}")]
    page = [("GET", f"{URL}/layout"), ("GET", f"{URL}/candidates?product_ids={w}")]
    for method, path in reads + page + [("POST", f"{URL}/requests"), ("POST", f"{URL}/requests/test")]:
        assert (await client.request(method, path, json={})).status_code == 401, path
    for perms in ([], ["print_settings:manage"], ["inventory:read", "inventory:update", "sale:read"]):
        _uid, eh = await _employee(client, h, perms)
        for method, path in reads + page:
            assert (await client.request(method, path, headers=eh)).status_code == 403, (perms, path)
        assert (await _post(client, eh, [w], version)).status_code == 403
        assert (await _post_test(client, eh, version)).status_code == 403
    _uid, logr = await _employee(client, h, [LOG])
    for method, path in reads:
        assert (await client.request(method, path, headers=logr)).status_code == 200, path
    assert (await client.get(f"{URL}/layout", headers=logr)).status_code == 403
    assert (await _post(client, logr, [w], version)).status_code == 403
    _uid, settings_only = await _employee(client, h, ["tag_print_settings:manage"])
    assert (await _post_test(client, settings_only, version)).status_code == 403   # test label needs print
    _uid, reprint_only = await _employee(client, h, [REPRINT])
    assert (await _post_test(client, reprint_only, version)).status_code == 403
    assert (await client.get(f"{URL}/layout", headers=reprint_only)).status_code == 200
    # The new codes grant nothing in the Bill Print Configuration.
    _uid, all_print = await _employee(client, h, [PRINT, REPRINT, LOG])
    billcfg = (await client.get("/api/print-settings/sale_invoice", headers=h)).json()
    r = await client.put("/api/print-settings/sale_invoice", headers=all_print,
                         json={"base_version": billcfg["version"], "settings": billcfg["settings"]})
    assert r.status_code == 403


# ================================================================== configuration version
async def test_configuration_must_be_set_up_and_current(client, admin_token):
    h = _h(admin_token)
    [w] = await _weight(client, h)
    unmeasured = await _configure(client, h, measured=False)
    before = await _counts()
    for r in (await _post(client, h, [w], unmeasured), await _post_test(client, h, unmeasured),
              await client.get(f"{URL}/layout", headers=h)):
        assert r.status_code == 409 and r.json()["code"] == "tag_print_not_configured", r.text
    old = await _configure(client, h)
    new = await _configure(client, h, shop="NEW")
    r = await _post(client, h, [w], old)
    assert r.status_code == 409 and r.json()["code"] == "config_version_stale"
    assert r.json()["details"]["current_version"] == new
    assert (await _post_test(client, h, old)).json()["code"] == "config_version_stale"
    assert await _counts() == before
    layout = (await client.get(f"{URL}/layout", headers=h)).json()
    assert layout["version"] == new and layout["shop"] == {"shop_code": "NEW"}
    body = await _ok(await _post(client, h, [w], new))
    assert body["config_version"] == new and body["labels"][0]["values"]["shop_code"] == "NEW"


# ================================================================== idempotency
async def test_a_retry_replays_the_original_result_even_after_changes(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h, shop="ONE")
    [w] = await _weight(client, h)
    k = _key()
    first = await _post(client, h, [w], version, key=k, reason="New stock")
    original = await _ok(first)
    snap, counts = await _snapshot(), await _counts()
    again = await _post(client, h, [w], version, key=k, reason="New stock")
    assert again.status_code == 200 and again.headers.get("Idempotent-Replayed") == "true"
    replay = again.json()
    assert replay["replayed"] is True and {**replay, "replayed": False} == original
    assert await _counts() == counts and await _snapshot() == snap
    # Still the original after a newer configuration and after the item was sold.
    await _configure(client, h, shop="TWO")
    cust = await customer(client, h)
    await saved(client, h, bill(cust, [w]))
    later = await _ok(await _post(client, h, [w], version, key=k, reason="New stock"), status=200)
    assert {**later, "replayed": False} == original and later["config_version"] == version
    # The stored response holds the request id, the time, the version and the label data.
    async with AsyncSessionLocal() as s:
        row = await s.get(TagPrintRequest, original["request_id"])
        assert {**row.response, "replayed": False} == {**original, "requested_at": row.response["requested_at"]}
        assert row.response["request_id"] == row.id and row.config_version == version


async def test_the_same_key_with_another_body_or_user_is_refused_without_disclosure(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h)
    a, b = await _weight(client, h, 2)
    k = _key()
    await _ok(await _post(client, h, [a], version, key=k))
    counts = await _counts()
    for r in (await _post(client, h, [b], version, key=k), await _post(client, h, [a], version, key=k, reason="x"),
              await _post_test(client, h, version, key=k)):
        assert r.status_code == 409 and r.json()["code"] == "request_key_reused", r.text
    _uid, other = await _employee(client, h, [PRINT, REPRINT])
    r = await _post(client, other, [a], version, key=k)
    assert r.status_code == 409 and r.json()["code"] == "request_key_reused"
    assert r.json()["details"] == {} and (await _product(a)).tag_number not in r.text
    assert await _counts() == counts


async def test_a_replay_needs_the_current_permission(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h)
    [w] = await _weight(client, h)
    uid, eh = await _employee(client, h, [PRINT, REPRINT])
    k = _key()
    await _ok(await _post(client, eh, [w], version, key=k))
    await _set_perms(client, h, uid, [REPRINT])                    # print permission withdrawn
    r = await _post(client, eh, [w], version, key=k)
    assert r.status_code == 403 and r.json()["details"]["missing_permissions"] == [PRINT]
    await _set_perms(client, h, uid, [])
    assert (await _post(client, eh, [w], version, key=k)).status_code == 403
    await _set_perms(client, h, uid, [PRINT])
    assert (await _post(client, eh, [w], version, key=k)).status_code == 200


async def test_concurrent_copies_of_one_request_record_it_once(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h)
    ids = await _weight(client, h, 3)
    k = _key()
    before = await _counts()
    rs = await asyncio.gather(*[_post(client, h, ids, version, key=k) for _ in range(5)])
    assert sorted(r.status_code for r in rs) == [200, 200, 200, 200, 201], [r.text for r in rs]
    bodies = [{**r.json(), "replayed": None} for r in rs]
    assert all(b == bodies[0] for b in bodies)
    assert await _counts() == (before[0] + 1, before[1] + 3)
    k2 = _key()
    rs = await asyncio.gather(*[_post_test(client, h, version, key=k2) for _ in range(3)])
    assert sorted(r.status_code for r in rs) == [200, 200, 201]
    assert await _counts() == (before[0] + 2, before[1] + 3)


async def test_same_key_waiting_on_the_locks_replays_the_winner(client, admin_token, print_gate):
    h = _h(admin_token)
    version = await _configure(client, h)
    [w] = await _weight(client, h)
    k = _key()
    before = await _counts()
    ra, rb, b_early = await print_gate.race(_post(client, h, [w], version, key=k), _post(client, h, [w], version, key=k))
    assert not b_early
    assert (ra.status_code, rb.status_code) == (201, 200), (ra.text, rb.text)
    assert rb.json()["request_id"] == ra.json()["request_id"]
    assert await _counts() == (before[0] + 1, before[1] + 1)


async def test_a_deliberate_second_print_is_a_separate_reprint(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h)
    [w] = await _weight(client, h)
    one = await _ok(await _post(client, h, [w], version))
    two = await _ok(await _post(client, h, [w], version))                      # a new key
    assert two["request_id"] != one["request_id"]
    assert [a for a, _ in await _log_rows(w)] == ["print", "reprint"]


async def test_a_failure_part_way_rolls_back_everything(client, admin_token, monkeypatch):
    h = _h(admin_token)
    version = await _configure(client, h)
    a, b = await _weight(client, h, 2)
    from sqlalchemy.ext.asyncio import AsyncSession
    real_flush = AsyncSession.flush

    async def flaky_flush(self, *args, **kwargs):     # the request row is already flushed by now
        if any(isinstance(o, TagPrintLog) for o in self.new):
            raise RuntimeError("simulated failure after the request row was written")
        return await real_flush(self, *args, **kwargs)

    monkeypatch.setattr(AsyncSession, "flush", flaky_flush)
    k = _key()
    before, snap = await _counts(), await _snapshot()
    with pytest.raises(RuntimeError):
        await _post(client, h, [a, b], version, key=k)
    assert await _counts() == before and await _snapshot() == snap
    monkeypatch.setattr(AsyncSession, "flush", real_flush)
    body = await _ok(await _post(client, h, [a, b], version, key=k))            # the key was not used up
    assert [lb["action"] for lb in body["labels"]] == ["print", "print"]


async def test_a_lost_race_on_a_unique_rule_is_evaluated_again(client, admin_token, monkeypatch):
    h = _h(admin_token)
    version = await _configure(client, h)
    [w] = await _weight(client, h)
    taken = await _ok(await _post_test(client, h, version))
    real, calls = printing._next_request_id, []

    async def stale_id(session):                     # the first attempt picks an id already taken
        calls.append(1)
        return taken["request_id"] if len(calls) == 1 else await real(session)

    monkeypatch.setattr(printing, "_next_request_id", stale_id)
    body = await _ok(await _post(client, h, [w], version))
    assert len(calls) == 2 and body["request_id"] != taken["request_id"]
    assert await _log_rows(w) == [("print", body["request_id"])]


# ================================================================== concurrency against inventory changes
async def test_print_in_flight_then_void_waits_for_the_print(client, admin_token, print_gate):
    h = _h(admin_token)
    version = await _configure(client, h)
    [w] = await _weight(client, h)
    ra, rb, b_early = await print_gate.race(
        _post(client, h, [w], version), client.delete(f"/api/inventory/{w}?reason=Wrong weight entered", headers=h))
    assert not b_early, "the void finished while the print held the item lock"
    assert ra.status_code == 201 and rb.status_code == 204, (ra.text, rb.text)
    assert (await _product(w)).status == "voided"
    assert [a for a, _ in await _log_rows(w)] == ["print"]                      # in stock when accepted


async def test_void_in_flight_then_print_waits_and_is_refused(client, admin_token, monkeypatch):
    h = _h(admin_token)
    version = await _configure(client, h)
    [w] = await _weight(client, h)
    g = Gate()
    orig = inv.get_product

    async def get_product(session, product_id, *, include_voided=False):
        p = await orig(session, product_id, include_voided=include_voided)
        if include_voided:                           # the void holds its purchase and item locks here
            await g.pause()
        return p

    monkeypatch.setattr(inv, "get_product", get_product)
    before = await _counts()
    ra, rb, b_early = await g.race(client.delete(f"/api/inventory/{w}?reason=Wrong weight entered", headers=h),
                                   _post(client, h, [w], version))
    assert not b_early, "the print was accepted while the void held its locks"
    assert ra.status_code == 204 and rb.status_code == 422 and "was voided" in rb.json()["message"], rb.text
    assert await _counts() == before


async def test_print_in_flight_then_sale_waits_for_the_print(client, admin_token, print_gate):
    h = _h(admin_token)
    version = await _configure(client, h)
    [w] = await _weight(client, h)
    cust = await customer(client, h)
    from tests.test_sales import save
    ra, rb, b_early = await print_gate.race(_post(client, h, [w], version), save(client, h, bill(cust, [w])))
    assert not b_early, "the sale finished while the print held its locks"
    assert ra.status_code == 201 and rb.status_code == 201, (ra.text, rb.text)
    assert (await _product(w)).status == "sold"


async def test_sale_in_flight_then_print_waits_and_is_refused(client, admin_token, monkeypatch):
    h = _h(admin_token)
    version = await _configure(client, h)
    [w] = await _weight(client, h)
    cust = await customer(client, h)
    g = Gate()
    orig = sales_service.lock_for_sale

    async def lock_for_sale(*a, **kw):
        await orig(*a, **kw)
        await g.pause()                               # the sale holds the purchase lock here

    monkeypatch.setattr(sales_service, "lock_for_sale", lock_for_sale)
    from tests.test_sales import save
    before = await _counts()
    ra, rb, b_early = await g.race(save(client, h, bill(cust, [w])), _post(client, h, [w], version))
    assert not b_early, "the print was accepted while the sale held its locks"
    assert ra.status_code == 201 and rb.status_code == 422 and "has been sold" in rb.json()["message"], rb.text
    assert await _counts() == before


async def test_purchase_cancellation_and_print_are_serialised(client, admin_token, print_gate):
    h = _h(admin_token)
    version = await _configure(client, h)
    [w] = await _weight(client, h)
    p = await _product(w)
    async with AsyncSessionLocal() as s:
        from app.modules.purchases.models import PurchaseItem
        purchase_id = (await s.get(PurchaseItem, p.purchase_item_id)).purchase_id
    ra, rb, b_early = await print_gate.race(
        _post(client, h, [w], version),
        client.post(f"/api/purchases/{purchase_id}/cancel", headers=h, json={"reason": "Goods returned to dealer"}))
    assert not b_early
    assert ra.status_code == 201, ra.text
    assert rb.status_code in (200, 201), rb.text
    assert (await _product(w)).status == "reversed"


async def test_two_first_prints_racing_record_one_print_until_its_outcome_is_known(client, admin_token, print_gate):
    h = _h(admin_token)
    version = await _configure(client, h)
    [w] = await _weight(client, h)
    ra, rb, b_early = await print_gate.race(_post(client, h, [w], version), _post(client, h, [w], version))
    assert not b_early
    assert ra.json()["labels"][0]["action"] == "print"
    assert (rb.status_code, rb.json()["code"]) == (409, "print_outcome_unresolved"), rb.text
    assert [a for a, _ in await _log_rows(w)] == ["print"]
    again = await _ok(await _post(client, h, [w], version))                    # reported: a new, deliberate request
    assert again["labels"][0]["action"] == "reprint" and [a for a, _ in await _log_rows(w)] == ["print", "reprint"]


async def test_a_racing_first_print_without_reprint_permission_is_refused(client, admin_token, print_gate):
    h = _h(admin_token)
    version = await _configure(client, h)
    [w] = await _weight(client, h)
    _uid, print_only = await _employee(client, h, [PRINT])
    before = await _counts()
    ra, rb, b_early = await print_gate.race(_post(client, h, [w], version), _post(client, print_only, [w], version))
    assert not b_early
    assert ra.status_code == 201 and rb.status_code == 409, rb.text
    r = await _post(client, print_only, [w], version)                          # the outcome is known now
    assert r.status_code == 403 and r.json()["details"]["labels"][0]["action"] == "reprint"
    assert await _counts() == (before[0] + 1, before[1] + 1)


async def test_the_database_allows_one_first_print_per_item(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h)
    [w] = await _weight(client, h)
    body = await _ok(await _post(client, h, [w], version))
    other = await _ok(await _post_test(client, h, version))
    with pytest.raises(Exception, match="(?i)unique"):
        await _sql("INSERT INTO tag_print_log (request_id, position, product_id, tag_number, action, printed_values) "
                   "VALUES (:r, 1, :p, 'x', 'print', '{}')", r=other["request_id"], p=w)
    assert [a for a, _ in await _log_rows(w)] == ["print"] and body["labels"][0]["action"] == "print"


# ================================================================== test label
async def test_test_label_request(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h, shop="SMJ")
    _uid, print_only = await _employee(client, h, [PRINT])
    snap, (req_before, log_before) = await _snapshot(), await _counts()
    k = _key()
    body = await _ok(await _post_test(client, print_only, version, key=k))
    assert body["kind"] == "test" and body["test_only"] is True and body["marking"] == "TEST ONLY"
    [label] = body["labels"]
    assert label["product_id"] is None and label["action"] == "test" and label["tag_number"] == "TEST ONLY"
    assert label["values"]["qr_code"] == "TEST ONLY" and label["values"]["shop_code"] == "SMJ"
    assert await _counts() == (req_before + 1, log_before)                     # no inventory history row
    assert await _snapshot() == snap                                            # no inventory change
    assert (await _post_test(client, print_only, version, key=k)).status_code == 200
    # Find the Asset cannot resolve the test identifier.
    assert (await client.get("/api/inventory/asset/TEST ONLY", headers=h)).status_code == 404
    hist = (await client.get(f"{URL}/requests", headers=h, params={"kind": "test"})).json()
    assert hist["items"][0]["request_id"] == body["request_id"] and hist["items"][0]["label_count"] == 1
    assert (await client.get(f"{URL}/log", headers=h, params={"tag_number": "TEST ONLY"})).json()["total"] == 0


async def test_test_label_refused_if_an_item_carries_the_test_identifier(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h)
    nt = await _nontag(client, h)
    original = (await _product(nt)).tag_number
    await _sql("UPDATE products SET tag_number = ' test only ' WHERE id = :i", i=nt)   # a hand-typed pre-P1 tag
    try:
        before = await _counts()
        r = await _post_test(client, h, version)
        assert r.status_code == 409 and r.json()["code"] == "test_identifier_in_use", r.text
        assert await _counts() == before
    finally:
        await _sql("UPDATE products SET tag_number = :t WHERE id = :i", t=original, i=nt)


# ================================================================== history and audit
async def test_history_keeps_exact_snapshots_after_status_and_master_changes(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h, enable=ALL)
    a, b = await _weight(client, h, 2)
    body = await _ok(await _post(client, h, [a, b], version, reason="Opening stock"))
    rid = body["request_id"]
    p = await _product(a)
    assert (await client.delete(f"/api/inventory/{a}?reason=Wrong weight entered", headers=h)).status_code == 204
    cust = await customer(client, h)
    await saved(client, h, bill(cust, [b]))
    old_name = p.category.name
    await _sql("UPDATE product_categories SET name = :n WHERE id = :i", n=old_name + " RENAMED", i=p.category_id)
    try:
        detail = (await client.get(f"{URL}/requests/{rid}", headers=h)).json()
        assert detail["config_version"] == version and detail["reason"] == "Opening stock"
        assert [(lb["product_id"], lb["current_status"]) for lb in detail["labels"]] == [(a, "voided"), (b, "sold")]
        assert [lb["values"] for lb in detail["labels"]] == [lb["values"] for lb in body["labels"]]
        assert detail["labels"][0]["values"]["product"] == old_name                # the snapshot, not today's name
        log = (await client.get(f"{URL}/log", headers=h, params={"tag_number": f"  {p.tag_number.lower()} "})).json()
        assert log["total"] == 1 and log["items"][0]["current_status"] == "voided"
        assert log["items"][0]["values"] == body["labels"][0]["values"]
        assert log["items"][0]["action"] == "print" and log["items"][0]["user_name"]
        reqs = (await client.get(f"{URL}/requests", headers=h, params={"page_size": 200})).json()
        mine = next(i for i in reqs["items"] if i["request_id"] == rid)
        assert (mine["label_count"], mine["print_count"], mine["reprint_count"]) == (2, 2, 0)
    finally:
        await _sql("UPDATE product_categories SET name = :n WHERE id = :i", n=old_name, i=p.category_id)
    assert (await client.get(f"{URL}/requests/99999999", headers=h)).status_code == 404


async def test_history_rows_are_append_only(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h)
    [w] = await _weight(client, h)
    rid = (await _ok(await _post(client, h, [w], version)))["request_id"]
    counts = await _counts()
    for stmt in (f"UPDATE tag_print_requests SET reason = 'x' WHERE id = {rid}",
                 f"DELETE FROM tag_print_requests WHERE id = {rid}", "DELETE FROM tag_print_requests",
                 f"UPDATE tag_print_log SET action = 'reprint' WHERE request_id = {rid}",
                 f"DELETE FROM tag_print_log WHERE request_id = {rid}", "DELETE FROM tag_print_log"):
        with pytest.raises(Exception, match="append-only"):
            await _sql(stmt)
    assert await _counts() == counts


@pytest.mark.skipif(not IS_POSTGRES, reason="TRUNCATE exists only on PostgreSQL: set TEST_POSTGRES_URL")
async def test_postgresql_refuses_truncate_of_the_print_history(client, admin_token):
    for table in ("tag_print_log", "tag_print_requests"):
        with pytest.raises(Exception, match="append-only"):
            await _sql(f"TRUNCATE {table} CASCADE")


async def test_printing_changes_nothing_else_and_writes_no_general_audit_entry(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h)
    a, b = await _weight(client, h, 2)
    snap = await _snapshot()
    k = _key()
    await _ok(await _post(client, h, [a, b], version, key=k))                  # print
    await _ok(await _post(client, h, [a, b], version, key=k), status=200)      # replay
    await _ok(await _post(client, h, [a], version))                            # reprint
    await _ok(await _post_test(client, h, version))                            # test label
    assert (await _post(client, h, [a], version - 1)).status_code == 409       # refused
    assert await _snapshot() == snap      # items, purchases, sales, counter, versions, Bill Print, audit_logs


async def test_no_wording_claims_a_physical_print(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h)
    [w] = await _weight(client, h)
    r = await _post(client, h, [w], version)
    text_out = r.text.lower()
    for claim in ("printed successfully", "print succeeded", "print complete", "was printed"):
        assert claim not in text_out


# ================================================================== deadlocks and lock timeouts
# PostgreSQL is NOT available here. The checks below are (1) OFFLINE: the real asyncpg error classes
# through SQLAlchemy's real asyncpg adapter translation, and (2) SIMULATED: that exact PostgreSQL
# exception raised from inside the driver call of a real request on the SQLite test database.
# Only the SQLite lock timeout further down is a live database lock.
def _pg_error(name: str) -> DBAPIError:
    """The exception SQLAlchemy raises on PostgreSQL+asyncpg for the server error ``name``, built
    offline through the adapter's own translation (as ``AsyncAdapt_asyncpg_cursor`` raises it)."""
    import asyncpg
    from sqlalchemy.dialects.postgresql.asyncpg import AsyncAdapt_asyncpg_connection, AsyncAdapt_asyncpg_dbapi
    adapter = object.__new__(AsyncAdapt_asyncpg_connection)
    adapter.dbapi = AsyncAdapt_asyncpg_dbapi(asyncpg)
    adapter._connection = SimpleNamespace(is_closed=lambda: False)
    try:
        adapter._handle_exception(getattr(asyncpg.exceptions, name)(f"simulated {name}"))
    except adapter.dbapi.Error as translated:
        return DBAPIError.instance("UPDATE products SET updated_at=products.updated_at WHERE products.id = $1::INTEGER",
                                   (1,), translated, adapter.dbapi.Error)
    raise AssertionError(f"{name} was not translated")


@pytest.mark.parametrize("name, state", [("DeadlockDetectedError", "40P01"), ("LockNotAvailableError", "55P03"),
                                         ("SerializationError", "40001")])
async def test_postgresql_lock_errors_are_database_busy_offline(name, state):
    """OFFLINE: a PostgreSQL deadlock / lock timeout / serialisation failure is a plain DBAPIError
    (never an IntegrityError, so it is not retried as a lost race) that the app reports as 503."""
    err = _pg_error(name)
    assert err.orig.sqlstate == state and not isinstance(err, IntegrityError) and is_lock_timeout(err)


async def test_postgresql_unique_violation_is_a_lost_race_offline():
    """OFFLINE: losing the "one first print" or request-key race on PostgreSQL is an IntegrityError,
    which the request rolls back and evaluates again (never a 503)."""
    err = _pg_error("UniqueViolationError")
    assert isinstance(err, IntegrityError) and err.orig.sqlstate == "23505" and not is_lock_timeout(err)


@contextlib.contextmanager
def _fail_inside_driver(prefix: str, nth: int, error: Exception):
    """Raise ``error`` from inside the driver call of the nth statement starting with ``prefix``, as
    the database itself would; every statement is recorded."""
    seen: list[str] = []

    def hook(_cursor, statement, _params, _context):
        seen.append(statement)
        if statement.lstrip().upper().startswith(prefix) and sum(
                x.lstrip().upper().startswith(prefix) for x in seen) == nth:
            raise error
        return False

    for name in ("do_execute", "do_executemany"):
        event.listen(engine.sync_engine, name, hook)
    try:
        yield seen
    finally:
        for name in ("do_execute", "do_executemany"):
            event.remove(engine.sync_engine, name, hook)


@pytest.mark.parametrize("stage", ["while_locking", "after_the_request_row"])
async def test_a_deadlock_rolls_back_everything_and_the_key_stays_usable(client, admin_token, stage):
    """SIMULATED PostgreSQL deadlock on two Non-Tag Entry items (the documented case): raised while
    the second item is being locked, or after the request row was inserted. Either way: 503
    database_busy, no request or label row, no inventory or Tag Number change, and the same key
    then records the request once."""
    h = _h(admin_token)
    version = await _configure(client, h)
    a, b = await _nontag(client, h), await _nontag(client, h)
    k = _key()
    before, snap = await _counts(), await _snapshot()
    prefix, nth = ("UPDATE PRODUCTS", 2) if stage == "while_locking" else ("INSERT INTO TAG_PRINT_LOG", 1)
    with _fail_inside_driver(prefix, nth, _pg_error("DeadlockDetectedError")) as seen:
        r = await _post(client, h, [a, b], version, key=k)
    assert r.status_code == 503, r.text
    assert r.json()["code"] == "database_busy" and "Nothing was saved" in r.json()["message"]
    assert r.headers.get("retry-after") == "2"
    if stage == "after_the_request_row":
        assert any(x.lstrip().upper().startswith("INSERT INTO TAG_PRINT_REQUESTS") for x in seen)
    assert await _counts() == before and await _snapshot() == snap
    assert await _log_rows(a) == [] and await _log_rows(b) == []

    first = await _ok(await _post(client, h, [a, b], version, key=k))          # the key was not used up
    assert first["replayed"] is False and [lb["action"] for lb in first["labels"]] == ["print", "print"]
    again = await _ok(await _post(client, h, [a, b], version, key=k), 200)
    assert again == {**first, "replayed": True}
    assert await _counts() == (before[0] + 1, before[1] + 2)


@pytest.mark.skipif(IS_POSTGRES, reason="holds the SQLite database write lock")
async def test_a_real_sqlite_lock_timeout_records_nothing_and_the_key_stays_usable(client, admin_token):
    """LIVE (SQLite): another connection holds the write lock past the 5 s busy timeout."""
    h = _h(admin_token)
    version = await _configure(client, h)
    a = await _nontag(client, h)
    k = _key()
    before, snap = await _counts(), await _snapshot()
    async with engine.connect() as holder:
        await holder.execute(text("UPDATE tag_number_counter SET id = id"))    # takes the write lock, changes nothing
        started = time.monotonic()
        r = await _post(client, h, [a], version, key=k)
        waited = time.monotonic() - started
        await holder.rollback()
    assert r.status_code == 503 and r.json()["code"] == "database_busy", r.text
    assert waited >= 4                                                          # it really waited for the lock
    assert await _counts() == before and await _snapshot() == snap
    body = await _ok(await _post(client, h, [a], version, key=k))
    assert body["labels"][0]["action"] == "print"


# ================================================================== permission paths
async def test_replays_need_every_current_permission_and_disclose_nothing_to_others(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h)
    a, b = await _weight(client, h, 2)
    await _ok(await _post(client, h, [a], version))                            # a has its first print
    uid, eh = await _employee(client, h, [PRINT, REPRINT])
    k, kt = _key(), _key()
    mixed = await _ok(await _post(client, eh, [a, b], version, key=k))
    assert [lb["action"] for lb in mixed["labels"]] == ["reprint", "print"]
    test = await _ok(await _post_test(client, eh, version, key=kt))
    counts = await _counts()

    for perms, missing in (([PRINT], [REPRINT]), ([REPRINT], [PRINT])):        # a mixed replay needs both
        await _set_perms(client, h, uid, perms)
        r = await _post(client, eh, [a, b], version, key=k)
        assert r.status_code == 403 and r.json()["details"] == {"missing_permissions": missing}, r.text
    r = await _post_test(client, eh, version, key=kt)                          # reprint only: no test label
    assert r.status_code == 403 and "labels" not in r.json() and "TEST ONLY" not in r.text
    await _set_perms(client, h, uid, [PRINT, REPRINT])
    assert await _ok(await _post(client, eh, [a, b], version, key=k), 200) == {**mixed, "replayed": True}
    assert await _ok(await _post_test(client, eh, version, key=kt), 200) == {**test, "replayed": True}

    body = {"config_version": version, "product_ids": [a, b]}
    for headers in ({"Idempotency-Key": k}, {"Idempotency-Key": k, "Authorization": "Bearer not-a-token"}):
        r = await client.post(f"{URL}/requests", headers=headers, json=body)
        assert r.status_code == 401 and "labels" not in r.text                 # no replay without sign-in
    _uid, other = await _employee(client, h, [PRINT, REPRINT])
    tags = [(await _product(p)).tag_number for p in (a, b)]
    for r in (await _post(client, other, [a, b], version, key=k), await _post_test(client, other, version, key=kt),
              await _post(client, h, [a, b], version, key=k), await _post_test(client, h, version, key=kt)):
        assert r.status_code == 409 and r.json()["code"] == "request_key_reused", r.text
        assert r.json()["details"] == {} and "labels" not in r.json()
        assert not any(t in r.text for t in tags) and "TEST ONLY" not in r.text
        assert str(mixed["request_id"]) not in r.json()["message"]
    assert await _counts() == counts


# ================================================================== test-label isolation
@pytest.mark.parametrize("stored", ["TEST ONLY", "test only", " Test Only "])
async def test_test_label_refused_if_even_a_voided_item_carries_the_test_identifier(client, admin_token, stored):
    h = _h(admin_token)
    version = await _configure(client, h)
    await _ok(await _post_test(client, h, version))                            # no clash yet
    [w] = await _weight(client, h)
    r = await client.delete(f"/api/inventory/{w}?reason=Entered by mistake", headers=h)
    assert r.status_code in (200, 204), r.text
    voided = await _product(w)
    assert voided.status == "voided" and voided.is_deleted
    original = voided.tag_number
    await _sql("UPDATE products SET tag_number = :t WHERE id = :i", t=stored, i=w)   # a hand-typed pre-P1 tag
    try:
        before = await _counts()
        r = await _post_test(client, h, version)                               # checked on every new request
        assert r.status_code == 409 and r.json()["code"] == "test_identifier_in_use", r.text
        assert await _counts() == before
    finally:
        await _sql("UPDATE products SET tag_number = :t WHERE id = :i", t=original, i=w)
    await _ok(await _post_test(client, h, version))


async def test_the_test_identifier_resolves_to_no_item_anywhere(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h)
    body = await _ok(await _post_test(client, h, version))
    assert body["labels"][0]["values"]["qr_code"] == "TEST ONLY"               # exactly, no prefix or suffix
    for path in ("/api/inventory/asset/TEST ONLY", "/api/sales/sellable?tag=TEST ONLY",
                 "/api/sales/own-product?tag=TEST ONLY"):
        r = await client.get(path, headers=h)
        assert r.status_code != 200 or not r.json().get("product_id"), (path, r.text)
    assert (await client.get(f"{URL}/log", headers=h, params={"tag_number": "TEST ONLY"})).json()["total"] == 0


async def test_a_qr_only_test_label_still_carries_the_test_marking(client, admin_token):
    """With Tag No. and every other text field switched off, no label value is human-readable text
    saying TEST ONLY: the request still carries ``test_only`` and ``marking`` for the renderer (P5)."""
    h = _h(admin_token)
    version = await _configure(client, h, shop="", disable=[k for k in ALL if k != "qr_code"])
    body = await _ok(await _post_test(client, h, version))
    assert body["test_only"] is True and body["marking"] == "TEST ONLY"
    [label] = body["labels"]
    assert label["values"] == {"qr_code": "TEST ONLY"} and label["tag_number"] == "TEST ONLY"
    detail = (await client.get(f"{URL}/requests/{body['request_id']}", headers=h)).json()
    assert detail["kind"] == "test" and detail["test_only"] is True


async def test_an_item_created_after_the_first_read_is_locked_before_its_check(client, admin_token, monkeypatch):
    """A request naming an id that does not exist yet, created between the first read and the locks:
    the item is still locked before its eligibility is checked.

    P5: on SQLite the physical guard (the first statement) takes the database write lock, so no
    other writer can create an item mid-request; on PostgreSQL the guard is a row lock that does not
    block item creation. To keep exercising that interleaving here, this test reads the generation
    without taking the guard (the request still records the correct generation)."""
    h = _h(admin_token)
    version = await _configure(client, h)

    async def read_generation(session, *, bump):
        assert bump is False
        return (await session.execute(text("SELECT state_generation FROM tag_print_physical_guard"))).scalar_one()
    monkeypatch.setattr(printing.physical, "acquire_guard", read_generation)
    a = await _nontag(client, h)
    async with AsyncSessionLocal() as s:
        future = (await s.execute(select(func.max(text("id"))).select_from(text("products")))).scalar_one() + 1
    real, calls, created = printing.lock_row, [], []

    async def lock_row(session, model, row_id, column="updated_by"):
        if not created:                                   # first lock: create the next item meanwhile
            created.append(await _nontag(client, h))
        calls.append((model.__name__, row_id))
        return await real(session, model, row_id, column)

    monkeypatch.setattr(printing, "lock_row", lock_row)
    body = await _ok(await _post(client, h, [a, future], version))
    assert created == [future]
    assert calls == [("Product", a), ("Product", future)]
    assert [(lb["product_id"], lb["action"]) for lb in body["labels"]] == [(a, "print"), (future, "print")]


@pytest.mark.asyncio
async def test_a_reloaded_page_can_ask_what_became_of_its_request(client, admin_token):
    """E2: read-only, the caller's own requests only; a retry with the same key then replays."""
    h = _h(admin_token)
    version = await _configure(client, h)
    [w] = await _weight(client, h)
    _uid, eh = await _employee(client, h, [PRINT])
    k = _key()

    async def ask(headers, key=k):
        return await client.get(f"{URL}/requests/status", headers={**headers, "Idempotency-Key": key})
    assert (await ask(eh)).json() == {"recorded": False}
    done = await _ok(await _post(client, eh, [w], version, key=k))
    counts = await _counts()
    r = await ask(eh)
    assert r.status_code == 200 and {f: r.json()[f] for f in ("recorded", "request_id", "kind", "label_count", "config_version")} == {
        "recorded": True, "request_id": done["request_id"], "kind": "labels", "label_count": 1, "config_version": version}
    other = await ask(h)                                                        # not even to the Admin
    assert other.status_code == 409 and other.json()["code"] == "request_key_reused" and not other.json()["details"]
    assert (await client.get(f"{URL}/requests/status", headers=eh)).status_code == 422                      # no key
    _uid, nobody = await _employee(client, h, ["tag_print_log:read"])
    assert (await ask(nobody)).status_code == 403
    replay = await _post(client, eh, [w], version, key=k)
    assert replay.status_code == 200 and replay.json()["request_id"] == done["request_id"]
    assert await _counts() == counts

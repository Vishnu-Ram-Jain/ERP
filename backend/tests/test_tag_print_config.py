"""Tag Printing P3: Tag Print Configuration storage, validation and Settings API (Design v5).

The test database is shared by the whole session, so every test starts from the CURRENT saved
version (whatever earlier tests saved) instead of assuming version 0. Version 0 itself is checked
on a throw-away database of its own.
"""
import asyncio
import copy
import json
import math
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.audit.models import AuditLog
from app.core.config import settings
from app.core.database import AsyncSessionLocal, Base, engine
from app.modules.print_settings.models import PrintSetting
from app.modules.tag_print import catalog, router as tp_router, service
from app.modules.tag_print.models import APPEND_ONLY_MESSAGE, TagPrintConfigVersion
from app.rbac.models import User
from app.rbac.permissions import PERMISSION_CATALOG
from tests.test_purchase_transaction_type import _h
from tests.test_tagging_hardening import _employee

pytestmark = pytest.mark.asyncio

URL = "/api/tag-print/config"
DEFAULT_ON = ["qr_code", "shop_code", "product", "pcs", "tag_number", "subproduct", "mrp", "gross_wt"]
DEFAULT_OFF = ["net_wt", "purity", "item_name", "section", "huid"]


async def _get(client, h) -> dict:
    r = await client.get(URL, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def _put(client, h, config: dict, base: int):
    return await client.put(URL, headers=h, json={"base_version": base, "config": config})


async def _save(client, h, mutate=None) -> dict:
    cur = await _get(client, h)
    cfg = copy.deepcopy(cur["config"])
    if mutate:
        mutate(cfg)
    r = await _put(client, h, cfg, cur["version"])
    assert r.status_code == 200, r.text
    return r.json()


async def _rows() -> int:
    async with AsyncSessionLocal() as s:
        return (await s.execute(select(func.count()).select_from(TagPrintConfigVersion))).scalar_one()


async def _admin_id() -> int:
    async with AsyncSessionLocal() as s:
        return (await s.execute(select(User.id).where(User.username == settings.seed_admin_username))).scalar_one()


def _fields(cfg):
    return cfg["template"]["fields"]


# --- defaults ----------------------------------------------------------------------------------

async def test_the_approved_default_template():
    cfg = catalog.default_config()
    f = _fields(cfg)
    assert list(f) == DEFAULT_ON + DEFAULT_OFF                       # exactly the catalogue, in order
    assert [k for k in f if f[k]["enabled"]] == DEFAULT_ON            # the eight approved defaults
    assert [k for k in f if not f[k]["enabled"]] == DEFAULT_OFF       # optional, off
    assert "size" not in f                                            # P2 (Size) is not approved
    captions = {k: v.get("caption") for k, v in f.items() if k != "qr_code"}
    assert captions == {"shop_code": "", "product": "", "pcs": "Pcs", "tag_number": "", "subproduct": "",
                        "mrp": "MRP", "gross_wt": "G.Wt", "net_wt": "N.Wt", "purity": "Purity",
                        "item_name": "", "section": "", "huid": "HUID"}          # D9, D10
    assert cfg["shop"] == {"shop_code": ""}                           # D5: blank, never assumed
    assert cfg["physical"] == {"label_width_mm": None, "label_height_mm": None, "flag_split_mm": None,
                               "gap_mm": None, "offset_x_mm": 0.0, "offset_y_mm": 0.0}   # P0 pending
    assert f["mrp"]["enabled"] and catalog.BY_KEY["mrp"].has_source              # P4a: the Sale Rate
    parsed = catalog.validate(cfg)
    assert catalog.dump(parsed) == cfg                                # stored form round-trips exactly
    assert [w["code"] for w in catalog.warnings(parsed)] == ["shop_code_blank", "label_size_not_set"]
    assert catalog.default_config() is not catalog.default_config()   # fresh copies, never shared


async def test_version_0_is_the_defaults_and_the_table_is_append_only_on_a_model_built_schema():
    """A schema built from the models (as the tests and a fresh install do) has the same
    append-only triggers as a migrated one; an empty table reads as version 0 = defaults."""
    with tempfile.TemporaryDirectory() as tmp:
        engine = create_async_engine(f"sqlite+aiosqlite:///{Path(tmp) / 'fresh.db'}")
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
                triggers = {r[0] for r in await conn.execute(text("SELECT name FROM sqlite_master WHERE type='trigger'"))}
            assert {"tag_print_config_versions_no_update", "tag_print_config_versions_no_delete"} <= triggers
            async with async_sessionmaker(engine, expire_on_commit=False)() as s:
                out = await tp_router._out(s)
            assert (out.version, out.saved_at, out.saved_by_user_id, out.config_sha256) == (0, None, None, None)
            assert out.config == catalog.default_config()
            assert out.defaults == {"template": catalog.default_template()}
            assert [c.key for c in out.catalog] == DEFAULT_ON + DEFAULT_OFF
            assert [w.code for w in out.warnings] == ["shop_code_blank", "label_size_not_set"]
            assert out.limits == catalog.limits_out() and out.limits["provisional"] is True
        finally:
            await engine.dispose()


async def test_get_returns_the_saved_configuration_catalogue_and_defaults(client, admin_token):
    h = _h(admin_token)
    body = await _get(client, h)
    assert set(body) == {"version", "saved_at", "saved_by_user_id", "saved_by_name", "config_sha256", "config",
                         "defaults", "catalog", "warnings", "limits"}
    assert body["defaults"] == {"template": catalog.default_template()}
    mrp = next(c for c in body["catalog"] if c["key"] == "mrp")
    assert mrp["has_source"] is True and mrp["default_enabled"] is True and mrp["default_caption"] == "MRP"
    assert "Sale Rate" in mrp["source"] and "₹0.00" in mrp["source"]        # P4a
    assert all(c["has_source"] for c in body["catalog"])
    catalog.validate(body["config"])                                   # always a valid configuration


# --- saving, snapshots, reconstruction -------------------------------------------------------------

async def test_save_creates_an_immutable_reconstructable_snapshot_and_audits_it(client, admin_token):
    h = _h(admin_token)
    before = await _get(client, h)

    def change(cfg):
        cfg["shop"]["shop_code"] = "  TST  "                           # stored trimmed
        _fields(cfg)["tag_number"]["size_pt"] = 10.5
        _fields(cfg)["net_wt"]["enabled"] = True
        _fields(cfg)["net_wt"].update(flag="left", x=51.0, y=70.0, w=46.0, h=25.0)
        _fields(cfg)["pcs"]["enabled"] = False
    saved = await _save(client, h, change)
    v = saved["version"]
    assert v == before["version"] + 1
    assert saved["config"]["shop"]["shop_code"] == "TST"
    assert _fields(saved["config"])["tag_number"]["size_pt"] == 10.5
    assert saved["config_sha256"] == catalog.sha256(saved["config"])
    assert saved["saved_by_name"] and saved["saved_at"]

    one = (await client.get(f"{URL}/versions/{v}", headers=h)).json()
    assert one["config"] == saved["config"] and one["config_sha256"] == saved["config_sha256"]
    assert (one["version"], one["base_version"], one["config_schema"]) == (v, v - 1, 1)
    assert catalog.sha256(one["config"]) == one["config_sha256"]       # exact reconstruction
    assert catalog.dump(catalog.validate(one["config"])) == one["config"]

    page = (await client.get(f"{URL}/versions", headers=h, params={"page": 1, "page_size": 5})).json()
    assert page["items"][0]["version"] == v and page["total"] >= v
    assert [i["version"] for i in page["items"]] == sorted((i["version"] for i in page["items"]), reverse=True)

    async with AsyncSessionLocal() as s:
        audit = (await s.execute(select(AuditLog).where(AuditLog.entity_type == "tag_print_config",
                                                        AuditLog.entity_id == v))).scalar_one()
    assert audit.action == "tag_print_config.save"
    assert audit.after == {"version": v, "config": saved["config"], "config_sha256": saved["config_sha256"]}
    if before["version"]:
        assert audit.before["version"] == before["version"] and audit.before["config"] == before["config"]

    # A later save never touches the earlier snapshot.
    await _save(client, h, lambda cfg: cfg["shop"].update(shop_code="TS2"))
    again = (await client.get(f"{URL}/versions/{v}", headers=h)).json()
    assert again == one


async def test_saved_versions_cannot_be_changed_or_deleted(client, admin_token):
    h = _h(admin_token)
    v = (await _save(client, h))["version"]
    rows = await _rows()
    for stmt in ("UPDATE tag_print_config_versions SET config_sha256 = 'x' WHERE version = :v",
                 "UPDATE tag_print_config_versions SET config_sha256 = 'x'",
                 "DELETE FROM tag_print_config_versions WHERE version = :v",
                 "DELETE FROM tag_print_config_versions"):                # emptying the table
        async with AsyncSessionLocal() as s:
            with pytest.raises(Exception, match="append-only"):
                await s.execute(text(stmt), {"v": v})
            await s.rollback()
    async with AsyncSessionLocal() as s:
        row = (await s.execute(select(TagPrintConfigVersion).where(TagPrintConfigVersion.version == v))).scalar_one()
    assert row.config_sha256 == catalog.sha256(row.config)
    assert await _rows() == rows
    assert "append-only" in APPEND_ONLY_MESSAGE


@pytest.mark.skipif(engine.dialect.name != "postgresql", reason="TRUNCATE exists only on PostgreSQL: set TEST_POSTGRES_URL")
async def test_postgresql_refuses_truncate(client, admin_token):
    await _save(client, _h(admin_token))
    rows = await _rows()
    async with AsyncSessionLocal() as s:
        with pytest.raises(Exception, match="append-only"):
            await s.execute(text("TRUNCATE tag_print_config_versions"))
        await s.rollback()
    assert await _rows() == rows


async def test_the_database_refuses_a_version_that_does_not_follow_its_base():
    async with AsyncSessionLocal() as s:
        latest = await service.latest_row(s)
        nxt = (latest.version if latest else 0) + 1
        s.add(TagPrintConfigVersion(version=nxt, base_version=nxt - 2, config_schema=1,
                                    config=catalog.default_config(),
                                    config_sha256=catalog.sha256(catalog.default_config()),
                                    saved_by_user_id=await _admin_id()))
        with pytest.raises(Exception, match="(?i)check constraint"):
            await s.flush()
        await s.rollback()


# --- validation --------------------------------------------------------------------------------

def _set(path, value):
    def f(cfg):
        node = cfg
        for p in path[:-1]:
            node = node[p]
        node[path[-1]] = value
    return f


def _del(path):
    def f(cfg):
        node = cfg
        for p in path[:-1]:
            node = node[p]
        del node[path[-1]]
    return f


def _many(*fs):
    def f(cfg):
        for g in fs:
            g(cfg)
    return f


T = ("template", "fields")
def MEASURED(cfg):                                                   # a fresh dict every time
    cfg["physical"] = {"label_width_mm": 60, "label_height_mm": 30, "flag_split_mm": 30, "gap_mm": 3,
                       "offset_x_mm": 0, "offset_y_mm": 0}

INVALID = [
    ("unknown field", _set(T + ("size",), {"enabled": True}), "template.fields.size", "'size' is not a Tag Print field."),
    ("unknown property", _set(T + ("qr_code", "caption"), "QR"), "template.fields.qr_code.caption",
     "QR Code has no setting 'caption'."),
    ("missing field", _del(T + ("mrp",)), "template.fields.mrp", "MRP: is required."),
    ("bad flag", _set(T + ("pcs", "flag"), "middle"), "template.fields.pcs.flag", None),
    ("x over 100", _set(T + ("pcs", "x"), 101), "template.fields.pcs.x", None),
    ("box outside flag", _many(_set(T + ("pcs", "x"), 60.0), _set(T + ("pcs", "w"), 50.0)), "template.fields.pcs",
     "Pcs: the box must fit inside its flag (x + w and y + h at most 100)."),
    ("zero width", _set(T + ("pcs", "w"), 0), "template.fields.pcs.w", None),
    ("two decimals", _set(T + ("pcs", "x"), 1.25), "template.fields.pcs.x",
     "Pcs position X: positions and sizes can have at most 1 decimal place."),
    ("font too small", _set(T + ("pcs", "size_pt"), 3), "template.fields.pcs.size_pt", None),
    ("font size decimals", _set(T + ("pcs", "size_pt"), 6.25), "template.fields.pcs.size_pt", None),
    ("unknown font", _set(T + ("pcs", "font"), "comic"), "template.fields.pcs.font", None),
    ("bad alignment", _set(T + ("pcs", "align"), "justify"), "template.fields.pcs.align", None),
    ("bad rotation", _set(T + ("pcs", "rotation"), 45), "template.fields.pcs.rotation", None),
    ("long caption", _set(T + ("pcs", "caption"), "x" * 21), "template.fields.pcs.caption", None),
    ("control char caption", _set(T + ("pcs", "caption"), "P\tcs"), "template.fields.pcs.caption",
     "Pcs caption: the caption can only contain printable characters."),
    ("bad error level", _set(T + ("qr_code", "error_level"), "X"), "template.fields.qr_code.error_level", None),
    ("string bool", _set(T + ("pcs", "enabled"), "true"), "template.fields.pcs.enabled", None),
    ("string number", _set(T + ("pcs", "x"), "5"), "template.fields.pcs.x", None),
    ("NaN", _set(T + ("pcs", "x"), math.nan), "template.fields.pcs.x", None),
    ("long shop code", _set(("shop", "shop_code"), "X" * 13), "shop.shop_code", None),
    ("zero label width", _set(("physical", "label_width_mm"), 0), "physical.label_width_mm",
     "Label width: label width must be between 5 and 120 mm (provisional limit until the label is measured)."),
    ("offset too large", _set(("physical", "offset_x_mm"), 6), "physical.offset_x_mm",
     "Printer offset X: printer offset must be between -5 and 5 mm."),
    ("flag split not positive", _set(("physical", "flag_split_mm"), 0), "physical.flag_split_mm",
     "Flag split: flag split must be between 0.01 and 300 mm (provisional limit until the label is measured)."),
    ("unknown physical setting", _set(("physical", "dpi"), 203), "physical.dpi", "'dpi' is not a physical setting."),
    ("unknown schema", _set(("schema",), 2), "schema", None),
    ("unknown top-level key", _set(("extra",), 1), "extra", "'extra' is not a Tag Print setting."),
]


@pytest.mark.parametrize("name, mutate, key, message", INVALID, ids=[c[0] for c in INVALID])
async def test_invalid_settings_are_refused_and_nothing_is_saved(client, admin_token, name, mutate, key, message):
    h = _h(admin_token)
    cur = await _get(client, h)
    cfg = copy.deepcopy(cur["config"])
    mutate(cfg)
    # Raw JSON body: httpx itself refuses to send NaN, a hostile client would not.
    r = await client.put(URL, headers={**h, "Content-Type": "application/json"},
                         content=json.dumps({"base_version": cur["version"], "config": cfg}, allow_nan=True))
    assert r.status_code == 422, r.text
    body = r.json()
    assert body["code"] == "validation_error" and key in body["details"]["field_errors"], body
    if message:
        assert body["details"]["field_errors"][key] == message
    assert body["message"].startswith("Cannot save the Tag Print Configuration: ")
    assert (await _get(client, h))["version"] == cur["version"]          # nothing saved


async def test_measurements_save_and_the_physical_limits_are_reported_as_provisional(client, admin_token):
    h = _h(admin_token)
    saved = await _save(client, h, MEASURED)
    assert saved["config"]["physical"]["label_width_mm"] == 60.0
    assert "label_size_not_set" not in [w["code"] for w in saved["warnings"]]
    limits = saved["limits"]
    assert limits["provisional"] is True and "P0" in limits["note"]
    assert {k: (v["min"], v["max"]) for k, v in limits.items() if k.endswith("_mm") and k not in ("offset_mm", "qr_min_side_mm")} \
        == {k: tuple(v) for k, v in catalog.PROVISIONAL_PHYSICAL_LIMITS.items()}
    assert limits["offset_mm"] == {"min": -5, "max": 5, "provisional": False}            # approved (C-8)
    assert limits["qr_min_side_mm"]["value"] == 8.0 and limits["qr_min_side_mm"]["enforced"] is False


async def test_no_label_geometry_is_assumed(client, admin_token):
    """Until P0 confirms how the flags sit on the label, the flag split is not compared with the
    width or height, and the QR box is not converted to millimetres (C-6 not enforced yet)."""
    h = _h(admin_token)
    def odd_but_possible(cfg):
        MEASURED(cfg)
        cfg["physical"]["flag_split_mm"] = 75.0                  # larger than the width: not refused
        _fields(cfg)["qr_code"].update(w=10.0, h=10.0)            # small box: not refused in mm terms
    saved = await _save(client, h, odd_but_possible)
    assert saved["config"]["physical"]["flag_split_mm"] == 75.0
    await _save(client, h, lambda c: (MEASURED(c), _fields(c)["qr_code"].update(w=45.0, h=90.0)))


async def test_qr_code_and_tag_no_cannot_both_be_switched_off(client, admin_token):
    h = _h(admin_token)
    cur = await _get(client, h)
    cfg = copy.deepcopy(cur["config"])
    _fields(cfg)["qr_code"]["enabled"] = False
    _fields(cfg)["tag_number"]["enabled"] = False
    r = await _put(client, h, cfg, cur["version"])
    assert r.status_code == 422
    assert r.json()["details"]["field_errors"] == {"template.fields": (
        "QR Code and Tag No. cannot both be switched off: a tag must carry at least one way to identify the piece.")}
    assert (await _get(client, h))["version"] == cur["version"]

    only_tag = await _save(client, h, lambda c: _fields(c)["qr_code"].update(enabled=False))
    assert "qr_code_off" in [w["code"] for w in only_tag["warnings"]]
    only_qr = await _save(client, h, lambda c: (_fields(c)["qr_code"].update(enabled=True),
                                                 _fields(c)["tag_number"].update(enabled=False)))
    assert "tag_number_off" in [w["code"] for w in only_qr["warnings"]]
    await _save(client, h, lambda c: _fields(c)["tag_number"].update(enabled=True))


async def test_every_other_field_is_optional(client, admin_token):
    """C-9: nothing but the QR Code / Tag No. safeguard is mandatory, default fields included."""
    h = _h(admin_token)
    def all_off_but_tag(cfg):
        for k, v in _fields(cfg).items():
            v["enabled"] = k == "tag_number"
    saved = await _save(client, h, all_off_but_tag)
    assert [k for k, v in _fields(saved["config"]).items() if v["enabled"]] == ["tag_number"]
    codes = [w["code"] for w in saved["warnings"]]
    assert "qr_code_off" in codes and "shop_code_blank" not in codes and "mrp_no_source" not in codes


async def test_blank_shop_code_never_blocks_saving_and_mrp_has_no_warning(client, admin_token):
    h = _h(admin_token)
    def defaults_with_blank_shop(cfg):
        cfg["template"] = catalog.default_template()
        cfg["shop"]["shop_code"] = ""
    saved = await _save(client, h, defaults_with_blank_shop)
    codes = [w["code"] for w in saved["warnings"]]
    assert "shop_code_blank" in codes and "mrp_no_source" not in codes             # P4a: MRP has a source
    assert _fields(saved["config"])["mrp"]["enabled"] and _fields(saved["config"])["shop_code"]["enabled"]
    warn = {w["code"]: w["message"] for w in saved["warnings"]}
    assert warn["shop_code_blank"] == "Shop Code is switched on but has not been set, so it will not print."
    assert not any("MRP" in m for m in warn.values())


async def test_overlapping_fields_warn_but_save(client, admin_token):
    saved = await _save(client, _h(admin_token), lambda c: _fields(c)["product"].update(y=10.0))
    assert any(w["code"] == "fields_overlap" and "Shop Code and Product" in w["message"] for w in saved["warnings"])
    await _save(client, _h(admin_token), lambda c: _fields(c)["product"].update(y=30.0))


# --- version control and concurrency -----------------------------------------------------------

async def test_stale_or_unknown_base_version_is_refused(client, admin_token):
    h = _h(admin_token)
    await _save(client, h)
    cur = await _get(client, h)
    for base in (cur["version"] - 1, cur["version"] + 3):
        r = await _put(client, h, cur["config"], base)
        assert r.status_code == 409, r.text
        assert r.json()["code"] == "config_version_conflict"
        assert r.json()["details"] == {"current_version": cur["version"]}
        assert r.json()["message"].startswith("Someone saved the Tag Print Configuration after you opened it.")
    assert (await _get(client, h))["version"] == cur["version"]


async def test_concurrent_saves_from_the_same_base_save_exactly_once(client, admin_token):
    h = _h(admin_token)
    cur = await _get(client, h)
    before_rows = await _rows()

    def body(i):
        cfg = copy.deepcopy(cur["config"])
        cfg["shop"]["shop_code"] = f"C{i}"
        return {"base_version": cur["version"], "config": cfg}
    results = await asyncio.gather(*(client.put(URL, headers=h, json=body(i)) for i in range(5)))
    codes = sorted(r.status_code for r in results)
    assert codes == [200, 409, 409, 409, 409], [r.text for r in results]
    assert all(r.json()["code"] == "config_version_conflict" for r in results if r.status_code == 409)
    after = await _get(client, h)
    assert after["version"] == cur["version"] + 1 and await _rows() == before_rows + 1
    winner = next(r.json() for r in results if r.status_code == 200)
    assert after["config"] == winner["config"]


async def test_racing_saves_lose_on_the_unique_version_not_by_overwriting(monkeypatch):
    """Both saves read the same latest version BEFORE either commits: the database's unique
    ``version`` decides; the loser gets the clean 409 and nothing of it is stored."""
    real = service.latest_row
    read, go = asyncio.Event(), asyncio.Event()

    async def gated(session):
        row = await real(session)
        if session.info.get("gate") and not read.is_set():
            read.set()
            await go.wait()
        return row
    monkeypatch.setattr(service, "latest_row", gated)
    admin = await _admin_id()
    async with AsyncSessionLocal() as s0:
        base = (await service.current(s0)).version
    a, b = AsyncSessionLocal(), AsyncSessionLocal()
    b.info["gate"] = True
    cfg_a, cfg_b = catalog.default_config(), catalog.default_config()
    cfg_a["shop"]["shop_code"], cfg_b["shop"]["shop_code"] = "RACE-A", "RACE-B"
    try:
        loser = asyncio.create_task(service.save(b, cfg_b, base_version=base, actor=admin))
        await read.wait()                                   # B has read `base` as the latest version
        won = await service.save(a, cfg_a, base_version=base, actor=admin)
        go.set()
        with pytest.raises(service.ConfigVersionConflict) as exc:
            await loser
        assert exc.value.details == {"current_version": base + 1}
    finally:
        go.set()
        await a.close()
        await b.close()
    assert won.version == base + 1
    async with AsyncSessionLocal() as s:
        rows = (await s.execute(select(TagPrintConfigVersion).where(TagPrintConfigVersion.version == base + 1))).scalars().all()
        assert len(rows) == 1 and rows[0].config["shop"]["shop_code"] == "RACE-A"
        assert (await service.latest_row(s)).version == base + 1


# --- Restore Defaults ------------------------------------------------------------------------

async def test_restore_defaults_resets_only_the_template_and_persists_nothing(client, admin_token):
    h = _h(admin_token)
    def customise(cfg):
        MEASURED(cfg)
        cfg["physical"].update(offset_x_mm=1.25, offset_y_mm=-0.5)
        cfg["shop"]["shop_code"] = "TST"
        _fields(cfg)["mrp"]["enabled"] = False
        _fields(cfg)["pcs"].update(caption="Qty", font="serif", bold=True, align="right", rotation=90)
    saved = await _save(client, h, customise)
    rows = await _rows()

    r = await client.get(f"{URL}/defaults", headers=h)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["persisted"] is False and d["base_version"] == saved["version"]
    assert d["restored"] == ["template"] and d["kept"] == ["shop", "physical"]
    assert d["config"]["template"] == catalog.default_template()            # the approved template
    assert d["config"]["shop"] == saved["config"]["shop"]                    # Shop Code kept
    assert d["config"]["physical"] == saved["config"]["physical"]            # size and calibration kept
    assert "shop_code_blank" not in [w["code"] for w in d["warnings"]]

    after = await _get(client, h)                                            # nothing was saved
    assert after["version"] == saved["version"] and after["config"] == saved["config"] and await _rows() == rows

    r = await _put(client, h, d["config"], d["base_version"])                # only Save Settings persists
    assert r.status_code == 200
    stored = r.json()["config"]
    assert stored["template"] == catalog.default_template()
    assert stored["shop"] == saved["config"]["shop"] and stored["physical"] == saved["config"]["physical"]


# --- permissions -------------------------------------------------------------------------------

ENDPOINTS = [("GET", URL), ("PUT", URL), ("GET", f"{URL}/defaults"), ("GET", f"{URL}/versions"),
             ("GET", f"{URL}/versions/1")]


async def test_only_tag_print_settings_manage_can_use_the_settings_api(client, admin_token):
    h = _h(admin_token)
    await _save(client, h)                                                   # version 1 exists
    cur = await _get(client, h)
    put_body = {"base_version": cur["version"], "config": cur["config"]}

    for method, path in ENDPOINTS:                                           # not signed in
        r = await client.request(method, path, json=put_body if method == "PUT" else None)
        assert r.status_code == 401
    for perms in ([], ["print_settings:manage"], ["sale:read", "inventory:read", "inventory:create"]):
        _uid, eh = await _employee(client, h, perms)
        for method, path in ENDPOINTS:
            r = await client.request(method, path, headers=eh, json=put_body if method == "PUT" else None)
            assert r.status_code == 403 and r.json()["code"] == "permission_denied", (perms, method, path)
    assert (await _get(client, h))["version"] == cur["version"]

    uid, eh = await _employee(client, h, ["tag_print_settings:manage"])
    for method, path in ENDPOINTS:
        if method == "GET":
            assert (await client.get(path, headers=eh)).status_code == 200, path
    r = await client.put(URL, headers=eh, json=put_body)
    assert r.status_code == 200 and r.json()["saved_by_user_id"] == uid
    # P4: the print history permission can read the saved versions (Design v5 section 9), nothing else.
    _uid, logr = await _employee(client, h, ["tag_print_log:read"])
    for method, path in ENDPOINTS:
        r = await client.request(method, path, headers=logr, json=put_body if method == "PUT" else None)
        assert r.status_code == (200 if "/versions" in path else 403), (method, path)
    # ... and it grants nothing in the Bill Print Configuration.
    bill = (await client.get("/api/print-settings/sale_invoice", headers=h)).json()
    r = await client.put("/api/print-settings/sale_invoice", headers=eh,
                         json={"base_version": bill["version"], "settings": bill["settings"]})
    assert r.status_code == 403


async def test_permission_catalogue_has_the_tag_printing_permissions():
    codes = [c for c, _m, _d in PERMISSION_CATALOG]
    assert codes.count("tag_print_settings:manage") == 1
    assert ("tag_print_settings:manage", "tag_printing", "Change the Tag Print Configuration") in PERMISSION_CATALOG
    # P3 added the settings permission; P4 the print, reprint and history permissions (Design v5 5.4).
    assert sorted(c for c, m, _d in PERMISSION_CATALOG if m == "tag_printing") == [
        "tag_print:print", "tag_print:reprint", "tag_print_log:read", "tag_print_settings:manage"]


async def test_unknown_version_is_404(client, admin_token):
    r = await client.get(f"{URL}/versions/999999", headers=_h(admin_token))
    assert r.status_code == 404 and r.json()["code"] == "not_found"


# --- independence from the Bill Print Configuration --------------------------------------------

async def test_bill_print_configuration_is_unaffected(client, admin_token):
    h = _h(admin_token)
    bill_before = (await client.get("/api/print-settings/sale_invoice", headers=h)).json()
    async with AsyncSessionLocal() as s:
        rows_before = [(r.document_type, r.version, r.settings) for r in (await s.execute(select(PrintSetting))).scalars()]
    await _save(client, h, lambda c: c["shop"].update(shop_code="IND"))
    await client.get(f"{URL}/defaults", headers=h)
    assert (await client.get("/api/print-settings/sale_invoice", headers=h)).json() == bill_before
    async with AsyncSessionLocal() as s:
        rows_after = [(r.document_type, r.version, r.settings) for r in (await s.execute(select(PrintSetting))).scalars()]
    assert rows_after == rows_before

"""Valid master data for Non-Tag Entry (POST /inventory) in tests.

A Non-Tag Entry needs Product Type, Category, Subcategory, Purity and Section and a
Gross Wt > 0 (approved rule, enforced by inventory.service.validate_non_tag_entry).
Tests that are not about that validation take these seeded references and override
only what they test.
"""


async def nontag_refs(client, h: dict) -> dict:
    subs = (await client.get("/api/product-subcategories", headers=h)).json()
    sub = next(s for s in subs if s.get("category"))
    types = (await client.get("/api/product-types", headers=h)).json()
    silver = next(t["id"] for t in types if t["name"] == "Silver")
    groups = (await client.get("/api/metal-rates/groups", headers=h)).json()
    purity = next(p["id"] for g in groups if g["name"] == "Silver" for p in g["purities"] if p["label"] == "92.5")
    section = (await client.get("/api/product-sections", headers=h)).json()[0]["id"]
    # Sale MC is required on a new direct entry since Phase 3 (2026-12-09); the Purchase Silver
    # Rate since 2026-12-22 (the Purchase Value is calculated from it).
    return {"product_type_id": silver, "category_id": sub["category"]["id"], "subcategory_id": sub["id"],
            "purity_id": purity, "section_id": section, "sale_mc": "10", "purchase_rate": "95"}

"""Spec-mandatory fields for master records, shared by test fixtures.

dealers.md §3  : Type, Metal/Product Type, Enrolment Date (+ name/short code/contact).
employee.md §20: DOB, Department, Designation, Work Shift, DOJ, Address 1, Pincode,
                 Country, State, District (+ name/contact/branch/default branch).
"""


async def dealer_required(client, h) -> dict:
    types = (await client.get("/api/lookups/dealer_type", headers=h)).json()
    metals = (await client.get("/api/product-types/options", headers=h)).json()
    silver = next((m["id"] for m in metals if m.get("label", m.get("name")) == "Silver"), metals[0]["id"])
    return {"type_id": types[0]["id"], "metal_type_id": silver, "enroll_date": "2026-09-13"}


async def employee_required(client, h) -> dict:
    lk = lambda c: client.get(f"/api/lookups/{c}", headers=h)  # noqa: E731
    dept, desig, shift = [(await lk(c)).json()[0]["id"] for c in ("department", "designation", "work_shift")]
    return {
        "dob": "1995-01-01", "doj": "2026-09-13", "department_id": dept, "designation_id": desig,
        "work_shift_id": shift, "address1": "Manikonda", "pincode": "500089", "country": "India",
        "state": "Telangana", "district": "Rangareddy",
    }

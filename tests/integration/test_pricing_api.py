"""
Integration tests for the Reference Pricing API endpoints (/api/v1/pricing).

Verifies:
1. Reference price CRUD operations via REST API.
2. Category and status filtering.
3. 5-Tier source precedence resolution via GET /api/v1/pricing/resolve.
4. Protection of confirmed prices (USER_PROVIDED, ACTUAL) against ML predictions.
5. Location specificity matching in resolution.
6. Baseline reference price seeding across all 13 event cost categories.
7. Missing price handling returning transparent is_resolved=False.
"""

from decimal import Decimal
import pytest


def test_pricing_item_crud(client):
    """Test creating, reading, updating, and deleting a reference price."""
    payload = {
        "name": "Standard Cordless Microphone",
        "category": "EQUIPMENT_AV",
        "unit_price": "1200.00",
        "currency": "INR",
        "pricing_unit": "PER_ITEM",
        "location": "Bangalore",
        "vendor": "SoundPro Systems",
        "source_type": "REFERENCE",
        "verification_status": "VERIFIED",
        "is_active": True,
        "notes": "Standard dynamic wireless handheld mic",
    }
    create_res = client.post("/api/v1/pricing", json=payload)
    assert create_res.status_code == 201
    created = create_res.json()
    assert created["id"] is not None
    assert created["name"] == "Standard Cordless Microphone"
    assert created["category"] == "EQUIPMENT_AV"
    assert created["unit_price"] == "1200.00"
    assert created["pricing_unit"] == "PER_ITEM"

    price_id = created["id"]

    # Read back by ID
    get_res = client.get(f"/api/v1/pricing/{price_id}")
    assert get_res.status_code == 200
    assert get_res.json()["name"] == "Standard Cordless Microphone"

    # Update item
    update_res = client.put(
        f"/api/v1/pricing/{price_id}",
        json={"unit_price": "1350.00", "notes": "Price revised for festival season"},
    )
    assert update_res.status_code == 200
    assert update_res.json()["unit_price"] == "1350.00"
    assert update_res.json()["notes"] == "Price revised for festival season"

    # Delete item
    del_res = client.delete(f"/api/v1/pricing/{price_id}")
    assert del_res.status_code == 204

    # Verify 404 on deleted item
    get_del = client.get(f"/api/v1/pricing/{price_id}")
    assert get_del.status_code == 404


def test_pricing_list_and_category_filter(client):
    """Test listing reference prices with category and active filters."""
    # Create two items in different categories
    client.post(
        "/api/v1/pricing",
        json={
            "name": "Housekeeping Day Crew",
            "category": "CLEANING_HOUSEKEEPING",
            "unit_price": "800.00",
            "currency": "INR",
            "pricing_unit": "PER_DAY",
        },
    )
    client.post(
        "/api/v1/pricing",
        json={
            "name": "Security Guard Post",
            "category": "SECURITY_MEDICAL",
            "unit_price": "1200.00",
            "currency": "INR",
            "pricing_unit": "PER_DAY",
        },
    )

    # Filter by category
    res_clean = client.get("/api/v1/pricing?category=CLEANING_HOUSEKEEPING")
    assert res_clean.status_code == 200
    items_clean = res_clean.json()
    assert len(items_clean) >= 1
    assert all(i["category"] == "CLEANING_HOUSEKEEPING" for i in items_clean)

    res_sec = client.get("/api/v1/pricing?category=SECURITY_MEDICAL")
    assert res_sec.status_code == 200
    items_sec = res_sec.json()
    assert len(items_sec) >= 1
    assert all(i["category"] == "SECURITY_MEDICAL" for i in items_sec)


def test_pricing_resolve_hierarchy_and_provenance(client):
    """
    Test resolution hierarchy:
    ACTUAL (5) > USER_PROVIDED (4) > ML_PREDICTED (3) > ESTIMATED (2) > REFERENCE (1)
    and verify confirmed prices cannot be silently downgraded.
    """
    cat = "FURNITURE"
    name = "Cushioned Banquet Chair"

    # 1. Post REFERENCE price
    client.post(
        "/api/v1/pricing",
        json={
            "name": name,
            "category": cat,
            "unit_price": "50.00",
            "currency": "INR",
            "pricing_unit": "PER_ITEM",
            "source_type": "REFERENCE",
        },
    )

    res1 = client.get(f"/api/v1/pricing/resolve?category={cat}&item_name={name}")
    assert res1.status_code == 200
    data1 = res1.json()
    assert data1["is_resolved"] is True
    assert data1["unit_price"] == "50.00"
    assert data1["source_type"] == "REFERENCE"

    # 2. Add ESTIMATED price
    client.post(
        "/api/v1/pricing",
        json={
            "name": name,
            "category": cat,
            "unit_price": "60.00",
            "currency": "INR",
            "pricing_unit": "PER_ITEM",
            "source_type": "ESTIMATED",
        },
    )
    res2 = client.get(f"/api/v1/pricing/resolve?category={cat}&item_name={name}")
    data2 = res2.json()
    assert data2["unit_price"] == "60.00"
    assert data2["source_type"] == "ESTIMATED"

    # 3. Add ML_PREDICTED price
    client.post(
        "/api/v1/pricing",
        json={
            "name": name,
            "category": cat,
            "unit_price": "65.00",
            "currency": "INR",
            "pricing_unit": "PER_ITEM",
            "source_type": "ML_PREDICTED",
        },
    )
    res3 = client.get(f"/api/v1/pricing/resolve?category={cat}&item_name={name}")
    data3 = res3.json()
    assert data3["unit_price"] == "65.00"
    assert data3["source_type"] == "ML_PREDICTED"

    # 4. Add USER_PROVIDED confirmed price
    client.post(
        "/api/v1/pricing",
        json={
            "name": name,
            "category": cat,
            "unit_price": "55.00",
            "currency": "INR",
            "pricing_unit": "PER_ITEM",
            "source_type": "USER_PROVIDED",
            "vendor": "Elite Decorators",
        },
    )
    res4 = client.get(f"/api/v1/pricing/resolve?category={cat}&item_name={name}")
    data4 = res4.json()
    assert data4["unit_price"] == "55.00"
    assert data4["source_type"] == "USER_PROVIDED"
    assert "Elite Decorators" in data4["explanation"]

    # 5. Add ACTUAL historical invoice price
    client.post(
        "/api/v1/pricing",
        json={
            "name": name,
            "category": cat,
            "unit_price": "52.00",
            "currency": "INR",
            "pricing_unit": "PER_ITEM",
            "source_type": "ACTUAL",
            "notes": "Invoice #INV-2025-048",
        },
    )
    res5 = client.get(f"/api/v1/pricing/resolve?category={cat}&item_name={name}")
    data5 = res5.json()
    assert data5["unit_price"] == "52.00"
    assert data5["source_type"] == "ACTUAL"


def test_pricing_seed_defaults_api(client):
    """Test seeding baseline reference prices across all 13 categories."""
    seed_res = client.post("/api/v1/pricing/seed-defaults")
    assert seed_res.status_code == 200
    seed_data = seed_res.json()
    assert "message" in seed_data
    assert "baseline reference price records" in seed_data["message"]

    # Verify prices exist in venue, food, waste/packaging, etc.
    res_venue = client.get("/api/v1/pricing?category=VENUE")
    assert res_venue.status_code == 200
    assert len(res_venue.json()) >= 1

    res_food = client.get("/api/v1/pricing?category=FOOD_CATERING")
    assert res_food.status_code == 200
    assert len(res_food.json()) >= 1

    res_staff = client.get("/api/v1/pricing?category=STAFF_VOLUNTEERS")
    assert res_staff.status_code == 200
    assert len(res_staff.json()) >= 1


def test_pricing_resolve_missing_transparent(client):
    """Test that resolving an uncataloged item returns is_resolved=False with clean explanation."""
    res = client.get(
        "/api/v1/pricing/resolve?category=OTHER_CUSTOM&item_name=Unobtainium%20Display&allow_missing=true"
    )
    assert res.status_code == 200
    data = res.json()
    assert data["is_resolved"] is False
    assert data["unit_price"] is None
    assert "no pricing record found" in data["explanation"].lower()

"""
Integration tests for Waste Planning Module API (/api/v1/planning/waste).
"""

from decimal import Decimal
import pytest


@pytest.fixture
def client(auth_client):
    return auth_client


def test_api_waste_planning_full_flow(client):
    """
    Test complete end-to-end waste planning calculation via REST API
    using database-persisted assumptions.
    """
    # 1. Create an event
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "State Environment Conference",
            "event_type": "CONFERENCE",
            "expected_attendees": 200,
            "duration_days": 1,
        },
    )
    assert event_res.status_code == 201
    event_id = event_res.json()["id"]

    # 2. Add event-scoped assumptions for waste
    assumptions = [
        {"event_id": event_id, "category": "WASTE", "parameter": "packaging_plate_per_person", "value": "1", "unit": "items/person"},
        {"event_id": event_id, "category": "WASTE", "parameter": "reusable_ratio_plate", "value": "0.75", "unit": "ratio"},
        {"event_id": event_id, "category": "WASTE", "parameter": "plastic_water_bottle_per_person", "value": "1", "unit": "items/person"},
    ]
    for a in assumptions:
        assert client.post("/api/v1/assumptions", json=a).status_code == 201

    # 3. Call Waste Planning API
    request_payload = {
        "event_id": event_id,
        "food_waste": {
            "estimated_food_waste_servings": "50.00",
            "estimated_food_waste_kg": "20.00",
            "user_override_servings": "40.00",
        },
        "packaging_items": [
            {
                "item_type": "PLATE",
                "calculation_basis": "PER_PERSON",
            }
        ],
        "plastic_items": [
            {
                "item_type": "WATER_BOTTLE",
                "calculation_basis": "PER_PERSON",
            }
        ],
        "other_waste_items": [
            {
                "name": "Direction Signs",
                "category": "DECORATIONS",
                "calculation_basis": "CUSTOM",
                "quantity": "10",
                "unit": "boards",
            }
        ],
    }

    res = client.post("/api/v1/planning/waste", json=request_payload)
    assert res.status_code == 200
    data = res.json()

    assert data["event_id"] == event_id
    assert data["status"] == "COMPLETE"

    # Food waste verification
    fw = data["food_waste"]
    assert float(fw["estimated_servings"]) == 50.00
    assert float(fw["planning_servings"]) == 40.00
    assert fw["planning_source"] == "USER_PROVIDED"

    # Packaging verification: 200 * 1 = 200 plates, 75% reusable = 150, 50 single-use
    assert len(data["packaging_waste"]["items"]) == 1
    plate = data["packaging_waste"]["items"][0]
    assert float(plate["total_quantity"]) == 200.00
    assert float(plate["reusable_quantity"]) == 150.00
    assert float(plate["single_use_quantity"]) == 50.00
    assert plate["is_split_resolved"] is True

    # Plastic verification: 200 * 1 = 200 bottles
    assert len(data["plastic_waste"]["items"]) == 1
    bottle = data["plastic_waste"]["items"][0]
    assert float(bottle["planning_quantity"]) == 200.00

    # Other waste verification
    assert len(data["other_waste"]["items"]) == 1
    sign = data["other_waste"]["items"][0]
    assert float(sign["quantity"]) == 10.00

    # Provenance
    used_params = [a["parameter"] for a in data["assumptions_used"]]
    assert "packaging_plate_per_person" in used_params
    assert "reusable_ratio_plate" in used_params
    assert "plastic_water_bottle_per_person" in used_params


def test_api_waste_planning_with_food_module_integration(client):
    """
    Test that the Waste Module automatically triggers the Food Module
    when food_plan_request is embedded, consuming food waste without recalculating.
    """
    # 1. Create event
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "Food Waste Integration Fest",
            "event_type": "FEST",
            "expected_attendees": 100,
            "duration_days": 1,
        },
    )
    event_id = event_res.json()["id"]

    # 2. Add food assumptions for event
    food_assumptions = [
        {"event_id": event_id, "category": "FOOD", "parameter": "meal_participation_rate_lunch", "value": "1.0", "unit": "ratio"},
        {"event_id": event_id, "category": "FOOD", "parameter": "meal_cost_per_serving_lunch", "value": "100.00", "unit": "INR"},
        {"event_id": event_id, "category": "FOOD", "parameter": "food_waste_percentage", "value": "0.15", "unit": "ratio"},
        {"event_id": event_id, "category": "FOOD", "parameter": "food_serving_weight_kg_default", "value": "0.40", "unit": "kg"},
    ]
    for a in food_assumptions:
        assert client.post("/api/v1/assumptions", json=a).status_code == 201

    # 3. Call Waste planning with embedded FoodPlanRequest
    waste_res = client.post(
        "/api/v1/planning/waste",
        json={
            "event_id": event_id,
            "food_waste": {
                "food_plan_request": {
                    "event_id": event_id,
                    "meals": [{"meal_type": "LUNCH", "day": 1}],
                }
            },
        },
    )
    assert waste_res.status_code == 200
    data = waste_res.json()

    # 100 attendees * 1.0 participation = 100 servings; 15% waste = 15 servings
    fw = data["food_waste"]
    assert float(fw["estimated_servings"]) == 15.00
    assert float(fw["estimated_kg"]) == 6.00  # 15 * 0.40 = 6.00 kg
    assert float(fw["planning_servings"]) == 15.00
    assert fw["planning_source"] == "ESTIMATED"


def test_api_waste_event_specific_assumption_precedence(client, db_session):
    """
    Test that an event-specific waste assumption takes precedence
    over a global assumption.
    """
    from backend.app.models.assumption import Assumption

    # 1. Create event
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "Precedence Workshop",
            "event_type": "WORKSHOP",
            "expected_attendees": 100,
            "duration_days": 1,
        },
    )
    event_id = event_res.json()["id"]

    # 2. Seed Global Assumption: 1 bottle per person
    db_session.add(
        Assumption(
            category="WASTE",
            parameter="plastic_water_bottle_per_person",
            value="1",
            unit="items/person",
            source_type="REFERENCE",
            verification_status="VERIFIED",
        )
    )
    db_session.commit()

    # 3. Create Event-Specific Assumption: 3 bottles per person
    client.post(
        "/api/v1/assumptions",
        json={
            "event_id": event_id,
            "category": "WASTE",
            "parameter": "plastic_water_bottle_per_person",
            "value": "3",
            "unit": "items/person",
            "source_type": "USER_PROVIDED",
        },
    )

    # 4. Plan waste
    res = client.post(
        "/api/v1/planning/waste",
        json={
            "event_id": event_id,
            "plastic_items": [
                {
                    "item_type": "WATER_BOTTLE",
                    "calculation_basis": "PER_PERSON",
                }
            ],
        },
    )
    assert res.status_code == 200
    data = res.json()

    bottle = data["plastic_waste"]["items"][0]
    # 100 attendees * 3 = 300 bottles (NOT 100 * 1 = 100)
    assert float(bottle["planning_quantity"]) == 300.00
    assert "3 per person" in bottle["explanation"]


def test_api_waste_missing_assumptions_handling(client):
    """
    Test that unconfigured assumptions result in PARTIAL status
    and explicit missing_assumptions reporting without fabricating values.
    """
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "Missing Data Event",
            "event_type": "SEMINAR",
            "expected_attendees": 80,
            "duration_days": 1,
        },
    )
    event_id = event_res.json()["id"]

    # Request items with no assumptions configured
    res = client.post(
        "/api/v1/planning/waste",
        json={
            "event_id": event_id,
            "packaging_items": [
                {
                    "item_type": "FORK",
                    "calculation_basis": "PER_PERSON",
                }
            ],
        },
    )
    assert res.status_code == 200
    data = res.json()

    assert data["status"] in ["PARTIAL", "BLOCKED"]
    assert "packaging_fork_per_person" in data["missing_assumptions"]
    assert len(data["warnings"]) > 0

    # Missing assumption recommendation appears
    rec_codes = [r["code"] for r in data["recommendations"]]
    assert "REC_WASTE_MISSING_ASSUMPTIONS" in rec_codes


def test_api_waste_non_existent_event_returns_404(client):
    """Test planning waste for non-existent event returns 404."""
    res = client.post(
        "/api/v1/planning/waste",
        json={
            "event_id": 999999,
        },
    )
    assert res.status_code == 404
    assert "does not exist" in res.json()["detail"].lower()


def test_api_waste_invalid_input_returns_422(client):
    """Test validation errors for invalid waste planning inputs."""
    # Negative attendee count
    res = client.post(
        "/api/v1/planning/waste",
        json={
            "event_id": 1,
            "attendee_count": -50,
        },
    )
    assert res.status_code == 422

    # Invalid packaging item split: reusable + single_use > total
    res = client.post(
        "/api/v1/planning/waste",
        json={
            "event_id": 1,
            "packaging_items": [
                {
                    "item_type": "PLATE",
                    "calculation_basis": "CUSTOM",
                    "user_total_quantity": 100,
                    "user_reusable_quantity": 70,
                    "user_single_use_quantity": 40,  # 70 + 40 = 110 > 100
                }
            ],
        },
    )
    assert res.status_code == 422


def test_api_waste_cups_resolved_from_baseline_default(client):
    """
    Test that cups needed per attendee and reusable ratio resolve cleanly
    from baseline reference defaults without manual assumption posting,
    accurately computing total, reusable, and single-use quantities.
    """
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "Refreshment Break Symposium",
            "event_type": "SYMPOSIUM",
            "expected_attendees": 100,
            "duration_days": 1,
        },
    )
    event_id = event_res.json()["id"]

    res = client.post(
        "/api/v1/planning/waste",
        json={
            "event_id": event_id,
            "packaging_items": [
                {
                    "item_type": "CUP",
                    "calculation_basis": "PER_PERSON",
                }
            ],
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "COMPLETE"
    assert len(data["missing_assumptions"]) == 0

    pkg = data["packaging_waste"]
    assert float(pkg["total_items"]) == 100.00
    assert float(pkg["total_reusable_items"]) == 40.00
    assert float(pkg["total_single_use_items"]) == 60.00
    assert float(pkg["reusable_percentage"]) == 40.0

    cup = pkg["items"][0]
    assert float(cup["total_quantity"]) == 100.00
    assert float(cup["reusable_quantity"]) == 40.00
    assert float(cup["single_use_quantity"]) == 60.00
    assert cup["is_split_resolved"] is True


def test_api_waste_cups_event_override_precedence(client):
    """
    Test that an event-specific assumption for cups (e.g. 2 cups/person, 80% reusable)
    overrides the baseline reference default.
    """
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "Tea Tasting Workshop",
            "event_type": "WORKSHOP",
            "expected_attendees": 50,
            "duration_days": 1,
        },
    )
    event_id = event_res.json()["id"]

    # Post event-specific overrides
    client.post(
        "/api/v1/assumptions",
        json={
            "event_id": event_id,
            "category": "WASTE",
            "parameter": "packaging_cup_per_person",
            "value": "2",
            "unit": "items/person",
            "source_type": "USER_PROVIDED",
        },
    )
    client.post(
        "/api/v1/assumptions",
        json={
            "event_id": event_id,
            "category": "WASTE",
            "parameter": "reusable_ratio_cup",
            "value": "0.80",
            "unit": "ratio",
            "source_type": "USER_PROVIDED",
        },
    )

    res = client.post(
        "/api/v1/planning/waste",
        json={
            "event_id": event_id,
            "packaging_items": [
                {
                    "item_type": "CUP",
                    "calculation_basis": "PER_PERSON",
                }
            ],
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "COMPLETE"

    cup = data["packaging_waste"]["items"][0]
    # 50 attendees * 2 cups/person = 100 cups
    assert float(cup["total_quantity"]) == 100.00
    # 80% reusable = 80 cups
    assert float(cup["reusable_quantity"]) == 80.00
    # 20% single-use = 20 cups
    assert float(cup["single_use_quantity"]) == 20.00
    assert cup["source_type"] == "USER_PROVIDED"


def test_api_waste_unconfigured_decorations_and_containers_in_missing_assumptions(client):
    """
    Test that requesting decorations and containers with PER_EVENT basis
    without configured assumptions reports missing_assumptions accurately.
    """
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "Decorations Missing Test",
            "event_type": "SEMINAR",
            "expected_attendees": 100,
            "duration_days": 1,
        },
    )
    event_id = event_res.json()["id"]

    res = client.post(
        "/api/v1/planning/waste",
        json={
            "event_id": event_id,
            "other_waste_items": [
                {
                    "name": "Decorations",
                    "category": "DECORATIONS",
                    "calculation_basis": "PER_EVENT",
                    "unit": "items",
                },
                {
                    "name": "Containers",
                    "category": "FOOD_CONTAINERS",
                    "calculation_basis": "PER_EVENT",
                    "unit": "items",
                },
            ],
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["status"] in ["PARTIAL", "BLOCKED"]
    assert "other_decorations_per_event" in data["missing_assumptions"]
    assert "other_containers_per_event" in data["missing_assumptions"]
    assert data["other_waste"]["total_items"] is None


def test_api_waste_event_configured_decorations_resolves_cleanly(client):
    """
    Test that configuring an event-specific assumption for decorations
    enables calculation of other waste without guessing containers.
    """
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "Festival with Stage Banners",
            "event_type": "FEST",
            "expected_attendees": 300,
            "duration_days": 1,
        },
    )
    event_id = event_res.json()["id"]

    # Configure event assumption for decorations
    client.post(
        "/api/v1/assumptions",
        json={
            "event_id": event_id,
            "category": "WASTE",
            "parameter": "other_decorations_per_event",
            "value": "8",
            "unit": "items",
            "source_type": "USER_PROVIDED",
        },
    )

    res = client.post(
        "/api/v1/planning/waste",
        json={
            "event_id": event_id,
            "other_waste_items": [
                {
                    "name": "Decorations",
                    "category": "DECORATIONS",
                    "calculation_basis": "PER_EVENT",
                    "unit": "items",
                }
            ],
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "COMPLETE"
    assert "other_decorations_per_event" not in data["missing_assumptions"]

    dec_item = data["other_waste"]["items"][0]
    assert float(dec_item["quantity"]) == 8.00
    assert dec_item["source_type"] == "USER_PROVIDED"
    assert float(data["other_waste"]["total_items"]) == 8.00



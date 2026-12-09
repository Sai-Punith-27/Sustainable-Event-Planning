"""
Integration tests for Food Planning Module API (/api/v1/planning/food).
"""

from decimal import Decimal
import pytest


@pytest.fixture
def client(auth_client):
    return auth_client


def test_api_food_planning_e2e(client):
    """
    Test complete end-to-end food planning calculation via API.
    Uses assumptions stored in the database.
    """
    # 1. Create an event with a budget
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "State Hackathon 2026",
            "event_type": "HACKATHON",
            "expected_attendees": 150,
            "duration_days": 2,
            "budget": {
                "total_budget": "50000.00",
                "currency": "INR",
            },
        },
    )
    assert event_res.status_code == 201
    event_id = event_res.json()["id"]

    # 2. Add event-scoped assumptions for food
    assumptions_to_create = [
        {"event_id": event_id, "category": "FOOD", "parameter": "meal_participation_rate_lunch", "value": "0.85", "unit": "ratio"},
        {"event_id": event_id, "category": "FOOD", "parameter": "meal_participation_rate_dinner", "value": "0.75", "unit": "ratio"},
        {"event_id": event_id, "category": "FOOD", "parameter": "meal_cost_per_serving_lunch", "value": "120.00", "unit": "INR/serving"},
        {"event_id": event_id, "category": "FOOD", "parameter": "meal_cost_per_serving_dinner", "value": "150.00", "unit": "INR/serving"},
        {"event_id": event_id, "category": "FOOD", "parameter": "food_waste_percentage", "value": "0.12", "unit": "ratio"},
        {"event_id": event_id, "category": "FOOD", "parameter": "food_serving_weight_kg_default", "value": "0.40", "unit": "kg/serving"},
        {"event_id": event_id, "category": "FOOD", "parameter": "food_participation_attrition_buffer_rate", "value": "0.15", "unit": "ratio"},
    ]
    for a in assumptions_to_create:
        assert client.post("/api/v1/assumptions", json=a).status_code == 201

    # 3. Call Food Planning API
    request_payload = {
        "event_id": event_id,
        "meals": [
            {"meal_type": "LUNCH", "day": 1},
            {"meal_type": "DINNER", "day": 1},
        ],
        "default_dietary_preference": "MIXED",
        "vegetarian_ratio": "0.70",
    }

    res = client.post("/api/v1/planning/food", json=request_payload)
    assert res.status_code == 200
    data = res.json()

    # Verify response structure
    assert data["event_id"] == event_id
    assert data["event_name"] == "State Hackathon 2026"
    assert data["status"] == "COMPLETE"
    assert len(data["meal_plans"]) == 2

    # Lunch: 150 * 0.85 = 127.5 -> 128 servings
    lunch = next(m for m in data["meal_plans"] if m["meal_type"] == "LUNCH")
    assert lunch["estimated_servings"] == 128
    # Dinner: 150 * 0.75 = 112.5 -> 113 servings
    dinner = next(m for m in data["meal_plans"] if m["meal_type"] == "DINNER")
    assert dinner["estimated_servings"] == 113

    # Cost summary
    # Lunch cost: 128 * 120 = 15360, Dinner cost: 113 * 150 = 16950 -> Total = 32310
    assert float(data["cost_summary"]["estimated_total_cost"]) == 32310.00
    assert data["cost_summary"]["cost_status"] == "ESTIMATED"
    assert data["cost_summary"]["pricing_approach"] == "ASSUMPTION_BASED"
    assert data["cost_summary"]["food_budget"] is None
    assert data["cost_summary"]["is_over_budget"] is None
    assert float(data["cost_summary"]["total_event_budget"]) == 50000.00
    assert data["cost_summary"]["is_over_event_budget"] is False

    # Waste summary
    assert data["waste_summary"]["waste_status"] == "COMPLETE"
    assert data["waste_summary"]["estimated_waste_servings"] is not None
    assert data["waste_summary"]["estimated_waste_kg"] is not None

    # Recommendations and Provenance
    # Buffer recommendation appears (Lunch participation 0.85 >= 1.0 - 0.15 = 0.85)
    assert len(data["recommendations"]) == 1
    rec = data["recommendations"][0]
    assert rec["code"] == "REC_FOOD_BUFFER_CALIBRATION"
    assert "College events typically observe" not in rec["description"]
    assert "prevents over-ordering" not in rec["description"]

    # Removed recommendations are absent
    rec_codes = [r["code"] for r in data["recommendations"]]
    assert "REC_FOOD_DONATION_PARTNER" not in rec_codes
    assert "REC_FOOD_REUSABLE_SERVICEWARE" not in rec_codes

    # Buffer assumption is included in assumptions_used
    used_params = [a["parameter"] for a in data["assumptions_used"]]
    assert "food_participation_attrition_buffer_rate" in used_params


def test_api_event_specific_assumption_precedence(client, db_session):
    """
    Test that an event-specific food assumption takes precedence
    over a global assumption when planning food.
    """
    from backend.app.models.assumption import Assumption

    # 1. Create Event
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "Department Farewell",
            "event_type": "FAREWELL",
            "expected_attendees": 100,
            "duration_days": 1,
        },
    )
    event_id = event_res.json()["id"]

    # 2. Seed Global Lunch Cost = 100 and Global Participation = 1.0
    db_session.add_all(
        [
            Assumption(
                category="FOOD",
                parameter="meal_cost_per_serving_lunch",
                value="100.00",
                unit="INR",
                source_type="REFERENCE",
                verification_status="VERIFIED",
            ),
            Assumption(
                category="FOOD",
                parameter="meal_participation_rate_lunch",
                value="1.0",
                unit="ratio",
                source_type="REFERENCE",
                verification_status="VERIFIED",
            ),
        ]
    )
    db_session.commit()

    # 3. Create Event-Specific Lunch Cost Override = 250
    client.post(
        "/api/v1/assumptions",
        json={
            "event_id": event_id,
            "category": "FOOD",
            "parameter": "meal_cost_per_serving_lunch",
            "value": "250.00",
            "unit": "INR",
            "source_type": "USER_PROVIDED",
        },
    )

    # 4. Plan food for this event
    res = client.post(
        "/api/v1/planning/food",
        json={
            "event_id": event_id,
            "meals": [{"meal_type": "LUNCH"}],
        },
    )
    assert res.status_code == 200
    data = res.json()

    # 100 servings * 250 = 25,000 (NOT 100 * 100 = 10,000)
    assert float(data["cost_summary"]["estimated_total_cost"]) == 25000.00
    meal = data["meal_plans"][0]
    assert float(meal["unit_cost"]) == 250.00


def test_api_non_existent_event_returns_404(client):
    """Test planning food for a non-existent event returns 404."""
    res = client.post(
        "/api/v1/planning/food",
        json={
            "event_id": 999999,
            "meals": [{"meal_type": "LUNCH"}],
        },
    )
    assert res.status_code == 404
    assert "does not exist" in res.json()["detail"].lower()


def test_api_invalid_meal_input_returns_422(client):
    """Test validation errors for invalid food planning inputs."""
    # Negative food budget
    res = client.post(
        "/api/v1/planning/food",
        json={
            "event_id": 1,
            "food_budget": -500,
            "meals": [{"meal_type": "LUNCH"}],
        },
    )
    assert res.status_code == 422

    # Invalid day (day <= 0)
    res = client.post(
        "/api/v1/planning/food",
        json={
            "event_id": 1,
            "meals": [{"meal_type": "LUNCH", "day": 0}],
        },
    )
    assert res.status_code == 422


def test_api_food_budget_deficit_recommendation(client):
    """
    Test that REC_FOOD_BUDGET_DEFICIT appears when food cost exceeds budget,
    and contains accurate, traceable amounts without unsupported claims.
    """
    # 1. Create an event with a tight budget
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "Tight Budget Seminar",
            "event_type": "SEMINAR",
            "expected_attendees": 100,
            "duration_days": 1,
            "budget": {
                "total_budget": "10000.00",
                "currency": "INR",
            },
        },
    )
    assert event_res.status_code == 201
    event_id = event_res.json()["id"]

    # 2. Plan food with a known cost of 25,000 and allocated food budget of 10,000
    res = client.post(
        "/api/v1/planning/food",
        json={
            "event_id": event_id,
            "meals": [{"meal_type": "LUNCH"}],
            "known_total_cost": "25000.00",
            "food_budget": "10000.00",
        },
    )
    assert res.status_code == 200
    data = res.json()

    # Budget deficit recommendation must appear
    rec_codes = [r["code"] for r in data["recommendations"]]
    assert "REC_FOOD_BUDGET_DEFICIT" in rec_codes

    deficit_rec = next(r for r in data["recommendations"] if r["code"] == "REC_FOOD_BUDGET_DEFICIT")
    assert "25,000.00" in deficit_rec["description"]
    assert "10,000.00" in deficit_rec["description"]
    assert "15,000.00" in deficit_rec["description"]
    assert deficit_rec["impact"] == "Cost Optimization"


def test_api_buffer_recommendation_missing_when_assumption_absent(client):
    """
    Test that REC_FOOD_BUFFER_CALIBRATION does NOT appear when the
    food_participation_attrition_buffer_rate assumption is missing.
    """
    # Create event within budget
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "Generous Budget Fest",
            "event_type": "FEST",
            "expected_attendees": 50,
            "duration_days": 1,
            "budget": {
                "total_budget": "100000.00",
                "currency": "INR",
            },
        },
    )
    event_id = event_res.json()["id"]

    res = client.post(
        "/api/v1/planning/food",
        json={
            "event_id": event_id,
            "meals": [{"meal_type": "LUNCH", "user_participation_rate": "1.0", "user_unit_cost": "100.00"}],
        },
    )
    assert res.status_code == 200
    data = res.json()

    # No buffer assumption exists, so recommendations should be empty
    rec_codes = [r["code"] for r in data["recommendations"]]
    assert "REC_FOOD_BUFFER_CALIBRATION" not in rec_codes
    assert "REC_FOOD_BUDGET_DEFICIT" not in rec_codes
    assert len(data["recommendations"]) == 0


def test_api_food_planning_70k_budget_67500_cost_missing_allocation(client):
    """
    Regression test: Event has ₹70,000 total budget. Food cost is ₹67,500.
    Food category allocation is omitted (None).
    Verifies that no false food budget deficit is reported, since ₹67,500 <= ₹70,000.
    """
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "Sustainability Summit",
            "event_type": "CONFERENCE",
            "expected_attendees": 200,
            "duration_days": 1,
            "budget": {
                "total_budget": "70000.00",
                "currency": "INR",
            },
        },
    )
    assert event_res.status_code == 201
    event_id = event_res.json()["id"]

    res = client.post(
        "/api/v1/planning/food",
        json={
            "event_id": event_id,
            "meals": [{"meal_type": "LUNCH"}],
            "known_total_cost": "67500.00",
        },
    )
    assert res.status_code == 200
    data = res.json()
    cost_summary = data["cost_summary"]

    assert cost_summary["food_budget"] is None
    assert cost_summary["is_over_budget"] is None
    assert cost_summary["variance_amount"] is None
    assert float(cost_summary["total_event_budget"]) == 70000.00
    assert cost_summary["is_over_event_budget"] is False
    assert float(cost_summary["event_budget_variance"]) == -2500.00

    rec_codes = [r["code"] for r in data["recommendations"]]
    assert "REC_FOOD_BUDGET_DEFICIT" not in rec_codes
    assert "REC_FOOD_EVENT_BUDGET_DEFICIT" not in rec_codes
    assert not any("budget exceeded" in w.lower() for w in data["warnings"])


def test_api_food_planning_70k_budget_67500_cost_explicit_50k_allocation(client):
    """
    Regression test: Event has ₹70,000 total budget. Food cost is ₹67,500.
    Organizer explicitly specifies a ₹50,000 food allocation.
    Verifies that a food category deficit of ₹17,500 is accurately flagged,
    distinguishing the food budget from the overall event budget.
    """
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "Tech Expo",
            "event_type": "TECH_FEST",
            "expected_attendees": 250,
            "duration_days": 1,
            "budget": {
                "total_budget": "70000.00",
                "currency": "INR",
            },
        },
    )
    assert event_res.status_code == 201
    event_id = event_res.json()["id"]

    res = client.post(
        "/api/v1/planning/food",
        json={
            "event_id": event_id,
            "meals": [{"meal_type": "LUNCH"}],
            "known_total_cost": "67500.00",
            "food_budget": "50000.00",
        },
    )
    assert res.status_code == 200
    data = res.json()
    cost_summary = data["cost_summary"]

    assert float(cost_summary["food_budget"]) == 50000.00
    assert cost_summary["is_over_budget"] is True
    assert float(cost_summary["variance_amount"]) == 17500.00
    assert float(cost_summary["total_event_budget"]) == 70000.00
    assert cost_summary["is_over_event_budget"] is False
    assert float(cost_summary["event_budget_variance"]) == -2500.00

    rec_codes = [r["code"] for r in data["recommendations"]]
    assert "REC_FOOD_BUDGET_DEFICIT" in rec_codes
    assert "REC_FOOD_EVENT_BUDGET_DEFICIT" not in rec_codes

    deficit_rec = next(r for r in data["recommendations"] if r["code"] == "REC_FOOD_BUDGET_DEFICIT")
    assert "allocated food budget of ₹50,000.00 by ₹17,500.00" in deficit_rec["description"]
    assert any("Food budget exceeded" in w for w in data["warnings"])
    assert not any("Total event budget exceeded" in w for w in data["warnings"])


def test_api_food_planning_cost_exceeds_total_event_budget(client):
    """
    Regression test: Event has ₹70,000 total budget. Food cost is ₹75,000.
    Verifies that the system detects food alone exceeding the total event budget.
    """
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "Grand Symposium",
            "event_type": "CONFERENCE",
            "expected_attendees": 300,
            "duration_days": 1,
            "budget": {
                "total_budget": "70000.00",
                "currency": "INR",
            },
        },
    )
    assert event_res.status_code == 201
    event_id = event_res.json()["id"]

    res = client.post(
        "/api/v1/planning/food",
        json={
            "event_id": event_id,
            "meals": [{"meal_type": "LUNCH"}],
            "known_total_cost": "75000.00",
        },
    )
    assert res.status_code == 200
    data = res.json()
    cost_summary = data["cost_summary"]

    assert cost_summary["food_budget"] is None
    assert float(cost_summary["total_event_budget"]) == 70000.00
    assert cost_summary["is_over_event_budget"] is True
    assert float(cost_summary["event_budget_variance"]) == 5000.00

    rec_codes = [r["code"] for r in data["recommendations"]]
    assert "REC_FOOD_EVENT_BUDGET_DEFICIT" in rec_codes
    assert any("Total event budget exceeded" in w for w in data["warnings"])


# =========================================================================
# Regression Tests: Dietary Preference API Verification (Phase 2 Critical Fix)
# =========================================================================

def test_api_food_planning_vegetarian_only_240_servings(client):
    """API test: Selecting VEGETARIAN with 240 attendees yields 240 veg, 0 non-veg."""
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "Eco Summit 240",
            "event_type": "CONFERENCE",
            "expected_attendees": 240,
            "duration_days": 1,
        },
    )
    assert event_res.status_code == 201
    event_id = event_res.json()["id"]

    res = client.post(
        "/api/v1/planning/food",
        json={
            "event_id": event_id,
            "meals": [
                {
                    "meal_type": "LUNCH",
                    "user_participation_rate": 1.0,
                    # dietary_preference omitted -> inherits global
                }
            ],
            "default_dietary_preference": "VEGETARIAN",
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["total_estimated_servings"] == 240
    assert data["total_veg_servings"] == 240
    assert data["total_non_veg_servings"] == 0
    assert data["meal_plans"][0]["dietary_preference"] == "VEGETARIAN"
    assert data["meal_plans"][0]["veg_servings"] == 240
    assert data["meal_plans"][0]["non_veg_servings"] == 0


def test_api_food_planning_non_vegetarian_only_240_servings(client):
    """API test: Selecting NON_VEGETARIAN with 240 attendees yields 0 veg, 240 non-veg."""
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "Annual Gala 240",
            "event_type": "GALA",
            "expected_attendees": 240,
            "duration_days": 1,
        },
    )
    assert event_res.status_code == 201
    event_id = event_res.json()["id"]

    res = client.post(
        "/api/v1/planning/food",
        json={
            "event_id": event_id,
            "meals": [
                {
                    "meal_type": "DINNER",
                    "user_participation_rate": 1.0,
                }
            ],
            "default_dietary_preference": "NON_VEGETARIAN",
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["total_estimated_servings"] == 240
    assert data["total_veg_servings"] == 0
    assert data["total_non_veg_servings"] == 240
    assert data["meal_plans"][0]["dietary_preference"] == "NON_VEGETARIAN"
    assert data["meal_plans"][0]["veg_servings"] == 0
    assert data["meal_plans"][0]["non_veg_servings"] == 240


def test_api_food_planning_mixed_85_percent_240_servings(client):
    """API test: MIXED mode with 85% veg ratio yields 204 veg and 36 non-veg."""
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "Mixed Dining Summit",
            "event_type": "CONFERENCE",
            "expected_attendees": 240,
            "duration_days": 1,
        },
    )
    assert event_res.status_code == 201
    event_id = event_res.json()["id"]

    res = client.post(
        "/api/v1/planning/food",
        json={
            "event_id": event_id,
            "meals": [
                {
                    "meal_type": "LUNCH",
                    "user_participation_rate": 1.0,
                }
            ],
            "default_dietary_preference": "MIXED",
            "vegetarian_ratio": 0.85,
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["total_estimated_servings"] == 240
    assert data["total_veg_servings"] == 204
    assert data["total_non_veg_servings"] == 36
    assert data["total_veg_servings"] + data["total_non_veg_servings"] == 240


def test_api_food_planning_per_meal_override_precedence(client):
    """API test: Explicit per-meal override takes precedence over global default."""
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "Multi-Meal Conference",
            "event_type": "CONFERENCE",
            "expected_attendees": 120,
            "duration_days": 1,
        },
    )
    assert event_res.status_code == 201
    event_id = event_res.json()["id"]

    res = client.post(
        "/api/v1/planning/food",
        json={
            "event_id": event_id,
            "meals": [
                {
                    "meal_type": "LUNCH",
                    "user_participation_rate": 1.0,
                    # Inherits VEGETARIAN
                },
                {
                    "meal_type": "DINNER",
                    "user_participation_rate": 1.0,
                    "dietary_preference": "NON_VEGETARIAN",  # Explicit override
                },
            ],
            "default_dietary_preference": "VEGETARIAN",
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["total_estimated_servings"] == 240
    assert data["total_veg_servings"] == 120
    assert data["total_non_veg_servings"] == 120

    m1 = data["meal_plans"][0]
    assert m1["dietary_preference"] == "VEGETARIAN"
    assert m1["veg_servings"] == 120
    assert m1["non_veg_servings"] == 0

    m2 = data["meal_plans"][1]
    assert m2["dietary_preference"] == "NON_VEGETARIAN"
    assert m2["veg_servings"] == 0
    assert m2["non_veg_servings"] == 120


def test_api_food_default_category_rates_snack_tiers_and_editable_refreshments(client):
    """
    End-to-end API regression test:
    - Default rates: Lunch ₹150, Dinner ₹150, Snacks Standard ₹80, Refreshments ₹40.
    - Snack pricing tiers: BUDGET ₹50, STANDARD ₹80, PREMIUM ₹100.
    - Refreshments default ₹40 is editable via event assumption and stays independent of other categories.
    - Total catering cost equals exact sum of all category costs.
    """
    ev_res = client.post(
        "/api/v1/events",
        json={
            "name": "Annual Sustainability Forum",
            "event_type": "CONFERENCE",
            "expected_attendees": 100,
            "duration_days": 1,
        },
    )
    assert ev_res.status_code == 201
    event_id = ev_res.json()["id"]

    # 1. Default calculation across all 4 categories
    res_def = client.post(
        "/api/v1/planning/food",
        json={
            "event_id": event_id,
            "meals": [
                {"meal_type": "LUNCH", "name": "Main Lunch", "user_servings": 100},
                {"meal_type": "DINNER", "name": "Dinner", "user_servings": 100},
                {"meal_type": "SNACKS", "name": "Snacks", "user_servings": 100},
                {"meal_type": "REFRESHMENTS", "name": "Refreshments", "user_servings": 100},
            ],
        },
    )
    assert res_def.status_code == 200
    d_def = res_def.json()
    plans_def = {m["meal_type"]: m for m in d_def["meal_plans"]}
    assert Decimal(plans_def["LUNCH"]["unit_cost"]) == Decimal("150.00")
    assert Decimal(plans_def["DINNER"]["unit_cost"]) == Decimal("150.00")
    assert plans_def["SNACKS"]["pricing_tier"] == "STANDARD"
    assert Decimal(plans_def["SNACKS"]["unit_cost"]) == Decimal("80.00")
    assert Decimal(plans_def["REFRESHMENTS"]["unit_cost"]) == Decimal("40.00")
    # 15000 + 15000 + 8000 + 4000 = 42000
    assert Decimal(d_def["cost_summary"]["estimated_total_cost"]) == Decimal("42000.00")
    assert sum(Decimal(m["total_cost"]) for m in d_def["meal_plans"]) == Decimal(
        d_def["cost_summary"]["estimated_total_cost"]
    )

    # 2. Edit Refreshments assumption to ₹55 and select Snacks BUDGET (₹50) -> Lunch & Dinner remain ₹150
    assump_res = client.post(
        "/api/v1/assumptions",
        json={
            "event_id": event_id,
            "category": "FOOD",
            "parameter": "meal_cost_per_serving_refreshments",
            "value": "55.00",
            "unit": "INR/person",
            "source_type": "USER_PROVIDED",
        },
    )
    assert assump_res.status_code == 201

    res_edited = client.post(
        "/api/v1/planning/food",
        json={
            "event_id": event_id,
            "meals": [
                {"meal_type": "LUNCH", "name": "Main Lunch", "user_servings": 100},
                {"meal_type": "DINNER", "name": "Dinner", "user_servings": 100},
                {"meal_type": "SNACKS", "name": "Snacks", "user_servings": 100, "pricing_tier": "BUDGET"},
                {"meal_type": "REFRESHMENTS", "name": "Refreshments", "user_servings": 100},
            ],
        },
    )
    assert res_edited.status_code == 200
    d_ed = res_edited.json()
    plans_ed = {m["meal_type"]: m for m in d_ed["meal_plans"]}
    assert Decimal(plans_ed["LUNCH"]["unit_cost"]) == Decimal("150.00")
    assert Decimal(plans_ed["DINNER"]["unit_cost"]) == Decimal("150.00")
    assert plans_ed["SNACKS"]["pricing_tier"] == "BUDGET"
    assert Decimal(plans_ed["SNACKS"]["unit_cost"]) == Decimal("50.00")
    assert Decimal(plans_ed["REFRESHMENTS"]["unit_cost"]) == Decimal("55.00")
    # 15000 + 15000 + 5000 + 5500 = 40500
    assert Decimal(d_ed["cost_summary"]["estimated_total_cost"]) == Decimal("40500.00")

    # 3. Select Snacks PREMIUM (₹100)
    res_prem = client.post(
        "/api/v1/planning/food",
        json={
            "event_id": event_id,
            "meals": [
                {"meal_type": "SNACKS", "name": "Snacks", "user_servings": 50, "pricing_tier": "PREMIUM"},
                {"meal_type": "REFRESHMENTS", "name": "Refreshments", "user_servings": 100},
            ],
        },
    )
    assert res_prem.status_code == 200
    d_pr = res_prem.json()
    plans_pr = {m["meal_type"]: m for m in d_pr["meal_plans"]}
    assert plans_pr["SNACKS"]["pricing_tier"] == "PREMIUM"
    assert Decimal(plans_pr["SNACKS"]["unit_cost"]) == Decimal("100.00")
    assert Decimal(plans_pr["SNACKS"]["total_cost"]) == Decimal("5000.00")
    assert Decimal(plans_pr["REFRESHMENTS"]["unit_cost"]) == Decimal("55.00")
    assert Decimal(plans_pr["REFRESHMENTS"]["total_cost"]) == Decimal("5500.00")
    assert Decimal(d_pr["cost_summary"]["estimated_total_cost"]) == Decimal("10500.00")




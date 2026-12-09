"""
Integration tests for Milestone 3.1 Intelligent Recommendation Engine REST APIs.
Tests /suggestions, /audit, and /preview endpoints.
"""

from decimal import Decimal
import pytest


@pytest.fixture
def client(auth_client):
    return auth_client


def _create_owned_event(client) -> int:
    res = client.post(
        "/api/v1/events",
        json={
            "name": "Recommendation Test Event",
            "event_type": "WORKSHOP",
            "expected_attendees": 100,
            "duration_days": 1,
        },
    )
    assert res.status_code == 201
    return res.json()["id"]


def test_api_recommendations_suggestions_food(client):
    """Tests lightweight suggestions endpoint for Step 4 (Food) with configured attrition assumption."""
    # 1. Create test event
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "Food Suggestions Event",
            "event_type": "WORKSHOP",
            "expected_attendees": 100,
            "duration_days": 1,
        },
    )
    assert event_res.status_code == 201
    event_id = event_res.json()["id"]

    # 2. Configure food_participation_attrition_buffer_rate assumption for this event
    client.post(
        "/api/v1/assumptions",
        json={
            "event_id": event_id,
            "category": "FOOD",
            "parameter": "food_participation_attrition_buffer_rate",
            "value": "0.15",
            "unit": "fraction",
            "source_type": "ASSUMED",
            "confidence": "0.85",
        },
    )

    payload = {
        "event_id": event_id,
        "current_step": "FOOD",
        "module_context": {
            "food": {
                "event_id": event_id,
                "default_dietary_preference": "MIXED",
                "vegetarian_ratio": 0.70,
                "meals": [
                    {
                        "meal_type": "LUNCH",
                        "name": "Buffet Lunch",
                        "day": 1,
                        "attendee_count": 100,
                        "user_participation_rate": None,  # Uncustomized meal receives recommendation
                    }
                ],
            }
        },
    }
    response = client.post("/api/v1/planning/recommendations/suggestions", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["event_id"] == event_id
    assert data["current_step"] == "FOOD"
    assert len(data["suggestions"]) > 0

    attrition_sugg = next((s for s in data["suggestions"] if s["code"] == "REC_FOOD_BUFFER_CALIBRATION"), None)
    assert attrition_sugg is not None
    assert attrition_sugg["action"]["action_type"] == "SET_MEAL_PARTICIPATION_RATE"
    assert float(attrition_sugg["action"]["proposed_rate"]) == 0.85


def test_api_recommendations_suggestions_waste(client):
    """Tests lightweight suggestions endpoint for Step 5 (Waste)."""
    event_id = _create_owned_event(client)
    payload = {
        "event_id": event_id,
        "current_step": "WASTE",
        "module_context": {
            "waste": {
                "event_id": event_id,
                "attendee_count": 100,
                "packaging_items": [
                    {
                        "item_type": "PLATE",
                        "calculation_basis": "PER_PERSON",
                        "user_total_quantity": "100",
                        "user_reusable_quantity": "0",
                        "user_single_use_quantity": "100",
                    }
                ],
                "plastic_items": [],
                "other_waste_items": [],
            }
        },
    }
    response = client.post("/api/v1/planning/recommendations/suggestions", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert len(data["suggestions"]) > 0

    reusable_sugg = next((s for s in data["suggestions"] if s["code"] == "REC_WASTE_REUSABLE_CONVERSION"), None)
    assert reusable_sugg is not None
    assert reusable_sugg["action"]["action_type"] == "TOGGLE_PACKAGING_REUSABLE"


def test_api_recommendations_audit(client):
    """Tests comprehensive on-demand audit endpoint."""
    event_id = _create_owned_event(client)
    payload = {
        "event_id": event_id,
        "planning_request": {
            "event_id": event_id,
            "budget": "50000.00",
            "module_context": {
                "food": {
                    "event_id": event_id,
                    "default_dietary_preference": "MIXED",
                    "vegetarian_ratio": 0.70,
                    "food_budget": "10000.00",
                    "meals": [
                        {
                            "meal_type": "LUNCH",
                            "name": "Buffet Lunch",
                            "day": 1,
                            "attendee_count": 100,
                            "user_participation_rate": 1.0,
                        }
                    ],
                },
                "waste": {
                    "event_id": event_id,
                    "attendee_count": 100,
                    "packaging_items": [
                        {
                            "item_type": "PLATE",
                            "calculation_basis": "PER_PERSON",
                            "user_total_quantity": "100",
                            "user_single_use_quantity": "100",
                        }
                    ],
                    "plastic_items": [],
                    "other_waste_items": [],
                },
            },
        },
    }
    response = client.post("/api/v1/planning/recommendations/audit", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert "recommendations" in data
    assert len(data["recommendations"]) >= 2
    assert data["total_potential_savings"] is not None


def test_api_recommendations_preview_valid(client):
    """Tests preview endpoint with a valid action payload."""
    event_id = _create_owned_event(client)
    payload = {
        "event_id": event_id,
        "action": {
            "action_type": "SET_MEAL_PARTICIPATION_RATE",
            "meal_index": 0,
            "meal_name": "Buffet Lunch",
            "current_rate": "1.00",
            "proposed_rate": "0.85",
        },
        "current_planning_snapshot": {
            "event_id": event_id,
            "module_context": {
                "food": {
                    "event_id": event_id,
                    "default_dietary_preference": "MIXED",
                    "meals": [
                        {
                            "meal_type": "LUNCH",
                            "name": "Buffet Lunch",
                            "day": 1,
                            "attendee_count": 100,
                            "user_participation_rate": "1.00",
                        }
                    ],
                }
            },
        },
    }
    response = client.post("/api/v1/planning/recommendations/preview", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["action_valid"] is True
    assert data["stale_state_detected"] is False
    assert data["diff_summary"] is not None
    assert "100%" in data["diff_summary"]["current_display"]
    assert "85%" in data["diff_summary"]["proposed_display"]
    assert float(data["diff_summary"]["impact"]["cost_delta"]) < 0
    assert len(data["trade_offs"]) > 0


def test_api_recommendations_preview_stale(client):
    """Tests preview endpoint when action parameters conflict with current snapshot."""
    event_id = _create_owned_event(client)
    payload = {
        "event_id": event_id,
        "action": {
            "action_type": "SET_MEAL_PARTICIPATION_RATE",
            "meal_index": 0,
            "current_rate": "0.80",  # Mismatch with snapshot's 1.00
            "proposed_rate": "0.85",
        },
        "current_planning_snapshot": {
            "event_id": event_id,
            "module_context": {
                "food": {
                    "event_id": event_id,
                    "meals": [
                        {
                            "meal_type": "LUNCH",
                            "day": 1,
                            "attendee_count": 100,
                            "user_participation_rate": "1.00",
                        }
                    ],
                }
            },
        },
    }
    response = client.post("/api/v1/planning/recommendations/preview", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["action_valid"] is False
    assert data["stale_state_detected"] is True
    assert "was modified in the wizard" in data["stale_reason"]


"""
Unit tests for the AssumptionResolver domain engine.
Executed independently of FastAPI HTTP routing.
"""

from decimal import Decimal
from backend.app.models.event import Event
from backend.app.models.assumption import Assumption
from backend.app.planning.assumption_engine.manager import AssumptionResolver
from backend.app.schemas.assumption import AssumptionScope, AssumptionSourceType


def test_resolve_global_assumption(db_session):
    """Test resolving a parameter defined as a global assumption."""
    assumption = Assumption(
        event_id=None,
        category="WATER",
        parameter="water_per_person_per_day",
        value="5",
        unit="litres/person/day",
        source_type=AssumptionSourceType.ASSUMED.value,
        confidence=Decimal("0.85"),
        reference_notes="Baseline heuristic",
    )
    db_session.add(assumption)
    db_session.commit()

    resolved = AssumptionResolver.resolve(
        db=db_session,
        parameter="water_per_person_per_day",
    )

    assert resolved.is_resolved is True
    assert resolved.parameter == "water_per_person_per_day"
    assert resolved.value == "5"
    assert resolved.unit == "litres/person/day"
    assert resolved.source_type == AssumptionSourceType.ASSUMED
    assert resolved.scope == AssumptionScope.GLOBAL
    assert resolved.confidence == Decimal("0.85")
    assert "global" in resolved.explanation.lower()


def test_resolve_event_specific_assumption(db_session):
    """Test resolving a parameter defined specifically for an event."""
    event = Event(
        name="Hackathon 2026",
        event_type="HACKATHON",
        expected_attendees=200,
        duration_days=2,
    )
    db_session.add(event)
    db_session.commit()

    assumption = Assumption(
        event_id=event.id,
        category="FOOD",
        parameter="meal_cost_per_person",
        value="180",
        unit="INR/person/meal",
        source_type=AssumptionSourceType.USER_PROVIDED.value,
    )
    db_session.add(assumption)
    db_session.commit()

    resolved = AssumptionResolver.resolve(
        db=db_session,
        parameter="meal_cost_per_person",
        event_id=event.id,
    )

    assert resolved.is_resolved is True
    assert resolved.value == "180"
    assert resolved.unit == "INR/person/meal"
    assert resolved.source_type == AssumptionSourceType.USER_PROVIDED
    assert resolved.scope == AssumptionScope.EVENT
    assert "event-specific" in resolved.explanation.lower()


def test_event_specific_overrides_global(db_session):
    """
    Core Rule: Event-specific assumption must take precedence over
    a global assumption with the same parameter name.
    """
    event = Event(
        name="Tech Fest",
        event_type="TECH_FEST",
        expected_attendees=1000,
        duration_days=3,
    )
    db_session.add(event)
    db_session.commit()

    # 1. Global assumption (value = 5)
    global_assump = Assumption(
        event_id=None,
        category="WATER",
        parameter="water_per_person_per_day",
        value="5",
        unit="litres/person/day",
        source_type=AssumptionSourceType.REFERENCE.value,
    )
    # 2. Event override (value = 4)
    event_assump = Assumption(
        event_id=event.id,
        category="WATER",
        parameter="water_per_person_per_day",
        value="4",
        unit="litres/person/day",
        source_type=AssumptionSourceType.USER_PROVIDED.value,
    )
    db_session.add_all([global_assump, event_assump])
    db_session.commit()

    # Query with target event -> returns event override
    resolved_event = AssumptionResolver.resolve(
        db=db_session,
        parameter="water_per_person_per_day",
        event_id=event.id,
    )
    assert resolved_event.is_resolved is True
    assert resolved_event.value == "4"
    assert resolved_event.scope == AssumptionScope.EVENT
    assert resolved_event.source_type == AssumptionSourceType.USER_PROVIDED

    # Query without event -> returns global baseline
    resolved_global = AssumptionResolver.resolve(
        db=db_session,
        parameter="water_per_person_per_day",
        event_id=None,
    )
    assert resolved_global.is_resolved is True
    assert resolved_global.value == "5"
    assert resolved_global.scope == AssumptionScope.GLOBAL
    assert resolved_global.source_type == AssumptionSourceType.REFERENCE


def test_missing_assumption_reported_clearly(db_session):
    """
    Missing assumption must be explicitly reported as unresolved (never invented).
    Must be clearly distinguishable from zero or empty strings.
    """
    resolved = AssumptionResolver.resolve(
        db=db_session,
        parameter="unknown_energy_coefficient",
        event_id=42,
    )

    assert resolved.is_resolved is False
    assert resolved.value is None
    assert resolved.unit is None
    assert resolved.source_type is None
    assert resolved.scope is None
    assert "missing assumption" in resolved.explanation.lower()
    assert "unknown_energy_coefficient" in resolved.explanation


def test_source_type_provenance_preservation(db_session):
    """
    Verify that source types are preserved faithfully and never collapsed:
    USER_PROVIDED, REFERENCE, ASSUMED, ACTUAL, ML_PREDICTED.
    """
    sources = [
        ("param_user", AssumptionSourceType.USER_PROVIDED),
        ("param_ref", AssumptionSourceType.REFERENCE),
        ("param_assumed", AssumptionSourceType.ASSUMED),
        ("param_actual", AssumptionSourceType.ACTUAL),
        ("param_ml", AssumptionSourceType.ML_PREDICTED),
    ]

    for param, src in sources:
        db_session.add(
            Assumption(
                event_id=None,
                category="TEST",
                parameter=param,
                value="100",
                unit="units",
                source_type=src.value,
            )
        )
    db_session.commit()

    for param, expected_src in sources:
        res = AssumptionResolver.resolve(db=db_session, parameter=param)
        assert res.is_resolved is True
        assert res.source_type == expected_src


def test_actual_and_ml_predicted_not_converted_to_assumed(db_session):
    """
    Verify that ACTUAL measurements and ML_PREDICTED values maintain their
    distinct source types and are never converted into ASSUMED.
    """
    actual_record = Assumption(
        event_id=None,
        category="WATER",
        parameter="water_meter_reading",
        value="4300",
        unit="litres",
        source_type=AssumptionSourceType.ACTUAL.value,
    )
    ml_record = Assumption(
        event_id=None,
        category="ATTENDANCE",
        parameter="predicted_turnout",
        value="450",
        unit="attendees",
        source_type=AssumptionSourceType.ML_PREDICTED.value,
    )
    db_session.add_all([actual_record, ml_record])
    db_session.commit()

    res_actual = AssumptionResolver.resolve(db=db_session, parameter="water_meter_reading")
    assert res_actual.source_type == AssumptionSourceType.ACTUAL
    assert res_actual.source_type != AssumptionSourceType.ASSUMED

    res_ml = AssumptionResolver.resolve(db=db_session, parameter="predicted_turnout")
    assert res_ml.source_type == AssumptionSourceType.ML_PREDICTED
    assert res_ml.source_type != AssumptionSourceType.ASSUMED


def test_resolve_baseline_reference_default_for_cups(db_session):
    """
    Test that packaging_cup_per_person and reusable_ratio_cup resolve
    from documented baseline reference defaults when not seeded in the database.
    """
    # Neither parameter is in db_session
    res_cups = AssumptionResolver.resolve(
        db=db_session,
        parameter="packaging_cup_per_person",
        category="WASTE",
    )
    assert res_cups.is_resolved is True
    assert res_cups.value == "1"
    assert res_cups.unit == "items/person"
    assert res_cups.source_type == AssumptionSourceType.REFERENCE
    assert res_cups.scope == AssumptionScope.GLOBAL
    assert "baseline reference assumption" in res_cups.explanation.lower()

    res_ratio = AssumptionResolver.resolve(
        db=db_session,
        parameter="reusable_ratio_cup",
        category="WASTE",
    )
    assert res_ratio.is_resolved is True
    assert res_ratio.value == "0.40"
    assert res_ratio.unit == "ratio"
    assert res_ratio.source_type == AssumptionSourceType.REFERENCE
    assert res_ratio.scope == AssumptionScope.GLOBAL


def test_db_global_assumption_overrides_baseline_default(db_session):
    """
    Test that a global assumption in the database overrides the
    code-level baseline reference default.
    """
    db_assump = Assumption(
        event_id=None,
        category="WASTE",
        parameter="packaging_cup_per_person",
        value="2",
        unit="items/person",
        source_type=AssumptionSourceType.REFERENCE.value,
        reference_notes="Departmental catering policy",
    )
    db_session.add(db_assump)
    db_session.commit()

    res = AssumptionResolver.resolve(
        db=db_session,
        parameter="packaging_cup_per_person",
    )
    assert res.is_resolved is True
    assert res.value == "2"  # DB value (2) over default (1)
    assert res.source_type == AssumptionSourceType.REFERENCE
    assert "global reference assumption" in res.explanation.lower()


def test_event_specific_assumption_overrides_baseline_default(db_session):
    """
    Test that an event-specific assumption in the database overrides
    the code-level baseline reference default.
    """
    event = Event(
        name="Coffee Tasting Event",
        event_type="SEMINAR",
        expected_attendees=50,
        duration_days=1,
    )
    db_session.add(event)
    db_session.commit()

    event_assump = Assumption(
        event_id=event.id,
        category="WASTE",
        parameter="packaging_cup_per_person",
        value="3",
        unit="items/person",
        source_type=AssumptionSourceType.USER_PROVIDED.value,
    )
    db_session.add(event_assump)
    db_session.commit()

    res = AssumptionResolver.resolve(
        db=db_session,
        parameter="packaging_cup_per_person",
        event_id=event.id,
    )
    assert res.is_resolved is True
    assert res.value == "3"
    assert res.scope == AssumptionScope.EVENT
    assert res.source_type == AssumptionSourceType.USER_PROVIDED
    assert "event-specific" in res.explanation.lower()


def test_unconfigured_decorations_and_containers_remain_unresolved(db_session):
    """
    Test that parameters without universal baselines (decorations, containers)
    are explicitly reported as unresolved (is_resolved=False) and never fabricated.
    """
    res_dec = AssumptionResolver.resolve(
        db=db_session,
        parameter="other_decorations_per_event",
        category="WASTE",
    )
    assert res_dec.is_resolved is False
    assert res_dec.value is None
    assert "missing assumption" in res_dec.explanation.lower()

    res_cont = AssumptionResolver.resolve(
        db=db_session,
        parameter="other_containers_per_event",
        category="WASTE",
    )
    assert res_cont.is_resolved is False
    assert res_cont.value is None
    assert "missing assumption" in res_cont.explanation.lower()


def test_resolve_assumption_with_verification_status_and_effective_date(db_session):
    """
    Test that verification_status and effective_date stored on an assumption
    are correctly propagated to ResolvedAssumption.
    """
    import datetime
    from backend.app.schemas.assumption import AssumptionVerificationStatus

    eff_date = datetime.date(2026, 1, 15)
    assump = Assumption(
        event_id=None,
        category="LOGISTICS",
        parameter="fuel_rate_per_km",
        value="12.5",
        unit="INR/km",
        source_type=AssumptionSourceType.REFERENCE.value,
        confidence=Decimal("0.95"),
        verification_status="VERIFIED",
        effective_date=eff_date,
    )
    db_session.add(assump)
    db_session.commit()

    res = AssumptionResolver.resolve(
        db=db_session,
        parameter="fuel_rate_per_km",
    )

    assert res.is_resolved is True
    assert res.value == "12.5"
    assert res.verification_status == AssumptionVerificationStatus.VERIFIED
    assert res.effective_date == eff_date


def test_resolve_scheduling_operational_baseline_defaults(db_session):
    """
    Test that setup_duration_minutes_default, cleanup_duration_minutes_default,
    daily_operating_hours_default, and dietary_vegetarian_ratio_default resolve
    to their baseline reference defaults when not in the DB.
    """
    res_setup = AssumptionResolver.resolve(
        db=db_session,
        parameter="setup_duration_minutes_default",
    )
    assert res_setup.is_resolved is True
    assert res_setup.value == "60"
    assert res_setup.unit == "minutes"
    assert res_setup.scope == AssumptionScope.GLOBAL

    res_cleanup = AssumptionResolver.resolve(
        db=db_session,
        parameter="cleanup_duration_minutes_default",
    )
    assert res_cleanup.is_resolved is True
    assert res_cleanup.value == "45"
    assert res_cleanup.unit == "minutes"

    res_hours = AssumptionResolver.resolve(
        db=db_session,
        parameter="daily_operating_hours_default",
    )
    assert res_hours.is_resolved is True
    assert res_hours.value == "8"
    assert res_hours.unit == "hours"


def test_event_override_scheduling_baseline_default(db_session):
    """
    Test that an event-specific assumption for setup_duration_minutes_default
    overrides the baseline default.
    """
    event = Event(
        name="Large Concert",
        event_type="CONCERT",
        expected_attendees=5000,
        duration_days=1,
    )
    db_session.add(event)
    db_session.commit()

    assump = Assumption(
        event_id=event.id,
        category="OPERATIONS",
        parameter="setup_duration_minutes_default",
        value="120",
        unit="minutes",
        source_type=AssumptionSourceType.USER_PROVIDED.value,
    )
    db_session.add(assump)
    db_session.commit()

    res = AssumptionResolver.resolve(
        db=db_session,
        parameter="setup_duration_minutes_default",
        event_id=event.id,
    )
    assert res.is_resolved is True
    assert res.value == "120"
    assert res.scope == AssumptionScope.EVENT
    assert res.source_type == AssumptionSourceType.USER_PROVIDED


def test_expired_assumption_not_treated_as_current(db_session):
    """
    Test that an expired assumption is not silently treated as current,
    falling back to a baseline default or remaining unresolved.
    """
    event = Event(
        name="Expired Test Event",
        event_type="WORKSHOP",
        expected_attendees=50,
        duration_days=1,
    )
    db_session.add(event)
    db_session.commit()

    # Expired event assumption
    assump = Assumption(
        event_id=event.id,
        category="OPERATIONS",
        parameter="setup_duration_minutes_default",
        value="999",
        unit="minutes",
        source_type=AssumptionSourceType.USER_PROVIDED.value,
        verification_status="EXPIRED",
    )
    db_session.add(assump)
    db_session.commit()

    res = AssumptionResolver.resolve(
        db=db_session,
        parameter="setup_duration_minutes_default",
        event_id=event.id,
    )
    # Must NOT return the expired value (999)
    assert res.is_resolved is True
    assert res.value == "60"  # Fell back to baseline reference default
    assert res.scope == AssumptionScope.GLOBAL


def test_provisional_assumption_disclosed_in_explanation(db_session):
    """
    Test that a provisional assumption is clearly disclosed in explanation.
    """
    assump = Assumption(
        event_id=None,
        category="WATER",
        parameter="provisional_water_param",
        value="7",
        unit="litres/day",
        source_type=AssumptionSourceType.ASSUMED.value,
        verification_status="PROVISIONAL",
    )
    db_session.add(assump)
    db_session.commit()

    res = AssumptionResolver.resolve(
        db=db_session,
        parameter="provisional_water_param",
    )
    assert res.is_resolved is True
    assert res.value == "7"
    assert "provisional" in res.explanation.lower()




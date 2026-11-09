"""
Unit tests for CostService and BudgetService persistence and calculation integration.
"""

from decimal import Decimal
import pytest
from sqlalchemy.orm import Session

from backend.app.models.event import Event
from backend.app.schemas.cost import CostItemCreate, CostItemUpdate, CostSourceType, PricingUnit
from backend.app.services.cost_service import cost_service
from backend.app.services.budget_service import budget_service


def test_cost_service_crud_and_calculation(db_session: Session):
    """Verifies creating, calculating, listing, updating, and deleting cost items via CostService."""
    # 1. Create an event in DB
    event = Event(
        name="Robotics Symposium",
        event_type="TECH_FEST",
        expected_attendees=200,
        duration_days=2,
        location="Campus Hall B",
    )
    db_session.add(event)
    db_session.commit()
    db_session.refresh(event)

    # 2. Attach a budget
    budget = budget_service.set_event_budget(
        db=db_session,
        event_id=event.id,
        total_budget=Decimal("75000.00"),
    )
    assert budget.total_budget == Decimal("75000.00")

    # 3. Create a cost item: Audio Setup (Fixed, ₹8,000)
    item_in = CostItemCreate(
        name="Stage Audio & Microphones",
        category="EQUIPMENT_AV",
        amount=Decimal("8000.00"),
        unit_price=Decimal("8000.00"),
        pricing_unit=PricingUnit.PER_EVENT,
        quantity=Decimal("1.00"),
        source_type=CostSourceType.USER_PROVIDED,
        is_fixed=True,
    )
    created = cost_service.create_cost_item(db=db_session, event_id=event.id, item_in=item_in)
    assert created.id is not None
    assert created.event_id == event.id
    assert created.total_cost == Decimal("8000.00")
    assert created.is_fixed is True

    # 4. Create a variable cost item: Lanyards (₹15 per attendee, 200 attendees = ₹3,000)
    item_var = CostItemCreate(
        name="Attendee Lanyards",
        category="PRINTING_STATIONERY",
        amount=Decimal("15.00"),
        unit_price=Decimal("15.00"),
        pricing_unit=PricingUnit.PER_ATTENDEE,
        quantity=Decimal("1.00"),
        source_type=CostSourceType.USER_PROVIDED,
        is_fixed=False,
    )
    created_var = cost_service.create_cost_item(db=db_session, event_id=event.id, item_in=item_var)
    assert created_var.total_cost == Decimal("3000.00")  # 200 * 15

    # 5. List items
    items = cost_service.get_event_cost_items(db=db_session, event_id=event.id)
    assert len(items) == 2

    # 6. Calculate consolidated summary
    summary = cost_service.calculate_event_summary(db=db_session, event_id=event.id)
    assert summary.subtotal_cost == Decimal("11000.00")  # 8000 + 3000
    assert summary.fixed_costs_total == Decimal("8000.00")
    assert summary.variable_costs_total == Decimal("3000.00")
    assert summary.total_cost == Decimal("11000.00")
    assert summary.budget == Decimal("75000.00")
    assert summary.variance_amount == Decimal("64000.00")
    assert summary.is_over_budget is False

    # 7. Update an item
    updated = cost_service.update_cost_item(
        db=db_session,
        cost_item_id=created.id,
        item_in=CostItemUpdate(amount=Decimal("10000.00"), unit_price=Decimal("10000.00")),
    )
    assert updated.total_cost == Decimal("10000.00")

    # Re-calculate summary
    summary_updated = cost_service.calculate_event_summary(db=db_session, event_id=event.id)
    assert summary_updated.total_cost == Decimal("13000.00")  # 10000 + 3000

    # 8. Delete an item
    deleted = cost_service.delete_cost_item(db=db_session, cost_item_id=created.id)
    assert deleted is True
    items_after = cost_service.get_event_cost_items(db=db_session, event_id=event.id)
    assert len(items_after) == 1


def test_cost_service_tax_and_provenance(db_session: Session):
    """Verifies creating cost items with tax rates, taxable flags, and new provenance sources."""
    event = Event(
        name="Annual Gala",
        event_type="CEREMONY",
        expected_attendees=100,
        duration_days=1,
        location="Grand Ballroom",
    )
    db_session.add(event)
    db_session.commit()
    db_session.refresh(event)

    # 1. Vendor quotation with 5% catering tax
    item_in = CostItemCreate(
        name="Organic Banquet Catering",
        category="FOOD_CATERING",
        amount=Decimal("350.00"),
        unit_price=Decimal("350.00"),
        pricing_unit=PricingUnit.PER_SERVING,
        quantity=Decimal("100.00"),
        source_type=CostSourceType.CONFIRMED_QUOTATION,
        is_fixed=False,
        is_taxable=True,
        tax_rate_percent=Decimal("5.00"),
    )
    created = cost_service.create_cost_item(db=db_session, event_id=event.id, item_in=item_in)
    assert created.source_type == CostSourceType.CONFIRMED_QUOTATION
    assert created.is_taxable is True
    assert created.tax_rate_percent == Decimal("5.00")
    assert created.total_cost == Decimal("35000.00")

    # 2. Tax exempt municipal permit with HISTORICAL_ACTUAL provenance
    permit_in = CostItemCreate(
        name="Municipal Music Permit",
        category="OTHER",
        amount=Decimal("2500.00"),
        unit_price=Decimal("2500.00"),
        pricing_unit=PricingUnit.PER_EVENT,
        quantity=Decimal("1.00"),
        source_type=CostSourceType.HISTORICAL_ACTUAL,
        is_fixed=True,
        is_taxable=False,
    )
    permit = cost_service.create_cost_item(db=db_session, event_id=event.id, item_in=permit_in)
    assert permit.source_type == CostSourceType.HISTORICAL_ACTUAL
    assert permit.is_taxable is False
    assert permit.tax_rate_percent is None



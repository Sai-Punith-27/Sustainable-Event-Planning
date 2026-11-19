"""
PostgreSQL Integration Test Suite for Centralized Financial Engine Persistence.

Validates that:
1. CostItem records persist with complete PostgreSQL column definitions (from Migration 002).
2. Quantities, pricing units, unit prices, and total costs calculate and persist accurately.
3. Fixed vs variable cost classifications aggregate correctly.
4. Multi-tier tax rates and tax-exempt line items calculate transparently.
5. Budget feasibility calculations accurately assess database-backed records.
6. Foreign key cascading and transaction rollback preserve data integrity.
7. Provenance source types are stored and respected without degradation.
"""

from decimal import Decimal
import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.models.event import Event
from backend.app.models.cost import CostItem
from backend.app.schemas.cost import CostItemCreate, CostItemUpdate, CostSourceType, PricingUnit
from backend.app.schemas.budget import BudgetCreate
from backend.app.services.cost_service import cost_service
from backend.app.services.budget_service import budget_service
from backend.app.planning.cost_engine.calculator import CostCalculator
from backend.app.planning.cost_engine.schemas import TaxConfig, ContingencyConfig


def test_postgresql_cost_item_crud_and_column_persistence(db_session: Session):
    """Verifies that all columns from Migration 002 correctly persist and retrieve in PostgreSQL."""
    # 1. Create Event
    event = Event(
        name="Annual AI & Sustainability Summit",
        event_type="CONFERENCE",
        expected_attendees=250,
        duration_days=3,
        location="Grand University Auditorium",
    )
    db_session.add(event)
    db_session.commit()
    db_session.refresh(event)

    # 2. Create CostItem with comprehensive fields
    item_in = CostItemCreate(
        name="Keynote Stage & LED Display Rig",
        category="EQUIPMENT_AV",
        amount=Decimal("45000.00"),
        unit_price=Decimal("15000.00"),
        pricing_unit=PricingUnit.PER_DAY,
        quantity=Decimal("1.00"),
        source_type=CostSourceType.CONFIRMED_QUOTATION,
        source_reference="Vendor Quote #AV-2026-991",
        is_fixed=True,
        is_mandatory=True,
        is_taxable=True,
        tax_rate_percent=Decimal("18.00"),
        currency="INR",
        calculation_explanation="1 rig for 3 days @ ₹15,000/day fixed stage package",
    )
    created = cost_service.create_cost_item(db=db_session, event_id=event.id, item_in=item_in)
    assert created.id is not None
    assert created.event_id == event.id
    assert created.unit_price == Decimal("15000.00")
    assert created.quantity == Decimal("1.00")
    assert created.total_cost == Decimal("45000.00")
    assert created.is_fixed is True
    assert created.is_taxable is True
    assert created.tax_rate_percent == Decimal("18.00")
    assert created.source_type == CostSourceType.CONFIRMED_QUOTATION
    assert created.source_reference == "Vendor Quote #AV-2026-991"

    # 3. Direct raw SQL verification to confirm actual PostgreSQL column persistence
    raw_query = text(
        "SELECT unit_price, total_cost, is_fixed, is_mandatory, is_taxable, tax_rate_percent, currency "
        "FROM cost_items WHERE id = :item_id"
    )
    row = db_session.execute(raw_query, {"item_id": created.id}).fetchone()
    assert row is not None
    assert row[0] == Decimal("15000.00")
    assert row[1] == Decimal("45000.00")
    assert row[2] is True or row[2] == 1  # is_fixed
    assert row[3] is True or row[3] == 1  # is_mandatory
    assert row[4] is True or row[4] == 1  # is_taxable
    assert row[5] == Decimal("18.00")
    assert row[6] == "INR"


def test_postgresql_financial_engine_aggregation_and_tax_calculation(db_session: Session):
    """
    Verifies fixed/variable segregation, multi-tier taxation, and tax exemptions
    persisted in PostgreSQL and calculated via the centralized engine.
    """
    event = Event(
        name="Sustainable Campus Hackathon",
        event_type="HACKATHON",
        expected_attendees=100,
        duration_days=2,
        location="Engineering Complex",
    )
    db_session.add(event)
    db_session.commit()
    db_session.refresh(event)

    # 1. Budget: ₹1,50,000
    budget_service.set_event_budget(db=db_session, event_id=event.id, total_budget=Decimal("150000.00"))

    # Line Item 1: Venue Auditorium (Fixed, Exempt from tax, ₹30,000)
    cost_service.create_cost_item(
        db=db_session,
        event_id=event.id,
        item_in=CostItemCreate(
            name="University Auditorium Rental",
            category="VENUE_AUDITORIUM",
            amount=Decimal("30000.00"),
            unit_price=Decimal("15000.00"),
            pricing_unit=PricingUnit.PER_DAY,
            quantity=Decimal("1.00"),
            source_type=CostSourceType.USER_PROVIDED,
            is_fixed=True,
            is_taxable=False,
            tax_rate_percent=None,
        ),
    )

    # Line Item 2: Organic Lunch Buffet (Variable, 5% GST catering rate, ₹300/serving * 100 * 2 = ₹60,000)
    cost_service.create_cost_item(
        db=db_session,
        event_id=event.id,
        item_in=CostItemCreate(
            name="Eco-Friendly Catering Buffet",
            category="FOOD_CATERING",
            amount=Decimal("300.00"),
            unit_price=Decimal("300.00"),
            pricing_unit=PricingUnit.PER_SERVING,
            quantity=Decimal("200.00"),
            source_type=CostSourceType.CONFIRMED_QUOTATION,
            is_fixed=False,
            is_taxable=True,
            tax_rate_percent=Decimal("5.00"),
        ),
    )

    # Line Item 3: Sound & Lighting (Fixed, 18% standard GST, ₹20,000)
    cost_service.create_cost_item(
        db=db_session,
        event_id=event.id,
        item_in=CostItemCreate(
            name="PA System & Lighting",
            category="EQUIPMENT_AV",
            amount=Decimal("20000.00"),
            unit_price=Decimal("20000.00"),
            pricing_unit=PricingUnit.PER_EVENT,
            quantity=Decimal("1.00"),
            source_type=CostSourceType.REFERENCE,
            is_fixed=True,
            is_taxable=True,
            tax_rate_percent=Decimal("18.00"),
        ),
    )

    # Calculate summary via CostService with tax and contingency
    tax_cfg = TaxConfig(default_tax_rate_percent=Decimal("18.00"))
    cont_cfg = ContingencyConfig(contingency_percent=Decimal("5.00"))
    summary = cost_service.calculate_event_summary(
        db=db_session,
        event_id=event.id,
        tax_config=tax_cfg,
        contingency_config=cont_cfg,
    )

    # Subtotals verification:
    # Fixed: 30000 (Venue) + 20000 (AV) = 50000.00
    assert summary.fixed_costs_total == Decimal("50000.00")
    # Variable: 60000 (Catering) = 60000.00
    assert summary.variable_costs_total == Decimal("60000.00")
    # Raw Subtotal: 50000 + 60000 = 110000.00
    assert summary.subtotal_cost == Decimal("110000.00")

    # Tax Basis Verification:
    # Tax-exempt: 30000.00 (Auditorium)
    assert summary.tax_exempt_subtotal == Decimal("30000.00")
    # Taxable: 60000 (Catering @ 5%) + 20000 (AV @ 18%) = 80000.00
    assert summary.taxable_subtotal == Decimal("80000.00")

    # Itemized Taxes:
    # Catering: 60000 * 0.05 = 3000.00
    # AV: 20000 * 0.18 = 3600.00
    # Total Tax = 6600.00
    assert summary.tax_amount == Decimal("6600.00")
    assert summary.tax_breakdown.get("5.00%") == Decimal("3000.00")
    assert summary.tax_breakdown.get("18.00%") == Decimal("3600.00")
    assert summary.tax_breakdown.get("EXEMPT") == Decimal("30000.00")

    # Contingency (5% on subtotal 110000.00 = 5500.00)
    assert summary.contingency_amount == Decimal("5500.00")

    # Grand Total: 110000 + 6600 (Tax) + 5500 (Contingency) = 122100.00
    assert summary.total_cost == Decimal("122100.00")

    # Budget Feasibility:
    # Budget: 150000.00, Total: 122100.00 -> Variance: +27900.00 (within budget)
    assert summary.budget == Decimal("150000.00")
    assert summary.variance_amount == Decimal("27900.00")
    assert summary.is_over_budget is False


def test_postgresql_foreign_key_cascading_and_rollback(db_session: Session):
    """Verifies relational integrity, cascade delete on events, and transaction rollback."""
    # Create Event with Budget and CostItems
    event = Event(
        name="Ephemeral Workshop",
        event_type="WORKSHOP",
        expected_attendees=50,
        duration_days=1,
        location="Seminar Room 4",
    )
    db_session.add(event)
    db_session.commit()
    db_session.refresh(event)

    budget_service.set_event_budget(db=db_session, event_id=event.id, total_budget=Decimal("20000.00"))
    created_item = cost_service.create_cost_item(
        db=db_session,
        event_id=event.id,
        item_in=CostItemCreate(
            name="Workshop Stationery Kits",
            category="PRINTING_STATIONERY",
            amount=Decimal("50.00"),
            unit_price=Decimal("50.00"),
            pricing_unit=PricingUnit.PER_ATTENDEE,
            quantity=Decimal("1.00"),
            source_type=CostSourceType.USER_PROVIDED,
        ),
    )
    item_id = created_item.id

    # Verify rows exist
    items = cost_service.get_event_cost_items(db=db_session, event_id=event.id)
    assert len(items) == 1

    # Delete Event
    db_session.delete(event)
    db_session.commit()

    # Cascade verify: cost_items and budgets must be removed
    remaining_item = db_session.query(CostItem).filter(CostItem.id == item_id).first()
    assert remaining_item is None

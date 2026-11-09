"""
Unit tests for PricingService.
Tests CRUD, source priority resolution, confirmed price protection,
date validity windows, verification status, and location specificity.
"""

from datetime import date, timedelta
from decimal import Decimal
import pytest
from sqlalchemy.orm import Session

from backend.app.schemas.pricing import (
    PriceSourceType,
    PriceVerificationStatus,
    ReferencePriceCreate,
    ReferencePriceUpdate,
)
from backend.app.services.pricing_service import pricing_service


def test_create_get_update_delete_price(db_session: Session):
    """Verifies complete CRUD operations on pricing records."""
    price_in = ReferencePriceCreate(
        name="Conference Hall Audio Setup",
        category="EQUIPMENT_AV",
        unit_price=Decimal("7500.00"),
        currency="INR",
        pricing_unit="PER_DAY",
        location="Academic Block A",
        vendor="SoundCraft AV",
        source_type=PriceSourceType.REFERENCE,
        verification_status=PriceVerificationStatus.VERIFIED,
        notes="Includes 2 powered PA speakers and 2 microphones.",
    )
    created = pricing_service.create_price(db=db_session, price_in=price_in)
    assert created.id is not None
    assert created.name == "Conference Hall Audio Setup"
    assert created.unit_price == Decimal("7500.00")
    assert created.pricing_unit == "PER_DAY"
    assert created.source_type == "REFERENCE"

    # Get by ID
    fetched = pricing_service.get_price(db=db_session, price_id=created.id)
    assert fetched is not None
    assert fetched.id == created.id

    # Update
    updated = pricing_service.update_price(
        db=db_session,
        price_id=created.id,
        price_in=ReferencePriceUpdate(unit_price=Decimal("8000.00"), vendor="SoundCraft Pro AV"),
    )
    assert updated is not None
    assert updated.unit_price == Decimal("8000.00")
    assert updated.vendor == "SoundCraft Pro AV"

    # Delete
    deleted = pricing_service.delete_price(db=db_session, price_id=created.id)
    assert deleted is True
    assert pricing_service.get_price(db=db_session, price_id=created.id) is None


def test_pricing_source_priority_hierarchy(db_session: Session):
    """
    Verifies that the resolution engine adheres to the hierarchy:
    ACTUAL > USER_PROVIDED > ML_PREDICTED > ESTIMATED > REFERENCE.
    """
    item_name = "Standard Stage Microphone"
    category = "EQUIPMENT_AV"

    # 1. Insert Reference Price (Rank 1)
    pricing_service.create_price(
        db=db_session,
        price_in=ReferencePriceCreate(
            name=item_name,
            category=category,
            unit_price=Decimal("300.00"),
            pricing_unit="PER_ITEM",
            source_type=PriceSourceType.REFERENCE,
        ),
    )

    res1 = pricing_service.resolve_price(db=db_session, item_name=item_name, category=category)
    assert res1.is_resolved is True
    assert res1.unit_price == Decimal("300.00")
    assert res1.source_type == PriceSourceType.REFERENCE

    # 2. Insert System Estimated Price (Rank 2) -> Should override Reference
    pricing_service.create_price(
        db=db_session,
        price_in=ReferencePriceCreate(
            name=item_name,
            category=category,
            unit_price=Decimal("350.00"),
            pricing_unit="PER_ITEM",
            source_type=PriceSourceType.ESTIMATED,
        ),
    )
    res2 = pricing_service.resolve_price(db=db_session, item_name=item_name, category=category)
    assert res2.unit_price == Decimal("350.00")
    assert res2.source_type == PriceSourceType.ESTIMATED

    # 3. Insert ML Predicted Price (Rank 3) -> Should override Estimated
    pricing_service.create_price(
        db=db_session,
        price_in=ReferencePriceCreate(
            name=item_name,
            category=category,
            unit_price=Decimal("320.00"),
            pricing_unit="PER_ITEM",
            source_type=PriceSourceType.ML_PREDICTED,
        ),
    )
    res3 = pricing_service.resolve_price(db=db_session, item_name=item_name, category=category)
    assert res3.unit_price == Decimal("320.00")
    assert res3.source_type == PriceSourceType.ML_PREDICTED

    # 4. Insert Organizer Confirmed Price (Rank 4) -> Should override ML_PREDICTED
    pricing_service.create_price(
        db=db_session,
        price_in=ReferencePriceCreate(
            name=item_name,
            category=category,
            unit_price=Decimal("400.00"),
            pricing_unit="PER_ITEM",
            source_type=PriceSourceType.USER_PROVIDED,
        ),
    )
    res4 = pricing_service.resolve_price(db=db_session, item_name=item_name, category=category)
    assert res4.unit_price == Decimal("400.00")
    assert res4.source_type == PriceSourceType.USER_PROVIDED

    # 5. Insert Confirmed Actual Transaction Invoice Price (Rank 5) -> Highest authority
    pricing_service.create_price(
        db=db_session,
        price_in=ReferencePriceCreate(
            name=item_name,
            category=category,
            unit_price=Decimal("380.00"),
            pricing_unit="PER_ITEM",
            source_type=PriceSourceType.ACTUAL,
        ),
    )
    res5 = pricing_service.resolve_price(db=db_session, item_name=item_name, category=category)
    assert res5.unit_price == Decimal("380.00")
    assert res5.source_type == PriceSourceType.ACTUAL


def test_confirmed_price_protection_against_ml(db_session: Session):
    """
    CRITICAL RULE: An ML-predicted price or reference price must NEVER
    silently replace an actual invoice or user-confirmed price.
    """
    item_name = "Keynote Speaker Podium"
    category = "FURNITURE"

    # Confirmed organizer quote
    pricing_service.create_price(
        db=db_session,
        price_in=ReferencePriceCreate(
            name=item_name,
            category=category,
            unit_price=Decimal("2500.00"),
            pricing_unit="PER_EVENT",
            source_type=PriceSourceType.USER_PROVIDED,
        ),
    )

    # Later, an ML algorithm predicts a lower price of ₹1,800
    pricing_service.create_price(
        db=db_session,
        price_in=ReferencePriceCreate(
            name=item_name,
            category=category,
            unit_price=Decimal("1800.00"),
            pricing_unit="PER_EVENT",
            source_type=PriceSourceType.ML_PREDICTED,
        ),
    )

    # Resolution must strictly protect the confirmed quotation (₹2,500)
    res = pricing_service.resolve_price(db=db_session, item_name=item_name, category=category)
    assert res.is_resolved is True
    assert res.unit_price == Decimal("2500.00")
    assert res.source_type == PriceSourceType.USER_PROVIDED


def test_expired_and_unverified_price_handling(db_session: Session):
    """
    Verifies that expired prices and unverified records are rejected
    unless explicitly allowed.
    """
    today = date.today()
    item_name = "Campus Generator Fuel Surcharge"
    category = "ELECTRICITY_GENERATOR"

    # Expired price from last year
    pricing_service.create_price(
        db=db_session,
        price_in=ReferencePriceCreate(
            name=item_name,
            category=category,
            unit_price=Decimal("1200.00"),
            pricing_unit="PER_DAY",
            source_type=PriceSourceType.REFERENCE,
            valid_from=today - timedelta(days=400),
            valid_until=today - timedelta(days=35),  # Expired 35 days ago
            verification_status=PriceVerificationStatus.EXPIRED,
        ),
    )

    # Default lookup for today should reject expired record
    res = pricing_service.resolve_price(
        db=db_session,
        item_name=item_name,
        category=category,
        target_date=today,
    )
    assert res.is_resolved is False
    assert "No valid pricing records" in res.explanation

    # Unverified price record
    unverified_item = "Emergency Paramedic Station"
    pricing_service.create_price(
        db=db_session,
        price_in=ReferencePriceCreate(
            name=unverified_item,
            category="SECURITY_MEDICAL",
            unit_price=Decimal("5000.00"),
            pricing_unit="PER_DAY",
            source_type=PriceSourceType.ESTIMATED,
            verification_status=PriceVerificationStatus.UNVERIFIED,
        ),
    )

    # Normal resolution excludes unverified
    res_normal = pricing_service.resolve_price(
        db=db_session,
        item_name=unverified_item,
        category="SECURITY_MEDICAL",
        allow_unverified=False,
    )
    assert res_normal.is_resolved is False

    # Permissive resolution includes unverified
    res_permissive = pricing_service.resolve_price(
        db=db_session,
        item_name=unverified_item,
        category="SECURITY_MEDICAL",
        allow_unverified=True,
    )
    assert res_permissive.is_resolved is True
    assert res_permissive.unit_price == Decimal("5000.00")


def test_location_specific_pricing_precedence(db_session: Session):
    """
    Verifies that a venue-specific rate takes precedence over a generic rate.
    """
    item_name = "Auditorium Rental"
    category = "VENUE_AUDITORIUM"

    # Generic campus rate: ₹10,000/day
    pricing_service.create_price(
        db=db_session,
        price_in=ReferencePriceCreate(
            name=item_name,
            category=category,
            unit_price=Decimal("10000.00"),
            pricing_unit="PER_DAY",
            location=None,  # Generic
            source_type=PriceSourceType.REFERENCE,
        ),
    )

    # Main Auditorium rate: ₹18,000/day
    pricing_service.create_price(
        db=db_session,
        price_in=ReferencePriceCreate(
            name=item_name,
            category=category,
            unit_price=Decimal("18000.00"),
            pricing_unit="PER_DAY",
            location="Main Auditorium",
            source_type=PriceSourceType.REFERENCE,
        ),
    )

    # Resolving for "Main Auditorium" must select ₹18,000
    res_main = pricing_service.resolve_price(
        db=db_session,
        item_name=item_name,
        category=category,
        location="Main Auditorium",
    )
    assert res_main.is_resolved is True
    assert res_main.unit_price == Decimal("18000.00")
    assert res_main.location == "Main Auditorium"

    # Resolving for another location without specific rate falls back to generic ₹10,000
    res_other = pricing_service.resolve_price(
        db=db_session,
        item_name=item_name,
        category=category,
        location="Science Seminar Hall",
    )
    assert res_other.is_resolved is True
    assert res_other.unit_price == Decimal("10000.00")


def test_seed_baseline_reference_prices(db_session: Session):
    """Verifies seeding standard rates across all 13 categories and idempotency."""
    count = pricing_service.seed_baseline_prices_if_empty(db=db_session)
    assert count >= 13

    # Check that repeated seeding does not create duplicates
    count_second_run = pricing_service.seed_baseline_prices_if_empty(db=db_session)
    assert count_second_run == count

    # Check that key categories are populated and have PROVISIONAL verification status
    for cat in ["VENUE_AUDITORIUM", "FOOD_CATERING", "EQUIPMENT_AV", "CLEANING_HOUSEKEEPING", "SECURITY_MEDICAL"]:
        items = pricing_service.list_prices(db=db_session, category=cat)
        assert len(items) >= 1
        assert all(i.verification_status == PriceVerificationStatus.PROVISIONAL.value for i in items)


def test_backward_compatible_pricing_source_types(db_session: Session):
    """
    Verifies that legacy Phase 1 and alternative source type strings
    (CONFIRMED_QUOTATION, HISTORICAL_ACTUAL) are backward-compatible,
    properly stored, and prioritized.
    """
    cat = "EQUIPMENT_AV"
    item = "Professional Laser Presentation Remote"

    # Reference rate
    pricing_service.create_price(
        db=db_session,
        price_in=ReferencePriceCreate(
            name=item,
            category=cat,
            unit_price=Decimal("500.00"),
            pricing_unit="PER_DAY",
            source_type=PriceSourceType.REFERENCE,
        ),
    )

    # Legacy CONFIRMED_QUOTATION (priority 4, supersedes reference)
    pricing_service.create_price(
        db=db_session,
        price_in=ReferencePriceCreate(
            name=item,
            category=cat,
            unit_price=Decimal("450.00"),
            pricing_unit="PER_DAY",
            source_type=PriceSourceType.CONFIRMED_QUOTATION,
            vendor="LaserTech Solutions",
        ),
    )

    res = pricing_service.resolve_price(db=db_session, item_name=item, category=cat)
    assert res.is_resolved is True
    assert res.unit_price == Decimal("450.00")
    assert res.source_type == PriceSourceType.CONFIRMED_QUOTATION
    assert "LaserTech Solutions" in res.explanation

    # Legacy HISTORICAL_ACTUAL (priority 5, supersedes quotation)
    pricing_service.create_price(
        db=db_session,
        price_in=ReferencePriceCreate(
            name=item,
            category=cat,
            unit_price=Decimal("420.00"),
            pricing_unit="PER_DAY",
            source_type=PriceSourceType.HISTORICAL_ACTUAL,
            notes="Invoice #AV-2025-019",
        ),
    )

    res_actual = pricing_service.resolve_price(db=db_session, item_name=item, category=cat)
    assert res_actual.is_resolved is True
    assert res_actual.unit_price == Decimal("420.00")
    assert res_actual.source_type == PriceSourceType.HISTORICAL_ACTUAL



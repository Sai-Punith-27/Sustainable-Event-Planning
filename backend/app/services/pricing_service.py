"""
Pricing Management Service.
Coordinates price catalog persistence, querying, date-validity checks,
source priority resolution, and fallback logic across all 13 event cost categories.
"""

from datetime import date
from decimal import Decimal
from typing import List, Optional, Tuple
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from backend.app.models.pricing import ReferencePrice
from backend.app.schemas.pricing import (
    PriceResolutionRequest,
    PriceSourceType,
    PriceVerificationStatus,
    ReferencePriceCreate,
    ReferencePriceResponse,
    ReferencePriceUpdate,
    ResolvedPrice,
)
from backend.app.planning.cost_engine.schemas import CostCategory, PricingUnit


# Priority hierarchy weights: higher rank takes precedence
SOURCE_PRIORITY_WEIGHTS = {
    PriceSourceType.ACTUAL: 5,
    PriceSourceType.HISTORICAL_ACTUAL: 5,
    PriceSourceType.CONFIRMED_QUOTATION: 4,
    PriceSourceType.USER_PROVIDED: 4,
    PriceSourceType.ML_PREDICTED: 3,
    PriceSourceType.ESTIMATED: 2,
    PriceSourceType.REFERENCE: 1,
}


class PricingService:
    """
    Centralized service for managing and resolving event pricing data.
    Ensures that event planning calculations use reliable, traceable,
    and configurable prices rather than scattered hardcoded values.
    """

    @classmethod
    def create_price(
        cls,
        db: Session,
        price_in: ReferencePriceCreate,
    ) -> ReferencePrice:
        """Creates a new pricing record."""
        # Normalize category
        norm_cat = CostCategory.normalize(price_in.category)
        norm_unit = PricingUnit.normalize(price_in.pricing_unit)

        db_price = ReferencePrice(
            name=price_in.name.strip(),
            category=norm_cat,
            unit_price=price_in.unit_price,
            currency=price_in.currency.upper(),
            pricing_unit=norm_unit,
            location=price_in.location.strip() if price_in.location else None,
            vendor=price_in.vendor.strip() if price_in.vendor else None,
            source_type=price_in.source_type.value,
            valid_from=price_in.valid_from,
            valid_until=price_in.valid_until,
            verification_status=price_in.verification_status.value,
            is_active=price_in.is_active,
            notes=price_in.notes,
        )
        db.add(db_price)
        db.commit()
        db.refresh(db_price)
        return db_price

    @classmethod
    def get_price(cls, db: Session, price_id: int) -> Optional[ReferencePrice]:
        """Retrieves a single price record by ID."""
        return db.query(ReferencePrice).filter(ReferencePrice.id == price_id).first()

    @classmethod
    def list_prices(
        cls,
        db: Session,
        category: Optional[str] = None,
        location: Optional[str] = None,
        source_type: Optional[str] = None,
        verification_status: Optional[str] = None,
        is_active: Optional[bool] = None,
        skip: int = 0,
        limit: int = 100,
    ) -> List[ReferencePrice]:
        """Lists price records with optional filtering."""
        query = db.query(ReferencePrice)
        if category:
            query = query.filter(ReferencePrice.category == CostCategory.normalize(category))
        if location:
            query = query.filter(ReferencePrice.location.ilike(f"%{location.strip()}%"))
        if source_type:
            query = query.filter(ReferencePrice.source_type == source_type.strip().upper())
        if verification_status:
            query = query.filter(ReferencePrice.verification_status == verification_status.strip().upper())
        if is_active is not None:
            query = query.filter(ReferencePrice.is_active == is_active)

        return query.order_by(ReferencePrice.category, ReferencePrice.name).offset(skip).limit(limit).all()

    @classmethod
    def update_price(
        cls,
        db: Session,
        price_id: int,
        price_in: ReferencePriceUpdate,
    ) -> Optional[ReferencePrice]:
        """Updates an existing pricing record."""
        db_price = cls.get_price(db, price_id)
        if not db_price:
            return None

        update_dict = price_in.model_dump(exclude_unset=True)
        if "category" in update_dict and update_dict["category"]:
            update_dict["category"] = CostCategory.normalize(update_dict["category"])
        if "pricing_unit" in update_dict and update_dict["pricing_unit"]:
            update_dict["pricing_unit"] = PricingUnit.normalize(update_dict["pricing_unit"])
        if "source_type" in update_dict and update_dict["source_type"]:
            update_dict["source_type"] = update_dict["source_type"].value
        if "verification_status" in update_dict and update_dict["verification_status"]:
            update_dict["verification_status"] = update_dict["verification_status"].value

        for key, val in update_dict.items():
            setattr(db_price, key, val)

        db.commit()
        db.refresh(db_price)
        return db_price

    @classmethod
    def delete_price(cls, db: Session, price_id: int) -> bool:
        """Deletes a pricing record."""
        db_price = cls.get_price(db, price_id)
        if not db_price:
            return False
        db.delete(db_price)
        db.commit()
        return True

    @classmethod
    def resolve_price(
        cls,
        db: Session,
        item_name: str,
        category: str,
        location: Optional[str] = None,
        target_date: Optional[date] = None,
        allow_unverified: bool = False,
    ) -> ResolvedPrice:
        """
        Resolves the authoritative price for an item or service according to:
        1. Name and category matching.
        2. Location specificity (exact location match takes precedence over general/null).
        3. Date window validity: valid_from <= target_date <= valid_until.
        4. Priority hierarchy: ACTUAL (5) > USER_PROVIDED (4) > ML_PREDICTED (3) > ESTIMATED (2) > REFERENCE (1).
        5. Verification filtering: unverified or expired records are excluded unless allow_unverified=True.
        """
        norm_cat = CostCategory.normalize(category)
        clean_name = item_name.strip()
        eff_date = target_date or date.today()

        # Query all active candidates matching item name and category
        query = db.query(ReferencePrice).filter(
            ReferencePrice.category == norm_cat,
            ReferencePrice.is_active == True,
            ReferencePrice.name.ilike(f"%{clean_name}%"),
        )

        candidates = query.all()
        if not candidates:
            return ResolvedPrice(
                item_name=clean_name,
                category=norm_cat,
                is_resolved=False,
                explanation=f"Missing price: No pricing record found for '{clean_name}' in category '{norm_cat}'.",
            )

        # Filter and score candidates
        scored_candidates: List[Tuple[int, int, ReferencePrice, str]] = []

        for p in candidates:
            # Date validity check
            if p.valid_from and p.valid_from > eff_date:
                continue  # Not yet effective
            if p.valid_until and p.valid_until < eff_date:
                continue  # Expired

            # Verification check
            if not allow_unverified and p.verification_status in (
                PriceVerificationStatus.UNVERIFIED.value,
                PriceVerificationStatus.EXPIRED.value,
            ):
                continue

            try:
                source_enum = PriceSourceType(p.source_type)
            except Exception:
                source_enum = PriceSourceType.REFERENCE

            priority_rank = SOURCE_PRIORITY_WEIGHTS.get(source_enum, 1)

            # Location match score: 2 for exact location match, 1 for null/generic location, 0 for mismatch
            loc_score = 1
            if location and location.strip():
                if p.location and p.location.lower() == location.strip().lower():
                    loc_score = 2
                elif p.location and p.location.lower() != location.strip().lower():
                    loc_score = 0  # Location mismatch

            if loc_score == 0:
                continue

            reason = (
                f"Resolved using {source_enum.value} pricing record (ID {p.id}) "
                f"from vendor '{p.vendor or 'Standard Catalog'}'"
            )
            if p.location:
                reason += f" for location '{p.location}'"
            if p.verification_status == PriceVerificationStatus.PROVISIONAL.value:
                reason += " (Provisional reference estimate requiring organizer confirmation)"
            elif p.verification_status == PriceVerificationStatus.UNVERIFIED.value:
                reason += " (Unverified preliminary rate)"

            # Sort tuple: (priority_rank, loc_score)
            scored_candidates.append((priority_rank, loc_score, p, reason))

        if not scored_candidates:
            return ResolvedPrice(
                item_name=clean_name,
                category=norm_cat,
                is_resolved=False,
                explanation=(
                    f"No valid pricing records for '{clean_name}' matched validity window as of {eff_date.isoformat()} "
                    f"or location '{location or 'Any'}'. (Expired/unverified records rejected)."
                ),
            )

        # Sort descending by priority_rank, then loc_score, then ID
        scored_candidates.sort(key=lambda x: (x[0], x[1], x[2].id), reverse=True)
        best_priority, best_loc_score, best_price, explanation = scored_candidates[0]

        return ResolvedPrice(
            item_name=best_price.name,
            category=best_price.category,
            unit_price=best_price.unit_price,
            currency=best_price.currency,
            pricing_unit=best_price.pricing_unit,
            source_type=PriceSourceType(best_price.source_type),
            verification_status=PriceVerificationStatus(best_price.verification_status),
            vendor=best_price.vendor,
            location=best_price.location,
            is_resolved=True,
            explanation=explanation,
            matched_record_id=best_price.id,
        )

    @classmethod
    def seed_baseline_prices_if_empty(cls, db: Session) -> int:
        """
        Seeds standard reference pricing catalog across all 13 categories if empty or missing.
        Idempotent: prevents duplicate records if called repeatedly.
        Ensures immediate zero-configuration operational capability for event planning.
        """
        existing_keys = {
            (p.name.strip().lower(), p.category.strip().upper())
            for p in db.query(ReferencePrice.name, ReferencePrice.category).all()
        }

        baseline_records = [
            # 1. Venue & Auditorium
            ReferencePriceCreate(
                name="Main University Auditorium",
                category="VENUE_AUDITORIUM",
                unit_price=Decimal("15000.00"),
                currency="INR",
                pricing_unit="PER_DAY",
                location="Main Campus",
                vendor="Campus Estate Department",
                source_type=PriceSourceType.REFERENCE,
                verification_status=PriceVerificationStatus.PROVISIONAL,
                notes="Standard campus auditorium day rate including AC and basic lighting (Illustrative benchmark rate requiring organizer confirmation).",
            ),
            ReferencePriceCreate(
                name="Seminar Hall / Multipurpose Room",
                category="VENUE_AUDITORIUM",
                unit_price=Decimal("5000.00"),
                currency="INR",
                pricing_unit="PER_DAY",
                location="Academic Block",
                vendor="Campus Estate Department",
                source_type=PriceSourceType.REFERENCE,
                verification_status=PriceVerificationStatus.PROVISIONAL,
                notes="Capacity: 150 attendees. Fixed institutional rate (Illustrative benchmark rate requiring organizer confirmation).",
            ),
            # 2. Food & Catering (Provisional initial planning defaults; organizer confirmation required)
            ReferencePriceCreate(
                name="Main Lunch (Provisional Planning Default)",
                category="FOOD_CATERING",
                unit_price=Decimal("150.00"),
                currency="INR",
                pricing_unit="PER_ATTENDEE",
                vendor="Organizer Confirmation Required",
                source_type=PriceSourceType.REFERENCE,
                verification_status=PriceVerificationStatus.PROVISIONAL,
                notes="Proposed initial planning default for Main Lunch (₹150/person) requiring organizer confirmation; not a verified catering quotation.",
            ),
            ReferencePriceCreate(
                name="Dinner (Provisional Planning Default)",
                category="FOOD_CATERING",
                unit_price=Decimal("150.00"),
                currency="INR",
                pricing_unit="PER_ATTENDEE",
                vendor="Organizer Confirmation Required",
                source_type=PriceSourceType.REFERENCE,
                verification_status=PriceVerificationStatus.PROVISIONAL,
                notes="Proposed initial planning default for Dinner (₹150/person) requiring organizer confirmation; not a verified catering quotation.",
            ),
            ReferencePriceCreate(
                name="Snacks — Budget Tier (Provisional Planning Default)",
                category="FOOD_CATERING",
                unit_price=Decimal("50.00"),
                currency="INR",
                pricing_unit="PER_ATTENDEE",
                vendor="Organizer Confirmation Required",
                source_type=PriceSourceType.REFERENCE,
                verification_status=PriceVerificationStatus.PROVISIONAL,
                notes="Proposed Budget snack level (₹50/person) requiring organizer confirmation; not a verified catering quotation.",
            ),
            ReferencePriceCreate(
                name="Snacks — Standard Tier (Provisional Planning Default)",
                category="FOOD_CATERING",
                unit_price=Decimal("80.00"),
                currency="INR",
                pricing_unit="PER_ATTENDEE",
                vendor="Organizer Confirmation Required",
                source_type=PriceSourceType.REFERENCE,
                verification_status=PriceVerificationStatus.PROVISIONAL,
                notes="Proposed Standard snack level (₹80/person, default) requiring organizer confirmation; not a verified catering quotation.",
            ),
            ReferencePriceCreate(
                name="Snacks — Premium Tier (Provisional Planning Default)",
                category="FOOD_CATERING",
                unit_price=Decimal("100.00"),
                currency="INR",
                pricing_unit="PER_ATTENDEE",
                vendor="Organizer Confirmation Required",
                source_type=PriceSourceType.REFERENCE,
                verification_status=PriceVerificationStatus.PROVISIONAL,
                notes="Proposed Premium snack level (₹100/person) requiring organizer confirmation; not a verified catering quotation.",
            ),
            ReferencePriceCreate(
                name="Refreshments (Provisional Planning Default)",
                category="FOOD_CATERING",
                unit_price=Decimal("40.00"),
                currency="INR",
                pricing_unit="PER_ATTENDEE",
                vendor="Organizer Confirmation Required",
                source_type=PriceSourceType.REFERENCE,
                verification_status=PriceVerificationStatus.PROVISIONAL,
                notes="Proposed initial planning default for Refreshments (₹40/person, editable assumption) requiring organizer confirmation; not a verified catering quotation.",
            ),
            ReferencePriceCreate(
                name="Standard Buffet Catering",
                category="FOOD_CATERING",
                unit_price=Decimal("150.00"),
                currency="INR",
                pricing_unit="PER_SERVING",
                vendor="Campus Dining Services",
                source_type=PriceSourceType.REFERENCE,
                verification_status=PriceVerificationStatus.PROVISIONAL,
                notes="Provisional institutional catering reference rate requiring organizer confirmation (not a verified vendor quote).",
            ),
            ReferencePriceCreate(
                name="Premium Sustainable Organic Lunch",
                category="FOOD_CATERING",
                unit_price=Decimal("250.00"),
                currency="INR",
                pricing_unit="PER_SERVING",
                vendor="GreenHarvest Catering",
                source_type=PriceSourceType.REFERENCE,
                verification_status=PriceVerificationStatus.PROVISIONAL,
                notes="Provisional sustainable catering benchmark rate requiring organizer confirmation (not a verified vendor quote).",
            ),
            # 3. Packaging & Hydration
            ReferencePriceCreate(
                name="Disposable Meal Box & Cutlery Set",
                category="PACKAGING_HYDRATION",
                unit_price=Decimal("6.00"),
                currency="INR",
                pricing_unit="PER_ITEM",
                vendor="EcoPackaging Supplies",
                source_type=PriceSourceType.REFERENCE,
                verification_status=PriceVerificationStatus.PROVISIONAL,
                notes="Biodegradable bagasse plate, paper cup, and wooden fork (Illustrative benchmark rate requiring organizer confirmation).",
            ),
            ReferencePriceCreate(
                name="Reusable Tableware Rental & Washing",
                category="PACKAGING_HYDRATION",
                unit_price=Decimal("8.00"),
                currency="INR",
                pricing_unit="PER_ITEM",
                vendor="Campus Washware Facility",
                source_type=PriceSourceType.REFERENCE,
                verification_status=PriceVerificationStatus.PROVISIONAL,
                notes="Stainless steel plate, glass cup, and sanitization service (Illustrative benchmark rate requiring organizer confirmation).",
            ),
            ReferencePriceCreate(
                name="Bulk Water Dispenser Station",
                category="PACKAGING_HYDRATION",
                unit_price=Decimal("500.00"),
                currency="INR",
                pricing_unit="PER_DAY",
                vendor="AquaPure Refill",
                source_type=PriceSourceType.REFERENCE,
                verification_status=PriceVerificationStatus.PROVISIONAL,
                notes="20L bubble top dispenser stand + 3 refilled jars (Illustrative benchmark rate requiring organizer confirmation).",
            ),
            # 4. Equipment & AV
            ReferencePriceCreate(
                name="Standard PA System with Cordless Microphones",
                category="EQUIPMENT_AV",
                unit_price=Decimal("4000.00"),
                currency="INR",
                pricing_unit="PER_DAY",
                vendor="SoundWave AV Rentals",
                source_type=PriceSourceType.REFERENCE,
                verification_status=PriceVerificationStatus.PROVISIONAL,
                notes="2 column speakers, 2 UHF wireless mics, 1 audio mixer (Illustrative benchmark rate requiring organizer confirmation).",
            ),
            ReferencePriceCreate(
                name="High-Lumen Presentation Projector & Screen",
                category="EQUIPMENT_AV",
                unit_price=Decimal("3000.00"),
                currency="INR",
                pricing_unit="PER_DAY",
                vendor="SoundWave AV Rentals",
                source_type=PriceSourceType.REFERENCE,
                verification_status=PriceVerificationStatus.PROVISIONAL,
                notes="5000 ANSI lumen laser projector with 10ft tripod screen (Illustrative benchmark rate requiring organizer confirmation).",
            ),
            # 5. Decorations & Stage Setup
            ReferencePriceCreate(
                name="Stage Backdrop & Podium Branding",
                category="DECORATIONS_STAGE",
                unit_price=Decimal("8000.00"),
                currency="INR",
                pricing_unit="PER_EVENT",
                vendor="Creative Stagecraft",
                source_type=PriceSourceType.REFERENCE,
                verification_status=PriceVerificationStatus.PROVISIONAL,
                notes="Recyclable fabric backdrop and wooden podium wrap (Illustrative benchmark rate requiring organizer confirmation).",
            ),
            # 6. Furniture & Seating
            ReferencePriceCreate(
                name="Cushioned Banquet Chair",
                category="FURNITURE",
                unit_price=Decimal("25.00"),
                currency="INR",
                pricing_unit="PER_ITEM",
                vendor="City Event Rentals",
                source_type=PriceSourceType.REFERENCE,
                verification_status=PriceVerificationStatus.PROVISIONAL,
                notes="Per chair per event duration (Illustrative benchmark rate requiring organizer confirmation).",
            ),
            # 7. Printing & Stationery
            ReferencePriceCreate(
                name="Attendee Badge & Recycled Lanyard",
                category="PRINTING_STATIONERY",
                unit_price=Decimal("15.00"),
                currency="INR",
                pricing_unit="PER_ATTENDEE",
                vendor="Campus Print Shop",
                source_type=PriceSourceType.REFERENCE,
                verification_status=PriceVerificationStatus.PROVISIONAL,
                notes="Seed paper badge with cotton ribbon lanyard (Illustrative benchmark rate requiring organizer confirmation).",
            ),
            # 8. Certificates & Gifts
            ReferencePriceCreate(
                name="Printed Certificate & Bamboo Pen Souvenir",
                category="CERTIFICATES_GIFTS",
                unit_price=Decimal("40.00"),
                currency="INR",
                pricing_unit="PER_ATTENDEE",
                vendor="Campus Stationery Depot",
                source_type=PriceSourceType.REFERENCE,
                verification_status=PriceVerificationStatus.PROVISIONAL,
                notes="Recycled parchment certificate and engraved bamboo pen (Illustrative benchmark rate requiring organizer confirmation).",
            ),
            # 9. Transportation & Logistics
            ReferencePriceCreate(
                name="Campus Electric Shuttle Bus Service",
                category="TRANSPORTATION_LOGISTICS",
                unit_price=Decimal("3500.00"),
                currency="INR",
                pricing_unit="PER_DAY",
                vendor="GreenFleet Transit",
                source_type=PriceSourceType.REFERENCE,
                verification_status=PriceVerificationStatus.PROVISIONAL,
                notes="Full-day shuttle loop between campus hostel and main hall (Illustrative benchmark rate requiring organizer confirmation).",
            ),
            # 10. Electricity & Generator
            ReferencePriceCreate(
                name="Silent Diesel Backup Generator (25 kVA)",
                category="ELECTRICITY_GENERATOR",
                unit_price=Decimal("4500.00"),
                currency="INR",
                pricing_unit="PER_DAY",
                vendor="PowerSource Generators",
                source_type=PriceSourceType.REFERENCE,
                verification_status=PriceVerificationStatus.PROVISIONAL,
                notes="Includes 4 hours runtime fuel backup (Illustrative benchmark rate requiring organizer confirmation).",
            ),
            # 11. Cleaning & Housekeeping
            ReferencePriceCreate(
                name="Event Waste Segregation & Cleaning Crew",
                category="CLEANING_HOUSEKEEPING",
                unit_price=Decimal("2500.00"),
                currency="INR",
                pricing_unit="PER_DAY",
                vendor="CleanCampus Facilities",
                source_type=PriceSourceType.REFERENCE,
                verification_status=PriceVerificationStatus.PROVISIONAL,
                notes="2 dedicated housekeeping personnel for litter patrol and bin management (Illustrative benchmark rate requiring organizer confirmation).",
            ),
            # 12. Security & Medical Support
            ReferencePriceCreate(
                name="Certified Event Security Guard",
                category="SECURITY_MEDICAL",
                unit_price=Decimal("1200.00"),
                currency="INR",
                pricing_unit="PER_DAY",
                vendor="Campus Security Unit",
                source_type=PriceSourceType.REFERENCE,
                verification_status=PriceVerificationStatus.PROVISIONAL,
                notes="Standard 8-hour shift security personnel (Illustrative benchmark rate requiring organizer confirmation).",
            ),
            # 13. Staff & Volunteer Expenses
            ReferencePriceCreate(
                name="Student Volunteer T-Shirt & Meal Stipend",
                category="STAFF_VOLUNTEERS",
                unit_price=Decimal("350.00"),
                currency="INR",
                pricing_unit="PER_ATTENDEE",
                vendor="Student Affairs Board",
                source_type=PriceSourceType.REFERENCE,
                verification_status=PriceVerificationStatus.PROVISIONAL,
                notes="Branded organic cotton tee plus lunch coupon (Illustrative benchmark rate requiring organizer confirmation).",
            ),
        ]

        added_count = 0
        for rec in baseline_records:
            key = (rec.name.strip().lower(), rec.category.strip().upper())
            if key not in existing_keys:
                cls.create_price(db, rec)
                existing_keys.add(key)
                added_count += 1

        total_baseline_present = sum(
            1
            for rec in baseline_records
            if (rec.name.strip().lower(), rec.category.strip().upper()) in existing_keys
        )
        return total_baseline_present


pricing_service = PricingService()


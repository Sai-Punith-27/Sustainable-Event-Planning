"""
Application service coordinating CostItem persistence, queries, and calculation.
Encapsulates database operations and interfaces directly with the pure CostCalculator.
"""

from decimal import Decimal
from typing import List, Optional
from sqlalchemy.orm import Session

from backend.app.models.cost import CostItem
from backend.app.models.event import Event
from backend.app.planning.cost_engine.calculator import cost_calculator
from backend.app.planning.cost_engine.schemas import (
    ContingencyConfig,
    CostCategory,
    CostSummaryResult,
    EventCostItem,
    PriceSource,
    PricingUnit,
    TaxConfig,
)
from backend.app.schemas.cost import CostItemCreate, CostItemUpdate


class CostService:
    """
    Coordinates event cost items with database persistence and financial calculations.
    """

    @classmethod
    def convert_db_to_domain(
        cls,
        db_item: CostItem,
        expected_attendees: int = 100,
        duration_days: int = 1,
    ) -> EventCostItem:
        """
        Converts a SQLAlchemy CostItem into an immutable domain EventCostItem
        with standardized units, formula calculation, and provenance tracking.
        """
        raw_unit_price = db_item.unit_price if db_item.unit_price is not None else db_item.amount
        qty = db_item.quantity if db_item.quantity is not None else Decimal("1.00")

        domain_item = cost_calculator.calculate_item_cost(
            item_name=db_item.name,
            category=db_item.category,
            unit_price=raw_unit_price,
            quantity=qty,
            unit=db_item.pricing_unit,
            expected_attendees=expected_attendees,
            duration_days=duration_days,
            price_source=db_item.source_type or PriceSource.USER_PROVIDED.value,
            is_fixed=db_item.is_fixed,
            is_mandatory=db_item.is_mandatory,
            is_taxable=getattr(db_item, "is_taxable", True),
            tax_rate_percent=getattr(db_item, "tax_rate_percent", None),
            currency=db_item.currency or "INR",
            item_id=f"DB_COST_{db_item.id}",
        )
        return domain_item

    @classmethod
    def get_event_cost_items(
        cls,
        db: Session,
        event_id: int,
    ) -> List[CostItem]:
        """Retrieves all stored cost items for an event."""
        return db.query(CostItem).filter(CostItem.event_id == event_id).all()

    @classmethod
    def create_cost_item(
        cls,
        db: Session,
        event_id: int,
        item_in: CostItemCreate,
    ) -> CostItem:
        """
        Validates, calculates, and persists a new CostItem.
        """
        event = db.query(Event).filter(Event.id == event_id).first()
        if not event:
            raise ValueError(f"Event with id {event_id} does not exist.")

        calc = cost_calculator.calculate_item_cost(
            item_name=item_in.name,
            category=item_in.category,
            unit_price=item_in.unit_price if item_in.unit_price is not None else item_in.amount,
            quantity=item_in.quantity,
            unit=item_in.pricing_unit.value,
            expected_attendees=event.expected_attendees,
            duration_days=event.duration_days,
            price_source=item_in.source_type.value,
            is_fixed=item_in.is_fixed,
            is_mandatory=item_in.is_mandatory,
            is_taxable=item_in.is_taxable,
            tax_rate_percent=item_in.tax_rate_percent,
            currency=item_in.currency,
        )

        db_item = CostItem(
            event_id=event_id,
            category=calc.category,
            name=calc.item_name,
            description=item_in.description or calc.calculation_explanation,
            amount=calc.total_cost,
            pricing_unit=calc.unit,
            quantity=calc.quantity,
            unit_price=calc.unit_price,
            total_cost=calc.total_cost,
            source_type=calc.price_source,
            source_reference=item_in.source_reference,
            is_fixed=calc.is_fixed,
            is_mandatory=calc.is_mandatory,
            is_taxable=calc.is_taxable,
            tax_rate_percent=calc.tax_rate_percent,
            currency=calc.currency,
            calculation_explanation=calc.calculation_explanation,
        )

        db.add(db_item)
        db.commit()
        db.refresh(db_item)
        return db_item

    @classmethod
    def update_cost_item(
        cls,
        db: Session,
        cost_item_id: int,
        item_in: CostItemUpdate,
    ) -> Optional[CostItem]:
        """Updates an existing cost item."""
        db_item = db.query(CostItem).filter(CostItem.id == cost_item_id).first()
        if not db_item:
            return None

        event = db.query(Event).filter(Event.id == db_item.event_id).first()
        attendees = event.expected_attendees if event else 100
        days = event.duration_days if event else 1

        update_data = item_in.model_dump(exclude_unset=True)

        new_name = update_data.get("name", db_item.name)
        new_cat = update_data.get("category", db_item.category)
        new_price = update_data.get("unit_price", db_item.unit_price or db_item.amount)
        new_qty = update_data.get("quantity", db_item.quantity)
        new_unit = update_data.get("pricing_unit", db_item.pricing_unit)
        if hasattr(new_unit, "value"):
            new_unit = new_unit.value
        new_fixed = update_data.get("is_fixed", db_item.is_fixed)
        new_taxable = update_data.get("is_taxable", getattr(db_item, "is_taxable", True))
        new_tax_rate = update_data.get("tax_rate_percent", getattr(db_item, "tax_rate_percent", None))

        calc = cost_calculator.calculate_item_cost(
            item_name=new_name,
            category=new_cat,
            unit_price=new_price,
            quantity=new_qty,
            unit=new_unit,
            expected_attendees=attendees,
            duration_days=days,
            is_fixed=new_fixed,
            is_taxable=new_taxable,
            tax_rate_percent=new_tax_rate,
        )

        for key, val in update_data.items():
            if hasattr(val, "value"):
                setattr(db_item, key, val.value)
            else:
                setattr(db_item, key, val)

        db_item.total_cost = calc.total_cost
        db_item.amount = calc.total_cost
        db_item.is_fixed = calc.is_fixed
        db_item.is_taxable = calc.is_taxable
        db_item.tax_rate_percent = calc.tax_rate_percent
        db_item.calculation_explanation = calc.calculation_explanation

        db.commit()
        db.refresh(db_item)
        return db_item

    @classmethod
    def delete_cost_item(
        cls,
        db: Session,
        cost_item_id: int,
    ) -> bool:
        """Deletes a cost item."""
        db_item = db.query(CostItem).filter(CostItem.id == cost_item_id).first()
        if not db_item:
            return False
        db.delete(db_item)
        db.commit()
        return True

    @classmethod
    def calculate_event_summary(
        cls,
        db: Session,
        event_id: int,
        tax_config: Optional[TaxConfig] = None,
        contingency_config: Optional[ContingencyConfig] = None,
        flat_fees: Optional[Decimal] = None,
    ) -> CostSummaryResult:
        """
        Consolidates all stored cost items for an event into a complete financial summary.
        """
        event = db.query(Event).filter(Event.id == event_id).first()
        if not event:
            raise ValueError(f"Event with id {event_id} does not exist.")

        db_items = cls.get_event_cost_items(db, event_id)
        domain_items = [
            cls.convert_db_to_domain(
                it,
                expected_attendees=event.expected_attendees,
                duration_days=event.duration_days,
            )
            for it in db_items
        ]

        budget_amount = event.budget.total_budget if event.budget else None
        currency = event.budget.currency if (event.budget and event.budget.currency) else "INR"

        return cost_calculator.calculate_event_costs(
            items=domain_items,
            budget=budget_amount,
            tax_config=tax_config,
            contingency_config=contingency_config,
            flat_fees=flat_fees,
            currency=currency,
        )


cost_service = CostService()

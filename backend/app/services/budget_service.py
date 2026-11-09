"""
Application service coordinating Budget tracking, validation, and feasibility evaluation.
"""

from decimal import Decimal
from typing import Optional, Tuple
from sqlalchemy.orm import Session

from backend.app.models.budget import Budget
from backend.app.models.event import Event


class BudgetService:
    """
    Service coordinating Budget tracking and expense summaries.
    Preserves existing budget constraint capabilities.
    """

    @classmethod
    def get_event_budget(
        cls,
        db: Session,
        event_id: int,
    ) -> Optional[Budget]:
        """Retrieves the budget entity for an event."""
        return db.query(Budget).filter(Budget.event_id == event_id).first()

    @classmethod
    def set_event_budget(
        cls,
        db: Session,
        event_id: int,
        total_budget: Decimal,
        currency: str = "INR",
        status: Optional[str] = "CONFIRMED",
    ) -> Budget:
        """Creates or updates the budget ceiling for an event."""
        event = db.query(Event).filter(Event.id == event_id).first()
        if not event:
            raise ValueError(f"Event with id {event_id} does not exist.")

        budget = cls.get_event_budget(db, event_id)
        if not budget:
            budget = Budget(
                event_id=event_id,
                total_budget=total_budget,
                currency=currency,
                status=status,
            )
            db.add(budget)
        else:
            budget.total_budget = total_budget
            budget.currency = currency
            budget.status = status

        db.commit()
        db.refresh(budget)
        return budget

    @classmethod
    def evaluate_budget_feasibility(
        cls,
        total_cost: Decimal,
        budget: Optional[Decimal],
    ) -> Tuple[bool, Optional[Decimal], Optional[Decimal]]:
        """
        Evaluates whether a computed cost fits within the budget ceiling.
        Returns: (is_feasible, variance, deficit)
        - variance: budget - total_cost (positive = surplus, negative = shortfall)
        - deficit: total_cost - budget (only populated when is_feasible is False)
        """
        if budget is None:
            return True, None, None

        variance = budget - total_cost
        if total_cost <= budget:
            return True, variance, None
        else:
            return False, variance, (total_cost - budget)


budget_service = BudgetService()

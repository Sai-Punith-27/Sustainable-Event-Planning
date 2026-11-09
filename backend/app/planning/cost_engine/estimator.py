"""
Estimator utilities for resolving standard category cost parameters
from domain assumptions and baseline reference benchmarks without fabricating prices.
"""

from decimal import Decimal
from typing import Any, Dict, Optional, Tuple
from sqlalchemy.orm import Session

from backend.app.planning.cost_engine.schemas import CostCategory, PriceSource
from backend.app.schemas.assumption import ResolvedAssumption


class CostEstimator:
    """
    Assists in resolving documented reference unit prices from the Centralized Pricing Service
    and Assumption Engine. Guarantees no prices are fabricated or arbitrarily invented.
    """

    @classmethod
    def resolve_category_unit_price(
        cls,
        category: str,
        item_key: str,
        resolved_assumptions: Optional[Dict[str, ResolvedAssumption]] = None,
        db: Optional[Session] = None,
        location: Optional[str] = None,
    ) -> Tuple[Optional[Decimal], str, Optional[Any]]:
        """
        Attempts to resolve an authoritative unit price for a specific item:
        1. Queries the centralized ReferencePrice repository via pricing_service if DB is present.
        2. Falls back to domain assumption benchmarks if configured.
        3. Returns (None, UNAVAILABLE, None) if missing.
        """
        norm_cat = CostCategory.normalize(category)

        # 1. Check Centralized Pricing Service (PostgreSQL reference_prices)
        if db is not None:
            try:
                from backend.app.services.pricing_service import pricing_service
                res_price = pricing_service.resolve_price(
                    db=db,
                    item_name=item_key,
                    category=norm_cat,
                    location=location,
                )
                if res_price.is_resolved and res_price.unit_price is not None:
                    return res_price.unit_price, res_price.source_type.value, res_price
            except Exception:
                pass

        # 2. Check Assumption Engine
        if resolved_assumptions:
            param_candidates = [
                f"{item_key}_cost",
                f"{item_key}_unit_cost",
                f"{norm_cat.lower()}_{item_key}_cost",
                f"{norm_cat.lower()}_unit_cost_default",
            ]

            for param in param_candidates:
                assump = resolved_assumptions.get(param)
                if assump and assump.is_resolved and assump.value:
                    try:
                        price = Decimal(str(assump.value))
                        source = (
                            PriceSource.REFERENCE.value
                            if assump.source_type.value == "REFERENCE"
                            else PriceSource.ESTIMATED.value
                        )
                        return price, source, assump
                    except Exception:
                        continue

        return None, "UNAVAILABLE", None


cost_estimator = CostEstimator()

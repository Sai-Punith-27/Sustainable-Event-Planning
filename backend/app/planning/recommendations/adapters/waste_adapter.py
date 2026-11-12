"""
Waste Recommendation Adapter for Milestone 3.1.
Evaluates in-memory WastePlanRequest snapshots against domain assumptions,
packaging baselines, and pricing evidence to produce typed, validated recommendations.
"""

from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Optional, Tuple

from backend.app.planning.assumption_engine.defaults import DEFAULT_REFERENCE_ASSUMPTIONS
from backend.app.planning.modules.waste.schemas import (
    CalculationBasis,
    PackagingItemInput,
    PackagingItemType,
    WastePlanRequest,
)
from backend.app.planning.recommendations.schemas import (
    BasicSuggestion,
    CalculationMethod,
    DetailedRecommendation,
    EvidenceQuality,
    ImpactAssessment,
    ImpactBadge,
    RecommendationCategory,
    RecommendationPriority,
    TogglePackagingReusableAction,
)
from backend.app.schemas.assumption import ResolvedAssumption
from backend.app.schemas.constraint import ConstraintBase


# Reference item weights in kg for packaging components
PACKAGING_WEIGHT_KG: Dict[PackagingItemType, Decimal] = {
    PackagingItemType.PLATE: Decimal("0.025"),  # 25g
    PackagingItemType.CUP: Decimal("0.012"),    # 12g
    PackagingItemType.SPOON: Decimal("0.005"),  # 5g
    PackagingItemType.FORK: Decimal("0.005"),   # 5g
    PackagingItemType.GLASS: Decimal("0.020"),  # 20g
    PackagingItemType.OTHER: Decimal("0.010"),  # 10g
}

# Provisional unit pricing benchmarks (INR)
DISPOSABLE_UNIT_COST: Dict[PackagingItemType, Decimal] = {
    PackagingItemType.PLATE: Decimal("6.00"),
    PackagingItemType.CUP: Decimal("3.00"),
    PackagingItemType.SPOON: Decimal("1.50"),
    PackagingItemType.FORK: Decimal("1.50"),
    PackagingItemType.GLASS: Decimal("4.00"),
    PackagingItemType.OTHER: Decimal("2.00"),
}

REUSABLE_RENTAL_UNIT_COST: Dict[PackagingItemType, Decimal] = {
    PackagingItemType.PLATE: Decimal("8.00"),
    PackagingItemType.CUP: Decimal("4.00"),
    PackagingItemType.SPOON: Decimal("2.00"),
    PackagingItemType.FORK: Decimal("2.00"),
    PackagingItemType.GLASS: Decimal("5.00"),
    PackagingItemType.OTHER: Decimal("3.00"),
}


class WasteRecommendationAdapter:
    """
    Evaluates waste-specific planning parameters.
    Focuses on single-use packaging reduction and reusable tableware adoption.
    """

    @classmethod
    def evaluate(
        cls,
        waste_request: WastePlanRequest,
        expected_attendees: int,
        assumptions: Optional[Dict[str, ResolvedAssumption]] = None,
        constraints: Optional[List[ConstraintBase]] = None,
        event_total_budget: Optional[Decimal] = None,
    ) -> Tuple[List[DetailedRecommendation], List[BasicSuggestion]]:
        """
        Generates detailed recommendations and lightweight basic suggestions for Waste Planning.
        """
        detailed: List[DetailedRecommendation] = []
        basic: List[BasicSuggestion] = []

        active_assumptions = assumptions or DEFAULT_REFERENCE_ASSUMPTIONS
        attendees = waste_request.attendee_count or expected_attendees or 100

        # ---------------------------------------------------------------------
        # Rule 1: Reusable Tableware Conversion (REC_WASTE_REUSABLE_CONVERSION)
        # ---------------------------------------------------------------------
        for idx, item in enumerate(waste_request.packaging_items):
            item_type = item.item_type
            item_label = item.custom_name or item_type.value.capitalize()

            # Determine total items
            if item.user_total_quantity is not None and item.user_total_quantity > Decimal("0"):
                total_qty = item.user_total_quantity
            else:
                multiplier = item.units_per_basis or Decimal("1.0")
                if item.calculation_basis == CalculationBasis.PER_MEAL:
                    meals = Decimal(item.meals_count or 1)
                    total_qty = Decimal(attendees) * multiplier * meals
                elif item.calculation_basis == CalculationBasis.PER_EVENT:
                    total_qty = multiplier
                else:  # PER_PERSON or default
                    total_qty = Decimal(attendees) * multiplier

            current_reusable = item.user_reusable_quantity or Decimal("0")
            current_single_use = item.user_single_use_quantity

            # If user single use is not specified, derive from default assumption (e.g. 60% disposable)
            if current_single_use is None:
                default_single_use_ratio = Decimal("0.60")
                current_single_use = (total_qty * default_single_use_ratio).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
                current_reusable = total_qty - current_single_use

            # Trigger recommendation if there are single-use items in use
            if current_single_use > Decimal("0"):
                proposed_reusable = total_qty
                proposed_single_use = Decimal("0")
                single_use_saved = current_single_use

                # Weight saved
                unit_weight = PACKAGING_WEIGHT_KG.get(item_type, Decimal("0.010"))
                waste_kg_saved = (single_use_saved * unit_weight).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

                # Cost delta: (reusable rental cost) - (disposable purchase cost)
                disp_cost_per_item = DISPOSABLE_UNIT_COST.get(item_type, Decimal("3.00"))
                reus_cost_per_item = REUSABLE_RENTAL_UNIT_COST.get(item_type, Decimal("4.00"))

                cost_current = (current_single_use * disp_cost_per_item) + (current_reusable * reus_cost_per_item)
                cost_proposed = proposed_reusable * reus_cost_per_item
                cost_delta = (cost_proposed - cost_current).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

                action = TogglePackagingReusableAction(
                    item_index=idx,
                    item_name=item_label,
                    current_reusable_quantity=current_reusable,
                    proposed_reusable_quantity=proposed_reusable,
                    proposed_single_use_quantity=proposed_single_use,
                )

                rec_id = f"rec_waste_reusable_{idx}"
                cost_note = f"+₹{cost_delta:,.2f}" if cost_delta > 0 else f"-₹{abs(cost_delta):,.2f}"

                detailed.append(
                    DetailedRecommendation(
                        id=rec_id,
                        code="REC_WASTE_REUSABLE_CONVERSION",
                        title=f"Transition {item_label} to 100% Reusable",
                        category=RecommendationCategory.WASTE,
                        priority=RecommendationPriority.HIGH,
                        step="WASTE",
                        problem_statement=(
                            f"Currently using {int(current_single_use):,} single-use {item_label.lower()} out of {int(total_qty):,} total items, "
                            f"generating an estimated {waste_kg_saved} kg of solid packaging waste."
                        ),
                        proposed_solution=(
                            f"Replace all single-use {item_label.lower()} with reusable alternatives ({int(total_qty):,} reusable units)."
                        ),
                        evidence_narrative=(
                            f"Eliminating {int(single_use_saved):,} disposable items prevents {waste_kg_saved} kg of landfill waste. "
                            f"Net cost adjustment is {cost_note} based on campus rental rates."
                        ),
                        trade_offs=[
                            "Reusable tableware requires dedicated dishwashing infrastructure, staffing, and return collection stations.",
                            "Rental vendors may require an upfront security deposit.",
                        ],
                        impact=ImpactAssessment(
                            cost_delta=cost_delta,
                            single_use_count_delta=-single_use_saved,
                            waste_kg_delta=-waste_kg_saved,
                            calculation_method=CalculationMethod.DETERMINISTIC_FORMULA,
                            evidence_quality=EvidenceQuality.PROVISIONAL_REFERENCE,
                            impact_badge=ImpactBadge.PROVISIONAL_ESTIMATE,
                            basis_explanation=(
                                f"Calculated using provisional campus catalog rates: disposable ₹{disp_cost_per_item:,.2f}/unit, "
                                f"reusable rental ₹{reus_cost_per_item:,.2f}/unit."
                            ),
                        ),
                        action=action,
                    )
                )

                basic.append(
                    BasicSuggestion(
                        id=rec_id,
                        code="REC_WASTE_REUSABLE_CONVERSION",
                        title=f"Switch to Reusable {item_label}",
                        summary=f"Eliminate {int(single_use_saved):,} single-use items and prevent {waste_kg_saved} kg of waste.",
                        category=RecommendationCategory.WASTE,
                        priority=RecommendationPriority.HIGH,
                        step="WASTE",
                        action=action,
                    )
                )

        return detailed, basic


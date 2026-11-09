"""
Deterministic candidate configuration generator for the Planning Engine.
Generates meaningful, configuration-driven planning alternatives based strictly on
legitimate domain variables (packaging reusability, plastic minimization, menu options).
Guarantees:
- Fixed attendees, event duration, event type, and location.
- No arbitrary food quantity cuts (servings per person are fixed).
- Every variation has an explicit, traceable basis.
- Duplicate candidates are automatically removed.
"""

from copy import deepcopy
from decimal import Decimal
from typing import List, Optional

from backend.app.planning.modules.food.schemas import DietaryPreference, FoodPlanRequest
from backend.app.planning.modules.waste.schemas import (
    CalculationBasis,
    PackagingItemInput,
    PlasticItemInput,
    WastePlanRequest,
)
from backend.app.planning.orchestrator.schemas import (
    CandidateConfiguration,
    PlanningRequest,
)
from backend.app.schemas.constraint import ConstraintBase, ConstraintType


class CandidateGenerator:
    """
    Generates deterministic candidate configurations for an event planning request.
    """

    @classmethod
    def generate_candidates(
        cls,
        request: PlanningRequest,
        expected_attendees: int,
        constraints: Optional[List[ConstraintBase]] = None,
    ) -> List[CandidateConfiguration]:
        """
        Generates distinct, valid candidate configurations.
        Attendees and event parameters remain strictly fixed across all candidates.
        """
        candidates: List[CandidateConfiguration] = []
        raw_constraints = constraints or request.constraints

        food_req = request.module_context.food if request.module_context else None
        waste_req = request.module_context.waste if request.module_context else None

        # Detect hard constraints to ensure generated alternatives do not needlessly violate them
        requires_veg = any(
            (c.constraint_type == ConstraintType.REQUIRED and ("VEGETARIAN" in (c.value or "").upper() or "VEG" in (c.description or "").upper()))
            or (c.constraint_type == ConstraintType.NOT_ALLOWED and ("NON_VEG" in (c.value or "").upper() or "MEAT" in (c.description or "").upper()))
            for c in (raw_constraints or [])
        )
        prohibits_plastic = any(
            c.constraint_type == ConstraintType.NOT_ALLOWED and ("PLASTIC" in (c.value or "").upper() or "PLASTIC" in (c.description or "").upper())
            for c in (raw_constraints or [])
        )

        # Detect hard constraints to ensure generated alternatives do not needlessly violate them
        requires_veg = any(
            (c.constraint_type == ConstraintType.REQUIRED and ("VEGETARIAN" in (c.value or "").upper() or "VEG" in (c.description or "").upper()))
            or (c.constraint_type == ConstraintType.NOT_ALLOWED and ("NON_VEG" in (c.value or "").upper() or "MEAT" in (c.description or "").upper()))
            for c in (raw_constraints or [])
        )
        prohibits_veg = any(
            c.constraint_type == ConstraintType.NOT_ALLOWED and "VEG" in (c.value or "").upper()
            for c in (raw_constraints or [])
        )
        prohibits_plastic = any(
            c.constraint_type == ConstraintType.NOT_ALLOWED and ("PLASTIC" in (c.value or "").upper() or "PLASTIC" in (c.description or "").upper())
            for c in (raw_constraints or [])
        )
        requires_reusable = any(
            (c.constraint_type == ConstraintType.REQUIRED and "REUSABLE" in (c.value or "").upper())
            or (c.constraint_type == ConstraintType.NOT_ALLOWED and "SINGLE_USE" in (c.value or "").upper())
            for c in (raw_constraints or [])
        )

        # Prepare vegetarian food configuration if applicable
        veg_food_req = None
        is_already_veg = (
            food_req is not None
            and (
                food_req.default_dietary_preference == DietaryPreference.VEGETARIAN
                and all(
                    m.dietary_preference in [None, DietaryPreference.VEGETARIAN]
                    for m in food_req.meals
                )
            )
        )
        if food_req and not is_already_veg and not prohibits_veg:
            veg_food_req = deepcopy(food_req)
            veg_food_req.default_dietary_preference = DietaryPreference.VEGETARIAN
            veg_food_req.vegetarian_ratio = Decimal("1.00")
            for m in veg_food_req.meals:
                m.dietary_preference = DietaryPreference.VEGETARIAN

        # -----------------------------------------------------------------
        # 1. Baseline Candidate: Organizer's direct inputs / default assumptions
        # -----------------------------------------------------------------
        cand_baseline = CandidateConfiguration(
            candidate_id="cand_baseline",
            name="Baseline Configuration",
            description="Direct planner inputs with standard domain assumption parameters.",
            food_config=deepcopy(veg_food_req if (requires_veg and veg_food_req) else food_req),
            waste_config=deepcopy(waste_req),
            basis_notes=["Organizer inputs and default reference assumptions."],
        )
        candidates.append(cand_baseline)

        # -----------------------------------------------------------------
        # 2. Maximum Reusable Packaging Candidate
        # -----------------------------------------------------------------
        if waste_req and waste_req.packaging_items:
            reusable_waste_req = deepcopy(waste_req)
            for pkg in reusable_waste_req.packaging_items:
                if pkg.calculation_basis == CalculationBasis.PER_PERSON:
                    pkg.user_reusable_quantity = Decimal(expected_attendees) * (pkg.units_per_basis or Decimal("1"))
                    pkg.user_single_use_quantity = Decimal("0")
                elif pkg.calculation_basis == CalculationBasis.PER_EVENT:
                    pkg.user_reusable_quantity = pkg.units_per_basis or Decimal("1")
                    pkg.user_single_use_quantity = Decimal("0")
                elif pkg.calculation_basis == CalculationBasis.CUSTOM and pkg.user_total_quantity:
                    pkg.user_reusable_quantity = pkg.user_total_quantity
                    pkg.user_single_use_quantity = Decimal("0")

            candidates.append(
                CandidateConfiguration(
                    candidate_id="cand_max_reusable",
                    name="High-Reusability Packaging",
                    description="Maximizes washable, reusable plates, cups, and cutlery to eliminate single-use packaging.",
                    food_config=deepcopy(veg_food_req if (requires_veg and veg_food_req) else food_req),
                    waste_config=reusable_waste_req,
                    basis_notes=["100% reusable packaging configured across all catering items."],
                )
            )

        # -----------------------------------------------------------------
        # 3. Plastic Minimization Candidate
        # -----------------------------------------------------------------
        if waste_req and waste_req.plastic_items:
            plastic_min_req = deepcopy(waste_req)
            for plastic in plastic_min_req.plastic_items:
                plastic.user_override_quantity = Decimal("0")
                plastic.participation_rate = Decimal("0.0")

            candidates.append(
                CandidateConfiguration(
                    candidate_id="cand_plastic_min",
                    name="Plastic-Free Water & Service",
                    description="Replaces disposable plastic bottles and cups with refillable stations and bulk dispensers.",
                    food_config=deepcopy(veg_food_req if (requires_veg and veg_food_req) else food_req),
                    waste_config=plastic_min_req,
                    basis_notes=["Elimination of single-use plastic bottles via refillable bulk water stations."],
                )
            )

        # -----------------------------------------------------------------
        # 4. Budget Saver Candidate: Economical Food, Bulk Hydration, Cost-Effective Serviceware
        # -----------------------------------------------------------------
        budget_waste_req = deepcopy(waste_req) if waste_req else None
        if budget_waste_req:
            # Transition single-use bottled water to bulk water station (saves ₹7/person)
            if budget_waste_req.plastic_items:
                for plastic in budget_waste_req.plastic_items:
                    plastic.user_override_quantity = Decimal("0")
                    plastic.participation_rate = Decimal("0.0")

            # If reusable is not strictly required, use economical serviceware (single-use disposables)
            if not requires_reusable and budget_waste_req.packaging_items:
                for pkg in budget_waste_req.packaging_items:
                    if pkg.calculation_basis == CalculationBasis.PER_PERSON:
                        pkg.user_single_use_quantity = Decimal(expected_attendees) * (pkg.units_per_basis or Decimal("1"))
                        pkg.user_reusable_quantity = Decimal("0")
                    elif pkg.calculation_basis == CalculationBasis.PER_EVENT:
                        pkg.user_single_use_quantity = pkg.units_per_basis or Decimal("1")
                        pkg.user_reusable_quantity = Decimal("0")
                    elif pkg.calculation_basis == CalculationBasis.CUSTOM and pkg.user_total_quantity:
                        pkg.user_single_use_quantity = pkg.user_total_quantity
                        pkg.user_reusable_quantity = Decimal("0")

        candidates.append(
            CandidateConfiguration(
                candidate_id="cand_budget_saver",
                name="Budget-Optimized Plan",
                description="Minimizes financial expenditure through economical bulk hydration, lower-cost plant-forward catering, and cost-effective serviceware.",
                food_config=deepcopy(veg_food_req if veg_food_req else food_req),
                waste_config=budget_waste_req,
                basis_notes=[
                    "Cost-effective bulk water hydration stations.",
                    "Plant-forward catering menu with standard serving portions where permitted.",
                    "Economical serviceware procurement.",
                ],
            )
        )

        # -----------------------------------------------------------------
        # 5. Balanced Candidate: Pragmatic Cost/Sustainability Equilibrium
        # -----------------------------------------------------------------
        balanced_waste_req = deepcopy(waste_req) if waste_req else None
        if balanced_waste_req:
            # Eliminate disposable plastic bottles via bulk hydration
            if balanced_waste_req.plastic_items:
                for plastic in balanced_waste_req.plastic_items:
                    plastic.user_override_quantity = Decimal("0")
                    plastic.participation_rate = Decimal("0.0")

            # Balanced serviceware split (50% reusable, 50% single-use)
            if balanced_waste_req.packaging_items:
                for pkg in balanced_waste_req.packaging_items:
                    if requires_reusable:
                        if pkg.calculation_basis == CalculationBasis.PER_PERSON:
                            pkg.user_reusable_quantity = Decimal(expected_attendees) * (pkg.units_per_basis or Decimal("1"))
                            pkg.user_single_use_quantity = Decimal("0")
                    else:
                        if pkg.calculation_basis == CalculationBasis.PER_PERSON:
                            total_q = Decimal(expected_attendees) * (pkg.units_per_basis or Decimal("1"))
                            pkg.user_reusable_quantity = (total_q * Decimal("0.5")).quantize(Decimal("1"))
                            pkg.user_single_use_quantity = total_q - pkg.user_reusable_quantity
                        elif pkg.calculation_basis == CalculationBasis.PER_EVENT:
                            total_q = pkg.units_per_basis or Decimal("1")
                            pkg.user_reusable_quantity = (total_q * Decimal("0.5")).quantize(Decimal("1"))
                            pkg.user_single_use_quantity = total_q - pkg.user_reusable_quantity
                        elif pkg.calculation_basis == CalculationBasis.CUSTOM and pkg.user_total_quantity:
                            total_q = pkg.user_total_quantity
                            pkg.user_reusable_quantity = (total_q * Decimal("0.5")).quantize(Decimal("1"))
                            pkg.user_single_use_quantity = total_q - pkg.user_reusable_quantity

        candidates.append(
            CandidateConfiguration(
                candidate_id="cand_balanced",
                name="Balanced Plan",
                description="Balances expenditure and waste reduction using bulk hydration and a hybrid reusable/single-use serviceware split.",
                food_config=deepcopy(veg_food_req if veg_food_req else food_req),
                waste_config=balanced_waste_req,
                basis_notes=[
                    "Bulk water hydration station eliminating disposable plastic bottles.",
                    "Balanced reusable and disposable serviceware distribution.",
                ],
            )
        )

        if veg_food_req and not requires_veg:
            candidates.append(
                CandidateConfiguration(
                    candidate_id="cand_balanced_standard_menu",
                    name="Balanced Plan (Standard Catering)",
                    description="Balances expenditure and waste reduction using bulk hydration and a hybrid reusable/single-use serviceware split with standard menu catering.",
                    food_config=deepcopy(food_req),
                    waste_config=deepcopy(balanced_waste_req),
                    basis_notes=[
                        "Standard organizer catering menu.",
                        "Bulk water hydration station eliminating disposable plastic bottles.",
                        "Balanced reusable and disposable serviceware distribution.",
                    ],
                )
            )

        # -----------------------------------------------------------------
        # 6. Sustainability-Focused Candidate: 100% Reusable + Zero Plastic + Plant-Forward
        # -----------------------------------------------------------------
        eco_waste_req = deepcopy(waste_req) if waste_req else None
        if eco_waste_req:
            if eco_waste_req.packaging_items:
                for pkg in eco_waste_req.packaging_items:
                    if pkg.calculation_basis == CalculationBasis.PER_PERSON:
                        pkg.user_reusable_quantity = Decimal(expected_attendees) * (pkg.units_per_basis or Decimal("1"))
                        pkg.user_single_use_quantity = Decimal("0")
                    elif pkg.calculation_basis == CalculationBasis.PER_EVENT:
                        pkg.user_reusable_quantity = pkg.units_per_basis or Decimal("1")
                        pkg.user_single_use_quantity = Decimal("0")
                    elif pkg.calculation_basis == CalculationBasis.CUSTOM and pkg.user_total_quantity:
                        pkg.user_reusable_quantity = pkg.user_total_quantity
                        pkg.user_single_use_quantity = Decimal("0")

            if eco_waste_req.plastic_items:
                for plastic in eco_waste_req.plastic_items:
                    plastic.user_override_quantity = Decimal("0")
                    plastic.participation_rate = Decimal("0.0")

        candidates.append(
            CandidateConfiguration(
                candidate_id="cand_holistic_eco",
                name="Holistic Sustainable (Zero-Waste & Plant-Forward)",
                description="Combines plant-forward catering with 100% reusable tableware and zero disposable plastics.",
                food_config=deepcopy(veg_food_req if veg_food_req else food_req),
                waste_config=eco_waste_req,
                basis_notes=[
                    "100% vegetarian plant-forward catering menu.",
                    "100% reusable packaging serviceware.",
                    "Zero disposable plastic items via bulk refill stations.",
                ],
            )
        )

        # -----------------------------------------------------------------
        # Deduplication: Remove candidates with identical configurations
        # -----------------------------------------------------------------
        unique_candidates: List[CandidateConfiguration] = []
        seen_fingerprints = set()

        for cand in candidates:
            # Fingerprint based on serialized configs
            f_dump = cand.food_config.model_dump_json() if cand.food_config else ""
            w_dump = cand.waste_config.model_dump_json() if cand.waste_config else ""
            fp = (f_dump, w_dump)

            if fp not in seen_fingerprints:
                seen_fingerprints.add(fp)
                unique_candidates.append(cand)

        return unique_candidates


candidate_generator = CandidateGenerator()

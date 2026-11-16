"""
Deterministic candidate configuration generator for the Planning Engine.
Generates whole-event candidate configurations across bounded decision variables:
- Tableware strategy (100% Reusable, Hybrid 50/50, Single-Use, Baseline)
- Hydration strategy (Bulk Dispenser, Packaged Bottles, Baseline)
- Catering menu tiers (Standard Menu, Plant-Forward Vegetarian, Baseline)
- Equipment & Station allocations (Benchmark-grounded or Baseline)

Guarantees:
- Fixed attendees, event duration, event type, and location.
- Immutability: original request is never mutated.
- Canonical SHA-256 deduplication of complete decision vectors.
- Transparent search-space bounding and rejection logging.
- Strict precedence of organizer dietary choices and ratios.
- Application fallback default disclosure (0.70 ratio for MIXED preference).
"""

from copy import deepcopy
from decimal import Decimal
import hashlib
import json
from typing import Any, Dict, List, Optional, Set, Tuple

from backend.app.planning.assumption_engine.defaults import DEFAULT_REFERENCE_ASSUMPTIONS
from backend.app.planning.modules.food.schemas import DietaryPreference, FoodPlanRequest
from backend.app.planning.modules.waste.schemas import (
    CalculationBasis,
    PackagingItemInput,
    PlasticItemInput,
    WastePlanRequest,
)
from backend.app.planning.orchestrator.schemas import (
    AppliedDefaultDisclosure,
    CandidateConfiguration,
    CandidateGenerationAudit,
    PlanningRequest,
    RejectedCandidate,
)
from backend.app.schemas.constraint import ConstraintBase, ConstraintType


def compute_canonical_signature(cand: CandidateConfiguration) -> str:
    """
    Computes a canonical, deterministic SHA-256 signature representing the complete
    decision vector of a candidate configuration.
    Ensures that different configurations cannot collide and identical configurations
    are reliably deduplicated.
    """
    food_rep: Dict[str, Any] = {}
    if cand.food_config:
        pref = cand.food_config.default_dietary_preference
        food_rep = {
            "dietary_preference": pref.value if hasattr(pref, "value") else str(pref),
            "vegetarian_ratio": (
                str(cand.food_config.vegetarian_ratio)
                if cand.food_config.vegetarian_ratio is not None
                else ""
            ),
            "meals": [
                {
                    "meal_type": m.meal_type.value if hasattr(m.meal_type, "value") else str(m.meal_type),
                    "dietary_preference": (
                        m.dietary_preference.value
                        if m.dietary_preference and hasattr(m.dietary_preference, "value")
                        else str(m.dietary_preference or "")
                    ),
                    "attendee_count": m.attendee_count,
                }
                for m in cand.food_config.meals
            ],
        }

    waste_rep: Dict[str, Any] = {}
    if cand.waste_config:
        waste_rep = {
            "packaging_items": [
                {
                    "item_type": p.item_type.value if hasattr(p.item_type, "value") else str(p.item_type),
                    "reusable_qty": str(p.user_reusable_quantity if p.user_reusable_quantity is not None else ""),
                    "single_use_qty": str(p.user_single_use_quantity if p.user_single_use_quantity is not None else ""),
                    "total_qty": str(p.user_total_quantity if p.user_total_quantity is not None else ""),
                }
                for p in (cand.waste_config.packaging_items or [])
            ],
            "plastic_items": [
                {
                    "item_type": pl.item_type.value if hasattr(pl.item_type, "value") else str(pl.item_type),
                    "override_qty": str(pl.user_override_quantity if pl.user_override_quantity is not None else ""),
                    "participation_rate": str(pl.participation_rate if pl.participation_rate is not None else ""),
                }
                for pl in (cand.waste_config.plastic_items or [])
            ],
        }

    # For decision vector canonicalization:
    # If explicit structural configurations exist, they define the physical decision vector.
    # Policy strings serve as fallbacks when structural configs are absent or partial.
    dv_menu = cand.menu_tier if not food_rep else ""
    dv_tableware = cand.tableware_policy if not (waste_rep and waste_rep.get("packaging_items")) else ""
    dv_hydration = cand.hydration_policy if not (waste_rep and waste_rep.get("plastic_items")) else ""

    decision_vector = {
        "menu_tier": dv_menu,
        "tableware_policy": dv_tableware,
        "hydration_policy": dv_hydration,
        "food": food_rep,
        "waste": waste_rep,
        "equipment_stations": sorted(cand.equipment_stations.items()) if cand.equipment_stations else [],
    }

    serialized = json.dumps(decision_vector, sort_keys=True, default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


class CandidateGenerator:
    """
    Systematically generates, filters, and deduplicates whole-event candidate configurations
    across bounded decision variables without inventing arbitrary parameters.
    """

    last_audit: Optional[CandidateGenerationAudit] = None

    def __init__(self):
        self.last_audit: Optional[CandidateGenerationAudit] = None

    @classmethod
    def generate_candidates(
        cls_or_self,
        request: PlanningRequest,
        expected_attendees: int,
        constraints: Optional[List[ConstraintBase]] = None,
        resolved_assumptions: Optional[Dict[str, Any]] = None,
    ) -> List[CandidateConfiguration]:
        """
        Backward-compatible entry point. Returns deduplicated surviving candidates.
        Supports both class method and instance method invocations.
        """
        instance = cls_or_self if isinstance(cls_or_self, CandidateGenerator) else candidate_generator
        candidates, audit = instance.generate_candidates_with_audit(
            request=request,
            expected_attendees=expected_attendees,
            constraints=constraints,
            resolved_assumptions=resolved_assumptions,
        )
        instance.last_audit = audit
        CandidateGenerator.last_audit = audit
        return candidates

    def generate_candidates_with_audit(
        self,
        request: PlanningRequest,
        expected_attendees: int,
        constraints: Optional[List[ConstraintBase]] = None,
        resolved_assumptions: Optional[Dict[str, Any]] = None,
    ) -> Tuple[List[CandidateConfiguration], CandidateGenerationAudit]:
        """
        Generates candidate configurations across bounded decision variables, enforces
        mandatory constraints, removes duplicates via canonical signatures, and returns
        both the candidates and a comprehensive generation audit.
        """
        audit = CandidateGenerationAudit()
        raw_constraints = list(constraints or [])
        if request.constraints:
            raw_constraints.extend(request.constraints)

        # ---------------------------------------------------------------------
        # 1. Detect Mandatory Constraints (Inviolable Domain Boundaries)
        # ---------------------------------------------------------------------
        requires_veg = any(
            (c.constraint_type == ConstraintType.REQUIRED and ("VEGETARIAN" in (c.value or "").upper() or "VEG" in (c.description or "").upper()))
            or (c.constraint_type == ConstraintType.NOT_ALLOWED and ("NON_VEG" in (c.value or "").upper() or "MEAT" in (c.description or "").upper()))
            for c in raw_constraints
        )
        prohibits_veg = any(
            c.constraint_type == ConstraintType.NOT_ALLOWED and "VEG" in (c.value or "").upper()
            for c in raw_constraints
        )
        prohibits_plastic = any(
            c.constraint_type == ConstraintType.NOT_ALLOWED and ("PLASTIC" in (c.value or "").upper() or "PLASTIC" in (c.description or "").upper())
            for c in raw_constraints
        )
        requires_reusable = any(
            c.constraint_type == ConstraintType.REQUIRED and "REUSABLE" in (c.value or "").upper()
            for c in raw_constraints
        )
        prohibits_single_use = any(
            c.constraint_type == ConstraintType.NOT_ALLOWED and "SINGLE_USE" in (c.value or "").upper()
            for c in raw_constraints
        )
        prohibits_reusable = any(
            c.constraint_type == ConstraintType.NOT_ALLOWED and "REUSABLE" in (c.value or "").upper()
            for c in raw_constraints
        )

        # ---------------------------------------------------------------------
        # 2. Prepare Base Module Contexts (Deepcopy guarantees request immutability)
        # ---------------------------------------------------------------------
        base_food_req = deepcopy(request.module_context.food) if (request.module_context and request.module_context.food) else None
        base_waste_req = deepcopy(request.module_context.waste) if (request.module_context and request.module_context.waste) else None

        # Disclosure & handling of 0.70 dietary default
        if base_food_req and base_food_req.default_dietary_preference == DietaryPreference.MIXED:
            if base_food_req.vegetarian_ratio is None:
                fallback_val = Decimal(str(DEFAULT_REFERENCE_ASSUMPTIONS.get("dietary_vegetarian_ratio_default", {}).get("value", "0.70")))
                base_food_req.vegetarian_ratio = fallback_val
                audit.applied_defaults.append(
                    AppliedDefaultDisclosure(
                        parameter="dietary_vegetarian_ratio",
                        value=fallback_val,
                        status="APPLICATION_FALLBACK_DISCLOSED",
                        organizer_override_allowed=True,
                        description="Default 70% Vegetarian applied for Mixed preference. You can review and adjust this ratio.",
                    )
                )

        # ---------------------------------------------------------------------
        # 3. Construct Discrete Domain Options (Section 6.1 Bounded Domain)
        # ---------------------------------------------------------------------
        # 3a. Tableware Options (D_tableware: 100% Reusable, Hybrid 50/50, Single-Use)
        tableware_options: List[Tuple[str, Optional[WastePlanRequest], str]] = []
        if base_waste_req and base_waste_req.packaging_items:
            # Option 1: 100% Reusable Tableware
            reusable_waste = deepcopy(base_waste_req)
            for pkg in reusable_waste.packaging_items:
                tot = self._calculate_item_total_qty(pkg, expected_attendees)
                pkg.user_reusable_quantity = tot
                pkg.user_single_use_quantity = Decimal("0")
            tableware_options.append(("100% Reusable", reusable_waste, "100% washable reusable tableware allocation across all serviceware."))

            # Option 2: Hybrid 50/50 Tableware
            hybrid_waste = deepcopy(base_waste_req)
            for pkg in hybrid_waste.packaging_items:
                tot = self._calculate_item_total_qty(pkg, expected_attendees)
                reusable_q = (tot * Decimal("0.5")).quantize(Decimal("1"))
                hybrid_waste_q = tot - reusable_q
                pkg.user_reusable_quantity = reusable_q
                pkg.user_single_use_quantity = hybrid_waste_q
            tableware_options.append(("Hybrid 50/50", hybrid_waste, "Hybrid 50% reusable and 50% disposable serviceware split."))

            # Option 3: Single-Use Disposable Tableware
            single_use_waste = deepcopy(base_waste_req)
            for pkg in single_use_waste.packaging_items:
                tot = self._calculate_item_total_qty(pkg, expected_attendees)
                pkg.user_single_use_quantity = tot
                pkg.user_reusable_quantity = Decimal("0")
            tableware_options.append(("Single-Use", single_use_waste, "100% disposable single-use serviceware procurement."))
        else:
            tableware_options.append(("Baseline", deepcopy(base_waste_req) if base_waste_req else None, "Tableware as configured."))

        # 3b. Hydration Options (D_hydration: Bulk Dispenser, Packaged Bottles)
        hydration_options: List[Tuple[str, str]] = []
        if base_waste_req and base_waste_req.plastic_items:
            hydration_options.append(("Bulk Dispenser", "Bulk filtered water carboy dispenser stations, eliminating packaged bottles."))
            hydration_options.append(("Packaged Bottles", "Standard single-use plastic water bottle procurement."))
        else:
            hydration_options.append(("Baseline", "Hydration as configured."))

        # 3c. Catering Menu Options (D_catering_tier: Standard Menu, Plant-Forward Vegetarian)
        menu_options: List[Tuple[str, Optional[FoodPlanRequest], str]] = []
        if base_food_req:
            # Option 1: Standard Organizer Menu (Preserves custom dietary preference and explicit ratio)
            menu_options.append(("Standard Menu", deepcopy(base_food_req), "Organizer configured menu with preserved portions and dietary ratios."))

            # Option 2: Plant-Forward 100% Vegetarian Menu
            is_already_all_veg = (
                base_food_req.default_dietary_preference == DietaryPreference.VEGETARIAN
                and all(m.dietary_preference in [None, DietaryPreference.VEGETARIAN] for m in base_food_req.meals)
            )
            if not is_already_all_veg:
                veg_menu = deepcopy(base_food_req)
                veg_menu.default_dietary_preference = DietaryPreference.VEGETARIAN
                veg_menu.vegetarian_ratio = Decimal("1.00")
                for m in veg_menu.meals:
                    m.dietary_preference = DietaryPreference.VEGETARIAN
                menu_options.append(("Plant-Forward Vegetarian", veg_menu, "100% vegetarian plant-forward catering menu with standard serving weights."))
        else:
            menu_options.append(("Baseline", None, "Food as configured."))

        # 3d. Equipment & Stations (D_equipment_stations)
        # Station benchmarks are only varied if explicit verified assumptions exist
        station_options: List[Dict[str, int]] = [{}]
        if resolved_assumptions and "water_dispenser_ratio" in resolved_assumptions:
            ratio_val = resolved_assumptions["water_dispenser_ratio"]
            if ratio_val and int(ratio_val) > 0:
                benchmark_dispensers = -(-expected_attendees // int(ratio_val))  # ceiling division
                station_options = [{"water_dispensers": benchmark_dispensers}]

        # ---------------------------------------------------------------------
        # 4. Combinatorial Candidate Exploration & Hard Constraint Filtering
        # ---------------------------------------------------------------------
        cartesian_count = len(tableware_options) * len(hydration_options) * len(menu_options) * len(station_options)
        has_baseline = (base_food_req is not None or base_waste_req is not None)
        audit.total_domain_size = cartesian_count + (1 if has_baseline else 0)
        raw_generated: List[CandidateConfiguration] = []

        # 4a. Evaluate Organizer Baseline Candidate (representing direct inputs)
        if has_baseline:
            audit.generated_count += 1
            cand_id = "cand_baseline"
            violates_baseline = False
            if requires_veg:
                has_non_veg = (
                    base_food_req is not None
                    and (
                        base_food_req.default_dietary_preference != DietaryPreference.VEGETARIAN
                        or any(m.dietary_preference not in [None, DietaryPreference.VEGETARIAN] for m in base_food_req.meals)
                    )
                )
                if has_non_veg:
                    audit.rejected_count += 1
                    audit.rejected_candidates.append(
                        RejectedCandidate(
                            candidate_id=cand_id,
                            name="Baseline Configuration",
                            reason="Violates mandatory vegetarian requirement: contains non-vegetarian meal components.",
                            constraint_type="REQUIRED",
                            constraint_description="Vegetarian catering mandatory",
                        )
                    )
                    violates_baseline = True

            if not violates_baseline and prohibits_veg:
                is_all_veg = (
                    base_food_req is not None
                    and base_food_req.default_dietary_preference == DietaryPreference.VEGETARIAN
                    and all(m.dietary_preference in [None, DietaryPreference.VEGETARIAN] for m in base_food_req.meals)
                )
                if is_all_veg:
                    audit.rejected_count += 1
                    audit.rejected_candidates.append(
                        RejectedCandidate(
                            candidate_id=cand_id,
                            name="Baseline Configuration",
                            reason="Violates constraint prohibiting 100% vegetarian menu.",
                            constraint_type="NOT_ALLOWED",
                            constraint_description="Vegetarian menu prohibited",
                        )
                    )
                    violates_baseline = True

            if not violates_baseline and (requires_reusable or prohibits_single_use):
                has_disposables = (
                    base_waste_req is not None
                    and base_waste_req.packaging_items
                    and any(
                        p.user_single_use_quantity is not None and p.user_single_use_quantity > Decimal("0")
                        for p in base_waste_req.packaging_items
                    )
                )
                if has_disposables:
                    audit.rejected_count += 1
                    audit.rejected_candidates.append(
                        RejectedCandidate(
                            candidate_id=cand_id,
                            name="Baseline Configuration",
                            reason="Violates mandatory reusable tableware requirement.",
                            constraint_type="REQUIRED" if requires_reusable else "NOT_ALLOWED",
                            constraint_description="Reusable tableware required" if requires_reusable else "Single-use items prohibited",
                        )
                    )
                    violates_baseline = True

            if not violates_baseline and prohibits_plastic:
                has_plastic = (
                    base_waste_req is not None
                    and base_waste_req.plastic_items
                    and any(
                        (pl.user_override_quantity is not None and pl.user_override_quantity > Decimal("0"))
                        or (pl.participation_rate is not None and pl.participation_rate > Decimal("0"))
                        for pl in base_waste_req.plastic_items
                    )
                )
                if has_plastic:
                    audit.rejected_count += 1
                    audit.rejected_candidates.append(
                        RejectedCandidate(
                            candidate_id=cand_id,
                            name="Baseline Configuration",
                            reason="Violates mandatory plastic ban: packaged plastic items prohibited.",
                            constraint_type="NOT_ALLOWED",
                            constraint_description="Plastic prohibited",
                        )
                    )
                    violates_baseline = True

            if not violates_baseline:
                raw_generated.append(
                    CandidateConfiguration(
                        candidate_id=cand_id,
                        name="Baseline Configuration",
                        description="Organizer default choices with baseline configured parameters.",
                        food_config=deepcopy(base_food_req),
                        waste_config=deepcopy(base_waste_req),
                        menu_tier="Organizer Baseline",
                        tableware_policy="Baseline",
                        hydration_policy="Baseline",
                        equipment_stations={},
                        basis_notes=["Organizer direct inputs and default reference assumptions."],
                    )
                )

        # 4b. Evaluate Combinatorial Decision Space
        candidate_index = 0
        for tableware_name, tableware_waste, tableware_desc in tableware_options:
            for hydration_name, hydration_desc in hydration_options:
                for menu_name, menu_food, menu_desc in menu_options:
                    for stations in station_options:
                        candidate_index += 1
                        audit.generated_count += 1

                        if tableware_name == "100% Reusable" and hydration_name in ["Packaged Bottles", "Baseline"] and menu_name in ["Standard Menu", "Baseline"]:
                            cand_id = "cand_max_reusable"
                        elif tableware_name in ["Single-Use", "Baseline"] and hydration_name == "Bulk Dispenser" and menu_name in ["Standard Menu", "Baseline"]:
                            cand_id = "cand_plastic_min"
                        elif tableware_name == "Single-Use" and hydration_name == "Bulk Dispenser" and menu_name == "Plant-Forward Vegetarian":
                            cand_id = "cand_budget_saver"
                        elif tableware_name == "Hybrid 50/50" and hydration_name == "Bulk Dispenser" and menu_name == "Plant-Forward Vegetarian":
                            cand_id = "cand_balanced"
                        elif tableware_name == "100% Reusable" and hydration_name == "Bulk Dispenser" and menu_name == "Plant-Forward Vegetarian":
                            cand_id = "cand_holistic_eco"
                        else:
                            cand_id = f"cand_{candidate_index}"

                        # Build candidate waste configuration merging tableware and hydration choices
                        cand_waste = deepcopy(tableware_waste) if tableware_waste else None
                        if cand_waste and cand_waste.plastic_items:
                            if hydration_name == "Bulk Dispenser":
                                for plastic in cand_waste.plastic_items:
                                    plastic.user_override_quantity = Decimal("0")
                                    plastic.participation_rate = Decimal("0.0")
                            elif hydration_name == "Packaged Bottles":
                                for plastic in cand_waste.plastic_items:
                                    plastic.user_override_quantity = Decimal(expected_attendees)
                                    plastic.participation_rate = Decimal("1.0")

                        # Hard Constraint Verification
                        # Rule 1: Vegetarian Mandate
                        if requires_veg:
                            has_non_veg = (
                                menu_food is not None
                                and (
                                    menu_food.default_dietary_preference != DietaryPreference.VEGETARIAN
                                    or any(m.dietary_preference not in [None, DietaryPreference.VEGETARIAN] for m in menu_food.meals)
                                )
                            )
                            if has_non_veg:
                                audit.rejected_count += 1
                                audit.rejected_candidates.append(
                                    RejectedCandidate(
                                        candidate_id=cand_id,
                                        name=f"{tableware_name} + {hydration_name} ({menu_name})",
                                        reason="Violates mandatory vegetarian requirement: contains non-vegetarian meal components.",
                                        constraint_type="REQUIRED",
                                        constraint_description="Vegetarian catering mandatory",
                                    )
                                )
                                continue

                        # Rule 2: Vegetarian Prohibition
                        if prohibits_veg and menu_name == "Plant-Forward Vegetarian":
                            audit.rejected_count += 1
                            audit.rejected_candidates.append(
                                RejectedCandidate(
                                    candidate_id=cand_id,
                                    name=f"{tableware_name} + {hydration_name} ({menu_name})",
                                    reason="Violates constraint prohibiting 100% vegetarian menu.",
                                    constraint_type="NOT_ALLOWED",
                                    constraint_description="Vegetarian menu prohibited",
                                )
                            )
                            continue

                        # Rule 3: Single-Use Tableware Prohibition / Reusable Requirement
                        if requires_reusable:
                            has_disposables = (
                                tableware_name in ["Single-Use", "Hybrid 50/50"]
                                or (
                                    cand_waste is not None
                                    and cand_waste.packaging_items
                                    and any(
                                        p.user_single_use_quantity is not None and p.user_single_use_quantity > Decimal("0")
                                        for p in cand_waste.packaging_items
                                    )
                                )
                            )
                            if has_disposables or tableware_name == "Single-Use":
                                audit.rejected_count += 1
                                audit.rejected_candidates.append(
                                    RejectedCandidate(
                                        candidate_id=cand_id,
                                        name=f"{tableware_name} + {hydration_name} ({menu_name})",
                                        reason="Violates mandatory reusable tableware requirement.",
                                        constraint_type="REQUIRED",
                                        constraint_description="Reusable tableware required",
                                    )
                                )
                                continue

                        if prohibits_single_use:
                            has_disposables = (
                                tableware_name in ["Single-Use", "Hybrid 50/50"]
                                or (
                                    cand_waste is not None
                                    and cand_waste.packaging_items
                                    and any(
                                        p.user_single_use_quantity is not None and p.user_single_use_quantity > Decimal("0")
                                        for p in cand_waste.packaging_items
                                    )
                                )
                            )
                            if has_disposables:
                                audit.rejected_count += 1
                                audit.rejected_candidates.append(
                                    RejectedCandidate(
                                        candidate_id=cand_id,
                                        name=f"{tableware_name} + {hydration_name} ({menu_name})",
                                        reason="Violates prohibition on single-use disposables.",
                                        constraint_type="NOT_ALLOWED",
                                        constraint_description="Single-use items prohibited",
                                    )
                                )
                                continue

                        if prohibits_reusable and tableware_name in ["100% Reusable", "Hybrid 50/50"]:
                            audit.rejected_count += 1
                            audit.rejected_candidates.append(
                                RejectedCandidate(
                                    candidate_id=cand_id,
                                    name=f"{tableware_name} + {hydration_name} ({menu_name})",
                                    reason="Violates prohibition on reusable washware.",
                                    constraint_type="NOT_ALLOWED",
                                    constraint_description="Reusable items prohibited",
                                )
                            )
                            continue

                        # Rule 4: Plastic Prohibition
                        if prohibits_plastic:
                            has_plastic = (
                                hydration_name == "Packaged Bottles"
                                or (
                                    cand_waste is not None
                                    and cand_waste.plastic_items
                                    and any(
                                        (pl.user_override_quantity is not None and pl.user_override_quantity > Decimal("0"))
                                        or (pl.participation_rate is not None and pl.participation_rate > Decimal("0"))
                                        for pl in cand_waste.plastic_items
                                    )
                                )
                            )
                            if has_plastic:
                                audit.rejected_count += 1
                                audit.rejected_candidates.append(
                                    RejectedCandidate(
                                        candidate_id=cand_id,
                                        name=f"{tableware_name} + {hydration_name} ({menu_name})",
                                        reason="Violates mandatory plastic ban: packaged plastic items prohibited.",
                                        constraint_type="NOT_ALLOWED",
                                        constraint_description="Plastic prohibited",
                                    )
                                )
                                continue

                        # Surviving Candidate Configuration
                        basis_notes = [tableware_desc, hydration_desc, menu_desc]
                        if stations:
                            basis_notes.append(f"Station allocation: {stations}")

                        cand = CandidateConfiguration(
                            candidate_id=cand_id,
                            name=f"{tableware_name} + {hydration_name} ({menu_name})",
                            description=f"Candidate configuration combining {tableware_name.lower()} tableware, {hydration_name.lower()} hydration, and {menu_name.lower()}.",
                            food_config=deepcopy(menu_food),
                            waste_config=cand_waste,
                            menu_tier=menu_name,
                            tableware_policy=tableware_name,
                            hydration_policy=hydration_name,
                            equipment_stations=stations,
                            basis_notes=basis_notes,
                        )
                        raw_generated.append(cand)

        # ---------------------------------------------------------------------
        # 5. Deduplication via Canonical Decision Vector Signatures
        # ---------------------------------------------------------------------
        unique_candidates: List[CandidateConfiguration] = []
        seen_signatures: Set[str] = set()

        for cand in raw_generated:
            sig = compute_canonical_signature(cand)
            cand.configuration_signature = sig
            if sig in seen_signatures:
                audit.deduplicated_count += 1
            else:
                seen_signatures.add(sig)
                unique_candidates.append(cand)

        audit.surviving_count = len(unique_candidates)
        self.last_audit = audit
        CandidateGenerator.last_audit = audit
        return unique_candidates, audit

    @staticmethod
    def _calculate_item_total_qty(item: PackagingItemInput, attendees: int) -> Decimal:
        """Determines total required quantity for an item without modifying units."""
        if item.calculation_basis == CalculationBasis.PER_PERSON:
            return Decimal(attendees) * (item.units_per_basis or Decimal("1"))
        if item.calculation_basis == CalculationBasis.PER_EVENT:
            return item.units_per_basis or Decimal("1")
        if item.calculation_basis == CalculationBasis.CUSTOM and item.user_total_quantity:
            return item.user_total_quantity
        return Decimal(attendees)


candidate_generator = CandidateGenerator()

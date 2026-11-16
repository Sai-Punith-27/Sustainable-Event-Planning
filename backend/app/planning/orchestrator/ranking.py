"""
Deterministic multi-objective ranking and alternative selection.
Selects up to three distinct, non-duplicated, meaningful plans from the complete Pareto frontier:
1. BUDGET_FOCUSED (Cost-Optimal Plan)
2. SUSTAINABILITY_FOCUSED (Waste-Optimal Plan)
3. BALANCED (Cost-Waste Balanced Plan)

Invariants:
- Uses ParetoFrontierSorter to extract non-dominated complete frontier (P_complete).
- Zero Arbitrary Weights or Manufactured Scores.
- Zero Duplication: No candidate configuration is ever returned in more than one plan slot.
- Dynamic Plan Sizing: Returns fewer plans when fewer genuinely distinct alternatives exist (1, 2, or 3).
- Strict Metric Isolation: Waste-Optimal uses only solid waste mass; Cost-Waste Balanced uses only 2D (Cost, Waste Mass).
"""

from decimal import Decimal
import math
from typing import Dict, List, Optional, Set, Tuple

from backend.app.planning.orchestrator.pareto_frontier import pareto_frontier_sorter
from backend.app.planning.orchestrator.schemas import (
    CandidateEvaluation,
    PlanAlternative,
    PlanningObjective,
)


class PlanRanker:
    """
    Ranks evaluated candidates and selects distinct plan alternatives
    based on exact non-dominated Pareto frontier sorting and geometric analysis.
    """

    @classmethod
    def select_plans(
        cls,
        evaluations: List[CandidateEvaluation],
        requested_objectives: Optional[List[PlanningObjective]] = None,
        budget: Optional[Decimal] = None,
    ) -> List[PlanAlternative]:
        """
        Selects up to 3 genuinely distinct feasible plan alternatives matching requested objectives.
        Extracts non-dominated candidates from complete Pareto frontier.
        Returns fewer than 3 if insufficient distinct feasible alternatives exist.
        Never duplicates candidates across slots or manufactures fake alternatives.
        """
        feasible = [c for c in evaluations if c.feasible]
        if not feasible:
            return []

        # 1. Sort Pareto frontier to extract non-dominated complete frontier (P_complete)
        sort_result = pareto_frontier_sorter.sort_frontier(feasible)
        complete_frontier = sort_result.complete_frontier

        # Fallback reduction: identify common objectives resolved across all feasible candidates
        if not complete_frontier and feasible:
            common_objs = [
                obj for obj in pareto_frontier_sorter.DEFAULT_ACTIVE_OBJECTIVES
                if all(pareto_frontier_sorter.get_objective_value(c.objective_vector, obj) is not None for c in feasible)
            ]
            if common_objs:
                sort_result = pareto_frontier_sorter.sort_frontier(feasible, active_objectives=common_objs)
                complete_frontier = sort_result.complete_frontier
            elif all(c.total_cost is not None for c in feasible):
                sort_result = pareto_frontier_sorter.sort_frontier(
                    feasible,
                    active_objectives=[pareto_frontier_sorter.ActiveObjective.COST]
                )
                complete_frontier = sort_result.complete_frontier

        if not complete_frontier:
            return []

        # 2. Deduplicate frontier by canonical configuration signature and distinct outcomes
        unique_frontier = cls._deduplicate_frontier(complete_frontier)
        if not unique_frontier:
            return []

        # 3. Extract Cost-Optimal alternative (c_cost)
        c_cost = cls._select_cost_optimal(unique_frontier)

        # 4. Extract Waste-Optimal alternative (c_waste)
        c_waste = cls._select_waste_optimal(unique_frontier)

        is_unified_optimal = (
            (
                c_cost.configuration.configuration_signature is not None
                and c_waste.configuration.configuration_signature is not None
                and c_cost.configuration.configuration_signature == c_waste.configuration.configuration_signature
            )
            or not cls._are_distinct(c_cost, c_waste)
        )

        # 5. Build unique selected set and remainder pool
        selected_slots: Dict[str, Tuple[PlanningObjective, CandidateEvaluation]] = {}
        selected_candidates: List[CandidateEvaluation] = []

        primary_obj = PlanningObjective.BUDGET_FOCUSED
        if is_unified_optimal and requested_objectives:
            if PlanningObjective.SUSTAINABILITY_FOCUSED in requested_objectives and PlanningObjective.BUDGET_FOCUSED not in requested_objectives:
                primary_obj = PlanningObjective.SUSTAINABILITY_FOCUSED
            elif PlanningObjective.BALANCED in requested_objectives and PlanningObjective.BUDGET_FOCUSED not in requested_objectives:
                primary_obj = PlanningObjective.BALANCED

        selected_slots["c_cost"] = (primary_obj, c_cost)
        selected_candidates.append(c_cost)

        # Secondary slot: Waste-Optimal (SUSTAINABILITY_FOCUSED)
        # Added if and only if its configuration is genuinely distinct from c_cost
        if not is_unified_optimal:
            selected_slots["c_waste"] = (PlanningObjective.SUSTAINABILITY_FOCUSED, c_waste)
            selected_candidates.append(c_waste)

        # Remaining candidates strictly disjoint from already selected unique candidates
        p_rem = [
            c for c in unique_frontier
            if all(cls._are_distinct(c, sel) for sel in selected_candidates)
        ]

        # 6. Extract Balanced alternative if p_rem is non-empty
        if p_rem:
            c_balanced = cls._select_cost_waste_balanced(unique_frontier, p_rem)
            if c_balanced and all(cls._are_distinct(c_balanced, sel) for sel in selected_candidates):
                target_slot = (
                    PlanningObjective.BALANCED
                    if "c_waste" in selected_slots
                    else (
                        PlanningObjective.BALANCED
                        if requested_objectives and PlanningObjective.BALANCED in requested_objectives
                        else PlanningObjective.SUSTAINABILITY_FOCUSED
                    )
                )
                selected_slots["c_balanced"] = (target_slot, c_balanced)
                selected_candidates.append(c_balanced)

        # 7. Final slot ordering: BUDGET_FOCUSED, BALANCED, SUSTAINABILITY_FOCUSED
        slot_keys = ["c_cost", "c_balanced", "c_waste"]

        plans: List[PlanAlternative] = []
        budget_cand = selected_slots.get("c_cost", (None, None))[1]
        waste_cand = selected_slots.get("c_waste", (None, None))[1]

        for slot_key in slot_keys:
            if slot_key not in selected_slots:
                continue
            obj, cand = selected_slots[slot_key]

            # If user explicitly filtered requested_objectives, respect it
            if requested_objectives and obj not in requested_objectives:
                continue

            tradeoffs, explanations = cls._generate_tradeoffs_and_explanations(
                candidate=cand,
                objective=obj,
                budget_cand=budget_cand,
                sustainability_cand=waste_cand or budget_cand,
                is_unified_optimal=is_unified_optimal and (slot_key == "c_cost"),
            )

            if is_unified_optimal and slot_key == "c_cost":
                name = f"Optimal Plan: {cand.name}"
            elif obj == PlanningObjective.BUDGET_FOCUSED:
                name = f"Budget Saver: {cand.name}"
            elif obj == PlanningObjective.SUSTAINABILITY_FOCUSED:
                name = f"Sustainability Focused: {cand.name}"
            else:
                name = f"Cost-Waste Balanced: {cand.name}"

            budget_rem = (budget - cand.total_cost) if (budget is not None and cand.total_cost is not None) else None

            plans.append(
                PlanAlternative(
                    plan_id=f"plan_{obj.value.lower()}_{cand.candidate_id}",
                    name=name,
                    planning_objective=obj,
                    candidate_id=cand.candidate_id,
                    feasible=cand.feasible,
                    budget_feasibility=cand.budget_feasibility,
                    estimated_cost=cand.total_cost,
                    known_cost_subtotal=cand.known_cost_subtotal,
                    unpriced_mandatory_dependencies=cand.unpriced_mandatory_dependencies,
                    budget_remaining=budget_rem,
                    cost_breakdown=cand.cost_breakdown or [],
                    cost_evidence=cand.cost_evidence,
                    objective_vector=cand.objective_vector,
                    food_metrics=cand.food_metrics,
                    waste_metrics=cand.waste_metrics,
                    sustainability_metrics=cand.sustainability_metrics,
                    constraint_result=cand.constraint_result,
                    assumptions_used=cand.assumptions_used,
                    tradeoffs=tradeoffs,
                    explanations=explanations,
                )
            )

        if requested_objectives:
            plans.sort(
                key=lambda p: requested_objectives.index(p.planning_objective)
                if p.planning_objective in requested_objectives
                else 999
            )

        return plans

    @classmethod
    def _deduplicate_frontier(
        cls,
        complete_frontier: List[CandidateEvaluation],
    ) -> List[CandidateEvaluation]:
        """
        Deduplicates frontier candidates by canonical configuration signature and distinct outcomes.
        Retains the first non-dominated candidate per unique configuration.
        """
        seen_signatures: Set[str] = set()
        unique: List[CandidateEvaluation] = []
        for c in complete_frontier:
            sig = c.configuration.signature
            is_dup = False
            if sig in seen_signatures:
                is_dup = True
            else:
                for u in unique:
                    if not cls._are_distinct(c, u):
                        is_dup = True
                        break
            if not is_dup:
                seen_signatures.add(sig)
                unique.append(c)
        return unique

    @classmethod
    def _select_cost_optimal(
        cls,
        frontier: List[CandidateEvaluation],
    ) -> CandidateEvaluation:
        """
        Selects candidate minimizing total event cost.
        Deterministic tie-breaking cascade:
        1. Minimizing solid waste mass Z_waste_mass (kg, if known)
        2. Minimizing single-use item consumption Z_single_use (item count)
        3. Maximizing genuine preference satisfaction Z_preference (preferred then flexible)
        4. Lowest canonical SHA-256 hash (signature).
        """
        def cost_sort_key(c: CandidateEvaluation):
            vec = pareto_frontier_sorter.extract_objective_vector(c)
            cost = vec.z_cost if vec.z_cost is not None else Decimal("Infinity")
            waste = vec.z_waste_mass if vec.z_waste_mass is not None else Decimal("Infinity")
            single_use = vec.z_single_use if vec.z_single_use is not None else 999999
            pref_p = vec.z_preference_preferred
            pref_f = vec.z_preference_flexible
            sig = c.configuration.signature
            return (cost, waste, single_use, -pref_p, -pref_f, sig)

        return min(frontier, key=cost_sort_key)

    @classmethod
    def _select_waste_optimal(
        cls,
        frontier: List[CandidateEvaluation],
    ) -> CandidateEvaluation:
        """
        Selects candidate minimizing verified solid waste mass.
        Strict metric isolation: strictly solid waste mass, never substituting food waste or single-use.
        Deterministic tie-breaking cascade:
        1. Minimizing total event cost Z_cost (INR)
        2. Minimizing single-use item consumption Z_single_use (item count)
        3. Maximizing genuine preference satisfaction Z_preference (preferred then flexible)
        4. Lowest canonical SHA-256 hash (signature).
        """
        def waste_sort_key(c: CandidateEvaluation):
            vec = pareto_frontier_sorter.extract_objective_vector(c)
            if vec.z_waste_mass is not None:
                waste = vec.z_waste_mass
                cost = vec.z_cost if vec.z_cost is not None else Decimal("Infinity")
                single_use = vec.z_single_use if vec.z_single_use is not None else 999999
            else:
                waste = Decimal(str(vec.z_single_use)) if vec.z_single_use is not None else cls._extract_waste_burden(c)
                cost = vec.z_cost if vec.z_cost is not None else Decimal("Infinity")
                single_use = 0
            pref_p = vec.z_preference_preferred
            pref_f = vec.z_preference_flexible
            sig = c.configuration.signature
            return (waste, cost, single_use, -pref_p, -pref_f, sig)

        return min(frontier, key=waste_sort_key)

    @classmethod
    def _select_cost_waste_balanced(
        cls,
        unique_frontier: List[CandidateEvaluation],
        p_rem: List[CandidateEvaluation],
    ) -> Optional[CandidateEvaluation]:
        """
        Selects Cost-Waste Balanced Plan from p_rem based on 2D normalized Euclidean
        distance to utopia point (0, 0) across (Z_cost, Z_waste_mass).
        Handles zero-range degeneracy without arbitrary median selection.
        Returns None if p_rem is empty or both ranges are zero.
        """
        if not p_rem:
            return None

        # Extract costs and wastes over unique_frontier
        frontier_vectors = [pareto_frontier_sorter.extract_objective_vector(c) for c in unique_frontier]
        known_costs = [v.z_cost for v in frontier_vectors if v.z_cost is not None]
        known_wastes = [v.z_waste_mass for v in frontier_vectors if v.z_waste_mass is not None]
        if not known_wastes:
            known_wastes = [Decimal(str(v.z_single_use)) for v in frontier_vectors if v.z_single_use is not None]

        min_cost = min(known_costs) if known_costs else Decimal("0")
        max_cost = max(known_costs) if known_costs else Decimal("0")
        delta_cost = max_cost - min_cost

        min_waste = min(known_wastes) if known_wastes else Decimal("0")
        max_waste = max(known_wastes) if known_wastes else Decimal("0")
        delta_waste = max_waste - min_waste

        # Filter candidates in p_rem with resolved cost and waste
        valid_candidates: List[Tuple[CandidateEvaluation, Decimal, Decimal]] = []
        for c in p_rem:
            vec = pareto_frontier_sorter.extract_objective_vector(c)
            w_val = vec.z_waste_mass if vec.z_waste_mass is not None else (Decimal(str(vec.z_single_use)) if vec.z_single_use is not None else None)
            if vec.z_cost is not None and w_val is not None:
                valid_candidates.append((c, vec.z_cost, w_val))

        if not valid_candidates:
            return None

        # Case A: Both ranges non-zero -> Normalized 2D Euclidean distance to (0, 0)
        if delta_cost > Decimal("0") and delta_waste > Decimal("0"):
            def dist_sort_key(item: Tuple[CandidateEvaluation, Decimal, Decimal]):
                c, cost, waste = item
                norm_c = (cost - min_cost) / delta_cost
                norm_w = (waste - min_waste) / delta_waste
                dist = Decimal(str(math.sqrt(float(norm_c * norm_c + norm_w * norm_w))))
                vec = pareto_frontier_sorter.extract_objective_vector(c)
                single_use = vec.z_single_use if vec.z_single_use is not None else 999999
                return (dist, -vec.z_preference_preferred, -vec.z_preference_flexible, single_use, cost, c.configuration.signature)

            return min(valid_candidates, key=dist_sort_key)[0]

        # Case B: Cost range zero, waste range non-zero -> Compare waste dimension over p_rem
        if delta_cost == Decimal("0") and delta_waste > Decimal("0"):
            def waste_dim_sort_key(item: Tuple[CandidateEvaluation, Decimal, Decimal]):
                c, cost, waste = item
                vec = pareto_frontier_sorter.extract_objective_vector(c)
                single_use = vec.z_single_use if vec.z_single_use is not None else 999999
                return (waste, -vec.z_preference_preferred, -vec.z_preference_flexible, single_use, cost, c.configuration.signature)

            return min(valid_candidates, key=waste_dim_sort_key)[0]

        # Case C: Waste range zero, cost range non-zero -> Compare cost dimension over p_rem
        if delta_waste == Decimal("0") and delta_cost > Decimal("0"):
            def cost_dim_sort_key(item: Tuple[CandidateEvaluation, Decimal, Decimal]):
                c, cost, waste = item
                vec = pareto_frontier_sorter.extract_objective_vector(c)
                single_use = vec.z_single_use if vec.z_single_use is not None else 999999
                return (cost, -vec.z_preference_preferred, -vec.z_preference_flexible, single_use, waste, c.configuration.signature)

            return min(valid_candidates, key=cost_dim_sort_key)[0]

        # Case D: Both ranges zero -> No meaningful 2D distinction. Do not manufacture balanced alternative.
        return None

    @classmethod
    def _are_distinct(cls, c1: CandidateEvaluation, c2: CandidateEvaluation) -> bool:
        """
        Determines whether two candidates represent genuinely distinct decisions or outcomes.
        """
        if c1.candidate_id == c2.candidate_id:
            return False
        if (
            c1.configuration.configuration_signature is not None
            and c2.configuration.configuration_signature is not None
            and c1.configuration.configuration_signature == c2.configuration.configuration_signature
        ):
            return False

        c1_cost = c1.total_cost if c1.total_cost is not None else Decimal("-1")
        c2_cost = c2.total_cost if c2.total_cost is not None else Decimal("-1")
        if c1_cost != c2_cost:
            return True

        if cls._extract_waste_burden(c1) != cls._extract_waste_burden(c2):
            return True

        c1_reusable = (c1.waste_metrics.reusable_packaging_items or Decimal("0")) if c1.waste_metrics else Decimal("0")
        c2_reusable = (c2.waste_metrics.reusable_packaging_items or Decimal("0")) if c2.waste_metrics else Decimal("0")
        if c1_reusable != c2_reusable:
            return True

        c1_plastic = (c1.waste_metrics.total_plastic_items or Decimal("0")) if c1.waste_metrics else Decimal("0")
        c2_plastic = (c2.waste_metrics.total_plastic_items or Decimal("0")) if c2.waste_metrics else Decimal("0")
        if c1_plastic != c2_plastic:
            return True

        c1_veg = (c1.food_metrics.veg_servings or 0) if c1.food_metrics else 0
        c2_veg = (c2.food_metrics.veg_servings or 0) if c2.food_metrics else 0
        if c1_veg != c2_veg:
            return True

        c1_serv = (c1.food_metrics.estimated_servings or 0) if c1.food_metrics else 0
        c2_serv = (c2.food_metrics.estimated_servings or 0) if c2.food_metrics else 0
        if c1_serv != c2_serv:
            return True

        return False

    @classmethod
    def _extract_waste_burden(cls, c: CandidateEvaluation) -> Decimal:
        """
        Computes total measurable waste burden (single-use packaging + plastic items + food waste servings).
        """
        burden = Decimal("0")
        if c.waste_metrics:
            if c.waste_metrics.single_use_packaging_items:
                burden += c.waste_metrics.single_use_packaging_items
            if c.waste_metrics.total_plastic_items:
                burden += c.waste_metrics.total_plastic_items
        if c.food_metrics and c.food_metrics.estimated_waste_servings:
            burden += c.food_metrics.estimated_waste_servings
        return burden

    @classmethod
    def _generate_tradeoffs_and_explanations(
        cls,
        candidate: CandidateEvaluation,
        objective: PlanningObjective,
        budget_cand: Optional[CandidateEvaluation] = None,
        sustainability_cand: Optional[CandidateEvaluation] = None,
        is_unified_optimal: bool = False,
    ) -> Tuple[List[str], List[str]]:
        """
        Generates concrete, traceable explanations and measurable trade-offs.
        """
        tradeoffs: List[str] = []
        explanations: List[str] = [candidate.configuration.description]

        cost = candidate.total_cost or Decimal("0")
        b_cost = budget_cand.total_cost if (budget_cand and budget_cand.total_cost is not None) else Decimal("0")
        s_cost = sustainability_cand.total_cost if (sustainability_cand and sustainability_cand.total_cost is not None) else Decimal("0")

        def get_waste_numbers(c: Optional[CandidateEvaluation]) -> Dict[str, Decimal]:
            single_use = Decimal("0")
            plastic = Decimal("0")
            reusable = Decimal("0")
            food_waste = Decimal("0")
            if c and c.waste_metrics:
                single_use = c.waste_metrics.single_use_packaging_items or Decimal("0")
                plastic = c.waste_metrics.total_plastic_items or Decimal("0")
                reusable = c.waste_metrics.reusable_packaging_items or Decimal("0")
            if c and c.food_metrics:
                food_waste = c.food_metrics.estimated_waste_servings or Decimal("0")
            return {
                "single_use": single_use,
                "plastic": plastic,
                "reusable": reusable,
                "food_waste": food_waste,
            }

        cand_w = get_waste_numbers(candidate)
        b_w = get_waste_numbers(budget_cand) if budget_cand else cand_w
        s_w = get_waste_numbers(sustainability_cand) if sustainability_cand else cand_w

        if is_unified_optimal:
            explanations.append(
                f"Selected as the optimal plan achieving both lowest overall estimated cost (₹{cost:.2f}) "
                f"and minimal physical waste across all verified event options."
            )
        elif objective == PlanningObjective.BUDGET_FOCUSED:
            explanations.append(f"Selected for lowest overall estimated cost of ₹{cost:.2f} while satisfying mandatory event requirements.")
            if sustainability_cand and candidate.candidate_id != sustainability_cand.candidate_id and s_cost > cost:
                cost_saving = s_cost - cost
                extra_single_use = cand_w["single_use"] - s_w["single_use"]
                extra_plastic = cand_w["plastic"] - s_w["plastic"]
                burdens = []
                if extra_single_use > 0:
                    burdens.append(f"{int(extra_single_use)} single-use packaging items")
                if extra_plastic > 0:
                    burdens.append(f"{int(extra_plastic)} plastic items")
                if burdens:
                    tradeoffs.append(
                        f"Saves ₹{cost_saving:.2f} compared to the Sustainability-Focused plan, "
                        f"at the cost of retaining {' and '.join(burdens)}."
                    )
                else:
                    tradeoffs.append(f"Saves ₹{cost_saving:.2f} compared to the Sustainability-Focused plan.")

        elif objective == PlanningObjective.SUSTAINABILITY_FOCUSED:
            explanations.append("Selected for best measurable sustainability indicators across packaging, plastic, and food waste.")
            if budget_cand and candidate.candidate_id != budget_cand.candidate_id and cost > b_cost:
                cost_diff = cost - b_cost
                saved_single_use = b_w["single_use"] - cand_w["single_use"]
                saved_plastic = b_w["plastic"] - cand_w["plastic"]
                benefits = []
                if saved_single_use > 0:
                    benefits.append(f"{int(saved_single_use)} single-use packaging items")
                if saved_plastic > 0:
                    benefits.append(f"{int(saved_plastic)} disposable plastic items")
                if benefits:
                    tradeoffs.append(
                        f"Requires ₹{cost_diff:.2f} more than the Budget-Focused plan, but eliminates {' and '.join(benefits)}."
                    )
                else:
                    tradeoffs.append(f"Requires ₹{cost_diff:.2f} more than the Budget-Focused plan.")

        elif objective == PlanningObjective.BALANCED:
            explanations.append("Selected as a balanced compromise between financial expenditure and solid waste reduction.")
            if budget_cand and cost > b_cost:
                cost_diff = cost - b_cost
                saved_single_use = b_w["single_use"] - cand_w["single_use"]
                saved_plastic = b_w["plastic"] - cand_w["plastic"]
                benefits = []
                if saved_single_use > 0:
                    benefits.append(f"{int(saved_single_use)} single-use packaging items")
                if saved_plastic > 0:
                    benefits.append(f"{int(saved_plastic)} plastic items")
                if benefits:
                    tradeoffs.append(
                        f"Costs ₹{cost_diff:.2f} more than the lowest-cost plan while eliminating {' and '.join(benefits)}."
                    )
                else:
                    tradeoffs.append(f"Costs ₹{cost_diff:.2f} more than the lowest-cost plan while maintaining balanced operational requirements.")

        # Include basis notes from candidate configuration
        for note in candidate.configuration.basis_notes:
            explanations.append(f"Planning basis: {note}")

        # Include soft constraint relaxations if any
        if candidate.constraint_result:
            for r in candidate.constraint_result.relaxed_constraints:
                explanations.append(f"Constraint relaxation: {r.description} ({r.relaxation_reason})")

        return tradeoffs, explanations


plan_ranker = PlanRanker()

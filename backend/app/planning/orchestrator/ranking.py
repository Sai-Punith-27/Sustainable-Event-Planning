"""
Deterministic multi-objective ranking and alternative selection.
Selects up to three distinct, meaningful plans:
1. BUDGET_FOCUSED
2. BALANCED
3. SUSTAINABILITY_FOCUSED
Never uses arbitrary weights or invented scores.
Explains real measurable trade-offs with concrete units.
Deduplicates plans so identical candidates are never presented under multiple slots.
"""

from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from backend.app.planning.orchestrator.schemas import (
    CandidateEvaluation,
    PlanAlternative,
    PlanningObjective,
)


class PlanRanker:
    """
    Ranks evaluated candidates and selects distinct plan alternatives
    based on measurable cost and sustainability metrics.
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
        Evaluates and ranks candidates separately for BUDGET_FOCUSED, BALANCED, and SUSTAINABILITY_FOCUSED.
        Returns fewer than 3 if insufficient distinct feasible alternatives exist.
        Never duplicates candidates or manufactures fake alternatives.
        """
        feasible = [c for c in evaluations if c.feasible]
        if not feasible:
            return []

        objectives = requested_objectives or [
            PlanningObjective.BUDGET_FOCUSED,
            PlanningObjective.BALANCED,
            PlanningObjective.SUSTAINABILITY_FOCUSED,
        ]

        # Compute cost and waste boundaries for normalization in balanced scoring
        costs = [c.total_cost for c in feasible if c.total_cost is not None]
        min_cost = min(costs) if costs else Decimal("0")
        max_cost = max(costs) if costs else Decimal("0")

        burdens = [cls._extract_waste_burden(c) for c in feasible]
        min_waste = min(burdens) if burdens else Decimal("0")
        max_waste = max(burdens) if burdens else Decimal("0")

        # -----------------------------------------------------------------
        # 1. Rank for BUDGET_FOCUSED
        # Primary: Lowest cost.
        # Secondary: Soft preferences (fewer relaxed constraints).
        # Tertiary: Lower waste burden.
        # Deterministic tie-breaker: candidate_id.
        # -----------------------------------------------------------------
        budget_ranked = sorted(
            feasible,
            key=lambda c: (
                c.total_cost if c.total_cost is not None else Decimal("Infinity"),
                len(c.constraint_result.relaxed_constraints) if c.constraint_result else 0,
                cls._extract_waste_burden(c),
                c.candidate_id,
            ),
        )

        # -----------------------------------------------------------------
        # 2. Rank for SUSTAINABILITY_FOCUSED
        # Primary: Minimal waste burden (single-use packaging + plastic + food waste).
        # Secondary: Higher reusable packaging items.
        # Tertiary: Soft preferences (fewer relaxed constraints).
        # Quaternary: Lower total cost.
        # Deterministic tie-breaker: candidate_id.
        # -----------------------------------------------------------------
        sustainability_ranked = sorted(
            feasible,
            key=lambda c: (
                cls._extract_waste_burden(c),
                -((c.waste_metrics.reusable_packaging_items or Decimal("0")) if c.waste_metrics else Decimal("0")),
                len(c.constraint_result.relaxed_constraints) if c.constraint_result else 0,
                c.total_cost if c.total_cost is not None else Decimal("Infinity"),
                c.candidate_id,
            ),
        )

        # -----------------------------------------------------------------
        # 3. Rank for BALANCED
        # Pragmatic equilibrium: balances expenditure and waste reduction.
        # Combines normalized cost, normalized waste burden, and preference penalty.
        # -----------------------------------------------------------------
        def balanced_sort_key(c: CandidateEvaluation):
            cost = c.total_cost if c.total_cost is not None else Decimal("0")
            burden = cls._extract_waste_burden(c)
            norm_c = (cost - min_cost) / (max_cost - min_cost) if max_cost > min_cost else Decimal("0")
            norm_w = (burden - min_waste) / (max_waste - min_waste) if max_waste > min_waste else Decimal("0")
            relaxed_count = len(c.constraint_result.relaxed_constraints) if c.constraint_result else 0
            balance_score = norm_c + norm_w + Decimal("0.05") * Decimal(relaxed_count)
            return (balance_score, cost, burden, c.candidate_id)

        balanced_ranked = sorted(feasible, key=balanced_sort_key)

        # -----------------------------------------------------------------
        # 4. Multi-Objective Selection of Distinct Candidates
        # Ensures no duplicate plans in decisions or outcomes.
        # -----------------------------------------------------------------
        selected_by_obj: Dict[PlanningObjective, CandidateEvaluation] = {}
        selected_candidates: List[CandidateEvaluation] = []

        def is_distinct(cand: CandidateEvaluation) -> bool:
            return all(cls._are_distinct(cand, prev) for prev in selected_candidates)

        def is_pareto_dominated(cand: CandidateEvaluation, others: List[CandidateEvaluation]) -> bool:
            c_cost = cand.total_cost if cand.total_cost is not None else Decimal("Infinity")
            c_waste = cls._extract_waste_burden(cand)
            for o in others:
                o_cost = o.total_cost if o.total_cost is not None else Decimal("Infinity")
                o_waste = cls._extract_waste_burden(o)
                if (o_cost <= c_cost and o_waste <= c_waste) and (o_cost < c_cost or o_waste < c_waste):
                    return True
            return False

        # Primary assignment for Budget-Focused
        if PlanningObjective.BUDGET_FOCUSED in objectives:
            for cand in budget_ranked:
                if is_distinct(cand):
                    selected_by_obj[PlanningObjective.BUDGET_FOCUSED] = cand
                    selected_candidates.append(cand)
                    break

        # Primary assignment for Sustainability-Focused (distinct from Budget)
        if PlanningObjective.SUSTAINABILITY_FOCUSED in objectives:
            for cand in sustainability_ranked:
                if is_distinct(cand):
                    selected_by_obj[PlanningObjective.SUSTAINABILITY_FOCUSED] = cand
                    selected_candidates.append(cand)
                    break

        # Primary assignment for Balanced (distinct from both Budget and Sustainability and not Pareto-dominated)
        if PlanningObjective.BALANCED in objectives:
            for cand in balanced_ranked:
                if is_distinct(cand) and not is_pareto_dominated(cand, selected_candidates):
                    selected_by_obj[PlanningObjective.BALANCED] = cand
                    selected_candidates.append(cand)
                    break

        # -----------------------------------------------------------------
        # 5. Build Final Plan Alternatives
        # -----------------------------------------------------------------
        plans: List[PlanAlternative] = []
        budget_cand = selected_by_obj.get(PlanningObjective.BUDGET_FOCUSED)
        sustainability_cand = selected_by_obj.get(PlanningObjective.SUSTAINABILITY_FOCUSED)

        for obj in objectives:
            if obj not in selected_by_obj:
                continue

            cand = selected_by_obj[obj]
            tradeoffs, explanations = cls._generate_tradeoffs_and_explanations(
                candidate=cand,
                objective=obj,
                budget_cand=budget_cand,
                sustainability_cand=sustainability_cand,
            )

            name = (
                f"Budget Saver: {cand.name}" if obj == PlanningObjective.BUDGET_FOCUSED
                else f"Sustainability Focused: {cand.name}" if obj == PlanningObjective.SUSTAINABILITY_FOCUSED
                else f"Balanced: {cand.name}"
            )

            budget_rem = (budget - cand.total_cost) if (budget is not None and cand.total_cost is not None) else None

            plans.append(
                PlanAlternative(
                    plan_id=f"plan_{obj.value.lower()}_{cand.candidate_id}",
                    name=name,
                    planning_objective=obj,
                    candidate_id=cand.candidate_id,
                    feasible=cand.feasible,
                    estimated_cost=cand.total_cost,
                    budget_remaining=budget_rem,
                    cost_breakdown=cand.cost_breakdown or [],
                    food_metrics=cand.food_metrics,
                    waste_metrics=cand.waste_metrics,
                    sustainability_metrics=cand.sustainability_metrics,
                    constraint_result=cand.constraint_result,
                    assumptions_used=cand.assumptions_used,
                    tradeoffs=tradeoffs,
                    explanations=explanations,
                )
            )

        return plans

    @classmethod
    def _are_distinct(cls, c1: CandidateEvaluation, c2: CandidateEvaluation) -> bool:
        """
        Determines whether two candidates represent genuinely distinct decisions or outcomes.
        Returns False if they are identical in candidate ID or produce identical measurable outcomes.
        """
        if c1.candidate_id == c2.candidate_id:
            return False

        # Cost check
        c1_cost = c1.total_cost if c1.total_cost is not None else Decimal("-1")
        c2_cost = c2.total_cost if c2.total_cost is not None else Decimal("-1")
        if c1_cost != c2_cost:
            return True

        # Waste burden check
        if cls._extract_waste_burden(c1) != cls._extract_waste_burden(c2):
            return True

        # Reusable packaging check
        c1_reusable = (c1.waste_metrics.reusable_packaging_items or Decimal("0")) if c1.waste_metrics else Decimal("0")
        c2_reusable = (c2.waste_metrics.reusable_packaging_items or Decimal("0")) if c2.waste_metrics else Decimal("0")
        if c1_reusable != c2_reusable:
            return True

        # Plastic items check
        c1_plastic = (c1.waste_metrics.total_plastic_items or Decimal("0")) if c1.waste_metrics else Decimal("0")
        c2_plastic = (c2.waste_metrics.total_plastic_items or Decimal("0")) if c2.waste_metrics else Decimal("0")
        if c1_plastic != c2_plastic:
            return True

        # Dietary food split check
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
        Used strictly as a deterministic sorting criterion.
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
    ) -> Tuple[List[str], List[str]]:
        """
        Generates concrete, traceable explanations and measurable trade-offs.
        """
        tradeoffs: List[str] = []
        explanations: List[str] = [candidate.configuration.description]

        cost = candidate.total_cost or Decimal("0")
        b_cost = budget_cand.total_cost if (budget_cand and budget_cand.total_cost is not None) else Decimal("0")
        s_cost = sustainability_cand.total_cost if (sustainability_cand and sustainability_cand.total_cost is not None) else Decimal("0")

        # Waste metrics extraction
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

        if objective == PlanningObjective.BUDGET_FOCUSED:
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
        for r in candidate.constraint_result.relaxed_constraints:
            explanations.append(f"Constraint relaxation: {r.description} ({r.relaxation_reason})")

        return tradeoffs, explanations


plan_ranker = PlanRanker()

"""
Deterministic, direction-aware non-dominated Pareto frontier sorting
for Whole-Event Plan Optimization (Milestone 3.2.3).

Invariants:
1. Active comparison set: Default 5 objectives (Cost, Waste Mass, Food Waste Mass, Single-Use, Preference).
2. Exact directions: Cost (min), Waste Mass (min), Food Waste Mass (min), Single-Use (min), Preference (max).
3. Incomplete Evidence Invariant: If any active objective is missing (None) for either candidate,
   return INCOMPARABLE. Unknown values are NEVER converted to zero, averages, or artificial penalties.
4. Separate complete and partial candidates: Complete candidates participate in the Pareto frontier.
   Partial candidates are separated into a partial collection (Conditional Alternatives).
   Dominance is never claimed between complete and partial candidates.
5. Identical objective vectors: Do not create a dominance relationship (returns IDENTICAL_OBJECTIVES).
6. Canonical SHA-256 signature is strictly a deterministic ordering tie-breaker for presentation,
   NEVER an optimization objective or dominance criterion.
7. Zero artificial weights, scalar sums, hidden multipliers, or penalties.
"""

from decimal import Decimal
from enum import Enum
from typing import Any, Dict, List, Optional, Set, Tuple

from pydantic import BaseModel, Field

from backend.app.planning.orchestrator.schemas import (
    CandidateEvaluation,
    ObjectiveVector,
)


class DominanceRelation(str, Enum):
    """Pairwise dominance relation between two candidates."""
    DOMINATES = "DOMINATES"                    # Candidate A dominates Candidate B (A ≻ B)
    DOMINATED_BY = "DOMINATED_BY"              # Candidate A is dominated by Candidate B (B ≻ A)
    NON_DOMINATING = "NON_DOMINATING"          # Mutually non-dominating trade-off (A ∥ B)
    IDENTICAL_OBJECTIVES = "IDENTICAL_OBJECTIVES"  # Equal on all active objectives (no dominance)
    INCOMPARABLE = "INCOMPARABLE"              # Missing ≥ 1 active objective in comparison set


class ActiveObjective(str, Enum):
    """Active optimization objectives and their optimization directions."""
    COST = "COST"                              # Minimize (INR ₹)
    WASTE_MASS = "WASTE_MASS"                  # Minimize (kg)
    FOOD_WASTE_MASS = "FOOD_WASTE_MASS"        # Minimize (kg)
    SINGLE_USE = "SINGLE_USE"                  # Minimize (item count)
    PREFERENCE = "PREFERENCE"                  # Maximize (satisfied constraint count / tuple)


class ParetoSortResult(BaseModel):
    """Structured result of whole-event Pareto frontier analysis."""
    complete_frontier: List[CandidateEvaluation] = Field(
        default_factory=list,
        description="Non-dominated Pareto frontier extracted strictly from complete candidates."
    )
    dominated_candidates: List[CandidateEvaluation] = Field(
        default_factory=list,
        description="Complete candidates strictly dominated by at least one other complete candidate."
    )
    partial_candidates: List[CandidateEvaluation] = Field(
        default_factory=list,
        description="Candidates with unresolved objectives, retained as conditional alternatives."
    )
    active_objectives: List[ActiveObjective] = Field(
        default_factory=list,
        description="Active objective set used for dominance evaluation."
    )
    total_evaluated_count: int = 0
    complete_count: int = 0
    partial_count: int = 0
    frontier_count: int = 0


class ParetoFrontierSorter:
    """
    Implements mathematically exact, direction-aware non-dominated sorting
    under the Incomplete Evidence Invariant.
    """

    DEFAULT_ACTIVE_OBJECTIVES: List[ActiveObjective] = [
        ActiveObjective.COST,
        ActiveObjective.WASTE_MASS,
        ActiveObjective.FOOD_WASTE_MASS,
        ActiveObjective.SINGLE_USE,
        ActiveObjective.PREFERENCE,
    ]

    @classmethod
    def get_objective_value(
        cls,
        vector: ObjectiveVector,
        objective: ActiveObjective,
    ) -> Any:
        """Retrieves objective value respecting its type or None if unresolved."""
        if objective == ActiveObjective.COST:
            return vector.z_cost
        if objective == ActiveObjective.WASTE_MASS:
            return vector.z_waste_mass
        if objective == ActiveObjective.FOOD_WASTE_MASS:
            return vector.z_food_waste_mass
        if objective == ActiveObjective.SINGLE_USE:
            return vector.z_single_use
        if objective == ActiveObjective.PREFERENCE:
            return vector.z_preference
        return None

    @classmethod
    def extract_objective_vector(
        cls,
        candidate: CandidateEvaluation,
    ) -> ObjectiveVector:
        """
        Extracts verified metrics into an immutable ObjectiveVector.
        Preserves unresolved dimensions strictly as None.
        """
        if candidate.objective_vector is not None:
            return candidate.objective_vector

        # 1. Cost: None if unpriced dependencies or total_cost is None
        z_cost: Optional[Decimal] = None
        if not candidate.unpriced_mandatory_dependencies and candidate.total_cost is not None:
            z_cost = candidate.total_cost

        # 2. Food Waste Mass: from food_metrics.estimated_waste_kg
        z_food_waste_mass: Optional[Decimal] = None
        if candidate.food_metrics and candidate.food_metrics.estimated_waste_kg is not None:
            z_food_waste_mass = candidate.food_metrics.estimated_waste_kg

        # 3. Single-Use Items: packaging single-use + total plastic
        z_single_use: Optional[int] = None
        if candidate.waste_metrics:
            single_use_items = Decimal("0")
            has_single_use = False
            if candidate.waste_metrics.single_use_packaging_items is not None:
                single_use_items += candidate.waste_metrics.single_use_packaging_items
                has_single_use = True
            if candidate.waste_metrics.total_plastic_items is not None:
                single_use_items += candidate.waste_metrics.total_plastic_items
                has_single_use = True
            if has_single_use:
                z_single_use = int(single_use_items)

        # 4. Waste Mass: check indicators or metrics with kg unit (strictly solid waste, excluding food waste)
        z_waste_mass: Optional[Decimal] = None
        if candidate.sustainability_metrics:
            for m in candidate.sustainability_metrics:
                if m.unit == "kg" and "food" not in m.metric_name.lower() and ("waste" in m.metric_name.lower() or "mass" in m.metric_name.lower()):
                    z_waste_mass = m.value
                    break

        # 5. Preferences: strictly genuine soft preferences satisfied
        pref_preferred = 0
        pref_flexible = 0
        if candidate.constraint_result:
            if hasattr(candidate.constraint_result, "satisfied_soft_constraints"):
                pref_preferred = len(candidate.constraint_result.satisfied_soft_constraints)
            if hasattr(candidate.constraint_result, "flexible_adjustments"):
                pref_flexible = len(candidate.constraint_result.flexible_adjustments)

        return ObjectiveVector(
            z_cost=z_cost,
            z_waste_mass=z_waste_mass,
            z_food_waste_mass=z_food_waste_mass,
            z_single_use=z_single_use,
            z_preference_preferred=pref_preferred,
            z_preference_flexible=pref_flexible,
        )

    @classmethod
    def compare_dominance(
        cls,
        vector_a: ObjectiveVector,
        vector_b: ObjectiveVector,
        active_objectives: Optional[List[ActiveObjective]] = None,
    ) -> DominanceRelation:
        """
        Evaluates exact pairwise dominance between two candidates.
        Returns INCOMPARABLE if any active objective is None in either vector.
        """
        active_objs = active_objectives or cls.DEFAULT_ACTIVE_OBJECTIVES

        # Step 1: Completeness Guard (Incomplete Evidence Invariant)
        for obj in active_objs:
            val_a = cls.get_objective_value(vector_a, obj)
            val_b = cls.get_objective_value(vector_b, obj)
            if val_a is None or val_b is None:
                return DominanceRelation.INCOMPARABLE

        # Step 2: Direction-Aware Pairwise Coordinate Comparison
        a_strictly_better = 0
        b_strictly_better = 0
        identical_coords = 0

        for obj in active_objs:
            val_a = cls.get_objective_value(vector_a, obj)
            val_b = cls.get_objective_value(vector_b, obj)

            if obj in (
                ActiveObjective.COST,
                ActiveObjective.WASTE_MASS,
                ActiveObjective.FOOD_WASTE_MASS,
                ActiveObjective.SINGLE_USE,
            ):
                # Minimization objectives
                if val_a < val_b:
                    a_strictly_better += 1
                elif val_b < val_a:
                    b_strictly_better += 1
                else:
                    identical_coords += 1

            elif obj == ActiveObjective.PREFERENCE:
                # Maximization objective
                if val_a > val_b:
                    a_strictly_better += 1
                elif val_b > val_a:
                    b_strictly_better += 1
                else:
                    identical_coords += 1

        # Step 3: Dominance Classification
        if identical_coords == len(active_objs):
            return DominanceRelation.IDENTICAL_OBJECTIVES

        if a_strictly_better > 0 and b_strictly_better == 0:
            return DominanceRelation.DOMINATES          # A ≻ B

        if b_strictly_better > 0 and a_strictly_better == 0:
            return DominanceRelation.DOMINATED_BY       # B ≻ A

        return DominanceRelation.NON_DOMINATING        # A ∥ B (trade-off exists)

    @classmethod
    def sort_frontier(
        cls,
        candidates: List[CandidateEvaluation],
        active_objectives: Optional[List[ActiveObjective]] = None,
    ) -> ParetoSortResult:
        """
        Partitions candidates into complete and partial sets, evaluates pairwise
        dominance over complete candidates, extracts the non-dominated frontier,
        and applies deterministic ordering via configuration signature.
        """
        active_objs = active_objectives or cls.DEFAULT_ACTIVE_OBJECTIVES

        # 1. Attach/extract objective vectors
        for cand in candidates:
            if cand.objective_vector is None:
                cand.objective_vector = cls.extract_objective_vector(cand)

        # 2. Partition candidates into complete and partial sets
        complete_candidates: List[CandidateEvaluation] = []
        partial_candidates: List[CandidateEvaluation] = []

        for cand in candidates:
            vec = cand.objective_vector
            is_complete = all(
                cls.get_objective_value(vec, obj) is not None
                for obj in active_objs
            )
            if is_complete:
                complete_candidates.append(cand)
            else:
                partial_candidates.append(cand)


        # 3. Exact non-dominated sorting across complete candidates
        complete_frontier: List[CandidateEvaluation] = []
        dominated_candidates: List[CandidateEvaluation] = []

        for a in complete_candidates:
            is_dominated = False
            for b in complete_candidates:
                if a is b:
                    continue
                rel = cls.compare_dominance(b.objective_vector, a.objective_vector, active_objs)
                if rel == DominanceRelation.DOMINATES:
                    is_dominated = True
                    break

            if is_dominated:
                dominated_candidates.append(a)
            else:
                complete_frontier.append(a)

        # 4. Deterministic ordering for presentation (Stable tie-breaking via SHA-256 signature)
        # The configuration signature is strictly a deterministic ordering tie-breaker,
        # never an optimization objective or dominance criterion.
        def _frontier_sort_key(c: CandidateEvaluation) -> Tuple[Decimal, str]:
            cost = c.total_cost if c.total_cost is not None else Decimal("0")
            sig = ""
            if c.configuration and c.configuration.configuration_signature:
                sig = c.configuration.configuration_signature
            elif c.candidate_id:
                sig = c.candidate_id
            return (cost, sig)

        complete_frontier.sort(key=_frontier_sort_key)
        dominated_candidates.sort(key=_frontier_sort_key)

        return ParetoSortResult(
            complete_frontier=complete_frontier,
            dominated_candidates=dominated_candidates,
            partial_candidates=partial_candidates,
            active_objectives=active_objs,
            total_evaluated_count=len(candidates),
            complete_count=len(complete_candidates),
            partial_count=len(partial_candidates),
            frontier_count=len(complete_frontier),
        )


pareto_frontier_sorter = ParetoFrontierSorter()


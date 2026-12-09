"""
Deterministic candidate evaluation and planning pipeline.
Executes the multi-stage evaluation across Food, Waste, Cost, Constraint,
and Sustainability indicators to produce ranked plan alternatives.
"""

from decimal import Decimal
from typing import Any, List, Optional

from backend.app.planning.constraint_engine.evaluator import constraint_evaluator
from backend.app.planning.cost_engine.calculator import cost_calculator
from backend.app.planning.cost_engine.schemas import CostBreakdownItem
from backend.app.planning.modules.food_adapter import food_module_evaluator
from backend.app.planning.modules.waste_adapter import waste_module_evaluator
from backend.app.planning.orchestrator.candidate_generator import candidate_generator
from backend.app.planning.orchestrator.pareto_frontier import pareto_frontier_sorter
from backend.app.planning.orchestrator.ranking import plan_ranker
from backend.app.planning.orchestrator.schemas import (
    BudgetFeasibilityStatus,
    CandidateEvaluation,
    FoodMetrics,
    InfeasibilityProofEvidence,
    InfeasibilityProofType,
    MinimumBudgetStatus,
    PlanAlternative,
    PlanningRequest,
    PlanningResponse,
    WasteMetrics,
)
from backend.app.schemas.assumption import ResolvedAssumption
from backend.app.schemas.constraint import ConstraintBase


class PlanningPipelineContext:
    """Carries environmental and context data across module evaluation steps."""
    def __init__(
        self,
        db: Any = None,
        event_name: str = "Event",
        event_type: str = "GENERAL",
        expected_attendees: int = 100,
        resolved_assumptions: Any = None,
        constraints: Optional[List[ConstraintBase]] = None,
        budget: Optional[Decimal] = None,
        shared_fixed_costs: Optional[List[CostBreakdownItem]] = None,
        currency: str = "INR",
    ):
        self.db = db
        self.event_name = event_name
        self.event_type = event_type
        self.expected_attendees = expected_attendees
        self.resolved_assumptions = resolved_assumptions or {}
        self.constraints = constraints or []
        self.budget = budget
        self.shared_fixed_costs = shared_fixed_costs or []
        self.currency = currency
        self.food_result = None


class PlanningPipeline:
    """
    Master pipeline orchestrating candidate generation, module evaluations,
    cost computation, constraint verification, and alternative ranking.
    """

    @classmethod
    def run(
        cls,
        request: PlanningRequest,
        event_name: str,
        event_type: str,
        expected_attendees: int,
        budget: Optional[Decimal] = None,
        constraints: Optional[List[ConstraintBase]] = None,
        db: Any = None,
        resolved_assumptions: Any = None,
        shared_fixed_costs: Optional[List[CostBreakdownItem]] = None,
    ) -> PlanningResponse:
        """
        Executes the deterministic planning pipeline.
        """
        all_constraints = list(constraints or [])
        if request.constraints:
            all_constraints.extend(request.constraints)

        effective_budget = request.budget if request.budget is not None else budget
        warnings: List[str] = []

        # 1. Generate candidate configurations
        candidates = candidate_generator.generate_candidates(
            request=request,
            expected_attendees=expected_attendees,
            constraints=all_constraints,
            resolved_assumptions=resolved_assumptions,
        )

        evaluated_candidates: List[CandidateEvaluation] = []
        all_assumptions_used: List[ResolvedAssumption] = []
        all_missing_assumptions: List[str] = []

        # 2. Evaluate each candidate across domain modules
        for cand in candidates:
            ctx = PlanningPipelineContext(
                db=db,
                event_name=event_name,
                event_type=event_type,
                expected_attendees=expected_attendees,
                resolved_assumptions=resolved_assumptions,
                constraints=all_constraints,
                budget=effective_budget,
                shared_fixed_costs=shared_fixed_costs,
                currency=getattr(request, "currency", "INR"),
            )

            # A. Evaluate Food Module
            food_eval = food_module_evaluator.evaluate(cand, ctx)
            ctx.food_result = food_eval

            # B. Evaluate Waste Module (consuming food waste from previous step)
            waste_eval = waste_module_evaluator.evaluate(cand, ctx)

            # C. Aggregate Cost (preserving verified vs estimated provenance from module cost items)
            cost_summary = cost_calculator.calculate_candidate_costs(
                candidate_id=cand.candidate_id,
                food_cost=food_eval.estimated_cost,
                waste_cost=waste_eval.estimated_cost,
                food_items=food_eval.cost_items or None,
                waste_items=waste_eval.cost_items or None,
                shared_fixed_costs=shared_fixed_costs,
                budget=effective_budget,
                tax_config=getattr(request, "tax_config", None),
                contingency_config=getattr(request, "contingency_config", None),
                currency=getattr(request, "currency", "INR"),
                expected_attendees=expected_attendees,
            )

            # D. Build Metrics
            food_metrics = None
            if food_eval.metrics:
                food_metrics = FoodMetrics(
                    estimated_servings=food_eval.metrics.get("estimated_servings"),
                    estimated_cost=food_eval.metrics.get("estimated_cost"),
                    estimated_waste_servings=food_eval.metrics.get("estimated_waste_servings"),
                    estimated_waste_kg=food_eval.metrics.get("estimated_waste_kg"),
                    veg_servings=food_eval.metrics.get("veg_servings"),
                    non_veg_servings=food_eval.metrics.get("non_veg_servings"),
                )

            waste_metrics = None
            if waste_eval.metrics:
                waste_metrics = WasteMetrics(
                    total_packaging_items=waste_eval.metrics.get("total_packaging_items"),
                    reusable_packaging_items=waste_eval.metrics.get("reusable_packaging_items"),
                    single_use_packaging_items=waste_eval.metrics.get("single_use_packaging_items"),
                    reusable_percentage=waste_eval.metrics.get("reusable_percentage"),
                    total_plastic_items=waste_eval.metrics.get("total_plastic_items"),
                    total_other_items=waste_eval.metrics.get("total_other_items"),
                )

            sustainability_indicators = (
                food_eval.sustainability_indicators + waste_eval.sustainability_indicators
            )

            # E. Evaluate Constraints
            eval_budget = effective_budget
            if (
                request.allow_budget_increase
                and request.max_approved_budget is not None
                and (effective_budget is None or cost_summary.total_estimated_cost > effective_budget)
            ):
                eval_budget = request.max_approved_budget

            constraint_res = constraint_evaluator.evaluate(
                constraints=all_constraints,
                total_cost=cost_summary.total_estimated_cost,
                budget=eval_budget,
                food_metrics=food_eval.metrics,
                waste_metrics=waste_eval.metrics,
            )

            # F. Collect assumptions and warnings
            cand_assumptions = food_eval.assumptions_used + waste_eval.assumptions_used
            cand_missing = list(dict.fromkeys(food_eval.missing_assumptions + waste_eval.missing_assumptions))

            for a in cand_assumptions:
                if not any(existing.parameter == a.parameter for existing in all_assumptions_used):
                    all_assumptions_used.append(a)

            all_missing_assumptions.extend(cand_missing)
            warnings.extend(food_eval.warnings)
            warnings.extend(waste_eval.warnings)

            # Calculate cost evidence with disaggregated subtotals and defensible intervals
            cand_unpriced = [
                m for m in cand_missing
                if any(k in m.lower() for k in ("cost", "price", "fee", "rate", "tariff", "rent"))
            ]
            cost_evidence = cost_calculator.calculate_candidate_cost_evidence(
                items=cost_summary.items,
                shared_fixed_costs=None,
                budget=effective_budget,
                tax_config=getattr(request, "tax_config", None),
                contingency_config=getattr(request, "contingency_config", None),
                unpriced_mandatory_dependencies=cand_unpriced,
                currency=getattr(request, "currency", "INR"),
            )

            cand_budget_feasibility = BudgetFeasibilityStatus.FEASIBLE
            if effective_budget is not None:
                if cost_evidence.total_lower_bound > effective_budget:
                    cand_budget_feasibility = BudgetFeasibilityStatus.INFEASIBLE
                elif cost_evidence.unpriced_mandatory_dependencies:
                    cand_budget_feasibility = BudgetFeasibilityStatus.UNKNOWN
                elif cost_evidence.total_upper_bound is not None and cost_evidence.total_upper_bound <= effective_budget:
                    cand_budget_feasibility = BudgetFeasibilityStatus.FEASIBLE
                else:
                    cand_budget_feasibility = BudgetFeasibilityStatus.UNKNOWN

            # G. Assemble candidate evaluation
            cand_eval = CandidateEvaluation(
                candidate_id=cand.candidate_id,
                name=cand.name,
                configuration=cand,
                feasible=constraint_res.feasible,
                budget_feasibility=cand_budget_feasibility,
                total_cost=cost_summary.total_estimated_cost,
                known_cost_subtotal=cost_evidence.known_cost_subtotal,
                unpriced_mandatory_dependencies=cost_evidence.unpriced_mandatory_dependencies,
                cost_breakdown=cost_summary.items,
                cost_evidence=cost_evidence,
                food_metrics=food_metrics,
                waste_metrics=waste_metrics,
                sustainability_metrics=sustainability_indicators,
                constraint_result=constraint_res,
                assumptions_used=cand_assumptions,
                missing_assumptions=cand_missing,
                explanations=[cand.description],
            )
            cand_eval.objective_vector = pareto_frontier_sorter.extract_objective_vector(cand_eval)
            evaluated_candidates.append(cand_eval)

        unique_missing = list(dict.fromkeys(all_missing_assumptions))
        unique_warnings = list(dict.fromkeys(warnings))

        # 3. Assess overall budget feasibility & search completeness
        feasible_candidates = [c for c in evaluated_candidates if c.feasible]

        min_feasible_budget: Optional[Decimal] = None
        budget_deficit: Optional[Decimal] = None
        status = "COMPLETE"
        budget_feasibility = BudgetFeasibilityStatus.FEASIBLE
        minimum_budget_status = MinimumBudgetStatus.PROVEN_MINIMUM_WITHIN_DOMAIN
        infeasibility_proof: Optional[InfeasibilityProofEvidence] = None
        domain_limitation_disclosure: Optional[str] = None

        costs_available = [c.total_cost for c in evaluated_candidates if c.total_cost is not None]
        if costs_available:
            min_feasible_budget = min(costs_available)

        audit = candidate_generator.last_audit
        is_exhaustive = (
            audit is not None
            and audit.total_domain_size > 0
            and audit.generated_count == audit.total_domain_size
        )
        is_incomplete = (
            audit is not None
            and audit.total_domain_size > 0
            and audit.generated_count < audit.total_domain_size
        )

        # Calculate universal global lower bound if assumptions/fixed costs support it
        b_global_lower: Optional[Decimal] = None
        fixed_sum = sum(c.amount for c in shared_fixed_costs) if shared_fixed_costs else Decimal("0")
        if fixed_sum > Decimal("0"):
            b_global_lower = fixed_sum

        if effective_budget is not None and b_global_lower is not None and b_global_lower > effective_budget:
            budget_deficit = (b_global_lower - effective_budget).quantize(Decimal("0.01"))
            status = "INFEASIBLE_BUDGET"
            budget_feasibility = BudgetFeasibilityStatus.INFEASIBLE
            minimum_budget_status = MinimumBudgetStatus.EXHAUSTIVE_SEARCH_NO_FEASIBLE
            infeasibility_proof = InfeasibilityProofEvidence(
                proof_type=InfeasibilityProofType.UNIVERSAL_GLOBAL_LOWER_BOUND,
                budget_ceiling=effective_budget,
                proven_lower_bound=b_global_lower,
                budget_deficit=budget_deficit,
                search_completeness_ratio=f"{audit.generated_count if audit else 0}/{audit.total_domain_size if audit else 0}",
                inescapable_components=[c.item_name for c in shared_fixed_costs] if shared_fixed_costs else [],
                formal_explanation=(
                    f"Universal global lower bound of ₹{b_global_lower:,.2f} breaches budget of ₹{effective_budget:,.2f} "
                    f"by ₹{budget_deficit:,.2f}. Global budget infeasibility mathematically proven independently of search completeness."
                ),
            )
            unique_warnings.append(infeasibility_proof.formal_explanation)
        elif not feasible_candidates:
            if effective_budget is not None and min_feasible_budget is not None and min_feasible_budget > effective_budget:
                budget_deficit = min_feasible_budget - effective_budget
                if is_exhaustive:
                    status = "INFEASIBLE_BUDGET"
                    budget_feasibility = BudgetFeasibilityStatus.INFEASIBLE
                    minimum_budget_status = MinimumBudgetStatus.EXHAUSTIVE_SEARCH_NO_FEASIBLE
                    infeasibility_proof = InfeasibilityProofEvidence(
                        proof_type=InfeasibilityProofType.EXHAUSTIVE_DOMAIN_EVALUATION,
                        budget_ceiling=effective_budget,
                        proven_lower_bound=min_feasible_budget,
                        budget_deficit=budget_deficit,
                        search_completeness_ratio=f"{audit.generated_count if audit else 0}/{audit.total_domain_size if audit else 0}",
                        inescapable_components=[],
                        formal_explanation=(
                            f"Exhaustive evaluation across all {audit.total_domain_size if audit else 0} discrete combinations "
                            f"in domain Ω confirmed that no configuration can satisfy constraints within budget of ₹{effective_budget:,.2f}. "
                            f"Minimum candidate cost in domain is ₹{min_feasible_budget:,.2f} (deficit of ₹{budget_deficit:,.2f})."
                        ),
                    )
                    unique_warnings.append(infeasibility_proof.formal_explanation)
                    unique_warnings.append(
                        f"No candidate configuration is feasible within current budget of ₹{effective_budget:.2f}. "
                        f"Minimum required estimated budget is ₹{min_feasible_budget:.2f} (deficit of ₹{budget_deficit:.2f})."
                    )
                else:
                    # Incomplete search
                    status = "UNKNOWN"
                    budget_feasibility = BudgetFeasibilityStatus.UNKNOWN
                    minimum_budget_status = MinimumBudgetStatus.INCOMPLETE_SEARCH_NO_FEASIBLE
                    unique_warnings.append(
                        f"Evaluated candidates exceed budget of ₹{effective_budget:.2f}, but candidate search was incomplete "
                        f"({audit.generated_count if audit else 0}/{audit.total_domain_size if audit else 0} combinations). "
                        f"Global budget infeasibility cannot be inferred; status remains UNKNOWN."
                    )

                # Explain primary cost driver and components causing the budget problem
                if evaluated_candidates:
                    best_cand_any = min(evaluated_candidates, key=lambda c: c.total_cost if c.total_cost is not None else Decimal("Infinity"))
                    if best_cand_any.food_metrics and best_cand_any.food_metrics.estimated_cost:
                        unique_warnings.append(
                            f"Primary cost driver: Food catering service estimated at ₹{best_cand_any.food_metrics.estimated_cost:.2f} for {expected_attendees} attendees."
                        )
            else:
                # Infeasible due to mandatory constraint violations
                all_violations = []
                for c in evaluated_candidates:
                    for v in c.constraint_result.violations:
                        if v.reason not in all_violations:
                            all_violations.append(v.reason)
                if audit and audit.rejected_candidates:
                    for r in audit.rejected_candidates:
                        if r.rejection_reason not in all_violations:
                            all_violations.append(f"{r.name}: {r.rejection_reason}")

                if is_exhaustive:
                    status = "INFEASIBLE"
                    budget_feasibility = BudgetFeasibilityStatus.UNKNOWN
                    minimum_budget_status = MinimumBudgetStatus.EXHAUSTIVE_SEARCH_NO_FEASIBLE
                    if all_violations:
                        unique_warnings.append(
                            f"No candidate configuration is feasible because mandatory constraints were violated across the entire domain: {'; '.join(all_violations)}"
                        )
                else:
                    status = "UNKNOWN"
                    budget_feasibility = BudgetFeasibilityStatus.UNKNOWN
                    minimum_budget_status = MinimumBudgetStatus.INCOMPLETE_SEARCH_NO_FEASIBLE
                    if all_violations:
                        unique_warnings.append(
                            f"No feasible candidate found in generated subset, but search was incomplete ({audit.generated_count if audit else 0}/{audit.total_domain_size if audit else 0} combinations). "
                            f"Mandatory constraint feasibility remains UNKNOWN."
                        )
        else:
            # Feasible candidates exist
            best_cand = min(feasible_candidates, key=lambda c: c.total_cost if c.total_cost is not None else Decimal("Infinity"))
            min_feasible_budget = best_cand.total_cost

            has_unpriced = bool(best_cand.cost_evidence and best_cand.cost_evidence.unpriced_mandatory_dependencies)
            if has_unpriced:
                minimum_budget_status = MinimumBudgetStatus.PARTIALLY_KNOWN_UNRESOLVED
                domain_limitation_disclosure = (
                    f"Minimum budget is unresolved due to missing mandatory prices: "
                    f"{', '.join(best_cand.cost_evidence.unpriced_mandatory_dependencies)}. "
                    f"Known priced components total ₹{best_cand.cost_evidence.known_cost_subtotal:,.2f}."
                )
            elif is_exhaustive:
                # Check if all items in best candidate are verified quotes or user provided
                is_100_verified = False
                if best_cand.cost_evidence:
                    is_100_verified = (
                        best_cand.cost_evidence.estimated_point_subtotal == Decimal("0.00")
                        and best_cand.cost_evidence.verified_cost_subtotal > Decimal("0.00")
                    )

                if is_100_verified:
                    minimum_budget_status = MinimumBudgetStatus.PROVEN_MINIMUM_WITHIN_DOMAIN
                    domain_limitation_disclosure = (
                        "Minimum cost among all discrete configurations evaluated in domain Ω using confirmed "
                        "event-specific verified quotes. Proves mathematical optimality within the defined discrete "
                        "configuration domain Ω, but does not prove global market optimality across unmodeled suppliers "
                        "or alternative configurations outside Ω."
                    )
                else:
                    minimum_budget_status = MinimumBudgetStatus.ESTIMATED_MINIMUM
                    domain_limitation_disclosure = (
                        "Minimum event cost across all domain combinations under documented reference assumptions. "
                        "Does not constitute a verified real-world procurement quote."
                    )
            else:
                minimum_budget_status = MinimumBudgetStatus.BEST_KNOWN_FEASIBLE
                domain_limitation_disclosure = (
                    f"Lowest estimated cost found within the generated candidate subset "
                    f"({audit.generated_count if audit else 0}/{audit.total_domain_size if audit else 0} combinations evaluated). "
                    f"A lower-cost feasible configuration may exist in the unsearched domain."
                )

            # Assign budget feasibility of the event. If any feasible candidate has a confirmed
            # upper bound <= effective_budget, prefer the lowest-cost proven feasible candidate
            # so an unconfirmed peer alternative cannot mask confirmed feasibility on the event.
            proven_feasible_cands = [
                c for c in feasible_candidates
                if c.budget_feasibility == BudgetFeasibilityStatus.FEASIBLE
            ]
            feasibility_ref_cand = (
                min(proven_feasible_cands, key=lambda c: c.total_cost if c.total_cost is not None else Decimal("Infinity"))
                if (effective_budget is not None and proven_feasible_cands)
                else best_cand
            )
            if feasibility_ref_cand.cost_evidence:
                ref_unpriced = bool(feasibility_ref_cand.cost_evidence.unpriced_mandatory_dependencies)
                if effective_budget is not None and feasibility_ref_cand.cost_evidence.total_lower_bound > effective_budget:
                    budget_feasibility = BudgetFeasibilityStatus.INFEASIBLE
                elif ref_unpriced:
                    budget_feasibility = BudgetFeasibilityStatus.UNKNOWN
                elif (
                    effective_budget is not None
                    and feasibility_ref_cand.cost_evidence.total_upper_bound is not None
                    and feasibility_ref_cand.cost_evidence.total_upper_bound <= effective_budget
                ):
                    budget_feasibility = BudgetFeasibilityStatus.FEASIBLE
                else:
                    # Upper bound is unbounded or exceeds budget
                    budget_feasibility = BudgetFeasibilityStatus.UNKNOWN

        # 4. Rank and select final plan alternatives
        plans: List[PlanAlternative] = []
        if feasible_candidates:
            plans = plan_ranker.select_plans(
                evaluations=evaluated_candidates,
                requested_objectives=request.planning_objectives,
                budget=effective_budget,
            )
            if not plans and status == "COMPLETE":
                # Feasible candidates existed, but complete Pareto frontier was empty (e.g. unpriced dependencies)
                status = "PARTIAL"
                budget_feasibility = BudgetFeasibilityStatus.UNKNOWN
                minimum_budget_status = MinimumBudgetStatus.PARTIALLY_KNOWN_UNRESOLVED
                unique_warnings.append(
                    "Complete Pareto frontier is empty because active objectives could not be fully resolved. "
                    "Partial candidates are retained as conditional alternatives."
                )
        elif status == "COMPLETE" and unique_missing:
            status = "PARTIAL"
            budget_feasibility = BudgetFeasibilityStatus.UNKNOWN
            minimum_budget_status = MinimumBudgetStatus.PARTIALLY_KNOWN_UNRESOLVED

        best_cand_selected = min(feasible_candidates, key=lambda c: c.total_cost if c.total_cost is not None else Decimal("Infinity")) if feasible_candidates else None
        known_subtotal = best_cand_selected.cost_evidence.known_cost_subtotal if (best_cand_selected and best_cand_selected.cost_evidence) else None
        unpriced_deps_selected = best_cand_selected.cost_evidence.unpriced_mandatory_dependencies if (best_cand_selected and best_cand_selected.cost_evidence) else []
        has_unpriced_selected = bool(best_cand_selected and best_cand_selected.cost_evidence and best_cand_selected.cost_evidence.unpriced_mandatory_dependencies)

        return PlanningResponse(
            event_id=request.event_id,
            event_name=event_name,
            expected_attendees=expected_attendees,
            budget=effective_budget,
            status=status,
            min_feasible_budget=min_feasible_budget,
            known_cost_subtotal=known_subtotal,
            unpriced_mandatory_dependencies=unpriced_deps_selected,
            estimated_minimum_budget=min_feasible_budget if not has_unpriced_selected else None,
            budget_deficit=budget_deficit,
            budget_feasibility=budget_feasibility,
            minimum_budget_status=minimum_budget_status,
            infeasibility_proof=infeasibility_proof,
            domain_limitation_disclosure=domain_limitation_disclosure,
            probabilistic_budget_assessment=None,  # Explicitly None: Historical-data ETL pipeline is unavailable in Milestone 3.2.5
            plans=plans,
            all_evaluated_candidates=evaluated_candidates,
            assumptions_used=all_assumptions_used,
            missing_assumptions=unique_missing,
            applied_defaults=candidate_generator.last_audit.applied_defaults if candidate_generator.last_audit else [],
            warnings=unique_warnings,
        )


planning_pipeline = PlanningPipeline()

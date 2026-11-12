"""
Benchmark tests for Milestone 3.1 Intelligent Recommendation Engine.
Measures empirical in-memory execution latency across Small, Medium, and Large fixture profiles.
Reports p50 (median), p90, and p99 distributions over 100 warm iterations.
"""

from decimal import Decimal
import statistics
import time
from typing import Dict, List, Tuple
import pytest

from backend.app.planning.modules.food.schemas import (
    DietaryPreference,
    FoodPlanRequest,
    MealInput,
    MealType,
)
from backend.app.planning.modules.waste.schemas import (
    CalculationBasis,
    PackagingItemInput,
    PackagingItemType,
    WastePlanRequest,
)
from backend.app.planning.orchestrator.schemas import (
    PlanningModuleContext,
    PlanningObjective,
    PlanningRequest,
)
from backend.app.planning.recommendations.engine import RecommendationCoordinator
from backend.app.planning.recommendations.schemas import (
    AuditRequest,
    SuggestionRequest,
)


def build_small_fixture() -> PlanningRequest:
    """Small Event: 50 attendees, 1 day, 1 meal (Lunch), 2 packaging items."""
    return PlanningRequest(
        event_id=1,
        budget=Decimal("25000.00"),
        planning_objectives=[PlanningObjective.BALANCED],
        module_context=PlanningModuleContext(
            food=FoodPlanRequest(
                event_id=1,
                default_dietary_preference=DietaryPreference.MIXED,
                vegetarian_ratio=Decimal("0.70"),
                meals=[
                    MealInput(
                        meal_type=MealType.LUNCH,
                        name="Lunch Course",
                        day=1,
                        attendee_count=50,
                        user_participation_rate=Decimal("1.00"),
                    )
                ],
            ),
            waste=WastePlanRequest(
                event_id=1,
                attendee_count=50,
                packaging_items=[
                    PackagingItemInput(
                        item_type=PackagingItemType.PLATE,
                        calculation_basis=CalculationBasis.PER_PERSON,
                        user_reusable_quantity=Decimal("0"),
                        user_single_use_quantity=Decimal("50"),
                    ),
                    PackagingItemInput(
                        item_type=PackagingItemType.CUP,
                        calculation_basis=CalculationBasis.PER_PERSON,
                        user_reusable_quantity=Decimal("0"),
                        user_single_use_quantity=Decimal("50"),
                    ),
                ],
                plastic_items=[],
                other_waste_items=[],
            ),
        ),
    )


def build_medium_fixture() -> PlanningRequest:
    """Medium Event: 200 attendees, 1 day, 3 meals, 6 packaging items."""
    return PlanningRequest(
        event_id=2,
        budget=Decimal("120000.00"),
        planning_objectives=[PlanningObjective.BALANCED, PlanningObjective.BUDGET_FOCUSED],
        module_context=PlanningModuleContext(
            food=FoodPlanRequest(
                event_id=2,
                default_dietary_preference=DietaryPreference.MIXED,
                vegetarian_ratio=Decimal("0.70"),
                meals=[
                    MealInput(meal_type=MealType.BREAKFAST, name="Breakfast", day=1, attendee_count=200, user_participation_rate=Decimal("1.00")),
                    MealInput(meal_type=MealType.LUNCH, name="Buffet Lunch", day=1, attendee_count=200, user_participation_rate=Decimal("1.00")),
                    MealInput(meal_type=MealType.HIGH_TEA, name="High Tea", day=1, attendee_count=200, user_participation_rate=Decimal("1.00")),
                ],
            ),
            waste=WastePlanRequest(
                event_id=2,
                attendee_count=200,
                packaging_items=[
                    PackagingItemInput(item_type=PackagingItemType.PLATE, calculation_basis=CalculationBasis.PER_PERSON),
                    PackagingItemInput(item_type=PackagingItemType.CUP, calculation_basis=CalculationBasis.PER_PERSON),
                    PackagingItemInput(item_type=PackagingItemType.SPOON, calculation_basis=CalculationBasis.PER_PERSON),
                    PackagingItemInput(item_type=PackagingItemType.FORK, calculation_basis=CalculationBasis.PER_PERSON),
                    PackagingItemInput(item_type=PackagingItemType.GLASS, calculation_basis=CalculationBasis.PER_PERSON),
                    PackagingItemInput(item_type=PackagingItemType.OTHER, custom_name="Napkin", calculation_basis=CalculationBasis.PER_PERSON),
                ],
                plastic_items=[],
                other_waste_items=[],
            ),
        ),
    )


def build_large_fixture() -> PlanningRequest:
    """Large Event: 1,000 attendees, 3 days, 9 meals, 15 packaging items."""
    meals = []
    for d in range(1, 4):
        meals.append(MealInput(meal_type=MealType.BREAKFAST, name=f"Day {d} Breakfast", day=d, attendee_count=1000, user_participation_rate=Decimal("1.00")))
        meals.append(MealInput(meal_type=MealType.LUNCH, name=f"Day {d} Lunch", day=d, attendee_count=1000, user_participation_rate=Decimal("1.00")))
        meals.append(MealInput(meal_type=MealType.HIGH_TEA, name=f"Day {d} High Tea", day=d, attendee_count=1000, user_participation_rate=Decimal("1.00")))

    packaging = []
    types = [PackagingItemType.PLATE, PackagingItemType.CUP, PackagingItemType.SPOON, PackagingItemType.FORK, PackagingItemType.GLASS]
    for d in range(1, 4):
        for ptype in types:
            packaging.append(PackagingItemInput(item_type=ptype, custom_name=f"Day {d} {ptype.value}", calculation_basis=CalculationBasis.PER_PERSON))

    return PlanningRequest(
        event_id=3,
        budget=Decimal("750000.00"),
        planning_objectives=[
            PlanningObjective.BUDGET_FOCUSED,
            PlanningObjective.BALANCED,
            PlanningObjective.SUSTAINABILITY_FOCUSED,
        ],
        module_context=PlanningModuleContext(
            food=FoodPlanRequest(
                event_id=3,
                default_dietary_preference=DietaryPreference.MIXED,
                vegetarian_ratio=Decimal("0.70"),
                meals=meals,
            ),
            waste=WastePlanRequest(
                event_id=3,
                attendee_count=1000,
                packaging_items=packaging,
                plastic_items=[],
                other_waste_items=[],
            ),
        ),
    )


def run_latency_benchmark(func, iterations: int = 100, warmup: int = 10) -> Tuple[float, float, float]:
    """Runs a benchmark measuring p50, p90, and p99 latencies in milliseconds."""
    for _ in range(warmup):
        func()

    durations_ms: List[float] = []
    for _ in range(iterations):
        t0 = time.perf_counter_ns()
        func()
        t1 = time.perf_counter_ns()
        durations_ms.append((t1 - t0) / 1_000_000.0)

    durations_ms.sort()
    p50 = statistics.median(durations_ms)
    p90 = durations_ms[int(iterations * 0.90)]
    p99 = durations_ms[int(iterations * 0.99)]
    return p50, p90, p99


def test_small_fixture_benchmark():
    small = build_small_fixture()
    sugg_req = SuggestionRequest(
        event_id=1,
        current_step="FOOD",
        module_context=small.module_context,
    )
    p50_sugg, p90_sugg, p99_sugg = run_latency_benchmark(lambda: RecommendationCoordinator.get_suggestions(sugg_req))

    audit_req = AuditRequest(event_id=1, planning_request=small)
    p50_audit, p90_audit, p99_audit = run_latency_benchmark(lambda: RecommendationCoordinator.get_audit(audit_req))

    print(f"\n[BENCHMARK] Small Profile - Suggestions: p50={p50_sugg:.3f}ms, p90={p90_sugg:.3f}ms, p99={p99_sugg:.3f}ms")
    print(f"[BENCHMARK] Small Profile - Audit:       p50={p50_audit:.3f}ms, p90={p90_audit:.3f}ms, p99={p99_audit:.3f}ms")

    assert p50_sugg < 20.0  # Generous sanity upper bound
    assert p50_audit < 50.0


def test_medium_fixture_benchmark():
    medium = build_medium_fixture()
    sugg_req = SuggestionRequest(
        event_id=2,
        current_step="FOOD",
        module_context=medium.module_context,
    )
    p50_sugg, p90_sugg, p99_sugg = run_latency_benchmark(lambda: RecommendationCoordinator.get_suggestions(sugg_req))

    audit_req = AuditRequest(event_id=2, planning_request=medium)
    p50_audit, p90_audit, p99_audit = run_latency_benchmark(lambda: RecommendationCoordinator.get_audit(audit_req))

    print(f"\n[BENCHMARK] Medium Profile - Suggestions: p50={p50_sugg:.3f}ms, p90={p90_sugg:.3f}ms, p99={p90_sugg:.3f}ms")
    print(f"[BENCHMARK] Medium Profile - Audit:       p50={p50_audit:.3f}ms, p90={p90_audit:.3f}ms, p99={p90_audit:.3f}ms")

    assert p50_sugg < 30.0
    assert p50_audit < 75.0


def test_large_fixture_benchmark():
    large = build_large_fixture()
    sugg_req = SuggestionRequest(
        event_id=3,
        current_step="FOOD",
        module_context=large.module_context,
    )
    p50_sugg, p90_sugg, p99_sugg = run_latency_benchmark(lambda: RecommendationCoordinator.get_suggestions(sugg_req))

    audit_req = AuditRequest(event_id=3, planning_request=large)
    p50_audit, p90_audit, p99_audit = run_latency_benchmark(lambda: RecommendationCoordinator.get_audit(audit_req))

    print(f"\n[BENCHMARK] Large Profile - Suggestions: p50={p50_sugg:.3f}ms, p90={p90_sugg:.3f}ms, p99={p90_sugg:.3f}ms")
    print(f"[BENCHMARK] Large Profile - Audit:       p50={p50_audit:.3f}ms, p90={p90_audit:.3f}ms, p99={p90_audit:.3f}ms")

    assert p50_sugg < 50.0
    assert p50_audit < 100.0


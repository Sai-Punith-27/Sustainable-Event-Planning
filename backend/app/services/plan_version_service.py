"""
Plan Version Service for Phase 4.1.3.3.
Coordinates plan persistence, working configurations, immutable version snapshots,
submission workflows, and faculty/administrator review decisions.

Enforces:
1. Multi-tenant institutional boundaries and canonical row locking.
2. Sequential deterministic version numbering (COALESCE(MAX(version_number), 0) + 1).
3. Frozen immutable JSONB snapshots (snapshot_data).
4. Composite plan integrity between event_configurations and plan_versions.
5. Invocation of PostgreSQL SECURITY DEFINER functions for review decisions.
6. Append-only transactional audit logging for plan transitions.
"""

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json
import logging
from typing import Any, Dict, List, Optional, Tuple, Union
from pydantic import ValidationError
from sqlalchemy import desc, func, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from backend.app.core.db_safety import require_postgresql_governance
from backend.app.core.error_sanitizer import sanitize_db_error
from backend.app.models.audit import EventAuditLog
from backend.app.models.budget import Budget
from backend.app.models.collaboration import EventCollaborator, EventReviewer
from backend.app.models.constraint import Constraint
from backend.app.models.cost import CostItem
from backend.app.models.event import Event
from backend.app.models.institution import Institution
from backend.app.models.membership import InstitutionMembership
from backend.app.models.plan_version import EventConfiguration, PlanVersion
from backend.app.models.user import User
from backend.app.planning.constraint_engine.evaluator import constraint_evaluator
from backend.app.planning.cost_engine.calculator import cost_calculator
from backend.app.planning.modules.food.schemas import FoodPlanRequest
from backend.app.planning.modules.waste.schemas import WastePlanRequest
from backend.app.planning.orchestrator.schemas import (
    BudgetFeasibilityStatus,
    PlanningModuleContext,
    PlanningObjective,
    PlanningRequest,
)
from backend.app.services.budget_service import BudgetService
from backend.app.services.cost_service import CostService
from backend.app.services.event_service import EventService
from backend.app.services.planning_service import PlanningService
from backend.app.schemas.constraint import ConstraintBase, ConstraintType
from backend.app.schemas.plan_version import (
    AdminOverrideRequest,
    EventConfigurationBase,
    EventConfigurationUpdate,
    PlanApproveRequest,
    PlanChangesRequest,
    PlanSubmitRequest,
    PlanVersionCreate,
)

logger = logging.getLogger(__name__)


class PlanFeasibilityError(ValueError):
    """
    Structured exception raised when server-side plan feasibility validation
    blocks submission (budget violation, constraint violation, UNKNOWN feasibility
    with an event budget, or malformed/inconsistent planning data).
    """

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "PLAN_FEASIBILITY_VALIDATION_FAILED",
        budget_feasibility: Optional[str] = None,
        budget_ceiling: Optional[Decimal] = None,
        estimated_cost: Optional[Decimal] = None,
        budget_deficit: Optional[Decimal] = None,
        violations: Optional[List[str]] = None,
        unpriced_mandatory_dependencies: Optional[List[str]] = None,
        unresolved_cost_items: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.error_code = error_code
        self.budget_feasibility = budget_feasibility
        self.budget_ceiling = (
            float(round(budget_ceiling, 2)) if budget_ceiling is not None else None
        )
        self.estimated_cost = (
            float(round(estimated_cost, 2)) if estimated_cost is not None else None
        )
        self.budget_deficit = (
            float(round(budget_deficit, 2)) if budget_deficit is not None else None
        )
        self.violations = list(violations or [])
        self.unpriced_mandatory_dependencies = list(unpriced_mandatory_dependencies or [])
        self.unresolved_cost_items = list(unresolved_cost_items or [])

    def to_detail(self) -> Dict[str, Any]:
        return {
            "error_code": self.error_code,
            "message": self.message,
            "budget_feasibility": self.budget_feasibility,
            "budget_ceiling": self.budget_ceiling,
            "estimated_cost": self.estimated_cost,
            "budget_deficit": self.budget_deficit,
            "violations": self.violations,
            "unpriced_mandatory_dependencies": self.unpriced_mandatory_dependencies,
            "unresolved_cost_items": self.unresolved_cost_items,
        }


class PlanVersionService:
    """Service layer managing Event Configurations, Plan Versions, and Review workflows."""

    @staticmethod
    def _unknown_budget_message(
        estimated_cost: Optional[Decimal] = None,
        budget_ceiling: Optional[Decimal] = None,
    ) -> str:
        if (
            estimated_cost is not None
            and budget_ceiling is not None
            and estimated_cost <= budget_ceiling
        ):
            return (
                "Budget feasibility cannot yet be verified. Your estimated plan cost is below the "
                "configured event budget, but some selected items have unconfirmed prices."
            )
        return (
            "Budget feasibility cannot yet be verified because one or more selected items have "
            "unconfirmed prices or missing cost bounds."
        )

    @staticmethod
    def _format_unresolved_violations(unresolved_items: List[Dict[str, Any]]) -> List[str]:
        if not unresolved_items:
            return [
                "One or more selected items rely on unconfirmed reference prices or missing costs and cannot yet be bounded within the event budget."
            ]
        messages: List[str] = []
        for item in unresolved_items:
            name = item.get("item_name") or "Unspecified expense"
            est = item.get("estimated_cost")
            cost_str = f"₹{est:,.2f}" if est is not None else "Price missing"
            status_lbl = item.get("confirmation_status") or "Unconfirmed price"
            issue = item.get("issue") or "This price has not been confirmed by the organizer."
            action = item.get("recommended_action") or "Confirm this price before submitting."
            messages.append(f"{name} ({cost_str} — {status_lbl}): {issue} {action}")
        return messages

    @staticmethod
    def _parse_decimal_strict(value: Any, field_name: str) -> Decimal:
        """Strictly parse a non-negative finite numeric value into Decimal."""
        if isinstance(value, bool) or value is None:
            raise PlanFeasibilityError(
                f"Invalid numeric value for '{field_name}'.",
                error_code="INVALID_PLAN_DATA",
                violations=[f"Field '{field_name}' must be a non-negative number."],
            )
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                raise PlanFeasibilityError(
                    f"Empty numeric string for '{field_name}'.",
                    error_code="INVALID_PLAN_DATA",
                    violations=[f"Field '{field_name}' cannot be empty."],
                )
            raw = stripped
        elif isinstance(value, (int, float, Decimal)):
            raw = str(value)
        else:
            raise PlanFeasibilityError(
                f"Unsupported type for '{field_name}'.",
                error_code="INVALID_PLAN_DATA",
                violations=[f"Field '{field_name}' must be numeric."],
            )

        try:
            dec = Decimal(raw)
        except (InvalidOperation, ValueError):
            raise PlanFeasibilityError(
                f"Invalid number '{value}' for '{field_name}'.",
                error_code="INVALID_PLAN_DATA",
                violations=[f"Field '{field_name}' must be a valid decimal number."],
            )

        if not dec.is_finite() or dec < Decimal("0"):
            raise PlanFeasibilityError(
                f"Field '{field_name}' must be a finite non-negative number.",
                error_code="INVALID_PLAN_DATA",
                violations=[f"Field '{field_name}' cannot be negative or non-finite."],
            )
        return dec

    @classmethod
    def _parse_decimal_optional_ui(cls, value: Any, field_name: str) -> Optional[Decimal]:
        """Parse an optional UI numeric field where None or blank string means omitted."""
        if value is None:
            return None
        if isinstance(value, str) and value.strip() == "":
            return None
        return cls._parse_decimal_strict(value, field_name)

    @staticmethod
    def _validate_event_id_match(value: Any, expected_event_id: int, field_name: str) -> None:
        if value is None:
            return
        if isinstance(value, bool) or not isinstance(value, int) or value != expected_event_id:
            raise PlanFeasibilityError(
                f"Inconsistent event_id in '{field_name}': expected {expected_event_id}.",
                error_code="INVALID_PLAN_DATA",
                violations=[f"'{field_name}' does not match target event_id={expected_event_id}."],
            )

    @staticmethod
    def _normalize_budget_feasibility_value(raw_status: Any, field_name: str) -> str:
        if isinstance(raw_status, BudgetFeasibilityStatus):
            return raw_status.value
        if isinstance(raw_status, str):
            normalized = raw_status.strip().upper()
            if normalized in {"FEASIBLE", "INFEASIBLE", "UNKNOWN"}:
                return normalized
        raise PlanFeasibilityError(
            f"Invalid budget_feasibility status in '{field_name}'.",
            error_code="INVALID_PLAN_DATA",
            violations=[f"'{field_name}' must be FEASIBLE, INFEASIBLE, or UNKNOWN."],
        )

    @classmethod
    def _normalize_food_config(cls, raw_food: Any, event_id: int) -> FoodPlanRequest:
        if not isinstance(raw_food, dict):
            raise PlanFeasibilityError(
                "Malformed food_config payload; expected an object.",
                error_code="INVALID_PLAN_DATA",
                violations=["food_config must be a JSON object."],
            )
        cls._validate_event_id_match(raw_food.get("event_id"), event_id, "food_config.event_id")

        meals = raw_food.get("meals", [])
        if meals is None:
            meals = []
        if not isinstance(meals, list):
            raise PlanFeasibilityError(
                "Malformed food_config.meals; expected a list.",
                error_code="INVALID_PLAN_DATA",
                violations=["food_config.meals must be a list."],
            )

        clean: Dict[str, Any] = {
            "event_id": event_id,
            "meals": meals,
            "default_dietary_preference": raw_food.get("default_dietary_preference") or "MIXED",
        }

        veg_ratio = cls._parse_decimal_optional_ui(
            raw_food.get("vegetarian_ratio"), "food_config.vegetarian_ratio"
        )
        if veg_ratio is not None:
            if veg_ratio > Decimal("1"):
                raise PlanFeasibilityError(
                    "food_config.vegetarian_ratio must be between 0 and 1.",
                    error_code="INVALID_PLAN_DATA",
                    violations=["food_config.vegetarian_ratio cannot exceed 1.0."],
                )
            if clean["default_dietary_preference"] == "MIXED" or "budgetMode" not in raw_food:
                clean["vegetarian_ratio"] = veg_ratio

        food_budget_val = cls._parse_decimal_optional_ui(
            raw_food.get("food_budget"), "food_config.food_budget"
        )
        budget_mode = raw_food.get("budgetMode")
        if budget_mode is None or budget_mode == "ENTER":
            if food_budget_val is not None:
                clean["food_budget"] = food_budget_val

        unit_cost_val = cls._parse_decimal_optional_ui(
            raw_food.get("known_unit_cost"), "food_config.known_unit_cost"
        )
        total_cost_val = cls._parse_decimal_optional_ui(
            raw_food.get("known_total_cost"), "food_config.known_total_cost"
        )
        cost_approach = raw_food.get("costApproach")
        if cost_approach is not None:
            if cost_approach == "UNIT" and unit_cost_val is not None and unit_cost_val > Decimal("0"):
                clean["known_unit_cost"] = unit_cost_val
                if raw_food.get("cost_pricing_unit"):
                    clean["cost_pricing_unit"] = raw_food.get("cost_pricing_unit")
            elif cost_approach == "TOTAL" and total_cost_val is not None and total_cost_val > Decimal("0"):
                clean["known_total_cost"] = total_cost_val
        else:
            if unit_cost_val is not None:
                clean["known_unit_cost"] = unit_cost_val
            if total_cost_val is not None:
                clean["known_total_cost"] = total_cost_val
            if raw_food.get("cost_pricing_unit"):
                clean["cost_pricing_unit"] = raw_food.get("cost_pricing_unit")

        try:
            return FoodPlanRequest(**clean)
        except ValidationError as exc:
            raise PlanFeasibilityError(
                f"Invalid food planning configuration: {exc.errors()[0]['msg'] if exc.errors() else str(exc)}",
                error_code="INVALID_PLAN_DATA",
                violations=[str(err.get("msg", err)) for err in exc.errors()],
            )

    @classmethod
    def _normalize_waste_config(
        cls,
        raw_waste: Any,
        event_id: int,
        food_req: Optional[FoodPlanRequest] = None,
    ) -> WastePlanRequest:
        if not isinstance(raw_waste, dict):
            raise PlanFeasibilityError(
                "Malformed waste_config payload; expected an object.",
                error_code="INVALID_PLAN_DATA",
                violations=["waste_config must be a JSON object."],
            )
        cls._validate_event_id_match(raw_waste.get("event_id"), event_id, "waste_config.event_id")

        for list_field in ("packaging_items", "plastic_items", "other_waste_items"):
            val = raw_waste.get(list_field)
            if val is not None and not isinstance(val, list):
                raise PlanFeasibilityError(
                    f"Malformed waste_config.{list_field}; expected a list.",
                    error_code="INVALID_PLAN_DATA",
                    violations=[f"waste_config.{list_field} must be a list."],
                )

        clean: Dict[str, Any] = {
            "event_id": event_id,
            "packaging_items": raw_waste.get("packaging_items") or [],
            "plastic_items": raw_waste.get("plastic_items") or [],
            "other_waste_items": raw_waste.get("other_waste_items") or [],
        }

        if raw_waste.get("attendee_count") is not None:
            clean["attendee_count"] = raw_waste.get("attendee_count")
        if raw_waste.get("meals_count") is not None:
            clean["meals_count"] = raw_waste.get("meals_count")

        if "food_waste" in raw_waste and raw_waste.get("food_waste") is not None:
            fw = raw_waste["food_waste"]
            if not isinstance(fw, dict):
                raise PlanFeasibilityError(
                    "Malformed waste_config.food_waste; expected an object.",
                    error_code="INVALID_PLAN_DATA",
                    violations=["waste_config.food_waste must be an object."],
                )
            clean["food_waste"] = fw
        elif "include_food_waste" in raw_waste:
            include_fw = raw_waste.get("include_food_waste")
            if not isinstance(include_fw, bool):
                raise PlanFeasibilityError(
                    "Invalid waste_config.include_food_waste flag.",
                    error_code="INVALID_PLAN_DATA",
                    violations=["waste_config.include_food_waste must be boolean."],
                )
            override_val = cls._parse_decimal_optional_ui(
                raw_waste.get("food_waste_override_servings"),
                "waste_config.food_waste_override_servings",
            )
            if include_fw and (food_req is not None or (override_val is not None and override_val > Decimal("0"))):
                fw_payload: Dict[str, Any] = {}
                if food_req is not None:
                    fw_payload["food_plan_request"] = food_req.model_dump(mode="json")
                if override_val is not None and override_val > Decimal("0"):
                    fw_payload["user_override_servings"] = override_val
                clean["food_waste"] = fw_payload

        try:
            return WastePlanRequest(**clean)
        except ValidationError as exc:
            raise PlanFeasibilityError(
                f"Invalid waste planning configuration: {exc.errors()[0]['msg'] if exc.errors() else str(exc)}",
                error_code="INVALID_PLAN_DATA",
                violations=[str(err.get("msg", err)) for err in exc.errors()],
            )

    @classmethod
    def _validate_submission_feasibility(
        cls,
        db: Session,
        event: Event,
        submit_req: PlanSubmitRequest,
    ) -> None:
        """
        Server-side authoritative Phase 3.2 plan feasibility validation.
        Applies uniformly to all submitting roles (organizers, editors, admins).
        """
        snapshot = submit_req.snapshot_data
        config_payload = submit_req.configuration_payload

        # 1. Load authoritative DB state (NEVER trust client-supplied budget/feasibility)
        budget_row = event.budget
        if budget_row is None:
            budget_row = db.query(Budget).filter(Budget.event_id == event.id).first()
        authoritative_budget: Optional[Decimal] = (
            Decimal(str(budget_row.total_budget))
            if budget_row is not None and budget_row.total_budget is not None
            else None
        )

        db_constraints_orm = db.query(Constraint).filter(Constraint.event_id == event.id).all()
        db_constraints: List[ConstraintBase] = []
        for c in db_constraints_orm:
            try:
                ctype = ConstraintType(c.constraint_type)
            except ValueError as exc:
                raise PlanFeasibilityError(
                    f"Unsupported constraint type '{c.constraint_type}' on event {event.id}.",
                    error_code="INVALID_PLAN_DATA",
                    budget_ceiling=authoritative_budget,
                    violations=[str(exc)],
                )
            db_constraints.append(
                ConstraintBase(
                    category=c.category,
                    description=c.description,
                    constraint_type=ctype,
                    value=c.value,
                )
            )

        db_cost_items = db.query(CostItem).filter(CostItem.event_id == event.id).all()

        # 2. Structural & consistency validation of snapshot & configuration payloads
        cls._validate_event_id_match(snapshot.get("event_id"), event.id, "snapshot_data.event_id")
        if config_payload is not None:
            if not isinstance(config_payload, dict):
                raise PlanFeasibilityError(
                    "configuration_payload must be a JSON object.",
                    error_code="INVALID_PLAN_DATA",
                    budget_ceiling=authoritative_budget,
                    violations=["configuration_payload must be a dictionary."],
                )
            cls._validate_event_id_match(
                config_payload.get("event_id"), event.id, "configuration_payload.event_id"
            )

        # Validate client budget shape if provided (must still NEVER override authoritative_budget)
        if "budget" in snapshot and snapshot["budget"] is not None:
            raw_budget = snapshot["budget"]
            if isinstance(raw_budget, dict):
                cls._validate_event_id_match(
                    raw_budget.get("event_id"), event.id, "snapshot_data.budget.event_id"
                )
                if raw_budget.get("total_budget") is not None:
                    cls._parse_decimal_strict(
                        raw_budget.get("total_budget"), "snapshot_data.budget.total_budget"
                    )
            else:
                cls._parse_decimal_strict(raw_budget, "snapshot_data.budget")

        claimed_unknown_sources: List[str] = []
        snapshot_unpriced: List[str] = []
        snapshot_cost_items: List[Any] = []
        snapshot_estimated_cost: Optional[Decimal] = None

        collected_costs: List[Decimal] = []
        for key in ("total_estimated_cost", "estimated_cost", "total_cost", "known_cost_subtotal"):
            if key in snapshot and snapshot[key] is not None:
                parsed_val = cls._parse_decimal_strict(snapshot[key], f"snapshot_data.{key}")
                collected_costs.append(parsed_val)
                if snapshot_estimated_cost is None and key in ("total_estimated_cost", "estimated_cost", "total_cost"):
                    snapshot_estimated_cost = parsed_val

        if "feasible" in snapshot and snapshot["feasible"] is not None:
            if not isinstance(snapshot["feasible"], bool):
                raise PlanFeasibilityError(
                    "snapshot_data.feasible must be a boolean.",
                    error_code="INVALID_PLAN_DATA",
                    budget_ceiling=authoritative_budget,
                    violations=["Submitted feasibility flag must be true or false."],
                )
            if not snapshot["feasible"]:
                raise PlanFeasibilityError(
                    "Cannot submit an infeasible plan snapshot.",
                    error_code="PLAN_INFEASIBLE",
                    budget_feasibility="INFEASIBLE",
                    budget_ceiling=authoritative_budget,
                    violations=["The selected plan failed feasibility validation."],
                )

        if "budget_feasibility" in snapshot and snapshot["budget_feasibility"] is not None:
            snap_bf = cls._normalize_budget_feasibility_value(
                snapshot["budget_feasibility"], "snapshot_data.budget_feasibility"
            )
            if snap_bf == "INFEASIBLE":
                raise PlanFeasibilityError(
                    "The plan's estimated cost exceeds the configured event budget.",
                    error_code="BUDGET_INFEASIBLE",
                    budget_feasibility="INFEASIBLE",
                    budget_ceiling=authoritative_budget,
                    estimated_cost=snapshot_estimated_cost,
                    violations=["The plan's estimated cost exceeds the configured event budget."],
                )
            if snap_bf == "UNKNOWN" and authoritative_budget is not None:
                claimed_unknown_sources.append("snapshot")

        if "unpriced_mandatory_dependencies" in snapshot and snapshot["unpriced_mandatory_dependencies"] is not None:
            snap_unpriced = snapshot["unpriced_mandatory_dependencies"]
            if not isinstance(snap_unpriced, list):
                raise PlanFeasibilityError(
                    "snapshot_data.unpriced_mandatory_dependencies must be a list.",
                    error_code="INVALID_PLAN_DATA",
                    budget_ceiling=authoritative_budget,
                    violations=["Unpriced dependencies list is malformed."],
                )
            if snap_unpriced and authoritative_budget is not None:
                snapshot_unpriced.extend(str(x) for x in snap_unpriced)
                claimed_unknown_sources.append("snapshot_unpriced")

        selected_plan = snapshot.get("selected_plan")
        selected_objective: Optional[PlanningObjective] = None
        submitted_food_metrics: Optional[Dict[str, Any]] = None
        submitted_waste_metrics: Optional[Dict[str, Any]] = None

        if selected_plan is not None:
            if not isinstance(selected_plan, dict):
                raise PlanFeasibilityError(
                    "snapshot_data.selected_plan must be a JSON object.",
                    error_code="INVALID_PLAN_DATA",
                    budget_ceiling=authoritative_budget,
                    violations=["Selected plan payload must be an object."],
                )
            if "planning_objective" in selected_plan and selected_plan["planning_objective"] is not None:
                try:
                    selected_objective = PlanningObjective(selected_plan["planning_objective"])
                except ValueError:
                    raise PlanFeasibilityError(
                        f"Invalid planning_objective '{selected_plan['planning_objective']}'.",
                        error_code="INVALID_PLAN_DATA",
                        budget_ceiling=authoritative_budget,
                        violations=["Planning objective value is invalid."],
                    )
            for key in ("estimated_cost", "total_cost", "known_cost_subtotal"):
                if key in selected_plan and selected_plan[key] is not None:
                    parsed_sel = cls._parse_decimal_strict(selected_plan[key], f"selected_plan.{key}")
                    collected_costs.append(parsed_sel)
                    if snapshot_estimated_cost is None and key in ("estimated_cost", "total_cost"):
                        snapshot_estimated_cost = parsed_sel
            if isinstance(selected_plan.get("cost_breakdown"), list):
                snapshot_cost_items.extend(selected_plan["cost_breakdown"])
            if "feasible" in selected_plan and selected_plan["feasible"] is not None:
                if not isinstance(selected_plan["feasible"], bool):
                    raise PlanFeasibilityError(
                        "selected_plan.feasible must be a boolean.",
                        error_code="INVALID_PLAN_DATA",
                        budget_ceiling=authoritative_budget,
                        violations=["Plan feasibility indicator must be true or false."],
                    )
                if not selected_plan["feasible"]:
                    raise PlanFeasibilityError(
                        "The selected plan does not satisfy all event constraints and cannot be submitted.",
                        error_code="PLAN_INFEASIBLE",
                        budget_feasibility="INFEASIBLE",
                        budget_ceiling=authoritative_budget,
                        estimated_cost=snapshot_estimated_cost,
                        violations=["Selected plan failed constraint validation."],
                    )
            if "budget_feasibility" in selected_plan and selected_plan["budget_feasibility"] is not None:
                sel_bf = cls._normalize_budget_feasibility_value(
                    selected_plan["budget_feasibility"], "selected_plan.budget_feasibility"
                )
                if sel_bf == "INFEASIBLE":
                    deficit_val = (
                        (snapshot_estimated_cost - authoritative_budget)
                        if (snapshot_estimated_cost is not None and authoritative_budget is not None and snapshot_estimated_cost > authoritative_budget)
                        else None
                    )
                    raise PlanFeasibilityError(
                        "The selected plan's estimated cost exceeds the configured event budget.",
                        error_code="BUDGET_INFEASIBLE",
                        budget_feasibility="INFEASIBLE",
                        budget_ceiling=authoritative_budget,
                        estimated_cost=snapshot_estimated_cost,
                        budget_deficit=deficit_val,
                        violations=[
                            f"Estimated plan cost ₹{snapshot_estimated_cost:,.2f} exceeds configured budget ₹{authoritative_budget:,.2f} by ₹{deficit_val:,.2f}."
                            if deficit_val is not None
                            else "The selected plan's cost exceeds the configured event budget."
                        ],
                    )
                if sel_bf == "UNKNOWN" and authoritative_budget is not None:
                    claimed_unknown_sources.append("selected_plan")
            if (
                "unpriced_mandatory_dependencies" in selected_plan
                and selected_plan["unpriced_mandatory_dependencies"] is not None
            ):
                sel_unpriced = selected_plan["unpriced_mandatory_dependencies"]
                if not isinstance(sel_unpriced, list):
                    raise PlanFeasibilityError(
                        "selected_plan.unpriced_mandatory_dependencies must be a list.",
                        error_code="INVALID_PLAN_DATA",
                        budget_ceiling=authoritative_budget,
                        violations=["Unpriced dependencies list is malformed."],
                    )
                if sel_unpriced and authoritative_budget is not None:
                    snapshot_unpriced.extend(str(x) for x in sel_unpriced)
                    claimed_unknown_sources.append("selected_plan_unpriced")
            if "constraint_result" in selected_plan and selected_plan["constraint_result"] is not None:
                cr = selected_plan["constraint_result"]
                if not isinstance(cr, dict):
                    raise PlanFeasibilityError(
                        "selected_plan.constraint_result must be an object.",
                        error_code="INVALID_PLAN_DATA",
                        budget_ceiling=authoritative_budget,
                        violations=["selected_plan.constraint_result must be a dictionary."],
                    )
                if cr.get("feasible") is False:
                    raw_viols = cr.get("violations") or []
                    viol_msgs = [
                        v.get("reason") or v.get("description") or str(v)
                        if isinstance(v, dict)
                        else str(v)
                        for v in raw_viols
                    ] or ["Selected plan failed constraint validation."]
                    raise PlanFeasibilityError(
                        "Selected plan violates hard constraints.",
                        error_code="CONSTRAINT_VIOLATION",
                        budget_feasibility=selected_plan.get("budget_feasibility"),
                        budget_ceiling=authoritative_budget,
                        violations=viol_msgs,
                    )
            if selected_plan.get("food_metrics") is not None:
                if not isinstance(selected_plan["food_metrics"], dict):
                    raise PlanFeasibilityError(
                        "selected_plan.food_metrics must be an object.",
                        error_code="INVALID_PLAN_DATA",
                        budget_ceiling=authoritative_budget,
                        violations=["selected_plan.food_metrics must be a dictionary."],
                    )
                submitted_food_metrics = selected_plan["food_metrics"]
            if selected_plan.get("waste_metrics") is not None:
                if not isinstance(selected_plan["waste_metrics"], dict):
                    raise PlanFeasibilityError(
                        "selected_plan.waste_metrics must be an object.",
                        error_code="INVALID_PLAN_DATA",
                        budget_ceiling=authoritative_budget,
                        violations=["selected_plan.waste_metrics must be a dictionary."],
                    )
                submitted_waste_metrics = selected_plan["waste_metrics"]

        complete_plan = snapshot.get("complete_plan")
        if complete_plan is not None:
            if not isinstance(complete_plan, dict):
                raise PlanFeasibilityError(
                    "snapshot_data.complete_plan must be a JSON object.",
                    error_code="INVALID_PLAN_DATA",
                    budget_ceiling=authoritative_budget,
                    violations=["complete_plan must be a valid object."],
                )
            cls._validate_event_id_match(
                complete_plan.get("event_id"), event.id, "complete_plan.event_id"
            )
            if complete_plan.get("status") == "INFEASIBLE_BUDGET":
                raise PlanFeasibilityError(
                    "The complete plan exceeds the configured event budget and cannot be submitted.",
                    error_code="BUDGET_INFEASIBLE",
                    budget_feasibility="INFEASIBLE",
                    budget_ceiling=authoritative_budget,
                    violations=["Estimated plan cost exceeds the configured event budget."],
                )
            if complete_plan.get("budget_feasibility") is not None:
                cp_bf = cls._normalize_budget_feasibility_value(
                    complete_plan["budget_feasibility"], "complete_plan.budget_feasibility"
                )
                if cp_bf == "INFEASIBLE":
                    raise PlanFeasibilityError(
                        "The complete plan exceeds the configured event budget and cannot be submitted.",
                        error_code="BUDGET_INFEASIBLE",
                        budget_feasibility="INFEASIBLE",
                        budget_ceiling=authoritative_budget,
                        violations=["Estimated plan cost exceeds the configured event budget."],
                    )
                if cp_bf == "UNKNOWN" and authoritative_budget is not None:
                    claimed_unknown_sources.append("complete_plan")
            budget_summary = complete_plan.get("budget_summary")
            if isinstance(budget_summary, dict) and budget_summary.get("total_estimated_cost") is not None:
                collected_costs.append(
                    cls._parse_decimal_strict(
                        budget_summary.get("total_estimated_cost"),
                        "complete_plan.budget_summary.total_estimated_cost",
                    )
                )

        # 3. Validate module configs if present (either in snapshot or configuration_payload)
        raw_module_ctx = snapshot.get("module_context")
        raw_food_cfg = snapshot.get("food_config")
        raw_waste_cfg = snapshot.get("waste_config")

        if config_payload:
            # Validate config_payload module fields if present so invalid draft data cannot sneak in
            if config_payload.get("food_config") is not None:
                cls._normalize_food_config(config_payload["food_config"], event.id)
                if raw_food_cfg is None:
                    raw_food_cfg = config_payload["food_config"]
            if config_payload.get("waste_config") is not None:
                cls._normalize_waste_config(config_payload["waste_config"], event.id)
                if raw_waste_cfg is None:
                    raw_waste_cfg = config_payload["waste_config"]
            if config_payload.get("module_context") is not None and raw_module_ctx is None:
                raw_module_ctx = config_payload["module_context"]

        food_req: Optional[FoodPlanRequest] = None
        waste_req: Optional[WastePlanRequest] = None
        has_module_inputs = (
            raw_module_ctx is not None or raw_food_cfg is not None or raw_waste_cfg is not None
        )

        if raw_module_ctx is not None:
            if not isinstance(raw_module_ctx, dict):
                raise PlanFeasibilityError(
                    "module_context must be a JSON object.",
                    error_code="INVALID_PLAN_DATA",
                    budget_ceiling=authoritative_budget,
                    violations=["module_context must be a dictionary."],
                )
            if raw_module_ctx.get("food") is not None and raw_food_cfg is None:
                raw_food_cfg = raw_module_ctx["food"]
            if raw_module_ctx.get("waste") is not None and raw_waste_cfg is None:
                raw_waste_cfg = raw_module_ctx["waste"]

        if raw_food_cfg is not None:
            food_req = cls._normalize_food_config(raw_food_cfg, event.id)
        if raw_waste_cfg is not None:
            waste_req = cls._normalize_waste_config(raw_waste_cfg, event.id, food_req=food_req)

        # 4. Re-run authoritative PlanningService.generate_plan when planning module configs exist
        orchestrator_food_metrics: Optional[Dict[str, Any]] = None
        orchestrator_waste_metrics: Optional[Dict[str, Any]] = None
        if has_module_inputs:
            objectives = (
                [selected_objective]
                if selected_objective is not None
                else [
                    PlanningObjective.BALANCED,
                    PlanningObjective.BUDGET_FOCUSED,
                    PlanningObjective.SUSTAINABILITY_FOCUSED,
                ]
            )
            planning_req = PlanningRequest(
                event_id=event.id,
                budget=authoritative_budget,
                constraints=[],
                planning_objectives=objectives,
                module_context=PlanningModuleContext(food=food_req, waste=waste_req),
            )
            planning_res = PlanningService.generate_plan(db, planning_req)

            if planning_res.status == "INFEASIBLE_BUDGET" or not planning_res.plans:
                proof_msgs: List[str] = []
                if planning_res.infeasibility_proof and planning_res.infeasibility_proof.formal_explanation:
                    proof_msgs.append(planning_res.infeasibility_proof.formal_explanation)
                if not proof_msgs:
                    proof_msgs.append(
                        "No feasible event plan satisfies the authoritative budget and constraints."
                    )
                est_cost = planning_res.min_feasible_budget or planning_res.estimated_minimum_budget
                raise PlanFeasibilityError(
                    proof_msgs[0],
                    error_code="BUDGET_INFEASIBLE"
                    if planning_res.budget_feasibility == BudgetFeasibilityStatus.INFEASIBLE
                    else "PLAN_INFEASIBLE",
                    budget_feasibility=planning_res.budget_feasibility.value,
                    budget_ceiling=authoritative_budget,
                    estimated_cost=est_cost,
                    budget_deficit=planning_res.budget_deficit,
                    violations=proof_msgs,
                    unpriced_mandatory_dependencies=planning_res.unpriced_mandatory_dependencies,
                )

            matching_plan = None
            sel_plan_id = selected_plan.get("plan_id") if isinstance(selected_plan, dict) else None
            sel_cand_id = selected_plan.get("candidate_id") if isinstance(selected_plan, dict) else None
            for cand_plan in planning_res.plans:
                if sel_plan_id and cand_plan.plan_id == sel_plan_id:
                    matching_plan = cand_plan
                    break
                if sel_cand_id and cand_plan.candidate_id == sel_cand_id:
                    matching_plan = cand_plan
                    break
                if selected_objective and cand_plan.planning_objective == selected_objective:
                    matching_plan = cand_plan
                    break
            if matching_plan is None:
                matching_plan = planning_res.plans[0]

            if matching_plan.estimated_cost is not None:
                collected_costs.append(Decimal(str(matching_plan.estimated_cost)))
            if matching_plan.food_metrics is not None:
                orchestrator_food_metrics = matching_plan.food_metrics.model_dump()
            if matching_plan.waste_metrics is not None:
                orchestrator_waste_metrics = matching_plan.waste_metrics.model_dump()

            # Policy Decision 3B: block UNKNOWN feasibility when an authoritative budget exists
            if authoritative_budget is not None:
                combined_unpriced = list(
                    dict.fromkeys(
                        (matching_plan.unpriced_mandatory_dependencies or [])
                        + (planning_res.unpriced_mandatory_dependencies or [])
                        + snapshot_unpriced
                    )
                )
                if (
                    matching_plan.budget_feasibility == BudgetFeasibilityStatus.UNKNOWN
                    or planning_res.budget_feasibility == BudgetFeasibilityStatus.UNKNOWN
                    or combined_unpriced
                    or claimed_unknown_sources
                ):
                    db_domain_items = [
                        CostService.convert_db_to_domain(
                            item,
                            expected_attendees=event.expected_attendees,
                            duration_days=event.duration_days,
                        )
                        for item in db_cost_items
                    ]
                    unresolved_items = cost_calculator.explain_unresolved_items(
                        items=list(matching_plan.cost_breakdown or []) + db_domain_items + snapshot_cost_items,
                        unpriced_mandatory_dependencies=combined_unpriced,
                    )
                    logger.info(
                        "Submission blocked for event_id=%s due to UNKNOWN budget feasibility "
                        "(sources=%s, unresolved_count=%d, unpriced=%s)",
                        event.id,
                        claimed_unknown_sources,
                        len(unresolved_items),
                        combined_unpriced,
                    )
                    raise PlanFeasibilityError(
                        cls._unknown_budget_message(
                            estimated_cost=matching_plan.estimated_cost,
                            budget_ceiling=authoritative_budget,
                        ),
                        error_code="BUDGET_FEASIBILITY_UNKNOWN",
                        budget_feasibility="UNKNOWN",
                        budget_ceiling=authoritative_budget,
                        estimated_cost=matching_plan.estimated_cost,
                        unpriced_mandatory_dependencies=combined_unpriced,
                        unresolved_cost_items=unresolved_items,
                        violations=cls._format_unresolved_violations(unresolved_items),
                    )
                if matching_plan.budget_feasibility == BudgetFeasibilityStatus.INFEASIBLE:
                    deficit = (
                        Decimal(str(matching_plan.estimated_cost)) - authoritative_budget
                        if matching_plan.estimated_cost is not None
                        else None
                    )
                    raise PlanFeasibilityError(
                        "Authoritative planning calculation determined the selected plan exceeds the event budget.",
                        error_code="BUDGET_INFEASIBLE",
                        budget_feasibility="INFEASIBLE",
                        budget_ceiling=authoritative_budget,
                        estimated_cost=matching_plan.estimated_cost,
                        budget_deficit=deficit if deficit and deficit > Decimal("0") else None,
                        violations=[
                            v.reason or v.description
                            for v in matching_plan.constraint_result.violations
                        ]
                        or ["Estimated plan cost exceeds authoritative event budget."],
                    )

            if not matching_plan.feasible:
                viol_msgs = [
                    v.reason or v.description
                    for v in matching_plan.constraint_result.violations
                ] or ["Selected plan violates hard event constraints."]
                raise PlanFeasibilityError(
                    viol_msgs[0],
                    error_code="CONSTRAINT_VIOLATION",
                    budget_feasibility=matching_plan.budget_feasibility.value,
                    budget_ceiling=authoritative_budget,
                    estimated_cost=matching_plan.estimated_cost,
                    violations=viol_msgs,
                )

        # 5. Recompute authoritative DB CostItem totals and intervals (always enforced)
        if db_cost_items:
            domain_items = [
                CostService.convert_db_to_domain(
                    item,
                    expected_attendees=event.expected_attendees,
                    duration_days=event.duration_days,
                )
                for item in db_cost_items
            ]
            db_cost_evidence = cost_calculator.calculate_candidate_cost_evidence(
                items=domain_items,
                budget=authoritative_budget,
            )
            collected_costs.append(Decimal(str(db_cost_evidence.total_lower_bound)))
            if db_cost_evidence.total_upper_bound is not None:
                collected_costs.append(Decimal(str(db_cost_evidence.total_upper_bound)))

            if authoritative_budget is not None:
                if db_cost_evidence.total_lower_bound > authoritative_budget:
                    deficit = db_cost_evidence.total_lower_bound - authoritative_budget
                    raise PlanFeasibilityError(
                        f"Authoritative event cost items total (₹{db_cost_evidence.total_lower_bound}) exceed budget (₹{authoritative_budget}).",
                        error_code="BUDGET_INFEASIBLE",
                        budget_feasibility="INFEASIBLE",
                        budget_ceiling=authoritative_budget,
                        estimated_cost=db_cost_evidence.total_lower_bound,
                        budget_deficit=deficit,
                        violations=[
                            f"Stored event cost items minimum ₹{db_cost_evidence.total_lower_bound} exceeds budget ₹{authoritative_budget}."
                        ],
                    )
                if db_cost_evidence.has_unbounded_components or db_cost_evidence.unpriced_mandatory_dependencies:
                    unresolved_db_items = cost_calculator.explain_unresolved_items(
                        items=domain_items + snapshot_cost_items,
                        unpriced_mandatory_dependencies=list(
                            dict.fromkeys(db_cost_evidence.unpriced_mandatory_dependencies + snapshot_unpriced)
                        ),
                    )
                    logger.info(
                        "Submission blocked for event_id=%s due to unbounded DB cost items (unresolved_count=%d)",
                        event.id,
                        len(unresolved_db_items),
                    )
                    raise PlanFeasibilityError(
                        cls._unknown_budget_message(
                            estimated_cost=db_cost_evidence.total_lower_bound,
                            budget_ceiling=authoritative_budget,
                        ),
                        error_code="BUDGET_FEASIBILITY_UNKNOWN",
                        budget_feasibility="UNKNOWN",
                        budget_ceiling=authoritative_budget,
                        estimated_cost=db_cost_evidence.total_lower_bound,
                        unpriced_mandatory_dependencies=db_cost_evidence.unpriced_mandatory_dependencies,
                        unresolved_cost_items=unresolved_db_items,
                        violations=cls._format_unresolved_violations(unresolved_db_items),
                    )

        # Enforce UNKNOWN guard cleanly if submitted snapshot claimed UNKNOWN without module_context
        if authoritative_budget is not None and (claimed_unknown_sources or snapshot_unpriced):
            unresolved_snap_items = cost_calculator.explain_unresolved_items(
                items=snapshot_cost_items,
                unpriced_mandatory_dependencies=snapshot_unpriced,
            )
            logger.info(
                "Submission blocked for event_id=%s due to snapshot UNKNOWN feasibility (sources=%s, unresolved_count=%d)",
                event.id,
                claimed_unknown_sources,
                len(unresolved_snap_items),
            )
            raise PlanFeasibilityError(
                cls._unknown_budget_message(
                    estimated_cost=snapshot_estimated_cost,
                    budget_ceiling=authoritative_budget,
                ),
                error_code="BUDGET_FEASIBILITY_UNKNOWN",
                budget_feasibility="UNKNOWN",
                budget_ceiling=authoritative_budget,
                estimated_cost=snapshot_estimated_cost,
                unpriced_mandatory_dependencies=list(dict.fromkeys(snapshot_unpriced)),
                unresolved_cost_items=unresolved_snap_items,
                violations=cls._format_unresolved_violations(unresolved_snap_items),
            )

        # 6. Authoritative BudgetService + ConstraintEvaluator gate
        effective_cost = max(collected_costs) if collected_costs else Decimal("0.00")
        is_budget_ok, _variance, deficit = BudgetService.evaluate_budget_feasibility(
            effective_cost, authoritative_budget
        )
        if authoritative_budget is not None and not is_budget_ok:
            raise PlanFeasibilityError(
                f"Estimated plan cost (₹{effective_cost}) exceeds authoritative event budget (₹{authoritative_budget}).",
                error_code="BUDGET_INFEASIBLE",
                budget_feasibility="INFEASIBLE",
                budget_ceiling=authoritative_budget,
                estimated_cost=effective_cost,
                budget_deficit=deficit,
                violations=[
                    f"Estimated cost ₹{effective_cost} exceeds budget ₹{authoritative_budget} by ₹{deficit}."
                ],
            )

        effective_food_metrics = submitted_food_metrics or orchestrator_food_metrics
        effective_waste_metrics = submitted_waste_metrics or orchestrator_waste_metrics
        constraint_result = constraint_evaluator.evaluate(
            constraints=db_constraints,
            total_cost=effective_cost if collected_costs else None,
            budget=authoritative_budget,
            food_metrics=effective_food_metrics,
            waste_metrics=effective_waste_metrics,
        )
        if not constraint_result.feasible:
            viol_msgs = [
                v.reason or v.description for v in constraint_result.violations
            ] or ["Plan violates hard event constraints."]
            bf_status = (
                "INFEASIBLE"
                if not constraint_result.budget_satisfied
                else ("UNKNOWN" if authoritative_budget is None else "FEASIBLE")
            )
            raise PlanFeasibilityError(
                viol_msgs[0],
                error_code="CONSTRAINT_VIOLATION"
                if constraint_result.budget_satisfied
                else "BUDGET_INFEASIBLE",
                budget_feasibility=bf_status,
                budget_ceiling=authoritative_budget,
                estimated_cost=effective_cost if collected_costs else None,
                budget_deficit=deficit,
                violations=viol_msgs,
            )

    @staticmethod
    def get_event_configuration(db: Session, event_id: int) -> Optional[EventConfiguration]:
        """
        Retrieves the working configuration record for an event, attaching the
        parent event's current optimistic `lock_version`.
        Returns None if no configuration has been created yet.
        """
        cfg = (
            db.query(EventConfiguration)
            .filter(EventConfiguration.event_id == event_id)
            .first()
        )
        if cfg is not None:
            lock_ver = db.execute(
                text("SELECT lock_version FROM events WHERE id = :event_id"),
                {"event_id": event_id},
            ).scalar()
            cfg.lock_version = int(lock_ver) if lock_ver is not None else None
        return cfg

    @staticmethod
    def save_event_configuration(
        db: Session,
        event_id: int,
        config_in: Union[EventConfigurationUpdate, EventConfigurationBase, Dict[str, Any]],
        actor_id: int,
    ) -> EventConfiguration:
        """
        Persists or updates the active working configuration for an event with
        optimistic concurrency control (`events.lock_version`).
        Validates composite plan integrity: if selected_plan_id is specified,
        it must reference a PlanVersion that belongs to the same event.
        """
        event = db.query(Event).filter(Event.id == event_id).first()
        if not event:
            raise KeyError(f"Event with id {event_id} not found.")

        # Extract fields
        if hasattr(config_in, "model_dump"):
            data = config_in.model_dump(exclude_unset=True)
        elif isinstance(config_in, dict):
            data = dict(config_in)
        else:
            data = vars(config_in)

        expected_lock_version = data.get("lock_version")
        selected_plan_id = data.get("selected_plan_id")
        configuration_payload = data.get("configuration_payload")

        # If configuration_payload wasn't directly given, assemble it from sub-configs
        if configuration_payload is None:
            assembled = {}
            for k in [
                "food_config",
                "waste_config",
                "timing_config",
                "timetable",
                "checklist",
                "recommendation_decisions",
            ]:
                if k in data and data[k] is not None:
                    assembled[k] = data[k]
            if assembled:
                configuration_payload = assembled

        # Validate composite constraint if selected_plan_id is provided
        if selected_plan_id is not None:
            plan_ver = (
                db.query(PlanVersion)
                .filter(PlanVersion.id == selected_plan_id)
                .first()
            )
            if not plan_ver:
                raise KeyError(f"Referenced PlanVersion id={selected_plan_id} does not exist.")
            if plan_ver.event_id != event_id:
                raise ValueError(
                    f"Composite foreign key violation: PlanVersion id={selected_plan_id} "
                    f"belongs to event_id={plan_ver.event_id}, not event_id={event_id}."
                )

        # Atomically verify and advance events.lock_version inside this transaction
        new_lock_version = EventService.acquire_and_advance_lock_version(
            db=db,
            event_id=event_id,
            expected_lock_version=expected_lock_version,
        )

        is_postgres = require_postgresql_governance(db, operation="save_event_configuration")

        # Retrieve existing or create new configuration within the locked transaction
        existing_cfg = (
            db.query(EventConfiguration)
            .filter(EventConfiguration.event_id == event_id)
            .first()
        )

        configuration_created = existing_cfg is None
        prev_selected_plan_id = existing_cfg.selected_plan_id if existing_cfg else None

        if existing_cfg:
            if selected_plan_id is not None:
                existing_cfg.selected_plan_id = selected_plan_id
            if configuration_payload is not None:
                existing_cfg.configuration_payload = configuration_payload
            existing_cfg.updated_at = datetime.now(timezone.utc)
            target_cfg = existing_cfg
        else:
            target_cfg = EventConfiguration(
                event_id=event_id,
                selected_plan_id=selected_plan_id,
                configuration_payload=configuration_payload,
                updated_at=datetime.now(timezone.utc),
            )
            db.add(target_cfg)

        try:
            db.flush()
            if actor_id is not None:
                if is_postgres:
                    db.execute(
                        text(
                            """
                            SELECT public.record_event_config_updated_audit(
                                :event_id,
                                :actor_id,
                                :old_lock_version,
                                :new_lock_version,
                                :configuration_created,
                                CAST(:prev_selected_plan_id AS INTEGER),
                                :payload_updated
                            );
                            """
                        ),
                        {
                            "event_id": event_id,
                            "actor_id": actor_id,
                            "old_lock_version": expected_lock_version,
                            "new_lock_version": new_lock_version,
                            "configuration_created": configuration_created,
                            "prev_selected_plan_id": prev_selected_plan_id,
                            "payload_updated": configuration_payload is not None,
                        },
                    )
                else:
                    EventService.record_event_audit_log(
                        db=db,
                        event_id=event_id,
                        actor_user_id=actor_id,
                        action="EVENT_UPDATED",
                        details={
                            "update_scope": "CONFIGURATION",
                            "configuration_created": configuration_created,
                            "old_lock_version": expected_lock_version,
                            "new_lock_version": new_lock_version,
                            "previous_selected_plan_id": prev_selected_plan_id,
                            "selected_plan_id": target_cfg.selected_plan_id,
                            "payload_updated": configuration_payload is not None,
                        },
                    )
            db.commit()
            db.refresh(target_cfg)
            target_cfg.lock_version = new_lock_version
            return target_cfg
        except (IntegrityError, DBAPIError) as e:
            db.rollback()
            raise sanitize_db_error(e, operation="saving event configuration") from e

    @staticmethod
    def submit_plan_version(
        db: Session,
        event_id: int,
        submit_req: PlanSubmitRequest,
        actor_id: int,
    ) -> PlanVersion:
        """
        Submits a candidate event plan for faculty review.
        Executes Universal Canonical Locking Hierarchy (Workflow 4):
        1. Discovers institution_id.
        2. Locks institutions Level 1a FOR SHARE.
        3. Locks events Level 2 FOR UPDATE.
        4. Locks users Level 3 FOR SHARE.
        5. Locks institution_memberships Level 4 FOR SHARE.
        6. Resolves sequential version_number.
        7. Inserts immutable PlanVersion snapshot in SUBMITTED status.
        8. Updates events active_version_number and status to IN_REVIEW.
        9. Links event_configurations.selected_plan_id to newly created version.
        10. Records transactional audit log entry 'PLAN_SUBMITTED'.
        """
        is_postgres = require_postgresql_governance(db, operation="plan_version_workflow")

        # 1. Discover institution_id
        event = db.query(Event).filter(Event.id == event_id).first()
        if not event:
            raise KeyError(f"Event with id {event_id} not found.")

        if event.institution_id is None:
            raise ValueError(
                f"Cannot submit plan for unclaimed legacy event (event_id={event_id}). "
                "Event must be claimed by a College Administrator first."
            )

        inst_id = event.institution_id

        # 2. Server-side Phase 3.2 plan feasibility validation (uniform across all roles)
        PlanVersionService._validate_submission_feasibility(
            db=db, event=event, submit_req=submit_req
        )

        if is_postgres:
            try:
                # Level 1a: Lock institution FOR SHARE
                inst_row = db.execute(
                    text("SELECT id, is_active FROM public.institutions WHERE id = :inst_id FOR SHARE;"),
                    {"inst_id": inst_id},
                ).first()
                if not inst_row or not inst_row.is_active:
                    raise ValueError(f"Event institution (id={inst_id}) is inactive or unavailable.")

                # Level 2: Lock event FOR UPDATE
                ev_row = db.execute(
                    text("SELECT id, status, active_version_number FROM public.events WHERE id = :event_id FOR UPDATE;"),
                    {"event_id": event_id},
                ).first()
                if not ev_row:
                    raise KeyError(f"Event with id {event_id} not found during lock acquisition.")

                # Level 3: Lock user FOR SHARE
                user_row = db.execute(
                    text("SELECT id, is_active FROM public.users WHERE id = :actor_id FOR SHARE;"),
                    {"actor_id": actor_id},
                ).first()
                if not user_row or not user_row.is_active:
                    raise ValueError(f"Submitter user (id={actor_id}) is inactive or does not exist.")

                # Level 4: Lock membership FOR SHARE
                mem_row = db.execute(
                    text(
                        """
                        SELECT status, role FROM public.institution_memberships
                        WHERE user_id = :actor_id AND institution_id = :inst_id
                        FOR SHARE;
                        """
                    ),
                    {"actor_id": actor_id, "inst_id": inst_id},
                ).first()
                if not mem_row or mem_row.status != "ACTIVE":
                    raise ValueError(
                        f"Submitter user (id={actor_id}) does not have an ACTIVE membership in institution (id={inst_id})."
                    )

                # Sequential version number computation under event lock
                ver_res = db.execute(
                    text("SELECT COALESCE(MAX(version_number), 0) + 1 AS next_ver FROM public.plan_versions WHERE event_id = :event_id;"),
                    {"event_id": event_id},
                ).first()
                next_version = ver_res.next_ver

                # Insert immutable plan_version record (Level 6)
                pv_insert = db.execute(
                    text(
                        """
                        INSERT INTO public.plan_versions (
                            event_id,
                            version_number,
                            status,
                            snapshot_data,
                            submitted_by_id,
                            submitted_at,
                            is_admin_override,
                            created_at
                        ) VALUES (
                            :event_id,
                            :version_number,
                            'SUBMITTED',
                            CAST(:snapshot_data AS jsonb),
                            :submitted_by_id,
                            CURRENT_TIMESTAMP,
                            FALSE,
                            CURRENT_TIMESTAMP
                        ) RETURNING id;
                        """
                    ),
                    {
                        "event_id": event_id,
                        "version_number": next_version,
                        "snapshot_data": json.dumps(submit_req.snapshot_data),
                        "submitted_by_id": actor_id,
                    },
                )
                new_pv_id = pv_insert.scalar()

                # Update event status and active version
                db.execute(
                    text(
                        """
                        UPDATE public.events
                        SET status = 'IN_REVIEW',
                            active_version_number = :version_number
                        WHERE id = :event_id;
                        """
                    ),
                    {"event_id": event_id, "version_number": next_version},
                )

                # Upsert / update event_configurations selected_plan_id
                cfg_payload = submit_req.configuration_payload or submit_req.snapshot_data
                db.execute(
                    text(
                        """
                        INSERT INTO public.event_configurations (
                            event_id,
                            selected_plan_id,
                            configuration_payload,
                            updated_at
                        ) VALUES (
                            :event_id,
                            :selected_plan_id,
                            CAST(:cfg_payload AS jsonb),
                            CURRENT_TIMESTAMP
                        )
                        ON CONFLICT (event_id) DO UPDATE SET
                            selected_plan_id = EXCLUDED.selected_plan_id,
                            configuration_payload = COALESCE(EXCLUDED.configuration_payload, public.event_configurations.configuration_payload),
                            updated_at = CURRENT_TIMESTAMP;
                        """
                    ),
                    {
                        "event_id": event_id,
                        "selected_plan_id": new_pv_id,
                        "cfg_payload": json.dumps(cfg_payload),
                    },
                )

                # Record PLAN_SUBMITTED audit entry via SECURITY DEFINER procedure
                db.execute(
                    text(
                        "SELECT public.record_plan_submitted_audit(:event_id, :actor_id, :plan_version_id);"
                    ),
                    {
                        "event_id": event_id,
                        "actor_id": actor_id,
                        "plan_version_id": new_pv_id,
                    },
                )

                db.commit()

                # Return fresh ORM object
                plan_version = db.query(PlanVersion).filter(PlanVersion.id == new_pv_id).first()
                return plan_version

            except DBAPIError as e:
                db.rollback()
                raise sanitize_db_error(e, operation="submitting plan version") from e

        else:
            # SQLite fallback for test environments
            user = db.query(User).filter(User.id == actor_id).first()
            if not user or not user.is_active:
                raise ValueError(f"Submitter user {actor_id} is inactive or does not exist.")

            # Compute next version number
            max_v = (
                db.query(func.coalesce(func.max(PlanVersion.version_number), 0))
                .filter(PlanVersion.event_id == event_id)
                .scalar()
            )
            next_version = (max_v or 0) + 1

            pv = PlanVersion(
                event_id=event_id,
                version_number=next_version,
                status="SUBMITTED",
                snapshot_data=submit_req.snapshot_data,
                submitted_by_id=actor_id,
                submitted_at=datetime.now(timezone.utc),
                is_admin_override=False,
                created_at=datetime.now(timezone.utc),
            )
            db.add(pv)
            db.flush()

            # Update event
            event.status = "IN_REVIEW"
            event.active_version_number = next_version

            # Update configuration
            cfg = (
                db.query(EventConfiguration)
                .filter(EventConfiguration.event_id == event_id)
                .first()
            )
            cfg_payload = submit_req.configuration_payload or submit_req.snapshot_data
            if cfg:
                cfg.selected_plan_id = pv.id
                if cfg_payload:
                    cfg.configuration_payload = cfg_payload
                cfg.updated_at = datetime.now(timezone.utc)
            else:
                cfg = EventConfiguration(
                    event_id=event_id,
                    selected_plan_id=pv.id,
                    configuration_payload=cfg_payload,
                    updated_at=datetime.now(timezone.utc),
                )
                db.add(cfg)

            # Audit log
            audit = EventAuditLog(
                event_id=event_id,
                actor_user_id=actor_id,
                action="PLAN_SUBMITTED",
                details={
                    "version_number": next_version,
                    "plan_version_id": pv.id,
                    "submitted_by_id": actor_id,
                    "status": "SUBMITTED",
                },
                created_at=datetime.now(timezone.utc),
            )
            db.add(audit)
            db.commit()
            db.refresh(pv)
            return pv

    @staticmethod
    def approve_plan_version_faculty(
        db: Session,
        version_id: int,
        reviewer_id: int,
        comments: Optional[str] = None,
    ) -> PlanVersion:
        """
        Executes faculty reviewer approval on a SUBMITTED plan version.
        Calls the PostgreSQL SECURITY DEFINER function `approve_plan_version_faculty`
        with universal canonical locking, role validation, reviewer assignment check,
        audit log generation, and completion of the reviewer assignment.
        """
        is_postgres = require_postgresql_governance(db, operation="plan_version_workflow")

        if comments is not None and len(comments.strip()) == 0:
            raise ValueError("Whitespace-only review comments are not permitted.")

        # Verify plan version exists
        pv = db.query(PlanVersion).filter(PlanVersion.id == version_id).first()
        if not pv:
            raise KeyError(f"PlanVersion with id {version_id} not found.")

        if is_postgres:
            try:
                db.execute(
                    text(
                        """
                        SELECT public.approve_plan_version_faculty(
                            p_plan_version_id := :version_id,
                            p_actor_user_id := :reviewer_id,
                            p_comments := :comments
                        );
                        """
                    ),
                    {
                        "version_id": version_id,
                        "reviewer_id": reviewer_id,
                        "comments": comments,
                    },
                )
                db.commit()
                db.refresh(pv)
                return pv
            except DBAPIError as e:
                db.rollback()
                raise sanitize_db_error(e, operation="approving plan version") from e
        else:
            # SQLite fallback
            if pv.status != "SUBMITTED":
                raise ValueError(
                    f"PlanVersion id={version_id} cannot be approved; current status is {pv.status} (must be SUBMITTED)."
                )

            # Validate reviewer user
            reviewer = db.query(User).filter(User.id == reviewer_id).first()
            if not reviewer or not reviewer.is_active:
                raise ValueError(f"Reviewer user (id={reviewer_id}) is not an active user in the system.")

            # Validate reviewer membership and assignment
            event = db.query(Event).filter(Event.id == pv.event_id).first()
            if not event or not event.institution_id:
                raise ValueError(f"Event {pv.event_id} has no valid institution.")

            mem = (
                db.query(InstitutionMembership)
                .filter(
                    InstitutionMembership.user_id == reviewer_id,
                    InstitutionMembership.institution_id == event.institution_id,
                )
                .first()
            )
            if not mem or mem.status != "ACTIVE" or mem.role != "FACULTY":
                raise ValueError(
                    f"Reviewer user (id={reviewer_id}) does not hold active FACULTY role in institution."
                )

            rev_rec = (
                db.query(EventReviewer)
                .filter(
                    EventReviewer.event_id == pv.event_id,
                    EventReviewer.reviewer_user_id == reviewer_id,
                    EventReviewer.status == "ASSIGNED",
                )
                .first()
            )
            if not rev_rec:
                raise ValueError(
                    f"Reviewer (user_id={reviewer_id}) is not actively assigned to event (id={pv.event_id}) with status ASSIGNED."
                )

            # Update plan version
            pv.status = "APPROVED"
            pv.reviewed_by_id = reviewer_id
            pv.reviewed_at = datetime.now(timezone.utc)
            pv.review_comments = comments
            pv.is_admin_override = False

            # Update event status
            event.status = "APPROVED"

            # Update reviewer assignment
            rev_rec.status = "COMPLETED"
            rev_rec.completed_at = datetime.now(timezone.utc)

            # Add audit log
            audit = EventAuditLog(
                event_id=pv.event_id,
                actor_user_id=reviewer_id,
                action="PLAN_APPROVED",
                details={
                    "plan_version_id": pv.id,
                    "institution_id": event.institution_id,
                    "faculty_user_id": reviewer_id,
                    "comments": comments,
                    "action_type": "FACULTY_APPROVAL",
                },
                created_at=datetime.now(timezone.utc),
            )
            db.add(audit)
            db.commit()
            db.refresh(pv)
            return pv

    @staticmethod
    def request_changes_plan_version(
        db: Session,
        version_id: int,
        actor_id: int,
        comments: str,
    ) -> PlanVersion:
        """
        Executes a change request on a SUBMITTED plan version by an assigned Faculty Reviewer
        or College Administrator.
        Enforces mandatory comments >= 10 non-whitespace characters.
        Calls the PostgreSQL SECURITY DEFINER function `request_changes_plan_version`.
        """
        is_postgres = require_postgresql_governance(db, operation="plan_version_workflow")

        if not comments or len(comments.strip()) < 10:
            raise ValueError(
                f"Review comments are mandatory and must contain at least 10 non-whitespace characters "
                f"(provided length: {len(comments.strip()) if comments else 0})."
            )

        # Verify plan version exists
        pv = db.query(PlanVersion).filter(PlanVersion.id == version_id).first()
        if not pv:
            raise KeyError(f"PlanVersion with id {version_id} not found.")

        if is_postgres:
            try:
                db.execute(
                    text(
                        """
                        SELECT public.request_changes_plan_version(
                            p_plan_version_id := :version_id,
                            p_actor_user_id := :actor_id,
                            p_comments := :comments
                        );
                        """
                    ),
                    {
                        "version_id": version_id,
                        "actor_id": actor_id,
                        "comments": comments,
                    },
                )
                db.commit()
                db.refresh(pv)
                return pv
            except DBAPIError as e:
                db.rollback()
                raise sanitize_db_error(e, operation="approving plan version") from e
        else:
            # SQLite fallback
            if pv.status != "SUBMITTED":
                raise ValueError(
                    f"PlanVersion id={version_id} cannot receive changes request; current status is {pv.status} (must be SUBMITTED)."
                )

            event = db.query(Event).filter(Event.id == pv.event_id).first()
            if not event or not event.institution_id:
                raise ValueError(f"Event {pv.event_id} has no valid institution.")

            actor = db.query(User).filter(User.id == actor_id).first()
            if not actor or not actor.is_active:
                raise ValueError(f"Reviewer user (id={actor_id}) is not an active user in the system.")

            mem = (
                db.query(InstitutionMembership)
                .filter(
                    InstitutionMembership.user_id == actor_id,
                    InstitutionMembership.institution_id == event.institution_id,
                )
                .first()
            )
            if not mem or mem.status != "ACTIVE" or mem.role not in ("FACULTY", "COLLEGE_ADMIN"):
                raise ValueError(
                    f"Reviewer user (id={actor_id}) must hold FACULTY or COLLEGE_ADMIN role in institution."
                )

            if mem.role == "FACULTY":
                rev_rec = (
                    db.query(EventReviewer)
                    .filter(
                        EventReviewer.event_id == pv.event_id,
                        EventReviewer.reviewer_user_id == actor_id,
                        EventReviewer.status == "ASSIGNED",
                    )
                    .first()
                )
                if not rev_rec:
                    raise ValueError(
                        f"Reviewer (user_id={actor_id}) is not actively assigned to event (id={pv.event_id}) with status ASSIGNED."
                    )

            pv.status = "CHANGES_REQUESTED"
            pv.reviewed_by_id = actor_id
            pv.reviewed_at = datetime.now(timezone.utc)
            pv.review_comments = comments
            pv.is_admin_override = False

            event.status = "CHANGES_REQUESTED"

            audit = EventAuditLog(
                event_id=pv.event_id,
                actor_user_id=actor_id,
                action="PLAN_CHANGES_REQUESTED",
                details={
                    "plan_version_id": pv.id,
                    "institution_id": event.institution_id,
                    "reviewer_user_id": actor_id,
                    "comments": comments,
                    "action_type": "PLAN_CHANGES_REQUESTED",
                },
                created_at=datetime.now(timezone.utc),
            )
            db.add(audit)
            db.commit()
            db.refresh(pv)
            return pv

    @staticmethod
    def override_approve_plan_version_admin(
        db: Session,
        version_id: int,
        admin_id: int,
        justification: str,
    ) -> PlanVersion:
        """
        Executes an administrative approval override on a SUBMITTED plan version.
        Restricted exclusively to active COLLEGE_ADMIN users in the event's institution.
        Enforces mandatory justification >= 10 non-whitespace characters.
        Calls the PostgreSQL SECURITY DEFINER function `override_approve_plan_version_admin`.
        """
        is_postgres = require_postgresql_governance(db, operation="plan_version_workflow")

        if not justification or len(justification.strip()) < 10:
            raise ValueError(
                f"Administrative override justification is mandatory and must contain at least 10 non-whitespace characters "
                f"(provided length: {len(justification.strip()) if justification else 0})."
            )

        # Verify plan version exists
        pv = db.query(PlanVersion).filter(PlanVersion.id == version_id).first()
        if not pv:
            raise KeyError(f"PlanVersion with id {version_id} not found.")

        if is_postgres:
            try:
                db.execute(
                    text(
                        """
                        SELECT public.override_approve_plan_version_admin(
                            p_plan_version_id := :version_id,
                            p_actor_user_id := :admin_id,
                            p_justification := :justification
                        );
                        """
                    ),
                    {
                        "version_id": version_id,
                        "admin_id": admin_id,
                        "justification": justification,
                    },
                )
                db.commit()
                db.refresh(pv)
                return pv
            except DBAPIError as e:
                db.rollback()
                raise sanitize_db_error(e, operation="approving plan version") from e
        else:
            # SQLite fallback
            if pv.status != "SUBMITTED":
                raise ValueError(
                    f"PlanVersion id={version_id} cannot be overridden; current status is {pv.status} (must be SUBMITTED)."
                )

            event = db.query(Event).filter(Event.id == pv.event_id).first()
            if not event or not event.institution_id:
                raise ValueError(f"Event {pv.event_id} has no valid institution.")

            admin = db.query(User).filter(User.id == admin_id).first()
            if not admin or not admin.is_active:
                raise ValueError(f"Administrator user (id={admin_id}) is not an active user in the system.")

            mem = (
                db.query(InstitutionMembership)
                .filter(
                    InstitutionMembership.user_id == admin_id,
                    InstitutionMembership.institution_id == event.institution_id,
                )
                .first()
            )
            if not mem or mem.status != "ACTIVE" or mem.role != "COLLEGE_ADMIN":
                raise ValueError(
                    f"User (id={admin_id}) must hold COLLEGE_ADMIN role to perform administrative override."
                )

            pv.status = "APPROVED"
            pv.reviewed_by_id = admin_id
            pv.reviewed_at = datetime.now(timezone.utc)
            pv.review_comments = justification
            pv.is_admin_override = True

            event.status = "APPROVED"

            # Set assigned reviewers to COMPLETED
            active_revs = (
                db.query(EventReviewer)
                .filter(
                    EventReviewer.event_id == pv.event_id,
                    EventReviewer.status == "ASSIGNED",
                )
                .all()
            )
            for rev in active_revs:
                rev.status = "COMPLETED"
                rev.completed_at = datetime.now(timezone.utc)

            audit = EventAuditLog(
                event_id=pv.event_id,
                actor_user_id=admin_id,
                action="ADMIN_APPROVAL_OVERRIDE",
                details={
                    "plan_version_id": pv.id,
                    "institution_id": event.institution_id,
                    "admin_id": admin_id,
                    "justification": justification,
                    "action_type": "ADMIN_APPROVAL_OVERRIDE",
                },
                created_at=datetime.now(timezone.utc),
            )
            db.add(audit)
            db.commit()
            db.refresh(pv)
            return pv

    @staticmethod
    def list_plan_versions(
        db: Session,
        event_id: int,
        skip: int = 0,
        limit: int = 50,
    ) -> List[PlanVersion]:
        """
        Lists immutable plan version records for an event ordered by version_number descending,
        bounded by skip/limit pagination.
        """
        return (
            db.query(PlanVersion)
            .filter(PlanVersion.event_id == event_id)
            .order_by(desc(PlanVersion.version_number))
            .offset(skip)
            .limit(limit)
            .all()
        )

    @staticmethod
    def get_plan_version(db: Session, version_id: int) -> Optional[PlanVersion]:
        """
        Retrieves a specific plan version by primary key.
        """
        return db.query(PlanVersion).filter(PlanVersion.id == version_id).first()

    @staticmethod
    def list_event_audit_logs(
        db: Session,
        event_id: int,
        page: int = 1,
        size: int = 50,
    ) -> Tuple[List[EventAuditLog], int]:
        """
        Retrieves a paginated list of audit log records for an event.
        Ordered by created_at descending, id descending.
        """
        if page < 1:
            page = 1
        if size < 1:
            size = 50
        elif size > 100:
            size = 100

        query = db.query(EventAuditLog).filter(EventAuditLog.event_id == event_id)
        total = query.count()
        items = (
            query.order_by(desc(EventAuditLog.created_at), desc(EventAuditLog.id))
            .offset((page - 1) * size)
            .limit(size)
            .all()
        )
        return items, total


plan_version_service = PlanVersionService()

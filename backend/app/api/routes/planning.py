import logging
from typing import Any, Dict, Tuple
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.api.dependencies.auth import get_current_user_and_payload
from backend.app.api.dependencies.event_auth import enforce_event_permission
from backend.app.core.database import get_db
from backend.app.core.error_sanitizer import safe_error_detail
from backend.app.core.rate_limit import enforce_planning_rate_limit
from backend.app.models.user import User
from backend.app.schemas.collaboration import CollaboratorPermission
from backend.app.planning.modules.food.schemas import (
    FoodPlanRequest,
    FoodPlanResponse,
)
from backend.app.planning.modules.waste.schemas import (
    WastePlanRequest,
    WastePlanResponse,
)
from backend.app.planning.orchestrator.schemas import (
    PlanningRequest,
    PlanningResponse,
)
from backend.app.planning.modules.scheduling.schemas import (
    CompletePlanRequest,
    CompletePlanResponse,
)
from backend.app.services.food_planning_service import food_planning_service
from backend.app.services.waste_planning_service import waste_planning_service
from backend.app.services.planning_service import planning_service
from backend.app.services.complete_plan_service import complete_plan_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/planning", tags=["Planning"])


@router.post(
    "/generate",
    response_model=PlanningResponse,
    status_code=status.HTTP_200_OK,
    summary="Generate multi-objective event plan alternatives (Budget, Balanced, Sustainability)",
)
def generate_plans(
    request: PlanningRequest,
    http_request: Request,
    user_and_payload: Tuple[User, Dict[str, Any]] = Depends(get_current_user_and_payload),
    db: Session = Depends(get_db),
) -> PlanningResponse:
    """
    Executes the Planning Orchestrator.
    Generates candidate configurations, queries domain modules (Food, Waste),
    aggregates costs, validates constraints, and returns ranked alternatives
    for requested planning objectives without arbitrary scores or weights.
    """
    enforce_event_permission(
        event_id=request.event_id,
        permission=CollaboratorPermission.VIEW,
        user_and_payload=user_and_payload,
        db=db,
    )
    enforce_planning_rate_limit(request=http_request, user_id=user_and_payload[0].id)
    try:
        return planning_service.generate_plan(db=db, request=request)
    except ValueError as e:
        detail = safe_error_detail(
            e,
            fallback="Unable to generate plans for the requested event.",
            operation="generating plans",
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=detail,
        )
    except SQLAlchemyError:
        logger.exception("Database error generating plans for event_id=%s", request.event_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to generate plans due to a temporary data access error.",
        )



@router.post(
    "/food",
    response_model=FoodPlanResponse,
    status_code=status.HTTP_200_OK,
    summary="Estimate food quantities, costs, and waste",
)
def plan_food(
    request: FoodPlanRequest,
    http_request: Request,
    user_and_payload: Tuple[User, Dict[str, Any]] = Depends(get_current_user_and_payload),
    db: Session = Depends(get_db),
) -> FoodPlanResponse:
    """
    Executes the Food Planning Module for an event.
    Estimates servings, costs, and potential food waste based on event attendees,
    meal schedules, user overrides, and resolved domain assumptions.
    """
    enforce_event_permission(
        event_id=request.event_id,
        permission=CollaboratorPermission.VIEW,
        user_and_payload=user_and_payload,
        db=db,
    )
    enforce_planning_rate_limit(request=http_request, user_id=user_and_payload[0].id)
    try:
        return food_planning_service.plan_food(db=db, request=request)
    except ValueError as e:
        detail = safe_error_detail(
            e,
            fallback="Unable to evaluate food plan for the requested event.",
            operation="food planning",
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=detail,
        )
    except SQLAlchemyError:
        logger.exception("Database error evaluating food plan for event_id=%s", request.event_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to evaluate food plan due to a temporary data access error.",
        )


@router.post(
    "/waste",
    response_model=WastePlanResponse,
    status_code=status.HTTP_200_OK,
    summary="Estimate event waste across food, packaging, plastic, and other streams",
)
def plan_waste(
    request: WastePlanRequest,
    http_request: Request,
    user_and_payload: Tuple[User, Dict[str, Any]] = Depends(get_current_user_and_payload),
    db: Session = Depends(get_db),
) -> WastePlanResponse:
    """
    Executes the Waste Planning Module for an event.
    Estimates waste quantities across food, packaging components, plastic items,
    and other miscellaneous streams based on event context and resolved domain assumptions.
    Paper Waste is explicitly waitlisted and not supported.
    """
    enforce_event_permission(
        event_id=request.event_id,
        permission=CollaboratorPermission.VIEW,
        user_and_payload=user_and_payload,
        db=db,
    )
    enforce_planning_rate_limit(request=http_request, user_id=user_and_payload[0].id)
    try:
        return waste_planning_service.plan_waste(db=db, request=request)
    except ValueError as e:
        detail = safe_error_detail(
            e,
            fallback="Unable to evaluate waste plan for the requested event.",
            operation="waste planning",
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=detail,
        )
    except SQLAlchemyError:
        logger.exception("Database error evaluating waste plan for event_id=%s", request.event_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to evaluate waste plan due to a temporary data access error.",
        )


@router.post(
    "/complete-plan",
    response_model=CompletePlanResponse,
    status_code=status.HTTP_200_OK,
    summary="Generate complete, actionable event plan with timetable, checklist, resources, and budget",
)
def generate_complete_plan(
    request: CompletePlanRequest,
    http_request: Request,
    user_and_payload: Tuple[User, Dict[str, Any]] = Depends(get_current_user_and_payload),
    db: Session = Depends(get_db),
) -> CompletePlanResponse:
    """
    Combines the Scheduling Engine with existing event information, the selected
    sustainable plan alternative, food and waste estimates, and budget data.
    Produces an actionable timetable, preparation checklist, resource manifest,
    and sustainability actions without recalculating existing domain models.
    """
    enforce_event_permission(
        event_id=request.event_id,
        permission=CollaboratorPermission.VIEW,
        user_and_payload=user_and_payload,
        db=db,
    )
    enforce_planning_rate_limit(request=http_request, user_id=user_and_payload[0].id)
    try:
        return complete_plan_service.generate_complete_plan(db=db, request=request)
    except ValueError as e:
        detail = safe_error_detail(
            e,
            fallback="Unable to generate complete plan for the requested event.",
            operation="complete plan generation",
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=detail,
        )
    except SQLAlchemyError:
        logger.exception("Database error generating complete plan for event_id=%s", request.event_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to generate complete plan due to a temporary data access error.",
        )



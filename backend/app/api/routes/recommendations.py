"""
API endpoints for Milestone 3.1 Intelligent Recommendation Engine.
Provides lightweight suggestions, comprehensive audits, and action preview diffs.
"""

import logging
from typing import Any, Dict, Tuple
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

from backend.app.api.dependencies.auth import get_current_user_and_payload
from backend.app.api.dependencies.event_auth import enforce_event_permission
from backend.app.core.database import get_db
from backend.app.core.rate_limit import enforce_planning_rate_limit
from backend.app.models.user import User
from backend.app.planning.recommendations.engine import RecommendationCoordinator
from backend.app.planning.recommendations.schemas import (
    ActionPreviewRequest,
    ActionPreviewResponse,
    AuditRequest,
    AuditResponse,
    SuggestionRequest,
    SuggestionResponse,
)
from backend.app.schemas.collaboration import CollaboratorPermission

router = APIRouter(prefix="/recommendations", tags=["Recommendations"])


@router.post(
    "/suggestions",
    response_model=SuggestionResponse,
    status_code=status.HTTP_200_OK,
    summary="Fetch lightweight step-specific suggestions for wizard banners",
)
def get_suggestions(
    request: SuggestionRequest,
    http_request: Request,
    user_and_payload: Tuple[User, Dict[str, Any]] = Depends(get_current_user_and_payload),
    db: Session = Depends(get_db),
) -> SuggestionResponse:
    """
    Evaluates step-specific suggestions in memory from the supplied planning snapshot.
    Returns at most 2 prioritized suggestions.
    """
    enforce_event_permission(
        event_id=request.event_id,
        permission=CollaboratorPermission.VIEW,
        user_and_payload=user_and_payload,
        db=db,
    )
    enforce_planning_rate_limit(request=http_request, user_id=user_and_payload[0].id)
    try:
        return RecommendationCoordinator.get_suggestions(request=request, db=db)
    except ValueError as e:
        logger.warning("Recommendation suggestions validation error for event_id=%s: %s", request.event_id, e)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Unable to generate suggestions for the supplied planning snapshot.",
        )
    except SQLAlchemyError:
        logger.exception("Database error generating recommendations suggestions for event_id=%s", request.event_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to evaluate suggestions due to a temporary data access error.",
        )
    except Exception:
        logger.exception("Unexpected error generating recommendations suggestions for event_id=%s", request.event_id)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Unable to generate suggestions for the supplied planning snapshot.",
        )


@router.post(
    "/audit",
    response_model=AuditResponse,
    status_code=status.HTTP_200_OK,
    summary="Comprehensive on-demand recommendation audit across all event modules",
)
def get_audit(
    request: AuditRequest,
    http_request: Request,
    user_and_payload: Tuple[User, Dict[str, Any]] = Depends(get_current_user_and_payload),
    db: Session = Depends(get_db),
) -> AuditResponse:
    """
    Runs an exhaustive optimization audit on the provided planning request snapshot.
    Returns categorized recommendations with problem statements, solutions, trade-offs, and quantified evidence.
    """
    enforce_event_permission(
        event_id=request.event_id,
        permission=CollaboratorPermission.VIEW,
        user_and_payload=user_and_payload,
        db=db,
    )
    enforce_planning_rate_limit(request=http_request, user_id=user_and_payload[0].id)
    if request.planning_request.event_id != request.event_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="planning_request.event_id must match request.event_id.",
        )
    try:
        return RecommendationCoordinator.get_audit(request=request, db=db)
    except ValueError as e:
        logger.warning("Recommendation audit validation error for event_id=%s: %s", request.event_id, e)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Unable to generate recommendation audit for the supplied planning snapshot.",
        )
    except SQLAlchemyError:
        logger.exception("Database error generating recommendation audit for event_id=%s", request.event_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to evaluate recommendation audit due to a temporary data access error.",
        )
    except Exception:
        logger.exception("Unexpected error generating recommendation audit for event_id=%s", request.event_id)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Unable to generate recommendation audit for the supplied planning snapshot.",
        )


@router.post(
    "/preview",
    response_model=ActionPreviewResponse,
    status_code=status.HTTP_200_OK,
    summary="Simulate and preview a proposed recommendation action diff",
)
def preview_action(
    request: ActionPreviewRequest,
    http_request: Request,
    user_and_payload: Tuple[User, Dict[str, Any]] = Depends(get_current_user_and_payload),
    db: Session = Depends(get_db),
) -> ActionPreviewResponse:
    """
    Evaluates the proposed action diff against the current snapshot in memory.
    Detects stale states, evaluates constraints, and computes deterministic cost/waste deltas.
    """
    enforce_event_permission(
        event_id=request.event_id,
        permission=CollaboratorPermission.VIEW,
        user_and_payload=user_and_payload,
        db=db,
    )
    enforce_planning_rate_limit(request=http_request, user_id=user_and_payload[0].id)
    if request.current_planning_snapshot.event_id != request.event_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="current_planning_snapshot.event_id must match request.event_id.",
        )
    try:
        return RecommendationCoordinator.preview_action(request=request, db=db)
    except ValueError as e:
        logger.warning("Recommendation preview validation error for event_id=%s: %s", request.event_id, e)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Unable to preview recommendation action for the supplied snapshot.",
        )
    except SQLAlchemyError:
        logger.exception("Database error previewing recommendation action for event_id=%s", request.event_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to preview action due to a temporary data access error.",
        )
    except Exception:
        logger.exception("Unexpected error previewing recommendation action for event_id=%s", request.event_id)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Unable to preview recommendation action for the supplied snapshot.",
        )


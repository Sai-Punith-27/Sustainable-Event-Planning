"""
API endpoints for Milestone 3.1 Intelligent Recommendation Engine.
Provides lightweight suggestions, comprehensive audits, and action preview diffs.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.planning.recommendations.engine import RecommendationCoordinator
from backend.app.planning.recommendations.schemas import (
    ActionPreviewRequest,
    ActionPreviewResponse,
    AuditRequest,
    AuditResponse,
    SuggestionRequest,
    SuggestionResponse,
)

router = APIRouter(prefix="/recommendations", tags=["Recommendations"])


@router.post(
    "/suggestions",
    response_model=SuggestionResponse,
    status_code=status.HTTP_200_OK,
    summary="Fetch lightweight step-specific suggestions for wizard banners",
)
def get_suggestions(
    request: SuggestionRequest,
    db: Session = Depends(get_db),
) -> SuggestionResponse:
    """
    Evaluates step-specific suggestions in memory from the supplied planning snapshot.
    Returns at most 2 prioritized suggestions.
    """
    try:
        return RecommendationCoordinator.get_suggestions(request=request, db=db)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Failed to generate suggestions: {str(e)}",
        )


@router.post(
    "/audit",
    response_model=AuditResponse,
    status_code=status.HTTP_200_OK,
    summary="Comprehensive on-demand recommendation audit across all event modules",
)
def get_audit(
    request: AuditRequest,
    db: Session = Depends(get_db),
) -> AuditResponse:
    """
    Runs an exhaustive optimization audit on the provided planning request snapshot.
    Returns categorized recommendations with problem statements, solutions, trade-offs, and quantified evidence.
    """
    try:
        return RecommendationCoordinator.get_audit(request=request, db=db)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Failed to generate recommendation audit: {str(e)}",
        )


@router.post(
    "/preview",
    response_model=ActionPreviewResponse,
    status_code=status.HTTP_200_OK,
    summary="Simulate and preview a proposed recommendation action diff",
)
def preview_action(
    request: ActionPreviewRequest,
    db: Session = Depends(get_db),
) -> ActionPreviewResponse:
    """
    Evaluates the proposed action diff against the current snapshot in memory.
    Detects stale states, evaluates constraints, and computes deterministic cost/waste deltas.
    """
    try:
        return RecommendationCoordinator.preview_action(request=request, db=db)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Failed to preview action: {str(e)}",
        )


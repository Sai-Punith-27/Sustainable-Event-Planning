"""
Intelligent Recommendation Engine package for Milestone 3.1.
"""

from backend.app.planning.recommendations.schemas import (
    RecommendationActionType,
    SetMealParticipationRateAction,
    SetVegetarianRatioAction,
    TogglePackagingReusableAction,
    UpdateFoodBudgetAction,
    ProposedActionPayload,
    BasicSuggestion,
    DetailedRecommendation,
    SuggestionRequest,
    SuggestionResponse,
    AuditRequest,
    AuditResponse,
    ActionPreviewRequest,
    ActionPreviewResponse,
)
from backend.app.planning.recommendations.engine import RecommendationCoordinator

__all__ = [
    "RecommendationActionType",
    "SetMealParticipationRateAction",
    "SetVegetarianRatioAction",
    "TogglePackagingReusableAction",
    "UpdateFoodBudgetAction",
    "ProposedActionPayload",
    "BasicSuggestion",
    "DetailedRecommendation",
    "SuggestionRequest",
    "SuggestionResponse",
    "AuditRequest",
    "AuditResponse",
    "ActionPreviewRequest",
    "ActionPreviewResponse",
    "RecommendationCoordinator",
]


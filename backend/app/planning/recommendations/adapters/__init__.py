"""
Recommendation Adapters for Food and Waste domain modules.
"""

from backend.app.planning.recommendations.adapters.food_adapter import FoodRecommendationAdapter
from backend.app.planning.recommendations.adapters.waste_adapter import WasteRecommendationAdapter

__all__ = [
    "FoodRecommendationAdapter",
    "WasteRecommendationAdapter",
]


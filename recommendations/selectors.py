from django.db.models import QuerySet
from django.shortcuts import get_object_or_404

from .models import RecommendationRun


def recommendation_history(user_id: int) -> QuerySet[RecommendationRun]:
    return RecommendationRun.objects.filter(user_id=user_id)


def get_recommendation(user_id: int, run_id: int) -> RecommendationRun:
    return get_object_or_404(recommendation_history(user_id).prefetch_related("items"), pk=run_id)

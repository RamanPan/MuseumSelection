from collections.abc import Mapping
from dataclasses import asdict
from typing import Any

import numpy as np
from django.core.exceptions import ValidationError
from django.db import connection, transaction

from catalog.models import ACCESSIBILITY_FIELDS, SERVICE_FIELDS, Venue
from catalog.selectors import visit_candidates

from .domain.criteria import CRITERIA, criterion_values
from .domain.vikor import VikorResult, rank_vikor
from .explanations import assess_contributions, explain_selection
from .forms import RecommendationForm
from .models import RecommendationItem, RecommendationRun


class InvalidRecommendationParameters(ValidationError):
    def __init__(self, form: RecommendationForm) -> None:
        super().__init__(form.errors.as_data())
        self.form = form


def _read_inputs(data: Mapping[str, Any]) -> tuple[dict, list[Venue], list[dict]]:
    # A catalog import can commit between the venue query and the theme prefetch.
    with transaction.atomic(durable=True):
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        form = RecommendationForm(data)
        if not form.is_valid():
            raise InvalidRecommendationParameters(form)
        fields = form.cleaned_data
        themes = [{"id": t.pk, "code": t.code, "name": t.name} for t in fields["themes"]]
        required = [key for key in ACCESSIBILITY_FIELDS if fields[key]]
        candidates = visit_candidates(
            visit_date=fields["visit_date"], venue_type=fields["venue_type"],
            max_budget=fields["max_budget"], required_accessibility=required,
        )
        venues = []
        excluded = []
        for venue in candidates:
            reasons = []
            if not venue.has_schedule:
                reasons.append("Не задано расписание работы.")
            if not venue.themes.all():
                reasons.append("Не указаны тематики объекта.")
            if reasons:
                excluded.append({"id": venue.pk, "name": venue.name, "reasons": reasons})
            else:
                venues.append(venue)

    parameters = {
        "visit_date": fields["visit_date"].isoformat(),
        "venue_type": fields["venue_type"],
        "themes": themes,
        "max_budget": str(fields["max_budget"]) if fields["max_budget"] is not None else None,
        "desired_duration_minutes": fields["desired_duration_minutes"],
        "required_accessibility": required,
        "desired_services": [key for key in SERVICE_FIELDS if fields[key]],
        "weights": [fields[f"weight_{c.key}"] for c in CRITERIA],
        "v": float(fields["v"]),
    }
    return parameters, venues, excluded


def _evaluate(venues: list[Venue], parameters: dict) -> VikorResult:
    interests = {theme["id"] for theme in parameters["themes"]}
    rows = [
        venue_criterion_values(venue, interests, parameters["desired_duration_minutes"])
        for venue in venues
    ]
    return rank_vikor(
        [v.pk for v in venues], rows if rows else np.empty((0, len(CRITERIA))),
        parameters["weights"], [c.direction for c in CRITERIA], parameters["v"],
    )


def venue_criterion_values(
    venue: Venue, interests: set[int], desired_duration_minutes: int | None,
) -> tuple[float | None, ...]:
    return criterion_values(
        price=venue.price, rating=venue.rating, theme_ids={t.pk for t in venue.themes.all()},
        selected_theme_ids=interests, metro_distance_meters=venue.metro_distance_meters,
        visit_duration_minutes=venue.visit_duration_minutes,
        desired_duration_minutes=desired_duration_minutes,
        accessibility_score=venue.accessibility_score, services_score=venue.services_score,
    )


def _snapshot_items(
    run: RecommendationRun, venues: list[Venue], result: VikorResult,
) -> list[RecommendationItem]:
    positions = [
        {venue_id: place for place, venue_id in enumerate(order, start=1)}
        for order in (result.rank_s, result.rank_r, result.rank_q)
    ]
    compromise = set(result.compromise_ids)
    items = []
    for i, (venue, venue_id) in enumerate(zip(venues, result.ids, strict=True)):
        if venue.pk != venue_id:
            raise ValueError("VIKOR result IDs must match the candidate rows")
        available = [field for field in SERVICE_FIELDS if getattr(venue, field)]
        deviations = result.deviations[i].tolist()
        items.append(RecommendationItem(
            run=run, venue_id=venue_id, name=venue.name, venue_type=venue.kind,
            available_services=available,
            matched_services=[key for key in run.parameters["desired_services"] if key in available],
            values=result.matrix[i].tolist(), deviations=deviations,
            assessments=assess_contributions(deviations, run.criteria),
            s=float(result.s[i]), r=float(result.r[i]), q=float(result.q[i]),
            rank_s=positions[0][venue_id], rank_r=positions[1][venue_id], rank_q=positions[2][venue_id],
            is_compromise=venue_id in compromise,
        ))
    return items


def generate_recommendations(user_id: int, data: Mapping[str, Any]) -> RecommendationRun:
    """Validate a full selection form and persist its result for the authenticated owner."""
    parameters, venues, excluded = _read_inputs(data)
    result = _evaluate(venues, parameters)
    criteria = []
    for i, criterion in enumerate(CRITERIA):
        best = float(result.best[i]) if venues else None
        worst = float(result.worst[i]) if venues else None
        criteria.append({
            **asdict(criterion), "weight": float(result.weights[i]), "best": best, "worst": worst,
            "constant": best is not None and best == worst,
        })
    run = RecommendationRun(
        user_id=user_id, parameters=parameters, criteria=criteria, excluded=excluded,
        dq=result.dq, c1=result.c1, c2=result.c2, summary=explain_selection(result),
    )
    items = _snapshot_items(run, venues, result)
    with transaction.atomic():
        run.save()
        RecommendationItem.objects.bulk_create(items)
    return run

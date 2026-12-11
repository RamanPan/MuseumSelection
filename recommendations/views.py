from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.timezone import localdate
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from catalog.forms import COMPARISON_LIMIT, comparison_ids
from catalog.selectors import comparison_venues
from preferences.services import comparison_preferences, get_preference_parameters

from .domain.criteria import CRITERIA
from .forms import RecommendationForm
from .presentation import result_context
from .selectors import get_recommendation, recommendation_history
from .services import InvalidRecommendationParameters, generate_recommendations, venue_criterion_values


@never_cache
@login_required
@require_http_methods(["GET", "HEAD", "POST"])
def setup(request: HttpRequest) -> HttpResponse:
    if request.method == "POST":
        try:
            run = generate_recommendations(request.user.pk, request.POST)
        except InvalidRecommendationParameters as error:
            form = error.form
        else:
            return redirect("recommendations:detail", run_id=run.pk)
    else:
        initial = get_preference_parameters(request.user.pk) | {"visit_date": localdate()}
        form = RecommendationForm(initial=initial)
    return render(request, "recommendations/setup.html", {"form": form})


@never_cache
@login_required
@require_safe
def repeat(request: HttpRequest, run_id: int) -> HttpResponse:
    run = get_recommendation(request.user.pk, run_id)
    form, missing_themes = RecommendationForm.from_snapshot(run.parameters)
    return render(request, "recommendations/setup.html", {
        "form": form, "source_run": run, "missing_themes": missing_themes,
    })


@never_cache
@login_required
@require_safe
def detail(request: HttpRequest, run_id: int) -> HttpResponse:
    run = get_recommendation(request.user.pk, run_id)
    return render(request, "recommendations/detail.html", result_context(run, request.GET.get("sort", "q")))


@never_cache
@login_required
@require_safe
def history(request: HttpRequest) -> HttpResponse:
    runs = recommendation_history(request.user.pk)
    page = Paginator(runs, 12).get_page(request.GET.get("page"))
    return render(request, "recommendations/history.html", {"page": page})


@never_cache
@require_safe
def compare(request: HttpRequest) -> HttpResponse:
    ids, selection_error = comparison_ids(request.GET.getlist("id"))
    venues = comparison_venues(ids)
    rows = []
    personal_values_missing = False
    if len(venues) >= 2:
        interests, duration = (set(), None)
        if request.user.is_authenticated:
            interests, duration = comparison_preferences(request.user.pk)
        values = [venue_criterion_values(venue, interests, duration) for venue in venues]
        unavailable = {}
        if not interests:
            unavailable["themes"] = "Расчёт недоступен: не выбраны интересующие тематики."
        if duration is None:
            unavailable["duration"] = "Расчёт недоступен: не задана желаемая продолжительность."
        personal_values_missing = bool(unavailable)
        rows = [
            (criterion, column, unavailable.get(criterion.key, ""))
            for criterion, column in zip(CRITERIA, zip(*values, strict=True), strict=True)
        ]
    query = urlencode([("id", venue.pk) for venue in venues])
    return render(request, "recommendations/compare.html", {
        "venues": venues,
        "rows": rows,
        "personal_values_missing": personal_values_missing,
        "missing_venues": len(venues) != len(ids),
        "selection_error": selection_error,
        "comparison_limit": COMPARISON_LIMIT,
        "catalog_url": reverse("catalog:index") + (f"?{query}" if query else ""),
    })

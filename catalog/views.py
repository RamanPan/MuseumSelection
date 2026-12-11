from django.core.paginator import Paginator
from django.db.models import Exists, OuterRef, QuerySet
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from .forms import COMPARISON_LIMIT, CatalogFilterForm, comparison_ids, feature_label
from .models import ACCESSIBILITY_FIELDS, SERVICE_FIELDS, Venue, Weekday
from .selectors import catalog_venues, venue_cards

CATALOG_PAGE_SIZE = 12


def _with_favorite_status(request: HttpRequest, venues: QuerySet[Venue]) -> QuerySet[Venue]:
    if request.user.is_authenticated:
        favorites = request.user.favorite_set.filter(venue_id=OuterRef("pk"))
        venues = venues.annotate(is_favorite=Exists(favorites))
    return venues


@require_safe
def home(request: HttpRequest) -> HttpResponse:
    featured = venue_cards(Venue.objects.order_by("-rating", "name", "pk"))[:3]
    return render(request, "home.html", {"featured": featured})


@never_cache
@require_safe
def index(request: HttpRequest) -> HttpResponse:
    form = CatalogFilterForm(request.GET)
    venues = catalog_venues(form.cleaned_data) if form.is_valid() else Venue.objects.none()
    venues = _with_favorite_status(request, venues)
    page = Paginator(venues, CATALOG_PAGE_SIZE).get_page(request.GET.get("page"))
    selected_ids, selection_error = comparison_ids(request.GET.getlist("id"))
    visible_ids = {venue.pk for venue in page}
    return render(request, "catalog/index.html", {
        "form": form,
        "page": page,
        "selected_ids": selected_ids,
        "other_selected_ids": [pk for pk in selected_ids if pk not in visible_ids],
        "selection_error": selection_error,
        "comparison_limit": COMPARISON_LIMIT,
    })


@never_cache
@require_safe
def detail(request: HttpRequest, venue_id: int) -> HttpResponse:
    venues = _with_favorite_status(
        request, Venue.objects.prefetch_related("themes", "photos", "opening_intervals"),
    )
    venue = get_object_or_404(venues, pk=venue_id)
    schedule = {}
    for interval in venue.opening_intervals.all():
        schedule.setdefault(interval.weekday, []).append(
            f"{interval.opens_at:%H:%M}–{interval.closes_at:%H:%M}"
        )
    return render(request, "catalog/detail.html", {
        "venue": venue,
        "schedule": [(day.label, schedule.get(day, [])) for day in Weekday] if schedule else [],
        "accessibility": [(feature_label(key), getattr(venue, key)) for key in ACCESSIBILITY_FIELDS],
        "services": [(feature_label(key), getattr(venue, key)) for key in SERVICE_FIELDS],
    })

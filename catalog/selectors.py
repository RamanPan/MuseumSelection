from datetime import date
from decimal import Decimal

from django.db.models import Exists, Min, OuterRef, Q, QuerySet, Subquery

from .models import ACCESSIBILITY_FIELDS, OpeningInterval, Photo, Venue, VenueType

SORT_OPTIONS = {
    "name": ("По названию", ("name",)),
    "price": ("Сначала дешевле", ("price", "name")),
    "-price": ("Сначала дороже", ("-price", "name")),
    "-rating": ("Сначала высокий рейтинг", ("-rating", "name")),
    "kind": ("По типу", ("kind", "name")),
    "theme": ("По тематике", ("first_theme", "name")),
    "metro": ("Ближе к метро", ("metro_distance_meters", "name")),
    "duration": ("По длительности посещения", ("visit_duration_minutes", "name")),
}


def venue_cards(venues: QuerySet[Venue]) -> QuerySet[Venue]:
    cover = Photo.objects.filter(venue_id=OuterRef("pk")).order_by("position", "pk")
    return venues.annotate(cover_url=Subquery(cover.values("url")[:1])).prefetch_related("themes")


def catalog_venues(filters: dict) -> QuerySet[Venue]:
    venues = Venue.objects.all()
    if filters["q"]:
        venues = venues.filter(name__icontains=filters["q"])
    if filters["kind"]:
        venues = venues.filter(kind=filters["kind"])
    if filters["theme"]:
        matching_themes = Venue.themes.through.objects.filter(
            venue_id=OuterRef("pk"), theme_id=filters["theme"].pk,
        )
        venues = venues.filter(Exists(matching_themes))
    for key, lookup in (("min_price", "price__gte"), ("max_price", "price__lte")):
        if filters[key] is not None:
            venues = venues.filter(**{lookup: filters[key]})
    venues = venues.filter(**dict.fromkeys(filters["accessibility"] + filters["services"], True))

    sort = filters["sort"] or "name"
    if sort == "theme":
        venues = venues.annotate(first_theme=Min("themes__name"))
    return venue_cards(venues.order_by(*SORT_OPTIONS[sort][1], "pk"))


def comparison_venues(ids: list[int]) -> list[Venue]:
    venues = Venue.objects.prefetch_related("themes").in_bulk(ids)
    return [venues[pk] for pk in ids if pk in venues]


def existing_venue_ids(ids: list[int]) -> set[int]:
    return set(Venue.objects.filter(pk__in=ids).values_list("pk", flat=True))


def visit_candidates(
    *, visit_date: date, venue_type: str, max_budget: Decimal | None,
    required_accessibility: list[str],
) -> QuerySet[Venue]:
    """Include missing schedules for diagnostics, skip known closed days."""
    intervals = OpeningInterval.objects.filter(venue_id=OuterRef("pk"))
    candidates = Venue.objects.filter(
        Q(kind=VenueType.MUSEUM) | Q(exhibition_start__lte=visit_date, exhibition_end__gte=visit_date),
        **{field: True for field in ACCESSIBILITY_FIELDS if field in required_accessibility},
    ).annotate(has_schedule=Exists(intervals)).filter(
        Q(has_schedule=False) | Exists(intervals.filter(weekday=visit_date.isoweekday()))
    )
    if venue_type:
        candidates = candidates.filter(kind=venue_type)
    if max_budget is not None:
        candidates = candidates.filter(price__lte=max_budget)
    return candidates.order_by("pk").prefetch_related("themes")

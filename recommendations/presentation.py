from datetime import date

from catalog.models import ACCESSIBILITY_FIELDS, SERVICE_FIELDS, Venue, VenueType
from catalog.selectors import existing_venue_ids

from .models import RecommendationRun


RANK_ORDERS = {"q": "rank_q", "s": "rank_s", "r": "rank_r"}


def _feature_labels(keys: list[str], allowed: tuple[str, ...]) -> list[str]:
    return [str(Venue._meta.get_field(key).verbose_name) for key in keys if key in allowed]


def result_context(run: RecommendationRun, order: str) -> dict:
    items = list(run.items.all())
    current_ids = existing_venue_ids([item.venue_id for item in items])
    kinds = dict(VenueType.choices)
    parameters = run.parameters
    order = order if order in RANK_ORDERS else "q"
    rows = [
        {
            "item": item,
            "kind": kinds.get(item.venue_type, item.venue_type),
            "in_catalog": item.venue_id in current_ids,
            "matched_services": _feature_labels(item.matched_services, SERVICE_FIELDS),
            "criteria": list(zip(run.criteria, item.values, item.deviations, item.assessments, strict=True)),
        }
        for item in items
    ]
    return {
        "run": run,
        "visit_date": date.fromisoformat(parameters["visit_date"]),
        "venue_type": kinds.get(parameters["venue_type"], "Любой тип"),
        "accessibility": _feature_labels(parameters["required_accessibility"], ACCESSIBILITY_FIELDS),
        "services": _feature_labels(parameters["desired_services"], SERVICE_FIELDS),
        "criteria_weights": zip(run.criteria, parameters["weights"], strict=True),
        "rows": rows,
        "ranked_rows": sorted(rows, key=lambda row: getattr(row["item"], RANK_ORDERS[order])),
        "order": order,
        "rank_orders": RANK_ORDERS,
        "compromises": [row for row in rows if row["item"].is_compromise],
        "chart_data": [
            {"rank": item.rank_q, "name": item.name, "q": item.q, "s": item.s, "r": item.r,
             "recommended": item.is_compromise}
            for item in items
        ] if len(items) > 1 else [],
    }

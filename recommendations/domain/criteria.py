"""Museum decision criteria, in the order used by the decision matrix."""

from collections.abc import Set
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Criterion:
    key: str
    label: str
    unit: str
    direction: str


CRITERIA = (
    Criterion("price", "Стоимость посещения", "₽", "min"),
    Criterion("rating", "Рейтинг посетителей", "балл", "max"),
    Criterion("themes", "Соответствие тематическим интересам", "%", "max"),
    Criterion("transport", "Расстояние до метро", "м", "min"),
    Criterion("duration", "Отклонение от желаемой продолжительности", "мин", "min"),
    Criterion("accessibility", "Доступность для маломобильных посетителей", "балл", "max"),
    Criterion("services", "Дополнительные услуги", "балл", "max"),
)


def criterion_values(
    *, price: Decimal, rating: Decimal, theme_ids: Set[int], selected_theme_ids: Set[int],
    metro_distance_meters: int, visit_duration_minutes: int, desired_duration_minutes: int | None,
    accessibility_score: int, services_score: int,
) -> tuple[float | None, ...]:
    match_percent = (
        100 * len(theme_ids & selected_theme_ids) / len(selected_theme_ids)
        if selected_theme_ids else 0
    )
    duration_deviation = (
        abs(visit_duration_minutes - desired_duration_minutes)
        if desired_duration_minutes is not None else None
    )
    return (float(price), float(rating), match_percent, metro_distance_meters,
            duration_deviation, accessibility_score, services_score)

from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q

from catalog.models import ACCESSIBILITY_FIELDS, SERVICE_FIELDS, VenueType

WEIGHT_FIELDS = (
    "weight_price",
    "weight_rating",
    "weight_themes",
    "weight_transport",
    "weight_duration",
    "weight_accessibility",
    "weight_services",
)
WEIGHT_RANGE = (0, 10)
POSITIVE_WEIGHT_MESSAGE = "Укажите ненулевой вес хотя бы для одного критерия."
PREFERENCE_FIELDS = (
    "themes",
    "venue_type",
    "max_budget",
    "desired_duration_minutes",
    *ACCESSIBILITY_FIELDS,
    *SERVICE_FIELDS,
    *WEIGHT_FIELDS,
    "v",
)


def weight_field(label: str) -> models.PositiveSmallIntegerField:
    return models.PositiveSmallIntegerField(
        label,
        default=1,
        validators=[MinValueValidator(WEIGHT_RANGE[0]), MaxValueValidator(WEIGHT_RANGE[1])],
    )


class Preference(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="preference"
    )
    themes = models.ManyToManyField("catalog.Theme", verbose_name="интересующие тематики", blank=True)
    venue_type = models.CharField(
        "тип культурного объекта", max_length=10, choices=VenueType, blank=True
    )
    max_budget = models.DecimalField(
        "максимальный бюджет, ₽",
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
        help_text="Оставьте поле пустым, если бюджет не ограничен. Укажите 0 для бесплатных посещений.",
    )
    desired_duration_minutes = models.PositiveIntegerField(
        "желаемая продолжительность, мин",
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
    )
    accessible_entrance = models.BooleanField("доступный вход", default=False)
    accessible_between_floors = models.BooleanField("доступ между этажами", default=False)
    accessible_restroom = models.BooleanField("адаптированный санузел", default=False)
    accessible_main_exhibitions = models.BooleanField("доступность основных экспозиций", default=False)
    audio_guide = models.BooleanField("аудиогид", default=False)
    guided_tours = models.BooleanField("экскурсии", default=False)
    interactive_exhibitions = models.BooleanField("интерактивные экспозиции", default=False)
    educational_events = models.BooleanField("образовательные мероприятия", default=False)
    workshops = models.BooleanField("мастер-классы", default=False)
    weight_price = weight_field("Стоимость посещения")
    weight_rating = weight_field("Рейтинг посетителей")
    weight_themes = weight_field("Соответствие интересам")
    weight_transport = weight_field("Расстояние до метро")
    weight_duration = weight_field("Соответствие желаемой продолжительности")
    weight_accessibility = weight_field("Доступность для маломобильных посетителей")
    weight_services = weight_field("Дополнительные услуги")
    v = models.DecimalField(
        "параметр компромисса v",
        max_digits=3,
        decimal_places=2,
        default=Decimal("0.50"),
        validators=[MinValueValidator(0), MaxValueValidator(1)],
    )

    class Meta:
        verbose_name = "предпочтения пользователя"
        verbose_name_plural = "предпочтения пользователей"
        constraints = [
            models.CheckConstraint(
                condition=Q(venue_type__in=("", *VenueType.values)),
                name="preferences_venue_type_valid",
            ),
            models.CheckConstraint(
                condition=Q(max_budget__gte=0, max_budget__lt=100_000_000),
                name="preferences_budget_range",
            ),
            models.CheckConstraint(
                condition=Q(desired_duration_minutes__gt=0),
                name="preferences_duration_positive",
            ),
            models.CheckConstraint(
                condition=Q(**{f"{field}__range": WEIGHT_RANGE for field in WEIGHT_FIELDS}),
                name="preferences_weights_range",
            ),
            models.CheckConstraint(
                condition=~Q(**dict.fromkeys(WEIGHT_FIELDS, 0)),
                name="preferences_nonzero_weight",
                violation_error_message=POSITIVE_WEIGHT_MESSAGE,
            ),
            models.CheckConstraint(condition=Q(v__range=(0, 1)), name="preferences_v_range"),
        ]

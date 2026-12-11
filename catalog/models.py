from django.core.validators import MaxValueValidator, MinValueValidator, URLValidator
from django.db import models
from django.db.models import F, Q


ACCESSIBILITY_FIELDS = (
    "accessible_entrance",
    "accessible_between_floors",
    "accessible_restroom",
    "accessible_main_exhibitions",
)
SERVICE_FIELDS = (
    "audio_guide",
    "guided_tours",
    "interactive_exhibitions",
    "educational_events",
    "workshops",
)
HTTP_URL = URLValidator(schemes=["http", "https"], message="Укажите ссылку HTTP или HTTPS.")


class VenueType(models.TextChoices):
    MUSEUM = "museum", "Музей"
    EXHIBITION = "exhibition", "Выставка"


class Weekday(models.IntegerChoices):
    MONDAY = 1, "Понедельник"
    TUESDAY = 2, "Вторник"
    WEDNESDAY = 3, "Среда"
    THURSDAY = 4, "Четверг"
    FRIDAY = 5, "Пятница"
    SATURDAY = 6, "Суббота"
    SUNDAY = 7, "Воскресенье"


class Theme(models.Model):
    code = models.SlugField("код", max_length=50, unique=True)
    name = models.CharField("название", max_length=100, unique=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "тематика"
        verbose_name_plural = "тематики"

    def __str__(self) -> str:
        return self.name


class Venue(models.Model):
    catalog_key = models.SlugField(
        "ключ каталога",
        max_length=100,
        unique=True,
        help_text="Стабильный идентификатор карточки для повторного импорта CSV.",
    )
    name = models.CharField("название", max_length=255)
    kind = models.CharField("тип", max_length=10, choices=VenueType)
    description = models.TextField("описание")
    themes = models.ManyToManyField(Theme, verbose_name="тематики", related_name="venues")
    address = models.CharField("адрес", max_length=255)
    website_url = models.URLField("официальный сайт", max_length=500, validators=[HTTP_URL])
    price = models.DecimalField(
        "стоимость посещения, ₽",
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(0)],
    )
    rating = models.DecimalField(
        "рейтинг посетителей",
        max_digits=3,
        decimal_places=2,
        validators=[MinValueValidator(1), MaxValueValidator(5)],
    )
    exhibition_start = models.DateField("начало выставки", null=True, blank=True)
    exhibition_end = models.DateField("конец выставки", null=True, blank=True)
    visit_duration_minutes = models.PositiveIntegerField(
        "продолжительность посещения, мин", validators=[MinValueValidator(1)]
    )
    metro_distance_meters = models.PositiveIntegerField("расстояние до метро, м")
    accessible_entrance = models.BooleanField("доступный вход")
    accessible_between_floors = models.BooleanField("доступ между этажами")
    accessible_restroom = models.BooleanField("адаптированный санузел")
    accessible_main_exhibitions = models.BooleanField("доступность основных экспозиций")
    audio_guide = models.BooleanField("аудиогид")
    guided_tours = models.BooleanField("экскурсии")
    interactive_exhibitions = models.BooleanField("интерактивные экспозиции")
    educational_events = models.BooleanField("образовательные мероприятия")
    workshops = models.BooleanField("мастер-классы")

    class Meta:
        ordering = ["name", "pk"]
        verbose_name = "культурный объект"
        verbose_name_plural = "культурные объекты"
        indexes = [models.Index(fields=["price"], name="catalog_venue_price_idx")]
        constraints = [
            models.CheckConstraint(
                condition=Q(price__gte=0, price__lt=100_000_000),
                name="catalog_venue_price_range",
            ),
            models.CheckConstraint(
                condition=Q(rating__gte=1, rating__lte=5), name="catalog_venue_rating_1_5"
            ),
            models.CheckConstraint(
                condition=Q(visit_duration_minutes__gt=0), name="catalog_venue_duration_gt_0"
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        kind=VenueType.MUSEUM,
                        exhibition_start__isnull=True,
                        exhibition_end__isnull=True,
                    )
                    | Q(
                        kind=VenueType.EXHIBITION,
                        exhibition_start__isnull=False,
                        exhibition_end__isnull=False,
                        exhibition_start__lte=F("exhibition_end"),
                    )
                ),
                name="catalog_venue_kind_and_dates",
                violation_error_message=(
                    "Для музея оставьте даты пустыми. "
                    "Для выставки укажите обе даты, причём начало должно быть не позже конца."
                ),
            ),
        ]

    @property
    def accessibility_score(self) -> int:
        return sum(getattr(self, field) for field in ACCESSIBILITY_FIELDS)

    @property
    def services_score(self) -> int:
        return sum(getattr(self, field) for field in SERVICE_FIELDS)

    def __str__(self) -> str:
        return self.name


class OpeningInterval(models.Model):
    venue = models.ForeignKey(
        Venue, on_delete=models.CASCADE, related_name="opening_intervals", verbose_name="объект"
    )
    weekday = models.PositiveSmallIntegerField("день недели", choices=Weekday)
    opens_at = models.TimeField("открытие")
    closes_at = models.TimeField("закрытие")

    class Meta:
        ordering = ["weekday", "opens_at"]
        verbose_name = "интервал работы"
        verbose_name_plural = "интервалы работы"
        constraints = [
            models.CheckConstraint(
                condition=Q(weekday__range=(Weekday.MONDAY, Weekday.SUNDAY)),
                name="catalog_opening_weekday_1_7",
            ),
            models.CheckConstraint(
                condition=Q(opens_at__lt=F("closes_at")),
                name="catalog_opening_time_order",
                violation_error_message="Время открытия должно быть раньше времени закрытия.",
            ),
            models.UniqueConstraint(
                fields=["venue", "weekday", "opens_at"],
                name="catalog_opening_unique_start",
                # Inline edits can exchange the start times of two existing rows.
                deferrable=models.Deferrable.DEFERRED,
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_weekday_display()} {self.opens_at:%H:%M}–{self.closes_at:%H:%M}"


class Photo(models.Model):
    venue = models.ForeignKey(
        Venue, on_delete=models.CASCADE, related_name="photos", verbose_name="объект"
    )
    url = models.URLField("ссылка на фотографию", max_length=500, validators=[HTTP_URL])
    position = models.PositiveIntegerField("позиция")

    class Meta:
        ordering = ["position"]
        verbose_name = "фотография"
        verbose_name_plural = "фотографии"
        constraints = [
            models.UniqueConstraint(
                fields=["venue", "position"],
                name="catalog_photo_unique_position",
                deferrable=models.Deferrable.DEFERRED,
            ),
        ]

    def __str__(self) -> str:
        return self.url

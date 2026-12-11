import os
from argparse import ArgumentParser

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from catalog.models import ACCESSIBILITY_FIELDS, Theme, VenueType
from catalog.services import import_venues
from preferences.forms import PreferenceForm
from preferences.models import WEIGHT_FIELDS, Preference


PRESETS = {
    "budget": {
        "venue_type": VenueType.MUSEUM,
        "max_budget": 350,
        "desired_duration_minutes": 60,
        "weight_price": 10,
    },
    "interests": {
        "venue_type": VenueType.EXHIBITION,
        "themes": ("science", "technology"),
        "desired_duration_minutes": 90,
        "weight_themes": 10,
        "interactive_exhibitions": True,
    },
    "access": {
        "venue_type": VenueType.MUSEUM,
        "max_budget": 800,
        "desired_duration_minutes": 120,
        "weight_transport": 10,
        "weight_services": 8,
        **dict.fromkeys(ACCESSIBILITY_FIELDS, True),
    },
    "priorities": {
        "venue_type": VenueType.MUSEUM,
        "desired_duration_minutes": 90,
        "weight_price": 10,
    },
    "compromise": {
        "venue_type": VenueType.EXHIBITION,
        "max_budget": 600,
        "desired_duration_minutes": 75,
        "weight_price": 10,
        "weight_rating": 10,
    },
    "empty": {
        "venue_type": VenueType.EXHIBITION,
        "max_budget": 0,
        "desired_duration_minutes": 60,
        "weight_price": 10,
    },
}


def _ensure_admin() -> None:
    password = os.getenv("DEMO_ADMIN_PASSWORD")
    if not password:
        raise CommandError("Задайте DEMO_ADMIN_PASSWORD для первичной настройки администратора.")

    admin, _ = get_user_model().objects.select_for_update().get_or_create(
        username="admin",
        defaults={
            "password": lambda: make_password(password),
            "is_staff": True,
            "is_superuser": True,
        },
    )
    if not (admin.is_active and admin.is_staff and admin.is_superuser):
        raise CommandError("Имя «admin» занято учётной записью без прав активного администратора.")


def _seed_preferences(password: str | None) -> None:
    user_model = get_user_model()
    themes = dict(Theme.objects.values_list("code", "pk"))
    for key, preset in PRESETS.items():
        username = f"demo-spb-{key}"
        email = f"{username}@example.invalid"
        user, _ = user_model.objects.select_for_update().get_or_create(
            username=username, defaults={"email": email, "password": make_password(None)},
        )
        if user.email != email or user.is_staff or user.is_superuser:
            raise CommandError(f"Имя «{username}» занято другой учётной записью.")
        if password and not user.check_password(password):
            user.set_password(password)
            user.save(update_fields=["password"])

        data = dict.fromkeys(WEIGHT_FIELDS, 0) | {"v": "0.50"} | preset
        data["themes"] = [themes[code] for code in preset.get("themes", ())]
        preference, _ = Preference.objects.get_or_create(user=user)
        form = PreferenceForm(data, instance=preference)
        if not form.is_valid():
            raise CommandError(f"Профиль «{username}»: {form.errors.as_text()}")
        form.save()


class Command(BaseCommand):
    help = "Наполняет каталог учебными карточками Санкт-Петербурга и сохраняет предпочтения демопрофилей."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument(
            "--bootstrap",
            action="store_true",
            help="Создаёт администратора admin и заполняет демонстрационную базу при первом запуске.",
        )

    def handle(self, *args, **options) -> None:
        csv_path = settings.BASE_DIR / "docs" / "demo-catalog.csv"
        try:
            with transaction.atomic():
                if options["bootstrap"]:
                    _ensure_admin()
                    if Preference.objects.filter(
                        user__username__in=[f"demo-spb-{key}" for key in PRESETS],
                        user__email__endswith="@example.invalid",
                    ).exists():
                        self.stdout.write("Демонстрационные данные уже загружены.")
                        return
                with csv_path.open(encoding="utf-8-sig", newline="") as source:
                    count = import_venues(source)
                _seed_preferences(os.getenv("DEMO_PASSWORD"))
        except ValidationError as error:
            raise CommandError("\n".join(error.messages)) from error
        except (OSError, UnicodeDecodeError) as error:
            raise CommandError(f"Не удалось прочитать демонстрационный CSV: {error}") from error
        self.stdout.write(self.style.SUCCESS(f"Объектов: {count}. Демопрофилей: {len(PRESETS)}."))

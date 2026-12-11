from collections.abc import Mapping
from typing import Any

from django.db import transaction

from profiles.events import UserRegistered

from .models import PREFERENCE_FIELDS, Preference


def get_preferences(user_id: int) -> Preference:
    preferences, _ = Preference.objects.get_or_create(user_id=user_id)
    return preferences


def comparison_preferences(user_id: int) -> tuple[set[int], int | None]:
    preference = Preference.objects.prefetch_related("themes").filter(user_id=user_id).first()
    if preference is None:
        return set(), None
    return {theme.pk for theme in preference.themes.all()}, preference.desired_duration_minutes


def initialize_registered_user(event: UserRegistered) -> None:
    get_preferences(event.user_id)


@transaction.atomic
def get_preference_parameters(user_id: int) -> dict[str, Any]:
    """Read scalar defaults and theme IDs from the same saved edit."""
    preference, _ = Preference.objects.select_for_update().get_or_create(user_id=user_id)
    parameters = {key: getattr(preference, key) for key in PREFERENCE_FIELDS if key != "themes"}
    parameters["themes"] = list(preference.themes.values_list("pk", flat=True))
    return parameters


@transaction.atomic
def save_preferences(user_id: int, cleaned_data: Mapping[str, Any]) -> None:
    """Save validated form data as one update, including themes."""
    preferences, _ = Preference.objects.select_for_update().get_or_create(user_id=user_id)
    fields = [field for field in PREFERENCE_FIELDS if field != "themes"]
    for field in fields:
        setattr(preferences, field, cleaned_data[field])
    preferences.save(update_fields=fields)
    preferences.themes.set(cleaned_data["themes"])

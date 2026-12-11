from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import Client, TestCase
from django.urls import reverse

from catalog.models import ACCESSIBILITY_FIELDS, SERVICE_FIELDS, Theme, VenueType

from .forms import PreferenceForm
from .models import POSITIVE_WEIGHT_MESSAGE, WEIGHT_FIELDS, Preference
from .services import get_preferences, save_preferences

User = get_user_model()


def preference_data(**overrides) -> dict:
    return {
        "venue_type": "",
        "max_budget": "",
        "desired_duration_minutes": "",
        **dict.fromkeys(WEIGHT_FIELDS, "1"),
        "v": "0.5",
        **overrides,
    }


class PreferenceInitializationTests(TestCase):
    def test_command_created_account_gets_defaults_and_initialization_is_idempotent(self) -> None:
        with patch.dict("os.environ", {"DJANGO_SUPERUSER_PASSWORD": "distant-Tram!47"}):
            call_command(
                "createsuperuser",
                username="command-user",
                email="command@example.com",
                interactive=False,
                stdout=StringIO(),
            )
        user = User.objects.get(username="command-user")
        self.client.force_login(user)
        url = reverse("preferences:edit")
        self.assertContains(self.client.get(url), "Предпочтения")

        preferences = Preference.objects.get(user=user)
        self.assertEqual(preferences.venue_type, "")
        self.assertIsNone(preferences.max_budget)
        self.assertIsNone(preferences.desired_duration_minutes)
        self.assertFalse(preferences.themes.exists())
        self.assertFalse(any(
            getattr(preferences, field) for field in ACCESSIBILITY_FIELDS + SERVICE_FIELDS
        ))
        self.assertEqual([getattr(preferences, field) for field in WEIGHT_FIELDS], [1] * 7)
        self.assertEqual(preferences.v, Decimal("0.50"))

        preferences.weight_price = 6
        preferences.save(update_fields=["weight_price"])
        self.assertEqual(self.client.get(url).context["form"]["weight_price"].value(), 6)
        self.assertEqual(get_preferences(user.pk).pk, preferences.pk)

    def test_admin_created_account_can_save_preferences_before_first_get(self) -> None:
        admin = User.objects.create_superuser(username="admin")
        self.client.force_login(admin)
        response = self.client.post(
            reverse("admin:auth_user_add"),
            {
                "username": "admin-created",
                "usable_password": "true",
                "password1": "distant-Tram!47",
                "password2": "distant-Tram!47",
                "_save": "1",
            },
        )
        user = User.objects.get(username="admin-created")
        self.assertRedirects(response, reverse("admin:auth_user_change", args=[user.pk]))
        self.client.force_login(user)
        response = self.client.post(reverse("preferences:edit"), preference_data(max_budget="800"))

        self.assertRedirects(response, reverse("profiles:detail"))
        self.assertEqual(Preference.objects.get(user=user).max_budget, Decimal("800.00"))


class PreferenceTests(TestCase):
    password = "trolley-Excursion!216"

    @classmethod
    def setUpTestData(cls) -> None:
        cls.user = User.objects.create_user(username="visitor", password=cls.password)
        cls.other = User.objects.create_user(username="other")
        cls.theme = Theme.objects.get(code="history")
        cls.other_theme = Theme.objects.get(code="art")

    def test_saves_all_fields_and_restores_them_after_login(self) -> None:
        self.client.force_login(self.user)
        url = reverse("preferences:edit")
        weights = dict.fromkeys(WEIGHT_FIELDS, "0")
        weights["weight_services"] = "10"
        flags = dict.fromkeys(ACCESSIBILITY_FIELDS + SERVICE_FIELDS, "on")
        response = self.client.post(
            url,
            preference_data(
                themes=[self.theme.pk, self.other_theme.pk],
                venue_type=VenueType.EXHIBITION,
                max_budget="0",
                desired_duration_minutes="1",
                v="1",
                **flags,
                **weights,
            ),
        )
        self.assertRedirects(response, reverse("profiles:detail"))
        self.client.post(reverse("logout"))
        self.assertTrue(self.client.login(username=self.user.username, password=self.password))
        response = self.client.get(url)
        saved = response.context["form"].instance
        self.assertEqual(set(saved.themes.all()), {self.theme, self.other_theme})
        self.assertEqual(saved.venue_type, VenueType.EXHIBITION)
        self.assertEqual(saved.max_budget, Decimal("0"))
        self.assertEqual(saved.desired_duration_minutes, 1)
        self.assertEqual(saved.v, Decimal("1"))
        self.assertTrue(all(getattr(saved, field) for field in flags))
        self.assertEqual(
            [getattr(saved, field) for field in WEIGHT_FIELDS], [0, 0, 0, 0, 0, 0, 10]
        )

        self.assertRedirects(
            self.client.post(url, preference_data(v="0")), reverse("profiles:detail")
        )
        saved.refresh_from_db()
        self.assertFalse(saved.themes.exists())
        self.assertFalse(any(getattr(saved, field) for field in flags))
        self.assertIsNone(saved.max_budget)
        self.assertIsNone(saved.desired_duration_minutes)
        self.assertEqual(saved.v, Decimal("0"))

    def test_validation_rejects_bad_fields_and_leaves_existing_preferences_intact(self) -> None:
        saved = get_preferences(self.user.pk)
        self.client.force_login(self.user)
        url = reverse("preferences:edit")
        cases = [
            ("max_budget", "-0.01"),
            ("max_budget", "100000000"),
            ("desired_duration_minutes", "0"),
            ("venue_type", "invalid"),
            ("themes", ["999999"]),
            ("weight_price", "-1"),
            ("weight_rating", "11"),
            ("weight_transport", "1.5"),
            ("v", "-0.01"),
            ("v", "1.01"),
        ]
        for field, value in cases:
            with self.subTest(field=field, value=value):
                response = self.client.post(url, preference_data(**{field: value}))
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].has_error(field))

        response = self.client.post(url, preference_data(**dict.fromkeys(WEIGHT_FIELDS, "0")))
        self.assertContains(response, POSITIVE_WEIGHT_MESSAGE)
        saved.refresh_from_db()
        self.assertEqual([getattr(saved, field) for field in WEIGHT_FIELDS], [1] * 7)
        self.assertEqual(saved.v, Decimal("0.50"))
        self.assertIsNone(saved.max_budget)

    def test_database_enforces_weight_invariants_outside_the_form(self) -> None:
        saved = get_preferences(self.user.pk)
        for weights in ({"weight_price": 11}, dict.fromkeys(WEIGHT_FIELDS, 0)):
            with self.subTest(weights=weights):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    Preference.objects.filter(pk=saved.pk).update(**weights)

    def test_scalar_values_and_themes_roll_back_together(self) -> None:
        saved = get_preferences(self.user.pk)
        saved.themes.add(self.theme)
        form = PreferenceForm(preference_data(max_budget="500", themes=[self.other_theme.pk]))
        self.assertTrue(form.is_valid(), form.errors)

        manager = Preference.themes.related_manager_cls
        set_themes = manager.set

        def fail_after_setting_themes(related_manager, themes) -> None:
            set_themes(related_manager, themes)
            raise RuntimeError("save failed")

        with patch.object(manager, "set", fail_after_setting_themes):
            with self.assertRaisesMessage(RuntimeError, "save failed"):
                save_preferences(self.user.pk, form.cleaned_data)

        saved.refresh_from_db()
        self.assertIsNone(saved.max_budget)
        self.assertEqual(list(saved.themes.all()), [self.theme])

    def test_preferences_require_login_and_csrf(self) -> None:
        client = Client(enforce_csrf_checks=True)
        url = reverse("preferences:edit")
        self.assertRedirects(client.get(url), f"{reverse('login')}?next={url}")
        self.assertEqual(client.post(url, preference_data()).status_code, 403)
        self.assertFalse(Preference.objects.exists())

        client.force_login(self.user)
        self.assertEqual(client.post(url, preference_data()).status_code, 403)
        self.assertFalse(Preference.objects.exists())
        self.assertIn("no-store", client.get(url).headers["Cache-Control"])

    def test_other_account_cannot_read_or_change_preferences_by_passing_ids(self) -> None:
        other_preferences = get_preferences(self.other.pk)
        other_preferences.max_budget = Decimal("675.00")
        other_preferences.save(update_fields=["max_budget"])
        other_preferences.themes.add(self.other_theme)
        self.client.force_login(self.user)
        url = reverse("preferences:edit")
        response = self.client.get(url, {"id": other_preferences.pk, "user_id": self.other.pk})
        self.assertEqual(response.context["form"].instance.user_id, self.user.pk)
        self.assertNotContains(response, "675")
        self.assertEqual(self.client.get(f"{url}{other_preferences.pk}/").status_code, 404)

        response = self.client.post(
            url,
            preference_data(
                id=other_preferences.pk, user=self.other.pk, user_id=self.other.pk, max_budget="50"
            ),
        )
        self.assertRedirects(response, reverse("profiles:detail"))
        self.assertEqual(get_preferences(self.user.pk).max_budget, Decimal("50.00"))
        other_preferences.refresh_from_db()
        self.assertEqual(other_preferences.max_budget, Decimal("675.00"))
        self.assertEqual(list(other_preferences.themes.all()), [self.other_theme])

from io import StringIO
from os import environ
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from catalog.models import ACCESSIBILITY_FIELDS, OpeningInterval, Photo, Theme, Venue, VenueType
from preferences.models import Preference
from recommendations.models import RecommendationRun


DEMO_DATE = "2027-02-20"
PREFIX = "demo-spb-"


class DemoSeedTests(TestCase):
    def test_seed_twice_preserves_card_and_profile_ids(self) -> None:
        with patch.dict(environ, DEMO_PASSWORD=""):
            call_command("seed_demo", stdout=StringIO())
            venues = dict(Venue.objects.values_list("catalog_key", "pk"))
            users = dict(get_user_model().objects.values_list("username", "pk"))
            intervals = OpeningInterval.objects.count()

            call_command("seed_demo", stdout=StringIO())

        self.assertEqual(len(venues), 32)
        self.assertEqual(venues, dict(Venue.objects.values_list("catalog_key", "pk")))
        self.assertEqual(Venue.objects.filter(kind=VenueType.MUSEUM).count(), 24)
        self.assertEqual(Venue.objects.filter(kind=VenueType.EXHIBITION).count(), 8)
        self.assertEqual(Venue.objects.filter(themes__isnull=True).count(), 0)
        self.assertEqual(Venue.objects.filter(opening_intervals__isnull=True).count(), 0)
        self.assertEqual(Photo.objects.count(), 32)
        self.assertEqual(OpeningInterval.objects.count(), intervals)
        self.assertEqual(len(users), 6)
        self.assertEqual(users, dict(get_user_model().objects.values_list("username", "pk")))
        self.assertEqual(Preference.objects.count(), 6)
        self.assertFalse(any(user.has_usable_password() for user in get_user_model().objects.all()))

    def test_username_collision_rolls_back_seed(self) -> None:
        user = get_user_model().objects.create_user(PREFIX + "budget")
        with self.assertRaisesMessage(CommandError, "занято другой учётной записью"):
            call_command("seed_demo", stdout=StringIO())
        self.assertEqual(get_user_model().objects.get(), user)
        self.assertFalse(Venue.objects.exists())
        self.assertFalse(Preference.objects.exists())

    @override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
    def test_bootstrap_creates_admin_and_preserves_existing_data(self) -> None:
        with patch.dict(environ, DEMO_ADMIN_PASSWORD="first-admin-password", DEMO_PASSWORD="demo-login"):
            call_command("seed_demo", "--bootstrap", stdout=StringIO())
        users = get_user_model().objects
        admin = users.get(username="admin")
        self.assertTrue(admin.is_staff and admin.is_superuser)
        self.assertTrue(self.client.login(username="admin", password="first-admin-password"))
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 200)
        self.assertEqual(Venue.objects.count(), 32)
        self.assertEqual(Preference.objects.count(), 6)
        self.assertTrue(users.get(username=PREFIX + "budget").check_password("demo-login"))

        Preference.objects.filter(user__username=PREFIX + "budget").update(max_budget=123)
        with patch.dict(environ, DEMO_ADMIN_PASSWORD="other-admin-password", DEMO_PASSWORD="other-login"):
            call_command("seed_demo", "--bootstrap", stdout=StringIO())

        admin.refresh_from_db()
        self.assertTrue(admin.check_password("first-admin-password"))
        budget = Preference.objects.get(user__username=PREFIX + "budget")
        self.assertEqual(budget.max_budget, 123)
        self.assertTrue(budget.user.check_password("demo-login"))


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class DemoScenarioTests(TransactionTestCase):
    def setUp(self) -> None:
        # TransactionTestCase flushes reference rows between tests in the full suite.
        for code, name in (
            ("history", "История"), ("art", "Искусство"), ("science", "Наука"),
            ("technology", "Технологии"), ("culture", "Культура"),
        ):
            Theme.objects.get_or_create(code=code, defaults={"name": name})
        with patch.dict(environ, DEMO_PASSWORD="local-demo-test"):
            call_command("seed_demo", stdout=StringIO())

    def submit(self, url: str, **overrides) -> RecommendationRun:
        form = self.client.get(url).context["form"]
        data = {field: value for field, value in form.initial.items() if value is not None}
        data.update(visit_date=DEMO_DATE, **overrides)
        user = self.client.session["_auth_user_id"]
        response = self.client.post(reverse("recommendations:setup"), data)
        self.assertEqual(response.status_code, 302)
        run = RecommendationRun.objects.filter(user_id=user).first()
        self.assertRedirects(response, reverse("recommendations:detail", args=[run.pk]))
        return run

    def test_six_scenarios_from_saved_preferences(self) -> None:
        scenarios = (
            ("budget", 8, ("photo-history",)),
            ("interests", 7, ("orbits",)),
            ("access", 3, ("railways",)),
            ("priorities", 24, ("photo-history",)),
            ("compromise", 2, ("posters", "city-light")),
            ("empty", 0, ()),
        )
        for name, count, recommended in scenarios:
            with self.subTest(scenario=name):
                self.assertTrue(self.client.login(username=PREFIX + name, password="local-demo-test"))
                run = self.submit(reverse("recommendations:setup"))
                self.assertEqual(run.items.count(), count)
                expected_ids = set(Venue.objects.filter(
                    catalog_key__in=[PREFIX + key for key in recommended],
                ).values_list("pk", flat=True))
                self.assertEqual(set(run.items.filter(is_compromise=True).values_list(
                    "venue_id", flat=True,
                )), expected_ids)

                if name == "access":
                    self.assertEqual(set(run.parameters["required_accessibility"]), set(ACCESSIBILITY_FIELDS))
                    self.assertTrue(all(item.values[5] == 4 for item in run.items.all()))
                if name == "interests":
                    self.assertEqual(run.items.first().values[2], 100)
                if name == "priorities":
                    repeated = self.submit(
                        reverse("recommendations:repeat", args=[run.pk]),
                        weight_price=0, weight_rating=10,
                    )
                    self.assertEqual(
                        repeated.items.get(rank_q=1, is_compromise=True).venue_id,
                        Venue.objects.get(catalog_key=PREFIX + "hermitage").pk,
                    )
                    self.assertEqual(
                        set(run.items.values_list("venue_id", flat=True)),
                        set(repeated.items.values_list("venue_id", flat=True)),
                    )
                if name == "compromise":
                    self.assertFalse(run.c1)
                    self.assertTrue(run.c2)
                    self.assertEqual(list(run.items.values_list("q", flat=True)), [0.0, 0.0])
                if name == "empty":
                    self.assertIsNone(run.dq)

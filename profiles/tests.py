from unittest.mock import patch

from django.contrib.auth import SESSION_KEY, get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from catalog.models import ACCESSIBILITY_FIELDS, SERVICE_FIELDS, Venue, VenueType
from events import EventBus
from preferences.models import Preference
from preferences.services import initialize_registered_user

from .events import UserRegistered
from .models import Favorite

User = get_user_model()
PASSWORD = "rainy-Promenade!82"


class AuthenticationTests(TestCase):
    def test_registration_creates_preferences_and_starts_a_django_session(self) -> None:
        form_data = {
            "username": "visitor",
            "password1": PASSWORD,
            "password2": PASSWORD,
            "is_staff": "on",
        }
        self.assertContains(self.client.get(reverse("register")), "Зарегистрироваться")
        response = self.client.post(reverse("register"), form_data)

        self.assertRedirects(response, reverse("profiles:detail"))
        user = User.objects.get(username="visitor")
        self.assertTrue(user.check_password(PASSWORD))
        self.assertFalse(user.is_staff)
        self.assertTrue(Preference.objects.filter(user=user).exists())
        self.assertEqual(self.client.session[SESSION_KEY], str(user.pk))
        self.assertRedirects(
            self.client.get(reverse("admin:index")), reverse("admin:login") + "?next=/admin/"
        )

    def test_registration_rejects_weak_passwords_and_duplicate_usernames(self) -> None:
        url = reverse("register")
        response = self.client.post(
            url, {"username": "visitor", "password1": "12345678", "password2": "12345678"}
        )
        self.assertTrue(response.context["form"].has_error("password2"))
        self.assertFalse(User.objects.filter(username="visitor").exists())

        User.objects.create_user(username="visitor", password=PASSWORD)
        response = self.client.post(
            url, {"username": "visitor", "password1": PASSWORD, "password2": PASSWORD}
        )
        self.assertTrue(response.context["form"].has_error("username"))
        self.assertEqual(User.objects.count(), 1)

    def test_failed_registration_handler_rolls_back_user_and_preferences(self) -> None:
        event_bus = EventBus()
        event_bus.subscribe(UserRegistered, initialize_registered_user)

        def fail(event: UserRegistered) -> None:
            self.assertTrue(Preference.objects.filter(user_id=event.user_id).exists())
            raise RuntimeError("handler failed")

        event_bus.subscribe(UserRegistered, fail)
        with patch("profiles.services.bus", event_bus):
            with self.assertRaisesMessage(RuntimeError, "handler failed"):
                self.client.post(
                    reverse("register"),
                    {"username": "visitor", "password1": PASSWORD, "password2": PASSWORD},
                )
        self.assertFalse(User.objects.filter(username="visitor").exists())
        self.assertFalse(Preference.objects.exists())
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_login_and_csrf_protected_post_logout(self) -> None:
        user = User.objects.create_user(username="visitor", password=PASSWORD)
        client = Client(enforce_csrf_checks=True)
        login_url = reverse("login")
        self.assertContains(client.get(login_url), "Вход")
        credentials = {
            "username": user.username,
            "password": PASSWORD,
            "csrfmiddlewaretoken": client.cookies["csrftoken"].value,
        }
        self.assertRedirects(client.post(login_url, credentials), reverse("profiles:detail"))
        self.assertEqual(client.get(reverse("logout")).status_code, 405)
        self.assertEqual(client.post(reverse("logout")).status_code, 403)
        self.assertRedirects(
            client.post(
                reverse("logout"),
                {"csrfmiddlewaretoken": client.cookies["csrftoken"].value},
            ),
            reverse("home"),
        )
        self.assertNotIn(SESSION_KEY, client.session)

    def test_registration_requires_csrf_token(self) -> None:
        self.assertEqual(Client(enforce_csrf_checks=True).post(reverse("register")).status_code, 403)


class ProfileTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.user = User.objects.create_user(username="visitor")
        cls.other = User.objects.create_user(username="other", email="private@example.com")

    def test_anonymous_user_is_redirected_to_login(self) -> None:
        for name in ("profiles:detail", "profiles:edit", "profiles:favorites"):
            with self.subTest(name=name):
                url = reverse(name)
                self.assertRedirects(self.client.get(url), f"{reverse('login')}?next={url}")

    def test_profile_only_displays_and_updates_the_current_user(self) -> None:
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("profiles:edit"),
            {
                "first_name": "<script>alert(1)</script>",
                "last_name": "Иванова",
                "email": "visitor@example.com",
                "user_id": self.other.pk,
                "is_superuser": "on",
                "username": self.other.username,
            },
        )
        self.assertRedirects(response, reverse("profiles:detail"))
        self.user.refresh_from_db()
        self.other.refresh_from_db()
        self.assertEqual(self.user.email, "visitor@example.com")
        self.assertEqual(self.user.last_name, "Иванова")
        self.assertEqual(self.user.username, "visitor")
        self.assertFalse(self.user.is_superuser)
        self.assertEqual(self.other.email, "private@example.com")
        self.assertEqual(self.other.last_name, "")

        response = self.client.get(reverse("profiles:detail"), {"user_id": self.other.pk})
        self.assertContains(response, "&lt;script&gt;alert(1)&lt;/script&gt;")
        self.assertContains(response, self.user.email)
        self.assertNotContains(response, self.other.email)
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_profile_validates_email_and_requires_csrf(self) -> None:
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        url = reverse("profiles:edit")
        self.assertEqual(client.post(url, {"email": "invalid"}).status_code, 403)
        self.assertContains(client.get(url), "Редактирование профиля")
        response = client.post(
            url, {"email": "invalid", "csrfmiddlewaretoken": client.cookies["csrftoken"].value}
        )
        self.assertTrue(response.context["form"].has_error("email"))
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "")

    def test_favorite_changes_are_idempotent_and_isolated(self) -> None:
        venue = Venue.objects.create(
            catalog_key="art-museum",
            name="Музей искусства",
            kind=VenueType.MUSEUM,
            price=500,
            rating=5,
            visit_duration_minutes=60,
            metro_distance_meters=150,
            **dict.fromkeys(ACCESSIBILITY_FIELDS + SERVICE_FIELDS, False),
        )
        Favorite.objects.create(user=self.other, venue=venue)
        self.client.force_login(self.user)
        favorites_url = reverse("profiles:favorites")
        self.assertNotContains(self.client.get(favorites_url), venue.name)

        add_url = reverse("profiles:add_favorite", args=[venue.pk])
        remove_url = reverse("profiles:remove_favorite", args=[venue.pk])
        self.assertEqual(self.client.get(add_url).status_code, 405)
        for _ in range(2):
            self.assertRedirects(self.client.post(add_url), favorites_url)
        self.assertEqual(Favorite.objects.filter(user=self.user, venue=venue).count(), 1)
        self.assertContains(self.client.get(favorites_url), venue.name)

        for _ in range(2):
            self.assertRedirects(self.client.post(remove_url), favorites_url)
        self.assertNotContains(self.client.get(favorites_url), venue.name)
        self.assertTrue(Favorite.objects.filter(user=self.other, venue=venue).exists())

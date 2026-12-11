import json
import re
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import Client, TransactionTestCase
from django.urls import reverse

from catalog.models import ACCESSIBILITY_FIELDS, SERVICE_FIELDS, OpeningInterval, Theme, Venue, VenueType
from preferences.models import WEIGHT_FIELDS, Preference

from .models import RecommendationRun


class RecommendationViewTests(TransactionTestCase):
    def setUp(self) -> None:
        self.user = get_user_model().objects.create_user(username="visitor")
        self.theme, _ = Theme.objects.get_or_create(code="history", defaults={"name": "История"})
        self.preference = Preference.objects.create(
            user=self.user, max_budget=100, desired_duration_minutes=60, accessible_entrance=True,
        )
        self.preference.themes.add(self.theme)
        self.setup_url = reverse("recommendations:setup")
        self.history_url = reverse("recommendations:history")
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.user)
        self.parameters = {
            "visit_date": "2026-12-14", "venue_type": VenueType.MUSEUM,
            "max_budget": "200", "desired_duration_minutes": 90, "themes": [self.theme.pk],
            "accessible_entrance": "on", "v": "0.75",
            **(dict.fromkeys(WEIGHT_FIELDS, 0) | {"weight_price": 5, "weight_rating": 5}),
        }

    def venue(self, key: str, *, name: str, price: int, rating: int) -> Venue:
        venue = Venue.objects.create(
            catalog_key=key, name=name, kind=VenueType.MUSEUM, price=price, rating=rating,
            visit_duration_minutes=60, metro_distance_meters=300,
            **(dict.fromkeys(ACCESSIBILITY_FIELDS + SERVICE_FIELDS, False) | {"accessible_entrance": True}),
        )
        venue.themes.add(self.theme)
        OpeningInterval.objects.create(venue=venue, weekday=1, opens_at="10:00", closes_at="12:00")
        return venue

    def submit(self, **overrides):
        return self.client.post(
            self.setup_url, self.parameters | overrides,
            headers={"X-CSRFToken": self.client.cookies["csrftoken"].value},
        )

    def test_setup_result_history_and_repeat(self) -> None:
        first = self.venue("first", name="Музей истории", price=75, rating=3)
        special_name = "Экспозиция </script><img src=x>"
        second = self.venue("second", name=special_name, price=150, rating=5)

        setup = self.client.get(self.setup_url)
        self.assertContains(setup, 'type="range"', count=8)
        self.assertContains(setup, 'type="date"')
        self.assertEqual(setup.context["form"].initial["max_budget"], 100)
        self.assertContains(self.client.get(self.history_url), "Расчётов пока нет")

        response = self.submit()
        run = RecommendationRun.objects.get(user=self.user)
        detail_url = reverse("recommendations:detail", args=[run.pk])
        repeat_url = reverse("recommendations:repeat", args=[run.pk])
        self.assertRedirects(response, detail_url)
        result = self.client.get(detail_url)
        self.assertContains(result, "Несколько компромиссных решений")
        self.assertContains(result, "Исходная матрица решений")
        self.assertContains(result, "Нормализованные веса")
        self.assertContains(result, "C1 · Приемлемое преимущество")
        self.assertContains(result, "C2 · Приемлемая устойчивость")
        self.assertContains(result, "Преимущество</td>")
        self.assertContains(result, "Слабая сторона</td>")
        self.assertContains(result, "Музей истории")
        self.assertNotContains(result, special_name)
        chart_json = re.search(
            r'<script id="recommendation-chart-data" type="application/json">(.*?)</script>',
            result.content.decode(),
        ).group(1)
        self.assertNotIn("<", chart_json)
        chart = json.loads(chart_json)
        self.assertEqual(chart[1]["name"], special_name)
        self.assertTrue(all(row["recommended"] and row["q"] == 0 for row in chart))
        self.assertEqual([row["item"].venue_id for row in result.context["ranked_rows"]], [first.pk, second.pk])
        self.assertEqual(self.client.get(detail_url, {"sort": "r"}).context["order"], "r")

        history = self.client.get(self.history_url)
        self.assertContains(history, detail_url)
        self.assertContains(history, "2026-12-14")
        self.assertEqual(history.context["page"].object_list[0], run)

        previous = self.client.get(repeat_url).context["form"].initial
        self.assertEqual((previous["visit_date"], previous["v"], previous["desired_duration_minutes"]),
                         ("2026-12-14", 0.75, 90))
        self.assertEqual((Decimal(previous["max_budget"]), previous["weight_price"], previous["themes"]),
                         (200, 5, {self.theme.pk}))
        self.assertContains(self.client.get(repeat_url), 'value="0.75"')

        second_url = reverse("catalog:detail", args=[second.pk])
        second.delete()
        first.name = "Изменённая карточка"
        first.save(update_fields=["name"])
        historical = self.client.get(detail_url)
        self.assertContains(historical, "Музей истории")
        self.assertNotContains(historical, first.name)
        self.assertNotContains(historical, second_url)

        repeated = self.submit(max_budget="100")
        self.assertContains(self.client.get(repeated.url), "Единственный подходящий объект")
        new_run = RecommendationRun.objects.exclude(pk=run.pk).get()
        self.assertEqual(list(self.client.get(self.history_url).context["page"].object_list), [new_run, run])
        self.preference.refresh_from_db()
        self.assertEqual((self.preference.max_budget, self.preference.desired_duration_minutes, self.preference.v),
                         (100, 60, Decimal("0.50")))
        self.assertEqual(self.client.get(self.setup_url).context["form"].initial["max_budget"], 100)

    def test_invalid_empty_and_single_runs(self) -> None:
        self.venue("one", name="Один музей", price=50, rating=4)
        self.client.get(self.setup_url)
        invalid = self.submit(visit_date="2026-02-31", v="1.01")
        self.assertContains(invalid, "Проверьте параметры расчёта")
        self.assertEqual(set(invalid.context["form"].errors), {"visit_date", "v"})
        zero_weights = self.submit(**dict.fromkeys(WEIGHT_FIELDS, 0))
        self.assertContains(zero_weights, "Укажите ненулевой вес хотя бы для одного критерия.")
        self.assertFalse(RecommendationRun.objects.exists())

        empty = self.client.get(self.submit(max_budget=0).url)
        self.assertContains(empty, "Подходящих объектов нет")
        self.assertContains(empty, "Проверки C1 и C2 и порог DQ применяются")
        self.assertNotContains(empty, "recommendation-chart-data")

        single_url = self.submit().url
        single = self.client.get(single_url)
        self.assertContains(single, "Единственный подходящий объект")
        self.assertContains(single, "0,0000")
        self.assertNotContains(single, "recommendation-chart-data")
        self.assertEqual(RecommendationRun.objects.count(), 2)

        run = single.context["run"]
        self.theme.delete()
        repeat = self.client.get(reverse("recommendations:repeat", args=[run.pk]))
        self.assertContains(repeat, "Из каталога удалены тематики")
        self.assertEqual(repeat.context["form"].initial["themes"], set())

    def test_owner_authentication_and_csrf(self) -> None:
        self.client.get(self.setup_url)
        self.assertEqual(self.client.post(self.setup_url, self.parameters).status_code, 403)
        self.assertFalse(RecommendationRun.objects.exists())
        detail_url = self.submit().url
        run = RecommendationRun.objects.get()
        repeat_url = reverse("recommendations:repeat", args=[run.pk])

        guest = Client()
        for url in (self.setup_url, self.history_url, detail_url, repeat_url):
            self.assertRedirects(guest.get(url), f"{reverse('login')}?next={url}")

        guest.force_login(get_user_model().objects.create_user(username="other"))
        self.assertEqual(guest.get(detail_url).status_code, 404)
        self.assertEqual(guest.get(repeat_url).status_code, 404)
        self.assertNotContains(guest.get(self.history_url), detail_url)

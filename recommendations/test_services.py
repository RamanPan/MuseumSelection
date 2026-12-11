from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import close_old_connections, connection, connections, transaction
from django.http import Http404
from django.test import TransactionTestCase

from catalog.models import ACCESSIBILITY_FIELDS, SERVICE_FIELDS, OpeningInterval, Theme, Venue, VenueType
from preferences.forms import PreferenceForm
from preferences.models import WEIGHT_FIELDS
from preferences.services import get_preference_parameters, save_preferences

from .models import RecommendationItem, RecommendationRun
from .selectors import get_recommendation, recommendation_history
from .services import generate_recommendations


class RecommendationTests(TransactionTestCase):
    day = date(2026, 12, 14)  # Monday

    def setUp(self) -> None:
        self.user = get_user_model().objects.create_user(username="visitor")
        self.other = get_user_model().objects.create_user(username="other")
        self.history, _ = Theme.objects.get_or_create(code="history", defaults={"name": "История"})
        self.art, _ = Theme.objects.get_or_create(code="art", defaults={"name": "Искусство"})
        self.science, _ = Theme.objects.get_or_create(code="science", defaults={"name": "Наука"})
        form = PreferenceForm({
            "themes": [self.history.pk, self.art.pk], "max_budget": "250",
            "desired_duration_minutes": 60, "accessible_entrance": True, "audio_guide": True,
            **dict.fromkeys(WEIGHT_FIELDS, 1), "v": "0.5",
        })
        self.assertTrue(form.is_valid(), form.errors)
        save_preferences(self.user.pk, form.cleaned_data)

    def venue(self, key: str, *, weekdays=(1,), themes=None, **changes) -> Venue:
        fields = {
            "kind": VenueType.MUSEUM, "price": 0, "rating": 4, "visit_duration_minutes": 60,
            "metro_distance_meters": 300, **dict.fromkeys(ACCESSIBILITY_FIELDS, False),
            **dict.fromkeys(SERVICE_FIELDS, False), "accessible_entrance": True,
        }
        venue = Venue.objects.create(catalog_key=key, name=key, **(fields | changes))
        venue.themes.set([self.history] if themes is None else themes)
        for i, weekday in enumerate(weekdays):
            OpeningInterval.objects.create(
                venue=venue, weekday=weekday, opens_at=f"{10+i}:00", closes_at=f"{11+i}:00",
            )
        return venue

    def parameters(self, **overrides) -> dict:
        return get_preference_parameters(self.user.pk) | {"visit_date": self.day} | overrides

    def test_from_saved_preferences_to_ranked_immutable_private_history(self) -> None:
        expensive = self.venue("Выставка", themes=[self.science], price=350, rating=5,
                               kind=VenueType.EXHIBITION, exhibition_start=self.day,
                               exhibition_end=self.day, visit_duration_minutes=130)
        free = self.venue("Музей", weekdays=(1, 1), audio_guide=True, workshops=True,
                          accessible_restroom=True)
        # A one-off budget includes the exhibition. Only price affects the ranking.
        data = self.parameters(max_budget="350", desired_duration_minutes=90, v="0.75",
                               **(dict.fromkeys(WEIGHT_FIELDS, 0) | {"weight_price": 9}))
        data["user_id"] = self.other.pk
        run = generate_recommendations(self.user.pk, data)
        snapshot = get_recommendation(self.user.pk, run.pk)
        self.assertEqual(list(recommendation_history(self.user.pk)), [run])
        self.assertFalse(recommendation_history(self.other.pk).exists())
        with self.assertRaises(Http404):
            get_recommendation(self.other.pk, run.pk)
        self.assertEqual(run.parameters["visit_date"], "2026-12-14")
        self.assertEqual(Decimal(run.parameters["max_budget"]), 350)
        self.assertEqual(run.parameters["v"], 0.75)
        self.assertEqual(run.parameters["weights"], [9, 0, 0, 0, 0, 0, 0])
        self.assertEqual([c["weight"] for c in run.criteria], [1, 0, 0, 0, 0, 0, 0])
        self.assertEqual([c["direction"] for c in run.criteria],
                         ["min", "max", "max", "min", "min", "max", "max"])
        self.assertEqual((run.dq, run.c1, run.c2), (1, True, True))
        self.assertEqual((run.criteria[0]["best"], run.criteria[0]["worst"]), (0, 350))
        self.assertTrue(run.criteria[3]["constant"])
        first, second = snapshot.items.all()
        original_rows = list(snapshot.items.values())
        self.assertEqual([first.venue_id, second.venue_id], [free.pk, expensive.pk])
        self.assertEqual(first.values, [0, 4, 50, 300, 30, 2, 2])
        self.assertEqual(second.values, [350, 5, 0, 300, 40, 1, 0])
        self.assertEqual(first.available_services, ["audio_guide", "workshops"])
        self.assertEqual(first.matched_services, ["audio_guide"])
        self.assertEqual(first.deviations, [0] * 7)
        self.assertEqual(second.deviations, [1, 0, 0, 0, 0, 0, 0])
        self.assertEqual(second.assessments[1], "Нулевой вес")
        self.assertEqual((first.s, first.r, first.q, first.is_compromise), (0, 0, 0, True))
        self.assertEqual((second.s, second.r, second.q, second.is_compromise), (1, 1, 1, False))
        self.assertEqual((first.rank_s, first.rank_r, first.rank_q), (1, 1, 1))
        self.assertEqual((second.rank_s, second.rank_r, second.rank_q), (2, 2, 2))
        saved = self.parameters()
        self.assertEqual((saved["max_budget"], saved["desired_duration_minutes"], saved["v"]),
                         (250, 60, Decimal("0.5")))
        repeated = generate_recommendations(self.user.pk, saved)
        self.assertEqual(list(recommendation_history(self.user.pk)), [repeated, run])
        self.assertEqual(repeated.items.get().venue_id, free.pk)

        updated = PreferenceForm(saved | {"max_budget": "0", "themes": []})
        self.assertTrue(updated.is_valid(), updated.errors)
        save_preferences(self.user.pk, updated.cleaned_data)
        Venue.objects.filter(pk=free.pk).update(name="Переименован", price=160)
        expensive.delete()
        self.history.delete()
        historical = get_recommendation(self.user.pk, run.pk)
        self.assertEqual(historical.parameters, run.parameters)
        self.assertIn("История", [t["name"] for t in historical.parameters["themes"]])
        self.assertEqual(historical.criteria, run.criteria)
        self.assertEqual(list(historical.items.values()), original_rows)

    def test_filters_inclusive_dates_budget_and_individual_accessibility_flags(self) -> None:
        exhibition = dict(kind=VenueType.EXHIBITION, exhibition_start=self.day,
                          exhibition_end=self.day, price=250, accessible_restroom=True)
        accepted = self.venue("eligible", weekdays=(1, 1), **exhibition)
        self.venue("too-early", **(exhibition | {"exhibition_start": date(2026, 12, 15),
                                                "exhibition_end": date(2026, 12, 16)}))
        self.venue("expired", **(exhibition | {"exhibition_start": date(2026, 12, 1),
                                              "exhibition_end": date(2026, 12, 13)}))
        self.venue("closed", weekdays=(2,), **exhibition)
        self.venue("over-budget", **(exhibition | {"price": "250.01"}))
        self.venue("different-access", **(exhibition | {"accessible_restroom": False,
                                                       "accessible_between_floors": True}))
        self.venue("museum", accessible_restroom=True)
        incomplete = self.venue("missing-data", weekdays=(), themes=[], **exhibition)
        run = generate_recommendations(self.user.pk, self.parameters(
            venue_type=VenueType.EXHIBITION, accessible_restroom=True, themes=[],
        ))
        item = run.items.get()
        self.assertEqual((item.venue_id, item.values[2], item.is_compromise), (accepted.pk, 0, True))
        self.assertEqual((item.s, item.r, item.q), (0, 0, 0))
        self.assertEqual((run.c1, run.c2, run.dq), (None, None, None))
        self.assertEqual([entry["id"] for entry in run.excluded], [incomplete.pk])
        self.assertEqual(len(run.excluded[0]["reasons"]), 2)

    def test_empty_and_tied_sets_are_saved(self) -> None:
        self.venue("paid", price=1)
        empty = generate_recommendations(self.user.pk, self.parameters(max_budget=0))
        self.assertFalse(empty.items.exists())
        self.assertEqual((empty.c1, empty.c2, empty.dq), (None, None, None))
        self.assertTrue(all(c["best"] is None and c["worst"] is None for c in empty.criteria))
        self.assertIn("Подходящих объектов нет", empty.summary)
        self.venue("same", price=1)
        tied = generate_recommendations(self.user.pk, self.parameters(max_budget=""))
        self.assertEqual(list(tied.items.values_list("is_compromise", flat=True)), [True, True])
        self.assertEqual((tied.c1, tied.c2), (False, True))
        self.assertEqual(tied.items.first().assessments, ["Одинаково у всех объектов"] * 7)

    def test_invalid_runs_never_create_history(self) -> None:
        for changes in ({"visit_date": ""}, {"visit_date": "2026-02-31"},
                        {"desired_duration_minutes": ""}, {"desired_duration_minutes": 0},
                        {"venue_type": "unknown"}, {"themes": [999999]}, {"max_budget": "-1"},
                        {"weight_price": 11}, dict.fromkeys(WEIGHT_FIELDS, 0), {"v": "1.01"}):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                generate_recommendations(self.user.pk, self.parameters(**changes))
        self.assertFalse(RecommendationRun.objects.exists())

    def test_explanation_compares_active_contributions_for_each_object(self) -> None:
        self.venue("free", price=0, rating=3)
        self.venue("high-rating", price=150, rating=5)
        self.venue("middle", price=75, rating=4)
        run = generate_recommendations(self.user.pk, self.parameters(
            **(dict.fromkeys(WEIGHT_FIELDS, 0) | {"weight_price": 1, "weight_rating": 1}),
        ))
        rows = {item.name: item for item in run.items.all()}
        self.assertEqual(rows["free"].assessments[:2], ["Преимущество", "Слабая сторона"])
        self.assertEqual(rows["high-rating"].assessments[:2], ["Слабая сторона", "Преимущество"])
        self.assertEqual(rows["middle"].assessments[:2], ["Равный вклад"] * 2)
        self.assertEqual((rows["middle"].rank_s, rows["middle"].rank_r, rows["middle"].rank_q),
                         (3, 1, 1))

    def test_write_failure_rolls_back_header_and_rows(self) -> None:
        self.venue("one")
        create = RecommendationItem.objects.bulk_create

        def fail_after_insert(rows):
            create(rows)
            raise RuntimeError("interrupted")

        with patch.object(RecommendationItem.objects, "bulk_create", side_effect=fail_after_insert):
            with self.assertRaisesMessage(RuntimeError, "interrupted"):
                generate_recommendations(self.user.pk, self.parameters())
        self.assertFalse(RecommendationRun.objects.exists())
        self.assertFalse(RecommendationItem.objects.exists())

    def test_catalog_commit_between_venue_read_and_theme_prefetch(self) -> None:
        venue = self.venue("changing", price=10)
        data = self.parameters()

        def edit_catalog():
            close_old_connections()
            try:
                with transaction.atomic():
                    Venue.objects.filter(pk=venue.pk).update(price=100)
                    venue.themes.set([self.science])
            finally:
                connections.close_all()

        def interleave(execute, sql, params, many, context):
            if "FROM \"catalog_theme\"" in sql and "catalog_venue_themes" in sql:
                with ThreadPoolExecutor(max_workers=1) as pool:
                    pool.submit(edit_catalog).result(timeout=10)
            return execute(sql, params, many, context)

        with connection.execute_wrapper(interleave):
            before = generate_recommendations(self.user.pk, data)
        after = generate_recommendations(self.user.pk, data)
        self.assertEqual(before.items.get().values[:3], [10, 4, 50])
        self.assertEqual(after.items.get().values[:3], [100, 4, 0])

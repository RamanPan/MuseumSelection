from datetime import date, time

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from preferences.models import Preference
from profiles.models import Favorite

from .models import (
    ACCESSIBILITY_FIELDS, SERVICE_FIELDS, OpeningInterval, Photo, Theme, Venue, VenueType, Weekday,
)
from .views import CATALOG_PAGE_SIZE


def create_venue(key: str, **fields) -> Venue:
    return Venue.objects.create(**{
        **dict.fromkeys(ACCESSIBILITY_FIELDS + SERVICE_FIELDS, False),
        "catalog_key": key,
        "name": key,
        "kind": VenueType.MUSEUM,
        "price": 100,
        "rating": 4,
        "visit_duration_minutes": 60,
        "metro_distance_meters": 300,
        **fields,
    })


class PublicCatalogTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.art = Theme.objects.create(code="fine-arts", name="Авангард")
        cls.history = Theme.objects.create(code="past", name="Новая история")
        cls.museum = create_venue(
            "art-museum", name="Музей архитектуры", description="Описание музея.\n\nВторой абзац.",
            address="Москва, Музейная, 1", website_url="https://example.org/museum",
            price=0, accessible_entrance=True, accessible_restroom=True, guided_tours=True,
        )
        cls.exhibition = create_venue(
            "art-exhibition", name="Выставка Архитектура", kind=VenueType.EXHIBITION,
            exhibition_start=date(2027, 1, 1), exhibition_end=date(2027, 3, 31),
            price=350, rating=5, visit_duration_minutes=90, metro_distance_meters=100,
            accessible_entrance=True, audio_guide=True,
        )
        cls.museum.themes.add(cls.art, cls.history)
        cls.exhibition.themes.add(cls.history)
        for position, day_start, day_end in [(2, 15, 19), (1, 10, 14)]:
            Photo.objects.create(
                venue=cls.museum, position=position, url=f"https://example.org/photo-{position}.jpg",
            )
            OpeningInterval.objects.create(
                venue=cls.museum, weekday=Weekday.TUESDAY,
                opens_at=time(day_start), closes_at=time(day_end),
            )

    def test_home_and_catalog_link_to_details_and_show_card_fields(self) -> None:
        catalog_url = reverse("catalog:index")
        detail_url = reverse("catalog:detail", args=[self.museum.pk])
        self.assertContains(self.client.get(reverse("home")), f'href="{catalog_url}"')
        response = self.client.get(catalog_url)
        for visible in (detail_url, "Музей архитектуры", "Авангард", "Бесплатно", "350 ₽",
                        "Фото отсутствует", "https://example.org/photo-1.jpg"):
            self.assertContains(response, visible)
        self.assertNotContains(response, "https://example.org/photo-2.jpg")

    def test_catalog_filters_by_title_type_theme_price_and_all_selected_features(self) -> None:
        url = reverse("catalog:index")
        cases = (
            ({"q": "АРХИТЕКТУР"}, [self.exhibition, self.museum]),
            ({"kind": VenueType.EXHIBITION, "theme": self.history.code, "min_price": 350},
             [self.exhibition]),
            ({"theme": self.art.code, "max_price": 0}, [self.museum]),
            ({"accessibility": ["accessible_entrance", "accessible_restroom"],
              "services": ["guided_tours"]}, [self.museum]),
            ({"services": ["guided_tours", "audio_guide"]}, []),
        )
        for params, venues in cases:
            with self.subTest(params=params):
                response = self.client.get(url, params)
                self.assertEqual(list(response.context["page"]), venues)

    def test_catalog_sorting_and_theme_filter_preserve_full_theme_order(self) -> None:
        url = reverse("catalog:index")
        cases = {
            "price": [self.museum, self.exhibition],
            "-price": [self.exhibition, self.museum],
            "-rating": [self.exhibition, self.museum],
            "name": [self.exhibition, self.museum],
            "kind": [self.exhibition, self.museum],
            "theme": [self.museum, self.exhibition],
            "metro": [self.exhibition, self.museum],
            "duration": [self.museum, self.exhibition],
        }
        for sort, expected in cases.items():
            with self.subTest(sort=sort):
                response = self.client.get(url, {"sort": sort, "theme": self.history.code})
                self.assertEqual(list(response.context["page"]), expected)

    def test_catalog_invalid_filters_and_empty_search(self) -> None:
        url = reverse("catalog:index")
        response = self.client.get(url, {
            "min_price": 351, "max_price": 350, "sort": "unknown", "services": "unknown",
        })
        self.assertContains(response, "Проверьте параметры поиска")
        self.assertEqual(set(response.context["form"].errors), {"max_price", "sort", "services"})
        self.assertContains(self.client.get(url, {"q": "неизвестное место"}), "Объекты не найдены")

    def test_catalog_page_keeps_filters_and_compares_objects_from_different_pages(self) -> None:
        for i in range(CATALOG_PAGE_SIZE - 1):
            create_venue(f"venue-{i}", name=f"Арт-площадка {i}")
        url = reverse("catalog:index")
        first = self.client.get(url, {"sort": "name"})
        self.assertEqual(len(first.context["page"]), CATALOG_PAGE_SIZE)
        previous_selection = first.context["page"][0]
        second = self.client.get(url, {"page": 2, "sort": "name", "id": previous_selection.pk})
        self.assertEqual(second.context["page"].number, 2)
        self.assertEqual(second.context["form"]["sort"].value(), "name")
        self.assertContains(second, f'<input type="hidden" name="id" value="{previous_selection.pk}">', html=True)
        compare = self.client.get(reverse("compare"), {"id": [previous_selection.pk, self.museum.pk]})
        self.assertEqual(compare.context["venues"], [previous_selection, self.museum])
        self.assertContains(compare, "Критерии оценки выбранных объектов")

    def test_detail_shows_description_gallery_schedule_features_and_website(self) -> None:
        url = reverse("catalog:detail", args=[self.museum.pk])
        with self.assertNumQueries(4):
            response = self.client.get(url)
        for visible in ("Второй абзац.", "Москва, Музейная, 1", "Вторник", "10:00–14:00",
                        "15:00–19:00", "Закрыто", "Доступный вход", "Экскурсии",
                        "https://example.org/museum", "https://example.org/photo-2.jpg"):
            self.assertContains(response, visible)
        exhibition = self.client.get(reverse("catalog:detail", args=[self.exhibition.pk]))
        self.assertContains(exhibition, "31.03.2027")
        self.assertContains(exhibition, "Расписание пока не указано.")
        self.assertEqual(self.client.get(reverse("catalog:detail", args=[99999])).status_code, 404)

    def test_catalog_query_count_is_constant_with_more_cards(self) -> None:
        url = reverse("catalog:index")
        with self.assertNumQueries(4):
            self.assertContains(self.client.get(url), "Найдено: 2")
        for i in range(8):
            venue = create_venue(f"venue-{i}")
            venue.themes.add(self.art)
            Photo.objects.create(venue=venue, position=1, url="https://example.org/venue.jpg")
        with self.assertNumQueries(4):
            self.assertContains(self.client.get(url), "Найдено: 10")

    def test_comparison_for_guests_and_invalid_or_deleted_ids(self) -> None:
        url = reverse("compare")
        self.assertContains(self.client.get(url), "Для сравнения нужны хотя бы два объекта")
        response = self.client.get(url, {"id": [self.museum.pk, self.museum.pk, "invalid", "99999"]})
        self.assertEqual(response.context["venues"], [self.museum])
        self.assertContains(response, "Часть выбранных объектов пропущена")
        self.assertContains(response, "Некоторые выбранные объекты больше недоступны")
        self.assertContains(response, "Для сравнения нужны хотя бы два объекта")
        with self.assertNumQueries(2):
            response = self.client.get(url, {"id": [self.exhibition.pk, self.museum.pk]})
        self.assertEqual(response.context["venues"], [self.exhibition, self.museum])
        self.assertContains(response, "не выбраны интересующие тематики")
        self.assertContains(response, "не задана желаемая продолжительность")
        self.assertContains(response, "Расстояние до метро")

    def test_comparison_loads_themes_in_bulk_and_limits_the_number_of_columns(self) -> None:
        selected = [self.museum.pk, self.exhibition.pk]
        for i in range(11):
            venue = create_venue(f"venue-{i}")
            venue.themes.add(self.art)
            selected.append(venue.pk)
        with self.assertNumQueries(2):
            response = self.client.get(reverse("compare"), {"id": selected})
        self.assertEqual([venue.pk for venue in response.context["venues"]], selected[:12])
        self.assertContains(response, "Часть выбранных объектов пропущена")

    def test_comparison_uses_only_saved_preferences_and_supports_partial_input(self) -> None:
        visitor = get_user_model().objects.create_user("visitor")
        self.client.force_login(visitor)
        url = reverse("compare", query={"id": [self.museum.pk, self.exhibition.pk]})
        response = self.client.get(url)
        self.assertContains(response, "Заполнить предпочтения для расчёта")
        self.assertFalse(Preference.objects.filter(user=visitor).exists())
        preference = Preference.objects.create(user=visitor, max_budget=0)
        preference.themes.add(self.art)
        response = self.client.get(url)
        self.assertContains(response, "не задана желаемая продолжительность")
        preference.desired_duration_minutes = 75
        preference.save(update_fields=["desired_duration_minutes"])
        response = self.client.get(url)
        rows = {criterion.key: (values, unavailable)
                for criterion, values, unavailable in response.context["rows"]}
        self.assertEqual(rows["themes"], ((100, 0), ""))
        self.assertEqual(rows["duration"], ((15, 15), ""))
        self.assertEqual(rows["accessibility"], ((2, 1), ""))
        self.assertEqual(rows["services"], ((1, 1), ""))
        self.assertEqual(rows["price"], ((0, 350), ""))

    def test_favorite_buttons_and_return_to_catalog_or_detail(self) -> None:
        client = Client(enforce_csrf_checks=True)
        visitor = get_user_model().objects.create_user("visitor")
        client.force_login(visitor)
        detail = reverse("catalog:detail", args=[self.museum.pk])
        favorites = reverse("profiles:favorites")
        add = reverse("profiles:add_favorite", args=[self.museum.pk])
        remove = reverse("profiles:remove_favorite", args=[self.museum.pk])
        catalog = reverse("catalog:index", query={"q": "музей"})
        self.assertContains(client.get(favorites), "В избранном пока нет объектов")
        self.assertContains(client.get(detail), f'action="{add}"')
        self.assertEqual(client.post(add).status_code, 403)
        token = {"csrfmiddlewaretoken": client.cookies["csrftoken"].value}
        self.assertRedirects(client.post(add, {**token, "next": detail}), detail)
        self.assertContains(client.get(favorites), f'href="{detail}"')
        self.assertContains(client.get(catalog), f'action="{remove}"')
        self.assertRedirects(client.post(remove, {**token, "next": catalog}), catalog)
        self.assertFalse(Favorite.objects.filter(user=visitor).exists())
        self.assertRedirects(client.post(add, {**token, "next": "//example.org"}), favorites)

    def test_favorites_load_covers_and_themes_with_a_fixed_number_of_queries(self) -> None:
        visitor = get_user_model().objects.create_user("visitor")
        self.client.force_login(visitor)
        url = reverse("profiles:favorites")
        Favorite.objects.create(user=visitor, venue=self.museum)
        with self.assertNumQueries(4):
            self.assertContains(self.client.get(url), "https://example.org/photo-1.jpg")
        Favorite.objects.create(user=visitor, venue=self.exhibition)
        with self.assertNumQueries(4):
            self.assertContains(self.client.get(url), self.exhibition.name)

import csv
from datetime import date, time
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.db import IntegrityError, connection, transaction
from django.test import Client, TestCase
from django.urls import reverse

from .models import ACCESSIBILITY_FIELDS, SERVICE_FIELDS, OpeningInterval, Photo, Theme, Venue
from .services import CSV_FIELDS, import_venues


EXAMPLE = settings.BASE_DIR / "docs" / "catalog-example.csv"


def example_rows() -> list[dict[str, str]]:
    with EXAMPLE.open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))


def csv_source(*rows: dict[str, str]) -> StringIO:
    source = StringIO()
    writer = csv.DictWriter(source, fieldnames=CSV_FIELDS)
    writer.writeheader()
    writer.writerows(rows)
    source.seek(0)
    return source


class VenueTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        import_venues(csv_source(*example_rows()))

    def test_seeded_themes_and_scores(self):
        self.assertEqual(
            set(Theme.objects.values_list("code", flat=True)),
            {"history", "art", "science", "technology", "culture"},
        )
        venue = Venue.objects.get(catalog_key="sample-museum")
        self.assertEqual((venue.accessibility_score, venue.services_score), (3, 2))
        for value in (False, True):
            for field in ACCESSIBILITY_FIELDS + SERVICE_FIELDS:
                setattr(venue, field, value)
            self.assertEqual((venue.accessibility_score, venue.services_score), (4, 5) if value else (0, 0))

    def test_database_enforces_venue_constraints(self):
        museum = Venue.objects.filter(catalog_key="sample-museum")
        exhibition = Venue.objects.filter(catalog_key="sample-exhibition")
        for queryset, change in (
            (museum, {"price": -1}),
            (museum, {"rating": 0.99}),
            (museum, {"rating": 5.01}),
            (museum, {"visit_duration_minutes": 0}),
            (museum, {"metro_distance_meters": -1}),
            (museum, {"kind": "gallery"}),
            (museum, {"accessible_entrance": None}),
            (museum, {"exhibition_start": date(2027, 1, 15)}),
            (exhibition, {"exhibition_start": None}),
            (exhibition, {"exhibition_end": None}),
            (exhibition, {"exhibition_end": date(2027, 1, 14)}),
            (exhibition, {"catalog_key": "sample-museum"}),
        ):
            with self.subTest(change=change), self.assertRaises(IntegrityError), transaction.atomic():
                queryset.update(**change)
        with self.assertRaises(IntegrityError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("UPDATE catalog_venue SET price = 'NaN' WHERE catalog_key = %s", ["sample-museum"])
        exhibition.update(exhibition_end=date(2027, 1, 15))

    def test_schedule_and_photo_constraints(self):
        venue = Venue.objects.get(catalog_key="sample-museum")
        self.assertEqual(
            list(venue.opening_intervals.filter(weekday=2).values_list("opens_at", flat=True)),
            [time(10), time(15)],
        )
        self.assertFalse(venue.opening_intervals.filter(weekday=1).exists())
        for values in (
            {"weekday": 0, "opens_at": time(10), "closes_at": time(14)},
            {"weekday": 8, "opens_at": time(10), "closes_at": time(14)},
            {"weekday": 2, "opens_at": time(9), "closes_at": time(9)},
            {"weekday": 2, "opens_at": time(10), "closes_at": time(13)},
        ):
            with self.subTest(values=values), self.assertRaises(IntegrityError), transaction.atomic():
                venue.opening_intervals.create(**values)
                connection.check_constraints()
        with self.assertRaises(IntegrityError), transaction.atomic():
            venue.photos.create(position=0, url="https://example.org/duplicate.jpg")
            connection.check_constraints()

    def test_delete_venue_cascades_and_preserves_themes(self):
        venue = Venue.objects.get(catalog_key="sample-museum")
        pk = venue.pk
        venue.delete()
        self.assertFalse(Photo.objects.filter(venue_id=pk).exists())
        self.assertFalse(OpeningInterval.objects.filter(venue_id=pk).exists())
        self.assertFalse(Venue.themes.through.objects.filter(venue_id=pk).exists())
        self.assertTrue(Theme.objects.filter(code="history").exists())


class CatalogImportTests(TestCase):
    def test_command_imports_example_and_updates_existing_venue(self):
        output = StringIO()
        call_command("import_catalog", str(EXAMPLE), stdout=output)
        self.assertIn("Импортировано объектов: 2", output.getvalue())
        museum = Venue.objects.get(catalog_key="sample-museum")
        updated = {
            **example_rows()[0],
            "price": "120.50",
            "rating": "1",
            "metro_distance_meters": "0",
            "themes": "science",
            "photos": "https://example.org/new.jpg|https://example.org/second.jpg",
            "opening_hours": "1@11:00-17:00",
        }
        with TemporaryDirectory() as directory:
            path = Path(directory) / "update.csv"
            path.write_text(csv_source(updated).getvalue(), encoding="utf-8-sig")
            for _ in range(2):
                call_command("import_catalog", str(path), stdout=StringIO())
        museum.refresh_from_db()
        self.assertEqual(Venue.objects.count(), 2)
        self.assertEqual(str(museum.price), "120.50")
        self.assertEqual(museum.metro_distance_meters, 0)
        self.assertEqual(list(museum.themes.values_list("code", flat=True)), ["science"])
        self.assertEqual(list(museum.opening_intervals.values_list("weekday", flat=True)), [1])
        self.assertEqual(list(museum.photos.values_list("position", "url")), [
            (0, "https://example.org/new.jpg"),
            (1, "https://example.org/second.jpg"),
        ])

    def test_invalid_last_record_prevents_entire_import(self):
        museum, exhibition = example_rows()
        museum["description"] = "Первая строка\nВторая строка"
        invalid = {**exhibition, "themes": "unknown"}
        with TemporaryDirectory() as directory:
            path = Path(directory) / "invalid.csv"
            path.write_text(csv_source(museum, invalid).getvalue(), encoding="utf-8")
            with self.assertRaisesRegex(CommandError, "Строка 4: themes.*unknown"):
                call_command("import_catalog", str(path))
        self.assertFalse(Venue.objects.exists())

    def test_duplicate_key_and_bad_column_count(self):
        museum, _ = example_rows()
        with self.assertRaisesRegex(ValidationError, "Строка 3: catalog_key.*sample-museum"):
            import_venues(csv_source(museum, museum))
        with self.assertRaisesRegex(ValidationError, "Строка 3: Число полей"):
            import_venues(StringIO(csv_source(museum).getvalue() + "incomplete\r\n"))
        with self.assertRaisesRegex(ValidationError, "Строка 1"):
            import_venues(StringIO("name,price\r\n"))
        self.assertFalse(Venue.objects.exists())

    def test_validates_values_and_relations(self):
        museum, exhibition = example_rows()
        for row, field, value in (
            (museum, "price", "-0.01"),
            (museum, "rating", "0"),
            (museum, "visit_duration_minutes", "0"),
            (museum, "metro_distance_meters", "-1"),
            (museum, "exhibition_start", "2027-01-15"),
            (exhibition, "exhibition_end", ""),
            (exhibition, "exhibition_end", "2027-01-14"),
            (exhibition, "exhibition_end", "2027-02-30"),
            (museum, "accessible_entrance", ""),
            (museum, "workshops", "true"),
            (museum, "website_url", "ftp://example.org/foo"),
            (museum, "themes", ""),
            (museum, "themes", "history|history"),
            (museum, "photos", ""),
            (museum, "photos", "https://example.org/image.jpg|javascript:alert(1)"),
            (museum, "opening_hours", ""),
            (museum, "opening_hours", "8@10:00-11:00"),
            (museum, "opening_hours", "1@10:00-25:00"),
            (museum, "opening_hours", "1@23:00-01:00"),
            (museum, "opening_hours", "1@10:00-11:00|1@10:00-12:00"),
        ):
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValidationError, "Строка 2"):
                import_venues(csv_source({**row, field: value}))
        self.assertFalse(Venue.objects.exists())

    def test_write_failure_rolls_back_creation_and_update(self):
        museum, exhibition = example_rows()
        import_venues(csv_source(exhibition))
        new_row = {**museum, "catalog_key": "second-venue"}
        existing = {**exhibition, "name": "Новое название", "themes": "science"}
        create_photos = Photo.objects.bulk_create

        def fail_on_second_row(photos):
            if photos[0].venue.catalog_key == "second-venue":
                photos[0].position = -1
            return create_photos(photos)

        with patch.object(Photo.objects, "bulk_create", side_effect=fail_on_second_row):
            with self.assertRaisesRegex(ValidationError, "отменены"):
                import_venues(csv_source(existing, new_row))

        saved = Venue.objects.get()
        self.assertEqual(saved.name, exhibition["name"])
        self.assertEqual(list(saved.themes.values_list("code", flat=True)), ["art"])
        self.assertEqual(saved.photos.count(), 2)
        self.assertEqual(saved.opening_intervals.count(), 2)


class CatalogAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.admin = user_model.objects.create_superuser(username="admin")
        cls.staff = user_model.objects.create_user(username="staff", is_staff=True)
        cls.staff.user_permissions.add(*Permission.objects.filter(
            content_type__app_label="catalog", codename__in=("add_venue", "change_venue")
        ))

    def test_import_requires_permissions_and_accepts_upload(self):
        url = reverse("admin:catalog_venue_import")
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin:catalog_venue_add")).status_code, 403)

        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("admin:catalog_venue_changelist")), "Импорт CSV")
        self.assertContains(self.client.get(url), "csrfmiddlewaretoken")
        invalid_csv = SimpleUploadedFile("bad.csv", b"name,price")
        self.assertContains(self.client.post(url, {"csv_file": invalid_csv}), "Строка 1")
        self.assertFalse(Venue.objects.exists())
        valid_csv = SimpleUploadedFile("catalog.csv", EXAMPLE.read_bytes())
        self.assertRedirects(
            self.client.post(url, {"csv_file": valid_csv}), reverse("admin:catalog_venue_changelist")
        )
        self.assertEqual(Venue.objects.count(), 2)

    def test_import_requires_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        upload = SimpleUploadedFile("catalog.csv", EXAMPLE.read_bytes())
        response = client.post(reverse("admin:catalog_venue_import"), {"csv_file": upload})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Venue.objects.exists())

    def test_admin_requires_relations_and_validates_dates_and_links(self):
        self.client.force_login(self.admin)
        url = reverse("admin:catalog_venue_add")
        museum = example_rows()[0]
        for field in ACCESSIBILITY_FIELDS + SERVICE_FIELDS:
            if museum[field] == "0":
                del museum[field]
            else:
                museum[field] = "on"
        data = {
            **museum,
            "themes": Theme.objects.get(code="history").pk,
            "opening_intervals-TOTAL_FORMS": 1,
            "opening_intervals-INITIAL_FORMS": 0,
            "photos-TOTAL_FORMS": 1,
            "photos-INITIAL_FORMS": 0,
        }
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 200)
        for formset in response.context["inline_admin_formsets"]:
            self.assertTrue(formset.formset.non_form_errors())
        self.assertFalse(Venue.objects.exists())

        data.update({
            "opening_intervals-0-weekday": 1,
            "opening_intervals-0-opens_at": "10:00",
            "opening_intervals-0-closes_at": "18:00",
            "photos-0-url": "https://example.org/image.jpg",
            "photos-0-position": 0,
        })
        invalid = {**data, "exhibition_start": "2027-01-15", "photos-0-url": "ftp://example.org/a.jpg"}
        response = self.client.post(url, invalid)
        self.assertContains(response, "Для музея оставьте даты пустыми")
        photo_form = response.context["inline_admin_formsets"][1].formset.forms[0]
        self.assertEqual(photo_form.errors.as_data()["url"][0].code, "invalid")
        self.assertFalse(Venue.objects.exists())

        self.assertRedirects(self.client.post(url, data), reverse("admin:catalog_venue_changelist"))
        saved = Venue.objects.get()
        self.assertEqual((saved.themes.count(), saved.photos.count(), saved.opening_intervals.count()), (1, 1, 1))
        self.assertEqual((saved.accessibility_score, saved.services_score), (3, 2))

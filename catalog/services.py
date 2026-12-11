import csv
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import time

from django.core.exceptions import ValidationError
from django.db import DataError, IntegrityError, transaction

from .models import ACCESSIBILITY_FIELDS, SERVICE_FIELDS, OpeningInterval, Photo, Theme, Venue


VENUE_FIELDS = (
    "name",
    "kind",
    "description",
    "address",
    "website_url",
    "price",
    "rating",
    "exhibition_start",
    "exhibition_end",
    "visit_duration_minutes",
    "metro_distance_meters",
    *ACCESSIBILITY_FIELDS,
    *SERVICE_FIELDS,
)
CSV_FIELDS = ("catalog_key", *VENUE_FIELDS, "themes", "photos", "opening_hours")
INTERVAL_PATTERN = re.compile(r"([1-7])@([0-9]{2}:[0-9]{2})-([0-9]{2}:[0-9]{2})")


@dataclass
class ImportRow:
    line: int
    venue: Venue
    theme_ids: list[int]
    photos: list[Photo]
    opening_intervals: list[OpeningInterval]


def _validate_model(
    instance: Venue | OpeningInterval | Photo, *, exclude: tuple[str, ...] = ()
) -> None:
    try:
        instance.full_clean(exclude=exclude, validate_unique=False)
    except ValidationError as error:
        raise ValidationError(
            [
                f"{field}: {message}" if field != "__all__" else message
                for field, messages in error.message_dict.items()
                for message in messages
            ]
        ) from error


def _list_items(value: str, column: str) -> list[str]:
    items = [item.strip() for item in value.split("|")]
    if "" in items:
        raise ValidationError(f"{column}: укажите непустой список без пустых элементов.")
    return items


def _opening_interval(value: str) -> OpeningInterval:
    match = INTERVAL_PATTERN.fullmatch(value)
    if match is None:
        raise ValidationError(f"opening_hours: интервал «{value}» должен иметь формат D@HH:MM-HH:MM.")
    weekday, opens_at, closes_at = match.groups()
    try:
        interval = OpeningInterval(
            weekday=int(weekday),
            opens_at=time.fromisoformat(opens_at),
            closes_at=time.fromisoformat(closes_at),
        )
    except ValueError as error:
        raise ValidationError(f"opening_hours: неверное время в интервале «{value}».") from error
    _validate_model(interval, exclude=("venue",))
    return interval


def _parse_row(line: int, values: dict[str, str], themes: dict[str, int]) -> ImportRow:
    data = {field: values[field] for field in VENUE_FIELDS}
    for field in ACCESSIBILITY_FIELDS + SERVICE_FIELDS:
        if data[field] not in {"0", "1"}:
            raise ValidationError(f"{field}: укажите 0 или 1.")
    # BooleanField принимает строки «0» и «1», DateField принимает None для музея.
    for field in ("exhibition_start", "exhibition_end"):
        if values[field] and not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", values[field]):
            raise ValidationError(f"{field}: укажите дату в формате ГГГГ-ММ-ДД.")
    venue = Venue(
        catalog_key=values["catalog_key"],
        **{field: value if value != "" else None for field, value in data.items()},
    )
    _validate_model(venue)

    codes = _list_items(values["themes"], "themes")
    unknown = sorted(set(codes) - themes.keys())
    if unknown:
        raise ValidationError(f"themes: неизвестные коды тематик: {', '.join(unknown)}.")
    if len(set(codes)) != len(codes):
        raise ValidationError("themes: коды тематик в строке должны быть уникальны.")

    photos = []
    for position, url in enumerate(_list_items(values["photos"], "photos")):
        photo = Photo(url=url, position=position)
        _validate_model(photo, exclude=("venue",))
        photos.append(photo)

    intervals = [
        _opening_interval(value) for value in _list_items(values["opening_hours"], "opening_hours")
    ]
    starts = {(interval.weekday, interval.opens_at) for interval in intervals}
    if len(starts) != len(intervals):
        raise ValidationError("opening_hours: время открытия в пределах дня должно быть уникальным.")
    return ImportRow(line, venue, [themes[code] for code in codes], photos, intervals)


def _read_rows(source: Iterable[str]) -> list[ImportRow]:
    reader = csv.reader(source, strict=True)
    line = 1
    try:
        header = next(reader, [])
        if len(header) != len(CSV_FIELDS) or set(header) != set(CSV_FIELDS):
            raise ValidationError(
                f"Строка 1: требуются следующие столбцы без повторов: {', '.join(CSV_FIELDS)}."
            )

        themes = dict(Theme.objects.values_list("code", "pk"))
        keys = set()
        rows = []
        errors = []
        while (cells := next(reader, None)) is not None:
            line += 1
            if cells:
                try:
                    if len(cells) != len(header):
                        raise ValidationError("Число полей не совпадает с заголовком.")
                    if any("\x00" in cell for cell in cells):
                        raise ValidationError("Запись содержит нулевой символ.")
                    values = dict(zip(header, (cell.strip() for cell in cells)))
                    key = values["catalog_key"]
                    if key and key in keys:
                        raise ValidationError(f"catalog_key: повтор ключа «{key}» в файле.")
                    keys.add(key)
                    rows.append(_parse_row(line, values, themes))
                except ValidationError as error:
                    errors.extend(f"Строка {line}: {message}" for message in error.messages)
            line = reader.line_num
    except csv.Error as error:
        raise ValidationError(f"Строка {reader.line_num or 1}: неверная структура CSV.") from error

    if errors:
        raise ValidationError(errors)
    if not rows:
        raise ValidationError("В CSV нет записей для импорта.")
    return rows


def import_venues(source: Iterable[str]) -> int:
    """Validate the entire file before replacing data for the listed keys."""
    rows = _read_rows(source)
    try:
        with transaction.atomic():
            # Lock existing venues in a consistent order across concurrent imports.
            for row in sorted(rows, key=lambda row: row.venue.catalog_key):
                venue, _ = Venue.objects.update_or_create(
                    catalog_key=row.venue.catalog_key,
                    defaults={field: getattr(row.venue, field) for field in VENUE_FIELDS},
                )
                venue.themes.set(row.theme_ids)
                venue.photos.all().delete()
                for photo in row.photos:
                    photo.venue = venue
                Photo.objects.bulk_create(row.photos)
                venue.opening_intervals.all().delete()
                for interval in row.opening_intervals:
                    interval.venue = venue
                OpeningInterval.objects.bulk_create(row.opening_intervals)
    except (IntegrityError, DataError) as error:
        raise ValidationError("Ошибка целостности БД. Изменения из CSV отменены.") from error
    return len(rows)

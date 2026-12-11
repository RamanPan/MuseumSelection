from argparse import ArgumentParser
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from catalog.services import import_venues


class Command(BaseCommand):
    help = "Создаёт или обновляет культурные объекты из CSV-файла в UTF-8."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("csv_file", type=Path, help="Путь к CSV-файлу")

    def handle(self, *args, **options) -> None:
        try:
            with options["csv_file"].open(encoding="utf-8-sig", newline="") as source:
                count = import_venues(source)
        except ValidationError as error:
            raise CommandError("\n".join(error.messages)) from error
        except UnicodeDecodeError as error:
            raise CommandError("Сохраните CSV-файл в кодировке UTF-8.") from error
        except OSError as error:
            raise CommandError(f"Не удалось прочитать CSV-файл: {error}") from error
        self.stdout.write(self.style.SUCCESS(f"Импортировано объектов: {count}."))

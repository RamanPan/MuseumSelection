from io import TextIOWrapper

from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse

from .forms import CatalogImportForm
from .models import ACCESSIBILITY_FIELDS, SERVICE_FIELDS, OpeningInterval, Photo, Theme, Venue
from .services import import_venues


@admin.register(Theme)
class ThemeAdmin(admin.ModelAdmin):
    list_display = ("name", "code")
    search_fields = ("name", "code")


class RequiredInline(admin.TabularInline):
    min_num = 1
    extra = 0

    def get_formset(self, request, obj=None, **kwargs):
        return super().get_formset(request, obj, validate_min=True, **kwargs)


class OpeningIntervalInline(RequiredInline):
    model = OpeningInterval


class PhotoInline(RequiredInline):
    model = Photo


@admin.register(Venue)
class VenueAdmin(admin.ModelAdmin):
    change_list_template = "admin/catalog/venue/change_list.html"
    list_display = ("name", "kind", "price", "rating", "accessibility_points", "service_points")
    list_filter = ("kind", "themes")
    search_fields = ("name", "catalog_key", "address")
    filter_horizontal = ("themes",)
    inlines = (OpeningIntervalInline, PhotoInline)
    fieldsets = (
        (None, {"fields": ("catalog_key", "name", "kind", "description", "themes", "address", "website_url")}),
        ("Посещение", {"fields": (
            "price", "rating", "visit_duration_minutes", "metro_distance_meters",
            "exhibition_start", "exhibition_end",
        )}),
        ("Доступная среда", {"fields": ACCESSIBILITY_FIELDS}),
        ("Дополнительные услуги", {"fields": SERVICE_FIELDS}),
    )

    def get_readonly_fields(self, request, obj=None):
        return ("catalog_key",) if obj else ()

    def has_add_permission(self, request: HttpRequest) -> bool:
        return super().has_add_permission(request) and request.user.has_perms([
            "catalog.add_openinginterval",
            "catalog.add_photo",
        ])

    @admin.display(description="Баллы доступности")
    def accessibility_points(self, obj: Venue) -> int:
        return obj.accessibility_score

    @admin.display(description="Баллы услуг")
    def service_points(self, obj: Venue) -> int:
        return obj.services_score

    def has_import_permission(self, request: HttpRequest) -> bool:
        return (
            self.has_add_permission(request)
            and self.has_change_permission(request)
            and request.user.has_perms([
                f"catalog.{action}_{model._meta.model_name}"
                for model in (Photo, OpeningInterval)
                for action in ("add", "change", "delete")
            ])
        )

    def get_urls(self):
        return [
            path("import/", self.admin_site.admin_view(self.import_view), name="catalog_venue_import"),
            *super().get_urls(),
        ]

    def changelist_view(self, request, extra_context=None):
        context = {**(extra_context or {}), "can_import_catalog": self.has_import_permission(request)}
        return super().changelist_view(request, extra_context=context)

    def import_view(self, request: HttpRequest) -> HttpResponse:
        if not self.has_import_permission(request):
            raise PermissionDenied

        form = CatalogImportForm()
        if request.method == "POST":
            form = CatalogImportForm(request.POST, request.FILES)
            if form.is_valid():
                upload = form.cleaned_data["csv_file"]
                try:
                    with TextIOWrapper(upload.file, encoding="utf-8-sig", newline="") as source:
                        count = import_venues(source)
                except ValidationError as error:
                    form.add_error("csv_file", error)
                except UnicodeDecodeError:
                    form.add_error("csv_file", "Сохраните CSV-файл в кодировке UTF-8.")
                except OSError:
                    form.add_error("csv_file", "Не удалось прочитать CSV-файл.")
                else:
                    self.message_user(request, f"Импортировано объектов: {count}.", messages.SUCCESS)
                    return redirect(reverse("admin:catalog_venue_changelist"))

        request.current_app = self.admin_site.name
        return TemplateResponse(request, "admin/catalog/venue/import.html", {
            **self.admin_site.each_context(request),
            "title": "Импорт культурных объектов",
            "opts": self.model._meta,
            "form": form,
        })

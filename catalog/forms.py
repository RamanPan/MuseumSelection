from django import forms

from .models import ACCESSIBILITY_FIELDS, SERVICE_FIELDS, Theme, Venue, VenueType
from .selectors import SORT_OPTIONS


COMPARISON_LIMIT = 12


def feature_label(field: str) -> str:
    return Venue._meta.get_field(field).verbose_name.capitalize()


def feature_choices(fields: tuple[str, ...]) -> list[tuple[str, str]]:
    return [(field, feature_label(field)) for field in fields]


def comparison_ids(values: list[str]) -> tuple[list[int], bool]:
    ids: dict[int, None] = {}
    invalid = False
    for value in values:
        if not (len(value) <= 19 and value.isascii() and value.isdecimal()):
            invalid = True
            continue
        pk = int(value)
        if not 0 < pk <= 2**63 - 1:
            invalid = True
            continue
        ids[pk] = None
    return list(ids)[:COMPARISON_LIMIT], invalid or len(ids) > COMPARISON_LIMIT


class CatalogImportForm(forms.Form):
    csv_file = forms.FileField(label="CSV-файл")


class CatalogFilterForm(forms.Form):
    q = forms.CharField(
        label="Поиск по названию", required=False, max_length=255,
        widget=forms.TextInput(attrs={"class": "form-control", "type": "search",
                                      "placeholder": "Например, музей истории"}),
    )
    kind = forms.ChoiceField(
        label="Тип объекта", choices=[("", "Все типы"), *VenueType.choices], required=False,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    theme = forms.ModelChoiceField(
        label="Тематика", queryset=Theme.objects.all(), empty_label="Все тематики",
        to_field_name="code", required=False, widget=forms.Select(attrs={"class": "form-select"}),
    )
    min_price = forms.DecimalField(
        label="От, ₽", min_value=0, max_digits=10, decimal_places=2, required=False,
        widget=forms.NumberInput(attrs={"class": "form-control"}),
    )
    max_price = forms.DecimalField(
        label="До, ₽", min_value=0, max_digits=10, decimal_places=2, required=False,
        widget=forms.NumberInput(attrs={"class": "form-control"}),
    )
    accessibility = forms.MultipleChoiceField(
        label="Доступная среда", choices=feature_choices(ACCESSIBILITY_FIELDS), required=False,
        widget=forms.CheckboxSelectMultiple(attrs={"class": "form-check-input"}),
    )
    services = forms.MultipleChoiceField(
        label="Дополнительные услуги", choices=feature_choices(SERVICE_FIELDS), required=False,
        widget=forms.CheckboxSelectMultiple(attrs={"class": "form-check-input"}),
    )
    sort = forms.ChoiceField(
        label="Сортировка", choices=[(key, value[0]) for key, value in SORT_OPTIONS.items()],
        required=False, widget=forms.Select(attrs={"class": "form-select"}),
    )

    def clean(self) -> dict:
        data = super().clean()
        minimum, maximum = data.get("min_price"), data.get("max_price")
        if minimum is not None and maximum is not None and minimum > maximum:
            self.add_error("max_price", "Верхняя граница должна быть не меньше нижней.")
        return data

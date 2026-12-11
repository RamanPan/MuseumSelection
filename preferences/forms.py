from collections.abc import Iterator

from django import forms

from catalog.models import ACCESSIBILITY_FIELDS, SERVICE_FIELDS, VenueType

from .models import PREFERENCE_FIELDS, WEIGHT_FIELDS, WEIGHT_RANGE, Preference


class PreferenceForm(forms.ModelForm):
    class Meta:
        model = Preference
        fields = PREFERENCE_FIELDS
        widgets = {
            "themes": forms.CheckboxSelectMultiple,
            "max_budget": forms.NumberInput(attrs={"min": 0, "max": "99999999.99"}),
            "desired_duration_minutes": forms.NumberInput(attrs={"min": 1}),
            "v": forms.NumberInput(attrs={"min": 0, "max": 1}),
            **{
                field: forms.NumberInput(attrs={"min": WEIGHT_RANGE[0], "max": WEIGHT_RANGE[1]})
                for field in WEIGHT_FIELDS
            },
        }

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.fields["venue_type"].choices = [("", "Любой тип"), *VenueType.choices]

    def accessibility_fields(self) -> Iterator[forms.BoundField]:
        return (self[field] for field in ACCESSIBILITY_FIELDS)

    def service_fields(self) -> Iterator[forms.BoundField]:
        return (self[field] for field in SERVICE_FIELDS)

    def weight_fields(self) -> Iterator[forms.BoundField]:
        return (self[field] for field in WEIGHT_FIELDS)

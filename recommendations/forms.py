from django import forms

from preferences.forms import PreferenceForm

from .domain.criteria import CRITERIA


CRITERION_HELP = {
    "price": "Цена билета в рублях. Чем ниже стоимость, тем лучше.",
    "rating": "Оценка посетителей от 1 до 5. Чем выше рейтинг, тем лучше.",
    "themes": "Доля выбранных вами тематик, которые есть у объекта. Без выбора тематик оценка у всех объектов равна нулю.",
    "transport": "Расстояние до ближайшей станции метро в метрах. Чем ближе, тем лучше.",
    "duration": "Разница между типичной и желаемой длительностью в минутах. Чем меньше разница, тем лучше.",
    "accessibility": "По одному баллу за доступный вход, доступ между этажами, адаптированный санузел и доступность основных экспозиций.",
    "services": "По одному баллу за аудиогид, экскурсии, интерактивные экспозиции, образовательные мероприятия и мастер-классы.",
}


class RecommendationForm(PreferenceForm):
    visit_date = forms.DateField(
        label="Предполагаемая дата посещения",
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.fields["desired_duration_minutes"].required = True
        for name in ("visit_date", "max_budget", "desired_duration_minutes"):
            self.fields[name].widget.attrs["class"] = "form-control"
        self.fields["venue_type"].widget.attrs["class"] = "form-select"

        for criterion in CRITERIA:
            field = self.fields[f"weight_{criterion.key}"]
            field.help_text = CRITERION_HELP[criterion.key]
            self._use_range(field, step="1")

        v = self.fields["v"]
        v.label = "Параметр компромисса v"
        v.help_text = (
            "Ближе к 1 важнее суммарное отклонение по всем критериям. "
            "Ближе к 0 важнее самое большое отклонение по одному критерию. "
            "При 0,5 оба показателя одинаково важны."
        )
        self._use_range(v, step="0.01")

    @staticmethod
    def _use_range(field: forms.Field, *, step: str) -> None:
        field.widget = forms.NumberInput(attrs={
            **field.widget.attrs, "type": "range", "class": "form-range", "step": step,
        })

    @classmethod
    def from_snapshot(cls, parameters: dict) -> tuple["RecommendationForm", list[str]]:
        initial = {
            "visit_date": parameters["visit_date"],
            "venue_type": parameters["venue_type"],
            "max_budget": parameters["max_budget"],
            "desired_duration_minutes": parameters["desired_duration_minutes"],
            "v": parameters["v"],
            **dict.fromkeys(parameters["required_accessibility"] + parameters["desired_services"], True),
            **{f"weight_{c.key}": weight for c, weight in zip(CRITERIA, parameters["weights"], strict=True)},
        }
        themes = parameters["themes"]
        form = cls(initial=initial)
        if not themes:
            return form, []
        current_ids = set(form.fields["themes"].queryset.filter(
            pk__in=[theme["id"] for theme in themes],
        ).values_list("pk", flat=True))
        form.initial["themes"] = current_ids
        return form, [theme["name"] for theme in themes if theme["id"] not in current_ids]

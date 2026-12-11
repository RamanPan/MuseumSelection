from math import isclose

from .domain.vikor import TOLERANCE, VikorResult


def explain_selection(result: VikorResult) -> str:
    if not result.ids:
        return "Подходящих объектов нет. Попробуйте изменить дату или обязательные ограничения."
    if len(result.ids) == 1:
        return "Подходит один объект. Он рекомендован без проверки преимущества и устойчивости."
    if not result.c1:
        return (
            "Преимущество лидера недостаточно. Рекомендованы все объекты, "
            "у которых отставание по Q от первого места меньше порога DQ."
        )
    if not result.c2:
        return "Преимущество достигнуто, но лидер неустойчив. Рекомендованы первые два объекта по Q."
    return "Лидер по Q имеет приемлемое преимущество и устойчивость. Рекомендован один объект."


def assess_contributions(deviations: list[float], criteria: list[dict]) -> list[str]:
    active = [
        value for value, criterion in zip(deviations, criteria, strict=True)
        if criterion["weight"] and not criterion["constant"]
    ]
    low, high = (min(active), max(active)) if active else (0, 0)
    labels = []
    for value, criterion in zip(deviations, criteria, strict=True):
        if criterion["weight"] == 0:
            label = "Нулевой вес"
        elif criterion["constant"]:
            label = "Одинаково у всех объектов"
        elif isclose(low, high, abs_tol=TOLERANCE, rel_tol=0):
            label = "Равный вклад"
        elif isclose(value, low, abs_tol=TOLERANCE, rel_tol=0):
            label = "Преимущество"
        elif isclose(value, high, abs_tol=TOLERANCE, rel_tol=0):
            label = "Слабая сторона"
        else:
            label = "Промежуточный вклад"
        labels.append(label)
    return labels

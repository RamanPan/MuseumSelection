"""Пять шагов VIKOR по Papathanasiou и Ploskas, §2.2, формулы (2.2)–(2.7)."""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import pyomo.environ as pyo
from numpy.typing import ArrayLike, NDArray

from .vikor_validation import FloatArray, validate_input

TOLERANCE = 1e-12


@dataclass(frozen=True)
class VikorResult:
    """Оценки идут в порядке строк матрицы, рейтинги и рекомендации содержат ID."""

    ids: tuple[int, ...]
    matrix: FloatArray
    weights: FloatArray
    best: FloatArray
    worst: FloatArray
    deviations: FloatArray
    s: FloatArray
    r: FloatArray
    q: FloatArray
    rank_s: tuple[int, ...]
    rank_r: tuple[int, ...]
    rank_q: tuple[int, ...]
    dq: float | None
    c1: bool | None
    c2: bool | None
    compromise_ids: tuple[int, ...]


def best_worst_fij(matrix: FloatArray, modes: NDArray[np.str_]) -> tuple[FloatArray, FloatArray]:
    """Шаг 1. Находит лучшее и худшее значения каждого критерия по (2.2)–(2.3)."""
    if not len(matrix):
        return np.empty(0), np.empty(0)
    low, high = matrix.min(axis=0), matrix.max(axis=0)
    maximize = modes == "max"
    return np.where(maximize, high, low), np.where(maximize, low, high)


def _solve_r(deviations: FloatArray) -> FloatArray:
    """Решает линейную задачу для всех R по формуле (2.5)."""
    rows, columns = deviations.shape
    model = pyo.ConcreteModel()
    model.R = pyo.Var(range(rows), domain=pyo.NonNegativeReals)

    # R[i] не меньше любого отклонения в строке. В минимуме оно равно наибольшему.
    model.regret_bounds = pyo.Constraint(
        range(rows), range(columns), rule=lambda m, i, j: m.R[i] >= float(deviations[i, j]),
    )
    model.minimize_regret = pyo.Objective(expr=sum(model.R.values()), sense=pyo.minimize)

    # SOLVER: создаём решатель HiGHS через Pyomo и запускаем решение задачи для всех R.
    solver = pyo.SolverFactory("highs")
    if not solver.available(exception_flag=False):
        raise RuntimeError("HiGHS is required for VIKOR. Install highspy.")
    result = solver.solve(model, load_solutions=False)
    if not pyo.check_optimal_termination(result):
        raise RuntimeError(f"HiGHS failed to compute R: {result.solver.termination_condition}")

    # Только после подтверждения оптимальности передаём найденные R в расчёт Q.
    model.solutions.load_from(result)
    return np.array([pyo.value(model.R[i]) for i in range(rows)])


def calculate_sr(
    matrix: FloatArray, weights: FloatArray, best: FloatArray, worst: FloatArray,
) -> tuple[FloatArray, FloatArray, FloatArray]:
    """Шаг 2. Возвращает взвешенные отклонения, их сумму S и максимум R по (2.4)–(2.5)."""
    if not len(matrix):
        return np.empty_like(matrix), np.empty(0), np.empty(0)

    # Если разность экстремумов переполняет float64, делим числитель и знаменатель на 2.
    with np.errstate(over="ignore"):
        wide = np.isinf(best - worst)
    scale = np.where(wide, 0.5, 1.0)
    ideal = best * scale
    span = ideal - worst * scale
    # Постоянный критерий не различает альтернативы. Его вклад оставляем нулевым.
    distances = np.divide(ideal - matrix * scale, span, out=np.zeros_like(matrix), where=span != 0)
    deviations = distances * weights
    s = deviations.sum(axis=1)
    r = _solve_r(deviations)
    return deviations, s, r


def _relative(scores: FloatArray) -> FloatArray:
    """Приводит S или R к шкале [0, 1], сохраняя нулевой вклад при равенстве оценок."""
    if not scores.size:
        return np.empty(0)
    span = np.ptp(scores)
    if span == 0:
        return np.zeros_like(scores)
    return (scores - scores.min()) / span


def calculate_q(s: FloatArray, r: FloatArray, v: float) -> FloatArray:
    """Шаг 3. Объединяет суммарное и максимальное отклонения по (2.6) без округления."""
    return v * _relative(s) + (1 - v) * _relative(r)


def rank_alternatives(scores: FloatArray, ids: tuple[int, ...]) -> list[int]:
    """Шаг 4. Сортирует индексы строк по возрастанию оценки, при равенстве по ID."""
    return sorted(range(len(ids)), key=lambda i: (scores[i], ids[i]))


def compromise_solution(
    by_q: list[int], s: FloatArray, r: FloatArray, q: FloatArray,
) -> tuple[float | None, bool | None, bool | None, list[int]]:
    """Шаг 5. Проверяет преимущество и устойчивость лидера и возвращает выбранные строки."""
    # Порог (2.7) и обе проверки применимы только при наличии второго места.
    if len(by_q) < 2:
        return None, None, None, by_q

    leader, runner_up = by_q[:2]
    dq = 1 / (len(by_q) - 1)
    gaps = q - q[leader]
    # C1 проверяет отрыв от второго места, C2 — лидерство по S или R с учётом ничьих.
    c1 = bool(gaps[runner_up] >= dq - TOLERANCE)
    c2 = bool(s[leader] - s.min() <= TOLERANCE or r[leader] - r.min() <= TOLERANCE)
    if c1:
        selected = by_q[:1] if c2 else by_q[:2]
    else:
        selected = [i for i in by_q if gaps[i] < dq - TOLERANCE]
    return dq, c1, c2, selected


def rank_vikor(
    ids: Sequence[int], matrix: ArrayLike, weights: ArrayLike,
    directions: Sequence[str], v: float = 0.5,
) -> VikorResult:
    """Ранжирует строки матрицы и выбирает компромиссные альтернативы.

    Для каждого столбца задаются вес и направление min или max.
    Параметр v задаёт долю S в Q, оставшаяся доля приходится на R.
    """
    identifiers, data, w, modes, v = validate_input(ids, matrix, weights, directions, v)
    best, worst = best_worst_fij(data, modes)
    deviations, s, r = calculate_sr(data, w, best, worst)
    q = calculate_q(s, r, v)
    by_s = rank_alternatives(s, identifiers)
    by_r = rank_alternatives(r, identifiers)
    by_q = rank_alternatives(q, identifiers)
    dq, c1, c2, selected = compromise_solution(by_q, s, r, q)

    def ranked_ids(indices: Sequence[int]) -> tuple[int, ...]:
        """Преобразует номера строк в исходные идентификаторы альтернатив."""
        return tuple(identifiers[i] for i in indices)

    return VikorResult(
        ids=identifiers, matrix=data, weights=w, best=best, worst=worst,
        deviations=deviations, s=s, r=r, q=q, rank_s=ranked_ids(by_s),
        rank_r=ranked_ids(by_r), rank_q=ranked_ids(by_q), dq=dq, c1=c1,
        c2=c2, compromise_ids=ranked_ids(selected),
    )

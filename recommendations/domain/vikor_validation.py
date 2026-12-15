"""Проверка входных данных VIKOR и нормализация весов."""

from collections.abc import Sequence
from decimal import Decimal
from numbers import Integral, Real

import numpy as np
from numpy.typing import ArrayLike, NDArray

FloatArray = NDArray[np.float64]


def _numbers(value: ArrayLike, field: str) -> FloatArray:
    """Возвращает копию числовых данных в float64 и отклоняет пропуски и бесконечности."""
    try:
        if np.ma.is_masked(value):
            raise ValueError
        array = np.asarray(value)
        if array.dtype.kind == "O":
            if any(not isinstance(x, (Real, Decimal)) or isinstance(x, bool)
                   for x in array.flat):
                raise ValueError
        elif array.dtype.kind not in "iuf":
            raise ValueError
        result = array.astype(np.float64)
        if not np.isfinite(result).all():
            raise ValueError
    except (ValueError, TypeError, OverflowError) as error:
        raise ValueError(f"{field} must contain finite real numbers") from error
    return result


def _identifiers(ids: Sequence[int]) -> tuple[int, ...]:
    """Проверяет, что каждой строке соответствует уникальный целочисленный ID."""
    try:
        values = tuple(ids)
    except TypeError as error:
        raise ValueError("ids must be a sequence of integers") from error
    if np.ma.is_masked(ids) or isinstance(ids, (str, bytes)) or any(
        not isinstance(x, Integral) or isinstance(x, bool) for x in values
    ):
        raise ValueError("ids must contain integers")
    if len(set(values)) != len(values):
        raise ValueError("ids must be unique")
    return tuple(map(int, values))


def validate_input(
    ids: Sequence[int], matrix: ArrayLike, weights: ArrayLike,
    directions: Sequence[str], v: float,
) -> tuple[tuple[int, ...], FloatArray, FloatArray, NDArray[np.str_], float]:
    """Проверяет размеры и значения входов и возвращает данные с нормированными весами."""
    identifiers = _identifiers(ids)
    data = _numbers(matrix, "matrix")
    w = _numbers(weights, "weights")
    if w.ndim != 1 or not w.size or (w < 0).any() or w.max() == 0:
        raise ValueError("weights must be a nonnegative vector with a positive sum")
    if data.shape != (len(identifiers), w.size):
        raise ValueError("matrix shape must match ids and weights")
    try:
        modes = np.asarray(directions)
        if (modes.shape != w.shape or np.ma.is_masked(directions)
                or not np.isin(modes, ["min", "max"]).all()):
            raise ValueError
    except (ValueError, TypeError) as error:
        raise ValueError("directions must specify min or max for each criterion") from error
    parameter = _numbers(v, "v")
    if parameter.ndim != 0 or not 0 <= parameter <= 1:
        raise ValueError("v must be a scalar between 0 and 1")
    v = float(parameter)
    # Нормируем веса до суммы 1. При переполнении сначала меняем общий масштаб.
    with np.errstate(over="ignore"):
        total = w.sum()
    if np.isinf(total):
        w /= w.max()
        total = w.sum()
    w /= total
    return identifiers, data, w, modes, v

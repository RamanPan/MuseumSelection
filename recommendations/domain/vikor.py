"""Classical five-stage VIKOR for a real-valued decision matrix."""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from numbers import Integral, Real

import numpy as np
from numpy.typing import ArrayLike, NDArray


FloatArray = NDArray[np.float64]
TOLERANCE = 1e-12


@dataclass(frozen=True)
class VikorResult:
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


def _numbers(value: ArrayLike, field: str) -> FloatArray:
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


def _deviations(matrix: FloatArray, best: FloatArray, worst: FloatArray) -> FloatArray:
    # Halve only columns whose finite extrema have an overflowing difference.
    with np.errstate(over="ignore"):
        wide = np.isinf(best - worst)
    scale = np.where(wide, 0.5, 1.0)
    ideal = best * scale
    span = ideal - worst * scale
    return np.divide(ideal - matrix * scale, span,
                     out=np.zeros_like(matrix), where=span != 0)


def _relative(scores: FloatArray) -> FloatArray:
    span = np.ptp(scores)
    if span == 0:
        return np.zeros_like(scores)
    return (scores - scores.min()) / span


def rank_vikor(
    ids: Sequence[int], matrix: ArrayLike, weights: ArrayLike,
    directions: Sequence[str], v: float = 0.5,
) -> VikorResult:
    """Rank by ascending S, R and Q and select compromises. See docs/vikor.md."""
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
    with np.errstate(over="ignore"):
        total = w.sum()
    if np.isinf(total):
        w /= w.max()
        total = w.sum()
    w /= total

    if identifiers:
        low, high = data.min(axis=0), data.max(axis=0)
        best = np.where(modes == "max", high, low)
        worst = np.where(modes == "max", low, high)
        deviations = _deviations(data, best, worst) * w
    else:
        best, worst = np.empty(0), np.empty(0)
        deviations = np.empty_like(data)
    s = deviations.sum(axis=1)
    r = deviations.max(axis=1)
    q = v * _relative(s) + (1 - v) * _relative(r) if identifiers else np.empty(0)

    def order(scores: FloatArray) -> list[int]:
        return sorted(range(len(identifiers)), key=lambda i: (scores[i], identifiers[i]))

    def ranked_ids(indices: Sequence[int]) -> tuple[int, ...]:
        return tuple(identifiers[i] for i in indices)

    by_q = order(q)
    dq = c1 = c2 = None
    selected = by_q
    if len(by_q) >= 2:
        leader = by_q[0]
        dq = 1 / (len(by_q) - 1)
        at_threshold = q - q[leader] >= dq - TOLERANCE
        c1 = bool(at_threshold[by_q[1]])
        c2 = bool(s[leader] - s.min() <= TOLERANCE or r[leader] - r.min() <= TOLERANCE)
        if c1:
            selected = by_q[:1] if c2 else by_q[:2]
        else:
            selected = [i for i in by_q if not at_threshold[i]]

    return VikorResult(
        ids=identifiers, matrix=data, weights=w, best=best, worst=worst,
        deviations=deviations, s=s, r=r, q=q, rank_s=ranked_ids(order(s)),
        rank_r=ranked_ids(order(r)), rank_q=ranked_ids(by_q), dq=dq, c1=c1,
        c2=c2, compromise_ids=ranked_ids(selected),
    )

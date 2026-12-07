"""Математика: СТП и показатели кучности.

Все функции принимают массив точек формы (n, 2) в миллиметрах.
"""

from __future__ import annotations

import math
import random
from typing import Sequence

import numpy as np

# Коэффициент перехода от среднего квадратического отклонения к срединному
# (вероятному) отклонению нормального закона: E = 0,6745·σ.
K_MEDIAN = 0.6745


def as_points(points: Sequence[Sequence[float]]) -> np.ndarray:
    pts = np.asarray(points, dtype=float).reshape(-1, 2)
    return pts


# ---------------------------------------------------------------------------
# Средняя точка попадания
# ---------------------------------------------------------------------------

def mpi_mean(points) -> tuple[float, float]:
    """СТП как среднее арифметическое координат.

    Совпадает с ручным способом «последовательного деления отрезков» из
    наставлений: середина отрезка между 1-й и 2-й пробоинами, затем 1/3 к 3-й,
    затем 1/4 к 4-й и т. д.
    """
    pts = as_points(points)
    if len(pts) == 0:
        raise ValueError("Нет пробоин для расчёта СТП")
    c = pts.mean(axis=0)
    return float(c[0]), float(c[1])


def mpi_sequential_division(points) -> tuple[float, float]:
    """Ручной способ последовательного деления отрезков (для демонстрации
    и проверки эквивалентности со средним)."""
    pts = as_points(points)
    if len(pts) == 0:
        raise ValueError("Нет пробоин для расчёта СТП")
    p = pts[0].copy()
    for k in range(1, len(pts)):
        # точка делит отрезок [p, pts[k]] в отношении 1 : k от p
        p = p + (pts[k] - p) / (k + 1)
    return float(p[0]), float(p[1])


def mpi_axes(points) -> tuple[float, float]:
    """СТП способом осей рассеивания.

    Горизонтальная ось делит пробоины пополам по высоте, вертикальная — по
    боковому направлению; СТП — пересечение осей. Математически это медиана
    по каждой координате.
    """
    pts = as_points(points)
    if len(pts) == 0:
        raise ValueError("Нет пробоин для расчёта СТП")
    return float(np.median(pts[:, 0])), float(np.median(pts[:, 1]))


# ---------------------------------------------------------------------------
# Минимальная охватывающая окружность (алгоритм Уэлцля)
# ---------------------------------------------------------------------------

def _circle_two(a, b):
    cx, cy = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    return (cx, cy, math.hypot(a[0] - cx, a[1] - cy))


def _circle_three(a, b, c):
    ax, ay = a
    bx, by = b
    cx, cy = c
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:  # точки на одной прямой — берём окружность по самой длинной паре
        cands = [_circle_two(a, b), _circle_two(a, c), _circle_two(b, c)]
        return max(cands, key=lambda t: t[2])
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay)
          + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx)
          + (cx * cx + cy * cy) * (bx - ax)) / d
    return (ux, uy, math.hypot(ax - ux, ay - uy))


def _inside(c, p, eps=1e-9):
    return math.hypot(p[0] - c[0], p[1] - c[1]) <= c[2] + eps


def min_enclosing_circle(points) -> tuple[float, float, float]:
    """Наименьшая окружность, содержащая все точки: (cx, cy, r).

    Итеративный вариант алгоритма Уэлцля, ожидаемое время O(n).
    Именно эта окружность отвечает требованию наставлений «все пробоины
    вмещаются в круг (габарит) диаметром D»: её центр не обязан совпадать с СТП.
    """
    pts = [tuple(map(float, p)) for p in as_points(points)]
    if not pts:
        raise ValueError("Нет точек")
    if len(pts) == 1:
        return (pts[0][0], pts[0][1], 0.0)
    rnd = random.Random(12345)          # детерминированно: один и тот же ответ на одних данных
    rnd.shuffle(pts)
    c = (pts[0][0], pts[0][1], 0.0)
    for i in range(1, len(pts)):
        if _inside(c, pts[i]):
            continue
        c = (pts[i][0], pts[i][1], 0.0)
        for j in range(i):
            if _inside(c, pts[j]):
                continue
            c = _circle_two(pts[i], pts[j])
            for k in range(j):
                if not _inside(c, pts[k]):
                    c = _circle_three(pts[i], pts[j], pts[k])
    return c


# ---------------------------------------------------------------------------
# Показатели кучности
# ---------------------------------------------------------------------------

def extreme_spread(points) -> float:
    """ES — наибольшее расстояние между центрами двух пробоин."""
    pts = as_points(points)
    if len(pts) < 2:
        return 0.0
    diff = pts[:, None, :] - pts[None, :, :]
    return float(np.sqrt((diff ** 2).sum(-1)).max())


def radii(points, center) -> np.ndarray:
    pts = as_points(points)
    return np.hypot(pts[:, 0] - center[0], pts[:, 1] - center[1])


def r_percent(points, center, share: float) -> float:
    """Радиус круга с центром `center`, вмещающего не менее `share` пробоин.

    R100 — share=1.0, R50 — share=0.5. Для n=10 R50 — 5-е по удалённости
    расстояние, для n=4 — 2-е.
    """
    r = np.sort(radii(points, center))
    if len(r) == 0:
        return 0.0
    k = max(1, math.ceil(share * len(r) - 1e-9))
    return float(r[k - 1])


def mean_radius(points, center) -> float:
    r = radii(points, center)
    return float(r.mean()) if len(r) else 0.0


def sigma_circular(points, center) -> float:
    """Оценка параметра σ кругового нормального рассеивания по среднему
    радиусу: MR = σ·√(π/2) ≈ 1,253σ."""
    return mean_radius(points, center) / math.sqrt(math.pi / 2)


def median_deviations(points) -> tuple[float, float]:
    """Срединные отклонения по высоте (Вв) и по боку (Вб): E = 0,6745·s,
    где s — выборочное СКО (n−1)."""
    pts = as_points(points)
    if len(pts) < 2:
        return 0.0, 0.0
    s = pts.std(axis=0, ddof=1)
    return float(K_MEDIAN * s[1]), float(K_MEDIAN * s[0])


def enclosing_diameter(points, hole_d: float = 0.0, by_edges: bool = False):
    """Диаметр минимальной охватывающей окружности.

    by_edges=False — по центрам пробоин (как обычно измеряют);
    by_edges=True — по внешним краям (к диаметру добавляется диаметр пробоины).
    Возвращает (cx, cy, D).
    """
    cx, cy, r = min_enclosing_circle(points)
    d = 2 * r + (hole_d if by_edges else 0.0)
    return cx, cy, d


def best_drop_one(points, hole_d: float = 0.0, by_edges: bool = False):
    """Какую одну пробоину исключить, чтобы габарит оставшихся был минимальным.

    Используется для правила наставлений «в крайнем случае три, если одна из
    пробоин резко отклонилась от остальных». Возвращает (индекс, диаметр).
    """
    pts = as_points(points)
    best = (None, float("inf"))
    for i in range(len(pts)):
        rest = np.delete(pts, i, axis=0)
        _, _, d = enclosing_diameter(rest, hole_d, by_edges)
        if d < best[1]:
            best = (i, d)
    return best

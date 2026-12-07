"""Оценка серии выстрелов по профилю модели: СТП, кучность, проверки, поправки."""

from __future__ import annotations

import math
import time
from typing import Optional, Sequence

import numpy as np

from . import stats
from .models import Check, Evaluation, GroupStats, Hole
from .profiles import CorrectionRule, Profile

MPI_METHOD_NAMES = {
    "mean": "среднее арифметическое (последовательное деление отрезков)",
    "axes": "оси рассеивания (медиана)",
}


def group_stats(points: np.ndarray, mpi: tuple[float, float], hole_d: float,
                by_edges: bool) -> GroupStats:
    cx, cy, d = stats.enclosing_diameter(points, hole_d, by_edges)
    e_v, e_h = stats.median_deviations(points)
    return GroupStats(
        n=len(points),
        enclosing_center=(cx, cy),
        enclosing_diameter=d,
        extreme_spread=stats.extreme_spread(points),
        r50=stats.r_percent(points, mpi, 0.5),
        r100=stats.r_percent(points, mpi, 1.0),
        mean_radius=stats.mean_radius(points, mpi),
        sigma=stats.sigma_circular(points, mpi),
        e_v=e_v,
        e_h=e_h,
    )


def _fmt_mm(v: float) -> str:
    return f"{abs(v):.0f} мм"


def _plural(n: int, unit: str) -> str:
    """Склонение распространённых единиц: 1 номер, 2 номера, 5 номеров."""
    forms = {"номер": ("номер", "номера", "номеров"), "шаг": ("шаг", "шага", "шагов"),
             "типоразмер": ("типоразмер", "типоразмера", "типоразмеров")}
    head, _, tail = unit.partition(" ")
    if head not in forms:
        return unit
    f = forms[head]
    k = n % 100
    if 11 <= k <= 14:
        w = f[2]
    elif n % 10 == 1:
        w = f[0]
    elif 2 <= n % 10 <= 4:
        w = f[1]
    else:
        w = f[2]
    return (w + " " + tail).strip()


def correction_text(rule: Optional[CorrectionRule], delta: float, axis: str) -> Optional[str]:
    """Рекомендация по одной оси.

    delta — отклонение СТП от КТ по оси (dy > 0 — СТП выше КТ, dx > 0 — правее).
    """
    if rule is None or abs(delta) < 5.0:      # менее 5 мм — поправка не имеет смысла
        return None
    if axis == "v":
        where = "выше" if delta > 0 else "ниже"
        need = "down" if delta > 0 else "up"      # куда надо сдвинуть СТП
        head = f"По высоте: СТП {where} КТ на {_fmt_mm(delta)}"
        bigger, smaller = "выше", "ниже"
    else:
        where = "правее" if delta > 0 else "левее"
        need = "left" if delta > 0 else "right"
        head = f"По боку: СТП {where} КТ на {_fmt_mm(delta)}"
        bigger, smaller = "вправо", "влево"
    increase = (rule.increase_moves_mpi == need)
    direction = bigger if increase else smaller
    verb = "заменить" if axis == "v" else "переместить"
    element = rule.element[:1].upper() + rule.element[1:]
    if rule.step_shift_mm and rule.unit.startswith("мм"):
        # непрерывная величина: перемещение (изменение высоты) элемента в мм
        amount = abs(delta) / rule.step_shift_mm
        a_s = f"{amount:.2f}".replace(".", ",")
        per = f"{rule.step_shift_mm:.0f} мм смещения СТП на 1 мм"
        if axis == "v":
            action = (f"{element} — {verb} на {'более высокий' if increase else 'более низкий'}, "
                      f"разница ≈{a_s} мм ({per})")
        else:
            action = f"{element} — {verb} {direction} на ≈{a_s} мм ({per})"
        return f"{head} → {action}."
    if rule.step_shift_mm:
        steps = max(1, round(abs(delta) / rule.step_shift_mm))
        if axis == "v":
            action = (f"{element} — {verb} на {steps} {_plural(steps, rule.unit)} {direction} "
                      f"(≈{rule.step_shift_mm:.0f} мм на один)")
        else:
            action = f"{element} — {verb} {direction} на {steps} {_plural(steps, rule.unit)}"
    else:
        what = "на более высокий" if (axis == "v" and increase) else (
            "на более низкий" if axis == "v" else direction)
        action = f"{element} — {verb} {what} (величину подобрать: шаг в источниках не указан)"
    return f"{head} → {action}."


def evaluate(holes: Sequence[Hole], profile: Profile, *,
             distance_m: Optional[float] = None,
             scale_tolerances: bool = False,
             mpi_method: Optional[str] = None,
             tolerance_mode: Optional[str] = None,
             allow_drop_one: Optional[bool] = None) -> Evaluation:
    """Главная функция расчёта.

    holes            — пробоины в мм относительно ТП (Y вверх)
    distance_m       — фактическая дальность стрельбы (по умолчанию — из профиля)
    scale_tolerances — пересчитать линейные допуски пропорционально дальности
                       (сохранение угловой величины; допущение, не норматив)
    """
    t0 = time.perf_counter()
    holes = list(holes)
    method = mpi_method or profile.mpi_method
    tol_mode = tolerance_mode or profile.mpi_tolerance_mode
    drop_allowed = profile.allow_drop_one if allow_drop_one is None else allow_drop_one
    dist = distance_m or profile.distance_m
    factor = dist / profile.distance_m if (scale_tolerances and profile.distance_m) else 1.0

    warnings: list[str] = []
    if len(holes) != profile.shots:
        warnings.append(f"Найдено пробоин: {len(holes)}, по профилю выстрелов: {profile.shots}. "
                        "Проверьте мишень (возможны слившиеся пробоины) и при необходимости "
                        "добавьте или удалите пробоины вручную.")
    if abs(dist - profile.distance_m) > 1e-6:
        if scale_tolerances:
            warnings.append(f"Допуски пересчитаны с {profile.distance_m:g} м на {dist:g} м "
                            f"(×{factor:.2f}) — это допущение, а не норматив.")
        else:
            warnings.append(f"Дальность {dist:g} м отличается от дальности профиля "
                            f"{profile.distance_m:g} м; допуски не пересчитывались.")

    kt = (float(profile.control_point_mm[0]), float(profile.control_point_mm[1]))
    ev = Evaluation(profile_id=profile.id, profile_name=profile.name, holes=holes,
                    used=list(range(len(holes))), dropped=None,
                    mpi=(0.0, 0.0), mpi_mean=(0.0, 0.0), mpi_axes=(0.0, 0.0),
                    control_point=kt, deviation=(0.0, 0.0), deviation_abs=0.0,
                    group=None, warnings=warnings, distance_m=dist, scale_factor=factor)
    if not holes:
        ev.warnings.append("Пробоины не найдены.")
        ev.calc_time_ms = (time.perf_counter() - t0) * 1000
        return ev

    pts = np.array([h.xy for h in holes], dtype=float)
    by_edges = profile.group_measure_by == "edges"
    hole_d = profile.hole_d
    gmax = profile.group_max_diameter_mm * factor if profile.group_max_diameter_mm else None

    # --- правило «три из четырёх» ------------------------------------------
    used = list(range(len(holes)))
    if gmax and drop_allowed and len(holes) >= 4:
        _, _, d_all = stats.enclosing_diameter(pts, hole_d, by_edges)
        if d_all > gmax:
            i, d_rest = stats.best_drop_one(pts, hole_d, by_edges)
            if i is not None and d_rest <= gmax:
                rest = [k for k in range(len(holes)) if k != i]
                far_ok = True
                lim = profile.outlier_min_distance_mm
                if lim:
                    c = stats.mpi_mean(pts[rest])
                    dist_i = float(np.hypot(*(pts[i] - np.asarray(c))))
                    far_ok = dist_i > lim * factor
                    if not far_ok:
                        ev.warnings.append(
                            f"Пробоина № {i + 1} удалена от СТП остальных на {dist_i:.0f} мм — это не больше "
                            f"{lim * factor:.0f} мм, поэтому она не считается оторвавшейся и остаётся в расчёте.")
                if far_ok:
                    used = rest
                    ev.dropped = i
                    ev.warnings.append(
                        f"Пробоина № {i + 1} резко отклонилась от остальных и исключена "
                        f"(правило наставлений: «в крайнем случае три»). СТП определена по {len(used)} пробоинам.")
    ev.used = used
    upts = pts[used]

    # --- СТП ----------------------------------------------------------------
    ev.mpi_mean = stats.mpi_mean(upts)
    ev.mpi_axes = stats.mpi_axes(upts)
    ev.mpi = ev.mpi_axes if method == "axes" else ev.mpi_mean
    dx, dy = ev.mpi[0] - kt[0], ev.mpi[1] - kt[1]
    ev.deviation = (dx, dy)
    ev.deviation_abs = math.hypot(dx, dy)

    # --- кучность -----------------------------------------------------------
    ev.group = group_stats(upts, ev.mpi, hole_d, by_edges)

    # --- проверки -----------------------------------------------------------
    checks: list[Check] = []
    if gmax:
        what = "по краям пробоин" if by_edges else "по центрам пробоин"
        checks.append(Check("Кучность: габарит (Ø охватывающего круга)",
                            ev.group.enclosing_diameter, gmax,
                            ev.group.enclosing_diameter <= gmax + 1e-9, note=what))
    if profile.mpi_tolerance_mm:
        tol = profile.mpi_tolerance_mm * factor
        if tol_mode == "per_axis":
            checks.append(Check("Отклонение СТП по высоте", abs(dy), tol, abs(dy) <= tol + 1e-9))
            checks.append(Check("Отклонение СТП по боку", abs(dx), tol, abs(dx) <= tol + 1e-9))
        else:
            checks.append(Check("Отклонение СТП от КТ", ev.deviation_abs, tol,
                                ev.deviation_abs <= tol + 1e-9))
    if profile.r50_max_mm:
        lim = profile.r50_max_mm * factor
        checks.append(Check("Кучность: R50", ev.group.r50, lim, ev.group.r50 <= lim + 1e-9))
    if profile.r100_max_mm:
        lim = profile.r100_max_mm * factor
        checks.append(Check("Кучность: R100", ev.group.r100, lim, ev.group.r100 <= lim + 1e-9))
    ev.checks = checks
    ev.ok = bool(checks) and all(c.ok for c in checks)

    # --- поправки -----------------------------------------------------------
    mpi_failed = any((not c.ok) and "СТП" in c.name for c in checks)
    if mpi_failed:
        for txt in (correction_text(profile.vertical, dy, "v"),
                    correction_text(profile.horizontal, dx, "h")):
            if txt:
                ev.corrections.append(txt)
        ev.corrections.append("После исправления повторить стрельбу.")
    elif profile.mpi_tolerance_mm:
        ev.corrections.append("Поправки прицельных приспособлений не требуются.")
    group_failed = any((not c.ok) and "Кучность" in c.name for c in checks)
    if group_failed:
        ev.corrections.insert(0, "Кучность не соответствует норме: осмотреть оружие, "
                                 "повторить стрельбу; при повторном несоответствии — в ремонт.")

    ev.calc_time_ms = (time.perf_counter() - t0) * 1000
    return ev

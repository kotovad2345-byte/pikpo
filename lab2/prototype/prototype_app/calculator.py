"""Расчёт СТП, показателей кучности, вердикта и поправок (чистый Python)."""

from __future__ import annotations

import math
import statistics
import time
from typing import Optional, Sequence

from .models import Check, CorrectionRule, Evaluation, GroupStats, Hole, Profile

MPI_METHOD_NAMES = {
    "mean": "среднее арифметическое",
    "axes": "оси рассеивания (медиана)",
}


def _circle_from_2(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float, float]:
    cx, cy = (a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0
    return cx, cy, math.hypot(a[0] - b[0], a[1] - b[1]) / 2.0


def _circle_from_3(a: tuple[float, float], b: tuple[float, float],
                   c: tuple[float, float]) -> Optional[tuple[float, float, float]]:
    ax, ay = a
    bx, by = b
    cx, cy = c
    d = 2.0 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-9:
        return None
    a2 = ax * ax + ay * ay
    b2 = bx * bx + by * by
    c2 = cx * cx + cy * cy
    ux = (a2 * (by - cy) + b2 * (cy - ay) + c2 * (ay - by)) / d
    uy = (a2 * (cx - bx) + b2 * (ax - cx) + c2 * (bx - ax)) / d
    return ux, uy, math.hypot(ux - ax, uy - ay)


def min_enclosing_circle(pts: Sequence[tuple[float, float]]) -> tuple[float, float, float]:
    """Минимальная охватывающая окружность (cx, cy, diameter) по центрам точек."""
    n = len(pts)
    if n == 0:
        return 0.0, 0.0, 0.0
    if n == 1:
        return pts[0][0], pts[0][1], 0.0

    def covers(circle: tuple[float, float, float]) -> bool:
        cx, cy, r = circle
        return all(math.hypot(px - cx, py - cy) <= r + 1e-7 for px, py in pts)

    best: Optional[tuple[float, float, float]] = None
    for i in range(n):
        for j in range(i + 1, n):
            c = _circle_from_2(pts[i], pts[j])
            if covers(c) and (best is None or c[2] < best[2]):
                best = c
    for i in range(n):
        for j in range(i + 1, n):
            for k in range(j + 1, n):
                c = _circle_from_3(pts[i], pts[j], pts[k])
                if c is not None and covers(c) and (best is None or c[2] < best[2]):
                    best = c
    if best is None:
        return pts[0][0], pts[0][1], 0.0
    return best[0], best[1], best[2] * 2.0


def mpi_mean(pts: Sequence[tuple[float, float]]) -> tuple[float, float]:
    return (
        sum(p[0] for p in pts) / len(pts),
        sum(p[1] for p in pts) / len(pts),
    )


def mpi_axes(pts: Sequence[tuple[float, float]]) -> tuple[float, float]:
    return (
        float(statistics.median(p[0] for p in pts)),
        float(statistics.median(p[1] for p in pts)),
    )


def group_stats(pts: Sequence[tuple[float, float]], mpi: tuple[float, float],
                hole_d: float, by_edges: bool) -> GroupStats:
    """Вычислить полный набор показателей кучности."""
    cx, cy, d_centers = min_enclosing_circle(pts)
    d = d_centers + (hole_d if by_edges and len(pts) > 1 else 0.0)
    es = 0.0
    for i in range(len(pts)):
        for j in range(i + 1, len(pts)):
            es = max(es, math.hypot(pts[i][0] - pts[j][0], pts[i][1] - pts[j][1]))
    dists = sorted(math.hypot(px - mpi[0], py - mpi[1]) for px, py in pts)
    n = len(dists)
    idx50 = max(0, min(n - 1, math.ceil(0.5 * n) - 1))
    r50 = dists[idx50]
    r100 = dists[-1]
    mean_r = sum(dists) / n
    sigma = math.sqrt(sum(r * r for r in dists) / max(1, 2 * (n - 1))) if n > 1 else 0.0
    # Срединные отклонения Вв и Вб через 0.6745 * std
    if n > 1:
        mx, my = mpi_mean(pts)
        sx = math.sqrt(sum((p[0] - mx) ** 2 for p in pts) / (n - 1))
        sy = math.sqrt(sum((p[1] - my) ** 2 for p in pts) / (n - 1))
        e_v, e_h = 0.6745 * sy, 0.6745 * sx
    else:
        e_v, e_h = 0.0, 0.0
    return GroupStats(
        n=n,
        enclosing_center=(cx, cy),
        enclosing_diameter=d,
        extreme_spread=es,
        r50=r50,
        r100=r100,
        mean_radius=mean_r,
        sigma=sigma,
        e_v=e_v,
        e_h=e_h,
    )


def correction_text(rule: Optional[CorrectionRule], delta: float, axis: str) -> Optional[str]:
    """Сформировать рекомендацию по поправке целика или мушки."""
    if rule is None or abs(delta) < 5.0:
        return None
    if axis == "v":
        where = "выше" if delta > 0 else "ниже"
        need = "down" if delta > 0 else "up"
        head = f"По высоте: СТП {where} КТ на {abs(delta):.0f} мм"
        bigger, smaller = "выше", "ниже"
    else:
        where = "правее" if delta > 0 else "левее"
        need = "left" if delta > 0 else "right"
        head = f"По боку: СТП {where} КТ на {abs(delta):.0f} мм"
        bigger, smaller = "вправо", "влево"
    increase = rule.increase_moves_mpi == need
    direction = bigger if increase else smaller
    verb = "заменить" if axis == "v" else "переместить"
    element = rule.element[:1].upper() + rule.element[1:]
    if rule.step_shift_mm and rule.unit.startswith("мм"):
        amount = abs(delta) / rule.step_shift_mm
        action = f"{element} — {verb} {direction} на ≈{amount:.2f} мм"
    elif rule.step_shift_mm:
        steps = max(1, round(abs(delta) / rule.step_shift_mm))
        action = f"{element} — {verb} на {steps} ({rule.unit}) {direction}"
    else:
        what = "на более высокий" if (axis == "v" and increase) else (
            "на более низкий" if axis == "v" else direction
        )
        action = f"{element} — {verb} {what} (шаг не указан в нормативе)"
    return f"{head} → {action}."


def evaluate(holes: Sequence[Hole], profile: Profile, *,
             mpi_method: Optional[str] = None) -> Evaluation:
    """Выполнить расчёт СТП, кучности и вердикта для серии пробоин."""
    t0 = time.perf_counter()
    holes_list = list(holes)
    method = mpi_method or profile.mpi_method
    kt = (float(profile.control_point_mm[0]), float(profile.control_point_mm[1]))
    warnings: list[str] = []

    if len(holes_list) != profile.shots:
        warnings.append(
            f"Найдено пробоин: {len(holes_list)}, по профилю выстрелов: {profile.shots}. "
            "При необходимости добавьте или удалите пробоины на мишени."
        )

    ev = Evaluation(
        profile_id=profile.id,
        profile_name=profile.name,
        holes=holes_list,
        used=list(range(len(holes_list))),
        dropped=None,
        mpi=(0.0, 0.0),
        mpi_mean=(0.0, 0.0),
        mpi_axes=(0.0, 0.0),
        control_point=kt,
        deviation=(0.0, 0.0),
        deviation_abs=0.0,
        group=None,
        warnings=warnings,
        distance_m=profile.distance_m,
    )
    if not holes_list:
        ev.warnings.append("Пробоины отсутствуют.")
        ev.calc_time_ms = (time.perf_counter() - t0) * 1000
        return ev

    pts = [h.xy for h in holes_list]
    by_edges = profile.group_measure_by == "edges"
    gmax = profile.group_max_diameter_mm

    # Правило «три из четырёх» при одной резко отклонившейся пробоине
    used = list(range(len(holes_list)))
    dropped: Optional[int] = None
    _, _, full_d = min_enclosing_circle(pts)
    if by_edges and len(pts) > 1:
        full_d += profile.hole_d
    if profile.allow_drop_one and len(pts) == 4 and gmax and full_d > gmax:
        best_idx = None
        best_d = full_d
        for i in range(4):
            sub = [pts[j] for j in range(4) if j != i]
            _, _, sd = min_enclosing_circle(sub)
            if by_edges:
                sd += profile.hole_d
            if sd < best_d:
                best_d = sd
                best_idx = i
        if best_idx is not None and best_d <= gmax:
            sub_pts = [pts[j] for j in range(4) if j != best_idx]
            sub_mpi = mpi_mean(sub_pts)
            dist_out = math.hypot(pts[best_idx][0] - sub_mpi[0], pts[best_idx][1] - sub_mpi[1])
            min_out = profile.outlier_min_distance_mm or 0.0
            if dist_out >= min_out:
                dropped = best_idx
                used = [j for j in range(4) if j != best_idx]
                warnings.append(
                    f"Применено правило «3 из 4»: исключена пробоина № {best_idx + 1} "
                    f"(удалена от СТП трёх на {dist_out:.1f} мм)."
                )

    used_pts = [pts[i] for i in used]
    m_mean = mpi_mean(used_pts)
    m_axes = mpi_axes(used_pts)
    mpi = m_axes if method == "axes" else m_mean
    stats_obj = group_stats(used_pts, mpi, profile.hole_d, by_edges)

    dx = mpi[0] - kt[0]
    dy = mpi[1] - kt[1]
    dev_abs = math.hypot(dx, dy)

    checks: list[Check] = []
    if gmax is not None:
        checks.append(Check(
            name="Габарит кучности",
            value=stats_obj.enclosing_diameter,
            limit=gmax,
            ok=stats_obj.enclosing_diameter <= gmax,
            note="по 3 из 4" if dropped is not None else "",
        ))
    if profile.mpi_tolerance_mm is not None:
        tol = profile.mpi_tolerance_mm
        if profile.mpi_tolerance_mode == "per_axis":
            checks.append(Check("Отклонение СТП по X", abs(dx), tol, abs(dx) <= tol))
            checks.append(Check("Отклонение СТП по Y", abs(dy), tol, abs(dy) <= tol))
        else:
            checks.append(Check("Отклонение СТП от КТ", dev_abs, tol, dev_abs <= tol))

    corrections: list[str] = []
    for axis, delta, rule in (("v", dy, profile.vertical), ("h", dx, profile.horizontal)):
        txt = correction_text(rule, delta, axis)
        if txt:
            corrections.append(txt)

    ev.used = used
    ev.dropped = dropped
    ev.mpi = mpi
    ev.mpi_mean = m_mean
    ev.mpi_axes = m_axes
    ev.deviation = (dx, dy)
    ev.deviation_abs = dev_abs
    ev.group = stats_obj
    ev.checks = checks
    ev.corrections = corrections
    ev.ok = all(c.ok for c in checks) if checks else True
    ev.calc_time_ms = (time.perf_counter() - t0) * 1000
    return ev

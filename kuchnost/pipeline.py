"""Полный цикл обработки: изображение → пробоины → оценка.

Используется и графическим интерфейсом, и командной строкой.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional

import numpy as np

from .core import Evaluation, Hole, Profile, evaluate
from .vision import BackingColor, Detection, detect


@dataclass
class Analysis:
    detection: Detection
    evaluation: Evaluation
    total_ms: float


def analyze(img_bgr: np.ndarray, profile: Profile, *, dpi: Optional[float] = None,
            color: Optional[BackingColor] = None, distance_m: Optional[float] = None,
            scale_tolerances: bool = False, mpi_method: Optional[str] = None,
            tolerance_mode: Optional[str] = None,
            aim_override_px: Optional[tuple[float, float]] = None) -> Analysis:
    t0 = time.perf_counter()
    det = detect(img_bgr, profile, dpi=dpi, color=color, aim_override_px=aim_override_px)
    ev = evaluate(det.holes, profile, distance_m=distance_m, scale_tolerances=scale_tolerances,
                  mpi_method=mpi_method, tolerance_mode=tolerance_mode)
    ev.warnings = det.warnings + ev.warnings
    return Analysis(det, ev, (time.perf_counter() - t0) * 1000)


def reevaluate(det: Detection, holes: list[Hole], profile: Profile, **kw) -> Evaluation:
    """Пересчёт после ручной правки пробоин (координаты в мм пересчитываются
    из пикселей с учётом масштаба и поворота)."""
    for h in holes:
        if h.px is not None and h.py is not None:
            h.x_mm, h.y_mm = det.px_to_mm(h.px, h.py)
    ev = evaluate(holes, profile, **kw)
    ev.warnings = [w for w in det.warnings if "пробоин" not in w.lower() and "пятно" not in w.lower()] \
        + ev.warnings
    return ev

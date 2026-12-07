"""Отрисовка результата поверх скана (для протокола и предпросмотра)."""

from __future__ import annotations

import math
from typing import Optional

import cv2
import numpy as np

from ..core.models import Evaluation
from .detection import Detection

# цвета BGR
C_HOLE = (0, 160, 255)
C_SPLIT = (0, 120, 255)
C_MANUAL = (255, 0, 200)
C_DROPPED = (150, 150, 150)
C_MPI = (0, 0, 230)
C_KT = (220, 120, 0)
C_TOL = (220, 120, 0)
C_GROUP = (0, 200, 255)
C_R = (160, 60, 160)


def _dashed_circle(img, c, r, color, th, seg=40):
    for k in range(seg):
        if k % 2:
            continue
        a0, a1 = 2 * math.pi * k / seg, 2 * math.pi * (k + 1) / seg
        cv2.ellipse(img, (int(c[0]), int(c[1])), (int(r), int(r)), 0,
                    math.degrees(a0), math.degrees(a1), color, th, cv2.LINE_AA)


def _cross(img, p, size, color, th):
    x, y = int(p[0]), int(p[1])
    cv2.line(img, (x - size, y), (x + size, y), color, th, cv2.LINE_AA)
    cv2.line(img, (x, y - size), (x, y + size), color, th, cv2.LINE_AA)


def render(img_bgr: np.ndarray, det: Detection, ev: Evaluation, *,
           show_r50_r100: bool = False, crop_mm: Optional[float] = 110.0) -> np.ndarray:
    """Возвращает изображение с отметками. crop_mm — половина стороны
    вырезаемого квадрата вокруг КТ (None — без обрезки)."""
    out = img_bgr.copy()
    s = det.px_per_mm
    th = max(2, int(round(s * 0.35)))
    fs = max(0.5, s * 0.14)

    kt_px = det.mm_to_px(*ev.control_point)
    aim_px = det.aim_px

    # допуск СТП вокруг КТ
    tol_check = [c for c in ev.checks if "СТП" in c.name]
    if tol_check:
        _dashed_circle(out, kt_px, tol_check[0].limit * s, C_TOL, th)
    _cross(out, kt_px, int(8 * s), C_KT, th)
    cv2.putText(out, "KT", (int(kt_px[0] + 3 * s), int(kt_px[1] - 3 * s)),
                cv2.FONT_HERSHEY_SIMPLEX, fs, C_KT, th, cv2.LINE_AA)
    if aim_px and math.dist(aim_px, kt_px) > 2 * s:
        cv2.drawMarker(out, (int(aim_px[0]), int(aim_px[1])), C_KT, cv2.MARKER_DIAMOND,
                       int(6 * s), th, cv2.LINE_AA)
        cv2.putText(out, "TP", (int(aim_px[0] + 4 * s), int(aim_px[1] + 6 * s)),
                    cv2.FONT_HERSHEY_SIMPLEX, fs, C_KT, th, cv2.LINE_AA)

    if ev.group:
        g = ev.group
        gc = det.mm_to_px(*g.enclosing_center)
        cv2.circle(out, (int(gc[0]), int(gc[1])), int(g.enclosing_diameter / 2 * s), C_GROUP, th,
                   cv2.LINE_AA)
        if show_r50_r100:
            mp = det.mm_to_px(*ev.mpi)
            _dashed_circle(out, mp, g.r50 * s, C_R, max(1, th // 2))
            _dashed_circle(out, mp, g.r100 * s, C_R, max(1, th // 2))

    for i, h in enumerate(ev.holes):
        p = det.mm_to_px(h.x_mm, h.y_mm)
        if ev.dropped == i:
            col = C_DROPPED
        elif h.source == "manual":
            col = C_MANUAL
        elif h.source == "split":
            col = C_SPLIT
        else:
            col = C_HOLE
        cv2.circle(out, (int(p[0]), int(p[1])), int(h.d_mm / 2 * s + th), col, th, cv2.LINE_AA)
        cv2.putText(out, str(i + 1), (int(p[0] + h.d_mm * 0.6 * s), int(p[1] - h.d_mm * 0.6 * s)),
                    cv2.FONT_HERSHEY_SIMPLEX, fs, col, th, cv2.LINE_AA)

    if ev.holes:
        mp = det.mm_to_px(*ev.mpi)
        _cross(out, mp, int(10 * s), C_MPI, th + 1)
        cv2.circle(out, (int(mp[0]), int(mp[1])), int(2.5 * s), C_MPI, th, cv2.LINE_AA)
        cv2.putText(out, "STP", (int(mp[0] + 4 * s), int(mp[1] + 9 * s)),
                    cv2.FONT_HERSHEY_SIMPLEX, fs, C_MPI, th, cv2.LINE_AA)

    if crop_mm:
        # квадрат вокруг КТ, расширенный так, чтобы вошли все пробоины
        pts = [kt_px] + [det.mm_to_px(h.x_mm, h.y_mm) for h in ev.holes]
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        half = crop_mm * s
        x0 = int(max(0, min(min(xs) - 25 * s, kt_px[0] - half)))
        x1 = int(min(out.shape[1], max(max(xs) + 25 * s, kt_px[0] + half)))
        y0 = int(max(0, min(min(ys) - 25 * s, kt_px[1] - half)))
        y1 = int(min(out.shape[0], max(max(ys) + 25 * s, kt_px[1] + half)))
        out = out[y0:y1, x0:x1]
    return out

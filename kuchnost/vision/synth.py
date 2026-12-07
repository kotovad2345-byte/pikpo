"""Генератор синтетических сканов мишени с известным расположением пробоин.

Нужен для отладки и для главы «Испытания»: точность распознавания и время
обработки можно измерить на сотнях мишеней с заранее известным ответом.

Модель скана: стекло сканера (A3) накрыто листом цветной подложки, сверху
бумажная мишень с чёрным кругом. В пробоинах видна подложка.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional, Sequence

import cv2
import numpy as np

from ..core.profiles import Profile

A3_MM = (297.0, 420.0)
GLASS_MM = (310.0, 435.0)
GREEN_BGR = (70, 175, 60)


@dataclass
class SynthTarget:
    image: np.ndarray                  # BGR
    dpi: float
    holes_mm: list[tuple[float, float]]   # истинные центры пробоин относительно ТП, Y вверх
    aim_px: tuple[float, float]
    circle_px: tuple[float, float, float]
    angle_deg: float
    meta: dict = field(default_factory=dict)


def random_group(rng: np.random.Generator, n: int, center: tuple[float, float],
                 sigma_mm: float) -> list[tuple[float, float]]:
    """Круговое нормальное рассеивание вокруг центра."""
    pts = rng.normal(0.0, sigma_mm, size=(n, 2)) + np.asarray(center)
    return [tuple(map(float, p)) for p in pts]


def _hole_polygon(rng, cx, cy, r, jag=0.12, n=28):
    ang = np.linspace(0, 2 * np.pi, n, endpoint=False)
    rr = r * (1 - jag * rng.random(n))
    return np.stack([cx + rr * np.cos(ang), cy + rr * np.sin(ang)], 1).astype(np.int32)


def make_target(profile: Profile, holes_mm: Sequence[tuple[float, float]], *,
                dpi: float = 150.0, angle_deg: float = 0.0,
                shift_mm: tuple[float, float] = (0.0, 0.0),
                backing_bgr: tuple[int, int, int] = GREEN_BGR,
                hole_d_mm: Optional[float] = None,
                noise: float = 4.0, seed: int = 0,
                paper_mm: tuple[float, float] = A3_MM,
                style: str = "plain") -> SynthTarget:
    """style: "plain" — чёрный круг (проверка боя по наставлению);
    "issf" — спортивная мишень № 4 (ISSF 25/50 м): кольца через 25 мм по
    радиусу, чёрное поле Ø200 мм (кольца 7–10), цифры очков."""
    rng = np.random.default_rng(seed)
    s = dpi / 25.4                                  # пикселей на мм
    gw, gh = int(GLASS_MM[0] * s), int(GLASS_MM[1] * s)
    img = np.empty((gh, gw, 3), np.uint8)
    img[:] = backing_bgr

    # --- лист мишени в собственных координатах (мм, Y вниз) -----------------
    pw, ph = paper_mm
    R = profile.target_circle_diameter_mm / 2
    kt = profile.control_point_mm
    # КТ — в центре листа
    aim_paper = (pw / 2 - kt[0], ph / 2 + kt[1])
    if profile.aim_point == "circle_center":
        circ_paper = aim_paper
    else:
        circ_paper = (aim_paper[0], aim_paper[1] - R)

    # преобразование лист → стекло: поворот вокруг центра листа + сдвиг
    a = math.radians(angle_deg)
    ca, sa = math.cos(a), math.sin(a)
    glass_c = (GLASS_MM[0] / 2 + shift_mm[0], GLASS_MM[1] / 2 + shift_mm[1])

    def to_px(xm, ym):
        dx, dy = xm - pw / 2, ym - ph / 2
        gx = glass_c[0] + dx * ca - dy * sa
        gy = glass_c[1] + dx * sa + dy * ca
        return gx * s, gy * s

    corners = np.array([to_px(0, 0), to_px(pw, 0), to_px(pw, ph), to_px(0, ph)], np.int32)
    cv2.fillConvexPoly(img, corners, (238, 238, 236))

    cpx = to_px(*circ_paper)
    SH = 4                                           # субпиксельная отрисовка (2^4)
    cv2.circle(img, (int(round(cpx[0] * 16)), int(round(cpx[1] * 16))), int(round(R * s * 16)),
               (22, 22, 24), -1, lineType=cv2.LINE_AA, shift=SH)
    if style == "issf":
        paper_only = img.copy()            # кольца печатаются только на листе
        # кольца 1–10: диаметры 500, 450 … 50 мм; внутренняя десятка 25 мм
        cxi, cyi = int(round(cpx[0] * 16)), int(round(cpx[1] * 16))
        lw = max(1, int(round(0.4 * s)))
        for k, d in enumerate(range(500, 0, -50), start=1):
            r16 = int(round(d / 2 * s * 16))
            col = (40, 40, 40) if d > 200 else (235, 235, 235)
            cv2.circle(img, (cxi, cyi), r16, col, lw, cv2.LINE_AA, shift=4)
            if k <= 8:
                rr = (d / 2 - 12.5) * s
                for ang in (0, 90, 180, 270):
                    tx = cpx[0] + rr * math.cos(math.radians(ang)) - 2.5 * s
                    ty = cpx[1] + rr * math.sin(math.radians(ang)) + 2.5 * s
                    cv2.putText(img, str(k), (int(tx), int(ty)), cv2.FONT_HERSHEY_SIMPLEX,
                                0.09 * s, col, max(1, lw), cv2.LINE_AA)
        cv2.circle(img, (cxi, cyi), int(round(12.5 * s * 16)), (235, 235, 235), lw, cv2.LINE_AA, shift=4)
        pm = np.zeros(img.shape[:2], np.uint8)
        cv2.fillConvexPoly(pm, corners, 255)
        img[pm == 0] = paper_only[pm == 0]
    # служебные надписи и рамка, как на типографской мишени
    cv2.putText(img, "MISHEN 4", (int(to_px(10, 15)[0]), int(to_px(10, 15)[1])),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6 * s / 6, (40, 40, 40), 1, cv2.LINE_AA)
    cv2.polylines(img, [np.array([to_px(5, 5), to_px(pw - 5, 5), to_px(pw - 5, ph - 5),
                                  to_px(5, ph - 5)], np.int32)], True, (120, 120, 120), 1)

    # --- пробоины -----------------------------------------------------------
    hd = hole_d_mm or profile.caliber_mm * 0.92
    aim_px = to_px(*aim_paper)
    for (hx, hy) in holes_mm:
        xm, ym = aim_paper[0] + hx, aim_paper[1] - hy          # Y мишени вверх → Y листа вниз
        px, py = to_px(xm, ym)
        r = hd / 2 * s * rng.uniform(0.95, 1.05)
        # надорванная кромка бумаги — сероватое кольцо
        cv2.circle(img, (int(px), int(py)), int(r * 1.25), (150, 150, 150), -1, cv2.LINE_AA)
        poly = _hole_polygon(rng, px, py, r)
        cv2.fillPoly(img, [poly], backing_bgr, lineType=cv2.LINE_AA)
    # повторно затираем кольца поверх соседних пробоин подложкой (пробоины «сквозные»)
    for (hx, hy) in holes_mm:
        xm, ym = aim_paper[0] + hx, aim_paper[1] - hy
        px, py = to_px(xm, ym)
        cv2.circle(img, (int(px), int(py)), int(hd / 2 * s * 0.85), backing_bgr, -1, cv2.LINE_AA)

    # --- шум сканера --------------------------------------------------------
    img = cv2.GaussianBlur(img, (3, 3), 0.7)
    if noise > 0:
        img = np.clip(img.astype(np.float32) + rng.normal(0, noise, img.shape), 0, 255).astype(np.uint8)

    return SynthTarget(image=img, dpi=dpi, holes_mm=[tuple(map(float, h)) for h in holes_mm],
                       aim_px=aim_px, circle_px=(cpx[0], cpx[1], R * s), angle_deg=angle_deg,
                       meta={"profile": profile.id, "hole_d_mm": hd, "seed": seed})

"""Распознавание мишени и пробоин на скане.

Принцип: под мишень на стекло сканера кладётся лист цветной подложки
(по умолчанию зелёной). На скане каждая пробоина — и в белом поле, и в чёрном
круге — выглядит как пятно цвета подложки. Это сводит поиск пробоин к
выделению по цвету, что надёжнее поиска «тёмного на белом» и «светлого на
чёрном» одновременно.

Этапы:
  1. маска цвета подложки (HSV);
  2. фон вокруг листа — компоненты маски, касающиеся края скана;
  3. лист мишени и угол его поворота (minAreaRect);
  4. чёрный круг мишени → центр, радиус → масштаб (пиксели/мм) и точка прицеливания;
  5. пробоины — остальные компоненты маски; слившиеся разделяются по площади
     (k-средних по пикселям компоненты);
  6. перевод в мм относительно ТП с поправкой на поворот листа.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Optional

import cv2
import numpy as np

from ..core.models import Hole
from ..core.profiles import Profile


@dataclass
class BackingColor:
    """Диапазон цвета подложки в HSV (OpenCV: H 0–180, S/V 0–255)."""
    h_lo: int = 35
    h_hi: int = 90
    s_min: int = 60
    v_min: int = 40

    @classmethod
    def from_bgr(cls, bgr: tuple[int, int, int], tol_h: int = 15) -> "BackingColor":
        hsv = cv2.cvtColor(np.uint8([[bgr]]), cv2.COLOR_BGR2HSV)[0, 0]
        h = int(hsv[0])
        return cls(h_lo=max(0, h - tol_h), h_hi=min(180, h + tol_h),
                   s_min=max(40, int(hsv[1] * 0.45)), v_min=max(30, int(hsv[2] * 0.35)))


@dataclass
class Detection:
    holes: list[Hole]
    aim_px: Optional[tuple[float, float]]
    circle_px: Optional[tuple[float, float, float]]
    px_per_mm: float
    angle_deg: float
    warnings: list[str] = field(default_factory=list)
    time_ms: float = 0.0
    scale_source: str = ""

    # перевод координат ------------------------------------------------------
    def px_to_mm(self, px: float, py: float) -> tuple[float, float]:
        ax, ay = self.aim_px
        a = math.radians(-self.angle_deg)
        dx, dy = px - ax, py - ay
        rx = dx * math.cos(a) - dy * math.sin(a)
        ry = dx * math.sin(a) + dy * math.cos(a)
        return rx / self.px_per_mm, -ry / self.px_per_mm

    def mm_to_px(self, xm: float, ym: float) -> tuple[float, float]:
        ax, ay = self.aim_px
        a = math.radians(self.angle_deg)
        rx, ry = xm * self.px_per_mm, -ym * self.px_per_mm
        return (ax + rx * math.cos(a) - ry * math.sin(a),
                ay + rx * math.sin(a) + ry * math.cos(a))


def backing_mask(img_bgr: np.ndarray, color: BackingColor) -> np.ndarray:
    hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV)
    lo = np.array([color.h_lo, color.s_min, color.v_min], np.uint8)
    hi = np.array([color.h_hi, 255, 255], np.uint8)
    m = cv2.inRange(hsv, lo, hi)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    return m


def estimate_backing_color(img_bgr: np.ndarray) -> Optional[BackingColor]:
    """Определить цвет подложки автоматически: самый частый насыщенный оттенок
    у краёв скана (там, где подложка видна вокруг листа)."""
    h, w = img_bgr.shape[:2]
    b = max(4, min(h, w) // 60)
    strips = [img_bgr[:b], img_bgr[-b:], img_bgr[:, :b], img_bgr[:, -b:]]
    hsv = np.concatenate([cv2.cvtColor(s, cv2.COLOR_BGR2HSV).reshape(-1, 3) for s in strips])
    sat = hsv[(hsv[:, 1] > 70) & (hsv[:, 2] > 40)]
    if len(sat) < 0.2 * len(hsv):
        return None
    hist = np.bincount(sat[:, 0], minlength=181)
    hmode = int(np.argmax(np.convolve(hist, np.ones(7), "same")))
    sel = sat[np.abs(sat[:, 0].astype(int) - hmode) <= 8]
    s_med, v_med = np.median(sel[:, 1]), np.median(sel[:, 2])
    return BackingColor(h_lo=max(0, hmode - 15), h_hi=min(180, hmode + 15),
                        s_min=int(max(40, s_med * 0.45)), v_min=int(max(30, v_med * 0.35)))


def _find_circle(img_bgr: np.ndarray, holes_mask: np.ndarray, paper_mask: np.ndarray):
    """Чёрный круг мишени: самая большая тёмная почти круглая область на листе.

    Берётся только внешний контур тёмной области, поэтому пробоины внутри
    круга на него не влияют. Пробоины на кромке дают «выщерблины» контура —
    эти точки исключаются при подгонке окружности.
    """
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV)
    dark = ((gray < 90) & (hsv[:, :, 1] < 90)).astype(np.uint8) * 255
    dark = cv2.bitwise_and(dark, paper_mask)
    k = max(3, int(min(dark.shape) / 150) | 1)
    dark = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    # RETR_LIST: чёрный круг может оказаться внутри замкнутой кольцевой линии
    # (спортивная мишень № 4), поэтому смотрим и вложенные контуры
    cnts, _ = cv2.findContours(dark, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    best = None
    for c in cnts:
        area = cv2.contourArea(c)
        if area < 0.002 * dark.size:
            continue
        hull = cv2.convexHull(c)
        (cx, cy), r = cv2.minEnclosingCircle(hull)
        fill = area / (math.pi * r * r + 1e-9)
        if fill < 0.6:                     # не круг (допускаем обрезанный листом круг)
            continue
        # сплошность: доля тёмных пикселей внутри контура. Тонкая кольцевая
        # линия спортивной мишени тоже даёт круглый внешний контур, но внутри
        # она почти пустая — такие контуры отбрасываем.
        x, y, w_, h_ = cv2.boundingRect(c)
        sub = np.zeros((h_, w_), np.uint8)
        cv2.drawContours(sub, [c - [x, y]], -1, 255, -1)
        inside = cv2.countNonZero(sub)
        solid = cv2.countNonZero(cv2.bitwise_and(sub, dark[y:y + h_, x:x + w_])) / max(1, inside)
        if solid < 0.8:
            continue
        if best is None or area > best[3]:
            best = (cx, cy, r, area, c)
    if best is None:
        return None
    cx, cy, r, _, contour = best
    # уточнение: окружность по точкам контура методом наименьших квадратов с
    # отбрасыванием выбросов (пробоины на кромке круга дают «выступы» и
    # «выщерблины» — эти точки исключаются итеративно)
    pts = contour.reshape(-1, 2)
    # точки контура на обрезе листа или на краю скана — не часть окружности
    k2 = max(5, int(min(paper_mask.shape) / 200))
    inner = cv2.erode(paper_mask, cv2.getStructuringElement(cv2.MORPH_RECT, (2 * k2 + 1, 2 * k2 + 1)))
    hgt, wid = paper_mask.shape
    ok = ((pts[:, 0] > k2) & (pts[:, 0] < wid - k2) & (pts[:, 1] > k2) & (pts[:, 1] < hgt - k2))
    ok &= inner[np.clip(pts[:, 1], 0, hgt - 1), np.clip(pts[:, 0], 0, wid - 1)] > 0
    if ok.sum() >= 20:
        pts = pts[ok]
    pts = pts.astype(float)
    inl = np.ones(len(pts), bool)
    for _ in range(8):
        P = pts[inl]
        if len(P) < 20:
            break
        A = np.c_[2 * P, np.ones(len(P))]
        sol, *_ = np.linalg.lstsq(A, (P ** 2).sum(1), rcond=None)
        ncx, ncy = sol[0], sol[1]
        nr = math.sqrt(max(sol[2] + ncx ** 2 + ncy ** 2, 0))
        res = np.abs(np.hypot(pts[:, 0] - ncx, pts[:, 1] - ncy) - nr)
        new_inl = res < max(2.0, 0.006 * nr)
        cx, cy, r = ncx, ncy, nr
        if (new_inl == inl).all():
            break
        inl = new_inl
    return float(cx), float(cy), float(r)


def detect(img_bgr: np.ndarray, profile: Profile, *, dpi: Optional[float] = None,
           color: Optional[BackingColor] = None, expected_shots: Optional[int] = None,
           aim_override_px: Optional[tuple[float, float]] = None) -> Detection:
    t0 = time.perf_counter()
    warnings: list[str] = []
    h, w = img_bgr.shape[:2]

    if color is None:
        color = estimate_backing_color(img_bgr) or BackingColor()
    mask = backing_mask(img_bgr, color)

    # --- компоненты маски: фон вокруг листа и кандидаты в пробоины ----------
    n, lab, st, cen = cv2.connectedComponentsWithStats(mask, connectivity=8)
    border = np.zeros(n, bool)
    border[np.unique(np.r_[lab[0], lab[-1], lab[:, 0], lab[:, -1]])] = True
    border[0] = False
    bg_mask = np.isin(lab, np.where(border)[0]).astype(np.uint8) * 255
    paper_mask = cv2.bitwise_not(bg_mask)
    # убрать мелкие «острова» фона
    cnts, _ = cv2.findContours(paper_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    angle = 0.0
    if cnts:
        big = max(cnts, key=cv2.contourArea)
        paper_mask = np.zeros_like(paper_mask)
        cv2.drawContours(paper_mask, [big], -1, 255, -1)
        if bg_mask.mean() > 2.5:           # подложка видна вокруг листа → можно оценить поворот
            (_, _), (rw, rh), a = cv2.minAreaRect(big)
            a = float(a)
            if rw < rh:
                a = a           # OpenCV ≥4.5: угол в (0, 90]
            while a > 45:
                a -= 90
            while a <= -45:
                a += 90
            angle = a
    holes_mask = cv2.bitwise_and(mask, paper_mask)
    # пятна у самой кромки листа — это фон между краем листа и печатью/тенью, а не пробоины
    edge = max(3, int(min(h, w) / 300))
    paper_inner = cv2.erode(paper_mask, cv2.getStructuringElement(cv2.MORPH_RECT, (2 * edge + 1, 2 * edge + 1)))
    holes_mask = cv2.bitwise_and(holes_mask, paper_inner)

    # --- масштаб и точка прицеливания ---------------------------------------
    circle = _find_circle(img_bgr, holes_mask, paper_mask)
    scale_source = ""
    px_per_mm = None
    if circle is not None:
        px_per_mm = 2 * circle[2] / profile.target_circle_diameter_mm
        scale_source = "по диаметру круга мишени"
        if dpi:
            dpi_scale = dpi / 25.4
            diff = abs(px_per_mm - dpi_scale) / dpi_scale
            if diff > 0.03:
                warnings.append(
                    f"Масштаб по кругу мишени ({px_per_mm * 25.4:.0f} dpi) отличается от заданного "
                    f"разрешения сканера ({dpi:.0f} dpi) на {diff * 100:.1f} %. Проверьте профиль "
                    "(диаметр круга) или настройку сканера.")
    elif dpi:
        px_per_mm = dpi / 25.4
        scale_source = "по разрешению сканера"
        warnings.append("Чёрный круг мишени не найден — масштаб взят по разрешению сканера.")
    else:
        px_per_mm = 150 / 25.4
        scale_source = "по умолчанию (150 dpi)"
        warnings.append("Чёрный круг не найден и разрешение не задано — масштаб принят 150 dpi.")

    aim = None
    if aim_override_px is not None:
        aim = aim_override_px
    elif circle is not None:
        cx, cy, r = circle
        if profile.aim_point == "circle_center":
            aim = (cx, cy)
        else:
            a = math.radians(angle)
            aim = (cx - r * math.sin(a), cy + r * math.cos(a))   # «низ» круга с учётом поворота
    else:
        aim = (w / 2, h / 2)
        warnings.append("Точка прицеливания не определена — укажите её вручную (Ctrl + щелчок).")

    # --- пробоины -------------------------------------------------------------
    hole_d_px = profile.hole_d * 0.92 * px_per_mm
    a1 = math.pi * (hole_d_px / 2) ** 2
    n, lab, st, cen = cv2.connectedComponentsWithStats(holes_mask, connectivity=8)
    comps = []
    for i in range(1, n):
        area = st[i, cv2.CC_STAT_AREA]
        if area < 0.2 * a1 or area > 12 * a1:
            continue
        comps.append(i)
    areas = np.array([st[i, cv2.CC_STAT_AREA] for i in comps], float)
    single = [a for a in areas if 0.5 * a1 <= a <= 1.6 * a1]
    a_ref = float(np.median(single)) if len(single) >= 2 else a1

    exp = expected_shots or profile.shots

    def _split(i, k):
        ys, xs = np.nonzero(lab == i)
        data = np.c_[xs, ys].astype(np.float32)
        crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 50, 0.1)
        _, _, ctr = cv2.kmeans(data, k, None, crit, 5, cv2.KMEANS_PP_CENTERS)
        return [tuple(c) for c in ctr]

    counts = {i: max(1, min(int(round(st[i, cv2.CC_STAT_AREA] / a_ref)), 6)) for i in comps}

    def _suspicion(i):
        """Насколько вероятно, что в пятне на одну пробоину больше, чем уже
        насчитано: избыток площади над текущим числом пробоин, а для одиночных
        пятен — ещё и вытянутость."""
        excess = st[i, cv2.CC_STAT_AREA] / a_ref - counts[i]
        if counts[i] == 1:
            ys, xs = np.nonzero(lab == i)
            (_, _), (rw, rh), _ = cv2.minAreaRect(np.c_[xs, ys].astype(np.float32))
            aspect = max(rw, rh) / max(1.0, min(rw, rh))
            excess = max(excess, aspect - 1.0)
        return excess

    # если пробоин меньше, чем выстрелов, — делим самые «подозрительные» пятна
    deficit = exp - sum(counts.values())
    while deficit > 0 and comps:
        i = max(comps, key=_suspicion)
        if _suspicion(i) < 0.12:
            break
        counts[i] += 1
        deficit -= 1

    holes: list[Hole] = []
    for i in comps:
        k = counts[i]
        if k == 1:
            centers = [tuple(cen[i])]
            src = "auto"
        else:
            centers = _split(i, k)
            src = "split"
            warnings.append(f"Пятно разделено на {k} слившиеся пробоины — проверьте отметки "
                            "(показаны оранжевым).")
        for (px, py) in centers:
            holes.append(Hole(0, 0, d_mm=profile.hole_d, source=src, px=float(px), py=float(py)))

    det = Detection(holes=holes, aim_px=aim, circle_px=circle, px_per_mm=px_per_mm,
                    angle_deg=angle, warnings=warnings, scale_source=scale_source)
    for hle in holes:
        hle.x_mm, hle.y_mm = det.px_to_mm(hle.px, hle.py)
    # нумерация сверху вниз, слева направо — как читает оператор
    holes.sort(key=lambda q: (-round(q.y_mm / 5), q.x_mm))

    if len(holes) != exp:
        det.warnings.append(f"Найдено {len(holes)} пробоин, ожидалось {exp}.")
    det.time_ms = (time.perf_counter() - t0) * 1000
    return det


def load_image(path) -> np.ndarray:
    """Чтение изображения с поддержкой кириллицы в пути (Windows)."""
    data = np.fromfile(str(path), dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"Не удалось открыть изображение: {path}")
    return img


def save_image(path, img: np.ndarray) -> None:
    ext = str(path).rsplit(".", 1)[-1].lower()
    params = [cv2.IMWRITE_JPEG_QUALITY, 92] if ext in ("jpg", "jpeg") else []
    ok, buf = cv2.imencode("." + ext, img, params)
    if not ok:
        raise ValueError(f"Не удалось сохранить изображение: {path}")
    buf.tofile(str(path))


def erase_holes(img_bgr: np.ndarray, det: Detection, holes: list[Hole],
                color: Optional[BackingColor] = None) -> np.ndarray:
    """Закрасить пробоины на изображении (для проверки ручной разметки «с чистого листа»).

    Берутся пиксели цвета подложки рядом с каждой пробоиной (с запасом на рваные
    края) и заполняются по окружению (cv2.inpaint): в чёрном круге — чёрным,
    на белом поле — белым. Исходный скан не меняется — возвращается копия.
    """
    if not holes:
        return img_bgr.copy()
    if color is None:
        color = estimate_backing_color(img_bgr) or BackingColor()
    near = np.zeros(img_bgr.shape[:2], np.uint8)
    core = np.zeros_like(near)
    k = 3
    for hl in holes:
        if hl.px is None or hl.py is None:
            continue
        d = hl.d_mm * det.px_per_mm
        c = (int(round(hl.px)), int(round(hl.py)))
        cv2.circle(near, c, max(4, int(round(d * 1.3))), 255, -1)
        cv2.circle(core, c, max(3, int(round(d * 0.5 * 1.45))), 255, -1)   # пробоина + рваная/серая кромка
        k = max(k, int(round(d * 0.45)) | 1)
    # слившиеся и рваные пробоины: всё цвета подложки рядом, с расширением на кромку
    m = cv2.bitwise_and(backing_mask(img_bgr, color), near)
    m = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    m = cv2.bitwise_or(cv2.bitwise_and(m, near), core)
    return cv2.inpaint(img_bgr, m, 3, cv2.INPAINT_TELEA)

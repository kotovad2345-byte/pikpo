"""Протокол проверки в PDF (ReportLab)."""

from __future__ import annotations

import datetime as dt
import io
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer,
                                Table, TableStyle)

from ..core.evaluate import MPI_METHOD_NAMES
from ..core.models import Evaluation
from ..core.profiles import Profile

FONT_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
_FONTS_READY = False


def _fonts():
    global _FONTS_READY
    if not _FONTS_READY:
        pdfmetrics.registerFont(TTFont("DejaVu", str(FONT_DIR / "DejaVuSans.ttf")))
        pdfmetrics.registerFont(TTFont("DejaVu-Bold", str(FONT_DIR / "DejaVuSans-Bold.ttf")))
        _FONTS_READY = True


def _styles():
    base = ParagraphStyle("b", fontName="DejaVu", fontSize=9.5, leading=12.5)
    return {
        "title": ParagraphStyle("t", parent=base, fontName="DejaVu-Bold", fontSize=15, leading=19),
        "h": ParagraphStyle("h", parent=base, fontName="DejaVu-Bold", fontSize=11, leading=15,
                            spaceBefore=6, spaceAfter=3),
        "b": base,
        "small": ParagraphStyle("s", parent=base, fontSize=8, leading=10.5,
                                textColor=colors.HexColor("#555555")),
    }


def build_report(path: Path, ev: Evaluation, profile: Profile, annotated_bgr: Optional[np.ndarray],
                 *, serial: str = "", operator: str = "", source_file: str = "",
                 detect_ms: float = 0.0, when: Optional[dt.datetime] = None) -> Path:
    _fonts()
    st = _styles()
    when = when or dt.datetime.now()
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm,
                            topMargin=14 * mm, bottomMargin=14 * mm,
                            title=f"Протокол проверки — {profile.name}")
    flow = []
    flow.append(Paragraph("Протокол проверки боя (СТП и кучность)", st["title"]))
    flow.append(Spacer(1, 3 * mm))

    head = [
        ["Профиль", profile.name],
        ["Изделие, заводской №", serial or "—"],
        ["Дата и время", when.strftime("%d.%m.%Y %H:%M")],
        ["Оператор", operator or "—"],
        ["Дальность", f"{ev.distance_m:g} м" + (f" (допуски ×{ev.scale_factor:.2f})"
                                               if abs(ev.scale_factor - 1) > 1e-6 else "")],
        ["Способ определения СТП", MPI_METHOD_NAMES.get(profile.mpi_method, profile.mpi_method)],
    ]
    if source_file:
        head.append(["Файл скана", Path(source_file).name])
    t = Table(head, colWidths=[52 * mm, 126 * mm])
    t.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), "DejaVu", 9.5),
                           ("TEXTCOLOR", (0, 0), (0, -1), colors.HexColor("#555555")),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 2), ("TOPPADDING", (0, 0), (-1, -1), 2)]))
    flow.append(t)
    flow.append(Spacer(1, 3 * mm))

    verdict = "СООТВЕТСТВУЕТ" if ev.ok else "НЕ СООТВЕТСТВУЕТ"
    vcol = colors.HexColor("#1b7f3a") if ev.ok else colors.HexColor("#b3261e")
    vt = Table([[f"Итог: {verdict} требованиям нормального боя"]], colWidths=[178 * mm])
    vt.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), "DejaVu-Bold", 12),
                            ("TEXTCOLOR", (0, 0), (-1, -1), colors.white),
                            ("BACKGROUND", (0, 0), (-1, -1), vcol),
                            ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    flow.append(vt)

    flow.append(Paragraph("Проверки", st["h"]))
    rows = [["Показатель", "Значение", "Норма", "Результат"]]
    for c in ev.checks:
        rows.append([Paragraph(c.name + (f" ({c.note})" if c.note else ""), st["b"]), f"{c.value:.1f} {c.unit}",
                     f"≤ {c.limit:.1f} {c.unit}", "норма" if c.ok else "НЕ НОРМА"])
    ct = Table(rows, colWidths=[86 * mm, 30 * mm, 32 * mm, 30 * mm])
    style = [("FONT", (0, 0), (-1, -1), "DejaVu", 9),
             ("FONT", (0, 0), (-1, 0), "DejaVu-Bold", 9),
             ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#bbbbbb")),
             ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eeeeee")),
             ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]
    for i, c in enumerate(ev.checks, start=1):
        style.append(("TEXTCOLOR", (3, i), (3, i), colors.HexColor("#1b7f3a") if c.ok else colors.HexColor("#b3261e")))
    ct.setStyle(TableStyle(style))
    flow.append(ct)

    if ev.group:
        g = ev.group
        flow.append(Paragraph("СТП и показатели кучности", st["h"]))
        rows = [
            ["СТП относительно ТП (X вправо, Y вверх)", f"X = {ev.mpi[0]:+.1f} мм;  Y = {ev.mpi[1]:+.1f} мм"],
            ["Контрольная точка (КТ)", f"X = {ev.control_point[0]:+.1f} мм;  Y = {ev.control_point[1]:+.1f} мм"],
            ["Отклонение СТП от КТ", f"по боку {ev.deviation[0]:+.1f} мм; по высоте {ev.deviation[1]:+.1f} мм; "
                                     f"всего {ev.deviation_abs:.1f} мм"],
            ["СТП: среднее / оси рассеивания", f"({ev.mpi_mean[0]:+.1f}; {ev.mpi_mean[1]:+.1f}) / "
                                               f"({ev.mpi_axes[0]:+.1f}; {ev.mpi_axes[1]:+.1f}) мм"],
            ["Пробоин в расчёте", f"{g.n} из {len(ev.holes)}"],
            ["Габарит (Ø охватывающего круга)", f"{g.enclosing_diameter:.1f} мм"],
            ["Наибольшее расстояние между пробоинами (ES)", f"{g.extreme_spread:.1f} мм"],
            ["R50 / R100 от СТП", f"{g.r50:.1f} / {g.r100:.1f} мм"],
            ["Средний радиус / σ", f"{g.mean_radius:.1f} / {g.sigma:.1f} мм"],
            ["Срединные отклонения Вв / Вб", f"{g.e_v:.1f} / {g.e_h:.1f} мм"],
        ]
        rows = [[Paragraph(a, st["b"]), Paragraph(b, st["b"])] for a, b in rows]
        gt = Table(rows, colWidths=[78 * mm, 100 * mm])
        gt.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), "DejaVu", 9),
                                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#dddddd"))]))
        flow.append(gt)

        flow.append(Paragraph("Координаты пробоин, мм", st["h"]))
        rows = [["№", "X", "Y", "Примечание"]]
        for i, h in enumerate(ev.holes):
            note = []
            if ev.dropped == i:
                note.append("исключена (оторвавшаяся)")
            if h.source == "manual":
                note.append("отмечена вручную")
            if h.source == "split":
                note.append("из слившегося пятна")
            rows.append([str(i + 1), f"{h.x_mm:+.1f}", f"{h.y_mm:+.1f}", "; ".join(note)])
        ht = Table(rows, colWidths=[12 * mm, 24 * mm, 24 * mm, 118 * mm])
        ht.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), "DejaVu", 9),
                                ("FONT", (0, 0), (-1, 0), "DejaVu-Bold", 9),
                                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#dddddd"))]))
        flow.append(ht)

    if ev.corrections:
        flow.append(Paragraph("Рекомендации", st["h"]))
        for c in ev.corrections:
            flow.append(Paragraph("• " + c, st["b"]))
    if ev.warnings:
        flow.append(Paragraph("Замечания", st["h"]))
        for w in ev.warnings:
            flow.append(Paragraph("• " + w, st["b"]))

    if annotated_bgr is not None:
        ok, buf = cv2.imencode(".jpg", annotated_bgr, [cv2.IMWRITE_JPEG_QUALITY, 90])
        if ok:
            h, w = annotated_bgr.shape[:2]
            maxw, maxh = 178 * mm, 150 * mm
            k = min(maxw / w, maxh / h)
            flow.append(KeepTogether([
                Paragraph("Мишень", st["h"]),
                Image(io.BytesIO(buf.tobytes()), width=w * k, height=h * k),
                Paragraph("KT — контрольная точка, TP — точка прицеливания, STP — средняя точка "
                          "попадания; жёлтый круг — габарит; пунктир вокруг KT — допуск СТП.",
                          st["small"])]))

    flow.append(Spacer(1, 4 * mm))
    flow.append(Paragraph(f"Время расчёта: распознавание {detect_ms:.0f} мс, вычисления "
                          f"{ev.calc_time_ms:.1f} мс.", st["small"]))
    if profile.assumptions:
        flow.append(Paragraph("Допущения профиля: " + " ".join(profile.assumptions), st["small"]))
    if profile.sources:
        flow.append(Paragraph("Источники норм: " + "; ".join(profile.sources), st["small"]))
    flow.append(Spacer(1, 8 * mm))
    flow.append(Paragraph("Подпись проверяющего: ______________________", st["b"]))

    doc.build(flow)
    return Path(path)

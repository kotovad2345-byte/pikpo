"""Интерактивный 2D-холст бумажной мишени на QGraphicsView."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QGraphicsEllipseItem, QGraphicsItem, QGraphicsScene,
                               QGraphicsView)

from .models import Evaluation, Hole, Profile


class HoleItem(QGraphicsEllipseItem):
    """Интерактивный маркер пробоины на сцене мишени."""

    def __init__(self, idx: int, hole: Hole, x_scene: float, y_scene: float,
                 radius_px: float, dropped: bool, on_moved):
        super().__init__(-radius_px, -radius_px, radius_px * 2, radius_px * 2)
        self.idx = idx
        self._on_moved = on_moved
        self.setPos(x_scene, y_scene)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setZValue(10)

        if dropped:
            color = QColor(140, 140, 140)
            pen_style = Qt.PenStyle.DashLine
        elif hole.source == "manual":
            color = QColor(30, 102, 214)
            pen_style = Qt.PenStyle.SolidLine
        else:
            color = QColor(24, 154, 70)
            pen_style = Qt.PenStyle.SolidLine

        pen = QPen(color, 2.0, pen_style)
        self.setPen(pen)
        self.setBrush(QBrush(QColor(color.red(), color.green(), color.blue(), 75)))
        self.setToolTip(
            f"Пробоина № {idx + 1} ({'ручная' if hole.source == 'manual' else 'авто'})\n"
            f"X = {hole.x_mm:+.1f} мм, Y = {hole.y_mm:+.1f} мм\n"
            "Перетащите для сдвига; ПКМ или Delete — удалить"
        )

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged and self.scene():
            self._on_moved(self.idx, value.x(), value.y())
        return super().itemChange(change, value)


class TargetCanvas(QGraphicsView):
    """Холст мишени с поддержкой ручной правки пробоин и точки прицеливания."""

    holeAdded = Signal(float, float)      # x_mm, y_mm
    holeRemoved = Signal(int)             # index
    holesMoved = Signal()
    aimPointSet = Signal(float, float)    # shift dx_mm, dy_mm

    # Масштаб сцены: 1 мм = 1.6 пикселя сцены (мишень 500x500 мм -> 800x800 px)
    PX_PER_MM = 1.6
    SHEET_MM = 500.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setBackgroundBrush(QBrush(QColor("#e9ecef")))

        self._profile: Optional[Profile] = None
        self._holes: list[Hole] = []
        self._ev: Optional[Evaluation] = None
        self._aim_offset_mm: tuple[float, float] = (0.0, 0.0)
        self._hole_items: list[HoleItem] = []
        self._suppress_move = False

    def mm_to_scene(self, x_mm: float, y_mm: float) -> tuple[float, float]:
        """Перевод координат из мм (относительно ТП, Y вверх) в координаты сцены."""
        ax, ay = self._aim_offset_mm
        sx = (x_mm + ax) * self.PX_PER_MM
        sy = -(y_mm + ay) * self.PX_PER_MM
        return sx, sy

    def scene_to_mm(self, sx: float, sy: float) -> tuple[float, float]:
        """Перевод координат сцены в мм относительно текущей ТП."""
        ax, ay = self._aim_offset_mm
        return sx / self.PX_PER_MM - ax, -sy / self.PX_PER_MM - ay

    def set_aim_offset_for_profile(self, profile: Profile) -> None:
        """Расположить ТП согласно профилю: центр круга (0, 0) или нижний край (0, -R)."""
        r = profile.target_circle_diameter_mm / 2.0
        if profile.aim_point == "circle_bottom":
            self._aim_offset_mm = (0.0, -r)
        else:
            self._aim_offset_mm = (0.0, 0.0)

    def render_target(self, profile: Profile, holes: list[Hole], ev: Optional[Evaluation],
                      reset_aim: bool = False) -> None:
        self._profile = profile
        self._holes = holes
        self._ev = ev
        if reset_aim:
            self.set_aim_offset_for_profile(profile)
        self._redraw()

    def _redraw(self) -> None:
        self._suppress_move = True
        self._scene.clear()
        self._hole_items.clear()

        if self._profile is None:
            self._suppress_move = False
            return

        half = (self.SHEET_MM / 2.0) * self.PX_PER_MM
        self._scene.setSceneRect(-half - 30, -half - 30, (half + 30) * 2, (half + 30) * 2)

        # Лист мишени 500x500 мм
        sheet = self._scene.addRect(-half, -half, half * 2, half * 2,
                                    QPen(QColor("#adb5bd"), 1.5), QBrush(QColor("#fdfcf8")))
        sheet.setZValue(0)

        # Сетка 50 мм
        grid_pen = QPen(QColor("#dee2e6"), 1.0, Qt.PenStyle.DotLine)
        for mm in range(-200, 250, 50):
            p = mm * self.PX_PER_MM
            self._scene.addLine(p, -half, p, half, grid_pen).setZValue(1)
            self._scene.addLine(-half, p, half, p, grid_pen).setZValue(1)

        # Чёрный круг мишени
        circle_r_px = (self._profile.target_circle_diameter_mm / 2.0) * self.PX_PER_MM
        self._scene.addEllipse(-circle_r_px, -circle_r_px, circle_r_px * 2, circle_r_px * 2,
                               QPen(QColor("#1f2328"), 1.5), QBrush(QColor("#2b2f36"))).setZValue(2)

        # Внутренние кольца (десятка Ø50 и контрольная Ø25, визуальный ориентир)
        for diam, col in ((150.0, "#495057"), (100.0, "#5c636a"), (50.0, "#6c757d")):
            rr = (diam / 2.0) * self.PX_PER_MM
            self._scene.addEllipse(-rr, -rr, rr * 2, rr * 2,
                                   QPen(QColor(col), 1.0)).setZValue(3)

        # Точка прицеливания (ТП) — жёлтое перекрестие
        tx, ty = self.mm_to_scene(0.0, 0.0)
        tp_pen = QPen(QColor("#f59f00"), 2.0)
        self._scene.addLine(tx - 10, ty, tx + 10, ty, tp_pen).setZValue(6)
        self._scene.addLine(tx, ty - 10, tx, ty + 10, tp_pen).setZValue(6)
        lbl_tp = self._scene.addSimpleText("ТП", QFont("Segoe UI", 9, QFont.Weight.Bold))
        lbl_tp.setBrush(QBrush(QColor("#f59f00")))
        lbl_tp.setPos(tx + 8, ty + 2)
        lbl_tp.setZValue(6)

        if self._ev is not None:
            # Контрольная точка (КТ) — синий крест
            kx, ky = self.mm_to_scene(*self._ev.control_point)
            kt_pen = QPen(QColor("#1971c2"), 2.0)
            self._scene.addLine(kx - 8, ky - 8, kx + 8, ky + 8, kt_pen).setZValue(6)
            self._scene.addLine(kx - 8, ky + 8, kx + 8, ky - 8, kt_pen).setZValue(6)
            lbl_kt = self._scene.addSimpleText("КТ", QFont("Segoe UI", 9, QFont.Weight.Bold))
            lbl_kt.setBrush(QBrush(QColor("#1971c2")))
            lbl_kt.setPos(kx + 8, ky - 16)
            lbl_kt.setZValue(6)

            # Допуск СТП вокруг КТ (пунктир)
            if self._profile.mpi_tolerance_mm:
                tr = self._profile.mpi_tolerance_mm * self.PX_PER_MM
                self._scene.addEllipse(kx - tr, ky - tr, tr * 2, tr * 2,
                                       QPen(QColor("#339af0"), 1.2, Qt.PenStyle.DashLine)).setZValue(4)

            # Габарит кучности (минимальная охватывающая окружность)
            if self._ev.group:
                gx, gy = self.mm_to_scene(*self._ev.group.enclosing_center)
                gr = (self._ev.group.enclosing_diameter / 2.0) * self.PX_PER_MM
                g_col = QColor("#2b8a3e") if self._ev.ok else QColor("#c92a2a")
                self._scene.addEllipse(gx - gr, gy - gr, gr * 2, gr * 2,
                                       QPen(g_col, 2.0, Qt.PenStyle.DashDotLine)).setZValue(7)

                # СТП — красный маркер
                mx, my = self.mm_to_scene(*self._ev.mpi)
                mpi_pen = QPen(QColor("#e03131"), 2.5)
                self._scene.addLine(mx - 11, my, mx + 11, my, mpi_pen).setZValue(12)
                self._scene.addLine(mx, my - 11, mx, my + 11, mpi_pen).setZValue(12)
                lbl_m = self._scene.addSimpleText("СТП", QFont("Segoe UI", 9, QFont.Weight.Bold))
                lbl_m.setBrush(QBrush(QColor("#e03131")))
                lbl_m.setPos(mx + 8, my - 18)
                lbl_m.setZValue(12)

        # Пробоины
        r_px = max(5.0, (self._profile.hole_d / 2.0) * self.PX_PER_MM)
        dropped_idx = self._ev.dropped if self._ev else None
        for idx, h in enumerate(self._holes):
            sx, sy = self.mm_to_scene(h.x_mm, h.y_mm)
            item = HoleItem(idx, h, sx, sy, r_px, idx == dropped_idx, self._on_item_moved)
            self._scene.addItem(item)
            self._hole_items.append(item)

            num = self._scene.addSimpleText(str(idx + 1), QFont("Segoe UI", 8, QFont.Weight.Bold))
            num.setBrush(QBrush(QColor("#ffffff") if self._in_black_circle(sx, sy, circle_r_px) else QColor("#212529")))
            num.setPos(sx + r_px + 2, sy - r_px - 4)
            num.setZValue(11)

        self._suppress_move = False

    def _in_black_circle(self, sx: float, sy: float, circle_r_px: float) -> bool:
        return (sx * sx + sy * sy) <= circle_r_px * circle_r_px

    def _on_item_moved(self, idx: int, sx: float, sy: float) -> None:
        if self._suppress_move or idx >= len(self._holes):
            return
        xm, ym = self.scene_to_mm(sx, sy)
        self._holes[idx].x_mm = xm
        self._holes[idx].y_mm = ym
        self._holes[idx].source = "manual"
        self.holesMoved.emit()

    def fit_target(self) -> None:
        self.fitInView(self._scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def grab_target_pixmap(self, width: int = 560) -> QPixmap:
        pix = self.viewport().grab()
        if pix.isNull():
            return pix
        return pix.scaledToWidth(width, Qt.TransformationMode.SmoothTransformation)

    def wheelEvent(self, event) -> None:
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self.scale(factor, factor)

    def mousePressEvent(self, event) -> None:
        scene_pos = self.mapToScene(event.pos())
        if event.button() == Qt.MouseButton.LeftButton and (event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            xm, ym = self.scene_to_mm(scene_pos.x(), scene_pos.y())
            ax, ay = self._aim_offset_mm
            self._aim_offset_mm = (ax + xm, ay + ym)
            self.aimPointSet.emit(xm, ym)
            return

        item = self.itemAt(event.pos())
        if event.button() == Qt.MouseButton.RightButton and isinstance(item, HoleItem):
            self.holeRemoved.emit(item.idx)
            return

        if event.button() == Qt.MouseButton.LeftButton and not isinstance(item, HoleItem):
            xm, ym = self.scene_to_mm(scene_pos.x(), scene_pos.y())
            self.holeAdded.emit(xm, ym)
            return

        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            for it in self._scene.selectedItems():
                if isinstance(it, HoleItem):
                    self.holeRemoved.emit(it.idx)
                    return
        super().keyPressEvent(event)

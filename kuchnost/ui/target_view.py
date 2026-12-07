"""Просмотр скана мишени с отметками и ручной правкой пробоин.

Управление:
    колесо мыши            — масштаб (относительно курсора)
    средняя кнопка / пробел + перетаскивание — перемещение по изображению
    щелчок по пустому месту — добавить пробоину
    перетаскивание отметки  — уточнить положение пробоины
    правая кнопка по отметке / Delete — удалить пробоину
    Ctrl + щелчок           — задать точку прицеливания вручную
    F                       — вписать изображение в окно
"""

from __future__ import annotations

import math
from typing import Optional

import numpy as np
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QGraphicsEllipseItem, QGraphicsItem, QGraphicsLineItem,
                               QGraphicsPixmapItem, QGraphicsScene, QGraphicsSimpleTextItem,
                               QGraphicsView, QMenu)

from ..core.models import Evaluation
from ..vision.detection import Detection

COL_HOLE = QColor(255, 150, 0)
COL_SPLIT = QColor(255, 90, 0)
COL_MANUAL = QColor(220, 0, 200)
COL_DROPPED = QColor(150, 150, 150)
COL_MPI = QColor(230, 0, 0)
COL_KT = QColor(0, 110, 230)
COL_GROUP = QColor(255, 205, 0)
COL_R = QColor(170, 70, 170)


def bgr_to_qimage(img: np.ndarray) -> QImage:
    rgb = np.ascontiguousarray(img[:, :, ::-1])
    h, w = rgb.shape[:2]
    return QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()


def _pen(color: QColor, width: float = 2.0, dash: bool = False) -> QPen:
    p = QPen(color)
    p.setWidthF(width)
    p.setCosmetic(True)          # толщина линии не зависит от масштаба
    if dash:
        p.setStyle(Qt.PenStyle.DashLine)
    return p


class HoleItem(QGraphicsEllipseItem):
    """Отметка пробоины: можно перетаскивать и удалять."""

    def __init__(self, index: int, r_px: float, color: QColor):
        super().__init__(-r_px, -r_px, 2 * r_px, 2 * r_px)
        self.index = index
        self.setPen(_pen(color, 2.5))
        c = QColor(color)
        c.setAlpha(40)
        self.setBrush(QBrush(c))
        self.setFlags(QGraphicsItem.GraphicsItemFlag.ItemIsMovable
                      | QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
                      | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges)
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        self.setZValue(10)
        self.moved = False

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            self.moved = True
        return super().itemChange(change, value)


class TargetView(QGraphicsView):
    holeAdded = Signal(float, float)        # координаты изображения (px)
    holeRemoved = Signal(int)
    holesMoved = Signal(dict)               # {индекс: (px, py)}
    aimPointSet = Signal(float, float)
    colorPicked = Signal(int, int, int)     # BGR

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setBackgroundBrush(QColor(60, 63, 66))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._pix: Optional[QGraphicsPixmapItem] = None
        self._img: Optional[np.ndarray] = None
        self._overlay: list[QGraphicsItem] = []
        self._holes: list[HoleItem] = []
        self._press_pos = None
        self._panning = False
        self._pan_last = None
        self._space = False
        self.pick_color_mode = False
        self.show_r = False
        self.editable = True
        self._hint = self.scene().addText("Откройте скан мишени (Ctrl+O) или отсканируйте (F5)")
        self._hint.setDefaultTextColor(QColor(200, 200, 200))
        f = QFont()
        f.setPointSize(14)
        self._hint.setFont(f)

    # ------------------------------------------------------------------ image
    def replace_image(self, img_bgr: np.ndarray):
        """Сменить картинку того же размера, не сбрасывая масштаб и прокрутку."""
        if self._pix is None or self._img is None or self._img.shape != img_bgr.shape:
            self.set_image(img_bgr)
            return
        self._img = img_bgr
        self._pix.setPixmap(QPixmap.fromImage(bgr_to_qimage(img_bgr)))

    def set_image(self, img_bgr: np.ndarray):
        sc = self.scene()
        sc.clear()
        self._overlay.clear()
        self._holes.clear()
        self._hint = None
        self._img = img_bgr
        self._pix = sc.addPixmap(QPixmap.fromImage(bgr_to_qimage(img_bgr)))
        self._pix.setZValue(0)
        sc.setSceneRect(QRectF(self._pix.boundingRect()))
        self.fit()

    def fit(self):
        if self._pix is not None:
            self.fitInView(self._pix, Qt.AspectRatioMode.KeepAspectRatio)

    def zoom_to(self, rect: QRectF):
        self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)

    # ---------------------------------------------------------------- overlay
    def _clear_overlay(self):
        sc = self.scene()
        for it in self._overlay + self._holes:
            sc.removeItem(it)
        self._overlay.clear()
        self._holes.clear()

    def _add(self, item: QGraphicsItem, z: float = 5) -> QGraphicsItem:
        item.setZValue(z)
        self.scene().addItem(item)
        self._overlay.append(item)
        return item

    def _label(self, text: str, x: float, y: float, color: QColor, bold: bool = True):
        t = QGraphicsSimpleTextItem(text)
        f = QFont()
        f.setPointSize(11)
        f.setBold(bold)
        t.setFont(f)
        t.setBrush(QBrush(color))
        t.setPen(QPen(QColor(255, 255, 255, 200), 0.6))
        t.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
        t.setPos(x, y)
        return self._add(t, 20)

    def _cross(self, x, y, size, color, width=2.5):
        self._add(QGraphicsLineItem(x - size, y, x + size, y)).setPen(_pen(color, width))
        self._add(QGraphicsLineItem(x, y - size, x, y + size)).setPen(_pen(color, width))

    def _circle(self, x, y, r, color, width=2.0, dash=False):
        it = QGraphicsEllipseItem(x - r, y - r, 2 * r, 2 * r)
        it.setPen(_pen(color, width, dash))
        it.setBrush(Qt.BrushStyle.NoBrush)
        return self._add(it)

    def draw(self, det: Optional[Detection], ev: Optional[Evaluation]):
        self._clear_overlay()
        if det is None or ev is None or self._pix is None:
            return
        s = det.px_per_mm
        kt = det.mm_to_px(*ev.control_point)
        tol = [c for c in ev.checks if "СТП" in c.name]
        if tol:
            self._circle(kt[0], kt[1], tol[0].limit * s, COL_KT, 1.5, dash=True)
        self._cross(kt[0], kt[1], 8 * s, COL_KT)
        self._label("КТ", kt[0] + 2 * s, kt[1] - 8 * s, COL_KT)
        if det.aim_px and math.dist(det.aim_px, kt) > 2 * s:
            ax, ay = det.aim_px
            d = QGraphicsEllipseItem(ax - 3 * s, ay - 3 * s, 6 * s, 6 * s)
            d.setPen(_pen(COL_KT, 2))
            self._add(d)
            self._label("ТП", ax + 4 * s, ay + 2 * s, COL_KT)

        if ev.group:
            g = ev.group
            gc = det.mm_to_px(*g.enclosing_center)
            self._circle(gc[0], gc[1], g.enclosing_diameter / 2 * s, COL_GROUP, 2.5)
            if self.show_r:
                mp = det.mm_to_px(*ev.mpi)
                self._circle(mp[0], mp[1], g.r50 * s, COL_R, 1.2, dash=True)
                self._circle(mp[0], mp[1], g.r100 * s, COL_R, 1.2, dash=True)

        for i, h in enumerate(ev.holes):
            if h.px is None:
                h.px, h.py = det.mm_to_px(h.x_mm, h.y_mm)
            if ev.dropped == i:
                col = COL_DROPPED
            elif h.source == "manual":
                col = COL_MANUAL
            elif h.source == "split":
                col = COL_SPLIT
            else:
                col = COL_HOLE
            item = HoleItem(i, h.d_mm / 2 * s + 2, col)
            item.setPos(h.px, h.py)
            item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, self.editable)
            item.setToolTip(f"Пробоина № {i + 1}: X = {h.x_mm:+.1f} мм, Y = {h.y_mm:+.1f} мм")
            self.scene().addItem(item)
            item.moved = False
            self._holes.append(item)
            self._label(str(i + 1), h.px + h.d_mm * 0.55 * s, h.py - h.d_mm * 0.55 * s, col)

        if ev.holes:
            mp = det.mm_to_px(*ev.mpi)
            self._cross(mp[0], mp[1], 10 * s, COL_MPI, 3)
            self._circle(mp[0], mp[1], 2.5 * s, COL_MPI, 2.5)
            self._label("СТП", mp[0] + 3 * s, mp[1] + 3 * s, COL_MPI)

    def focus_on(self, det: Detection, ev: Evaluation, margin_mm: float = 60):
        """Приблизить область пробоин и КТ."""
        pts = [det.mm_to_px(*ev.control_point)] + [(h.px, h.py) for h in ev.holes if h.px is not None]
        if not pts:
            return
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        m = margin_mm * det.px_per_mm
        self.zoom_to(QRectF(min(xs) - m, min(ys) - m, max(xs) - min(xs) + 2 * m, max(ys) - min(ys) + 2 * m))

    # ------------------------------------------------------------------ mouse
    def wheelEvent(self, e):
        k = 1.2 if e.angleDelta().y() > 0 else 1 / 1.2
        self.scale(k, k)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_F:
            self.fit()
            return
        if e.key() == Qt.Key.Key_Space:
            self._space = True
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            return
        if e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.editable:
            sel = [it for it in self.scene().selectedItems() if isinstance(it, HoleItem)]
            for it in sorted(sel, key=lambda x: -x.index):
                self.holeRemoved.emit(it.index)
            return
        super().keyPressEvent(e)

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key.Key_Space:
            self._space = False
            self.unsetCursor()
            return
        super().keyReleaseEvent(e)

    def _hole_at(self, pos) -> Optional[HoleItem]:
        for it in self.items(pos):
            if isinstance(it, HoleItem):
                return it
        return None

    def mousePressEvent(self, e):
        pos = e.position().toPoint()
        if e.button() == Qt.MouseButton.MiddleButton or (self._space and e.button() == Qt.MouseButton.LeftButton):
            self._panning = True
            self._pan_last = pos
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        if e.button() == Qt.MouseButton.RightButton:
            it = self._hole_at(pos)
            if it is not None and self.editable:
                menu = QMenu(self)
                act = menu.addAction(f"Удалить пробоину № {it.index + 1}")
                if menu.exec(e.globalPosition().toPoint()) == act:
                    self.holeRemoved.emit(it.index)
            return
        if e.button() == Qt.MouseButton.LeftButton:
            self._press_pos = pos
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._panning:
            pos = e.position().toPoint()
            d = pos - self._pan_last
            self._pan_last = pos
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - d.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - d.y())
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._panning:
            self._panning = False
            self.setCursor(Qt.CursorShape.OpenHandCursor if self._space else Qt.CursorShape.ArrowCursor)
            return
        super().mouseReleaseEvent(e)
        if e.button() != Qt.MouseButton.LeftButton or self._pix is None:
            return
        pos = e.position().toPoint()
        moved = {it.index: (it.pos().x(), it.pos().y()) for it in self._holes if it.moved}
        if moved:
            for it in self._holes:
                it.moved = False
            self.holesMoved.emit(moved)
            self._press_pos = None
            return
        if self._press_pos is None or (pos - self._press_pos).manhattanLength() > 4:
            self._press_pos = None
            return
        self._press_pos = None
        sp = self.mapToScene(pos)
        if not self._pix.boundingRect().contains(sp):
            return
        if self.pick_color_mode and self._img is not None:
            x, y = int(sp.x()), int(sp.y())
            patch = self._img[max(0, y - 2):y + 3, max(0, x - 2):x + 3].reshape(-1, 3)
            b, g, r = np.median(patch, axis=0).astype(int)
            self.pick_color_mode = False
            self.colorPicked.emit(int(b), int(g), int(r))
            return
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.aimPointSet.emit(sp.x(), sp.y())
            return
        if self._hole_at(pos) is None and self.editable:
            self.holeAdded.emit(sp.x(), sp.y())

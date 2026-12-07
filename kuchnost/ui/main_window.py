"""Главное окно программы."""

from __future__ import annotations

import dataclasses
import datetime as dt
import time
from pathlib import Path
from typing import Optional

import numpy as np
from PySide6.QtCore import QFileSystemWatcher, QSettings, QStandardPaths, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDockWidget, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QMainWindow, QMessageBox, QPushButton, QSpinBox, QTextBrowser,
                               QVBoxLayout, QWidget, QApplication)

from .. import APP_NAME, __version__
from ..core import Evaluation, Hole, Profile, load_profiles
from ..io import Journal, ScannerError, available_backend, build_report, scan
from ..pipeline import analyze, reevaluate
from ..vision.detection import erase_holes
from ..vision import (BackingColor, Detection, load_image, make_target, random_group, render,
                      save_image)
from .dialogs import HelpDialog, JournalDialog, ProfileEditorDialog
from .result_html import result_html
from .target_view import TargetView

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"}
BACKINGS = {
    "Авто (по краю скана)": None,
    "Зелёная": BackingColor(35, 90, 60, 40),
    "Синяя": BackingColor(95, 130, 60, 40),
    "Красная (пурпурная)": BackingColor(150, 180, 60, 40),
    "Жёлтая": BackingColor(18, 34, 70, 60),
}


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} — расчёт СТП и кучности стрельбы")
        self.resize(1400, 860)
        self.settings = QSettings("Kuchnost", "Kuchnost")
        self.profiles: dict[str, Profile] = load_profiles()
        self.journal = Journal()

        self.img: Optional[np.ndarray] = None
        self.img_path: str = ""
        self.img_orig: Optional[np.ndarray] = None     # исходный скан (до «Удалить все пробоины»)
        self.erased = False
        self.det: Optional[Detection] = None
        self.ev: Optional[Evaluation] = None
        self.holes: list[Hole] = []
        self.custom_color: Optional[BackingColor] = None
        self.last_detect_ms = 0.0
        self.last_total_ms = 0.0

        self.view = TargetView()
        self.setCentralWidget(self.view)
        self.view.holeAdded.connect(self.on_hole_added)
        self.view.holeRemoved.connect(self.on_hole_removed)
        self.view.holesMoved.connect(self.on_holes_moved)
        self.view.aimPointSet.connect(self.on_aim_set)
        self.view.colorPicked.connect(self.on_color_picked)

        self._build_left()
        self._build_right()
        self._build_menu()

        self.watcher = QFileSystemWatcher(self)
        self.watcher.directoryChanged.connect(self.on_watch_dir_changed)
        self._seen_files: set[str] = set()
        self._pending: Optional[str] = None
        self._pending_size = -1
        self._watch_timer = QTimer(self)
        self._watch_timer.setInterval(500)
        self._watch_timer.timeout.connect(self._check_pending)

        self.statusBar().showMessage("Готово. Откройте скан мишени (Ctrl+O) или отсканируйте (F5).")
        self._restore_settings()

    # ================================================================ layout
    def _build_left(self):
        w = QWidget()
        lay = QVBoxLayout(w)

        g = QGroupBox("Изделие")
        f = QFormLayout(g)
        self.cb_profile = QComboBox()
        self._fill_profiles()
        self.cb_profile.currentIndexChanged.connect(self.on_profile_changed)
        f.addRow("Профиль:", self.cb_profile)
        self.lbl_profile = QLabel()
        self.lbl_profile.setWordWrap(True)
        self.lbl_profile.setStyleSheet("color:#555")
        f.addRow(self.lbl_profile)
        self.ed_serial = QLineEdit()
        self.ed_serial.setPlaceholderText("например, АБ 1234")
        f.addRow("Заводской №:", self.ed_serial)
        self.ed_operator = QLineEdit()
        f.addRow("Оператор:", self.ed_operator)
        lay.addWidget(g)

        g = QGroupBox("Условия расчёта")
        f = QFormLayout(g)
        self.sp_distance = QDoubleSpinBox()
        self.sp_distance.setRange(5, 300)
        self.sp_distance.setDecimals(0)
        self.sp_distance.setSuffix(" м")
        self.sp_distance.valueChanged.connect(self.recalc)
        f.addRow("Дальность:", self.sp_distance)
        self.ch_scale = QCheckBox("Пересчитать допуски на дальность")
        self.ch_scale.setToolTip("Допуски умножаются на отношение дальностей (сохранение угловой "
                                 "величины). Это допущение, а не норматив.")
        self.ch_scale.toggled.connect(self.recalc)
        f.addRow(self.ch_scale)
        self.cb_mpi = QComboBox()
        self.cb_mpi.addItem("по профилю", None)
        self.cb_mpi.addItem("среднее (деление отрезков)", "mean")
        self.cb_mpi.addItem("оси рассеивания", "axes")
        self.cb_mpi.currentIndexChanged.connect(self.recalc)
        f.addRow("Способ СТП:", self.cb_mpi)
        self.cb_tol = QComboBox()
        self.cb_tol.addItem("по профилю", None)
        self.cb_tol.addItem("круг вокруг КТ", "radial")
        self.cb_tol.addItem("по каждой оси", "per_axis")
        self.cb_tol.currentIndexChanged.connect(self.recalc)
        f.addRow("Допуск СТП:", self.cb_tol)
        self.cb_target = QComboBox()
        self.cb_target.addItem("по профилю", None)
        self.cb_target.addItem("чёрный круг Ø250 мм (наставление)", 250)
        self.cb_target.addItem("спортивная № 4 / круг Ø200 мм", 200)
        self.cb_target.setToolTip("Диаметр чёрного круга нужен для масштаба и положения точки прицеливания")
        self.cb_target.currentIndexChanged.connect(lambda *_: self.img is not None and self.reanalyze())
        f.addRow("Мишень:", self.cb_target)
        self.cb_aim = QComboBox()
        self.cb_aim.addItem("по профилю", None)
        self.cb_aim.addItem("середина нижнего края круга", "circle_bottom")
        self.cb_aim.addItem("центр круга (КТ = ТП)", "circle_center")
        self.cb_aim.currentIndexChanged.connect(lambda *_: self.img is not None and self.reanalyze())
        f.addRow("Точка прицел.:", self.cb_aim)
        lay.addWidget(g)

        g = QGroupBox("Скан")
        f = QFormLayout(g)
        self.sp_dpi = QSpinBox()
        self.sp_dpi.setRange(72, 1200)
        self.sp_dpi.setValue(150)
        self.sp_dpi.setSuffix(" dpi")
        f.addRow("Разрешение:", self.sp_dpi)
        self.cb_backing = QComboBox()
        for name in BACKINGS:
            self.cb_backing.addItem(name)
        self.cb_backing.addItem("Указать на скане…")
        self.cb_backing.activated.connect(self.on_backing_changed)
        f.addRow("Подложка:", self.cb_backing)
        b = QPushButton("Сканировать  (F5)")
        b.clicked.connect(self.do_scan)
        f.addRow(b)
        b = QPushButton("Открыть файл…  (Ctrl+O)")
        b.clicked.connect(self.do_open)
        f.addRow(b)
        self.btn_watch = QPushButton("Папка наблюдения: выкл.")
        self.btn_watch.setCheckable(True)
        self.btn_watch.toggled.connect(self.toggle_watch)
        f.addRow(self.btn_watch)
        b = QPushButton("Распознать заново")
        b.clicked.connect(self.reanalyze)
        f.addRow(b)
        lay.addWidget(g)
        lay.addStretch(1)

        dock = QDockWidget("Параметры", self)
        dock.setWidget(w)
        dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, dock)

    def _build_right(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.res = QTextBrowser()
        self.res.setOpenExternalLinks(False)
        lay.addWidget(self.res, 1)
        self.ch_r = QCheckBox("Показать круги R50 / R100")
        self.ch_r.toggled.connect(self.on_show_r)
        lay.addWidget(self.ch_r)
        row = QHBoxLayout()
        b = QPushButton("Приблизить пробоины")
        b.clicked.connect(lambda: self.det and self.ev and self.view.focus_on(self.det, self.ev))
        row.addWidget(b)
        b = QPushButton("Весь лист (F)")
        b.clicked.connect(self.view.fit)
        row.addWidget(b)
        lay.addLayout(row)
        row = QHBoxLayout()
        b = QPushButton("Удалить все пробоины")
        b.setToolTip("Убрать все отметки и закрасить пробоины на изображении, чтобы разметить\n"
                     "мишень вручную с чистого листа (щелчок по мишени — добавить пробоину).\n"
                     "Ctrl+Shift+Delete")
        b.clicked.connect(self.clear_holes)
        row.addWidget(b)
        b = QPushButton("Вернуть исходный скан")
        b.setToolTip("Вернуть скан с пробоинами и распознать заново (Ctrl+R)")
        b.clicked.connect(self.restore_scan)
        row.addWidget(b)
        lay.addLayout(row)
        b = QPushButton("Сохранить протокол и записать в журнал  (Ctrl+S)")
        b.setStyleSheet("font-weight:bold;padding:8px")
        b.clicked.connect(self.save_report)
        lay.addWidget(b)
        dock = QDockWidget("Результат", self)
        dock.setWidget(w)
        dock.setMinimumWidth(400)
        dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)

    def _build_menu(self):
        m = self.menuBar().addMenu("Файл")
        self._act(m, "Открыть скан…", self.do_open, QKeySequence.StandardKey.Open)
        self._act(m, "Сканировать", self.do_scan, QKeySequence("F5"))
        self._act(m, "Сохранить протокол…", self.save_report, QKeySequence.StandardKey.Save)
        self._act(m, "Сохранить изображение с отметками…", self.save_annotated)
        m.addSeparator()
        self._act(m, "Выход", self.close, QKeySequence.StandardKey.Quit)
        m = self.menuBar().addMenu("Правка")
        self._act(m, "Удалить все пробоины", self.clear_holes, QKeySequence("Ctrl+Shift+Delete"))
        self._act(m, "Вернуть исходный скан", self.restore_scan, QKeySequence("Ctrl+R"))
        m = self.menuBar().addMenu("Сервис")
        self._act(m, "Журнал проверок…", self.show_journal, QKeySequence("Ctrl+J"))
        self._act(m, "Профили моделей…", self.edit_profiles)
        self._act(m, "Тестовая мишень (генератор)", self.make_test_target, QKeySequence("Ctrl+T"))
        m = self.menuBar().addMenu("Справка")
        self._act(m, "Как пользоваться", lambda: HelpDialog(self).exec(), QKeySequence.StandardKey.HelpContents)
        self._act(m, "О программе", self.about)

    def _act(self, menu, text, slot, shortcut=None):
        a = QAction(text, self)
        if shortcut is not None:
            a.setShortcut(shortcut)
        a.triggered.connect(slot)
        menu.addAction(a)
        return a

    def _fill_profiles(self):
        cur = self.cb_profile.currentData()
        self.cb_profile.blockSignals(True)
        self.cb_profile.clear()
        order = ["pm_boy", "pya_boy", "plk_boy", "mpl_boy", "mr_boy", "mr_passport", "mr71_boy"]
        ids = [i for i in order if i in self.profiles] + sorted(i for i in self.profiles if i not in order)
        for pid in ids:
            self.cb_profile.addItem(self.profiles[pid].name, pid)
        if cur is not None and self.cb_profile.findData(cur) >= 0:
            self.cb_profile.setCurrentIndex(self.cb_profile.findData(cur))
        self.cb_profile.blockSignals(False)

    # ============================================================== settings
    def _restore_settings(self):
        s = self.settings
        self.ed_operator.setText(s.value("operator", "", str))
        self.sp_dpi.setValue(int(s.value("dpi", 150)))
        pid = s.value("profile", "pm_boy", str)
        if self.cb_profile.findData(pid) >= 0:
            self.cb_profile.setCurrentIndex(self.cb_profile.findData(pid))
        self.on_profile_changed()

    def closeEvent(self, e):
        s = self.settings
        s.setValue("operator", self.ed_operator.text())
        s.setValue("dpi", self.sp_dpi.value())
        s.setValue("profile", self.cb_profile.currentData())
        self.journal.close()
        super().closeEvent(e)

    # ================================================================ state
    @property
    def profile(self) -> Profile:
        p = self.profiles[self.cb_profile.currentData()]
        d = self.cb_target.currentData() if hasattr(self, "cb_target") else None
        if d:
            p = dataclasses.replace(p, target_circle_diameter_mm=float(d))
        aim = self.cb_aim.currentData() if hasattr(self, "cb_aim") else None
        if aim == "circle_center":
            # при прицеливании в центр круга КТ совпадает с ТП (наставления ПМ, РЭ ПЯ)
            p = dataclasses.replace(p, aim_point="circle_center", control_point_mm=(0.0, 0.0))
        elif aim == "circle_bottom" and p.aim_point != "circle_bottom":
            p = dataclasses.replace(p, aim_point="circle_bottom")
        return p

    def _color(self) -> Optional[BackingColor]:
        name = self.cb_backing.currentText()
        if name in BACKINGS:
            return BACKINGS[name]
        return self.custom_color

    def _eval_kwargs(self) -> dict:
        return dict(distance_m=self.sp_distance.value(), scale_tolerances=self.ch_scale.isChecked(),
                    mpi_method=self.cb_mpi.currentData(), tolerance_mode=self.cb_tol.currentData())

    def on_profile_changed(self, *_):
        p = self.profile
        txt = p.description
        if p.assumptions:
            txt += "\nДопущения: " + " ".join(p.assumptions)
        self.lbl_profile.setText(txt)
        self.sp_distance.blockSignals(True)
        self.sp_distance.setValue(p.distance_m)
        self.sp_distance.blockSignals(False)
        if self.img is not None:
            self.reanalyze()

    def on_backing_changed(self, *_):
        if self.cb_backing.currentText().startswith("Указать"):
            if self.img is None:
                QMessageBox.information(self, "Подложка", "Сначала откройте скан.")
                return
            self.view.pick_color_mode = True
            self.statusBar().showMessage("Щёлкните по участку подложки (в пробоине или у края листа).")
        elif self.img is not None:
            self.reanalyze()

    def on_color_picked(self, b, g, r):
        self.custom_color = BackingColor.from_bgr((b, g, r))
        self.statusBar().showMessage(f"Цвет подложки задан: RGB({r}, {g}, {b}).")
        self.reanalyze()

    # ================================================================ input
    def do_open(self):
        start = self.settings.value("last_dir", str(Path.home()), str)
        path, _ = QFileDialog.getOpenFileName(self, "Открыть скан мишени", start,
                                              "Изображения (*.png *.jpg *.jpeg *.tif *.tiff *.bmp)")
        if path:
            self.settings.setValue("last_dir", str(Path(path).parent))
            self.open_path(path)

    def open_path(self, path: str):
        try:
            img = load_image(path)
        except Exception as e:
            QMessageBox.warning(self, "Открытие", str(e))
            return
        self.set_image(img, path)

    def do_scan(self):
        if available_backend() is None:
            QMessageBox.information(
                self, "Сканирование",
                "Прямое сканирование недоступно (нужен pywin32 в Windows или python3-sane в Linux).\n\n"
                "Включите «Папку наблюдения» и сохраняйте сканы туда штатной программой сканера — "
                "«Кучность» откроет их автоматически.")
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            img = scan(self.sp_dpi.value())
        except ScannerError as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Сканирование", str(e))
            return
        QApplication.restoreOverrideCursor()
        self.set_image(img, "")

    def toggle_watch(self, on: bool):
        for d in self.watcher.directories():
            self.watcher.removePath(d)
        self._watch_timer.stop()
        if not on:
            self.btn_watch.setText("Папка наблюдения: выкл.")
            return
        start = self.settings.value("watch_dir", str(Path.home()), str)
        d = QFileDialog.getExistingDirectory(self, "Папка, куда сохраняются сканы", start)
        if not d:
            self.btn_watch.blockSignals(True)
            self.btn_watch.setChecked(False)
            self.btn_watch.blockSignals(False)
            return
        self.settings.setValue("watch_dir", d)
        self._seen_files = {str(p) for p in Path(d).iterdir() if p.suffix.lower() in IMAGE_EXT}
        self.watcher.addPath(d)
        self._watch_timer.start()
        self.btn_watch.setText(f"Папка наблюдения: {Path(d).name}")
        self.statusBar().showMessage(f"Ожидание новых сканов в папке {d}")

    def on_watch_dir_changed(self, d: str):
        files = [p for p in Path(d).iterdir() if p.suffix.lower() in IMAGE_EXT and str(p) not in self._seen_files]
        if files:
            newest = max(files, key=lambda p: p.stat().st_mtime)
            self._pending = str(newest)
            self._pending_size = -1

    def _check_pending(self):
        """Открыть файл, когда программа сканера закончила его записывать
        (размер перестал меняться)."""
        if not self._pending:
            return
        try:
            size = Path(self._pending).stat().st_size
        except OSError:
            return
        if size > 0 and size == self._pending_size:
            path = self._pending
            self._pending = None
            self._seen_files.add(path)
            self.open_path(path)
        else:
            self._pending_size = size

    # ============================================================ analysis
    def set_image(self, img: np.ndarray, path: str):
        self.img = img
        self.img_orig = img
        self.erased = False
        self.img_path = path
        self.view.set_image(img)
        self.reanalyze(focus=True)

    def reanalyze(self, *_, focus: bool = False, aim_px=None):
        if self.img is None:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            res = analyze(self.img, self.profile, dpi=self.sp_dpi.value(), color=self._color(),
                          aim_override_px=aim_px, **self._eval_kwargs())
        finally:
            QApplication.restoreOverrideCursor()
        self.det, self.ev = res.detection, res.evaluation
        self.last_detect_ms = res.detection.time_ms
        self.last_total_ms = res.total_ms
        if self.erased:
            # пробоины закрашены — ручные отметки сохраняем, пересчитываем с новыми параметрами
            self.recalc()
            return
        self.holes = list(self.ev.holes)
        self.refresh()
        if focus and self.ev.holes:
            self.view.focus_on(self.det, self.ev)

    def recalc(self, *_):
        if self.det is None:
            return
        t0 = time.perf_counter()
        self.ev = reevaluate(self.det, self.holes, self.profile, **self._eval_kwargs())
        self.last_total_ms = self.last_detect_ms + (time.perf_counter() - t0) * 1000
        self.refresh()

    def refresh(self):
        self.view.show_r = self.ch_r.isChecked()
        self.view.draw(self.det, self.ev)
        timing = (f"Распознавание {self.last_detect_ms:.0f} мс; расчёт {self.ev.calc_time_ms:.1f} мс; "
                  f"масштаб {self.det.scale_source} ({self.det.px_per_mm * 25.4:.0f} dpi); "
                  f"перекос листа {self.det.angle_deg:+.1f}°")
        self.res.setHtml(result_html(self.ev, self.profile, timing))
        self.statusBar().showMessage(f"Обработано за {self.last_total_ms / 1000:.2f} с.  " + timing)

    # =========================================================== editing
    def clear_holes(self):
        """Удалить все пробоины: отметки убираются, пробоины на изображении закрашиваются."""
        if self.det is None or self.img is None:
            return
        if self.holes:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                self.img = erase_holes(self.img, self.det, self.holes, self._color())
            finally:
                QApplication.restoreOverrideCursor()
            self.view.replace_image(self.img)
        self.erased = True
        self.holes = []
        self.recalc()
        self.statusBar().showMessage("Пробоины удалены. Щелчок по мишени — добавить пробоину; "
                                     "«Вернуть исходный скан» (Ctrl+R) — отменить.")

    def restore_scan(self):
        if self.img_orig is None:
            return
        self.img = self.img_orig
        self.erased = False
        self.view.replace_image(self.img)
        self.reanalyze()
        self.statusBar().showMessage("Исходный скан восстановлен и распознан заново.")

    def on_hole_added(self, x: float, y: float):
        if self.det is None:
            return
        self.holes.append(Hole(0, 0, d_mm=self.profile.hole_d, source="manual", px=x, py=y))
        self.recalc()

    def on_hole_removed(self, idx: int):
        if 0 <= idx < len(self.holes):
            del self.holes[idx]
            self.recalc()

    def on_holes_moved(self, moved: dict):
        for idx, (x, y) in moved.items():
            if 0 <= idx < len(self.holes):
                h = self.holes[idx]
                h.px, h.py = x, y
                if h.source == "auto":
                    h.source = "manual"
        self.recalc()

    def on_aim_set(self, x: float, y: float):
        if self.det is None:
            return
        self.det.aim_px = (x, y)
        self.statusBar().showMessage("Точка прицеливания задана вручную.")
        self.recalc()

    def on_show_r(self, *_):
        if self.det is not None:
            self.refresh()

    # ============================================================ output
    def _docs_dir(self) -> Path:
        base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or str(Path.home())
        d = Path(self.settings.value("reports_dir", str(Path(base) / "Кучность — протоколы"), str))
        d.mkdir(parents=True, exist_ok=True)
        return d

    def save_report(self):
        if self.ev is None or self.det is None:
            QMessageBox.information(self, "Протокол", "Нет результата для сохранения.")
            return
        p = self.profile
        serial = self.ed_serial.text().strip()
        if not serial:
            r = QMessageBox.question(self, "Протокол", "Заводской номер не указан. Сохранить без номера?")
            if r != QMessageBox.StandardButton.Yes:
                return
        stamp = dt.datetime.now().strftime("%Y-%m-%d_%H-%M")
        safe = "".join(ch for ch in serial if ch.isalnum() or ch in "-_") or "без_номера"
        default = self._docs_dir() / f"Протокол_{p.weapon}_{safe}_{stamp}.pdf"
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить протокол", str(default), "PDF (*.pdf)")
        if not path:
            return
        self.settings.setValue("reports_dir", str(Path(path).parent))
        annotated = render(self.img, self.det, self.ev, show_r50_r100=self.ch_r.isChecked())
        try:
            build_report(Path(path), self.ev, p, annotated, serial=serial,
                         operator=self.ed_operator.text().strip(), source_file=self.img_path,
                         detect_ms=self.last_detect_ms)
            scan_copy = str(Path(path).with_name(Path(path).stem + "_скан.jpg"))
            save_image(scan_copy, self.img_orig if self.img_orig is not None else self.img)  # исходный скан — для архива (JPEG, ~1 МБ)
        except Exception as e:
            QMessageBox.warning(self, "Протокол", f"Не удалось сохранить: {e}")
            return
        self.journal.add(self.ev, serial=serial, operator=self.ed_operator.text().strip(),
                         image_path=scan_copy, report_path=path)
        self.statusBar().showMessage(f"Протокол сохранён и записан в журнал: {path}")
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def save_annotated(self):
        if self.ev is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить изображение", str(self._docs_dir() / "мишень.png"),
                                              "PNG (*.png);;JPEG (*.jpg)")
        if path:
            save_image(path, render(self.img, self.det, self.ev, show_r50_r100=self.ch_r.isChecked(),
                                    crop_mm=None))

    def show_journal(self):
        JournalDialog(self.journal, self).exec()

    def edit_profiles(self):
        dlg = ProfileEditorDialog(self.profiles, self)
        dlg.exec()
        if dlg.changed:
            self.profiles = load_profiles()
            self._fill_profiles()
            self.on_profile_changed()

    def make_test_target(self):
        """Демонстрационная мишень без сканера: случайная группа со смещением."""
        p = self.profile
        rng = np.random.default_rng()
        off = rng.normal(0, 30, 2)
        center = (p.control_point_mm[0] + off[0], p.control_point_mm[1] + off[1])
        holes = random_group(rng, p.shots, center, float(rng.uniform(12, 35)))
        t = make_target(p, holes, dpi=self.sp_dpi.value(), angle_deg=float(rng.uniform(-1.5, 1.5)),
                        seed=int(rng.integers(1_000_000_000)))
        self.set_image(t.image, "")
        truth = "; ".join(f"{i + 1}: ({x:+.1f}; {y:+.1f})" for i, (x, y) in enumerate(holes))
        self.statusBar().showMessage("Тестовая мишень. Истинные координаты, мм: " + truth)

    def about(self):
        QMessageBox.about(self, "О программе",
                          f"<b>{APP_NAME}</b> {__version__}<br>Расчёт средней точки попадания и кучности "
                          "стрельбы по скану бумажной мишени.<br><br>Python, PySide6 (Qt), OpenCV, NumPy, "
                          "ReportLab.<br>Нормативы — по открытым источникам, см. «Профили моделей».")

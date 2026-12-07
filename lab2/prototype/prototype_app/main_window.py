"""Главное окно интерактивного прототипа «Кучность»."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QFileSystemWatcher, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFormLayout, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QMainWindow,
                               QMessageBox, QPushButton, QSplitter,
                               QTextBrowser, QToolBar, QVBoxLayout, QWidget)

from . import APP_NAME
from .calculator import MPI_METHOD_NAMES, evaluate
from .dialogs import (HelpDialog, JournalDialog, ProfileEditorDialog,
                      ProtocolPreviewDialog)
from .journal import Journal
from .models import Evaluation, Hole, Profile
from .profiles import load_profiles
from .target_canvas import TargetCanvas

DEMO_SCENARIOS = {
    "norm": "Норма (кучная серия)",
    "shift": "Отклонение СТП (нужна поправка)",
    "outlier": "Правило «3 из 4» (отрыв пробоины)",
}


def _make_demo_holes(profile: Profile, scenario_key: str) -> list[Hole]:
    """Сгенерировать демонстрационную серию пробоин относительно КТ профиля."""
    kx, ky = profile.control_point_mm
    if scenario_key == "shift":
        offsets = [(58.0, 52.0), (82.0, 70.0), (65.0, 88.0), (92.0, 60.0)]
    elif scenario_key == "outlier":
        offsets = [(-18.0, 12.0), (14.0, 22.0), (6.0, -14.0), (155.0, 95.0)]
    else:
        offsets = [(-16.0, 14.0), (22.0, 24.0), (12.0, -18.0), (-8.0, -6.0)]
    return [Hole(kx + dx, ky + dy, d_mm=profile.hole_d, source="auto") for dx, dy in offsets]


def _render_result_html(ev: Evaluation, profile: Profile) -> str:
    """Сформировать HTML для правой панели результатов."""
    verdict_bg = "#ebfbee" if ev.ok else "#fff5f5"
    verdict_fg = "#2b8a3e" if ev.ok else "#c92a2a"
    verdict_title = "НОРМА" if ev.ok else "НЕ НОРМА"

    html = [
        f"<div style='padding:10px; background:{verdict_bg}; border-left:5px solid {verdict_fg}; "
        f"margin-bottom:8px;'>"
        f"<span style='font-size:16px; font-weight:bold; color:{verdict_fg};'>Вердикт: {verdict_title}</span>"
        f"<br><span style='color:#495057; font-size:11px;'>Время расчёта: {ev.calc_time_ms:.2f} мс | "
        f"Пробоин: {len(ev.holes)} (в расчёте: {len(ev.used)})</span></div>"
    ]

    if ev.warnings:
        html.append("<div style='background:#fff9db; border-left:4px solid #f59f00; padding:6px 8px; margin-bottom:8px; font-size:12px;'>")
        for w in ev.warnings:
            html.append(f"<div>• {w}</div>")
        html.append("</div>")

    if ev.checks:
        html.append("<b>Проверки по нормативу:</b><ul style='margin-top:4px;'>")
        for c in ev.checks:
            col = "#2b8a3e" if c.ok else "#c92a2a"
            mark = "✓" if c.ok else "✕"
            note = f" ({c.note})" if c.note else ""
            html.append(
                f"<li><span style='color:{col}; font-weight:bold;'>{mark}</span> "
                f"{c.name}{note}: <b>{c.value:.1f}</b> / ≤ {c.limit:.1f} {c.unit}</li>"
            )
        html.append("</ul>")

    if ev.group:
        g = ev.group
        html.append(
            "<b>Показатели СТП и кучности:</b>"
            "<table border='1' cellspacing='0' cellpadding='4' "
            "style='border-collapse:collapse; width:100%; border-color:#dee2e6; margin-top:4px; font-size:12px;'>"
            f"<tr><td>СТП (X; Y) от ТП</td><td><b>{ev.mpi[0]:+.1f}; {ev.mpi[1]:+.1f} мм</b></td></tr>"
            f"<tr><td>Откл. СТП от КТ (dX; dY)</td><td><b>{ev.deviation[0]:+.1f}; {ev.deviation[1]:+.1f} мм</b></td></tr>"
            f"<tr><td>Модуль откл. СТП</td><td><b>{ev.deviation_abs:.1f} мм</b></td></tr>"
            f"<tr><td>Габарит кучности</td><td><b>{g.enclosing_diameter:.1f} мм</b></td></tr>"
            f"<tr><td>Размах ES</td><td><b>{g.extreme_spread:.1f} мм</b></td></tr>"
            f"<tr><td>R50 / R100</td><td><b>{g.r50:.1f} / {g.r100:.1f} мм</b></td></tr>"
            f"<tr><td>Средний радиус / σ</td><td><b>{g.mean_radius:.1f} / {g.sigma:.1f} мм</b></td></tr>"
            f"<tr><td>Вв / Вб</td><td><b>{g.e_v:.1f} / {g.e_h:.1f} мм</b></td></tr>"
            "</table>"
        )

    html.append("<p style='margin-bottom:4px;'><b>Рекомендации по поправке:</b></p>")
    if ev.corrections:
        html.append("<ul style='margin-top:2px;'>")
        for c in ev.corrections:
            html.append(f"<li>{c}</li>")
        html.append("</ul>")
    else:
        html.append("<div style='color:#495057; font-size:12px;'>Поправка прицельных приспособлений не требуется.</div>")

    html.append(
        "<hr style='border:none; border-top:1px solid #dee2e6; margin:10px 0;'>"
        "<div style='color:#6c757d; font-size:11px;'>"
        f"Профиль: {profile.name} | Дальность: {profile.distance_m:g} м | "
        f"Метод СТП: {MPI_METHOD_NAMES.get(profile.mpi_method, profile.mpi_method)}"
        "</div>"
    )
    return "".join(html)


class MainWindow(QMainWindow):
    """Главное окно интерактивного прототипа системы «Кучность»."""

    def __init__(self, journal_path: Optional[Path] = None):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} — проверка боя и кучности стрельбы")
        self.resize(1340, 820)

        self.profiles: dict[str, Profile] = load_profiles()
        self.journal = Journal(journal_path)
        self.holes: list[Hole] = []
        self.ev: Optional[Evaluation] = None
        self._watch_dir: Optional[Path] = None
        self._watcher = QFileSystemWatcher(self)
        self._watcher.directoryChanged.connect(self._on_watch_changed)

        self._build_ui()
        self._build_menu_and_toolbar()
        self.load_demo_scenario("norm")

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter)

        # Левая панель параметров
        left = QWidget()
        left.setMaximumWidth(330)
        left_lay = QVBoxLayout(left)

        gb_item = QGroupBox("Изделие и профиль")
        form_item = QFormLayout(gb_item)
        self.cb_profile = QComboBox()
        self.cb_profile.currentIndexChanged.connect(self.on_profile_changed)
        form_item.addRow("Профиль:", self.cb_profile)

        self.lbl_profile_info = QLabel()
        self.lbl_profile_info.setWordWrap(True)
        self.lbl_profile_info.setStyleSheet("color:#495057; font-size:11px;")
        form_item.addRow(self.lbl_profile_info)
        self._refill_profiles()

        self.ed_serial = QLineEdit("АБ 4025")
        self.ed_serial.setPlaceholderText("например, АБ 4025")
        form_item.addRow("Заводской №:", self.ed_serial)

        self.ed_operator = QLineEdit("Угрюмкина Д. К.")
        form_item.addRow("Контролёр:", self.ed_operator)
        left_lay.addWidget(gb_item)

        gb_calc = QGroupBox("Сценарии прототипа и расчёт")
        form_calc = QFormLayout(gb_calc)
        self.cb_scenario = QComboBox()
        for k, label in DEMO_SCENARIOS.items():
            self.cb_scenario.addItem(label, k)
        self.cb_scenario.currentIndexChanged.connect(self.on_scenario_changed)
        form_calc.addRow("Сценарий:", self.cb_scenario)

        self.cb_mpi = QComboBox()
        self.cb_mpi.addItem("по профилю", None)
        self.cb_mpi.addItem("среднее арифметическое", "mean")
        self.cb_mpi.addItem("оси рассеивания (медиана)", "axes")
        self.cb_mpi.currentIndexChanged.connect(self.recalculate)
        form_calc.addRow("Метод СТП:", self.cb_mpi)

        btn_fit = QPushButton("Вписать мишень в окно")
        btn_fit.clicked.connect(lambda: self.canvas.fit_target())
        form_calc.addRow(btn_fit)

        btn_reset = QPushButton("Сбросить пробоины сценария")
        btn_reset.clicked.connect(lambda: self.load_demo_scenario(self.cb_scenario.currentData()))
        form_calc.addRow(btn_reset)
        left_lay.addWidget(gb_calc)

        gb_nav = QGroupBox("Навигация по экранным формам")
        nav_lay = QVBoxLayout(gb_nav)
        for text, slot in (
            ("Открыть скан из файла… (Ctrl+O)", self.open_file_dialog),
            ("Сканировать демо (F5)", self.scan_demo),
            ("Протокол и сохранение (Ctrl+S)", self.open_protocol_preview),
            ("Журнал проверок (SQLite)", self.open_journal),
            ("Профили моделей (JSON)", self.open_profiles),
        ):
            b = QPushButton(text)
            b.clicked.connect(slot)
            nav_lay.addWidget(b)
        left_lay.addWidget(gb_nav)

        hint = QLabel(
            "Подсказка по мишени:\n"
            "• ЛКМ по пустому месту — добавить пробоину\n"
            "• Перетаскивание — сдвинуть пробоину\n"
            "• ПКМ / Delete — удалить пробоину\n"
            "• Ctrl+ЛКМ — переставить ТП"
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#495057; font-size:11px; padding:4px;")
        left_lay.addWidget(hint)
        left_lay.addStretch(1)

        # Центр: интерактивный холст мишени
        self.canvas = TargetCanvas()
        self.canvas.holeAdded.connect(self.on_hole_added)
        self.canvas.holeRemoved.connect(self.on_hole_removed)
        self.canvas.holesMoved.connect(self.recalculate)
        self.canvas.aimPointSet.connect(self.on_aim_set)

        # Правая панель: результаты расчёта
        self.result_view = QTextBrowser()
        self.result_view.setMinimumWidth(340)

        splitter.addWidget(left)
        splitter.addWidget(self.canvas)
        splitter.addWidget(self.result_view)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        splitter.setSizes([290, 660, 390])

        self.statusBar().showMessage("Прототип готов к работе. Выберите сценарий или правьте пробоины мышью.")

    def _build_menu_and_toolbar(self) -> None:
        tb = QToolBar("Панель действий", self)
        tb.setMovable(False)
        self.addToolBar(tb)

        act_open = QAction("Открыть файл…", self)
        act_open.setShortcut(QKeySequence("Ctrl+O"))
        act_open.triggered.connect(self.open_file_dialog)

        act_scan = QAction("Сканировать демо", self)
        act_scan.setShortcut(QKeySequence("F5"))
        act_scan.triggered.connect(self.scan_demo)

        act_watch = QAction("Папка наблюдения", self)
        act_watch.triggered.connect(self.toggle_watch_folder)

        act_proto = QAction("Протокол (Ctrl+S)", self)
        act_proto.setShortcut(QKeySequence("Ctrl+S"))
        act_proto.triggered.connect(self.open_protocol_preview)

        act_journal = QAction("Журнал проверок", self)
        act_journal.triggered.connect(self.open_journal)

        act_profiles = QAction("Профили моделей", self)
        act_profiles.triggered.connect(self.open_profiles)

        act_help = QAction("Справка", self)
        act_help.setShortcut(QKeySequence("F1"))
        act_help.triggered.connect(self.open_help)

        for act in (act_open, act_scan, act_watch):
            tb.addAction(act)
        tb.addSeparator()
        for act in (act_proto, act_journal, act_profiles):
            tb.addAction(act)
        tb.addSeparator()
        tb.addAction(act_help)

        mb = self.menuBar()
        m_file = mb.addMenu("Файл")
        m_file.addAction(act_open)
        m_file.addAction(act_scan)
        m_file.addAction(act_watch)
        m_file.addSeparator()
        m_file.addAction(act_proto)
        m_file.addSeparator()
        act_exit = QAction("Выход", self)
        act_exit.triggered.connect(self.close)
        m_file.addAction(act_exit)

        m_service = mb.addMenu("Сервис")
        m_service.addAction(act_journal)
        m_service.addAction(act_profiles)

        m_help = mb.addMenu("Справка")
        m_help.addAction(act_help)

    def _refill_profiles(self) -> None:
        current_id = self.cb_profile.currentData()
        self.cb_profile.blockSignals(True)
        self.cb_profile.clear()
        for p in self.profiles.values():
            self.cb_profile.addItem(p.name, p.id)
        if current_id:
            idx = self.cb_profile.findData(current_id)
            if idx >= 0:
                self.cb_profile.setCurrentIndex(idx)
        self.cb_profile.blockSignals(False)
        self._update_profile_label()

    def current_profile(self) -> Profile:
        pid = self.cb_profile.currentData()
        return self.profiles[pid]

    def _update_profile_label(self) -> None:
        p = self.current_profile()
        self.lbl_profile_info.setText(
            f"Дальность {p.distance_m:g} м, {p.shots} выстр., "
            f"круг Ø{p.target_circle_diameter_mm:g} мм, "
            f"габарит ≤ {p.group_max_diameter_mm or '—'} мм, "
            f"допуск СТП ≤ {p.mpi_tolerance_mm or '—'} мм."
        )

    def load_demo_scenario(self, scenario_key: str) -> None:
        p = self.current_profile()
        self._update_profile_label()
        self.holes = _make_demo_holes(p, scenario_key)
        self.recalculate(reset_aim=True)
        QTimer.singleShot(0, self.canvas.fit_target)
        self.statusBar().showMessage(f"Загружен сценарий: {DEMO_SCENARIOS.get(scenario_key, scenario_key)}")

    def on_profile_changed(self) -> None:
        self._update_profile_label()
        self.load_demo_scenario(self.cb_scenario.currentData())

    def on_scenario_changed(self) -> None:
        self.load_demo_scenario(self.cb_scenario.currentData())

    def on_hole_added(self, x_mm: float, y_mm: float) -> None:
        p = self.current_profile()
        self.holes.append(Hole(x_mm, y_mm, d_mm=p.hole_d, source="manual"))
        self.recalculate()
        self.statusBar().showMessage(f"Добавлена пробоина ({x_mm:+.1f}; {y_mm:+.1f} мм)")

    def on_hole_removed(self, idx: int) -> None:
        if 0 <= idx < len(self.holes):
            self.holes.pop(idx)
            self.recalculate()
            self.statusBar().showMessage(f"Удалена пробоина № {idx + 1}")

    def on_aim_set(self, dx_mm: float, dy_mm: float) -> None:
        for h in self.holes:
            h.x_mm -= dx_mm
            h.y_mm -= dy_mm
        self.recalculate()
        self.statusBar().showMessage("Точка прицеливания перемещена; координаты и СТП пересчитаны.")

    def recalculate(self, reset_aim: bool = False) -> None:
        p = self.current_profile()
        method = self.cb_mpi.currentData()
        self.ev = evaluate(self.holes, p, mpi_method=method)
        self.canvas.render_target(p, self.holes, self.ev, reset_aim=reset_aim)
        self.result_view.setHtml(_render_result_html(self.ev, p))

    def open_file_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Открыть скан мишени (прототип)", "",
            "Изображения (*.png *.jpg *.jpeg *.bmp *.tif *.tiff)"
        )
        if not path:
            return
        self.load_demo_scenario("shift")
        self.statusBar().showMessage(f"Открыт файл «{Path(path).name}» (имитация распознавания пробоин).")

    def scan_demo(self) -> None:
        idx = (self.cb_scenario.currentIndex() + 1) % self.cb_scenario.count()
        self.cb_scenario.setCurrentIndex(idx)
        self.statusBar().showMessage("Выполнено демонстрационное сканирование (F5).")

    def toggle_watch_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Выберите папку наблюдения за сканами")
        if not folder:
            return
        if self._watch_dir:
            self._watcher.removePath(str(self._watch_dir))
        self._watch_dir = Path(folder)
        self._watcher.addPath(str(self._watch_dir))
        self.statusBar().showMessage(f"Наблюдение включено для папки: {self._watch_dir}")

    def _on_watch_changed(self, path: str) -> None:
        self.statusBar().showMessage(f"Обнаружен новый файл в папке наблюдения: {path}")
        self.load_demo_scenario("norm")

    def open_protocol_preview(self) -> ProtocolPreviewDialog:
        assert self.ev is not None
        dlg = ProtocolPreviewDialog(
            self.ev,
            self.current_profile(),
            self.ed_serial.text().strip(),
            self.ed_operator.text().strip(),
            self.canvas.grab_target_pixmap(),
            self.journal,
            self,
        )
        dlg.exec()
        return dlg

    def open_journal(self) -> JournalDialog:
        dlg = JournalDialog(self.journal, self)
        dlg.exec()
        return dlg

    def open_profiles(self) -> ProfileEditorDialog:
        dlg = ProfileEditorDialog(self.profiles, self)
        if dlg.exec():
            self.profiles = load_profiles()
            self._refill_profiles()
            self.recalculate()
        return dlg

    def open_help(self) -> None:
        HelpDialog(self).exec()

    def closeEvent(self, event) -> None:
        self.journal.close()
        super().closeEvent(event)

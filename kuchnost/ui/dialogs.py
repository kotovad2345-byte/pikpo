"""Вспомогательные окна: журнал проверок, редактор профилей, справка."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                               QPushButton, QTableWidget, QTableWidgetItem, QTextBrowser,
                               QVBoxLayout)

from ..core.profiles import Profile, user_profiles_dir
from ..io.history import Journal


class JournalDialog(QDialog):
    COLS = [("id", "№"), ("ts", "Дата и время"), ("profile", "Профиль"), ("serial", "Заводской №"),
            ("operator", "Оператор"), ("ok", "Итог"), ("n_holes", "Пробоин"),
            ("dev_abs", "Откл. СТП, мм"), ("group_d", "Габарит, мм"), ("r50", "R50, мм"),
            ("r100", "R100, мм")]

    def __init__(self, journal: Journal, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Журнал проверок")
        self.resize(1000, 560)
        self.journal = journal
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("Поиск по заводскому №:"))
        self.filter = QLineEdit()
        self.filter.textChanged.connect(self.reload)
        top.addWidget(self.filter, 1)
        exp = QPushButton("Экспорт в CSV (Excel)…")
        exp.clicked.connect(self.export)
        top.addWidget(exp)
        lay.addLayout(top)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels([c[1] for c in self.COLS])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.cellDoubleClicked.connect(self.open_report)
        lay.addWidget(self.table)
        lay.addWidget(QLabel("Двойной щелчок по строке — открыть протокол PDF."))
        self.rows = []
        self.reload()

    def reload(self):
        self.rows = self.journal.list(serial=self.filter.text().strip())
        self.table.setRowCount(len(self.rows))
        for r, row in enumerate(self.rows):
            for c, (key, _) in enumerate(self.COLS):
                v = row[key]
                if key == "ok":
                    v = "норма" if v else "НЕ НОРМА"
                elif key == "ts" and v:
                    v = str(v).replace("T", " ")
                elif isinstance(v, float):
                    v = f"{v:.1f}"
                elif v is None:
                    v = ""
                it = QTableWidgetItem(str(v))
                if key == "ok":
                    it.setForeground(QBrush(QColor(27, 127, 58) if row["ok"] else QColor(179, 38, 30)))
                self.table.setItem(r, c, it)

    def open_report(self, r, _c):
        p = self.rows[r].get("report_path")
        if p and Path(p).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(p))
        else:
            QMessageBox.information(self, "Журнал", "Для этой записи протокол не сохранялся.")

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт журнала", "журнал_проверок.csv", "CSV (*.csv)")
        if path:
            self.journal.export_csv(Path(path))
            QMessageBox.information(self, "Журнал", f"Сохранено: {path}")


class ProfileEditorDialog(QDialog):
    """Редактор профилей в виде JSON с проверкой. Изменённый профиль
    сохраняется в папку пользователя и заменяет встроенный с тем же id."""

    def __init__(self, profiles: dict[str, Profile], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Профили моделей")
        self.resize(820, 700)
        self.profiles = profiles
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("Профиль:"))
        self.combo = QComboBox()
        for p in profiles.values():
            self.combo.addItem(p.name, p.id)
        self.combo.currentIndexChanged.connect(self.load_current)
        top.addWidget(self.combo, 1)
        new = QPushButton("Новый на основе выбранного")
        new.clicked.connect(self.make_copy)
        top.addWidget(new)
        folder = QPushButton("Папка профилей")
        folder.clicked.connect(lambda: (user_profiles_dir().mkdir(parents=True, exist_ok=True),
                                        QDesktopServices.openUrl(QUrl.fromLocalFile(str(user_profiles_dir())))))
        top.addWidget(folder)
        lay.addLayout(top)
        self.edit = QPlainTextEdit()
        f = QFont("Monospace")
        f.setStyleHint(QFont.StyleHint.TypeWriter)
        self.edit.setFont(f)
        lay.addWidget(self.edit)
        lay.addWidget(QLabel(
            "Поля: distance_m — дальность; shots — выстрелов; target.circle_diameter_mm — Ø чёрного круга; "
            "target.aim_point — circle_bottom | circle_center; control_point_mm — КТ относительно ТП [X, Y];\n"
            "mpi.method — mean | axes; mpi.tolerance_mm — допуск СТП; mpi.tolerance_mode — radial | per_axis; "
            "group.max_diameter_mm — габарит; group.measure_by — centers | edges;\n"
            "passport.r50_max_mm / r100_max_mm — паспортная кучность; null — проверка выключена."))
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Close)
        bb.accepted.connect(self.save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.changed = False
        self.load_current()

    def load_current(self):
        pid = self.combo.currentData()
        if pid in self.profiles:
            self.edit.setPlainText(json.dumps(self.profiles[pid].to_dict(), ensure_ascii=False, indent=2))

    def make_copy(self):
        try:
            d = json.loads(self.edit.toPlainText())
        except Exception as e:
            QMessageBox.warning(self, "Профиль", f"Ошибка JSON: {e}")
            return
        d["id"] = d["id"] + "_copy"
        d["name"] = d["name"] + " (копия)"
        self.edit.setPlainText(json.dumps(d, ensure_ascii=False, indent=2))

    def save(self):
        try:
            d = json.loads(self.edit.toPlainText())
            p = Profile.from_dict(d)
        except Exception as e:
            QMessageBox.warning(self, "Профиль", f"Профиль не сохранён — ошибка: {e}")
            return
        path = user_profiles_dir() / f"{p.id}.json"
        p.save(path)
        p.path = path
        self.profiles[p.id] = p
        if self.combo.findData(p.id) < 0:
            self.combo.addItem(p.name, p.id)
        self.changed = True
        QMessageBox.information(self, "Профиль", f"Сохранено: {path}")


HELP_HTML = """
<h2>Как пользоваться</h2>
<ol>
<li>Положите на стекло сканера лист <b>цветной подложки</b> (по умолчанию — зелёной), сверху — мишень
лицевой стороной вниз, верхом мишени к верхнему краю стекла.</li>
<li>Выберите профиль модели (ПМ, ПЯ, ПЛК, МПЛ, МР), введите заводской номер изделия.</li>
<li>Нажмите <b>«Сканировать» (F5)</b> или откройте готовый скан (Ctrl+O). Можно включить
<b>папку наблюдения</b> — тогда программа сама откроет новый файл, сохранённый программой сканера.</li>
<li>Проверьте отметки пробоин. Если пробоины слились или не найдены:
<ul>
<li>щелчок по пустому месту — добавить пробоину;</li>
<li>перетаскивание отметки — уточнить положение;</li>
<li>правая кнопка по отметке или Delete — удалить;</li>
<li>Ctrl + щелчок — задать точку прицеливания вручную;</li>
<li><b>«Удалить все пробоины»</b> (Ctrl+Shift+Delete) — убрать все отметки и закрасить пробоины
на изображении, чтобы разметить мишень вручную с чистого листа; <b>«Вернуть исходный скан»</b> (Ctrl+R) — отменить;</li>
<li>колесо — масштаб, средняя кнопка или пробел + мышь — перемещение, F — показать целиком.</li>
</ul></li>
<li>Результат пересчитывается сразу. Сохраните протокол (Ctrl+S) — запись попадёт в журнал.</li>
</ol>
<h3>Обозначения</h3>
<p><span style="color:#0066e6">КТ</span> — контрольная точка, <span style="color:#0066e6">ТП</span> — точка
прицеливания, пунктир вокруг КТ — допуск СТП; <span style="color:#e60000">СТП</span> — средняя точка
попадания; <span style="color:#d4a800">жёлтый круг</span> — габарит (наименьший круг, вмещающий пробоины);
оранжевые отметки — найденные пробоины, красно-оранжевые — полученные разделением слившегося пятна,
лиловые — добавленные вручную, серые — исключённая «оторвавшаяся» пробоина.</p>
"""


class HelpDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Справка")
        self.resize(720, 620)
        lay = QVBoxLayout(self)
        tb = QTextBrowser()
        tb.setHtml(HELP_HTML)
        lay.addWidget(tb)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

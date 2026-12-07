"""Экранные формы: предпросмотр протокола, журнал проверок, редактор профилей, справка."""

from __future__ import annotations

import base64
import datetime as dt
import json
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPixmap
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMessageBox, QPlainTextEdit, QPushButton,
                               QTableWidget, QTableWidgetItem, QTextBrowser,
                               QVBoxLayout)

from .calculator import MPI_METHOD_NAMES
from .journal import Journal
from .models import Evaluation, Profile
from .profiles import USER_PROFILES_DIR, save_user_profile


def _pixmap_to_data_uri(pix: QPixmap) -> str:
    if pix.isNull():
        return ""
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    pix.save(buf, "PNG")
    b64 = base64.b64encode(bytes(buf.data())).decode("ascii")
    return f"data:image/png;base64,{b64}"


def build_protocol_html(ev: Evaluation, profile: Profile, serial: str,
                        operator: str, target_pix: QPixmap,
                        when: dt.datetime | None = None) -> str:
    """Сформировать HTML-содержимое протокола проверки боя."""
    when = when or dt.datetime.now()
    img_uri = _pixmap_to_data_uri(target_pix)
    verdict_bg = "#ebfbee" if ev.ok else "#fff5f5"
    verdict_fg = "#2b8a3e" if ev.ok else "#c92a2a"
    verdict_txt = "НОРМА (годен)" if ev.ok else "НЕ НОРМА (требуется регулировка / доработка)"

    rows = ""
    if ev.group:
        g = ev.group
        metrics = [
            ("СТП (X; Y) от ТП, мм", f"{ev.mpi[0]:+.1f}; {ev.mpi[1]:+.1f}"),
            ("Отклонение СТП от КТ (dX; dY), мм", f"{ev.deviation[0]:+.1f}; {ev.deviation[1]:+.1f}"),
            ("Модуль отклонения СТП, мм", f"{ev.deviation_abs:.1f}"),
            ("Габарит кучности, мм", f"{g.enclosing_diameter:.1f}"),
            ("Наибольший разброс ES, мм", f"{g.extreme_spread:.1f}"),
            ("Радиусы R50 / R100, мм", f"{g.r50:.1f} / {g.r100:.1f}"),
            ("Средний радиус / σ, мм", f"{g.mean_radius:.1f} / {g.sigma:.1f}"),
            ("Срединные отклонения Вв / Вб, мм", f"{g.e_v:.1f} / {g.e_h:.1f}"),
        ]
        for k, v in metrics:
            rows += f"<tr><td>{k}</td><td><b>{v}</b></td></tr>"

    checks_html = "".join(
        f"<li><b>{c.name}:</b> {c.value:.1f} {c.unit} (норма ≤ {c.limit:.1f} {c.unit}) — "
        f"<span style='color:{'#2b8a3e' if c.ok else '#c92a2a'}'>"
        f"{'выполнено' if c.ok else 'превышение'}</span></li>"
        for c in ev.checks
    )
    corr_html = "".join(f"<li>{c}</li>" for c in ev.corrections) or "<li>Поправка не требуется.</li>"

    return f"""
    <html><body style="font-family: Segoe UI, Arial, sans-serif; color:#212529;">
    <h2 style="margin-bottom:4px;">Протокол проверки боя (СТП и кучность)</h2>
    <p style="color:#495057; margin-top:0;">АО «Ижевский механический завод» — АРМ контролёра ОТК</p>
    <table border="1" cellspacing="0" cellpadding="5" style="border-collapse:collapse; width:100%; border-color:#dee2e6;">
      <tr><td><b>Модель / профиль</b></td><td>{profile.name}</td></tr>
      <tr><td><b>Заводской номер</b></td><td>{serial or 'не указан'}</td></tr>
      <tr><td><b>Дата и время</b></td><td>{when.strftime('%d.%m.%Y %H:%M')}</td></tr>
      <tr><td><b>Контролёр / оператор</b></td><td>{operator or 'не указан'}</td></tr>
      <tr><td><b>Дальность / метод СТП</b></td><td>{ev.distance_m:g} м, {MPI_METHOD_NAMES.get(profile.mpi_method, profile.mpi_method)}</td></tr>
    </table>
    <div style="margin:10px 0; padding:8px 12px; background:{verdict_bg}; border-left:4px solid {verdict_fg};">
      <b style="color:{verdict_fg}; font-size:14px;">Вердикт: {verdict_txt}</b>
    </div>
    <table width="100%" cellspacing="0" cellpadding="6">
      <tr>
        <td width="52%" valign="top">
          {"<img src='" + img_uri + "' width='330'/>" if img_uri else ""}
        </td>
        <td width="48%" valign="top">
          <b>Показатели расчёта:</b>
          <table border="1" cellspacing="0" cellpadding="4" style="border-collapse:collapse; width:100%; border-color:#dee2e6; font-size:12px;">
            {rows}
          </table>
        </td>
      </tr>
    </table>
    <p><b>Проверки по нормативу:</b></p><ul>{checks_html}</ul>
    <p><b>Рекомендации по приведению к нормальному бою:</b></p><ul>{corr_html}</ul>
    </body></html>
    """


class ProtocolPreviewDialog(QDialog):
    """Экран предпросмотра и сохранения протокола проверки."""

    def __init__(self, ev: Evaluation, profile: Profile, serial: str,
                 operator: str, target_pix: QPixmap, journal: Journal, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Предпросмотр протокола проверки")
        self.resize(860, 720)
        self.ev = ev
        self.profile = profile
        self.serial = serial
        self.operator = operator
        self.journal = journal
        self.saved_record_id: int | None = None

        self.html = build_protocol_html(ev, profile, serial, operator, target_pix)

        lay = QVBoxLayout(self)
        self.browser = QTextBrowser()
        self.browser.setHtml(self.html)
        lay.addWidget(self.browser)

        btns = QHBoxLayout()
        self.btn_save = QPushButton("Сохранить в журнал и файл протокола…")
        self.btn_save.clicked.connect(self.save_protocol)
        btns.addWidget(self.btn_save)
        btns.addStretch(1)
        close_btn = QPushButton("Закрыть")
        close_btn.clicked.connect(self.accept)
        btns.addWidget(close_btn)
        lay.addLayout(btns)

    def save_protocol(self) -> None:
        default_name = f"Протокол_{self.profile.weapon}_{self.serial or 'бн'}.html".replace(" ", "_")
        path, _ = QFileDialog.getSaveFileName(
            self, "Сохранить протокол", default_name, "HTML-протокол (*.html)"
        )
        if not path:
            return
        Path(path).write_text(self.html, encoding="utf-8")
        self.saved_record_id = self.journal.add(
            self.ev, serial=self.serial, operator=self.operator, report_path=path
        )
        QMessageBox.information(
            self, "Протокол сохранён",
            f"Протокол записан в файл:\n{path}\n\nЗапись добавлена в журнал (№ {self.saved_record_id})."
        )
        self.accept()


class JournalDialog(QDialog):
    """Экран журнала проверок из SQLite с поиском по заводскому номеру."""

    COLS = [
        ("id", "№"), ("ts", "Дата и время"), ("profile", "Профиль"),
        ("serial", "Заводской №"), ("operator", "Оператор"), ("ok", "Итог"),
        ("n_holes", "Пробоин"), ("dev_abs", "Откл. СТП, мм"),
        ("group_d", "Габарит, мм"), ("r50", "R50, мм"), ("r100", "R100, мм"),
    ]

    def __init__(self, journal: Journal, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Журнал проверок (SQLite)")
        self.resize(980, 520)
        self.journal = journal

        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("Поиск по заводскому №:"))
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("например, АБ 4021")
        self.filter_edit.textChanged.connect(self.reload)
        top.addWidget(self.filter_edit, 1)

        btn_export = QPushButton("Экспорт в CSV (Excel)…")
        btn_export.clicked.connect(self.export_csv)
        top.addWidget(btn_export)
        lay.addLayout(top)

        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels([c[1] for c in self.COLS])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        lay.addWidget(self.table)

        bottom = QHBoxLayout()
        bottom.addWidget(QLabel("Хранилище: SQLite (journal.sqlite). Всего отображено записей:"))
        self.lbl_count = QLabel("0")
        bottom.addWidget(self.lbl_count)
        bottom.addStretch(1)
        close_btn = QPushButton("Закрыть")
        close_btn.clicked.connect(self.accept)
        bottom.addWidget(close_btn)
        lay.addLayout(bottom)

        self.reload()

    def reload(self) -> None:
        rows = self.journal.list(serial=self.filter_edit.text().strip())
        self.table.setRowCount(len(rows))
        self.lbl_count.setText(str(len(rows)))
        for r, row in enumerate(rows):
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
                item = QTableWidgetItem(str(v))
                if key == "ok":
                    col = QColor(27, 127, 58) if row["ok"] else QColor(179, 38, 30)
                    item.setForeground(QBrush(col))
                self.table.setItem(r, c, item)

    def export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Экспорт журнала", "журнал_проверок.csv", "CSV (*.csv)"
        )
        if path:
            self.journal.export_csv(Path(path))
            QMessageBox.information(self, "Экспорт завершён", f"Файл сохранён:\n{path}")


class ProfileEditorDialog(QDialog):
    """Экран просмотра и редактирования профилей моделей в формате JSON."""

    def __init__(self, profiles: dict[str, Profile], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Профили моделей оружия (JSON)")
        self.resize(800, 640)
        self.profiles = profiles

        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("Профиль:"))
        self.combo = QComboBox()
        for p in self.profiles.values():
            self.combo.addItem(p.name, p.id)
        self.combo.currentIndexChanged.connect(self.load_current)
        top.addWidget(self.combo, 1)

        btn_copy = QPushButton("Новый на основе выбранного")
        btn_copy.clicked.connect(self.make_copy)
        top.addWidget(btn_copy)
        lay.addLayout(top)

        self.edit = QPlainTextEdit()
        font = QFont("Consolas", 10)
        font.setStyleHint(QFont.StyleHint.Monospace)
        self.edit.setFont(font)
        lay.addWidget(self.edit)

        hint = QLabel(
            f"Пользовательские профили сохраняются в: {USER_PROFILES_DIR} "
            "и переопределяют встроенные профили с тем же id (FR-13)."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#495057;")
        lay.addWidget(hint)

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Close)
        bb.button(QDialogButtonBox.StandardButton.Save).setText("Сохранить профиль")
        bb.button(QDialogButtonBox.StandardButton.Close).setText("Закрыть")
        bb.accepted.connect(self.save_profile)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

        self.load_current()

    def load_current(self) -> None:
        pid = self.combo.currentData()
        if pid in self.profiles:
            self.edit.setPlainText(
                json.dumps(self.profiles[pid].to_dict(), ensure_ascii=False, indent=2)
            )

    def make_copy(self) -> None:
        try:
            d = json.loads(self.edit.toPlainText())
        except Exception as exc:
            QMessageBox.warning(self, "Ошибка JSON", str(exc))
            return
        d["id"] = d.get("id", "custom") + "_custom"
        d["name"] = d.get("name", "Новый профиль") + " (копия)"
        self.edit.setPlainText(json.dumps(d, ensure_ascii=False, indent=2))

    def save_profile(self) -> None:
        try:
            d = json.loads(self.edit.toPlainText())
            prof = Profile.from_dict(d)
        except Exception as exc:
            QMessageBox.warning(self, "Ошибка в JSON", f"Проверьте поля профиля:\n{exc}")
            return
        out = save_user_profile(prof)
        self.profiles[prof.id] = prof
        QMessageBox.information(self, "Профиль сохранён", f"Сохранено в:\n{out}")
        self.accept()


class HelpDialog(QDialog):
    """Экран краткой справки для контролёра ОТК."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Справка — прототип «Кучность»")
        self.resize(620, 460)
        lay = QVBoxLayout(self)
        tb = QTextBrowser()
        tb.setHtml("""
        <h3>Работа с интерактивным прототипом «Кучность»</h3>
        <ol>
          <li>Выберите <b>профиль модели</b> (ПМ, ПЯ, ПЛК, МПЛ, МР) и введите <b>заводской номер</b>.</li>
          <li>Загрузите тестовый скан через <b>«Сканировать демо (F5)»</b>, <b>«Открыть файл… (Ctrl+O)»</b> или выберите готовый сценарий («Норма», «Отклонение СТП», «Правило 3 из 4»).</li>
          <li>При необходимости скорректируйте пробоины на мишени вручную:
            <ul>
              <li><b>ЛКМ по пустому месту</b> — добавить пробоину;</li>
              <li><b>перетаскивание</b> — сдвинуть пробоину;</li>
              <li><b>ПКМ по пробоине</b> или <b>Delete</b> — удалить;</li>
              <li><b>Ctrl + ЛКМ</b> — переставить точку прицеливания (ТП);</li>
              <li><b>колесо мыши</b> — приблизить / отдалить мишень.</li>
            </ul>
          </li>
          <li>Нажмите <b>«Протокол и сохранение (Ctrl+S)»</b> для предпросмотра протокола и записи в SQLite-журнал.</li>
          <li>Через панель инструментов доступны <b>«Журнал проверок»</b> (поиск и экспорт CSV) и <b>«Профили моделей»</b> (JSON-редактор).</li>
        </ol>
        """)
        lay.addWidget(tb)
        btn = QPushButton("Закрыть")
        btn.clicked.connect(self.accept)
        lay.addWidget(btn, alignment=Qt.AlignmentFlag.AlignRight)

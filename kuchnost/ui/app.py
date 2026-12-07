"""Запуск графического интерфейса."""

from __future__ import annotations

import sys


def run() -> int:
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        print("Не установлен PySide6. Установите зависимости: pip install -r requirements.txt",
              file=sys.stderr)
        return 1
    from PySide6.QtGui import QFont
    from .main_window import MainWindow

    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Кучность")
    app.setOrganizationName("Kuchnost")
    app.setStyle("Fusion")
    f = QFont()
    f.setPointSize(10)
    app.setFont(f)
    w = MainWindow()
    w.show()
    return app.exec()

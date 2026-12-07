"""Точка входа интерактивного прототипа «Кучность» (ЛР 2)."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from prototype_app.main_window import MainWindow


def main() -> int:
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

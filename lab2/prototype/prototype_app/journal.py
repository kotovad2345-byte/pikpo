"""Локальный журнал проверок на базе SQLite."""

from __future__ import annotations

import csv
import datetime as dt
import json
import sqlite3
from pathlib import Path
from typing import Optional

from .models import Evaluation

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "journal.sqlite"

SCHEMA = """
CREATE TABLE IF NOT EXISTS checks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    profile_id  TEXT NOT NULL,
    profile     TEXT NOT NULL,
    serial      TEXT,
    operator    TEXT,
    ok          INTEGER NOT NULL,
    n_holes     INTEGER,
    mpi_x       REAL,
    mpi_y       REAL,
    dev_abs     REAL,
    group_d     REAL,
    r50         REAL,
    r100        REAL,
    report_path TEXT,
    data        TEXT
);
CREATE INDEX IF NOT EXISTS ix_checks_serial ON checks(serial);
"""


class Journal:
    """Интерфейс доступа к журналу проверок в SQLite."""

    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path or DEFAULT_DB_PATH)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.path))
        self.db.executescript(SCHEMA)
        self._seed_if_empty()

    def _seed_if_empty(self) -> None:
        count = self.db.execute("SELECT COUNT(*) FROM checks").fetchone()[0]
        if count > 0:
            return
        demo_rows = [
            ("2026-12-01T09:15:00", "pm_boy", "ПМ — проверка боя", "АБ 4021", "Иванов И. И.", 1, 4, 12.0, 134.0, 15.0, 96.4, 34.2, 51.0),
            ("2026-12-01T10:42:00", "pm_boy", "ПМ — проверка боя", "АБ 4022", "Иванов И. И.", 0, 4, -64.0, 148.0, 68.0, 108.5, 41.0, 60.2),
            ("2026-12-02T11:20:00", "pya_boy", "ПЯ (6П35) / МР-443 «Грач» — проверка боя", "ГР 0184", "Петров П. С.", 1, 4, 18.0, -24.0, 30.0, 121.0, 45.8, 66.5),
            ("2026-12-02T14:05:00", "plk_boy", "ПЛК — проверка боя", "ЛБ 7710", "Петров П. С.", 1, 4, -22.0, 16.0, 27.2, 88.0, 31.5, 47.4),
            ("2026-12-03T08:50:00", "mr_boy", "МР (МР-443, МР-446) — проверка боя", "МР 5539", "Сидоров А. В.", 0, 4, 48.0, -68.0, 83.2, 162.4, 59.0, 88.1),
        ]
        self.db.executemany(
            "INSERT INTO checks (ts, profile_id, profile, serial, operator, ok, n_holes,"
            " mpi_x, mpi_y, dev_abs, group_d, r50, r100, report_path, data)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [(*row, "", "{}") for row in demo_rows],
        )
        self.db.commit()

    def add(self, ev: Evaluation, *, serial: str = "", operator: str = "",
            report_path: str = "") -> int:
        g = ev.group
        cur = self.db.execute(
            "INSERT INTO checks (ts, profile_id, profile, serial, operator, ok, n_holes,"
            " mpi_x, mpi_y, dev_abs, group_d, r50, r100, report_path, data)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                dt.datetime.now().isoformat(timespec="seconds"),
                ev.profile_id,
                ev.profile_name,
                serial,
                operator,
                int(ev.ok),
                len(ev.holes),
                ev.mpi[0],
                ev.mpi[1],
                ev.deviation_abs,
                g.enclosing_diameter if g else None,
                g.r50 if g else None,
                g.r100 if g else None,
                report_path,
                json.dumps(ev.to_dict(), ensure_ascii=False, default=str),
            ),
        )
        self.db.commit()
        return int(cur.lastrowid)

    def list(self, limit: int = 500, serial: str = "") -> list[dict]:
        q = (
            "SELECT id, ts, profile_id, profile, serial, operator, ok, n_holes,"
            " mpi_x, mpi_y, dev_abs, group_d, r50, r100, report_path FROM checks"
        )
        args: tuple = ()
        if serial:
            q += " WHERE serial LIKE ?"
            args = (f"%{serial}%",)
        q += " ORDER BY id DESC LIMIT ?"
        args += (limit,)
        cols = [
            "id", "ts", "profile_id", "profile", "serial", "operator", "ok",
            "n_holes", "mpi_x", "mpi_y", "dev_abs", "group_d", "r50", "r100", "report_path",
        ]
        return [dict(zip(cols, r)) for r in self.db.execute(q, args)]

    def export_csv(self, path: Path) -> Path:
        rows = self.list(limit=10 ** 6)
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow([
                "№", "Дата", "Профиль", "Заводской №", "Оператор", "Итог",
                "Пробоин", "СТП X, мм", "СТП Y, мм", "Откл. СТП, мм",
                "Габарит, мм", "R50, мм", "R100, мм",
            ])
            for r in rows:
                w.writerow([
                    r["id"], r["ts"], r["profile"], r["serial"], r["operator"],
                    "норма" if r["ok"] else "не норма", r["n_holes"],
                    *[
                        ("" if r[k] is None else f"{r[k]:.1f}".replace(".", ","))
                        for k in ("mpi_x", "mpi_y", "dev_abs", "group_d", "r50", "r100")
                    ],
                ])
        return Path(path)

    def close(self) -> None:
        self.db.close()

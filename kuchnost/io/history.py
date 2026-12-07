"""Журнал проверок (SQLite)."""

from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Optional

from ..core.models import Evaluation


def default_db_path() -> Path:
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("APPDATA", Path.home()))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "Kuchnost" / "journal.sqlite"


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
    mpi_x       REAL, mpi_y REAL,
    dev_abs     REAL,
    group_d     REAL,
    r50         REAL, r100 REAL,
    image_path  TEXT,
    report_path TEXT,
    data        TEXT
);
CREATE INDEX IF NOT EXISTS ix_checks_serial ON checks(serial);
"""


class Journal:
    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path or default_db_path())
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.path))
        self.db.executescript(SCHEMA)

    def add(self, ev: Evaluation, *, serial: str = "", operator: str = "",
            image_path: str = "", report_path: str = "") -> int:
        g = ev.group
        cur = self.db.execute(
            "INSERT INTO checks (ts, profile_id, profile, serial, operator, ok, n_holes, mpi_x, mpi_y,"
            " dev_abs, group_d, r50, r100, image_path, report_path, data)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (dt.datetime.now().isoformat(timespec="seconds"), ev.profile_id, ev.profile_name,
             serial, operator, int(ev.ok), len(ev.holes), ev.mpi[0], ev.mpi[1], ev.deviation_abs,
             g.enclosing_diameter if g else None, g.r50 if g else None, g.r100 if g else None,
             image_path, report_path, json.dumps(ev.to_dict(), ensure_ascii=False, default=str)))
        self.db.commit()
        return int(cur.lastrowid)

    def list(self, limit: int = 500, serial: str = "") -> list[dict]:
        q = ("SELECT id, ts, profile, serial, operator, ok, n_holes, mpi_x, mpi_y, dev_abs, group_d,"
             " r50, r100, report_path FROM checks")
        args: tuple = ()
        if serial:
            q += " WHERE serial LIKE ?"
            args = (f"%{serial}%",)
        q += " ORDER BY id DESC LIMIT ?"
        args += (limit,)
        cols = ["id", "ts", "profile", "serial", "operator", "ok", "n_holes", "mpi_x", "mpi_y",
                "dev_abs", "group_d", "r50", "r100", "report_path"]
        return [dict(zip(cols, r)) for r in self.db.execute(q, args)]

    def export_csv(self, path: Path) -> Path:
        import csv
        rows = self.list(limit=10 ** 9)
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(["№", "Дата", "Профиль", "Заводской №", "Оператор", "Итог", "Пробоин",
                        "СТП X, мм", "СТП Y, мм", "Откл. СТП, мм", "Габарит, мм", "R50, мм", "R100, мм"])
            for r in rows:
                w.writerow([r["id"], r["ts"], r["profile"], r["serial"], r["operator"],
                            "норма" if r["ok"] else "не норма", r["n_holes"],
                            *[("" if r[k] is None else f"{r[k]:.1f}".replace(".", ","))
                              for k in ("mpi_x", "mpi_y", "dev_abs", "group_d", "r50", "r100")]])
        return Path(path)

    def close(self):
        self.db.close()

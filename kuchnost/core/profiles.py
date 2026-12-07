"""Профили моделей оружия.

Профиль — JSON-файл, который описывает, КАК проверять конкретный пистолет:
дальность, мишень, число выстрелов, способ определения СТП, допуски,
правила поправок. Код программы от профиля не зависит: чтобы добавить
новую модель, достаточно положить новый JSON в папку profiles.

Встроенные профили лежат в пакете (kuchnost/profiles), пользовательские —
в папке пользователя (см. user_profiles_dir()). Пользовательский профиль
с тем же id заменяет встроенный.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

BUILTIN_DIR = Path(__file__).resolve().parent.parent / "profiles"


def user_profiles_dir() -> Path:
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("APPDATA", Path.home()))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "Kuchnost" / "profiles"


@dataclass
class CorrectionRule:
    element: str                       # «целик», «мушка»
    step_shift_mm: Optional[float]     # на сколько мм смещается СТП при изменении на один шаг
    unit: str = "шаг"                  # «номер», «шаг», «мм»
    # что происходит со СТП, если элемент сделать выше (для вертикали)
    # или сдвинуть вправо (для горизонтали): "up"/"down" или "right"/"left"
    increase_moves_mpi: str = "up"
    note: str = ""


@dataclass
class Profile:
    id: str
    name: str
    weapon: str
    mode: str = "boy"                   # boy — проверка боя; passport — паспортная кучность
    caliber_mm: float = 9.0
    hole_diameter_mm: Optional[float] = None
    distance_m: float = 25.0
    shots: int = 4
    target_circle_diameter_mm: float = 250.0
    aim_point: str = "circle_bottom"    # circle_bottom | circle_center
    control_point_mm: tuple[float, float] = (0.0, 0.0)   # КТ относительно ТП
    mpi_method: str = "mean"            # mean | axes
    allow_drop_one: bool = True
    # пробоина признаётся «оторвавшейся», только если удалена от СТП остальных
    # больше чем на эту величину (None — критерий не применяется)
    outlier_min_distance_mm: Optional[float] = None
    group_max_diameter_mm: Optional[float] = None
    group_measure_by: str = "centers"   # centers | edges
    mpi_tolerance_mm: Optional[float] = None
    mpi_tolerance_mode: str = "radial"  # radial | per_axis
    r50_max_mm: Optional[float] = None
    r100_max_mm: Optional[float] = None
    vertical: Optional[CorrectionRule] = None
    horizontal: Optional[CorrectionRule] = None
    sources: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    description: str = ""
    path: Optional[Path] = None

    @property
    def hole_d(self) -> float:
        return self.hole_diameter_mm or self.caliber_mm

    # -- сериализация -----------------------------------------------------
    @classmethod
    def from_dict(cls, d: dict, path: Optional[Path] = None) -> "Profile":
        t = d.get("target", {})
        g = d.get("group", {}) or {}
        mp = d.get("mpi", {}) or {}
        pp = d.get("passport", {}) or {}
        corr = d.get("corrections", {}) or {}

        def rule(x):
            return CorrectionRule(**x) if x else None

        return cls(
            id=d["id"],
            name=d["name"],
            weapon=d.get("weapon", d["name"]),
            mode=d.get("mode", "boy"),
            caliber_mm=float(d.get("caliber_mm", 9.0)),
            hole_diameter_mm=d.get("hole_diameter_mm"),
            distance_m=float(d.get("distance_m", 25)),
            shots=int(d.get("shots", 4)),
            target_circle_diameter_mm=float(t.get("circle_diameter_mm", 250)),
            aim_point=t.get("aim_point", "circle_bottom"),
            control_point_mm=tuple(d.get("control_point_mm", [0, 0])),
            mpi_method=mp.get("method", "mean"),
            mpi_tolerance_mm=mp.get("tolerance_mm"),
            mpi_tolerance_mode=mp.get("tolerance_mode", "radial"),
            allow_drop_one=bool(d.get("allow_drop_one", True)),
            outlier_min_distance_mm=d.get("outlier_min_distance_mm"),
            group_max_diameter_mm=g.get("max_diameter_mm"),
            group_measure_by=g.get("measure_by", "centers"),
            r50_max_mm=pp.get("r50_max_mm"),
            r100_max_mm=pp.get("r100_max_mm"),
            vertical=rule(corr.get("vertical")),
            horizontal=rule(corr.get("horizontal")),
            sources=list(d.get("sources", [])),
            assumptions=list(d.get("assumptions", [])),
            description=d.get("description", ""),
            path=path,
        )

    def to_dict(self) -> dict:
        def rule(r: Optional[CorrectionRule]):
            if r is None:
                return None
            return {"element": r.element, "step_shift_mm": r.step_shift_mm, "unit": r.unit,
                    "increase_moves_mpi": r.increase_moves_mpi, "note": r.note}
        return {
            "id": self.id, "name": self.name, "weapon": self.weapon, "mode": self.mode,
            "description": self.description,
            "caliber_mm": self.caliber_mm, "hole_diameter_mm": self.hole_diameter_mm,
            "distance_m": self.distance_m, "shots": self.shots,
            "target": {"circle_diameter_mm": self.target_circle_diameter_mm,
                       "aim_point": self.aim_point},
            "control_point_mm": list(self.control_point_mm),
            "mpi": {"method": self.mpi_method, "tolerance_mm": self.mpi_tolerance_mm,
                    "tolerance_mode": self.mpi_tolerance_mode},
            "allow_drop_one": self.allow_drop_one,
            "outlier_min_distance_mm": self.outlier_min_distance_mm,
            "group": {"max_diameter_mm": self.group_max_diameter_mm,
                      "measure_by": self.group_measure_by},
            "passport": {"r50_max_mm": self.r50_max_mm, "r100_max_mm": self.r100_max_mm},
            "corrections": {"vertical": rule(self.vertical), "horizontal": rule(self.horizontal)},
            "sources": self.sources, "assumptions": self.assumptions,
        }

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")


def load_profile(path: Path) -> Profile:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return Profile.from_dict(data, Path(path))


def load_profiles(extra_dirs: Optional[list[Path]] = None) -> dict[str, Profile]:
    """Все профили: встроенные + пользовательские (пользовательские важнее)."""
    dirs = [BUILTIN_DIR, user_profiles_dir()] + list(extra_dirs or [])
    result: dict[str, Profile] = {}
    for d in dirs:
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.json")):
            try:
                p = load_profile(f)
                result[p.id] = p
            except Exception as e:  # битый профиль не должен ронять программу
                print(f"[профили] пропущен {f.name}: {e}", file=sys.stderr)
    return result

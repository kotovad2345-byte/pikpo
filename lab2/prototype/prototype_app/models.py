"""Модели данных прототипа системы «Кучность».

Система координат мишени: миллиметры, начало — точка прицеливания (ТП),
ось X вправо, ось Y вверх.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class Hole:
    """Пробоина на мишени."""
    x_mm: float
    y_mm: float
    d_mm: float = 9.0
    source: str = "auto"  # auto | manual

    @property
    def xy(self) -> tuple[float, float]:
        return (self.x_mm, self.y_mm)


@dataclass
class Check:
    """Одна проверка показателя по нормативу профиля."""
    name: str
    value: float
    limit: float
    ok: bool
    unit: str = "мм"
    note: str = ""


@dataclass
class GroupStats:
    """Показатели кучности серии выстрелов (в мм)."""
    n: int
    enclosing_center: tuple[float, float]
    enclosing_diameter: float
    extreme_spread: float
    r50: float
    r100: float
    mean_radius: float
    sigma: float
    e_v: float
    e_h: float


@dataclass
class Evaluation:
    """Результат расчёта и оценки серии выстрелов."""
    profile_id: str
    profile_name: str
    holes: list[Hole]
    used: list[int]
    dropped: Optional[int]
    mpi: tuple[float, float]
    mpi_mean: tuple[float, float]
    mpi_axes: tuple[float, float]
    control_point: tuple[float, float]
    deviation: tuple[float, float]
    deviation_abs: float
    group: Optional[GroupStats]
    checks: list[Check] = field(default_factory=list)
    corrections: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    ok: bool = False
    distance_m: float = 25.0
    scale_factor: float = 1.0
    calc_time_ms: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CorrectionRule:
    """Правило поправки прицельных приспособлений."""
    element: str
    step_shift_mm: Optional[float]
    unit: str = "шаг"
    increase_moves_mpi: str = "up"
    note: str = ""


@dataclass
class Profile:
    """Профиль модели оружия с параметрами мишени и нормативами."""
    id: str
    name: str
    weapon: str
    mode: str = "boy"
    caliber_mm: float = 9.0
    hole_diameter_mm: Optional[float] = None
    distance_m: float = 25.0
    shots: int = 4
    target_circle_diameter_mm: float = 250.0
    aim_point: str = "circle_bottom"
    control_point_mm: tuple[float, float] = (0.0, 0.0)
    mpi_method: str = "mean"
    allow_drop_one: bool = True
    outlier_min_distance_mm: Optional[float] = None
    group_max_diameter_mm: Optional[float] = None
    group_measure_by: str = "centers"
    mpi_tolerance_mm: Optional[float] = None
    mpi_tolerance_mode: str = "radial"
    r50_max_mm: Optional[float] = None
    r100_max_mm: Optional[float] = None
    vertical: Optional[CorrectionRule] = None
    horizontal: Optional[CorrectionRule] = None
    description: str = ""
    path: Optional[Path] = None

    @property
    def hole_d(self) -> float:
        return self.hole_diameter_mm or self.caliber_mm

    @classmethod
    def from_dict(cls, d: dict, path: Optional[Path] = None) -> "Profile":
        t = d.get("target", {}) or {}
        g = d.get("group", {}) or {}
        mp = d.get("mpi", {}) or {}
        pp = d.get("passport", {}) or {}
        corr = d.get("corrections", {}) or {}

        def rule(x: Optional[dict]) -> Optional[CorrectionRule]:
            return CorrectionRule(**x) if x else None

        cp = d.get("control_point_mm", [0, 0])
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
            control_point_mm=(float(cp[0]), float(cp[1])),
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
            description=d.get("description", ""),
            path=path,
        )

    def to_dict(self) -> dict:
        def rule_d(r: Optional[CorrectionRule]) -> Optional[dict]:
            return asdict(r) if r else None

        return {
            "id": self.id,
            "name": self.name,
            "weapon": self.weapon,
            "mode": self.mode,
            "caliber_mm": self.caliber_mm,
            "hole_diameter_mm": self.hole_diameter_mm,
            "distance_m": self.distance_m,
            "shots": self.shots,
            "target": {
                "circle_diameter_mm": self.target_circle_diameter_mm,
                "aim_point": self.aim_point,
            },
            "control_point_mm": list(self.control_point_mm),
            "mpi": {
                "method": self.mpi_method,
                "tolerance_mm": self.mpi_tolerance_mm,
                "tolerance_mode": self.mpi_tolerance_mode,
            },
            "allow_drop_one": self.allow_drop_one,
            "outlier_min_distance_mm": self.outlier_min_distance_mm,
            "group": {
                "max_diameter_mm": self.group_max_diameter_mm,
                "measure_by": self.group_measure_by,
            },
            "passport": {
                "r50_max_mm": self.r50_max_mm,
                "r100_max_mm": self.r100_max_mm,
            },
            "corrections": {
                "vertical": rule_d(self.vertical),
                "horizontal": rule_d(self.horizontal),
            },
            "description": self.description,
        }

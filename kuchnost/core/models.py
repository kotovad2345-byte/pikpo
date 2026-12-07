"""Модели данных.

Система координат мишени: миллиметры, начало — точка прицеливания (ТП),
ось X вправо, ось Y вверх (как на мишени, а не как на изображении).
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Optional


@dataclass
class Hole:
    """Пробоина на мишени."""
    x_mm: float
    y_mm: float
    d_mm: float = 9.0            # диаметр пробоины (для измерения «по краям»)
    source: str = "auto"         # auto — найдена программой, manual — добавлена оператором
    # координаты на изображении (пиксели), если пробоина найдена на скане
    px: Optional[float] = None
    py: Optional[float] = None

    @property
    def xy(self) -> tuple[float, float]:
        return (self.x_mm, self.y_mm)


@dataclass
class Check:
    """Одна проверка: что сравнивали, с чем и результат."""
    name: str
    value: float
    limit: float
    ok: bool
    unit: str = "мм"
    note: str = ""


@dataclass
class GroupStats:
    """Показатели кучности (все величины в мм)."""
    n: int
    enclosing_center: tuple[float, float]
    enclosing_diameter: float        # минимальная охватывающая окружность (по центрам или по краям)
    extreme_spread: float            # ES — наибольшее расстояние между центрами пробоин
    r50: float                       # радиус круга с центром в СТП, вмещающего 50 % пробоин
    r100: float                      # радиус круга с центром в СТП, вмещающего все пробоины
    mean_radius: float               # средний радиус от СТП
    sigma: float                     # оценка параметра кругового рассеивания
    e_v: float                       # срединное отклонение по высоте (Вв)
    e_h: float                       # срединное отклонение по боку (Вб)


@dataclass
class Evaluation:
    """Результат оценки серии выстрелов по профилю."""
    profile_id: str
    profile_name: str
    holes: list[Hole]
    used: list[int]                          # индексы пробоин, участвовавших в расчёте
    dropped: Optional[int]                   # индекс «оторвавшейся» пробоины, если исключена
    mpi: tuple[float, float]                 # СТП относительно ТП, мм
    mpi_mean: tuple[float, float]            # СТП по среднему (для сравнения методов)
    mpi_axes: tuple[float, float]            # СТП по осям рассеивания (медиана)
    control_point: tuple[float, float]       # КТ относительно ТП, мм
    deviation: tuple[float, float]           # отклонение СТП от КТ (dx — вправо, dy — вверх), мм
    deviation_abs: float                     # модуль отклонения, мм
    group: Optional[GroupStats]
    checks: list[Check] = field(default_factory=list)
    corrections: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    ok: bool = False
    distance_m: float = 25.0
    scale_factor: float = 1.0                # множитель допусков при пересчёте на другую дальность
    calc_time_ms: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)

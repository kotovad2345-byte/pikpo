"""Испытания на синтетических мишенях: точность и быстродействие.

Для каждой мишени известны истинные координаты пробоин, поэтому можно
сравнить СТП, габарит и итоговое решение программы с «эталоном».
Результаты пригодны для главы «Испытания» ВКР.
"""

from __future__ import annotations

import csv
import time
from typing import Optional

import numpy as np

from .core import Hole, evaluate, load_profiles
from .pipeline import analyze
from .vision import make_target, random_group

MANUAL_MPI_S = 28.0       # из постановки задачи: ручной расчёт СТП
MANUAL_GROUP_S = 100.0    # ручной расчёт кучности


def run_benchmark(count: int = 50, dpi: float = 150.0, out_csv: Optional[str] = None,
                  profiles: Optional[list[str]] = None, verbose: bool = True) -> dict:
    P = load_profiles()
    ids = profiles or list(P)
    rows = []
    summary = {}
    for pid in ids:
        pr = P[pid]
        n_ok = n_verdict = 0
        pos_err, mpi_err, d_err, times = [], [], [], []
        for seed in range(count):
            rng = np.random.default_rng(1000 + seed)
            sigma = rng.uniform(10, 40)
            off = rng.normal(0, 35, 2)
            center = (pr.control_point_mm[0] + off[0], pr.control_point_mm[1] + off[1])
            truth = random_group(rng, pr.shots, center, sigma)
            t = make_target(pr, truth, dpi=dpi, angle_deg=float(rng.uniform(-2, 2)),
                            shift_mm=tuple(rng.uniform(-4, 4, 2)), seed=seed)
            t0 = time.perf_counter()
            res = analyze(t.image, pr, dpi=dpi)
            dt_ms = (time.perf_counter() - t0) * 1000
            times.append(dt_ms)
            ev = res.evaluation
            ev_true = evaluate([Hole(x, y) for x, y in truth], pr)
            found = np.array([h.xy for h in ev.holes]) if ev.holes else np.zeros((0, 2))
            count_ok = len(found) == len(truth)
            n_ok += count_ok
            if len(found):
                pos_err += [float(np.min(np.hypot(*(found - p).T))) for p in np.array(truth)]
            if count_ok and ev.group and ev_true.group:
                mpi_err.append(float(np.hypot(ev.mpi[0] - ev_true.mpi[0], ev.mpi[1] - ev_true.mpi[1])))
                d_err.append(abs(ev.group.enclosing_diameter - ev_true.group.enclosing_diameter))
            n_verdict += (ev.ok == ev_true.ok)
            rows.append([pid, seed, round(sigma, 1), len(truth), len(found), int(count_ok),
                         int(ev.ok), int(ev_true.ok), round(dt_ms, 1)])
        s = {
            "profile": pr.name, "count": count,
            "count_ok_pct": 100 * n_ok / count,
            "verdict_match_pct": 100 * n_verdict / count,
            "pos_err_median_mm": float(np.median(pos_err)) if pos_err else float("nan"),
            "pos_err_p95_mm": float(np.percentile(pos_err, 95)) if pos_err else float("nan"),
            "mpi_err_max_mm": float(np.max(mpi_err)) if mpi_err else float("nan"),
            "group_err_max_mm": float(np.max(d_err)) if d_err else float("nan"),
            "time_mean_ms": float(np.mean(times)), "time_max_ms": float(np.max(times)),
        }
        summary[pid] = s
        if verbose:
            print(f"{pr.name}")
            print(f"  мишеней: {count}; число пробоин верно: {s['count_ok_pct']:.0f} %; "
                  f"решение совпало с эталоном: {s['verdict_match_pct']:.0f} %")
            print(f"  ошибка положения пробоины: медиана {s['pos_err_median_mm']:.2f} мм, "
                  f"95 % — {s['pos_err_p95_mm']:.2f} мм")
            print(f"  ошибка СТП (max): {s['mpi_err_max_mm']:.2f} мм; ошибка габарита (max): "
                  f"{s['group_err_max_mm']:.2f} мм")
            print(f"  время обработки: среднее {s['time_mean_ms']:.0f} мс, max {s['time_max_ms']:.0f} мс "
                  f"(вручную: СТП {MANUAL_MPI_S:.0f} с, кучность {MANUAL_GROUP_S:.0f} с)")
    if out_csv:
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(["profile", "seed", "sigma_mm", "shots", "found", "count_ok",
                        "verdict_program", "verdict_truth", "time_ms"])
            w.writerows(rows)
    return summary

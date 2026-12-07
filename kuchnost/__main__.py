"""Точка входа.

    python -m kuchnost                       — графический интерфейс
    python -m kuchnost analyze СКАН --profile pm_boy [--dpi 150] [--pdf протокол.pdf]
    python -m kuchnost synth --profile pm_boy --out мишень.png [--n 4 --sigma 25 --seed 1]
    python -m kuchnost bench [--count 50]    — испытания точности и быстродействия
    python -m kuchnost profiles              — список профилей
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _cmd_profiles(_):
    from .core import load_profiles
    for p in load_profiles().values():
        print(f"{p.id:14s} {p.name}")


def _cmd_analyze(a):
    from .core import load_profiles
    from .pipeline import analyze
    from .vision import load_image, render, save_image
    profiles = load_profiles()
    if a.profile not in profiles:
        sys.exit(f"Нет профиля {a.profile}. Доступны: {', '.join(profiles)}")
    pr = profiles[a.profile]
    if a.circle:
        import dataclasses
        pr = dataclasses.replace(pr, target_circle_diameter_mm=a.circle)
    img = load_image(a.image)
    res = analyze(img, pr, dpi=a.dpi, distance_m=a.distance, scale_tolerances=a.scale)
    ev = res.evaluation
    print(f"Профиль: {pr.name}")
    print(f"Пробоин: {len(ev.holes)}  (распознавание {res.detection.time_ms:.0f} мс, "
          f"всего {res.total_ms:.0f} мс)")
    for i, h in enumerate(ev.holes, 1):
        print(f"  {i:2d}: X={h.x_mm:+7.1f}  Y={h.y_mm:+7.1f} мм" + ("  (исключена)" if ev.dropped == i - 1 else ""))
    if ev.group:
        print(f"СТП: X={ev.mpi[0]:+.1f} Y={ev.mpi[1]:+.1f} мм; отклонение от КТ {ev.deviation_abs:.1f} мм")
        g = ev.group
        print(f"Габарит {g.enclosing_diameter:.1f} мм, ES {g.extreme_spread:.1f}, R50 {g.r50:.1f}, R100 {g.r100:.1f} мм")
    for c in ev.checks:
        print(f"  [{'норма' if c.ok else 'НЕ НОРМА'}] {c.name}: {c.value:.1f} (≤ {c.limit:.1f}) {c.unit}")
    print("ИТОГ:", "СООТВЕТСТВУЕТ" if ev.ok else "НЕ СООТВЕТСТВУЕТ")
    for t in ev.corrections:
        print("  →", t)
    for w in ev.warnings:
        print("  !", w)
    if a.out_image:
        save_image(a.out_image, render(img, res.detection, ev, show_r50_r100=True))
    if a.pdf:
        from .io import build_report
        build_report(Path(a.pdf), ev, pr, render(img, res.detection, ev), source_file=a.image,
                     detect_ms=res.detection.time_ms)
        print("Протокол:", a.pdf)
    if a.json:
        Path(a.json).write_text(json.dumps(ev.to_dict(), ensure_ascii=False, indent=2, default=str),
                                encoding="utf-8")


def _cmd_synth(a):
    import numpy as np
    from .core import load_profiles
    from .vision import make_target, random_group, save_image
    pr = load_profiles()[a.profile]
    rng = np.random.default_rng(a.seed)
    center = (pr.control_point_mm[0] + a.dx, pr.control_point_mm[1] + a.dy)
    holes = random_group(rng, a.n or pr.shots, center, a.sigma)
    if a.circle:
        import dataclasses
        pr = dataclasses.replace(pr, target_circle_diameter_mm=a.circle)
    t = make_target(pr, holes, dpi=a.dpi, angle_deg=a.angle, seed=a.seed, style=a.style)
    save_image(a.out, t.image)
    print(f"Сохранено: {a.out}")
    for i, (x, y) in enumerate(holes, 1):
        print(f"  {i}: X={x:+.1f} Y={y:+.1f} мм (истинные координаты)")


def _cmd_bench(a):
    from .bench import run_benchmark
    run_benchmark(count=a.count, dpi=a.dpi, out_csv=a.csv)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="kuchnost", description="Расчёт СТП и кучности стрельбы")
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("analyze", help="обработать скан мишени")
    p.add_argument("image")
    p.add_argument("--profile", required=True)
    p.add_argument("--dpi", type=float, default=None)
    p.add_argument("--circle", type=float, default=None, help="диаметр чёрного круга мишени, мм")
    p.add_argument("--distance", type=float, default=None, help="фактическая дальность, м")
    p.add_argument("--scale", action="store_true", help="пересчитать допуски на дальность")
    p.add_argument("--pdf", default=None)
    p.add_argument("--out-image", default=None)
    p.add_argument("--json", default=None)
    p.set_defaults(func=_cmd_analyze)

    p = sub.add_parser("synth", help="сгенерировать тестовую мишень")
    p.add_argument("--profile", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--n", type=int, default=None)
    p.add_argument("--sigma", type=float, default=25.0, help="рассеивание, мм")
    p.add_argument("--dx", type=float, default=0.0, help="смещение группы от КТ, мм")
    p.add_argument("--dy", type=float, default=0.0)
    p.add_argument("--angle", type=float, default=0.0, help="перекос листа, градусы")
    p.add_argument("--dpi", type=float, default=150.0)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--style", choices=["plain", "issf"], default="plain",
                   help="plain — чёрный круг; issf — спортивная мишень № 4 с кольцами")
    p.add_argument("--circle", type=float, default=None, help="диаметр чёрного круга, мм")
    p.set_defaults(func=_cmd_synth)

    p = sub.add_parser("bench", help="испытания точности и быстродействия")
    p.add_argument("--count", type=int, default=50)
    p.add_argument("--dpi", type=float, default=150.0)
    p.add_argument("--csv", default=None)
    p.set_defaults(func=_cmd_bench)

    p = sub.add_parser("profiles", help="список профилей")
    p.set_defaults(func=_cmd_profiles)

    a = ap.parse_args(argv)
    if not a.cmd:
        from .ui.app import run
        return run()
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())

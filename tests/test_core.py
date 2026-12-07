import itertools
import math

import numpy as np
import pytest

from kuchnost.core import Hole, evaluate, load_profiles, stats


@pytest.fixture(scope="module")
def P():
    return load_profiles()


def brute_mec(pts):
    """Эталон: перебор окружностей по 2 и 3 точкам."""
    best = None
    for k in (2, 3):
        for comb in itertools.combinations(pts, k):
            c = stats._circle_two(*comb) if k == 2 else stats._circle_three(*comb)
            if all(math.hypot(p[0] - c[0], p[1] - c[1]) <= c[2] + 1e-7 for p in pts):
                if best is None or c[2] < best[2]:
                    best = c
    return best


def test_mpi_mean_equals_sequential_division():
    rng = np.random.default_rng(0)
    for n in (3, 4, 10):
        pts = rng.normal(0, 30, (n, 2))
        assert np.allclose(stats.mpi_mean(pts), stats.mpi_sequential_division(pts))


def test_mpi_axes_is_median():
    pts = [(0, 0), (10, 0), (0, 10), (100, 100)]
    assert stats.mpi_axes(pts) == (5.0, 5.0)
    assert stats.mpi_mean(pts) == (27.5, 27.5)


def test_min_enclosing_circle_matches_brute_force():
    rng = np.random.default_rng(1)
    for _ in range(200):
        n = int(rng.integers(2, 9))
        pts = [tuple(p) for p in rng.normal(0, 50, (n, 2))]
        c = stats.min_enclosing_circle(pts)
        b = brute_mec(pts)
        assert abs(c[2] - b[2]) < 1e-6
        assert all(math.hypot(p[0] - c[0], p[1] - c[1]) <= c[2] + 1e-6 for p in pts)


def test_r_percent():
    pts = [(1, 0), (2, 0), (3, 0), (4, 0)]
    assert stats.r_percent(pts, (0, 0), 0.5) == 2
    assert stats.r_percent(pts, (0, 0), 1.0) == 4
    pts10 = [(i, 0) for i in range(1, 11)]
    assert stats.r_percent(pts10, (0, 0), 0.5) == 5


def test_extreme_spread_and_median_deviations():
    pts = [(0, 0), (3, 4), (6, 8)]
    assert stats.extreme_spread(pts) == 10
    ev, eh = stats.median_deviations([(0, 0), (0, 10)])
    assert eh == 0 and ev == pytest.approx(0.6745 * np.std([0, 10], ddof=1))


def test_pm_normal(P):
    pr = P["pm_boy"]
    holes = [Hole(10, 120), Hole(-20, 140), Hole(30, 100), Hole(5, 160)]
    ev = evaluate(holes, pr)
    assert ev.ok
    assert ev.mpi == pytest.approx((6.25, 130.0))
    assert ev.deviation == pytest.approx((6.25, 5.0))


def test_pm_three_of_four(P):
    pr = P["pm_boy"]
    holes = [Hole(0, 125), Hole(10, 135), Hole(-10, 120), Hole(0, -100)]
    ev = evaluate(holes, pr)
    assert ev.dropped == 3
    assert ev.group.n == 3
    assert ev.ok


def test_pm_group_fails(P):
    pr = P["pm_boy"]
    holes = [Hole(-80, 125), Hole(80, 125), Hole(0, 205), Hole(0, 45)]
    ev = evaluate(holes, pr)
    assert not ev.ok
    assert ev.group.enclosing_diameter == pytest.approx(160)


def test_mpi_tolerance_and_corrections(P):
    pr = P["plk_boy"]
    holes = [Hole(0, -100), Hole(10, -110), Hole(-10, -90), Hole(0, -100)]
    ev = evaluate(holes, pr)
    assert not ev.ok
    assert any("Мушка" in c and "2" in c for c in ev.corrections)


def test_per_axis_mode(P):
    pr = P["pya_boy"]
    holes = [Hole(60, 60)] * 4
    assert not evaluate(holes, pr).ok                         # радиально 84,9 > 75
    assert evaluate(holes, pr, tolerance_mode="per_axis").ok   # по осям 60 ≤ 75


def test_distance_scaling(P):
    pr = P["mpl_boy"]
    holes = [Hole(100, 0)] * 4
    assert not evaluate(holes, pr).ok
    assert evaluate(holes, pr, distance_m=50, scale_tolerances=True).ok


def test_passport(P):
    pr = P["mr_passport"]
    rng = np.random.default_rng(3)
    holes = [Hole(*p) for p in rng.normal(0, 15, (10, 2))]
    ev = evaluate(holes, pr)
    names = [c.name for c in ev.checks]
    assert "Кучность: R50" in names and "Кучность: R100" in names


def test_all_profiles_valid(P):
    assert {"pm_boy", "pya_boy", "plk_boy", "mpl_boy", "mr_boy", "mr_passport"} <= set(P)
    for p in P.values():
        assert p.sources, p.id
        assert p.shots >= 3


def test_outlier_distance_rule(P):
    """ПЯ: пробоина «оторвавшаяся», только если она дальше 150 мм от СТП трёх кучных."""
    pr = P["pya_boy"]
    near = [Hole(0, 0), Hole(10, 10), Hole(-10, 5), Hole(130, -60)]   # габарит > 150, но до СТП 145 мм
    ev = evaluate(near, pr)
    assert ev.dropped is None and not ev.ok
    far = [Hole(0, 0), Hole(10, 10), Hole(-10, 5), Hole(170, -60)]
    ev = evaluate(far, pr)
    assert ev.dropped == 3 and ev.ok


def test_pm_horizontal_correction_in_mm(P):
    pr = P["pm_boy"]
    ev = evaluate([Hole(80, 125)] * 4, pr)
    assert any("влево" in c and "0,42 мм" in c for c in ev.corrections)


def test_all_profile_ids(P):
    assert {"mr71_boy", "mr_boy", "mr_passport"} <= set(P)
    assert P["pya_boy"].outlier_min_distance_mm == 150

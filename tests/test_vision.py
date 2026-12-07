import time

import numpy as np
import pytest

from kuchnost.core import load_profiles
from kuchnost.pipeline import analyze
from kuchnost.vision import BackingColor, make_target, random_group

PROFILES = ["pm_boy", "pya_boy", "plk_boy", "mr_boy"]


@pytest.fixture(scope="module")
def P():
    return load_profiles()


@pytest.mark.parametrize("pid", PROFILES)
@pytest.mark.parametrize("angle", [0.0, 1.5, -2.0])
def test_detection_accuracy(P, pid, angle):
    pr = P[pid]
    rng = np.random.default_rng(7)
    truth = random_group(rng, pr.shots, pr.control_point_mm, 30)
    t = make_target(pr, truth, dpi=150, angle_deg=angle, shift_mm=(3, -2), seed=7)
    res = analyze(t.image, pr, dpi=150)
    found = np.array([h.xy for h in res.evaluation.holes])
    assert len(found) == len(truth)
    for p in np.array(truth):
        assert np.min(np.hypot(*(found - p).T)) < 1.0      # точнее 1 мм
    assert abs(res.detection.angle_deg - angle) < 0.2


def test_speed_under_10_seconds(P):
    pr = P["mr_passport"]
    rng = np.random.default_rng(1)
    t = make_target(pr, random_group(rng, 10, (0, 0), 25), dpi=200, seed=1)
    t0 = time.perf_counter()
    analyze(t.image, pr, dpi=200)
    assert time.perf_counter() - t0 < 10.0      # требование ТЗ; фактически ~0,1–0,3 с


def test_merged_holes_are_split(P):
    pr = P["pm_boy"]
    truth = [(0, 125), (4.5, 125), (40, 100), (-30, 150)]     # первые две почти слились
    t = make_target(pr, truth, dpi=150, seed=3)
    res = analyze(t.image, pr, dpi=150)
    assert len(res.evaluation.holes) == 4
    assert any(h.source == "split" for h in res.evaluation.holes)


def test_blue_backing(P):
    pr = P["pm_boy"]
    truth = [(0, 125), (20, 110), (-25, 140), (10, 150)]
    t = make_target(pr, truth, dpi=150, seed=4, backing_bgr=(200, 110, 30))
    res = analyze(t.image, pr, dpi=150)                       # цвет определяется автоматически
    assert len(res.evaluation.holes) == 4
    res2 = analyze(t.image, pr, dpi=150, color=BackingColor(95, 130, 60, 40))
    assert len(res2.evaluation.holes) == 4


def test_scale_from_circle_overrides_wrong_dpi(P):
    pr = P["pm_boy"]
    t = make_target(pr, [(0, 125)] * 1 + [(10, 130), (-10, 120), (5, 110)], dpi=150, seed=5)
    res = analyze(t.image, pr, dpi=200)                       # указано неверно
    assert abs(res.detection.px_per_mm * 25.4 - 150) < 2
    assert any("отличается" in w for w in res.evaluation.warnings)


@pytest.mark.parametrize("pid", ["pm_boy", "pya_boy", "plk_boy"])
def test_sport_target_no4_with_rings(P, pid):
    """Спортивная мишень № 4: кольца, чёрное поле Ø200 мм, цифры очков."""
    import dataclasses
    pr = dataclasses.replace(P[pid], target_circle_diameter_mm=200.0)
    rng = np.random.default_rng(11)
    truth = random_group(rng, 4, pr.control_point_mm, 25)
    t = make_target(pr, truth, style="issf", angle_deg=1.0, seed=11)
    res = analyze(t.image, pr, dpi=150)
    found = np.array([h.xy for h in res.evaluation.holes])
    assert len(found) == 4
    for p in np.array(truth):
        assert np.min(np.hypot(*(found - p).T)) < 1.5


def test_aim_at_circle_center(P):
    """ПМ при прицеливании в центр круга: КТ совпадает с ТП."""
    import dataclasses
    pr = dataclasses.replace(P["pm_boy"], aim_point="circle_center", control_point_mm=(0.0, 0.0))
    truth = random_group(np.random.default_rng(5), 4, (0, 0), 20)
    t = make_target(pr, truth, seed=5)
    res = analyze(t.image, pr, dpi=150)
    found = np.array([h.xy for h in res.evaluation.holes])
    assert len(found) == 4
    for p in np.array(truth):
        assert np.min(np.hypot(*(found - p).T)) < 1.0


def test_erase_holes_leaves_clean_target():
    from kuchnost.core.profiles import load_profiles
    from kuchnost.pipeline import analyze
    from kuchnost.vision.detection import erase_holes
    from kuchnost.vision.synth import make_target
    p = load_profiles()["pm_boy"]
    for style in ("plain", "issf"):
        s = make_target(p, [(0, 130), (20, 110), (-15, 140), (10, 150), (3, 133)], dpi=150, style=style, seed=5)
        a = analyze(s.image, p, dpi=150)
        assert len(a.evaluation.holes) >= 4
        clean = erase_holes(s.image, a.detection, a.evaluation.holes)
        b = analyze(clean, p, dpi=150)
        assert len(b.evaluation.holes) == 0
        # круг и масштаб не пострадали
        assert abs(b.detection.circle_px[2] - a.detection.circle_px[2]) < 2

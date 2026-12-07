import numpy as np

from kuchnost.core import load_profiles
from kuchnost.io import Journal, build_report
from kuchnost.pipeline import analyze
from kuchnost.ui.result_html import result_html
from kuchnost.vision import make_target, random_group, render


def _res():
    pr = load_profiles()["pm_boy"]
    t = make_target(pr, random_group(np.random.default_rng(2), 4, (0, 125), 20), seed=2)
    return pr, t, analyze(t.image, pr, dpi=150)


def test_report_and_journal(tmp_path):
    pr, t, res = _res()
    pdf = tmp_path / "протокол.pdf"
    build_report(pdf, res.evaluation, pr, render(t.image, res.detection, res.evaluation),
                 serial="АБ 123", operator="Иванова")
    assert pdf.stat().st_size > 10_000
    j = Journal(tmp_path / "j.sqlite")
    j.add(res.evaluation, serial="АБ 123", report_path=str(pdf))
    rows = j.list(serial="123")
    assert len(rows) == 1 and rows[0]["serial"] == "АБ 123"
    csv = j.export_csv(tmp_path / "j.csv")
    assert "АБ 123" in csv.read_text(encoding="utf-8-sig")
    j.close()


def test_result_html():
    pr, _, res = _res()
    html = result_html(res.evaluation, pr, "t")
    assert "СТП" in html and "Кучность" in html

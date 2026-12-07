"""HTML-сводка результата для правой панели (без зависимостей от Qt)."""

from __future__ import annotations

from html import escape

from ..core.evaluate import MPI_METHOD_NAMES
from ..core.models import Evaluation
from ..core.profiles import Profile


def verdict_html(ev: Evaluation) -> str:
    if not ev.holes:
        return "<div style='font-size:20px;color:#888'>Нет пробоин</div>"
    if ev.ok:
        return ("<div style='background:#1b7f3a;color:white;padding:10px;font-size:20px;"
                "font-weight:bold'>✔ НОРМА</div>")
    return ("<div style='background:#b3261e;color:white;padding:10px;font-size:20px;"
            "font-weight:bold'>✘ НЕ НОРМА</div>")


def result_html(ev: Evaluation, profile: Profile, timing: str = "") -> str:
    h = [verdict_html(ev)]
    if ev.checks:
        h.append("<h3>Проверки</h3><table cellspacing=0 cellpadding=3 width='100%' border=0>")
        for c in ev.checks:
            col = "#1b7f3a" if c.ok else "#b3261e"
            h.append(f"<tr><td>{escape(c.name)}</td><td align=right><b>{c.value:.1f}</b></td>"
                     f"<td align=right>≤ {c.limit:.1f} {c.unit}</td>"
                     f"<td style='color:{col}'><b>{'✔' if c.ok else '✘'}</b></td></tr>")
        h.append("</table>")
    if ev.group:
        g = ev.group
        h.append("<h3>СТП</h3>")
        h.append(f"Относительно ТП: X = <b>{ev.mpi[0]:+.1f}</b> мм, Y = <b>{ev.mpi[1]:+.1f}</b> мм<br>")
        h.append(f"Отклонение от КТ: по боку <b>{ev.deviation[0]:+.1f}</b>, по высоте "
                 f"<b>{ev.deviation[1]:+.1f}</b>, всего <b>{ev.deviation_abs:.1f}</b> мм<br>")
        h.append(f"<span style='color:#666'>Способ: {escape(MPI_METHOD_NAMES.get(profile.mpi_method, ''))}. "
                 f"Среднее ({ev.mpi_mean[0]:+.1f}; {ev.mpi_mean[1]:+.1f}), оси ({ev.mpi_axes[0]:+.1f}; "
                 f"{ev.mpi_axes[1]:+.1f}) мм</span>")
        h.append("<h3>Кучность</h3><table cellspacing=0 cellpadding=2>")
        for name, val in (("Пробоин в расчёте", f"{g.n} из {len(ev.holes)}"),
                          ("Габарит (Ø круга)", f"{g.enclosing_diameter:.1f} мм"),
                          ("ES (наиб. расстояние)", f"{g.extreme_spread:.1f} мм"),
                          ("R50 / R100", f"{g.r50:.1f} / {g.r100:.1f} мм"),
                          ("Средний радиус / σ", f"{g.mean_radius:.1f} / {g.sigma:.1f} мм"),
                          ("Вв / Вб", f"{g.e_v:.1f} / {g.e_h:.1f} мм")):
            h.append(f"<tr><td>{name}</td><td><b>{val}</b></td></tr>")
        h.append("</table>")
    if ev.corrections:
        h.append("<h3>Рекомендации</h3><ul>")
        h += [f"<li>{escape(c)}</li>" for c in ev.corrections]
        h.append("</ul>")
    if ev.warnings:
        h.append("<h3 style='color:#b36b00'>Внимание</h3><ul>")
        h += [f"<li style='color:#8a5300'>{escape(w)}</li>" for w in ev.warnings]
        h.append("</ul>")
    if profile.assumptions:
        h.append("<p style='color:#777;font-size:11px'>Допущения профиля: "
                 + escape(" ".join(profile.assumptions)) + "</p>")
    if timing:
        h.append(f"<p style='color:#555;font-size:11px'>{escape(timing)}</p>")
    return "".join(h)

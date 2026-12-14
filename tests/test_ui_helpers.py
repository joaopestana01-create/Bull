"""Funções puras de exibição: tempo relativo, minigráfico e selo de variação."""
import datetime as dt

from core import fmt, ui
from core.theme import GREEN, RED

NOW = dt.datetime(2026, 12, 10, 12, 0, tzinfo=dt.timezone.utc)


def test_ago_portuguese_relative_time():
    assert fmt.ago(NOW - dt.timedelta(seconds=20), NOW) == "agora"
    assert fmt.ago(NOW - dt.timedelta(minutes=5), NOW) == "há 5 min"
    assert fmt.ago(NOW - dt.timedelta(hours=3), NOW) == "há 3 h"
    assert fmt.ago(NOW - dt.timedelta(days=1, hours=2), NOW) == "há 1 dia"
    assert fmt.ago((NOW - dt.timedelta(days=4)).isoformat(), NOW) == "há 4 dias"
    assert fmt.ago(NOW - dt.timedelta(days=45), NOW) == "26/10/2026"
    assert fmt.ago(None) == fmt.NA


def test_sparkline_color_follows_last_value_vs_reference():
    assert GREEN in ui.sparkline_svg([10, 11, 12], baseline=10)
    assert RED in ui.sparkline_svg([10, 9, 8], baseline=10)
    assert "stroke-dasharray" in ui.sparkline_svg([10, 11], baseline=10)  # linha do fechamento anterior


def test_sparkline_without_data_is_empty_not_invented():
    for values in (None, [], [5.0], [None, float("nan")]):
        assert "polyline" not in ui.sparkline_svg(values)


def test_pill_classes():
    assert "pill up" in ui.pill(0.0123) and "+1,23%" in ui.pill(0.0123)
    assert "pill down" in ui.pill(-0.02)
    assert "up" not in ui.pill(None) and fmt.NA in ui.pill(None)

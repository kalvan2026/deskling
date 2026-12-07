"""节日事件引擎 v0：冬至、圣诞、元旦假日期测试与总开关测试。"""

from __future__ import annotations

import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QPixmap

from deskling.behavior.festivals import FestivalEngine
from deskling.render.accessories import draw_santa_hat, draw_snow


def _date(year: int, month: int, day: int) -> float:
    return time.mktime((year, month, day, 12, 0, 0, 0, 0, -1))


def test_festival_dates_and_non_festival_dates():
    eng = FestivalEngine(enabled=True)

    # 12-21 冬至 + 圣诞区间
    t_solstice = _date(2026, 12, 21)
    ids = [e.id for e in eng.active(t_solstice)]
    assert "winter_solstice" in ids
    assert eng.accessory(t_solstice) == "santa_hat"
    assert eng.effect(t_solstice) == "snow"
    assert any("今晚最长，我陪你" in s for s in eng.lines(t_solstice, "zh"))

    # 12-25 圣诞
    t_xmas = _date(2026, 12, 25)
    assert [e.id for e in eng.active(t_xmas)] == ["christmas"]
    assert eng.accessory(t_xmas) == "santa_hat"

    # 01-01 元旦
    t_ny = _date(2027, 1, 1)
    assert [e.id for e in eng.active(t_ny)] == ["new_year"]
    assert eng.accessory(t_ny) is None
    assert eng.lines(t_ny, "zh")

    # 普通日期：什么都不出现
    t_plain = _date(2026, 11, 15)
    assert eng.active(t_plain) == ()
    assert eng.accessory(t_plain) is None
    assert eng.effect(t_plain) is None
    assert eng.lines(t_plain, "zh") == []


def test_festival_disabled_has_zero_residual():
    eng = FestivalEngine(enabled=False)
    for t in (_date(2026, 12, 21), _date(2026, 12, 25), _date(2027, 1, 1)):
        assert eng.active(t) == ()
        assert eng.accessory(t) is None
        assert eng.effect(t) is None
        assert eng.lines(t, "zh") == []


def test_santa_hat_and_snow_render(qtbot):
    pm = QPixmap(180, 180)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    draw_santa_hat(p, 90, 60)
    draw_snow(p, 0.0, 0.0, 180.0, 96.0, 100.0)
    p.end()
    assert not pm.toImage().isNull()

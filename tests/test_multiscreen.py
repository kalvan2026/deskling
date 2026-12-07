"""多显示器与高 DPI：屏幕几何计算、拔屏兜底、125%/150% DPR 精灵图渲染。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRect

from deskling.behavior.sim import Bounds, clamp_to_bounds, pick_screen_rect
from deskling.layout import SH, SW
from deskling.render.sprites import sprites


def test_pick_screen_rect_dual_monitor():
    left_scr = QRect(0, 0, 1920, 1040)
    right_scr = QRect(1920, 0, 1920, 1080)
    screens = [left_scr, right_scr]

    assert pick_screen_rect(screens, 500, 1000) is left_scr
    assert pick_screen_rect(screens, 2500, 1000) is right_scr
    # 拔掉右屏后，落回最近的左屏
    assert pick_screen_rect([left_scr], 2500, 1000) is left_scr


def test_clamp_to_bounds_after_resolution_change():
    b = Bounds(0, 1280, 720)
    cx, cy = clamp_to_bounds(2500, 1080, b)
    assert cx == 1270
    assert cy == 721


@pytest.mark.parametrize("dpr", [1.0, 1.25, 1.5, 2.0])
def test_high_dpi_sprite_rendering(qtbot, dpr):
    bank = sprites(dpr)
    frames = bank.frames("cat", "m", "idle", flipped=False)
    assert frames
    pm = frames[0]
    assert pm.width() == int(round(SW * dpr))
    assert pm.height() == int(round(SH * dpr))
    assert pm.devicePixelRatio() == pytest.approx(dpr)

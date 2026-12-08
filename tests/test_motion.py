"""动效连贯性 I：缓动曲线、首尾帧重合、减弱动态效果、快速打断不卡死。"""

from __future__ import annotations

import pytest

from deskling.render.motion import (
    BUBBLE_IN_SEC,
    DREAM_FADE_MIN,
    DREAM_IN_SEC,
    DREAM_OUT_SEC,
    DREAM_POP_SCALE,
    LAND_SEC,
    bubble_transform,
    cubic_bezier_ease,
    dream_transform,
    jump_crouch,
    land_squash,
)


def test_bezier_endpoints_and_monotonic():
    assert cubic_bezier_ease(0.0) == 0.0
    assert cubic_bezier_ease(1.0) == 1.0
    vals = [cubic_bezier_ease(i / 10) for i in range(11)]
    assert all(vals[i] <= vals[i + 1] for i in range(10))


def test_bubble_transform_rest_frame_and_reduced_motion():
    assert bubble_transform(BUBBLE_IN_SEC + 0.5, 1.0) == (1.0, 1.0, 0.0)

    op, sc, dy = bubble_transform(0.05, 1.0, reduced_motion=False)
    assert 0.2 <= op <= 1.0
    assert sc < 1.0
    assert dy > 0.0

    op_r, sc_r, dy_r = bubble_transform(0.05, 1.0, reduced_motion=True)
    assert 0.25 <= op_r <= 1.0
    assert sc_r == 1.0
    assert dy_r == 0.0


def test_land_squash_and_jump_crouch():
    sx, sy = land_squash(0.05, reduced_motion=False)
    assert sx > 1.0 and sy < 1.0
    assert land_squash(LAND_SEC, reduced_motion=False) == (1.0, 1.0)
    assert land_squash(0.05, reduced_motion=True) == (1.0, 1.0)

    jx, jy = jump_crouch(0.06, reduced_motion=False)
    assert jx > 1.0 and jy < 1.0
    assert jump_crouch(0.06, reduced_motion=True) == (1.0, 1.0)


def test_dream_transform_rest_frame_and_reduced_motion():
    """梦泡：正放着的中间那一段和不做动画时一模一样（首尾帧和静止画面重合）；
    冒出来时从小到大、散掉时缩回去；减弱动态时只淡入淡出，不缩放。"""
    assert dream_transform(DREAM_IN_SEC + 1.0, DREAM_OUT_SEC + 1.0) == (1.0, 1.0)
    assert dream_transform(DREAM_IN_SEC + 1.0, DREAM_OUT_SEC + 1.0, reduced_motion=True) == (
        1.0,
        1.0,
    )
    # 两头的接缝：长完的那一拍、要散的前一拍，都是原样，不会跳一下
    assert dream_transform(DREAM_IN_SEC, 5.0) == (1.0, 1.0)
    assert dream_transform(5.0, DREAM_OUT_SEC) == (1.0, 1.0)

    # 冒出来：从 (0.15, 0.86) 长到 (1, 1)，一路上不透明度和大小都只增不减
    growing = [dream_transform(DREAM_IN_SEC * i / 10, 5.0) for i in range(11)]
    assert growing[0] == (DREAM_FADE_MIN, DREAM_POP_SCALE) and growing[-1] == (1.0, 1.0)
    assert all(a[0] <= b[0] and a[1] <= b[1] for a, b in zip(growing, growing[1:]))

    # 散掉：缩回 (0, 0.86)，一路上只减不增
    fading = [dream_transform(5.0, DREAM_OUT_SEC * (1 - i / 10)) for i in range(11)]
    assert fading[0] == (1.0, 1.0) and fading[-1][0] < 0.05
    assert fading[-1][1] == pytest.approx(DREAM_POP_SCALE)
    assert all(a[0] >= b[0] and a[1] >= b[1] for a, b in zip(fading, fading[1:]))

    # 减弱动态：大小一直是 1，只有不透明度在变
    for elapsed, remaining in ((0.0, 5.0), (0.2, 5.0), (5.0, 0.3), (5.0, 0.0)):
        opacity, scale = dream_transform(elapsed, remaining, reduced_motion=True)
        assert scale == 1.0 and 0.0 <= opacity <= 1.0
    assert dream_transform(0.0, 5.0, reduced_motion=True) == (DREAM_FADE_MIN, 1.0)

"""动效连贯性 I：缓动曲线、首尾帧重合、减弱动态效果、快速打断不卡死。"""

from __future__ import annotations

from deskling.render.motion import (
    BUBBLE_IN_SEC,
    LAND_SEC,
    bubble_transform,
    cubic_bezier_ease,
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

"""闲逛动作扩展 I + 眼神跟随：伸懒腰/理毛/追蝴蝶帧完整、高 DPI/镜像正确、眼神偏移温和。"""

from __future__ import annotations

import random

from deskling.behavior.idle_actions import IDLE_ACTIONS, IdleActionScheduler
from deskling.render.gaze import GAZE_MAX_X, GAZE_MAX_Y, eye_gaze_offset, quantize_gaze
from deskling.render.poses import POSES
from deskling.render.sprites import sprites


def test_idle_action_poses_and_sprites_exist(qtbot):
    for action in IDLE_ACTIONS:
        assert action in POSES and len(POSES[action]) >= 4
        for dpr in (1.0, 1.5, 2.0):
            bank = sprites(dpr)
            normal = bank.frames("cat", "m", action, flipped=False)
            flipped = bank.frames("cat", "m", action, flipped=True)
            assert len(normal) == len(POSES[action])
            assert len(flipped) == len(POSES[action])


def test_scheduler_only_replaces_idle():
    sched = IdleActionScheduler(rng=random.Random(42))
    picked = None
    now = 100.0
    for _ in range(40):
        # 每次重新进入 idle
        sched.tick("walk", now)
        now += 0.1
        sched.tick("idle", now)
        now += 0.6
        visual, started = sched.tick("idle", now)
        if started in IDLE_ACTIONS:
            picked = started
            assert visual == started
            break
    assert picked in IDLE_ACTIONS
    # 切到 walk 时立刻交还给 walk
    visual, _ = sched.tick("walk", now + 0.1)
    assert visual == "walk"


def test_eye_gaze_offset_bounds():
    assert eye_gaze_offset(100, 100, 102, 101) == (0.0, 0.0)
    dx, dy = eye_gaze_offset(100, 100, 500, 100)
    assert 0.0 < dx <= GAZE_MAX_X and dy == 0.0
    assert quantize_gaze(dx, dy) == (1, 0)
    dx2, dy2 = eye_gaze_offset(100, 100, -300, -200)
    assert -GAZE_MAX_X <= dx2 < 0.0 and -GAZE_MAX_Y <= dy2 < 0.0

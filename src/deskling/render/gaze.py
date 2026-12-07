"""眼神跟随：发呆的时候，眼珠朝鼠标的方向偏一点点。

纯计算，不碰 Qt。偏移量很小（最多一两个像素）：它只是「瞟了一眼」，
不是瞪着你看。连续的偏移会收成 3×3 个格子，这样一个角色的一种状态
最多只有 8 种眼神帧，缓存得住。
"""

from __future__ import annotations

import math
from typing import Tuple

GAZE_MAX_X = 1.6  # 眼珠最多横着偏这么多像素（造型坐标）
GAZE_MAX_Y = 1.0  # 竖着最多偏这么多
GAZE_STEP_X = 0.7  # 偏移过了半格才换格子，免得鼠标轻轻一动眼珠就抖
GAZE_STEP_Y = 0.45
NEAR_PX = 12.0  # 鼠标贴到它身上时不看
FULL_REACH_PX = 260.0  # 离得这么远才看满；越近瞟得越轻

# 八个方向：(格子 x, 格子 y)。中间那格 (0, 0) 就是基本帧，不用单独渲染。
GAZE_DIRECTIONS: Tuple[Tuple[int, int], ...] = (
    (-1, -1),
    (0, -1),
    (1, -1),
    (-1, 0),
    (1, 0),
    (-1, 1),
    (0, 1),
    (1, 1),
)


def eye_gaze_offset(
    pet_x: float, pet_y: float, cursor_x: float, cursor_y: float
) -> Tuple[float, float]:
    """眼珠该朝哪偏：朝鼠标的方向偏一点点，鼠标贴到身上时不偏。"""
    dx, dy = cursor_x - pet_x, cursor_y - pet_y
    dist = math.hypot(dx, dy)
    if dist < NEAR_PX:
        return (0.0, 0.0)
    reach = min(1.0, dist / FULL_REACH_PX)
    return (dx / dist * GAZE_MAX_X * reach, dy / dist * GAZE_MAX_Y * reach)


def quantize_gaze(dx: float, dy: float) -> Tuple[int, int]:
    """把连续的偏移收成 (-1, 0, 1) 三档。"""
    qx = 0 if abs(dx) < GAZE_STEP_X else (1 if dx > 0 else -1)
    qy = 0 if abs(dy) < GAZE_STEP_Y else (1 if dy > 0 else -1)
    return (qx, qy)


def gaze_vector(cell: Tuple[int, int], *, flipped: bool = False) -> Tuple[float, float]:
    """一个格子对应的眼珠偏移（造型坐标，朝右画的那一版）。

    朝左的帧是朝右的帧镜像出来的，所以角色朝左的时候横向要反过来，
    镜像之后才正好朝向鼠标。
    """
    sign = -1.0 if flipped else 1.0
    return (round(cell[0] * GAZE_MAX_X * sign, 2), round(cell[1] * GAZE_MAX_Y, 2))

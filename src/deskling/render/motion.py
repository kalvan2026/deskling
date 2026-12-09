"""动效连贯性用的纯数学：缓动曲线和几段挤压回弹。

设计理念里关于动效的规矩，这里逐条落成数：

- **连贯**：气泡是长出来的，落地先压扁再回弹——不硬跳。
- **首尾帧和静止画面重合**：每一段动画在开始前、结束后都精确等于「没动画」
  （缩放 1.0、位移 0、不透明度 1.0），所以动画卡住了画面也是对的。
- **幅度小、速度快**：桌面端的过渡都在 120 到 240 毫秒之间，曲线是
  ``cubic-bezier(0.32, 0.72, 0, 1)``。
- **可以打断**：每一段都只取决于「过去了多久」，随时从当前这一帧接管。
- **尊重系统的「减弱动态效果」**：``reduced_motion=True`` 时去掉所有位移和
  挤压，只留下很短的淡入淡出。

这里不碰 Qt，窗口层（ui/pet_window.py）拿算出来的数去变换画笔。
"""

from __future__ import annotations

import math
from typing import Tuple

EASE_X1, EASE_Y1, EASE_X2, EASE_Y2 = 0.32, 0.72, 0.0, 1.0

BUBBLE_IN_SEC = 0.18  # 气泡长出来：180 毫秒
BUBBLE_OUT_SEC = 0.14  # 气泡收回去：140 毫秒
BUBBLE_POP_SCALE = 0.88  # 刚出现时只有这么大，长到 1.0
BUBBLE_RISE_PX = 6.0  # 从头顶往上长这么多像素
BUBBLE_FADE_MIN = 0.25  # 淡入的起点（从 0 开始会像闪一下）

# 梦泡（它睡着时头顶偶尔冒出来的那一朵小云）：比说话的气泡慢一些——它是飘出来的，不是蹦出来的
DREAM_IN_SEC = 0.5  # 冒出来
DREAM_OUT_SEC = 0.7  # 散掉
DREAM_POP_SCALE = 0.86  # 刚出现时只有这么大
DREAM_FADE_MIN = 0.15  # 淡入的起点

LAND_SEC = 0.22  # 落地的挤压回弹：220 毫秒
LAND_SQUASH = 0.16  # 最多压扁这么多

JUMP_CROUCH_SEC = 0.12  # 起跳前先压扁：120 毫秒
JUMP_CROUCH = 0.12

POP_SEC = 0.15  # 站起 / 趴下这种大变化的缓冲：150 毫秒
POP_SCALE = 0.94


def cubic_bezier_ease(t: float) -> float:
    """``cubic-bezier(0.32, 0.72, 0, 1)`` 在 t 处的值。t 夹在 0 到 1 之间。

    这条曲线快起慢收（和设置窗口里滑动胶囊用的是同一种手感）。浏览器里的
    cubic-bezier 是「横轴时间、纵轴进度」的参数曲线，要求值得先反解横轴，
    这里用几步牛顿迭代，足够精确。
    """
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0

    def axis(a1: float, a2: float, u: float) -> float:
        v = 1.0 - u
        return 3.0 * v * v * u * a1 + 3.0 * v * u * u * a2 + u * u * u

    def slope(a1: float, a2: float, u: float) -> float:
        v = 1.0 - u
        return 3.0 * v * v * a1 + 6.0 * v * u * (a2 - a1) + 3.0 * u * u * (1.0 - a2)

    u = t
    for _ in range(8):
        diff = axis(EASE_X1, EASE_X2, u) - t
        if abs(diff) < 1e-7:
            break
        den = slope(EASE_X1, EASE_X2, u)
        if abs(den) < 1e-6:
            break
        u = min(1.0, max(0.0, u - diff / den))
    return min(1.0, max(0.0, axis(EASE_Y1, EASE_Y2, u)))


def bubble_transform(
    elapsed: float, remaining: float, *, reduced_motion: bool = False
) -> Tuple[float, float, float]:
    """气泡此刻的 (不透明度, 缩放, 上移像素)。

    ``elapsed`` 是它出现多久了，``remaining`` 是还有多久消失。稳定展示期间
    精确返回 (1.0, 1.0, 0.0)——和没有动画时画的完全是同一张图。
    """
    if elapsed < BUBBLE_IN_SEC:
        p = cubic_bezier_ease(max(0.0, elapsed) / BUBBLE_IN_SEC)
        if reduced_motion:
            return (BUBBLE_FADE_MIN + (1.0 - BUBBLE_FADE_MIN) * p, 1.0, 0.0)
        return (
            BUBBLE_FADE_MIN + (1.0 - BUBBLE_FADE_MIN) * p,
            BUBBLE_POP_SCALE + (1.0 - BUBBLE_POP_SCALE) * p,
            (1.0 - p) * BUBBLE_RISE_PX,
        )
    if remaining < BUBBLE_OUT_SEC:
        p = cubic_bezier_ease(max(0.0, remaining) / BUBBLE_OUT_SEC)
        if reduced_motion:
            return (p, 1.0, 0.0)
        return (p, 1.0 - (1.0 - BUBBLE_POP_SCALE) * 0.5 * (1.0 - p), (1.0 - p) * 3.0)
    return (1.0, 1.0, 0.0)


def dream_transform(elapsed: float, remaining: float, *, reduced_motion: bool = False):
    """梦泡此刻的 (不透明度, 缩放)，以它自己的中心为基准缩放。

    ``elapsed`` 是它冒出来多久了，``remaining`` 是还有多久散掉。稳定展示期间
    精确返回 (1.0, 1.0)——和没有动画时画的完全是同一张图。
    ``reduced_motion`` 时不缩放，只淡入淡出（看不出「长出来」的那一下）。
    """
    if 0.0 <= elapsed < DREAM_IN_SEC:
        p = cubic_bezier_ease(elapsed / DREAM_IN_SEC)
        scale = 1.0 if reduced_motion else DREAM_POP_SCALE + (1.0 - DREAM_POP_SCALE) * p
        return DREAM_FADE_MIN + (1.0 - DREAM_FADE_MIN) * p, scale
    if 0.0 <= remaining < DREAM_OUT_SEC:
        p = cubic_bezier_ease(remaining / DREAM_OUT_SEC)
        scale = 1.0 if reduced_motion else DREAM_POP_SCALE + (1.0 - DREAM_POP_SCALE) * p
        return p, scale
    return 1.0, 1.0


def land_squash(elapsed: float, *, reduced_motion: bool = False) -> Tuple[float, float]:
    """落地：先压扁变宽，再拉长回弹，最后停回原样。返回 (横向缩放, 纵向缩放)。"""
    if reduced_motion or elapsed < 0.0 or elapsed >= LAND_SEC:
        return (1.0, 1.0)
    t = elapsed / LAND_SEC
    wave = math.sin(t * math.pi * 1.5) * (1.0 - t) ** 1.5  # 一压一弹，幅度越到后面越小
    sx, sy = 1.0 + LAND_SQUASH * wave, 1.0 - LAND_SQUASH * wave
    return (round(sx, 4), round(sy, 4))


def press_squash(elapsed: float, *, reduced_motion: bool = False) -> Tuple[float, float]:
    """被点了一下：轻轻压扁再弹回来，幅度是落地的一半。像被手指按了一下。"""
    sx, sy = land_squash(elapsed, reduced_motion=reduced_motion)
    return (round(1.0 + (sx - 1.0) * 0.5, 4), round(1.0 + (sy - 1.0) * 0.5, 4))


def jump_crouch(elapsed: float, *, reduced_motion: bool = False) -> Tuple[float, float]:
    """起跳前的预备：先蹲一下（压扁）再弹出去。返回 (横向缩放, 纵向缩放)。"""
    if reduced_motion or elapsed < 0.0 or elapsed >= JUMP_CROUCH_SEC:
        return (1.0, 1.0)
    p = math.sin(min(1.0, max(0.0, elapsed) / JUMP_CROUCH_SEC) * math.pi * 0.5)
    return (round(1.0 + JUMP_CROUCH * p, 4), round(1.0 - JUMP_CROUCH * p, 4))


def settle_pop(elapsed: float, *, reduced_motion: bool = False) -> Tuple[float, float]:
    """趴下 / 站起来这种造型大变化：从稍小的一点弹到原样，过渡掉那个硬跳。"""
    if reduced_motion or elapsed < 0.0 or elapsed >= POP_SEC:
        return (1.0, 1.0)
    p = cubic_bezier_ease(elapsed / POP_SEC)
    s = POP_SCALE + (1.0 - POP_SCALE) * p
    return (round(s, 4), round(s, 4))


FOOL_FLIP_LIFT_PX = 14.0  # 翻个面：离地这么高
FOOL_FLIP_HOLD = (0.3, 0.7)  # 「减弱动态效果」时：这一段里它是倒着的（不转，只换个样子）


def fool_flip(elapsed: float, duration: float, *, reduced_motion: bool = False):
    """愚人节翻个面：此刻的 (纵向缩放, 离地像素)。

    像锅里的小饼被轻轻颠了一下：离地、绕着身体正中翻一整圈、落回原处。纵向缩放就是翻到
    哪儿了：1 是正面，-1 是四脚朝天，回到 1 是翻完了一整圈。起落都缓入缓出，
    转得最快的时候它在半空里。``elapsed`` 不在 0 到 ``duration`` 之间返回 (1.0, 0.0)：
    和平时画的完全是同一张图。
    ``reduced_motion`` 时不离地也不转：中间那一段直接是倒着的，前后都和平时一样。
    """
    if elapsed < 0.0 or elapsed >= duration or duration <= 0.0:
        return (1.0, 0.0)
    p = elapsed / duration
    if reduced_motion:
        return (-1.0, 0.0) if FOOL_FLIP_HOLD[0] <= p < FOOL_FLIP_HOLD[1] else (1.0, 0.0)
    turn = math.pi * (1.0 - math.cos(math.pi * p))  # 缓入缓出：0 → 一整圈
    # 纵向缩放正好是 0 的那一帧画笔会退化成一条线：留一点点厚度
    return (
        max(0.02, abs(math.cos(turn))) * (1.0 if math.cos(turn) >= 0 else -1.0),
        FOOL_FLIP_LIFT_PX * math.sin(math.pi * p),
    )


def combine_scale(a: Tuple[float, float], b: Tuple[float, float]) -> Tuple[float, float]:
    """两段缩放同时进行时乘在一起（比如落地回弹还没完又换了状态）。"""
    return (round(a[0] * b[0], 4), round(a[1] * b[1], 4))


FOOD_FLIGHT_SEC = 0.6  # 一口吃的从菜单飞到它嘴边：大约这么久（远近还会再调）
FOOD_ARC_MIN_PX = 24.0  # 飞行弧线最高点至少比两端连线路这么多
FOOD_ARC_MAX_PX = 120.0
FOOD_ARC_RATIO = 0.35  # 路程越长弧线越高，最多到 FOOD_ARC_MAX_PX


def food_flight_sec(distance: float) -> float:
    """一口吃的飞 ``distance`` 像素要多久：近处不着急，远处也不慢吞吞。"""
    return round(min(0.9, max(0.4, FOOD_FLIGHT_SEC * distance / 320.0)), 3)


def food_arc(start: Tuple[float, float], end: Tuple[float, float], t: float) -> Tuple[float, float]:
    """一口吃的在飞行途中 ``t``（0 出手、1 到嘴边）那一刻的位置：一条抛物线。
    抛物线的顶点比两端连线高出的那一段，只看路程远近，和朝哪边飞无关。"""
    t = min(1.0, max(0.0, t))
    x0, y0 = start
    x1, y1 = end
    dist = math.hypot(x1 - x0, y1 - y0)
    rise = min(FOOD_ARC_MAX_PX, max(FOOD_ARC_MIN_PX, dist * FOOD_ARC_RATIO))
    x = x0 + (x1 - x0) * t
    y = y0 + (y1 - y0) * t - rise * 4.0 * t * (1.0 - t)
    return (x, y)

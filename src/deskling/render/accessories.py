"""节日配饰和环境小物：圣诞帽、红围巾、飘雪、蝴蝶。都是代码画的，没有任何图片素材。

和角色一样是暖色贴纸风：一圈深暖色描边、圆头圆角、不用纯黑
（数值见 docs/design/DESIGN.md）。配饰跟着角色一起动——它画在角色的绘制
坐标系里，所以呼吸、歪头、跳跃时帽子都戴在头上。
"""

from __future__ import annotations

import math
from typing import Dict, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen

HAT_RED = QColor(228, 86, 86)
HAT_TRIM = QColor(255, 253, 248)
OUTLINE = QColor(90, 70, 58)  # 和气泡描边同一个暖褐
SNOW = QColor(255, 253, 248, 215)
WING = QColor(255, 170, 196)  # 蝴蝶翅膀的粉
WING_FAR = QColor(246, 150, 182)
BODY = QColor(90, 70, 58)
SCARF_DARK = QColor(198, 68, 72)  # 围巾垂下来的那一截：比围巾带深一点，看得出前后

_PEN = QPen(OUTLINE, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)

# 戴在头上的配饰：头低下、仰起时跟着头一起动（见 render/compose.py 的 _with_head）。
# 围巾围在脖子上，头动它不动。
HEAD_WORN = ("santa_hat",)

# 围巾带有多宽，垂下来的那一截有多长
_SCARF_WIDTH = 6.5
_SCARF_TAIL = 11.5

# 围巾围在脖子上。draw_accessory 只拿得到头顶锚点 (ax, ay)，而不同角色
# 脖子到头顶的距离不一样，所以按锚点查表：每个角色一项，是围巾带那个椭圆的
# 圆心、半径和角度（围巾带贴着头的下缘绕一圈，两头藏到头后面去），外加
# 垂下来的那一截从哪儿接出来。
_Scarf = Tuple[float, float, float, float, float, float, float, float]
_SCARVES: Dict[Tuple[float, float], _Scarf] = {
    # 猫：带子压住下巴和项圈，铃铛整个藏在围巾里；垂下的一截搭在身侧
    (88.0, 15.0): (90.0, 44.0, 33.5, 31.7, 228.0, 84.0, 74.0, 72.5),
    # 鸭：带子压住头和身子的接缝、盖住领结；右边停在嘴的下面，不碰嘴
    (90.0, 9.0): (92.0, 32.0, 24.5, 24.5, 205.0, 95.0, 72.5, 48.5),
}


def draw_accessory(p: QPainter, name: str, ax: float, ay: float) -> bool:
    """把一件配饰画在 (ax, ay)——角色登记的头顶位置。不认识的名字什么都不画。"""
    if name == "santa_hat":
        draw_santa_hat(p, ax, ay)
        return True
    if name == "red_scarf":
        return draw_red_scarf(p, ax, ay)
    return False


def scarf_neck(ax: float, ay: float) -> Optional[Tuple[float, float]]:
    """围巾带最低的地方（画面坐标）。这个角色没登记脖子在哪儿就返回 None。"""
    spec = _SCARVES.get((ax, ay))
    if spec is None:
        return None
    return (spec[0], spec[1] + spec[3])


def draw_santa_hat(p: QPainter, ax: float, ay: float) -> None:
    """一顶歪向右后方的圣诞帽：红帽身、白帽檐、白绒球。

    帽子是「垂」下来的而不是竖起来的：画布在头顶上方只留了二十来个像素，
    竖起来的尖帽会被裁掉一截。
    """
    p.save()
    p.setPen(_PEN)

    # 帽身：从帽檐鼓起来，再往右后方垂下去
    body = QPainterPath()
    body.moveTo(ax - 15.0, ay + 1.5)
    body.cubicTo(ax - 14.5, ay - 12.0, ax + 2.0, ay - 17.5, ax + 12.5, ay - 11.0)
    body.cubicTo(ax + 19.0, ay - 7.0, ax + 21.5, ay - 3.5, ax + 23.5, ay - 0.5)
    body.lineTo(ax + 15.0, ay + 2.5)
    body.closeSubpath()
    p.setBrush(HAT_RED)
    p.drawPath(body)

    # 绒球挂在垂下来的帽尖上
    p.setBrush(HAT_TRIM)
    p.drawEllipse(QPointF(ax + 23.5, ay - 0.5), 4.6, 4.6)

    # 帽檐压住头顶，画在最后
    p.drawRoundedRect(QRectF(ax - 17.0, ay - 2.0, 33.0, 8.0), 4.0, 4.0)
    p.restore()


def draw_red_scarf(p: QPainter, ax: float, ay: float) -> bool:
    """一条红围巾：带子贴着头的下缘绕脖子一圈，身侧打了个结、垂下一小截。

    位置按头顶锚点查表（见 ``_SCARVES``）。脖子离头顶多远只有角色自己知道，
    从锚点往下猜是猜不准的（往下一丢丢就把猫的眼睛挡住了），所以查不到的
    角色不戴：宁可不戴，也不挡脸。返回画没画。
    """
    spec = _SCARVES.get((ax, ay))
    if spec is None:
        return False
    cx, cy, rx, ry, start, span, kx, ky = spec
    p.save()

    # 垂下来的那一截（先画，带子压住它的根）
    p.save()
    p.translate(kx, ky)
    p.rotate(16)
    p.setBrush(SCARF_DARK)
    p.setPen(_PEN)
    p.drawRoundedRect(QRectF(-3.9, -1.0, 7.8, _SCARF_TAIL + 1.0), 2.6, 2.6)
    # 帘子一样的两道流苏
    p.setPen(QPen(OUTLINE, 1.1, Qt.SolidLine, Qt.RoundCap))
    for x in (-2.0, 2.0):
        p.drawLine(QPointF(x, _SCARF_TAIL - 2.6), QPointF(x, _SCARF_TAIL - 0.6))
    p.restore()

    # 围巾带：同一条弧画两遍粗线（先描边后填色），就是贴纸风的双描边
    band = QRectF(cx - rx, cy - ry, rx * 2.0, ry * 2.0)
    p.setBrush(Qt.NoBrush)
    for color, width in ((OUTLINE, _SCARF_WIDTH + 2.4), (HAT_RED, _SCARF_WIDTH)):
        p.setPen(QPen(color, width, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(band, int(start * 16), int(span * 16))

    # 结：压住带子和垂下来的那一截的接缝
    p.save()
    p.translate(kx, ky)
    p.rotate(16)
    p.setBrush(HAT_RED)
    p.setPen(QPen(OUTLINE, 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawRoundedRect(QRectF(-4.6, -3.0, 9.2, 6.0), 2.6, 2.6)
    p.restore()

    p.restore()
    return True


def draw_snow(
    p: QPainter, left: float, top: float, width: float, height: float, now: float
) -> None:
    """一片轻轻飘落的雪：七片，各自的速度和相位都错开。"""
    p.save()
    p.setPen(Qt.NoPen)
    p.setBrush(SNOW)
    for i in range(7):
        speed = 16.0 + 3.5 * i  # 像素 / 秒
        span = height + 16.0
        phase = ((now * speed + i * 37.0) % span) / span
        x = left + width * (0.08 + 0.14 * i) + math.sin(now * 1.6 + i * 1.9) * 5.0
        y = top - 8.0 + phase * span
        r = 1.7 + (i % 3) * 0.5
        p.drawEllipse(QPointF(x, y), r, r)
    p.restore()


def butterfly_pos(anchor_x: float, anchor_y: float, elapsed: float):
    """蝴蝶在哪儿：绕着锚点慢慢兜一个小圈，忽高忽低。"""
    t = elapsed
    return (
        anchor_x + math.sin(t * 1.3) * 26.0 + math.sin(t * 3.1) * 4.0,
        anchor_y - 30.0 + math.sin(t * 2.2) * 14.0 + math.cos(t * 0.9) * 6.0,
    )


def draw_butterfly(p: QPainter, x: float, y: float, now: float, size: float = 1.0) -> None:
    """一只小蝴蝶：两对翅膀扇动，圆滚滚的小身子。"""
    flap = 0.35 + 0.65 * abs(math.cos(now * 9.0))  # 翅膀开合：1 全开，0 合上
    p.save()
    p.translate(x, y)
    p.scale(size, size)
    p.setPen(QPen(BODY, 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    for side in (-1, 1):
        p.save()
        p.scale(side * flap, 1.0)
        p.setBrush(WING_FAR)
        p.drawEllipse(QPointF(4.2, 2.4), 4.0, 3.2)  # 后翅
        p.setBrush(WING)
        p.drawEllipse(QPointF(4.4, -2.6), 4.8, 4.0)  # 前翅
        p.restore()
    p.setBrush(BODY)
    p.drawEllipse(QPointF(0.0, 0.0), 1.5, 4.2)
    p.restore()

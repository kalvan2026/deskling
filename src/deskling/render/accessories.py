"""节日配饰和环境小物：圣诞帽、飘雪、蝴蝶。都是代码画的，没有任何图片素材。

和角色一样是暖色贴纸风：一圈深暖色描边、圆头圆角、不用纯黑
（数值见 docs/design/DESIGN.md）。配饰跟着角色一起动——它画在角色的绘制
坐标系里，所以呼吸、歪头、跳跃时帽子都戴在头上。
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen

HAT_RED = QColor(228, 86, 86)
HAT_TRIM = QColor(255, 253, 248)
OUTLINE = QColor(90, 70, 58)  # 和气泡描边同一个暖褐
SNOW = QColor(255, 253, 248, 215)
WING = QColor(255, 170, 196)  # 蝴蝶翅膀的粉
WING_FAR = QColor(246, 150, 182)
BODY = QColor(90, 70, 58)

_PEN = QPen(OUTLINE, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)


def draw_accessory(p: QPainter, name: str, ax: float, ay: float) -> bool:
    """把一件配饰画在 (ax, ay)——角色登记的头顶位置。不认识的名字什么都不画。"""
    if name == "santa_hat":
        draw_santa_hat(p, ax, ay)
        return True
    return False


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

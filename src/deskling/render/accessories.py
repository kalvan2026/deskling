"""节日配饰和环境小物：圣诞帽、红围巾、小灯笼、飘雪、蝴蝶。都是代码画的，没有任何图片素材。

和角色一样是暖色贴纸风：一圈深暖色描边、圆头圆角、不用纯黑
（数值见 docs/design/DESIGN.md）。配饰跟着角色一起动——它画在角色的绘制
坐标系里，所以呼吸、歪头、跳跃时帽子都戴在头上。

哪件配饰戴在哪儿、跟不跟着头动、每个角色的尺寸，都在登记表
``characters/accessories.py`` 里；这里只管画：每种配饰一个画法，按名字登进
``_PAINTERS``，``draw_accessory`` 按名字查。加一种配饰就是写一个画法、
``register_painter`` 一下，再到登记表 ``register`` 一条。
"""

from __future__ import annotations

import math
from typing import Callable, Dict, NamedTuple, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)

from deskling.characters import accessories as registry
from deskling.characters.accessories import ScarfSpec
from deskling.characters.base import find as find_character
from deskling.render.pieces import draw_pieces

HAT_RED = QColor(228, 86, 86)
HAT_TRIM = QColor(255, 253, 248)
OUTLINE = QColor(90, 70, 58)  # 和气泡描边同一个暖褐
SNOW = QColor(255, 253, 248, 215)
WING = QColor(255, 170, 196)  # 蝴蝶翅膀的粉
WING_FAR = QColor(246, 150, 182)
BODY = QColor(90, 70, 58)
SCARF_DARK = QColor(198, 68, 72)  # 围巾垂下来的那一截：比围巾带深一点，看得出前后

_PEN = QPen(OUTLINE, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)

# 围巾带有多宽，垂下来的那一截有多长
_SCARF_WIDTH = 6.5
_SCARF_TAIL = 11.5


# ---------------------------------------------------------------- 画法登记
Params = Tuple[float, ...]


SHAPE_HEAD_BAND = 0.3  # 轮廓的上三成算头顶那一带
SHAPE_BAND_AT = 0.62  # 从头顶往下这么多比例的那一行，算身子中段（围巾带围在这儿）
SHAPE_FACE_AT = 0.42  # 从头顶往下这么多比例的那一行，算脸的那一带（眼镜架在眼睛上）


class Shape(NamedTuple):
    """一个角色站着的样子量出来的轮廓（画面坐标）。只给没登记落点、尺寸的角色兜底用。"""

    top: float  # 轮廓最高处（头顶）
    bottom: float  # 轮廓最低处（脚底）
    head_cx: float  # 头顶那一带最宽一行的中心
    body_cx: float  # 身子中段那一行的中心和半宽
    body_half: float


class Painter(NamedTuple):
    """一种配饰的画法。

    ``draw(painter, ax, ay, params)`` 把配饰画在落点 ``(ax, ay)``，返回画没画；
    ``params`` 是这个角色身上它的尺寸，画法自己知道怎么读（用不上的不看）。
    ``guess`` 给没登记尺寸的角色用：照量出来的轮廓估一份 ``params``；没有就是
    这种配饰走到哪儿都一个画法（帽子、小灯笼），不需要估。
    """

    draw: Callable[[QPainter, float, float, Optional[Params]], bool]
    guess: Optional[Callable[[Shape, float, float], Params]] = None


_PAINTERS: Dict[str, Painter] = {}


def register_painter(
    name: str, draw: Callable[[QPainter, float, float, Optional[Params]], bool], guess=None
) -> None:
    """登记一种配饰的画法。名字和登记表里的配饰 id 对得上，它才画得出来。"""
    if not callable(draw):
        raise TypeError(f"{name} 的画法得是能调用的，拿到的是 {type(draw).__name__}")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("画法的名字不能是空的")
    _PAINTERS[name] = Painter(draw, guess)


def painter_for(name: str) -> Optional[Painter]:
    """按配饰 id 找画法，没有就 None（登记表里有、画法还没写的那种）。"""
    return _PAINTERS.get(name or "")


PIECES = "pieces"  # 不写画法、用图元拼的那种配饰共用的画法（见 render/pieces.py）


def painter_of(item: registry.Accessory) -> Optional[Painter]:
    """这件配饰用哪个画法：按 id 登记的那个；没有、可它有图元，就是图元那一种。
    两样都没有返回 None（画不出来）。"""
    painter = _PAINTERS.get(item.id)
    if painter is not None:
        return painter
    return _PAINTERS.get(PIECES) if item.has_painting() else None


def pieces_painter() -> Optional[Painter]:
    """图元那一种画法（没登记过就是 None）。"""
    return _PAINTERS.get(PIECES)


def _paint_pieces(p: QPainter, ax: float, ay: float, params: Optional[Params] = None) -> bool:
    """图元拼的配饰。``params`` 是 ``(图元, 这个形态的配色)``，由 compose 递进来。"""
    if not params:
        return False
    pieces, pal = params
    return draw_pieces(p, pieces, ax, ay, pal)


register_painter(PIECES, _paint_pieces)


def registered_params(name: str, ax: float, ay: float) -> Params:
    """按头顶锚点找这个角色给这件配饰登记过的尺寸。

    画法只拿得到落点，所以按落点反查：哪只角色的 ``hat_anchor`` 就是它、又给这件
    配饰量过尺寸，就是谁的。没登记（或者没有这件配饰）返回空元组。
    """
    item = registry.find(name)
    if item is None:
        return ()
    anchor = (ax, ay)
    for character_id, fit in item.fits.items():
        character = find_character(character_id)
        if fit.params and character is not None and character.hat_anchor == anchor:
            return fit.params
    return ()


def draw_accessory(
    p: QPainter, name: str, ax: float, ay: float, params: Optional[Params] = None
) -> bool:
    """把一件配饰画在 ``(ax, ay)``——它在这个角色身上的落点。

    ``params`` 是这件配饰在这个角色身上的尺寸（比如围巾带的 ``ScarfSpec``）。
    不给就按落点查登记过的；查不到、而这种配饰没有尺寸就画不了的（围巾），
    什么都不画，返回 False。不认识的名字也返回 False。
    """
    painter = _PAINTERS.get(name or "")
    if painter is None:
        return False
    return bool(painter.draw(p, ax, ay, params))


def scarf_neck(ax: float, ay: float) -> Optional[Tuple[float, float]]:
    """围巾带最低的地方（画面坐标）。这个角色没登记脖子在哪儿就返回 None。"""
    params = registered_params("red_scarf", ax, ay)
    if not params:
        return None
    return (params[0], params[1] + params[3])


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


def _paint_hat(p: QPainter, ax: float, ay: float, params: Optional[Params] = None) -> bool:
    """圣诞帽的画法：走到哪儿都一个样，用不上尺寸。"""
    _ = params
    draw_santa_hat(p, ax, ay)
    return True


def _guess_scarf(shape: Shape, ax: float, ay: float) -> Params:
    """没量过脖子的角色（团子）：带子贴着身子的下三分之一绕一圈，像条厚的围脖。

    团子没有分开的头，脸在身子上半截；带子放在脸底下、脚上头，不挡脸也不压着脚。
    """
    cy = shape.top + (shape.bottom - shape.top) * SHAPE_BAND_AT
    rx = shape.body_half * 0.94
    ry = rx * 0.32
    return ScarfSpec(shape.body_cx, cy, rx, ry, 193.0, 154.0, shape.body_cx - rx * 0.97, cy + 0.5)


def draw_red_scarf(p: QPainter, ax: float, ay: float, spec: Optional[Params] = None) -> bool:
    """一条红围巾：带子贴着头的下缘绕脖子一圈，身侧打了个结、垂下一小截。

    尺寸按头顶落点查登记表（见 ``registered_params``），或者由调用方递进来
    （没登记的角色，按量出来的轮廓估的那份，见 ``_guess_scarf``）。两样都没有
    就不画：宁可不戴，也不挡脸。返回画没画。
    """
    if spec is None:
        spec = registered_params("red_scarf", ax, ay)
    if not spec:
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


# ---------------------------------------------------------------- 小灯笼
# 元宵那天挂在头顶上的那一盏。屏幕角的灯笼（decor.py）是描线的大红灯笼，这一盏
# 小得多，就换成暖白的灯面、橘红的骨架：缩到十来个像素还看得清是灯，不是红果子
LANTERN_FACE = QColor(255, 250, 232)  # 灯面当中：暖白
LANTERN_FACE_EDGE = QColor(255, 220, 150)  # 灯面边上：透出一点暖黄
LANTERN_FRAME = QColor(228, 96, 62)  # 上下收口、灯穗：橘红
LANTERN_RIB = QColor(216, 86, 54)  # 竖棱：更深一点的橘红
LANTERN_GOLD = QColor(240, 186, 88)  # 灯穗上打的结：金的
LANTERN_HALF_W = 4.2  # 灯身的半宽
LANTERN_HALF_H = 4.8  # 灯身的半高
LANTERN_GLOW_R = 12.5  # 柔光的半径
LANTERN_TOP = 9.3  # 灯身上方还有多高（提环连描边的顶）：落点离画布上边至少这么远才不被裁


def draw_head_lantern(p: QPainter, ax: float, ay: float, params: Optional[Params] = None) -> bool:
    """挂在头顶上的一盏小灯笼。``(ax, ay)`` 是灯身的中心。

    灯身是竖着的椭圆，暖白的灯面、三道竖棱、上下两个橘红的收口，底下挂一撮灯穗，
    顶上一个提环；周身一圈很淡的柔光。不摇：七十毫秒一帧，自己晃看起来是抖，
    它跟着身子一起动就够了。
    """
    _ = params
    p.save()

    # 柔光：先铺一圈，暖光落在耳朵尖上
    glow = QRadialGradient(QPointF(ax, ay), LANTERN_GLOW_R)
    glow.setColorAt(0.0, QColor(255, 204, 132, 76))
    glow.setColorAt(0.55, QColor(255, 194, 118, 26))
    glow.setColorAt(1.0, QColor(255, 188, 108, 0))
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(glow))
    p.drawEllipse(QPointF(ax, ay), LANTERN_GLOW_R, LANTERN_GLOW_R)

    # 灯穗（先画，下收口压住它的根）：一个金结，三缕
    knot_y = ay + LANTERN_HALF_H + 1.8
    p.setPen(QPen(OUTLINE, 1.1, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(LANTERN_GOLD)
    p.drawEllipse(QPointF(ax, knot_y), 1.5, 1.4)
    p.setPen(QPen(LANTERN_FRAME, 1.1, Qt.SolidLine, Qt.RoundCap))
    p.setBrush(Qt.NoBrush)
    end = knot_y + 3.6
    p.drawLine(QPointF(ax, knot_y + 1.0), QPointF(ax, end))
    p.drawLine(QPointF(ax, knot_y + 1.0), QPointF(ax - 1.7, end - 0.7))
    p.drawLine(QPointF(ax, knot_y + 1.0), QPointF(ax + 1.7, end - 0.7))

    # 提环
    p.setPen(QPen(OUTLINE, 1.1, Qt.SolidLine, Qt.RoundCap))
    p.drawEllipse(QPointF(ax, ay - LANTERN_HALF_H - 2.6), 1.2, 1.3)

    # 灯面：当中暖白，边上透出暖黄
    face = QRadialGradient(QPointF(ax - 0.8, ay - 1.0), LANTERN_HALF_H * 1.2)
    face.setColorAt(0.0, LANTERN_FACE)
    face.setColorAt(1.0, LANTERN_FACE_EDGE)
    body = QPainterPath()
    body.addEllipse(QPointF(ax, ay), LANTERN_HALF_W, LANTERN_HALF_H)
    p.setBrush(QBrush(face))
    p.setPen(QPen(OUTLINE, 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(body)

    # 骨架：三道竖棱，裁在灯面里，看得出是撑起来的
    p.save()
    p.setClipPath(body)
    p.setPen(QPen(LANTERN_RIB, 0.9, Qt.SolidLine, Qt.RoundCap))
    p.setBrush(Qt.NoBrush)
    for rx in (1.6, 3.2):
        p.drawEllipse(QPointF(ax, ay), rx, LANTERN_HALF_H)
    p.drawLine(QPointF(ax, ay - LANTERN_HALF_H), QPointF(ax, ay + LANTERN_HALF_H))
    p.restore()

    # 上下收口
    p.setBrush(LANTERN_FRAME)
    p.setPen(QPen(OUTLINE, 1.3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawRoundedRect(QRectF(ax - 2.7, ay - LANTERN_HALF_H - 1.0, 5.4, 2.0), 0.9, 0.9)
    p.drawRoundedRect(QRectF(ax - 2.4, ay + LANTERN_HALF_H - 1.0, 4.8, 2.0), 0.9, 0.9)

    p.restore()
    return True


register_painter("red_scarf", draw_red_scarf, _guess_scarf)
register_painter("santa_hat", _paint_hat)
register_painter("lantern", draw_head_lantern)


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

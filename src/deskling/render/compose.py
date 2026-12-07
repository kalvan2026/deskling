"""合成一帧：地面阴影 + 造型（+ 手持道具 + 节日配饰）。"""

from typing import Optional

from PySide6.QtCore import QLineF
from PySide6.QtGui import QColor, QPainter, QPainterPath

from deskling.characters.base import Character
from deskling.layout import ART_DX, ART_DY, GROUND
from deskling.render.accessories import HEAD_WORN, draw_accessory
from deskling.render.parts import GRIP
from deskling.render.primitives import ell, no_pen, pen, rrect

# ---- 手持道具的配色（固定配色，描边跟角色走）----
BOOK_COVER = (108, 146, 255)  # 书皮：和领结、项圈同一个蓝
PAGE = (255, 253, 248)  # 书页：暖白
PAGE_LINE = (198, 186, 178)  # 页上的字
WOOD = (222, 178, 118)  # 扫帚把：浅木色
STRAW = (206, 116, 84)  # 笤帚苗：高粱红
BAND = (255, 253, 248)  # 扎笤帚的箍
PROP_OUTLINE = (90, 70, 58)  # 角色配色里没有 out 时，道具的描边用配饰那个暖褐

BOOK_POS = (108.0, 100.0)  # 摊开的小书：书脊底端落在地上的位置（画面坐标）
BROOM_LEAN = 20.0  # 扫帚往身后斜的角度，笤帚苗探到身前的地上；prop_rot 在这之上绕握点摆


def draw_pet(
    p: QPainter, character: Character, pose: dict, variant: str, accessory: Optional[str] = None
) -> None:
    """在逻辑画布上画完整的一帧（阴影 + 桌宠）。

    角色按画面坐标画（地面 y = GROUND），先整体平移进画布中央：旋转、跳跃、
    甩尾巴的余量都留在画布里，不再被边缘裁掉。

    ``pose["prop"]`` 是手持道具名（``book`` / ``broom``）。它在角色之后、同一个
    变换里画：位置相对脚底支点固定，跟着一起呼吸和摇摆；朝右画，朝左的帧靠
    精灵图缓存镜像。姿态里没有这个键（老姿势）就什么都不画。

    ``accessory`` 是节日配饰名（比如 ``santa_hat``）。它画在最上层、同一个
    变换里，所以跟着一起呼吸和歪头。趴着睡觉时不戴（睡着就不戴帽子了），
    角色没登记帽子落点（``hat_anchor``）的也不戴。戴在头上的（``HEAD_WORN``）
    还跟着点头、仰起一起动；围巾围在脖子上，头动它不动。
    """
    p.translate(ART_DX, ART_DY)
    # 阴影(不随旋转/跳跃)
    lift = max(0.0, -pose["dy"])
    shadow = QColor(40, 34, 40)
    shadow.setAlpha(max(18, 46 - int(lift * 3)))
    no_pen(p)
    p.setBrush(shadow)
    ell(p, 62, GROUND + 3, 42 - lift * 0.6, 5.5)

    p.save()
    p.translate(62, GROUND)
    p.rotate(pose["rot"])
    p.translate(0, pose["dy"])
    p.scale(1.0, pose["br"])
    p.translate(-62, -GROUND)
    character.draw(p, pose, variant)
    prop = pose.get("prop")
    if prop:
        draw_prop(p, prop, pose, character.variant(variant).palette)
    anchor = character.hat_anchor
    if accessory and anchor is not None and not pose["lying"]:
        if accessory in HEAD_WORN:
            _with_head(p, character, pose)
        draw_accessory(p, accessory, anchor[0], anchor[1])
    p.restore()


def _with_head(p: QPainter, character: Character, pose: dict) -> None:
    """把画笔挪到「头现在待的地方」，戴在头上的配饰跟着点头、仰起一起动。

    和角色画头时做的是同一个变换：绕头心（``head_pivot``）转 ``head_rot`` 度，
    再下沉 ``head_dy`` 像素，所以帽子始终贴在头顶上。老姿势没有这两个键，
    这里就什么都不做；没登记头心的角色（团子没有分开的头）只跟着上下挪。
    """
    drop = pose.get("head_dy", 0.0)
    tilt = pose.get("head_rot", 0.0)
    if not (drop or tilt):
        return
    pivot = character.head_pivot
    if pivot is None:
        p.translate(0.0, drop)
        return
    px, py = pivot
    p.translate(px, py + drop)
    p.rotate(tilt)
    p.translate(-px, -py)


# ---------------------------------------------------------------- 手持道具
def draw_prop(p: QPainter, name: str, pose: dict, pal) -> bool:
    """把姿态里的手持道具画在角色前面。不认识的名字什么都不画。

    ``pal`` 是角色这个形态的配色：道具的描边取它的 ``out``，和角色是一套；
    没有这个键的角色用配饰的暖褐描边。
    """
    outline = tuple(pal.get("out") or PROP_OUTLINE)
    if name == "book":
        draw_book(p, BOOK_POS[0], BOOK_POS[1], outline)
        return True
    if name == "broom":
        # 握点就是角色把前爪伸过来的地方（parts.GRIP），扫的时候绕着它摆
        draw_broom(p, GRIP[0], GRIP[1], pose.get("prop_rot", 0.0), outline)
        return True
    return False


def _book_shape(w: float, h: float) -> QPainterPath:
    """一本摊开的书（从正面斜着看）：两页微微鼓起，中间书脊凹下去，底边是平的。"""
    path = QPainterPath()
    path.moveTo(-w, -h)
    path.quadTo(-w * 0.5, -h - 2.8, 0.0, -h * 0.4)
    path.quadTo(w * 0.5, -h - 2.8, w, -h)
    path.lineTo(w, 1.4)
    path.quadTo(0.0, 3.6, -w, 1.4)
    path.closeSubpath()
    return path


def draw_book(p: QPainter, bx: float, by: float, outline) -> None:
    """摊开的小书，书脊底端在 (bx, by)：蓝色的皮，暖白的页，页上两行字。"""
    w, h = 18.0, 10.5
    p.save()
    p.translate(bx, by)
    p.setBrush(QColor(*BOOK_COVER))
    pen(p, outline, 2.0)
    p.drawPath(_book_shape(w, h))
    p.translate(0.0, -0.9)
    p.setBrush(QColor(*PAGE))
    pen(p, outline, 1.3)
    p.drawPath(_book_shape(w - 1.7, h - 0.3))
    # 书脊
    pen(p, outline, 1.3)
    p.drawLine(QLineF(0.0, -h * 0.4 + 0.2, 0.0, 1.9))
    # 两页各两行字，跟着页面的坡度走
    pen(p, PAGE_LINE, 1.1)
    for side in (-1.0, 1.0):
        for k in range(2):
            outer = -h + 4.6 + 2.5 * k
            inner = -h * 0.4 + 3.9 + 2.5 * k
            p.drawLine(QLineF(side * (w - 5.4), outer, side * 3.4, inner))
    p.restore()


def draw_broom(p: QPainter, gx: float, gy: float, swing: float, outline) -> None:
    """小扫帚：一根圆头短把 + 扎着箍的红笤帚苗。握点在 (gx, gy)；把子往身后斜
    BROOM_LEAN 度，苗子落在身前的地上。``swing`` 是绕握点摆动的角度（姿态里的
    ``prop_rot``，正值往身前扫）。"""
    p.save()
    p.translate(gx, gy)
    p.rotate(-BROOM_LEAN - swing)
    # 笤帚苗(先画, 把插进去)
    straw = QPainterPath()
    straw.moveTo(-2.9, 12.4)
    straw.lineTo(2.9, 12.4)
    straw.lineTo(6.1, 21.4)
    straw.quadTo(0.0, 23.4, -6.1, 21.4)
    straw.closeSubpath()
    p.setBrush(QColor(*STRAW))
    pen(p, outline, 2.0)
    p.drawPath(straw)
    # 几根苗，看得出是扫帚不是刷子
    pen(p, outline, 1.0)
    for x in (-2.6, 0.6, 3.4):
        p.drawLine(QLineF(x * 0.55, 15.6, x, 20.8))
    # 把
    pen(p, outline, 5.2)
    p.drawLine(QLineF(0.0, -5.2, 0.0, 13.6))
    pen(p, WOOD, 3.0)
    p.drawLine(QLineF(0.0, -5.2, 0.0, 13.6))
    # 箍
    p.setBrush(QColor(*BAND))
    pen(p, outline, 1.5)
    rrect(p, -3.1, 12.0, 3.1, 15.2, 1.3)
    p.restore()

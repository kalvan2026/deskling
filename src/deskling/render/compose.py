"""合成一帧：地面阴影 + 造型（+ 手持道具 + 配饰）。"""

import contextlib
import weakref
from typing import Dict, List, NamedTuple, Optional, Tuple

from PySide6.QtCore import QLineF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap

from deskling.characters import accessories as registry
from deskling.characters.accessories import (
    FOLLOW_BODY,
    FOLLOW_HEAD,
    FOLLOW_NECK,
    HAT_DROP_MAX,
    SCARF_DROP_MAX,
    SCARF_FOLLOW_FROM,
    SCARF_FOLLOW_FULL,
    SLOT_FACE,
    Piece,
)
from deskling.characters.base import Character
from deskling.layout import ART_DX, ART_DY, GROUND, SH, SW
from deskling.render import accessories as painting
from deskling.render.accessories import Shape
from deskling.render.parts import GRIP
from deskling.render.poses import POSES
from deskling.render.primitives import ell, no_pen, pen, rrect

# ---- 手持道具的配色（固定配色，描边跟角色走）----
BOOK_COVER = (108, 146, 255)  # 书皮：和领结、项圈同一个蓝
PAGE = (255, 253, 248)  # 书页：暖白
PAGE_LINE = (198, 186, 178)  # 页上的字
WOOD = (222, 178, 118)  # 扫帚把：浅木色
STRAW = (206, 116, 84)  # 笤帚苗：高粱红
BAND = (255, 253, 248)  # 扎笤帚的箍
FLAG_CLOTH = (238, 120, 100)  # 旗面：暖珊瑚红，一小片旗子也要是暖的
PROP_OUTLINE = (90, 70, 58)  # 角色配色里没有 out 时，道具的描边用配饰那个暖褐

BOOK_POS = (108.0, 100.0)  # 摊开的小书：书脊底端落在地上的位置（画面坐标）
FLAG_POS = (124.0, 100.0)  # 守旗的小旗：杆脚插在地上的位置，在它面前偏右一点
BROOM_LEAN = 20.0  # 扫帚往身后斜的角度，笤帚苗探到身前的地上；prop_rot 在这之上绕握点摆

# 跟头规则的常数（帽子最多跟下沉多少、围巾从头低多少起跟着动……）在登记表
# characters/accessories.py 里，这里再导出一份：HAT_DROP_MAX、SCARF_FOLLOW_FROM、
# SCARF_FOLLOW_FULL、SCARF_DROP_MAX


def draw_pet(
    p: QPainter,
    character: Character,
    pose: dict,
    variant: str,
    accessory: Optional[str] = None,
    accessories=None,
) -> None:
    """在逻辑画布上画完整的一帧（阴影 + 桌宠）。

    角色按画面坐标画（地面 y = GROUND），先整体平移进画布中央：旋转、跳跃、
    甩尾巴的余量都留在画布里，不再被边缘裁掉。

    ``pose["prop"]`` 是手持道具名（``book`` / ``broom`` / ``flag``）。它在角色之后、同一个
    变换里画：位置相对脚底支点固定，跟着一起呼吸和摇摆；朝右画，朝左的帧靠
    精灵图缓存镜像。姿态里没有这个键（老姿势）就什么都不画。

    ``accessory`` 是一件配饰（配饰 id，比如 ``santa_hat``）；``accessories``
    是一串（配饰 id、``{位置: id}`` 或配饰本身都行），两样一起给就合起来戴。
    哪件戴在哪儿、跟不跟着头动、同一个位置留哪件，都由登记表
    ``characters/accessories.py`` 说了算（见 ``resolve``）。每件画在最上层：
    戴在头上的（``FOLLOW_HEAD``）在身子的同一个变换里，跟着一起呼吸和摇摆，
    点头、仰起也跟着头动；围巾（``FOLLOW_NECK``）点头、仰起时不动，头低下去
    （叼东西）时跟着挪一部分，免得带子横在脸上；小灯笼那种（``FOLLOW_NONE``）
    是挂在头顶上方的，钉在画布上、始终竖着，身子在底下摇。趴着睡觉时一律不戴
    （睡着就不戴帽子了）。没登记落点的角色照样戴得上：落点按它站着的样子
    量出来（见 ``_shape``）。用图元拼的配饰里标了 ``under`` 的那几个画在角色后面
    （只对只跟身子的那种管用：背包的包身、披风），其余的照旧画在最上层。
    """
    p.translate(ART_DX, ART_DY)
    # 阴影(不随旋转/跳跃)
    lift = max(0.0, -pose["dy"])
    shadow = QColor(40, 34, 40)
    shadow.setAlpha(max(18, 46 - int(lift * 3)))
    no_pen(p)
    p.setBrush(shadow)
    ell(p, 62, GROUND + 3, 42 - lift * 0.6, 5.5)

    worn = worn_items(character, variant, pose, accessory, accessories)
    pal = character.variant(variant).palette
    p.save()
    _body(p, pose)
    for item, spot in worn:
        # 背包那种（只跟身子）的包身、披风画在角色后面：同一个身子的变换里，先画
        if spot.under and item.follow == FOLLOW_BODY:
            p.save()
            _place(p, spot)
            ax, ay = spot.anchor
            painting.draw_pieces(p, spot.under, ax, ay, pal, under=True)
            p.restore()
    character.draw(p, pose, variant)
    prop = pose.get("prop")
    if prop:
        draw_prop(p, prop, pose, pal)
    p.restore()
    for item, spot in worn:
        p.save()
        if item.follow == FOLLOW_HEAD:
            _body(p, pose)
            _with_head(p, character, pose)
        elif item.follow == FOLLOW_NECK:
            _body(p, pose)
            _with_scarf(p, character, pose)
        elif item.follow == FOLLOW_BODY:
            _body(p, pose)
        _place(p, spot)
        ax, ay = spot.anchor
        if spot.front is not None:
            # 有画在角色后面的图元的：这一遍只画前面的那几个（后面的已经在角色底下画过）
            painting.draw_pieces(p, spot.front, ax, ay, pal)
        else:
            # 尺寸总是递给画法：估出来的、登记过的，或者（用图元拼的）图元和这个形态的配色
            spot.painter.draw(p, ax, ay, spot.params)
        p.restore()


def _place(p: QPainter, spot: "_Spot") -> None:
    """把画笔挪到这件配饰的落点上，要缩放的绕着落点缩。"""
    ax, ay = spot.anchor
    if spot.scale != 1.0:
        p.translate(ax, ay)
        p.scale(spot.scale, spot.scale)
        p.translate(-ax, -ay)


def _body(p: QPainter, pose: dict) -> None:
    """身子的变换：绕脚底支点转 ``rot`` 度、上下挪 ``dy``、再按 ``br`` 压扁（呼吸）。
    角色和戴在身上的配饰都在这个变换里画。"""
    p.translate(62, GROUND)
    p.rotate(pose["rot"])
    p.translate(0, pose["dy"])
    p.scale(1.0, pose["br"])
    p.translate(-62, -GROUND)


class _Spot(NamedTuple):
    """一件配饰在这一帧里落在哪儿。"""

    anchor: Tuple[float, float]
    scale: float
    params: painting.Params  # 这个角色身上它的尺寸；估出来的也算，画法用不上可以不看
    painter: painting.Painter
    under: Optional[Tuple[Piece, ...]] = None  # 画在角色后面的那几个图元（没有就是 None）
    front: Optional[Tuple[Piece, ...]] = None  # 有后面那几个时，照旧画在最上层的其余图元


def worn_items(
    character: Character,
    variant: str,
    pose: dict,
    accessory: Optional[str] = None,
    accessories=None,
) -> Tuple[Tuple[registry.Accessory, _Spot], ...]:
    """这一帧身上实际画出来的配饰和各自的落点，按画的先后（层级低的在前）。

    不认识的配饰、画不出来的（没有画法也没有图元），都跳过。趴着的帧只留
    ``worn_lying`` 的。``accessories`` 可以是一个 id、一串 id，也可以是 ``{位置: 配饰 id}``。
    精灵图库画之前先问这一句：一件也戴不上（没登记落点、没有画法）就不另画一份。
    """
    items = registry.resolve(registry.ids_of(accessory, accessories))
    if pose["lying"]:
        items = tuple(item for item in items if item.worn_lying)
    out: List[Tuple[registry.Accessory, _Spot]] = []
    for item in items:
        painter = painting.painter_of(item)
        if painter is None:
            continue
        spot = _spot(character, variant, item, painter)
        if spot is not None:
            out.append((item, spot))
    return tuple(out)


def _spot(
    character: Character, variant: str, item: registry.Accessory, painter: painting.Painter
) -> Optional[_Spot]:
    """这件配饰在这个角色身上的落点和尺寸。

    登记了落点就用登记的；没登记就用角色登记的头顶（``hat_anchor``）再挪 ``offset``；
    连头顶都没登记的角色，量一量它站着的样子，取头顶最宽那一行的中心当头顶
    （架在眼睛上的那种取头顶往下小半截，脸的那一带）。尺寸（围巾带那些数）同理：
    没登记的就照轮廓估一份。用图元拼的配饰把图元和这个形态的配色一起交给画法。
    """
    fit = item.fit(character.id)
    base = character.hat_anchor
    guessed = not fit.params and painter.guess is not None
    shape: Optional[Shape] = None
    if fit.anchor is None and (base is None or guessed):
        shape = _shape(character, variant)
        if base is None:
            base = (
                (shape.head_cx, shape.top + (shape.bottom - shape.top) * painting.SHAPE_FACE_AT)
                if item.slot == SLOT_FACE
                else (shape.head_cx, shape.top)
            )
    if fit.anchor is not None:
        ax, ay = fit.anchor
    else:
        ax, ay = base[0] + fit.offset[0], base[1] + fit.offset[1]
    params = fit.params or None  # 没登记尺寸的就是 None（画法用不上参数的不看它）
    under = front = None
    if painter is painting.pieces_painter():
        pieces = item.pieces(character.id)
        if not pieces:
            return None  # 这个角色没有它的图样：宁可不戴
        params = (pieces, character.variant(variant).palette)  # 图元和配色一起交给画法
        under = tuple(piece for piece in pieces if piece.under)
        if under and item.follow == FOLLOW_BODY:
            # 只有只跟身子的那几种和角色在同一个身子的变换里，画得到它后面；戴在头上、脖子上、
            # 钉在原地的标了 under 也照旧画在最上层（不然图元全标了 under 的那件一笔都不画）
            under, front = under, tuple(piece for piece in pieces if not piece.under)
    elif guessed:
        params = painter.guess(shape, ax, ay)
    return _Spot((float(ax), float(ay)), float(fit.scale), params, painter, under, front)


# 量过的轮廓，按画法记（同一个角色的同一个画法只量一回）。画法没了，量过的也跟着扔
_SHAPES: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()
_EMPTY_SHAPE = Shape(20.0, 100.0, 62.0, 62.0, 30.0)  # 什么都画不出来的角色：按一只普通团子算


def _shape(character: Character, variant: str) -> Shape:
    """量一量这个角色站着的样子（画面坐标）：画一帧不戴配饰的发呆像，
    看轮廓的头顶、脚底在哪儿，头顶那一带和身子中段各有多宽。"""
    cache = _SHAPES.get(character.draw)
    if cache is None:
        cache = {}
        with contextlib.suppress(TypeError):  # 这个画法没法做弱引用：那就每次都量
            _SHAPES[character.draw] = cache
    hit = cache.get(variant)
    if hit is not None:
        return hit
    pixmap = QPixmap(SW, SH)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    draw_pet(painter, character, POSES["idle"][0], variant)
    painter.end()
    image = pixmap.toImage()
    bits, stride = image.constBits(), image.bytesPerLine()
    spans: Dict[int, Tuple[int, int]] = {}
    for y in range(image.height()):
        row = y * stride
        xs = [x for x in range(image.width()) if bits[row + x * 4 + 3] >= 128]
        if xs:
            spans[y] = (xs[0], xs[-1])
    if not spans:
        return _EMPTY_SHAPE
    top, bottom = min(spans), max(spans)
    height = max(1, bottom - top)
    head_rows = range(top, top + int(height * painting.SHAPE_HEAD_BAND) + 1)
    head = max((spans[y] for y in head_rows if y in spans), key=lambda s: s[1] - s[0])
    body_y = min(spans, key=lambda y: abs(y - (top + height * painting.SHAPE_BAND_AT)))
    body = spans[body_y]
    shape = Shape(
        top - ART_DY,
        bottom - ART_DY,
        (head[0] + head[1]) / 2.0 - ART_DX,
        (body[0] + body[1]) / 2.0 - ART_DX,
        (body[1] - body[0]) / 2.0,
    )
    cache[variant] = shape
    return shape


def _with_scarf(p: QPainter, character: Character, pose: dict) -> None:
    """头低下去时让围巾跟着挪一部分。

    围巾带贴着头的下缘，头一低（叼东西、吃东西）带子就横在脸上。所以头低过
    ``SCARF_FOLLOW_FROM`` 之后，围巾按比例跟着头下沉、前倾：头低到
    ``SCARF_FOLLOW_FULL`` 时比例是 1，和头做同一个变换（见 ``_with_head``），
    带子又贴回下巴底下。下沉最多跟 ``SCARF_DROP_MAX``（再低就贴到画布底边了）。
    点头、仰头那种小幅度的头动（老姿势）这里什么都不做，
    围巾照旧不动。没登记头心的角色（团子没有分开的头，围巾是围在身子上的）
    也没有头可跟：围巾留在原处。
    """
    drop = pose.get("head_dy", 0.0)
    if drop <= SCARF_FOLLOW_FROM:
        return
    k = min(1.0, (drop - SCARF_FOLLOW_FROM) / (SCARF_FOLLOW_FULL - SCARF_FOLLOW_FROM))
    down = min(drop, SCARF_DROP_MAX) * k
    pivot = character.head_pivot
    if pivot is None:
        return
    px, py = pivot
    p.translate(px, py + down)
    p.rotate(pose.get("head_rot", 0.0) * k)
    p.translate(-px, -py)


def _with_head(p: QPainter, character: Character, pose: dict) -> None:
    """把画笔挪到「头现在待的地方」，戴在头上的配饰跟着点头、仰起一起动。

    和角色画头时做的是同一个变换：绕头心（``head_pivot``）转 ``head_rot`` 度，
    再下沉 ``head_dy`` 像素，所以帽子始终贴在头顶上。老姿势没有这两个键，
    这里就什么都不做；没登记头心的角色（团子没有分开的头）只跟着上下挪，
    最多挪 ``HAT_DROP_MAX``。
    """
    drop = pose.get("head_dy", 0.0)
    tilt = pose.get("head_rot", 0.0)
    if not (drop or tilt):
        return
    pivot = character.head_pivot
    if pivot is None:
        p.translate(0.0, min(drop, HAT_DROP_MAX))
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
    if name == "flag":
        draw_flag(p, FLAG_POS[0], FLAG_POS[1], outline)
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


def draw_flag(p: QPainter, fx: float, fy: float, outline) -> None:
    """插在身前地上的一面小旗：细杆子立起来，顶上一小片三角旗，微微飘着。
    守着专注的角落用的——它守旗，你安心干活。杆脚在 (fx, fy)。"""
    p.save()
    p.translate(fx, fy)
    # 杆子：从地面直直立起来
    pen(p, outline, 1.8)
    p.drawLine(QLineF(0.0, 0.0, 0.0, -30.0))
    # 旗面：一小片三角旗，从杆顶往旁边展开，斜边带一点弧（像有风）
    cloth = QPainterPath()
    cloth.moveTo(0.0, -30.0)
    cloth.quadTo(9.0, -29.2, 17.0, -24.6)
    cloth.lineTo(0.0, -19.0)
    cloth.closeSubpath()
    p.setBrush(QColor(*FLAG_CLOTH))
    pen(p, outline, 1.4)
    p.drawPath(cloth)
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

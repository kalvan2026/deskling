"""梦境泡泡：它睡着的时候，头顶偶尔冒出一个小梦泡，里面是今天一起做过的一件小事。

梦的内容只来自本地记下的那几个数（:mod:`deskling.behavior.stats` 的 ``DayStat``）
和两件当天的事（叼回来东西、吃过东西），不看别的，不出声，不挡视线。
同一个梦一晚只做一次；梦哪一件由 :func:`pick_dream` 定，这里只管画。

泡泡是一朵云：几个圆并起来的轮廓，暖白底、淡褐描边，整体略透明；
下面三个越来越小的圆连向它的头，表示「这是它做的梦」。里面的小画面全部用
画笔的基本图形画成（圆、弧线、路径），不依赖字体里的 emoji。颜色都取自
DESIGN.md 的那一套暖色，描边是气泡的暖褐 (90, 70, 58)。

 ``(x, y)`` 传进来的是泡泡的中心；``now`` 是单调时钟的秒数。这里不碰窗口，
也不改变调用方的画笔状态（进来先 save，走前 restore）。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
    QTransform,
)

# 泡泡的大小（逻辑像素，云朵本身，不含下面的小圆）。依据：桌宠窗口宽 186、头顶留了
# 88 像素给气泡（layout.BUBBLE_AREA）。云朵宽 76，居中在头顶时两边各剩 55，贴着屏幕边
# 也出不了窗口；高 56，加上下面三个小圆（离中心最远 46），比 88 的气泡区矮一截——
# 中心放在气泡区正中偏上（离窗口顶 40 左右），上不下到 10、下不越过 87，盖不到脑袋。
# 里面最宽的画面是 5 个番茄加一个「+」，要 48 × 30 的位置，云朵扣掉描边放得下。
DREAM_W, DREAM_H = 76.0, 56.0
DREAM_FLOAT_PX = 1.2  # 上下浮动的幅度：很小，看得出是飘着的就行
DREAM_FLOAT_SEC = 2.4  # 浮动一个来回要几秒
DREAM_OPACITY = 0.86  # 整体的不透明度：不到 1，后面的东西透得出来
DREAM_MARGIN = 2.0  # dream_rect 比实际画到的多留的一圈（描边的一半 + 抗锯齿的边）

DREAM_KINDS = ("pomodoro", "night", "pat", "chat", "fetch", "feed", "echo")
ECHO_CHANCE = 1.0 / 3.0  # 等待期里，大约每三个梦里有一个是那个剪影
PAT_MIN = 5  # 这天被摸够这么多下，才会梦到摸头
MAX_MOTIF = 5  # 画面里同一样东西最多画几个

LINE = QColor(90, 70, 58)  # 描边的暖褐（colors.primary，和气泡一个颜色）
PAPER = QColor(255, 253, 248)  # 泡泡的底（colors.neutral）
CREAM = QColor(255, 240, 222)  # fur-cream：手、屏幕、鱼头的底
RED = QColor(228, 86, 86)  # 圣诞帽的红：番茄
GREEN = QColor(62, 104, 82)  # post-green：番茄的叶
GOLD = QColor(240, 186, 88)  # 小灯笼收口的金：星星
YELLOW = QColor(255, 224, 112)  # fur-yellow：月亮
ORANGE = QColor(247, 155, 78)  # fur-orange：叼回来的叶子
LEAF_VEIN = QColor(198, 68, 72)  # 围巾垂下来那截的红：叶脉
CHAT_FILL = QColor(255, 243, 226)  # 设置窗口悬停的暖色：小对话气泡的底
HEART_FILL = QColor(255, 100, 130)
HEART_STROKE = QColor(210, 60, 90)
SHADOW = QColor(70, 58, 52)  # 剪影（colors.secondary）
PEN_PX = 1.4  # 泡泡描边的宽度，和头顶气泡一样
DETAIL_PX = 1.1  # 里面小画面的描边


@dataclass(frozen=True)
class Dream:
    """一个梦。``kind`` 是 DREAM_KINDS 之一；``count`` 是画面里要重复画几个。

    只有 ``pomodoro`` 用得上 ``count``：那天一起专注了几个番茄钟（真实的个数，
    不截断；画面里最多画 5 个，超过就在旁边画一个「+」）。别的梦不重复画东西，
    留 0 就行。
    """

    kind: str
    count: int = 0


# ---------------------------------------------------------------- 选哪个梦
def _count(value: Any) -> int:
    """从当天的记录里取一个非负整数。取不出来、不是数，都当 0。"""
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _dreamable(day: Any, fetched: bool, fed: Any) -> List[Dream]:
    """今天有哪些事可以梦，按「先梦哪一件」排好。"""
    out: List[Dream] = []
    if day is not None:
        pomodoros = _count(getattr(day, "pomodoros", 0))
        if pomodoros > 0:
            out.append(Dream("pomodoro", pomodoros))
        if _count(getattr(day, "night", 0)) > 0:
            out.append(Dream("night"))
        if _count(getattr(day, "pats", 0)) >= PAT_MIN:
            out.append(Dream("pat"))
        if _count(getattr(day, "chats", 0)) > 0:
            out.append(Dream("chat"))
    if fetched:
        out.append(Dream("fetch"))
    if _count(fed) > 0:
        out.append(Dream("feed"))
    return out


def pick_dream(
    day: Any,
    *,
    echo: bool = False,
    fetched: bool = False,
    fed: int = 0,
    used: Iterable[str] = (),
    rng: Any = None,
) -> Optional[Dream]:
    """挑一个今晚还没做过的梦。没有可梦的就返回 None。

    ``day`` 是当天的 ``DayStat``（可能为 None）。先梦一起专注过的番茄钟，再是
    一起熬过的夜、被摸了很多下、聊过天、叼回来东西、吃过东西——取第一件还没梦过的。
    ``used`` 是这一晚已经梦过的种类，不重复；都梦过了返回 None。

    ``echo=True`` 是剧情的等待期：它有事没告诉你，所以「偶尔」会梦到那个剪影。
    掷骰子的是 ``rng``（一个 ``random.Random``）：大约每三个梦里有一个是它，而且
    一晚只出现一次。没有 ``rng`` 就不掷骰子——不随机的时候宁可不多梦，照旧梦
    当天那件事，同样的输入总得到同样的梦。当天一件可梦的事都没有时，也不为了
    剪影硬造一个梦出来（调用方可以拿前一天的数据再问一次）。
    """
    done = {str(kind) for kind in (used or ())}
    left = [dream for dream in _dreamable(day, fetched, fed) if dream.kind not in done]
    if not left:
        return None
    if echo and "echo" not in done and rng is not None and float(rng.random()) < ECHO_CHANCE:
        return Dream("echo")
    return left[0]


# ---------------------------------------------------------------- 几块不动的形状
# 云朵由这几个椭圆并起来：(x, y, 宽, 高)，坐标相对泡泡的中心。中间一个大椭圆，四周五个鼓包。
_CLOUD: Sequence[QRectF] = (
    QRectF(-30.0, -16.0, 60.0, 44.0),
    QRectF(-38.0, -6.0, 24.0, 24.0),
    QRectF(14.0, -6.0, 24.0, 24.0),
    QRectF(-27.0, -25.0, 25.0, 25.0),
    QRectF(2.0, -25.0, 25.0, 25.0),
    QRectF(-11.0, -28.0, 22.0, 22.0),
)
# 下面连向它的头的三个小圆：(圆心 x, 圆心 y, 直径)，一个比一个小。
_TRAIL: Sequence[Tuple[float, float, float]] = (
    (5.0, 34.0, 7.0),
    (-2.0, 40.5, 4.6),
    (1.5, 45.0, 2.8),
)
# 里面的画面只画在这块圆角矩形里（画的时候还会再和云朵的轮廓求交，碰不到描边）。
_STAGE = QRectF(-25.0, -15.0, 50.0, 34.0)
# 手指：(离手掌中心的横向偏移, 指尖的纵向位置)。中指最长。
_FINGERS: Sequence[Tuple[float, float]] = ((-4.9, -3.5), (-1.65, -5.8), (1.6, -4.8), (4.85, -1.6))
_HAND = QPointF(-10.0, 8.0)  # 手掌的中心

_fixed: Dict[str, QPainterPath] = {}


def _ellipse(cx: float, cy: float, rx: float, ry: float) -> QPainterPath:
    path = QPainterPath()
    path.addEllipse(QRectF(cx - rx, cy - ry, rx * 2.0, ry * 2.0))
    return path


def _rounded(rect: QRectF, radius: float) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    return path


def _capsule(cx: float, cy: float, w: float, h: float, degrees: float = 0.0) -> QPainterPath:
    """以 (cx, cy) 为中心的胶囊（两头是半圆的长条），可以整体转一个角度。"""
    path = _rounded(QRectF(-w / 2.0, -h / 2.0, w, h), min(w, h) / 2.0)
    if degrees:
        path = QTransform().rotate(degrees).map(path)
    path.translate(cx, cy)
    return path


def _union(shapes: Sequence[QPainterPath]) -> QPainterPath:
    """几个形状并成一条轮廓。Qt 算并集时会把曲线拉成很短的折线，误差不到 0.2 像素。"""
    path = QPainterPath(shapes[0])
    for shape in shapes[1:]:
        path = path.united(shape)
    return path


def _fixed_path(key: str, build: Callable[[], QPainterPath]) -> QPainterPath:
    """不随时间变的路径只算一次：并集、交集不便宜，却每帧都要用。"""
    path = _fixed.get(key)
    if path is None:
        path = build()
        if len(_fixed) > 16:
            _fixed.clear()
        _fixed[key] = path
    return path


def _cloud_path() -> QPainterPath:
    def build() -> QPainterPath:
        return _union(
            [
                _ellipse(r.center().x(), r.center().y(), r.width() / 2.0, r.height() / 2.0)
                for r in _CLOUD
            ]
        )

    return _fixed_path("cloud", build)


def _stage_path() -> QPainterPath:
    """云朵里面能放画面的那块：圆角矩形和云朵轮廓的交集。"""
    return _fixed_path("stage", lambda: _rounded(_STAGE, 9.0).intersected(_cloud_path()))


def _hand_path() -> QPainterPath:
    hx, hy = _HAND.x(), _HAND.y()
    shapes = [_rounded(QRectF(hx - 6.5, hy - 5.0, 13.0, 10.0), 3.2)]  # 手掌
    for fx, tip in _FINGERS:
        shapes.append(_capsule(hx + fx, (tip + hy + 2.0) / 2.0, 2.9, hy + 2.0 - tip))
    shapes.append(_capsule(hx + 8.2, hy + 1.0, 3.0, 9.0, 55.0))  # 大拇指，斜着伸出去
    return _fixed_path("hand", lambda: _union(shapes))


def _bubble_path() -> QPainterPath:
    """小对话气泡：一块圆角矩形，左下角拖一个小尾巴。"""
    body = QRectF(-21.0, -12.0, 42.0, 20.0)
    tail = QPainterPath()
    tail.moveTo(body.left() + 6.0, body.bottom() - 3.0)
    tail.lineTo(body.left() + 4.0, body.bottom() + 5.5)
    tail.lineTo(body.left() + 15.0, body.bottom() - 3.0)
    tail.closeSubpath()
    return _fixed_path("bubble", lambda: _union([_rounded(body, 6.5), tail]))


def _heart_path(cx: float, cy: float, r: float) -> QPainterPath:
    """一颗小爱心：两片圆瓣，两条从瓣的外侧切下来、交到底尖的直边。

    :func:`deskling.render.particles.heart_path` 的两个圆叠在一起、三角形的角也不在
    圆的外侧，直接画会在中间透出白块，所以这里按切线重新拼一颗。
    """
    lx, ly = cx - 0.9 * r, cy - 0.75 * r  # 左瓣的圆心（右瓣和它对称）
    tip = QPointF(cx, cy + 1.75 * r)
    dx, dy = tip.x() - lx, tip.y() - ly
    aiming = math.atan2(dy, dx)  # 圆心指向底尖的方向
    turn = math.acos(min(1.0, r / math.hypot(dx, dy)))  # 切点相对这个方向偏开的角度
    left = QPointF(lx + r * math.cos(aiming + turn), ly + r * math.sin(aiming + turn))
    right = QPointF(2.0 * cx - left.x(), left.y())
    wedge = QPainterPath()
    wedge.moveTo(left)
    wedge.lineTo(right)
    wedge.lineTo(tip)
    wedge.closeSubpath()
    return _union([_ellipse(lx, ly, r, r), _ellipse(2.0 * cx - lx, ly, r, r), wedge])


def _pen(width: float, color: QColor = LINE) -> QPen:
    return QPen(
        color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin
    )


def _paint(p: QPainter, path: QPainterPath, fill: QColor, width: float = DETAIL_PX) -> None:
    """给一块形状填色、描边（描边用气泡的那个暖褐）。"""
    p.setPen(_pen(width))
    p.setBrush(fill)
    p.drawPath(path)


# ---------------------------------------------------------------- 对外的两个入口
def dream_rect(x: float, y: float, scale: float = 1.0) -> QRectF:
    """泡泡可能占到的矩形（逻辑像素）：比实际画到的略大一点，留给别人让位用。

    ``(x, y)`` 是泡泡的中心，``scale`` 是整体缩放。浮动的那一点幅度、下面的小圆、
    描边和抗锯齿的边都算在里面，所以这个矩形以外保证一个像素都没画到。
    """
    s = float(scale)
    box = QRectF(-DREAM_W / 2.0, -DREAM_H / 2.0, DREAM_W, DREAM_H)
    half = PEN_PX / 2.0 + DREAM_MARGIN
    box = box.adjusted(-half, -half, half, half)
    box.setTop(box.top() - DREAM_FLOAT_PX)  # 浮动只沿着上下
    box.setBottom(_TRAIL[-1][1] + _TRAIL[-1][2] / 2.0 + DREAM_MARGIN + DREAM_FLOAT_PX)
    return QRectF(x + box.left() * s, y + box.top() * s, box.width() * s, box.height() * s)


def draw_dream(
    p: QPainter,
    x: float,
    y: float,
    now: float,
    dream: Dream,
    scale: float = 1.0,
    reduced_motion: bool = False,
) -> None:
    """在 ``(x, y)``（泡泡的中心）画一个梦泡。

    ``now`` 是单调时钟的秒数，泡泡靠它轻轻上下浮动（幅度 DREAM_FLOAT_PX，
    DREAM_FLOAT_SEC 一个来回）。``reduced_motion=True`` 时完全不动——换哪个
    ``now`` 来画都是同一张图。``scale`` 是整体缩放（以中心为基准）。
    不认识的 ``kind`` 只画一个空泡泡。
    """
    p.save()
    try:
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setOpacity(p.opacity() * DREAM_OPACITY)  # 调用方自己淡入淡出的话，乘在一起
        bob = 0.0
        if not reduced_motion:
            phase = (float(now) / DREAM_FLOAT_SEC) % 1.0
            bob = DREAM_FLOAT_PX * math.sin(phase * 2.0 * math.pi)
        p.translate(QPointF(float(x), float(y) + bob))
        s = float(scale)
        if s != 1.0:
            p.scale(s, s)

        # 下面连向它的头的三个小圆，从大到小
        p.setPen(_pen(1.1))
        p.setBrush(PAPER)
        for tx, ty, size in _TRAIL:
            p.drawEllipse(QRectF(tx - size / 2.0, ty - size / 2.0, size, size))
        # 云朵
        _paint(p, _cloud_path(), PAPER, PEN_PX)

        # 里面的小画面，只画在云朵里头
        p.save()
        p.setClipPath(_stage_path(), Qt.ClipOperation.IntersectClip)
        _draw_picture(p, dream)
        p.restore()
    finally:
        p.restore()


def _draw_picture(p: QPainter, dream: Dream) -> None:
    kind = str(getattr(dream, "kind", "") or "")
    count = _count(getattr(dream, "count", 0))
    if kind == "pomodoro":
        _picture_pomodoro(p, count)
    elif kind == "night":
        _picture_night(p)
    elif kind == "pat":
        _picture_pat(p)
    elif kind == "chat":
        _picture_chat(p)
    elif kind == "fetch":
        _picture_fetch(p)
    elif kind == "feed":
        _picture_feed(p)
    elif kind == "echo":
        _picture_echo(p)


# ---------------------------------------------------------------- 七个小画面
def _picture_pomodoro(p: QPainter, count: int) -> None:
    """一起专注过的番茄钟：几个小红番茄，各带一片绿叶；超过 5 个，旁边画一个「+」。"""
    more = count > MAX_MOTIF
    shown = max(1, min(MAX_MOTIF, count))
    radius = 3.6 if more else (4.5 if shown >= 4 else 5.4)
    pitch = radius * 2.3
    shift = -3.0 if more else 0.0  # 要给「+」让地方，整串往左挪一点
    cy = 4.0
    for i in range(shown):
        cx = shift + (i - (shown - 1) / 2.0) * pitch
        # 叶子：两片斜着的小椭圆，先画，让番茄压住叶柄
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(GREEN)
        for side in (-1.0, 1.0):
            leaf = QTransform().rotate(side * 34.0).map(_ellipse(0.0, 0.0, 2.5, 1.05))
            leaf.translate(cx + side * radius * 0.42, cy - radius - 0.6)
            p.drawPath(leaf)
        # 番茄
        _paint(p, _ellipse(cx, cy, radius, radius), RED)
    if more:
        px = shift + (shown - 1) / 2.0 * pitch + radius + 4.6
        arm = 2.6
        p.setPen(_pen(DETAIL_PX))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawLine(QPointF(px - arm, cy), QPointF(px + arm, cy))
        p.drawLine(QPointF(px, cy - arm), QPointF(px, cy + arm))


def _picture_night(p: QPainter) -> None:
    """一起熬过的夜：一弯月牙和两颗小星星。"""
    r = 9.5
    moon = _ellipse(-10.0, 2.0, r, r).subtracted(
        _ellipse(-10.0 + r * 0.42, 2.0 - r * 0.40, r * 0.88, r * 0.88)
    )
    _paint(p, moon, YELLOW)
    p.setBrush(GOLD)
    p.drawPath(_star(8.0, -7.0, 4.2))
    p.drawPath(_star(15.5, 6.5, 3.2))


def _star(cx: float, cy: float, r: float) -> QPainterPath:
    """五角星。r 是从中心到尖角的距离。"""
    path = QPainterPath()
    for i in range(10):
        radius = r if i % 2 == 0 else r * 0.42
        angle = -math.pi / 2.0 + i * math.pi / 5.0
        point = QPointF(cx + radius * math.cos(angle), cy + radius * math.sin(angle))
        if i == 0:
            path.moveTo(point)
        else:
            path.lineTo(point)
    path.closeSubpath()
    return path


def _picture_pat(p: QPainter) -> None:
    """被摸了很多下：一只简笔的手，指尖上面一颗小爱心。"""
    _paint(p, _hand_path(), CREAM)
    # 指缝：三道短线，看得出是四根手指并在一起
    hx, hy = _HAND.x(), _HAND.y()
    p.setPen(_pen(0.8, QColor(90, 70, 58, 150)))
    p.setBrush(Qt.BrushStyle.NoBrush)
    for (left_fx, left_tip), (right_fx, right_tip) in zip(_FINGERS, _FINGERS[1:]):
        x = hx + (left_fx + right_fx) / 2.0
        top = hy + max(left_tip, right_tip) + 1.5
        p.drawLine(QPointF(x, top), QPointF(x, hy - 3.0))
    # 爱心：全项目唯一的强调色，只在表达喜欢的时候出现
    p.setPen(_pen(1.0, HEART_STROKE))
    p.setBrush(HEART_FILL)
    p.drawPath(_heart_path(12.0, -2.0, 3.2))


def _picture_chat(p: QPainter) -> None:
    """聊过天：一个小对话气泡，里面三个点。"""
    _paint(p, _bubble_path(), CHAT_FILL)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(LINE)
    for dx in (-9.0, 0.0, 9.0):
        p.drawPath(_ellipse(dx, -2.0, 2.0, 2.0))


def _picture_fetch(p: QPainter) -> None:
    """叼回来一件东西：一片叶子形状的小东西。"""
    leaf = QPainterPath()
    leaf.moveTo(-19.0, 10.0)
    leaf.cubicTo(-12.0, -9.0, 7.0, -13.5, 19.0, -10.0)
    leaf.cubicTo(12.0, 7.0, -7.0, 13.5, -19.0, 10.0)
    _paint(p, leaf, ORANGE)
    # 叶脉：一道主脉，三对短短的侧脉
    p.setPen(_pen(0.9, LEAF_VEIN))
    p.setBrush(Qt.BrushStyle.NoBrush)
    midrib = QPainterPath()
    midrib.moveTo(-17.0, 9.2)
    midrib.quadTo(0.0, -0.5, 17.0, -9.2)
    p.drawPath(midrib)
    for t in (0.3, 0.52, 0.74):
        px = -17.0 + 34.0 * t
        py = 9.2 - 18.4 * t - 3.2 * math.sin(math.pi * t)
        p.drawLine(QPointF(px, py), QPointF(px + 2.6, py + 3.4))
        p.drawLine(QPointF(px, py), QPointF(px + 2.6, py - 3.6))


def _picture_feed(p: QPainter) -> None:
    """吃过东西：一根小鱼骨。"""
    p.setPen(_pen(DETAIL_PX))
    p.setBrush(Qt.BrushStyle.NoBrush)
    spine_y = 2.0
    p.drawLine(QPointF(-12.0, spine_y), QPointF(12.5, spine_y))
    for x in (-6.5, -1.0, 4.5):  # 三对肋骨
        p.drawLine(QPointF(x, spine_y), QPointF(x + 4.6, spine_y - 6.4))
        p.drawLine(QPointF(x, spine_y), QPointF(x + 4.6, spine_y + 6.4))
    # 尾巴
    tail = QPainterPath()
    tail.moveTo(12.5, spine_y)
    tail.lineTo(18.5, spine_y - 5.4)
    tail.lineTo(16.2, spine_y)
    tail.lineTo(18.5, spine_y + 5.4)
    tail.closeSubpath()
    p.setBrush(CREAM)
    p.drawPath(tail)
    # 头：一个空心的小圆，点一只眼
    p.drawPath(_ellipse(-16.6, spine_y, 3.4, 3.4))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(LINE)
    p.drawPath(_ellipse(-18.2, spine_y - 0.6, 0.8, 0.8))


def _picture_echo(p: QPainter) -> None:
    """它有事没告诉你：一块「屏幕」，左边一个看不清是什么的深色剪影，旁边三道弧线。

    只画这些。不写字，不画能让人猜出谜底的细节——剪影就是一团边缘发虚的影子。
    """
    _paint(p, _rounded(QRectF(-20.5, -12.5, 41.0, 26.0), 4.5), CREAM, 1.2)
    # 喊声：从剪影右边传出来，由小到大三道弧线；越远的越淡
    p.setBrush(Qt.BrushStyle.NoBrush)
    for i, radius in enumerate((4.8, 9.0, 13.2)):
        p.setPen(_pen(0.9 + i * 0.2, QColor(90, 70, 58, 255 - i * 45)))
        p.drawArc(
            QRectF(-7.5 - radius, -1.0 - radius, radius * 2.0, radius * 2.0), -50 * 16, 100 * 16
        )
    # 剪影：头、身子、尾巴三团并在一起，边缘是软的
    silhouette = _fixed_path(
        "silhouette",
        lambda: _union(
            [
                _ellipse(-13.0, 1.5, 5.0, 4.0),  # 身子
                _ellipse(-8.6, -3.4, 3.4, 3.2),  # 头
                _ellipse(-18.2, -0.8, 1.8, 1.8),  # 耷着的一小截尾巴
            ]
        ),
    )
    _draw_soft_shape(p, silhouette, SHADOW)


def _draw_soft_shape(p: QPainter, shape: QPainterPath, color: QColor) -> None:
    """把一个形状画成边缘发虚的深色影子：由外到里一层比一层实。"""
    p.setPen(Qt.PenStyle.NoPen)
    for width, alpha in ((3.6, 52), (2.4, 96), (1.2, 150), (0.0, 236)):
        halo = shape
        if width > 0.0:
            stroker = QPainterPathStroker()
            stroker.setWidth(width)
            stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
            stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            halo = stroker.createStroke(shape).united(shape)
        p.setBrush(QColor(color.red(), color.green(), color.blue(), alpha))
        p.drawPath(halo)

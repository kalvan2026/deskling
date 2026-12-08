"""配角与节日小物：蜗牛邮递员「慢慢」、小红灯笼、福字贴。

都是纯绘制函数：只拿一支 QPainter 画画，不认识窗口。窗口层
（ui/npc_window.py、ui/decor_window.py）只管把它们摆到屏幕的哪里、什么时候动。
风格沿用暖色贴纸：一圈深暖色描边、圆头圆角、不用纯黑（数值见 docs/design/DESIGN.md）。

参数不合法（画笔是 None 或没在画、尺寸是负数、相位超出 0~1）时安安静静地
画能画的部分，或者什么都不画，不向调用方抛异常——它们跑在桌宠的绘制回调里，
出错也不能带崩主程序。
"""

from __future__ import annotations

import math
from typing import List, Optional

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)

# ---- 蜗牛「慢慢」的逻辑尺寸（不含脚下那片影子） ----
SNAIL_W = 64
SNAIL_H = 56

# ---- 灯笼的逻辑尺寸：从挂点（绳顶）算到流苏末尾 ----
LANTERN_W = 28
LANTERN_H = 56
LANTERN_ROPE = 16  # 吊绳长度：灯笼本体离「天花板」这么远
LANTERN_SWAY_SEC = 5.4  # 摆一个来回要几秒（慢，不催人注意）
LANTERN_SWAY_DEG = 6.0  # 最多摆开多少度

# 「福」字用楷体、宋体这类带笔锋的字；系统没有就一路往后退，最后交给 Qt 自己挑。
FU_FAMILIES = (
    "Kaiti SC",
    "STKaiti",
    "KaiTi",
    "Songti SC",
    "STSong",
    "SimSun",
    "Noto Serif CJK SC",
    "Source Han Serif SC",
    "PingFang SC",
    "Microsoft YaHei",
    "Noto Sans CJK SC",
)

# ---- 配色：暖色为主，帽子和邮包用小面积的墨绿、皮褐点出「邮递员」 ----
BODY_TOP = QColor(247, 236, 216)  # 身体：浅米色
BODY_BOT = QColor(228, 206, 170)
BODY_LINE = QColor(146, 116, 90)  # 身体描边
SOLE = QColor(206, 182, 146)  # 腹足底边那道稍深的线
SHELL_IN = QColor(232, 186, 138)  # 壳：暖褐
SHELL_MID = QColor(206, 150, 102)
SHELL_OUT = QColor(168, 114, 78)
SHELL_LINE = QColor(118, 80, 54)  # 螺旋纹和壳的描边
HAT = QColor(62, 104, 82)  # 帽身：墨绿
HAT_DARK = QColor(40, 74, 56)  # 帽带、帽檐
HAT_LINE = QColor(26, 50, 36)
BAG_TOP = QColor(190, 126, 78)  # 邮包：皮褐
BAG_BOT = QColor(160, 100, 58)
BAG_FLAP = QColor(150, 94, 54)
BAG_LINE = QColor(100, 60, 36)
GOLD = QColor(246, 202, 96)  # 帽徽、灯笼的上下收口
PAPER = QColor(255, 253, 248)  # 信纸（colors.neutral）
INK = QColor(47, 44, 66)  # 眼睛（colors.ink）
BLUSH = QColor(255, 150, 170)
LANTERN_TOP = QColor(234, 96, 78)  # 灯笼身：偏橘的红，不刺眼
LANTERN_BOT = QColor(202, 60, 50)
LANTERN_LINE = QColor(146, 42, 34)
LANTERN_GOLD = QColor(240, 186, 88)
LANTERN_GOLD_LINE = QColor(166, 118, 40)
FU_PAPER_TOP = QColor(226, 80, 62)  # 福字贴：大红纸
FU_PAPER_BOT = QColor(196, 50, 44)
FU_LINE = QColor(148, 36, 30)
FU_RING = QColor(247, 208, 122)  # 纸边内侧那圈细金线
FU_INK = QColor(58, 40, 34)  # 「福」字：暖墨色，不用纯黑

_ART_DX = -2.2  # 造型在 SNAIL_W 里左移一点，视觉上居中（帽檐和触角偏右）
_ART_SCALE = 0.95  # 整体缩到 SNAIL_W 左右（造型本身画出来约 67 宽）


def _num(value, default: float = 0.0) -> float:
    """把参数规整成一个有限的数；不是数、NaN、无穷都换成默认值。"""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    if v != v or v in (float("inf"), float("-inf")):
        return default
    return v


def _ready(p) -> bool:
    """画笔能不能用：不是 None，而且真的在画。"""
    try:
        return p is not None and bool(p.isActive())
    except Exception:  # noqa: BLE001 - 传进来的是什么都不知道，宁可当作不能用
        return False


def _pen(color: QColor, width: float) -> QPen:
    return QPen(color, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)


# ---------------------------------------------------------------- 蜗牛
def draw_snail(
    p: QPainter,
    cx: float,
    ground_y: float,
    phase: float,
    *,
    carrying: Optional[str] = None,
) -> None:
    """画蜗牛邮递员「慢慢」：脚底站在 ground_y 上，水平中心 cx，面朝右。

    画出来大约 SNAIL_W × SNAIL_H（64×56）。phase 是 0~1 的步态相位：腹足慢慢伸缩、
    头轻轻往前探、触角轻摆；传 0 就是不动的那一帧。carrying="letter" 时嘴里叼一封信，
    信会伸出右边三四个像素——摆窗口时右边至少留 4 像素，上下也留一点给触角。
    """
    if not _ready(p):
        return
    cx, ground_y = _num(cx), _num(ground_y)
    phase = min(1.0, max(0.0, _num(phase)))
    turn = phase * math.tau
    stretch = 0.5 - 0.5 * math.cos(turn)  # 0 → 1 → 0：身体先伸长再缩回
    sway = math.sin(turn)  # 触角左右轻摆
    tail_x = -30.5 - 1.6 * stretch
    hx, hy = 0.9 * stretch, -1.1 * stretch  # 头随着往前探一点、抬一点

    p.save()
    try:
        p.translate(cx, ground_y)
        p.scale(_ART_SCALE, _ART_SCALE)  # 脚底不动，往上往两边收
        p.translate(_ART_DX, 0.0)
        p.setRenderHint(QPainter.Antialiasing, True)
        if carrying == "letter":
            _snail_letter(p, hx, hy)
        _snail_body(p, tail_x, hx, hy)
        _snail_shell(p)
        _snail_bag(p)
        _snail_head(p, sway, hx, hy)
    finally:
        p.restore()


def _snail_body_path(tail_x: float, hx: float, hy: float) -> QPainterPath:
    """腹足、脖子、头连成的一整块轮廓。原点在脚底中线，面朝右。"""
    k = QPainterPath()
    k.moveTo(tail_x, -3.6)
    # 背线：从尾巴尖顺着腹足上缘往右
    k.cubicTo(tail_x + 7.0, -8.4, -4.0, -10.6, 11.4, -10.6)
    # 脖子后面往上（越靠上越跟着头动）
    k.cubicTo(12.4, -15.6, 12.4 + hx * 0.5, -21.0 + hy * 0.5, 13.6 + hx * 0.8, -26.6 + hy * 0.8)
    # 后脑 → 头顶（头顶压得宽一点，帽子才戴得稳）
    k.cubicTo(14.6 + hx, -38.6 + hy, 15.4 + hx, -45.2 + hy, 21.0 + hx, -45.4 + hy)
    # 脸
    k.cubicTo(26.8 + hx, -45.6 + hy, 30.8 + hx, -40.6 + hy, 30.8 + hx, -33.6 + hy)
    # 下巴
    k.cubicTo(30.8 + hx, -29.0 + hy, 29.4 + hx, -25.2 + hy * 0.8, 26.6 + hx * 0.5, -22.8 + hy * 0.5)
    # 脖子前面下来
    k.cubicTo(24.8 + hx * 0.3, -19.4 + hy * 0.3, 23.2, -9.6, 25.2, -6.2)
    # 前脚
    k.cubicTo(26.6, -3.2, 24.6, -0.8, 21.2, -0.8)
    k.lineTo(tail_x + 4.6, -0.8)
    k.cubicTo(tail_x + 1.4, -0.8, tail_x - 0.9, -1.9, tail_x, -3.6)
    k.closeSubpath()
    return k


def _snail_body(p: QPainter, tail_x: float, hx: float, hy: float) -> None:
    """腹足、脖子、头是一整块浅米色的肉，上面亮下面暗。"""
    body = _snail_body_path(tail_x, hx, hy)
    grad = QLinearGradient(0.0, -46.0, 0.0, 0.0)
    grad.setColorAt(0.0, BODY_TOP)
    grad.setColorAt(1.0, BODY_BOT)
    p.setPen(_pen(BODY_LINE, 2.0))
    p.setBrush(grad)
    p.drawPath(body)
    # 腹足底边一道稍深的线：看出它是贴着地爬的那一面
    p.setPen(_pen(SOLE, 1.3))
    p.setBrush(Qt.NoBrush)
    p.drawLine(QPointF(tail_x + 5.0, -2.7), QPointF(20.0, -2.7))


def _snail_shell(p: QPainter) -> None:
    """暖褐色的壳，带一圈螺旋纹。壳坐在腹足上，在身体的前后之间。"""
    cx, cy, rx, ry = -8.0, -27.0, 17.0, 16.4
    grad = QRadialGradient(QPointF(cx - 4.0, cy - 5.0), rx * 1.5)
    grad.setColorAt(0.0, SHELL_IN)
    grad.setColorAt(0.55, SHELL_MID)
    grad.setColorAt(1.0, SHELL_OUT)
    shell = QPainterPath()
    shell.addEllipse(QPointF(cx, cy), rx, ry)
    p.setPen(_pen(SHELL_LINE, 2.0))
    p.setBrush(grad)
    p.drawPath(shell)

    # 下缘一道更深的弧：壳是鼓的
    p.save()
    p.setClipPath(shell)
    p.setPen(_pen(QColor(SHELL_LINE.red(), SHELL_LINE.green(), SHELL_LINE.blue(), 44), 4.0))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QPointF(cx - 1.5, cy - 2.5), rx, ry)
    p.restore()

    # 螺旋纹：从中心绕出来，越靠外线越粗；外圈的收尾落在右下（身体从那儿钻出来）
    start = 1.1 * math.pi
    for t0, t1, width in ((0.0, 0.55, 1.2), (0.55, 1.0, 1.6)):
        line = QPainterPath()
        steps = 40
        for i in range(steps + 1):
            theta = (t0 + (t1 - t0) * i / steps) * 1.55 * math.tau
            r = 1.5 + theta
            x, y = cx + r * math.cos(start + theta), cy + r * math.sin(start + theta)
            if i == 0:
                line.moveTo(x, y)
            else:
                line.lineTo(x, y)
        p.setPen(_pen(SHELL_LINE, width))
        p.setBrush(Qt.NoBrush)
        p.drawPath(line)

    # 左上一小片高光
    p.save()
    p.translate(cx - 7.0, cy - 9.0)
    p.rotate(-35.0)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255, 96))
    p.drawEllipse(QPointF(0.0, 0.0), 4.4, 2.6)
    p.restore()


def _snail_bag(p: QPainter) -> None:
    """小邮包：挎在壳的左边，一根背带从壳上绕过去。包口露出一角信封。"""
    # 信封：先画，包身压住它的下半截，只露出一个角
    p.save()
    p.translate(-21.2, -29.2)
    p.rotate(-9.0)
    p.setPen(_pen(BODY_LINE, 1.1))
    p.setBrush(PAPER)
    p.drawRoundedRect(QRectF(-3.8, -3.0, 7.6, 6.0), 1.0, 1.0)
    p.restore()

    # 背带：贴着壳的边绕一大圈，落到腹足上
    strap = QPainterPath()
    strap.moveTo(-24.6, -27.6)
    strap.cubicTo(-28.5, -38.0, -17.0, -46.6, -6.6, -45.6)
    strap.cubicTo(3.2, -44.8, 9.4, -37.4, 9.8, -26.0)
    strap.cubicTo(10.0, -21.0, 9.2, -16.0, 8.0, -12.4)
    p.setPen(_pen(BAG_LINE, 3.6))
    p.setBrush(Qt.NoBrush)
    p.drawPath(strap)
    p.setPen(_pen(BAG_FLAP, 1.8))
    p.drawPath(strap)

    # 包身
    grad = QLinearGradient(0.0, -27.5, 0.0, -13.0)
    grad.setColorAt(0.0, BAG_TOP)
    grad.setColorAt(1.0, BAG_BOT)
    p.setPen(_pen(BAG_LINE, 1.8))
    p.setBrush(grad)
    p.drawRoundedRect(QRectF(-27.5, -27.5, 15.0, 14.5), 3.6, 3.6)

    # 包盖
    flap = QPainterPath()
    flap.moveTo(-27.5, -27.0)
    flap.lineTo(-12.5, -27.0)
    flap.lineTo(-12.5, -21.6)
    flap.cubicTo(-14.6, -18.4, -17.0, -17.2, -20.0, -17.2)
    flap.cubicTo(-23.0, -17.2, -25.4, -18.4, -27.5, -21.6)
    flap.closeSubpath()
    p.setBrush(BAG_FLAP)
    p.drawPath(flap)

    # 扣子
    p.setPen(_pen(QColor(120, 84, 30), 0.9))
    p.setBrush(GOLD)
    p.drawEllipse(QPointF(-20.0, -19.2), 1.5, 1.5)


def _snail_stalk(
    p: QPainter, x0: float, y0: float, x1: float, y1: float, fill: QColor, r: float = 2.9
) -> None:
    """一根触角：先描边再填色，顶上一颗带眼珠的小圆球（蜗牛的眼睛长在触角尖上）。"""
    p.setPen(_pen(BODY_LINE, 4.6))
    p.drawLine(QPointF(x0, y0), QPointF(x1, y1))
    p.setPen(_pen(fill, 2.6))
    p.drawLine(QPointF(x0, y0), QPointF(x1, y1))
    p.setPen(_pen(BODY_LINE, 1.6))
    p.setBrush(fill)
    p.drawEllipse(QPointF(x1, y1), r, r)
    p.setPen(Qt.NoPen)
    p.setBrush(INK)
    p.drawEllipse(QPointF(x1 + 0.5, y1 + 0.3), r * 0.53, r * 0.56)
    p.setBrush(QColor(255, 255, 255, 235))
    p.drawEllipse(QPointF(x1 - 0.3, y1 - 0.7), 0.55, 0.55)


def _snail_hat(p: QPainter, bx: float, by: float, tilt: float) -> None:
    """小小的邮差帽：墨绿帽身、深色帽带、一小截帽檐、一枚金帽徽。(bx, by) 是帽带的中点。"""
    p.save()
    p.translate(bx, by)
    p.rotate(tilt)
    p.setPen(_pen(HAT_LINE, 1.7))
    p.setBrush(HAT_DARK)
    p.drawEllipse(QPointF(9.8, 0.9), 2.7, 1.5)  # 帽檐（先画，帽带压住它的根）
    crown = QPainterPath()
    crown.moveTo(-6.8, 0.4)
    crown.cubicTo(-7.4, -5.0, -3.2, -7.8, 0.6, -7.4)
    crown.cubicTo(5.2, -7.0, 8.2, -3.8, 7.6, 0.4)
    crown.closeSubpath()
    p.setBrush(HAT)
    p.drawPath(crown)
    p.setBrush(HAT_DARK)
    p.drawRoundedRect(QRectF(-7.2, -0.9, 15.2, 3.4), 1.7, 1.7)  # 帽带
    p.setPen(_pen(QColor(120, 84, 30), 0.9))
    p.setBrush(GOLD)
    p.drawEllipse(QPointF(4.2, 0.8), 1.5, 1.5)  # 帽徽
    p.restore()


def _snail_head(p: QPainter, sway: float, hx: float, hy: float) -> None:
    """帽子、两根触角、腮红和嘴。

    两根触角一前一后：远的那根从帽子后面探出来，近的那根在帽子前面、
    从脸的前上方向上长——帽子才不会被挡住，帽檐也露得出来。
    """
    _snail_stalk(
        p, 13.6 + hx, -40.2 + hy, 7.8 + hx + sway * 1.3, -52.2 + hy, QColor(222, 200, 164), 2.7
    )
    _snail_hat(p, 20.2 + hx, -44.0 + hy, -4.0)
    _snail_stalk(p, 29.6 + hx, -37.8 + hy, 31.9 + hx + sway * 0.9, -47.6 + hy, BODY_TOP)
    # 腮红和一小个笑
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(BLUSH.red(), BLUSH.green(), BLUSH.blue(), 96))
    p.drawEllipse(QPointF(26.2 + hx, -26.8 + hy * 0.9), 2.5, 1.4)
    p.setPen(_pen(QColor(106, 78, 66), 1.4))
    p.setBrush(Qt.NoBrush)
    p.drawArc(QRectF(25.0 + hx, -31.0 + hy, 5.6, 4.2), 200 * 16, 140 * 16)


def _snail_letter(p: QPainter, hx: float, hy: float) -> None:
    """嘴里叼着的一封信：先画，脑袋压住它的后半截，像被咬在嘴里。"""
    p.save()
    p.translate(32.0 + hx, -29.4 + hy)
    p.rotate(-14.0)
    p.setPen(_pen(BODY_LINE, 1.5))
    p.setBrush(PAPER)
    p.drawRoundedRect(QRectF(-6.0, -4.2, 12.0, 8.4), 1.2, 1.2)
    p.setPen(_pen(QColor(196, 150, 106), 1.1))
    p.drawLine(QPointF(-5.4, -3.6), QPointF(0.0, 0.8))
    p.drawLine(QPointF(5.4, -3.6), QPointF(0.0, 0.8))
    p.restore()


# ---------------------------------------------------------------- 灯笼
def draw_lantern(
    p: QPainter, x: float, y: float, now: float, sway: float = 1.0, *, glow: float = 1.0
) -> None:
    """一盏挂在天花板上的小红灯笼。(x, y) 是挂点（吊绳的顶上那一头）。

    随 now 缓慢地左右摆，sway 是摆动幅度（0 就是静止，这时换任何 now 画出来都一模一样）。
    glow 是光晕的强度，1.0 是平时；专注模式下传 0 就只剩灯笼本体。
    """
    if not _ready(p):
        return
    x, y, now = _num(x), _num(y), _num(now)
    sway = min(1.0, max(0.0, _num(sway)))
    glow = min(1.5, max(0.0, _num(glow, 1.0)))
    angle = math.sin(now * math.tau / LANTERN_SWAY_SEC) * LANTERN_SWAY_DEG * sway

    p.save()
    try:
        p.translate(x, y)
        p.setRenderHint(QPainter.Antialiasing, True)
        if glow > 0.0:
            # 光晕：一团由暖黄到透明的径向渐变，罩在灯笼身周围
            body_y = LANTERN_ROPE + 15.5
            halo = QRadialGradient(QPointF(0.0, body_y), 30.0)
            halo.setColorAt(0.0, QColor(255, 198, 122, int(54 * glow)))
            halo.setColorAt(0.5, QColor(255, 176, 104, int(22 * glow)))
            halo.setColorAt(1.0, QColor(255, 170, 100, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(halo)
            p.drawEllipse(QPointF(0.0, body_y), 30.0, 30.0)
        p.rotate(angle)
        _lantern_body(p)
    finally:
        p.restore()


def _lantern_body(p: QPainter) -> None:
    """吊绳、上下金色收口、椭圆的灯笼身、竖棱、下面一撮流苏。原点在挂点。"""
    rope_end = LANTERN_ROPE
    body_cy = rope_end + 4.5 + 10.5  # 上收口之下，灯笼身的中线
    p.setPen(_pen(QColor(122, 88, 50), 1.6))
    p.setBrush(Qt.NoBrush)
    p.drawLine(QPointF(0.0, 0.0), QPointF(0.0, rope_end + 1.0))

    p.setPen(_pen(LANTERN_GOLD_LINE, 1.4))
    p.setBrush(LANTERN_GOLD)
    p.drawRoundedRect(QRectF(-6.0, rope_end, 12.0, 4.5), 2.2, 2.2)  # 上收口

    grad = QLinearGradient(-13.0, body_cy - 10.0, 9.0, body_cy + 10.0)
    grad.setColorAt(0.0, LANTERN_TOP)
    grad.setColorAt(1.0, LANTERN_BOT)
    p.setPen(_pen(LANTERN_LINE, 1.6))
    p.setBrush(grad)
    p.drawEllipse(QPointF(0.0, body_cy), 13.0, 10.5)

    # 几道竖棱：看出是撑起来的灯笼，不是一颗红球
    p.save()
    clip = QPainterPath()
    clip.addEllipse(QPointF(0.0, body_cy), 13.0, 10.5)
    p.setClipPath(clip)
    p.setPen(_pen(QColor(150, 44, 36, 84), 1.0))
    p.setBrush(Qt.NoBrush)
    for rx in (4.4, 8.8):
        p.drawEllipse(QPointF(0.0, body_cy), rx, 10.5)
    p.restore()
    # 左上一点高光
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 236, 200, 70))
    p.drawEllipse(QPointF(-5.4, body_cy - 4.6), 3.6, 2.2)

    bottom = rope_end + 4.5 + 21.0
    p.setPen(_pen(LANTERN_GOLD_LINE, 1.4))
    p.setBrush(LANTERN_GOLD)
    p.drawRoundedRect(QRectF(-6.0, bottom, 12.0, 4.5), 2.2, 2.2)  # 下收口

    # 流苏：一个结，三缕
    knot_y = bottom + 5.6
    p.setPen(_pen(LANTERN_GOLD_LINE, 1.1))
    p.setBrush(QColor(226, 150, 70))
    p.drawEllipse(QPointF(0.0, knot_y), 1.8, 1.8)
    p.setPen(_pen(QColor(226, 150, 70), 1.4))
    p.setBrush(Qt.NoBrush)
    end = knot_y + 1.0 + 8.0
    p.drawLine(QPointF(0.0, knot_y + 1.0), QPointF(0.0, end))
    p.drawLine(QPointF(0.0, knot_y + 1.0), QPointF(-2.6, end - 0.8))
    p.drawLine(QPointF(0.0, knot_y + 1.0), QPointF(2.6, end - 0.8))


# ---------------------------------------------------------------- 福字贴
_FU_PICK_CACHE: Optional[List[str]] = None  # 进程里只查一次系统字体表


def fu_candidate_families() -> List[str]:
    """FU_FAMILIES 里这台机器真有的那部分，按原来的先后排好。

    候选只挑真存在的交给 Qt：把一串没有的族名交给它，它每个候选都要去问
    一遍字体引擎再往回退，字体齐全的机器上无感，精简过的环境（无头的 CI）
    上会卡住不动。系统字体表拿不到（还没有 GUI 应用）时按原样给全列表。
    """
    global _FU_PICK_CACHE
    if _FU_PICK_CACHE is None:
        fams: List[str] = []
        try:
            from PySide6.QtCore import QCoreApplication

            if QCoreApplication.instance() is not None:
                from PySide6.QtGui import QFontDatabase

                fams = list(QFontDatabase.families())
        except Exception:  # noqa: BLE001 - 问不出就别猜，按原样给
            fams = []
        picked = [f for f in FU_FAMILIES if f in set(fams)] if fams else list(FU_FAMILIES)
        _FU_PICK_CACHE = picked
    return list(_FU_PICK_CACHE)


def fu_font(pixel_size: int) -> QFont:
    """写「福」用的字体：楷体、宋体这类带笔锋的，系统没有就交给 Qt 挑一个中文字体。"""
    font = QFont()
    picked = fu_candidate_families()
    if picked:
        font.setFamilies(picked)
    font.setPixelSize(max(1, int(pixel_size)))
    font.setWeight(QFont.Weight.DemiBold)
    return font


def _paint_fu_character(p: QPainter, size: float) -> None:
    """在画笔当前坐标系里，把「福」写在以原点为中心的 size 见方的框里。"""
    p.setFont(fu_font(round(size * 0.56)))
    p.setPen(FU_INK)
    p.drawText(QRectF(-size / 2.0, -size / 2.0, size, size), Qt.AlignCenter, "福")


def _paste_fu_inverted(p: QPainter, size: float) -> None:
    """倒着写「福」：先正着画到一张临时图上，再整张倒过来贴。

    不在旋转过的画笔上直接画字——带变换的画笔上，有的平台字体引擎给同一串字
    挑的字形和度量不一样（CI 的 Windows 上见过倒字画出纸外），先落成像素再翻，
    正倒两路共用同一次排版。画布之外多留一点余量，字万一被放大也先裁在图里。
    """
    try:
        dpr = float(p.device().devicePixelRatioF()) if p.device() is not None else 1.0
    except Exception:  # noqa: BLE001 - 设备拿不到就按 1:1 画
        dpr = 1.0
    dpr = max(1.0, dpr)
    margin = 4.0  # 余量（逻辑像素）：倒字比正字画得大时先撞画布边，不飞出纸
    canvas = size + margin * 2
    px = max(1, round(canvas * dpr))
    image = QImage(px, px, QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(dpr)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.translate(canvas / 2.0, canvas / 2.0)
    try:
        _paint_fu_character(painter, size)
    finally:
        painter.end()
    p.save()
    p.rotate(180.0)
    p.drawImage(QRectF(-canvas / 2.0, -canvas / 2.0, canvas, canvas), image)
    p.restore()


def draw_fu(p: QPainter, x: float, y: float, size: float, *, inverted: bool = False) -> None:
    """一张菱形的红纸福字贴。(x, y) 是菱形中心，size 是对角线的长度。

    inverted=True 时「福」字倒着写——民间「福到（倒）了」的贴法；纸本身是对称的。
    """
    if not _ready(p):
        return
    x, y, size = _num(x), _num(y), _num(size)
    if size <= 0.0:
        return
    half = size / 2.0

    p.save()
    try:
        p.translate(x, y)
        p.setRenderHint(QPainter.Antialiasing, True)
        paper = QPainterPath()
        paper.moveTo(0.0, -half)
        paper.lineTo(half, 0.0)
        paper.lineTo(0.0, half)
        paper.lineTo(-half, 0.0)
        paper.closeSubpath()

        grad = QLinearGradient(-half, -half, half, half)
        grad.setColorAt(0.0, FU_PAPER_TOP)
        grad.setColorAt(1.0, FU_PAPER_BOT)
        p.setPen(_pen(FU_LINE, 1.6))
        p.setBrush(grad)
        p.drawPath(paper)

        # 纸边内侧一圈细金线
        inset = min(3.4, size * 0.09)
        ring = QPainterPath()
        ring.moveTo(0.0, -half + inset)
        ring.lineTo(half - inset, 0.0)
        ring.lineTo(0.0, half - inset)
        ring.lineTo(-half + inset, 0.0)
        ring.closeSubpath()
        p.setPen(_pen(FU_RING, 1.0))
        p.setBrush(Qt.NoBrush)
        p.drawPath(ring)

        if inverted:
            _paste_fu_inverted(p, size)
        else:
            _paint_fu_character(p, size)
    finally:
        p.restore()

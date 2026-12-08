"""鸭鸭：小黄鸭弟弟（蓝领结） / 小黄鸭妹妹（粉蝴蝶结 + 睫毛）。"""

import math

from PySide6.QtCore import QLineF
from PySide6.QtGui import QColor, QPainterPath

from deskling.characters.base import Character, Variant, load_lines, register
from deskling.layout import GROUND, WALK_AMP
from deskling.render.parts import BOW_BLUE, BOW_PINK, GRIP, blush, bow, eye, lashes, limb, turn
from deskling.render.primitives import (
    blob,
    ell,
    no_pen,
    outline_ell,
    pen,
    rrect,
    vgrad,
)

DUCK_PAL_M = {  # 公: 小黄鸭
    "out": (156, 118, 42),  # 描边暗金
    "body_top": (255, 224, 110),
    "body_bot": (248, 198, 76),
    "wing": (242, 178, 58),  # 翅膀
    "bill": (255, 150, 62),  # 嘴
    "bill2": (233, 122, 44),  # 下嘴
    "blush": (255, 160, 150),
    "eye": (47, 44, 66),
    "far": (240, 190, 66),  # 远侧腿(黄)
    "leg": (250, 160, 60),  # 近侧腿(橙)
}
DUCK_PAL_F = dict(
    DUCK_PAL_M,  # 妹妹: 稍浅奶黄
    body_top=(255, 230, 126),
    body_bot=(250, 206, 92),
    wing=(244, 185, 74),
    far=(242, 198, 88),
)
DUCK_PALS = {"m": DUCK_PAL_M, "f": DUCK_PAL_F}

# 每个形态戴什么：neck_bow 领结 / head_bow 头顶蝴蝶结 / lashes 睫毛
_DECOR = {"m": ("neck_bow",), "f": ("head_bow", "lashes")}

DUCK_HIPS = ((54, 84, 1), (64, 88, 0))  # (hip_x, hip_y, far) 远, 近
DUCK_WALK_PH = (math.pi, 0.0)
# 脚往前伸（姿态键 reach = 1）时的落点，按 DUCK_HIPS 的下标：
# 远侧那只探得高一点，近侧那只落在道具的握点上（见 render/compose.py）。
DUCK_REACH = {0: (94.0, 73.0), 1: GRIP}
BILL_INSIDE = (168, 82, 74)  # 张嘴时露出的口腔
# 坐着（姿态键 lstyle = "sit"）时身子怎么转：绕脖子根 (80, 48) 往下转 14 度，屁股坐到
# 地上。头不跟着转——帽子和围巾是按头待在原地的时候量的。
DUCK_SIT = (80.0, 48.0, -14.0)
# 抖耳朵（姿态键 ear = 1）时头顶两根呆毛的尖端各甩开几像素。鸭没有外耳，
# 头顶那撮呆毛就是它的「耳朵」：整撮往一边倒，两根再略微张开
DUCK_TUFT_SWING = 6.0
DUCK_TUFT_SPREAD = 1.4


def _legs(o):
    style = o["lstyle"]
    ph = o["ph"] * math.tau
    ground = GROUND - 2
    reach = o.get("reach", 0.0)  # 脚往前伸的程度 0~1; 老姿势没有这个键
    out = []
    for i, (hx, hy, far) in enumerate(DUCK_HIPS):
        if style == "stand":
            fx, fy = hx + (1 if i else -1), ground
            if reach > 0.0:
                tx, ty = DUCK_REACH[i]
                fx += (tx - fx) * reach
                fy += (ty - fy) * reach
        elif style == "walk":
            p2 = ph + DUCK_WALK_PH[i]
            fx = hx + WALK_AMP * math.cos(p2)
            fy = ground - max(0.0, -math.sin(p2)) * 4.5
        elif style == "dangle":
            p2 = ph + i * 1.4
            fx = hx + math.sin(p2) * 3.5
            fy = hy + 13 + math.cos(p2) * 1.0
        elif style == "splay":
            fx, fy = hx + (8 if i else -8), ground - 3
        elif style == "kick":
            k = max(0.0, math.sin(ph + DUCK_WALK_PH[i]))
            fx, fy = hx + k * 12, ground - k * 4
        elif style == "sit":
            # 坐着：远侧脚收进身子里，近侧脚还踩在地上、只露出脚掌
            if far:
                fx, fy = 56.0, 91.0
            else:
                fx, fy = hx + 1.0, ground
        else:
            fx, fy = hx, ground
        out.append((hx, hy, bool(far), fx, fy))
    return out


def draw_duck(p, o, variant):
    pal = DUCK_PALS[variant]
    decor = _DECOR.get(variant, ())

    if not o["lying"]:
        sit = o["lstyle"] == "sit"  # 坐着：后半身坐到地上（DUCK_SIT），头留在原地

        # 尾部小翘羽
        p.save()
        if sit:
            turn(p, *DUCK_SIT)
        blob(p, [(30, 60), (10, 44), (28, 50)], pal["body_top"], pal["out"])
        p.restore()

        # 往前伸的脚（姿态键 reach）。只站着的时候有，老姿势没有这个键
        reach = o.get("reach", 0.0) if o["lstyle"] == "stand" else 0.0

        # 远侧腿。往前伸的近侧腿也在这时候画：让它从身子后面探出来，
        # 看上去是从肩上伸出去的两只小爪子，而不是贴着肚皮滑出去的一长条
        for hx, hy, far, fx, fy in _legs(o):
            if far:
                limb(p, hx, hy, fx, fy, 7.4, pal["far"], pal["out"], 4.8, 2.6)
            elif reach:
                limb(p, hx, hy, fx, fy, 8.0, pal["leg"], pal["out"], 4.8, 2.6)

        # 身体(豆形) + 翅膀
        p.save()
        if sit:
            turn(p, *DUCK_SIT)
        outline_ell(p, 60, 68, 36, 26, pal["body_top"], pal["body_bot"], pal["out"])

        # 翅膀(可扇动)
        p.save()
        p.translate(50, 64)
        p.rotate(14 - 46 * o["flap"])
        vgrad(p, -11, 11, pal["wing"], pal["body_bot"])
        pen(p, pal["out"], 2.0)
        ell(p, 0, 0, 13.5, 8.0)
        pen(p, pal["body_bot"], 2)
        p.drawLine(QLineF(-8, 2.5, 6, 0))
        p.drawLine(QLineF(-7, 5, 4.5, 3.5))
        p.restore()
        p.restore()

        # 头(大头贴身) + 领结
        _head(p, pal, (92, 32), 23, o, variant)
        if "neck_bow" in decor:
            bow(p, 79, 53, 6.2, BOW_BLUE, pal["out"], ang=12)

        # 近侧腿（往前伸的那只已经在身子后面画过了）
        for hx, hy, far, fx, fy in _legs(o):
            if not far and not reach:
                limb(p, hx, hy, fx, fy, 8.0, pal["leg"], pal["out"], 4.8, 2.6)
    else:
        # 趴卧
        outline_ell(p, 62, 86, 40, 16, pal["body_top"], pal["body_bot"], pal["out"])
        p.save()
        p.translate(56, 80)
        p.rotate(10)
        vgrad(p, -10, 10, pal["wing"], pal["body_bot"])
        pen(p, pal["out"], 2.0)
        ell(p, 0, 0, 17, 10)
        p.restore()
        _head(p, pal, (96, 72), 20, o, variant, lying=True)


def _head(p, pal, center, r, o, variant, lying=False):
    hx, hy = center
    decor = _DECOR.get(variant, ())
    cute = "lashes" in decor
    tilt = -6 if lying else 0
    nod = o.get("head_rot", 0.0)  # 点头 / 打哈欠时头绕头心转的角度; 老姿势没有这个键
    if nod:
        tilt += nod
    drop = o.get("head_dy", 0.0)  # 头心下沉的像素（负数是仰起来）
    p.save()
    p.translate(hx, hy + drop)
    p.rotate(tilt)
    hx, hy = 0, 0
    # 嘴(先画,压在头后)
    gape = o.get("gape", 0.0)  # 嘴张开的程度 0~1（打哈欠）
    munch = o.get("munch", 0.0)  # 嚼东西（姿态键 munch 0~1）：嘴一张一合，张得比打哈欠小
    flat = o.get("mouth") == "flat"  # 摇头嫌弃：下嘴压扁，嘴闭成一条
    vgrad(p, hy, hy + 11, pal["bill"], pal["bill2"])
    pen(p, pal["out"], 2.0)
    rrect(p, hx + r - 9, hy, hx + r + 15, hy + 9.5, 5)
    if gape > 0.0:
        _open_bill(p, hx, hy, r, gape, pal)
    elif munch > 0.0:
        _open_bill(p, hx, hy, r, 0.65 * munch, pal)
    else:
        no_pen(p)
        p.setBrush(QColor(*pal["bill2"]))
        rrect(p, hx + r - 7, hy + 8.5, hx + r + 11, hy + (11.5 if flat else 14), 4.5)
    no_pen(p)
    p.setBrush(QColor(*pal["out"]))
    ell(p, hx + r + 3, hy + 3.2, 1.0, 1.0)  # 鼻孔
    # 头
    outline_ell(p, hx, hy, r, r, pal["body_top"], pal["body_bot"], pal["out"])
    # 发髻（头顶两根呆毛）。姿态键 ear 让它甩一下：不带就是原来的样子
    ear = o.get("ear", 0.0)
    lift = 1.2 * abs(ear)
    pen(p, pal["body_bot"], 2.4)
    p.drawLine(
        QLineF(
            hx - 4,
            hy - r + 2,
            hx - 6 + (DUCK_TUFT_SWING - DUCK_TUFT_SPREAD) * ear,
            hy - r - 5 - lift,
        )
    )
    p.drawLine(
        QLineF(
            hx + 2,
            hy - r + 1,
            hx + 4 + (DUCK_TUFT_SWING + DUCK_TUFT_SPREAD) * ear,
            hy - r - 6 - lift,
        )
    )
    # 头顶粉蝴蝶结
    if "head_bow" in decor:
        bow(p, hx - 1, hy - r - 1, 7.0, BOW_PINK, pal["out"], ang=-8)
    # 眼睛(压低)
    ey = hy - 1 if not lying else hy + 2
    eye(p, hx + 6, ey, o["eye"], pal, rx=4.8, ry=6.0, gaze=o.get("gaze"))
    if o["eye"] in ("open", "wide"):
        if cute:
            lashes(p, hx + 6, ey, pal, 1)  # 睫毛(外眼角)
        blush(p, hx - 6, ey + 6, pal, a=100 if cute else 80)
    p.restore()


def _open_bill(p, hx, hy, r, gape, pal):
    """张开的嘴: 上嘴不动, 下嘴绕嘴角往下转, 中间露出口腔。gape 取 0~1。
    嘴角(转轴)藏在头里面, 转多少都看不到接缝。"""
    px, py = hx + r - 8.0, hy + 9.0  # 嘴角
    length = 19.0  # 下嘴从嘴角到嘴尖
    ang = 30.0 * gape
    rad = math.radians(ang)
    tx, ty = px + length * math.cos(rad), py - 0.5 + length * math.sin(rad)  # 转下去的嘴尖
    inside = QPainterPath()
    inside.moveTo(px + 1.0, py + 0.4)
    inside.lineTo(hx + r + 10.5, py + 0.4)
    inside.lineTo(tx, ty)
    inside.closeSubpath()
    pen(p, pal["out"], 1.6)
    p.setBrush(QColor(*BILL_INSIDE))
    p.drawPath(inside)
    p.save()
    p.translate(px, py)
    p.rotate(ang)
    vgrad(p, -0.5, 4.5, pal["bill"], pal["bill2"])
    pen(p, pal["out"], 2.0)
    rrect(p, 0.0, -0.5, length, 5.0, 2.4)
    p.restore()


DUCK = register(
    Character(
        id="duck",
        name="鸭鸭",
        names={"en": "Ducky"},
        emoji="🦆",
        variants=(
            Variant("m", "小黄鸭弟弟", DUCK_PAL_M, {"en": "Ducky boy"}),
            Variant("f", "小黄鸭妹妹", DUCK_PAL_F, {"en": "Ducky girl"}),
        ),
        draw=draw_duck,
        # 台词在 resources/lines/duck.json 的语言方案里（中英文对照），不写在代码里
        lines=load_lines("duck"),
        catchphrase="嘎",
        persona="贴纸风小黄鸭，嗓门大，心更大，爱给人打气，"
        "口头禅是「今天也要加油鸭」，句尾常带「嘎」。",
        # 头顶（发髻下面一点）的画面坐标：节日帽子戴在这里；头心是点头时头绕着转的地方
        hat_anchor=(90.0, 9.0),
        head_pivot=(92.0, 32.0),
    )
)

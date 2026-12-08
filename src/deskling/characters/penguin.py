"""企鹅冰冰：企鹅弟弟（蓝白条纹小围巾） / 企鹅妹妹（粉蝴蝶结 + 睫毛）。

造型、配色、登记都在这一个文件里，台词在 resources/lines/penguin.json。
改完跑 ``make preview`` 看效果。

画法上的几个约定（和猫猫、鸭鸭一致）：

- 头只在 ``head_dy`` / ``head_rot`` 带着的时候才动，而且是绕登记的 ``head_pivot``
  转——和 render/compose.py 里让帽子跟头的那个变换是同一个，帽子才贴得住；
- 走路时只有身子前后轻晃（摇摇摆摆），头不晃：帽子、围巾都不跟着身子晃；
- 弟弟的小围巾平时贴在头的下缘，头低得深了（叼东西、吃东西）按比例跟着头下去、前倾，
  和 render/compose.py 里节日红围巾跟头的变换是同一个；
- 翅膀往前伸（姿态键 ``reach``，拥抱 / 扫尘）时，近侧那只抬到胸前、压着肚皮伸到握点上，
  远侧那只画在身子后面，只露出翅尖——一眼看得出是「把翅膀伸出去了」；
- ``ear``（耳朵摆动的相位）企鹅没有耳朵可用，就让头顶的呆毛和翅尖抖一下；
  ``munch``（咀嚼）是下喙一合一合。不带这两个键时和从前一样。
"""

import math

from PySide6.QtCore import QLineF, QRectF, Qt
from PySide6.QtGui import QColor, QPainterPath, QPen

from deskling.characters.base import Character, Variant, load_lines, register
from deskling.layout import GROUND, WALK_AMP
from deskling.render.parts import BOW_BLUE, BOW_PINK, GRIP, blush, bow, eye, lashes, turn, turned
from deskling.render.primitives import blob, ell, no_pen, outline_ell, pen, rrect, vgrad

PENGUIN_PAL_M = {  # 弟弟: 墨灰企鹅
    "out": (58, 50, 66),  # 描边暖墨
    "body_top": (116, 108, 132),  # 背上的深色（带一点紫的灰，不用纯黑）
    "body_bot": (94, 86, 112),
    "wing": (100, 92, 118),  # 翅膀
    "far": (134, 126, 150),  # 远侧翅膀（退到后面，浅一点）
    "belly": (255, 248, 236),  # 肚皮、脸斑: 暖白
    "beak": (255, 168, 86),  # 喙
    "beak2": (242, 134, 60),
    "blush": (255, 150, 170),
    "eye": (47, 44, 66),
    "foot": (250, 156, 66),  # 近侧脚
    "foot_far": (228, 132, 58),  # 远侧脚
    "scarf": BOW_BLUE,  # 小围巾（和领结、项圈同一个蓝）
    "stripe": (255, 253, 248),  # 小围巾上的白条
}
PENGUIN_PAL_F = dict(
    PENGUIN_PAL_M,  # 妹妹: 浅一截的冰灰企鹅
    out=(90, 82, 102),
    body_top=(166, 162, 180),
    body_bot=(142, 138, 160),
    wing=(140, 136, 158),
    far=(174, 170, 188),
    blush=(255, 138, 158),
)
PENGUIN_PALS = {"m": PENGUIN_PAL_M, "f": PENGUIN_PAL_F}

# 每个形态戴什么：scarf 蓝白条纹小围巾 / head_bow 头顶蝴蝶结 / lashes 睫毛
_DECOR = {"m": ("scarf",), "f": ("head_bow", "lashes")}

HEAD = (91.0, 34.0)  # 站着时的头心（画面坐标），也是登记的 head_pivot
HEAD_R = (21.0, 20.0)  # 头的半径 (横, 竖)。下面画头用的坐标都以它为单位
BODY = (59.0, 68.0, 32.0, 26.0)  # 身子: 圆心 + 半径 (横, 竖)
ROCK_PIVOT = (60.0, 94.0)  # 走路时身子绕它前后轻晃

PENGUIN_HIPS = ((50.0, 86.0, 1), (72.0, 90.0, 0))  # (hip_x, hip_y, far) 远, 近。两脚分得开，外八
PENGUIN_WALK_PH = (math.pi, 0.0)
PENGUIN_LIFT = 5.0  # 摆动脚抬起的高度
# 翅膀往前伸（姿态键 reach = 1）时的落点，按 PENGUIN_HIPS 之外的另一套下标（远, 近）：
# 远侧那只探得低一点、靠后一点，近侧那只落在道具的握点上（见 render/compose.py）
PENGUIN_REACH = {"far": (100.0, 87.0), "near": GRIP}
WING_NEAR = (44.0, 52.0)  # 近侧翅膀的肩
WING_FAR = (50.0, 50.0)  # 远侧翅膀的肩（画在身子后面，只有张开时才露出来）
WING_FRONT = (66.0, 58.0)  # 近侧翅膀抬到胸前时（往前伸）的肩：从这儿压着肚皮伸出去
WING_LEN = 31.0
BEAK_INSIDE = (176, 86, 84)  # 张嘴时露出的口腔
BEAK_TONGUE = (255, 138, 150)
# 坐着（姿态键 lstyle = "sit"）时身子怎么转：绕脖子根 (84, 50) 往下转 14 度，屁股坐到
# 地上。头不跟着转——帽子和围巾是按头待在原地的时候量的。
PENGUIN_SIT = (84.0, 50.0, -14.0)
# 小围巾：带子那个椭圆的圆心和半径、起止角度，身侧垂下的一截从哪儿接出来
SCARF_C = (91.0, 35.0)
SCARF_R = (22.0, 21.5)
SCARF_ARC = (205.0, 117.0)
SCARF_KNOT = (73.5, 51.0)
# 头低下这么多以内，围巾留在原地不动（点头、看书、听你说话都在这个范围里）；
# 再低就按比例跟着头下去、前倾，低到 SCARF_FOLLOW_FULL 时完全跟着头走，不然会横到脸上。
# 公式和常数跟 render/compose.py 里让节日红围巾跟头的 _with_scarf 是同一个：两条围巾
# 始终叠在一起，红的才盖得住蓝的（tests/test_penguin.py 两头都盯着）
SCARF_FOLLOW_FROM = 4.0
SCARF_FOLLOW_FULL = 18.0
SCARF_DROP_MAX = 24.0  # 头低过这个数围巾就不再往下跟，只落后头几像素、照旧前倾
SCARF_MIN_SPAN = 70.0  # 头往下点（围巾还没跟上去）的时候带子右边往回收，最少还留这么长一段


def _legs(o):
    """按姿态返回 [(hip_x, hip_y, far, foot_x, foot_y, splay), ...]。splay 是脚掌绕脚跟
    转的角度（负数脚尖翘起）。
    步态和猫猫鸭鸭是同一个公式：sin>=0 支撑期（脚贴地从前扫到后），sin<0 摆动期
    （脚抬起从后摆到前）。支撑脚贴地的速度就是步幅和步态周期算出来的那个步行速度。"""
    style = o["lstyle"]
    ph = o["ph"] * math.tau
    ground = GROUND - 2  # 脚掌中心贴地
    out = []
    for i, (hx, hy, far) in enumerate(PENGUIN_HIPS):
        splay = 0.0
        if style == "stand":
            fx, fy = hx + (1.0 if i else -1.0), ground
        elif style == "walk":
            p2 = ph + PENGUIN_WALK_PH[i]
            fx = hx + WALK_AMP * math.cos(p2)
            lift = max(0.0, -math.sin(p2))
            fy = ground - lift * PENGUIN_LIFT
            splay = -18.0 * lift  # 迈出去的脚脚尖翘着，啪嗒一下落地
        elif style == "dangle":
            p2 = ph + i * 1.4
            fx = hx + math.sin(p2) * 3.5
            fy = hy + 12.5 + math.cos(p2) * 1.0  # 腿短，垂到这儿就离画布底边两三个像素了
            splay = 16.0  # 悬在半空，脚尖耷拉下来
        elif style == "splay":
            fx, fy = hx + (9.0 if i else -9.0), ground - 3
            splay = 22.0 if i else -22.0
        elif style == "kick":
            k = max(0.0, math.sin(ph + PENGUIN_WALK_PH[i]))
            fx, fy = hx + k * 13.0, ground - k * 5.0
            splay = -22.0 * k
        elif style == "sit":
            # 坐着：两只脚从身子前底下伸出来，摊在地上
            fx, fy = (60.0 if far else 76.0), ground - (1.0 if far else 0.0)
            splay = -8.0 if far else 6.0
        else:
            fx, fy = hx, ground
        out.append((hx, hy, bool(far), fx, fy, splay))
    return out


def _foot(p, hx, hy, fx, fy, color, outline, splay=0.0):
    """一截短腿 + 一只扁蹼。蹼上两道趾缝，看得出是脚不是小石头。"""
    pen(p, outline, 7.6)
    p.drawLine(QLineF(hx, hy, fx, fy))
    pen(p, color, 5.2)
    p.drawLine(QLineF(hx, hy, fx, fy))
    p.save()
    p.translate(fx, fy)
    if splay:
        p.rotate(splay)
    pen(p, outline, 1.5)
    p.setBrush(QColor(*color))
    ell(p, 3.4, 0.2, 7.8, 3.3)
    pen(p, outline, 1.0)
    p.drawLine(QLineF(6.4, -1.9, 8.0, -2.6))
    p.drawLine(QLineF(6.4, 1.6, 8.2, 1.3))
    p.restore()


def _wing(p, sx, sy, tx, ty, color, outline):
    """一片鳍状翅膀：从肩 (sx, sy) 伸到翅尖 (tx, ty)，根粗、尖圆，靠翅尖一道浅色羽纹。"""
    dx, dy = tx - sx, ty - sy
    length = max(8.0, math.hypot(dx, dy))
    path = QPainterPath()
    path.moveTo(-6.6, 0.0)
    path.cubicTo(-6.9, length * 0.5, -5.2, length * 0.84, -2.5, length - 1.4)
    path.quadTo(0.0, length + 3.6, 2.5, length - 1.4)  # 圆头
    path.cubicTo(5.2, length * 0.84, 6.9, length * 0.5, 6.6, 0.0)
    path.quadTo(0.0, -4.6, -6.6, 0.0)  # 根也是圆的
    path.closeSubpath()
    p.save()
    p.translate(sx, sy)
    p.rotate(math.degrees(math.atan2(-dx, dy)))  # 让翅膀的「下」指向翅尖
    light = tuple(min(255, c + 14) for c in color)
    vgrad(p, 0.0, length, light, color)
    pen(p, outline, 2.1)
    p.drawPath(path)
    pen(p, tuple(min(255, c + 26) for c in color), 1.7)
    p.drawLine(QLineF(2.4, length * 0.42, 2.4, length * 0.80))  # 羽纹
    p.restore()


def _wing_tip(sx, sy, deg, length=WING_LEN):
    """翅膀垂到 deg 度时翅尖在哪儿。0 度是竖直向下，负数往身前甩。"""
    rad = math.radians(deg)
    return sx + length * math.sin(-rad), sy + length * math.cos(rad)


def _wing_angles(o):
    """(近侧翅膀, 远侧翅膀) 现在垂到几度。远侧那只总比近侧多张开一点：它画在身子
    后面，不多伸出来一点就被身子整个挡住了。"""
    style = o["lstyle"]
    near, far = 14.0, 30.0
    if style == "dangle":
        near, far = -38.0, 62.0  # 被拎起来：翅膀往下撑
    elif style == "splay":
        near, far = -80.0, 128.0  # 往下掉：两只翅膀张开乱扑
    flap = o["flap"]
    if flap:
        near -= 94.0 * flap
        far += 100.0 * flap  # 远侧翅膀往身后上方举，才看得见
    ear = o.get("ear", 0.0)  # 耳朵摆动的相位；不带就是 0
    if ear:
        near += 6.0 * ear  # 企鹅没有耳朵：翅尖跟着抖一下
    return near, far


def _tail(p, pal, wag):
    """身后一小截硬尾巴，尖朝后下，随 tail 轻轻上下点。"""
    blob(p, [(37, 74), (16, 89 + wag * 0.18), (39, 90)], pal["body_bot"], pal["out"])


def draw_penguin(p, o, variant):
    pal = PENGUIN_PALS[variant]
    decor = _DECOR.get(variant, ())

    if o["lying"]:
        _lying(p, pal, o, variant)
        return

    sit = o["lstyle"] == "sit"
    # 摇摇摆摆：走路时身子绕脚跟前后轻晃。头不晃，帽子和围巾才不会错位
    rock = math.sin(o["ph"] * math.tau) * 3.2 if o["lstyle"] == "walk" else 0.0
    reach = o.get("reach", 0.0) if o["lstyle"] == "stand" else 0.0
    legs = _legs(o)
    near_deg, far_deg = _wing_angles(o)

    def body_turn():
        if sit:
            turn(p, *PENGUIN_SIT)
        if rock:
            turn(p, *ROCK_PIVOT, rock)

    p.save()
    body_turn()
    _tail(p, pal, o["tail"])
    p.restore()

    # 远侧的腿；远侧翅膀（往前伸的时候从肩上探出去，翅尖露在近侧翅膀的下面）
    for hx, hy, far, fx, fy, splay in legs:
        if far:
            _foot(p, hx, hy, fx, fy, pal["foot_far"], pal["out"], splay)
    p.save()
    body_turn()
    if reach:
        _wing(p, *WING_FAR, *PENGUIN_REACH["far"], pal["far"], pal["out"])
    else:
        _wing(p, *WING_FAR, *_wing_tip(*WING_FAR, far_deg), pal["far"], pal["out"])
    p.restore()

    # 身子 + 肚皮 + 近侧翅膀
    p.save()
    body_turn()
    cx, cy, rx, ry = BODY
    outline_ell(p, cx, cy, rx, ry, pal["body_top"], pal["body_bot"], pal["out"])
    clip = QPainterPath()
    clip.addEllipse(QRectF(cx - rx, cy - ry, rx * 2, ry * 2))
    p.setClipPath(clip)
    no_pen(p)
    p.setBrush(QColor(*pal["belly"]))
    ell(p, 74, 77, 17, 19)
    p.restore()
    p.save()
    body_turn()
    if reach:
        # 往前伸：近侧翅膀抬到胸前，压着肚皮伸出去（画在身子前面）
        _wing(p, *WING_FRONT, *PENGUIN_REACH["near"], pal["wing"], pal["out"])
    else:
        _wing(p, *WING_NEAR, *_wing_tip(*WING_NEAR, near_deg), pal["wing"], pal["out"])
    p.restore()

    # 头 + 小围巾（贴在头的下缘；头低得深了它跟着下去，见 _scarf）
    _head(p, pal, HEAD, HEAD_R, o, variant)
    if "scarf" in decor:
        _scarf(p, pal, o)

    # 近侧腿
    for hx, hy, far, fx, fy, splay in legs:
        if not far:
            _foot(p, hx, hy, fx, fy, pal["foot"], pal["out"], splay)


def _lying(p, pal, o, variant):
    """趴卧：肚子贴地压成一摊，头枕在前脚上，脚从屁股后面露出来。"""
    # 脚：从身子后头探出来
    p.save()
    p.translate(26, 94)
    p.rotate(28)
    pen(p, pal["out"], 1.5)
    p.setBrush(QColor(*pal["foot_far"]))
    ell(p, 0, 0, 7.4, 3.1)
    p.restore()
    p.save()
    p.translate(36, 97)
    p.rotate(18)
    pen(p, pal["out"], 1.5)
    p.setBrush(QColor(*pal["foot"]))
    ell(p, 0, 0, 7.8, 3.3)
    p.restore()
    # 压扁的身子 + 肚皮
    outline_ell(p, 60, 86, 39, 15, pal["body_top"], pal["body_bot"], pal["out"])
    p.save()
    clip = QPainterPath()
    clip.addEllipse(QRectF(60 - 39, 86 - 15, 78, 30))
    p.setClipPath(clip)
    no_pen(p)
    p.setBrush(QColor(*pal["belly"]))
    ell(p, 70, 93, 25, 7.5)
    p.restore()
    # 近侧翅膀搭在身前地上
    p.save()
    p.translate(58, 78)
    p.rotate(-36)
    vgrad(p, -2, 20, pal["body_top"], pal["wing"])
    pen(p, pal["out"], 2.0)
    ell(p, 0, 9, 6.0, 12.0)
    p.restore()
    _head(p, pal, (94, 69), (20.0, 19.0), o, variant, lying=True)


# ---------------------------------------------------------------- 头
def _head(p, pal, center, r, o, variant, lying=False):
    """画头。``center`` 是头心：点头、仰头时头绕着它转（和 compose 让帽子跟头的
    那个变换是同一个）。从这里往下，坐标的原点是头心，单位是站着时头的半径。"""
    hx, hy = center
    decor = _DECOR.get(variant, ())
    cute = "lashes" in decor
    tilt = -6.0 if lying else 0.0
    tilt += o.get("head_rot", 0.0)  # 点头 / 打哈欠时头绕头心转的角度; 老姿势没有这个键
    drop = o.get("head_dy", 0.0)  # 头心下沉的像素（负数是仰起来）
    p.save()
    p.translate(hx, hy + drop)
    if tilt:
        p.rotate(tilt)
    p.scale(r[0] / HEAD_R[0], r[1] / HEAD_R[1])

    ear = o.get("ear", 0.0)  # 耳朵摆动的相位；不带就是 0

    if "head_bow" not in decor:
        _tuft(p, ear, pal)  # 呆毛（压在头后面，只露头顶上那一截）；妹妹的呆毛系在蝴蝶结里
    _beak(p, o, pal)  # 喙（根藏在头里）
    outline_ell(p, 0, 0, HEAD_R[0], HEAD_R[1], pal["body_top"], pal["body_bot"], pal["out"])
    # 脸斑：眼睛、喙根、腮红都垫在这块暖白上，眼睛才看得清
    p.save()
    clip = QPainterPath()
    clip.addEllipse(QRectF(-HEAD_R[0], -HEAD_R[1], HEAD_R[0] * 2, HEAD_R[1] * 2))
    p.setClipPath(clip)
    no_pen(p)
    p.setBrush(QColor(*pal["belly"]))
    ell(p, 7, 3, 13, 14.5)
    p.restore()

    if "head_bow" in decor:
        # 头顶偏后的粉蝴蝶结。企鹅没有耳朵：ear 来了就让它抖一抖
        bow(p, -9.0 + 1.5 * ear, -19.0, 7.0, BOW_PINK, pal["out"], ang=-24.0 + 16.0 * ear)

    # 眼睛(压低)
    ey = -1 if not lying else 1
    eye(p, 5, ey, o["eye"], pal, rx=4.6, ry=5.8, gaze=o.get("gaze"))
    if o["eye"] in ("open", "wide") and cute:
        lashes(p, 5, ey, pal, 1)  # 睫毛(外眼角)
    blush(p, 1, 7, pal, a=110 if cute else 88)
    p.restore()


def _tuft(p, ear, pal):
    """头顶一小撮呆毛：三根往后掠的软羽。ear 键让末梢左右抖（企鹅没有耳朵，拿它顶上）。"""
    sway = ear * 3.0
    lift = 1.2 * abs(ear)  # 抖的时候末梢往上弹一点
    strands = (
        (-4.0, -18.0, -9.0 + sway, -27.0 - lift),
        (-1.0, -18.6, -3.0 + sway * 1.3, -29.2 - lift),
        (2.0, -18.2, 3.5 + sway, -26.2 - lift),
    )
    for color, width in ((pal["out"], 4.2), (pal["wing"], 2.0)):
        pen(p, color, width)
        p.setBrush(Qt.NoBrush)
        for x0, y0, x1, y1 in strands:
            path = QPainterPath()
            path.moveTo(x0, y0)
            path.quadTo((x0 + x1) / 2 - 1.6 + sway * 0.5, (y0 + y1) / 2, x1, y1)
            p.drawPath(path)


def _beak(p, o, pal):
    """喙：细长尖，微微往下钩。合着时上下两片咬在一起，中间一条嘴缝；
    张开时上喙抬起一点、下喙绕嘴角往下转，中间露出口腔和一点舌头。
    嘴角（转轴）藏在脸斑里，转多少都看不到接缝。

    ``mouth`` 是 ``flat`` 时（摇头嫌弃）两片咬得紧紧的：下喙压扁成一条线，整张嘴往下撇一点。
    张嘴的优先级是 ``gape`` > ``munch`` > ``flat`` > 自己的嘴型。"""
    gape = o.get("gape", 0.0)  # 嘴张开的程度 0~1（打哈欠）
    munch = o.get("munch")  # 咀嚼的程度 0~1；不带这个键就按嘴型画
    flat = o["mouth"] == "flat" and not (gape > 0.0 or munch)
    up, lo = 0.0, 0.0
    if gape > 0.0:
        up, lo = -9.0 * gape, 40.0 * gape
    elif munch:
        lo = 24.0 * munch  # 下喙一合一合，嚼得最起劲时舌头都看得到
    elif o["mouth"] == "o":
        up, lo = -2.5, 12.0  # 吃惊：嘴张开一条小缝
    elif o["mouth"] == "smile":
        up = lo = -3.0  # 整个喙微微上翘
    px, py = 14.0, 0.6  # 嘴角
    p.save()
    if flat:
        turn(p, px, py, 4.0)  # 嫌弃：喙尖往下撇
    if lo > up:
        tu = turned(35.0, 1.2, px, py, up)
        tl = turned(35.0, 1.2, px, py, lo)
        mouth = QPainterPath()
        mouth.moveTo(px - 1.0, py)
        mouth.lineTo(*tu)
        mouth.quadTo((tu[0] + tl[0]) / 2 + 2.0, (tu[1] + tl[1]) / 2, tl[0], tl[1])
        mouth.closeSubpath()
        pen(p, pal["out"], 1.6)
        p.setBrush(QColor(*BEAK_INSIDE))
        p.drawPath(mouth)
        if lo >= 20.0:
            # 舌头只画在嘴里：裁成嘴的形状再画
            p.save()
            p.setClipPath(mouth)
            no_pen(p)
            p.setBrush(QColor(*BEAK_TONGUE))
            ell(p, px + (tl[0] - px) * 0.52, py + (tl[1] - py) * 0.52 - 1.5, 4.6, 2.8)
            p.restore()
    for deg, upper in ((up, True), (lo, False)):
        path = QPainterPath()
        if upper:
            path.moveTo(13, -4.4)
            path.quadTo(24, -3.8, 35, 1.2)
            path.quadTo(24, 0.8, 13, 0.6)
        else:
            path.moveTo(13, 0.6)
            path.quadTo(24, 0.8, 35, 1.2)
            path.quadTo(24, 3.4 if flat else 5.6, 13, 2.8 if flat else 4.8)
        path.closeSubpath()
        p.save()
        if deg:
            turn(p, px, py, deg)
        vgrad(p, -4.4 if upper else 0.6, 1.2 if upper else 5.6, pal["beak"], pal["beak2"])
        pen(p, pal["out"], 2.0)
        p.drawPath(path)
        if upper:
            no_pen(p)  # 鼻孔
            p.setBrush(QColor(*pal["out"]))
            ell(p, 22.5, -1.5, 0.9, 0.9)
        p.restore()
    p.restore()


def _scarf(p, pal, o):
    """弟弟的蓝白条纹小围巾：带子贴着头的下缘绕一圈（两头藏到头后面去，右边停在
    喙的下面），身侧垂下一小截。节日那条红围巾更大，会把它整个盖住。

    围巾围的就是头根，所以头低得深了它跟着下去、前倾（小幅低头时留在原地）。这个变换和
    节日红围巾跟头的是同一个，两条始终叠在一起（头低到底时两条一起落后头几像素）。
    头往下点而围巾还没跟上去的时候，带子右边往回收一点，免得跑到喙根上去。"""
    drop = o.get("head_dy", 0.0)
    tilt = o.get("head_rot", 0.0)  # 老姿势没有这两个键
    k = min(1.0, max(0.0, (drop - SCARF_FOLLOW_FROM) / (SCARF_FOLLOW_FULL - SCARF_FOLLOW_FROM)))
    p.save()
    px, py = HEAD  # 绕头心转，和画头的 _head 一样
    p.translate(px, py + min(drop, SCARF_DROP_MAX) * k)
    p.rotate(tilt * k)
    p.translate(-px, -py)

    # 垂下来的那一截（先画，带子压住它的根）
    kx, ky = SCARF_KNOT
    p.save()
    p.translate(kx, ky)
    p.rotate(16.0)
    pen(p, pal["out"], 1.6)
    p.setBrush(QColor(*pal["scarf"]))
    rrect(p, -2.5, -1.0, 2.5, 10.5, 2.0)
    pen(p, pal["stripe"], 1.8)
    for y in (1.6, 4.4, 7.2):
        p.drawLine(QLineF(-2.4, y, 2.4, y))
    p.restore()

    # 带子：同一条弧画两遍粗线（先描边后填色），就是贴纸风的双描边
    cx, cy = SCARF_C
    rx, ry = SCARF_R
    start, span = SCARF_ARC
    span = max(SCARF_MIN_SPAN, span - 0.5 * tilt)  # 头往下点（tilt 为正），右边收回来
    band = QRectF(cx - rx, cy - ry, rx * 2, ry * 2)
    p.setBrush(Qt.NoBrush)
    for color, width in ((pal["out"], 7.4), (pal["scarf"], 5.2)):
        p.setPen(QPen(QColor(*color), width, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(band, int(start * 16), int(span * 16))
    # 白条：每隔 20 度横跨带子的一道（只画在带子范围内的；两头留出圆头）
    pen(p, pal["stripe"], 2.2)
    for deg in range(220, 320, 20):
        if not start + 12.0 < deg < start + span - 12.0:
            continue
        rad = math.radians(deg)
        c, s = math.cos(rad), math.sin(rad)
        p.drawLine(
            QLineF(
                cx + (rx - 2.3) * c,
                cy - (ry - 2.3) * s,
                cx + (rx + 2.3) * c,
                cy - (ry + 2.3) * s,
            )
        )
    p.restore()


PENGUIN = register(
    Character(
        id="penguin",
        name="冰冰",
        names={"en": "Bingbing"},
        emoji="🐧",
        variants=(
            Variant("m", "企鹅弟弟", PENGUIN_PAL_M, {"en": "Penguin boy"}),
            Variant("f", "企鹅妹妹", PENGUIN_PAL_F, {"en": "Penguin girl"}),
        ),
        draw=draw_penguin,
        # 台词在 resources/lines/penguin.json 的语言方案里（中英文对照），不写在代码里
        lines=load_lines("penguin"),
        catchphrase="嘎唧",
        persona="贴纸风小企鹅冰冰，是第一个从「桌外」出来见习的小家伙——屏幕的外面叫桌外，"
        "住着许多小家伙，偶尔从屏幕边缘走进来，喜欢就留下；它跟着学长猫猫鸭鸭学怎么陪伴，"
        "要认真写见习手记。认真、有点笨拙，爱记小本子，走路摇摇摆摆，怕热喜欢凉快，"
        "句尾常带「嘎唧」。",
        # 头顶（呆毛根下面一点）的画面坐标：节日帽子戴在这里；头心是点头时头绕着转的地方
        hat_anchor=(89.0, 14.0),
        head_pivot=HEAD,
    )
)

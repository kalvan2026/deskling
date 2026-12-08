"""猫猫：橘猫弟弟（蓝项圈金铃铛） / 奶油猫妹妹（粉蝴蝶结 + 睫毛）。

造型、配色、台词、人设都在这一个文件里。改完跑 ``make preview`` 看效果。
"""

import math

from PySide6.QtCore import QLineF, QRectF, Qt
from PySide6.QtGui import QColor, QPainterPath

from deskling.characters.base import Character, Variant, load_lines, register
from deskling.layout import GROUND, WALK_AMP, WALK_LIFT
from deskling.render.parts import (
    BOW_PINK,
    GRIP,
    blush,
    bow,
    collar,
    eye,
    lashes,
    limb,
    turn,
    turned,
)
from deskling.render.primitives import blob, ell, no_pen, outline_ell, pen

CAT_PAL_M = {  # 公: 橘猫
    "out": (94, 62, 46),  # 描边深棕
    "body_top": (255, 202, 138),  # 身体渐变亮
    "body_bot": (247, 155, 78),  # 身体渐变暗
    "stripe": (232, 137, 66),  # 条纹
    "belly": (255, 246, 232),  # 肚皮奶油
    "pink": (255, 138, 164),  # 耳内/鼻
    "blush": (255, 150, 170),  # 腮红
    "eye": (47, 44, 66),  # 眼睛
    "far": (223, 140, 72),  # 远侧腿
}
CAT_PAL_F = {  # 母: 奶油猫
    "out": (133, 94, 82),  # 描边暖棕(浅, 配奶油色更柔和)
    "body_top": (255, 240, 222),
    "body_bot": (252, 214, 186),
    "stripe": (245, 186, 168),  # 蜜桃条纹
    "belly": (255, 251, 246),
    "pink": (255, 158, 178),
    "blush": (255, 138, 158),
    "eye": (58, 50, 70),
    "far": (243, 206, 182),
}
CAT_PALS = {"m": CAT_PAL_M, "f": CAT_PAL_F}

# 每个形态戴什么：collar 项圈 / ear_bow 耳根蝴蝶结 / lashes 睫毛
_DECOR = {"m": ("collar",), "f": ("ear_bow", "lashes")}

CAT_HIPS = ((40, 80, 1), (72, 80, 1), (52, 84, 0), (84, 84, 0))
# (hip_x, hip_y, far) 顺序: 远后 → 远前 → 近后 → 近前
CAT_WALK_PH = (0.0, math.pi, math.pi, 0.0)  # 对角步态: 远后+近前同相
# 前爪往前伸（姿态键 reach = 1）时两只前爪的落点，按 CAT_HIPS 的下标：
# 近侧那只握在道具的握点上、抬得高一点；远侧那只低一点、靠后一点，两只错开都看得见。
CAT_REACH = {1: (99.0, 87.0), 3: GRIP}
# 坐着（姿态键 lstyle = "sit"）时后半身怎么转：绕肩 (84, 88) 往下转 14 度，屁股坐到
# 地上、前胸抬起来。头不跟着转——帽子和围巾是按头待在原地的时候量的。
CAT_SIT = (84.0, 88.0, -14.0)
CAT_SIT_TAIL = turned(28.0, 64.0, *CAT_SIT)  # 尾巴根跟着身子挪到哪儿
# 抖耳朵（姿态键 ear = 1）时耳朵绕头心甩开多少度：正数往外倒，负数往里立。
# 绕头心转，耳根就一直贴着头缘
CAT_EAR_SWING = 12.0
# 头低到这个深度（姿态键 head_dy）就压到近侧腿上了。再低（叼东西、吃东西），
# 近侧腿画到头后面去，不然会横在脸上
CAT_HEAD_OVER_LEGS = 6.0


def _ear(p, hx, hy, r, side, pal, swing=0.0):
    """圆润猫耳: 圆角三角, 粉色内耳不到尖。side=-1 左 / +1 右。
    swing 是绕头心转的角度（抖耳朵）；0 就不转，画出来的和从前一样"""
    if swing:
        p.save()
        turn(p, hx, hy, swing)
    path = QPainterPath()
    path.moveTo(hx + side * r * 0.28, hy - r * 0.96)  # 耳根前(靠头顶中线)
    path.quadTo(
        hx + side * r * 0.40, hy - r * 1.36, hx + side * r * 0.60, hy - r * 1.36
    )  # 前缘 → 圆耳尖
    path.quadTo(hx + side * r * 0.88, hy - r * 1.24, hx + side * r * 0.94, hy - r * 0.52)  # 后缘
    path.closeSubpath()
    pen(p, pal["out"], 2.1)
    p.setBrush(QColor(*pal["body_top"]))
    p.drawPath(path)
    inner = QPainterPath()
    inner.moveTo(hx + side * r * 0.40, hy - r * 0.88)
    inner.quadTo(
        hx + side * r * 0.50, hy - r * 1.22, hx + side * r * 0.60, hy - r * 1.24
    )  # 内耳尖(留出描边)
    inner.quadTo(hx + side * r * 0.78, hy - r * 1.12, hx + side * r * 0.80, hy - r * 0.62)
    inner.closeSubpath()
    no_pen(p)
    p.setBrush(QColor(*pal["pink"]))
    p.drawPath(inner)
    if swing:
        p.restore()


def _legs(o):
    """按姿态返回 [(hip_x, hip_y, far, foot_x, foot_y), ...]。
    步态: sin>=0 支撑期(脚贴地从前扫到后), sin<0 摆动期(脚抬起从后摆到前)。"""
    style = o["lstyle"]
    ph = o["ph"] * math.tau
    ground = GROUND - 2  # 脚掌中心贴地
    reach = o.get("reach", 0.0)  # 前爪往前伸的程度 0~1; 老姿势没有这个键
    out = []
    for i, (hx, hy, far) in enumerate(CAT_HIPS):
        front = i % 2 == 1
        if style == "stand":
            fx, fy = hx + (1 if front else -1), ground
            if reach > 0.0 and front:
                tx, ty = CAT_REACH[i]
                fx += (tx - fx) * reach
                fy += (ty - fy) * reach
        elif style == "walk":
            p2 = ph + CAT_WALK_PH[i]
            fx = hx + WALK_AMP * math.cos(p2)
            fy = ground - max(0.0, -math.sin(p2)) * WALK_LIFT
        elif style == "dangle":
            p2 = ph + i * 1.3
            fx = hx + math.sin(p2) * 3.5
            fy = hy + 16 + math.cos(p2) * 1.2
        elif style == "splay":
            fx, fy = hx + (9 if front else -9), ground - 3
        elif style == "kick":
            k = max(0.0, math.sin(ph + CAT_WALK_PH[i]))
            fx, fy = hx + k * 13, ground - k * 5
        elif style == "sit":
            # 坐着：前腿笔直撑地。后腿收进身子，都画到身子后面去——
            # 远侧那只的脚掌从肚子底下探出来一点，近侧那只整个藏住
            if front:
                fx, fy = hx + 3.0, ground
            elif far:
                fx, fy = 68.0, ground - 0.5
            else:
                fx, fy = 54.0, 90.0
            far = True
        else:
            fx, fy = hx, ground
        out.append((hx, hy, bool(far), fx, fy))
    return out


def draw_cat(p, o, variant):
    pal = CAT_PALS[variant]
    decor = _DECOR.get(variant, ())

    if not o["lying"]:
        sit = o["lstyle"] == "sit"  # 坐着：后半身坐到地上（CAT_SIT），头留在原地
        # 尾巴: 贴纸双描边曲线 + 深色尾尖
        wag = o["tail"]
        tail_path = QPainterPath()
        tail_path.moveTo(*(CAT_SIT_TAIL if sit else (28, 64)))
        tail_path.quadTo(4, 56, 10, 26 - wag)
        pen(p, pal["out"], 10.5)
        p.setBrush(Qt.NoBrush)
        p.drawPath(tail_path)
        pen(p, pal["body_bot"], 6.8)
        p.drawPath(tail_path)
        no_pen(p)
        p.setBrush(QColor(*pal["stripe"]))
        ell(p, 10, 26 - wag, 4.4, 4.4)

        legs = _legs(o)
        # 远侧腿
        for hx, hy, far, fx, fy in legs:
            if far:
                limb(p, hx, hy, fx, fy, 8.2, pal["far"], pal["out"], 4.0, 2.8)

        # 身体(豆形) + 肚皮 + 条纹
        p.save()
        if sit:
            turn(p, *CAT_SIT)
        outline_ell(p, 58, 68, 34, 25, pal["body_top"], pal["body_bot"], pal["out"])
        clip = QPainterPath()
        clip.addEllipse(QRectF(58 - 34, 68 - 25, 68, 50))
        p.setClipPath(clip)
        no_pen(p)
        p.setBrush(QColor(*pal["belly"]))
        ell(p, 60, 82, 24, 12)
        pen(p, pal["stripe"], 6)
        for x0, y0, x1, y1 in ((42, 49, 45, 59), (56, 45, 57, 55), (70, 49, 68, 59)):
            p.drawLine(QLineF(x0, y0, x1, y1))
        p.restore()

        # 头低到近侧腿上了（叼东西）：腿画到头后面，让头挡住它
        head_low = o.get("head_dy", 0.0) >= CAT_HEAD_OVER_LEGS
        if head_low:
            _near_legs(p, legs, pal)

        # 项圈(画在头之前, 只露出下巴下一段弧 + 铃铛), 再画头
        if "collar" in decor:
            collar(p, 86, 64, pal)
        _head(p, pal, (90, 44), 30, o, variant)

        if not head_low:
            _near_legs(p, legs, pal)  # 近侧腿
    else:
        # 趴卧: 压扁身体 + 头贴地 + 尾巴卷身前
        tail_path = QPainterPath()
        tail_path.moveTo(26, 88)
        tail_path.quadTo(44, 102, 66, 94)
        pen(p, pal["out"], 10)
        p.setBrush(Qt.NoBrush)
        p.drawPath(tail_path)
        pen(p, pal["body_bot"], 7)
        p.drawPath(tail_path)
        outline_ell(p, 58, 84, 40, 17, pal["body_top"], pal["body_bot"], pal["out"])
        p.save()
        clip = QPainterPath()
        clip.addEllipse(QRectF(58 - 40, 84 - 17, 80, 34))
        p.setClipPath(clip)
        no_pen(p)
        p.setBrush(QColor(*pal["belly"]))
        ell(p, 60, 93, 26, 9)
        pen(p, pal["stripe"], 5)
        p.drawLine(QLineF(46, 70, 48, 78))
        p.drawLine(QLineF(62, 68, 62, 76))
        p.restore()
        _head(p, pal, (94, 72), 24, o, variant, lying=True)


def _near_legs(p, legs, pal):
    for hx, hy, far, fx, fy in legs:
        if not far:
            limb(p, hx, hy, fx, fy, 9.0, pal["body_bot"], pal["out"])


def _head(p, pal, center, r, o, variant, lying=False):
    hx, hy = center
    decor = _DECOR.get(variant, ())
    cute = "lashes" in decor
    # 点头 / 低头 / 打哈欠: 头心下沉 head_dy 像素、再绕头心前倾 head_rot 度。
    # 都是姿态表里可选的键，老姿势不带，这里的平移旋转就一次也不做。
    drop = o.get("head_dy", 0.0)
    tilt = o.get("head_rot", 0.0)
    moved = bool(drop or tilt)
    if moved:
        p.save()
        p.translate(hx, hy + drop)
        p.rotate(tilt)
        p.translate(-hx, -hy)
    # 耳朵(先画, 压在头后面): 圆润小耳, 留出大额头。姿态键 ear 让两只耳朵一起甩
    ear = o.get("ear", 0.0) * CAT_EAR_SWING
    _ear(p, hx, hy, r, -1, pal, -ear)
    _ear(p, hx, hy, r, 1, pal, ear)
    # 耳根粉色蝴蝶结(贴耳根, 不遮耳朵)
    if "ear_bow" in decor:
        bow(p, hx - r * 0.74, hy - r * 0.98, 7.0, BOW_PINK, pal["out"], ang=-24)

    # 头(圆脸, 大额头)
    outline_ell(p, hx, hy, r, r * 0.94, pal["body_top"], pal["body_bot"], pal["out"])
    p.save()
    clip = QPainterPath()
    clip.addEllipse(QRectF(hx - r, hy - r * 0.94, r * 2, r * 2 * 0.94))
    p.setClipPath(clip)
    # 白色口鼻(居中宽扁, 垫在眼睛/鼻子下面)
    no_pen(p)
    p.setBrush(QColor(255, 252, 246))
    ell(p, hx, hy + 13.2, 10.0, 5.4)
    p.restore()

    # 表情: 五官压在脸的最低处(chibi 可爱规则), 全部居中对齐双眼
    ey = hy + (6.5 if not lying else 4)
    gaze = o.get("gaze")  # 眼珠朝鼠标偏一点；姿态表里没有这个键就是 None
    eye(p, hx - 9.5, ey, o["eye"], pal, rx=6.0, ry=7.6, gaze=gaze)
    eye(p, hx + 9.5, ey, o["eye"], pal, rx=6.0, ry=7.6, gaze=gaze)
    if o["eye"] in ("open", "wide") and cute:
        lashes(p, hx - 9.5, ey, pal, -1)  # 睫毛(睁眼才有)
        lashes(p, hx + 9.5, ey, pal, 1)
    blush(p, hx - 16.5, ey + 8.5, pal, a=120 if cute else 95)
    blush(p, hx + 16.5, ey + 8.5, pal, a=120 if cute else 95)
    # 鼻子(小圆三角, 任何表情都画)
    no_pen(p)
    blob(p, [(hx - 2.2, hy + 11.8), (hx + 2.2, hy + 11.8), (hx, hy + 14.4)], pal["pink"])
    # 嘴
    munch = o.get("munch", 0.0)  # 嚼东西（姿态键 munch 0~1）: 鼻子底下张开一个小圆口
    if o.get("gape", 0.0) > 0.0:
        _yawn_mouth(p, hx, hy, o["gape"], pal)  # 打哈欠: 张大嘴，眼睛闭不闭都画
    elif munch > 0.0:
        _yawn_mouth(p, hx, hy, 0.4 * munch, pal)
    else:
        pen(p, pal["eye"], 1.5)
        p.setBrush(Qt.NoBrush)
        if o["mouth"] == "flat":  # 摇头嫌弃: 嘴闭成一条扁扁的线
            p.drawLine(QLineF(hx - 4.0, hy + 17.2, hx + 4.0, hy + 17.2))
        elif o["mouth"] == "o" and o["eye"] in ("open", "wide"):
            p.setBrush(QColor(*pal["eye"]))
            ell(p, hx, hy + 18.5, 2.3, 3.0)
        elif o["mouth"] == "smile":
            p.drawArc(QRectF(hx - 5.5, hy + 12.2, 11, 8), 200 * 16, 140 * 16)
        else:  # 小巧 ω
            p.drawArc(QRectF(hx - 3.4, hy + 12.6, 3.4, 4.4), 190 * 16, 140 * 16)
            p.drawArc(QRectF(hx, hy + 12.6, 3.4, 4.4), 210 * 16, 140 * 16)
    # 胡须(短, 微翘)
    pen(p, pal["eye"], 1.15)
    wy = ey + 6.5
    p.drawLine(QLineF(hx - r + 4, wy, hx - r - 3.5, wy - 2.8))
    p.drawLine(QLineF(hx - r + 4, wy + 3, hx - r - 3.5, wy - 0.2))
    p.drawLine(QLineF(hx + r - 4, wy, hx + r + 3.5, wy - 2.8))
    p.drawLine(QLineF(hx + r - 4, wy + 3, hx + r + 3.5, wy - 0.2))
    if moved:
        p.restore()


def _yawn_mouth(p, hx, hy, gape, pal):
    """打哈欠的嘴: 鼻子底下一个张开的椭圆口, 越张越大, 底下露一点舌头。gape 取 0~1。"""
    cy = hy + 18.8
    rx, ry = 1.6 + 3.6 * gape, 1.4 + 3.4 * gape
    pen(p, pal["out"], 1.5)
    p.setBrush(QColor(*pal["eye"]))
    ell(p, hx, cy, rx, ry)
    if gape > 0.4:
        # 舌头只画在嘴里: 裁成嘴的形状再画
        p.save()
        clip = QPainterPath()
        clip.addEllipse(QRectF(hx - rx, cy - ry, rx * 2, ry * 2))
        p.setClipPath(clip)
        no_pen(p)
        p.setBrush(QColor(*pal["pink"]))
        ell(p, hx, cy + ry * 0.62, rx * 0.7, ry * 0.42)
        p.restore()


CAT = register(
    Character(
        id="cat",
        name="猫猫",
        names={"en": "Kitty"},
        emoji="🐱",
        variants=(
            Variant("m", "橘猫弟弟", CAT_PAL_M, {"en": "Ginger"}),
            Variant("f", "奶油猫妹妹", CAT_PAL_F, {"en": "Cream"}),
        ),
        draw=draw_cat,
        # 台词在 resources/lines/cat.json 的语言方案里（中英文对照），不写在代码里
        lines=load_lines("cat"),
        catchphrase="喵",
        persona="贴纸风小猫，嘴上有点傲娇，心里黏人，爱吐槽改需求、加班和发版，句尾常带「喵」。",
        # 头顶（两只耳朵之间）的画面坐标：节日帽子戴在这里；头心是点头时头绕着转的地方
        hat_anchor=(88.0, 15.0),
        head_pivot=(90.0, 44.0),
    )
)

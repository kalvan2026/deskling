"""示例角色：团子。演示怎么给 Deskling 加一只新宠物。

把它变成内置角色只要两步：

1. 把这个文件拷到 ``src/deskling/characters/``
2. 在 ``src/deskling/characters/__init__.py`` 里 import 它

然后 ``make preview`` 就能在对照图里看到它，右键菜单里也能选到它。
完整的说明见 docs/EXTENSION.md。
"""

import math

from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor

from deskling.audio import synth
from deskling.characters.base import Character, Lines, Variant, register
from deskling.layout import GROUND, WALK_AMP
from deskling.render.parts import blush, eye
from deskling.render.primitives import ell, no_pen, outline_ell, pen

MOCHI_PAL = {
    "out": (150, 122, 104),  # 描边：暖灰棕
    "body_top": (255, 255, 255),  # 身体渐变的上半
    "body_bot": (246, 232, 214),  # 身体渐变的下半
    "blush": (255, 150, 170),  # 腮红
    "eye": (58, 50, 70),  # 眼睛。公共部件 eye() 和 blush() 需要这两个键
    "foot": (236, 218, 198),
}
MOCHI_PINK = dict(  # 粉团子：在白团子的基础上换几个颜色
    MOCHI_PAL,
    body_top=(255, 240, 244),
    body_bot=(250, 214, 224),
    foot=(240, 200, 212),
)
PALS = {"m": MOCHI_PAL, "f": MOCHI_PINK}


def _feet(o):
    """按姿态返回两只脚的落点 [(x, y), (x, y)]。"""
    style = o["lstyle"]
    phase = o["ph"] * math.tau
    ground = GROUND - 2
    if style == "walk":  # 支撑脚贴地往后扫，摆动脚抬起往前迈
        return [
            (48 + WALK_AMP * math.cos(phase), ground - max(0.0, -math.sin(phase)) * 5),
            (
                74 + WALK_AMP * math.cos(phase + math.pi),
                ground - max(0.0, math.sin(phase)) * 5,
            ),
        ]
    if style == "dangle":  # 被拎着：脚垂下来晃
        return [(50 + math.sin(phase) * 3, 92), (72 + math.cos(phase) * 3, 92)]
    if style == "splay":  # 下落：脚张开
        return [(42, ground - 2), (80, ground - 2)]
    if style == "kick":  # 跳舞：一只脚踢起来
        kick = max(0.0, math.sin(phase))
        return [(48 + kick * 12, ground - kick * 6), (74, ground)]
    return [(48, ground), (74, ground)]


def draw_mochi(p, o, variant):
    """画一帧。o 是姿态参数，字段含义见 render/poses.py 的说明。"""
    pal = PALS[variant]
    lying = o["lying"]
    cx, cy, rx, ry = (62, 84, 42, 16) if lying else (62, 70, 36, 27)

    for fx, fy in _feet(o):  # 脚在身体后面，先画
        no_pen(p)
        p.setBrush(QColor(*pal["foot"]))
        ell(p, fx, fy, 6.5, 3.6)

    # 身体：一个软软的团子
    outline_ell(p, cx, cy, rx, ry, pal["body_top"], pal["body_bot"], pal["out"])

    # 脸。两个形态只差颜色
    face_x = 84 if lying else 76
    face_y = cy - 2
    eye(p, face_x - 11, face_y, o["eye"], pal, rx=5.2, ry=6.6)
    eye(p, face_x + 6, face_y, o["eye"], pal, rx=5.2, ry=6.6)
    blush(p, face_x - 20, face_y + 7, pal)
    blush(p, face_x + 15, face_y + 7, pal)
    pen(p, pal["eye"], 1.5)
    if o["mouth"] == "o":  # 吃惊：张着嘴
        no_pen(p)
        p.setBrush(QColor(*pal["eye"]))
        ell(p, face_x - 2.5, face_y + 12, 2.0, 2.6)
    else:  # 平时：小小的 ω
        p.drawArc(QRectF(face_x - 6.2, face_y + 7.6, 3.6, 4.4), 190 * 16, 140 * 16)
        p.drawArc(QRectF(face_x - 2.6, face_y + 7.6, 3.6, 4.4), 210 * 16, 140 * 16)


def _synth_chirp(out, rng):
    """合成叫声：短短一声往上扬的「啾」。往 out 里追加采样点（int16）。"""
    rate = synth.SR
    duration = 0.22
    phase = 0.0
    for i in range(int(rate * duration)):
        t = i / rate
        freq = 900.0 + 900.0 * (t / duration)
        phase += math.tau * freq / rate
        envelope = min(1.0, t / 0.01) * max(0.0, 1.0 - t / duration)
        out.append(int(math.sin(phase) * envelope * 12000))


synth.register_recipe("mochi", _synth_chirp)

MOCHI = register(
    Character(
        id="mochi",
        name="团子",
        emoji="🍡",
        variants=(
            Variant("m", "白团子", MOCHI_PAL),
            Variant("f", "粉团子", MOCHI_PINK),
        ),
        draw=draw_mochi,
        lines=Lines(
            idle=(
                "啾~",
                "软软的",
                "今天也想躺在键盘上",
                "别捏我，会变形的！",
                "摸鱼吗？带我一个",
            ),
            land=("啾！", "摔成饼了…", "还好我是软的"),
            sleep=("Zzz…", "团子要发一会儿呆"),
            wake=("啾？谁在叫我", "醒了醒了"),
            owner_back=("啾！你回来啦！", "我一直在这里等你"),
            greeting="啾~ 团子来啦",
        ),
        catchphrase="啾",
        persona="一只软乎乎的糯米团子，说话简短，爱撒娇，句尾常带「啾」。",
    )
)

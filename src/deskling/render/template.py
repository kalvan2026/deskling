"""通用造型模板：用一份 JSON 就能捏出一只简单的圆润团子。

资源包没有代码，画不了任意造型——这个模板把「mochi 式单团子」的绘制
逻辑参数化：体型比例、眼睛、嘴、腮红、肚皮、脚、装饰都从 JSON 里来，
配色走正常的 palette。参数越界会被夹进安全范围（``normalize_template``
永远返回画得出来的参数，不抛异常），坏一处配色不至于废掉整只。

包作者想改造型，读 docs/EXTENSION.md 的「资源包」一节。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Tuple

from PySide6.QtCore import QLineF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter

from deskling.layout import GROUND, SW, WALK_AMP
from deskling.render.parts import BOW_PINK, GRIP, blush, bow, collar, eye, lashes, turn
from deskling.render.primitives import ell, no_pen, outline_ell, pen

# palette 的公共键。资源包 colors 里出现别的键会被忽略并记一条说明。
PALETTE_KEYS = ("out", "body_top", "body_bot", "blush", "eye", "belly", "foot")

DEFAULT_PALETTE: Dict[str, Tuple[int, int, int]] = {
    "out": (150, 122, 104),
    "body_top": (255, 255, 255),
    "body_bot": (246, 232, 214),
    "blush": (255, 150, 170),
    "eye": (58, 50, 70),
    "belly": (255, 251, 244),
    "foot": (236, 218, 198),
}

# 嘴型。JSON 里写了不认识的，回退 omega。
MOUTHS = ("omega", "dot", "smile")

# 装饰名。只从既有部件里选，不发明新装饰。
DECOR_NAMES = ("bow", "lashes", "collar")

# 抖耳朵（姿态键 ear = 1）：团子没有耳朵，头顶有蝴蝶结就甩蝴蝶结（转多少度、
# 横着挪几像素），没有就整个身子绕脚底极轻微地晃一下（多少度）
BOW_FLICK_DEG = 24.0
BOW_FLICK_DX = 2.0
BODY_SWAY_DEG = 3.0
# 脸往下沉的余量至少留这么多：点头、看书时脸就沉这么深，不能被下面的夹限碰到
MIN_FACE_DROP = 3.6
# 头低得深的时候（叼东西、吃东西）脸最多沉到身体中线以下这么远（按身子高度算）：
# 再低嘴就画到身上边缘外面去了
MAX_FACE_DROP = 0.26


@dataclass(frozen=True)
class Template:
    """normalize 之后的一只模板角色：参数、装饰（按形态 id）。"""

    params: Dict[str, float]
    mouth: str
    palette: Dict[str, Tuple[int, ...]]  # colors 的生效值（基础配色）
    pals: Dict[str, Dict[str, Tuple[int, ...]]] = field(default_factory=dict)  # 形态 id -> 配色
    decors: Dict[str, Tuple[str, ...]] = field(default_factory=dict)  # 形态 id -> 装饰


def _clamp(value, default: float, lo: float, hi: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    if v != v:  # NaN
        return default
    return min(hi, max(lo, v))


def _clamp_color(value) -> Tuple[int, int, int]:
    """一个 [r, g, b] 数组夹成合法 RGB。不是数组就返回白色。"""
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        return (255, 255, 255)
    try:
        return tuple(min(255, max(0, int(round(float(v))))) for v in value)  # type: ignore[return-value]
    except (TypeError, ValueError):
        return (255, 255, 255)


# 参数名 -> (默认值, 下限, 上限)。normalize 时越界夹进范围，缺省补默认。
PARAM_RANGES: Dict[str, Tuple[float, float, float]] = {
    "body_rx": (36.0, 18.0, 48.0),
    "body_ry": (27.0, 10.0, 40.0),
    "body_cy": (70.0, 50.0, 92.0),
    "eye_dx": (9.0, 4.0, 24.0),
    "eye_dy": (-2.0, -8.0, 8.0),
    "eye_rx": (5.2, 2.0, 10.0),
    "eye_ry": (6.6, 2.0, 12.0),
    "blush_dx": (18.0, 8.0, 32.0),
    "blush_dy": (7.0, 0.0, 15.0),
}

KNOWN_TEMPLATE_KEYS = ("body", "eyes", "mouth", "blush", "belly", "feet", "colors")


def normalize_template(raw: Mapping) -> Tuple[Template, Tuple[str, ...]]:
    """把 JSON 里的 template 段规整成画得出来的参数。永远不抛异常。

    返回 (Template, 说明清单)。说明里是「越界被夹取」「不认识的键被忽略」
    这类值得告诉包作者的话，不是致命错误。
    """
    raw = raw if isinstance(raw, Mapping) else {}
    notes: List[str] = []
    unknown = [str(k) for k in raw if str(k) not in KNOWN_TEMPLATE_KEYS]
    if unknown:
        notes.append("template 里不认识的键已忽略: " + ", ".join(unknown))

    body = raw.get("body") if isinstance(raw.get("body"), Mapping) else {}
    eyes = raw.get("eyes") if isinstance(raw.get("eyes"), Mapping) else {}
    blush_raw = raw.get("blush") if isinstance(raw.get("blush"), Mapping) else {}

    params: Dict[str, float] = {}
    for name, (default, lo, hi) in PARAM_RANGES.items():
        section, key = body, name
        if name.startswith("eye_"):
            section, key = eyes, name[4:]
        elif name.startswith("blush_"):
            section, key = blush_raw, name[6:]
        params[name] = _clamp(section.get(key, default), default, lo, hi)

    # 关掉的部件：blush.show=false / belly=false / feet=false
    params["show_blush"] = 1.0 if bool(blush_raw.get("show", True)) else 0.0
    params["show_belly"] = 1.0 if bool(raw.get("belly", True)) else 0.0
    params["show_feet"] = 1.0 if bool(raw.get("feet", True)) else 0.0

    mouth = str(raw.get("mouth") or "omega").strip()
    if mouth not in MOUTHS:
        notes.append(f"嘴型 {mouth!r} 不认识，已回退 omega（可选: {'/'.join(MOUTHS)}）")
        mouth = "omega"

    colors_raw = raw.get("colors") if isinstance(raw.get("colors"), Mapping) else {}
    palette = dict(DEFAULT_PALETTE)
    for key in PALETTE_KEYS:
        if key in colors_raw:
            palette[key] = _clamp_color(colors_raw[key])
    bad = [str(k) for k in colors_raw if str(k) not in PALETTE_KEYS]
    if bad:
        notes.append("colors 里不认识的键已忽略: " + ", ".join(bad))

    return Template(params=params, mouth=mouth, palette=palette), tuple(notes)


def make_draw(t: Template):
    """返回模板角色的绘制函数 (painter, 姿态参数, 形态 id)。

    形态配色已经合并进 ``t.pals``（资源包加载器负责），这里只按 id 查；
    查不到就退回基础配色（与内置角色的回退惯例一致）。
    """

    def draw(p: QPainter, o: dict, variant: str) -> None:
        pal = t.pals.get(variant) or t.palette
        lying = o["lying"]
        cx = 62
        decor = t.decors.get(variant, ())
        ear = o.get("ear", 0.0)  # 抖耳朵：没有蝴蝶结可甩的团子，整个身子极轻微地晃
        if ear and "bow" not in decor:
            p.save()
            turn(p, cx, GROUND, BODY_SWAY_DEG * ear)
        if lying:
            rx = t.params["body_rx"] * 1.15
            ry = t.params["body_ry"] * 0.6
            cy = GROUND - 16
        else:
            rx = t.params["body_rx"]
            ry = t.params["body_ry"]
            cy = t.params["body_cy"]

        if t.params["show_feet"] >= 0.5:
            for fx, fy in _feet(o, rx):
                no_pen(p)
                p.setBrush(QColor(*pal["foot"]))
                ell(p, fx, fy, 6.5, 3.6)

        if "collar" in decor:
            # 团子没有脖子：项圈画在身体顶上，露出的那截弧正好贴着身体
            collar(p, cx, cy - ry + 9, pal)

        outline_ell(p, cx, cy, rx, ry, pal["body_top"], pal["body_bot"], pal["out"])

        if t.params["show_belly"] >= 0.5:
            no_pen(p)
            p.setBrush(QColor(*pal["belly"]))
            ell(p, cx, cy + ry * 0.55, rx * 0.7, ry * 0.42)

        # 脸。趴卧时脸挪到身体右侧（贴着地的团子把脸偏过来）
        face_x = cx + (rx * 0.6 if lying else rx * 0.38)
        face_y = cy - ry * 0.15 if lying else cy + t.params["eye_dy"]
        face_y = min(max(face_y, cy - ry * 0.7), cy + ry * 0.5)
        drop = o.get("head_dy", 0.0)  # 点头 / 低头: 团子没有分开的头, 就让整张脸下沉
        if drop:
            # 低得深的时候（叼东西、吃东西）嘴得留在身上：脸最多沉到这儿
            face_y += min(drop, max(MIN_FACE_DROP, cy + ry * MAX_FACE_DROP - face_y))
        ex = t.params["eye_dx"] * (0.8 if lying else 1.0)
        gaze = o.get("gaze")
        eye(
            p,
            face_x - ex,
            face_y,
            o["eye"],
            pal,
            rx=t.params["eye_rx"],
            ry=t.params["eye_ry"],
            gaze=gaze,
        )
        eye(
            p,
            face_x + ex,
            face_y,
            o["eye"],
            pal,
            rx=t.params["eye_rx"],
            ry=t.params["eye_ry"],
            gaze=gaze,
        )
        if "lashes" in decor and o["eye"] in ("open", "wide"):
            lashes(p, face_x - ex, face_y, pal, -1)
            lashes(p, face_x + ex, face_y, pal, 1)
        if t.params["show_blush"] >= 0.5:
            bd = t.params["blush_dx"] * (0.8 if lying else 1.0)
            blush(p, face_x - bd, face_y + t.params["blush_dy"], pal)
            blush(p, face_x + bd, face_y + t.params["blush_dy"], pal)
        if "bow" in decor:
            bow(
                p,
                cx + BOW_FLICK_DX * ear,
                cy - ry - 1,
                7.0,
                BOW_PINK,
                pal["out"],
                ang=-8 + BOW_FLICK_DEG * ear,
            )

        _mouth(
            p,
            t.mouth,
            face_x,
            face_y,
            pal,
            o.get("gape", 0.0),
            o.get("munch", 0.0),
            flat=o.get("mouth") == "flat",
        )
        if ear and "bow" not in decor:
            p.restore()

    return draw


def _mouth(
    p: QPainter,
    mouth: str,
    face_x: float,
    face_y: float,
    pal,
    gape: float = 0.0,
    munch: float = 0.0,
    flat: bool = False,
) -> None:
    """团子的嘴。``gape``（打哈欠）> ``munch``（嚼东西）> ``flat``（闭成一条线）> 自己的嘴型。"""
    my = face_y + 10.5
    if gape > 0.0:  # 打哈欠: 张开一个椭圆口
        pen(p, pal["out"], 1.5)
        p.setBrush(QColor(*pal["eye"]))
        ell(p, face_x, my + 1.0 + 2.0 * gape, 1.6 + 3.2 * gape, 1.4 + 3.6 * gape)
        return
    if munch > 0.0:  # 嚼东西：嘴一张一合，张开一个不大的椭圆口
        pen(p, pal["out"], 1.5)
        p.setBrush(QColor(*pal["eye"]))
        ell(p, face_x, my + 1.0, 1.4 + 2.0 * munch, 1.2 + 2.6 * munch)
        return
    if flat:  # 摇头嫌弃：嘴闭成一条扁扁的线
        pen(p, pal["eye"], 1.5)
        p.drawLine(QLineF(face_x - 3.2, my + 1.5, face_x + 3.2, my + 1.5))
        return
    if mouth == "dot":  # 吃惊的小圆嘴
        no_pen(p)
        p.setBrush(QColor(*pal["eye"]))
        ell(p, face_x, my + 1.0, 2.0, 2.6)
        return
    pen(p, pal["eye"], 1.5)
    p.setBrush(Qt.NoBrush)
    if mouth == "smile":
        p.drawArc(QRectF(face_x - 5.5, my - 3.0, 11, 8), 200 * 16, 140 * 16)
    else:  # omega
        p.drawArc(QRectF(face_x - 5.4, my, 3.6, 4.4), 190 * 16, 140 * 16)
        p.drawArc(QRectF(face_x - 1.8, my, 3.6, 4.4), 210 * 16, 140 * 16)


def _feet(o: dict, rx: float):
    """两只脚的落点。mochi 的方案按体型比例缩放。"""
    style = o["lstyle"]
    phase = o["ph"] * math.tau
    ground = GROUND - 2
    span = rx * 0.72
    inset = rx * 0.2
    if style == "walk":  # 支撑脚贴地往后扫，摆动脚抬起往前迈
        return [
            (62 - span + WALK_AMP * math.cos(phase), ground - max(0.0, -math.sin(phase)) * 5),
            (
                62 + span + WALK_AMP * math.cos(phase + math.pi),
                ground - max(0.0, math.sin(phase)) * 5,
            ),
        ]
    if style == "dangle":  # 被拎着：脚垂下来晃
        y = GROUND - 8
        return [(62 - span + math.sin(phase) * 3, y), (62 + span + math.cos(phase) * 3, y)]
    if style == "splay":  # 下落：脚张开
        return [(62 - span - inset, ground - 2), (62 + span + inset, ground - 2)]
    if style == "kick":  # 跳舞：一只脚踢起来
        kick = max(0.0, math.sin(phase))
        return [(62 - span + kick * 12, ground - kick * 6), (62 + span, ground)]
    reach = o.get("reach", 0.0)  # 前伸（拥抱 / 扫尘）：两只脚一起往前抬
    if reach > 0.0:
        # 靠脸的那只落在道具的握点上（身子特别宽时往外挪一点，别埋进自己身体里）；
        # 另一只抬到身子底下，被身体挡住，看上去就是「把脚伸了出去」
        front = max(GRIP[0], 62.0 + rx - 4.0)
        return [
            (62 - span + 10.0 * reach, ground - 8.0 * reach),
            (62 + span + (front - 62.0 - span) * reach, ground + (GRIP[1] - ground) * reach),
        ]
    return [(62 - span, ground), (62 + span, ground)]  # stand（sit 也是它：团子没有腿可收）


def hat_anchor(t: Template) -> Tuple[float, float]:
    """节日帽子戴的位置（画面坐标）：团子没有分开的头，就戴在身体顶上、脸的那一侧。"""
    return (62.0 + t.params["body_rx"] * 0.38, t.params["body_cy"] - t.params["body_ry"])


def head_rect(t: Template) -> Tuple[int, int, int, int]:
    """托盘头像的裁剪框（画布坐标 x, y, w, h）。模板角色没有分离的头，
    就裁身体上部（含眼睛的那一带），按体型比例算。"""
    rx, ry, cy = t.params["body_rx"], t.params["body_ry"], t.params["body_cy"]
    w = int(min(SW, max(48.0, rx * 2.0)))
    h = int(max(48.0, ry * 2.4))
    face_x = 62 + rx * 0.38
    x = int(min(max(0.0, face_x - w * 0.55), SW - w))
    y = int(max(0.0, cy - ry - h * 0.22))
    return x, y, w, h

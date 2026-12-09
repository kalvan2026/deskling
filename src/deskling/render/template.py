"""通用造型模板：用一份 JSON 就能捏出一只简单的圆润团子。

资源包没有代码，画不了任意造型——这个模板把「mochi 式单团子」的绘制
逻辑参数化：体型比例、眼睛、嘴、腮红、肚皮、脚、装饰都从 JSON 里来，
配色走正常的 palette。参数越界会被夹进安全范围（``normalize_template``
永远返回画得出来的参数，不抛异常），坏一处配色不至于废掉整只。
尖耳朵、大尾巴、口鼻也写得出来：这三样默认没有，写了才画。

包作者想改造型，读 docs/EXTENSION.md 的「资源包」一节。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath

from deskling.layout import ART_DX, ART_DY, GROUND, SH, SW, WALK_AMP
from deskling.render.parts import BOW_PINK, GRIP, blush, bow, collar, eye, lashes, turn
from deskling.render.primitives import ell, no_pen, outline_ell, pen, vgrad

# palette 的公共键。资源包 colors 里出现别的键会被忽略并记一条说明。
PALETTE_KEYS = (
    "out",
    "body_top",
    "body_bot",
    "blush",
    "eye",
    "belly",
    "foot",
    "ear_in",
    "tail_tip",
    "nose",
)

DEFAULT_PALETTE: Dict[str, Tuple[int, int, int]] = {
    "out": (150, 122, 104),
    "body_top": (255, 255, 255),
    "body_bot": (246, 232, 214),
    "blush": (255, 150, 170),
    "eye": (58, 50, 70),
    "belly": (255, 251, 244),
    "foot": (236, 218, 198),
    "ear_in": (255, 176, 186),  # 耳窝
    "tail_tip": (255, 251, 244),  # 尾尖
    "nose": (58, 50, 70),  # 鼻头
}

# 嘴型。JSON 里写了不认识的，回退 omega。
MOUTHS = ("omega", "dot", "smile")

# 装饰名。只从既有部件里选，不发明新装饰。
DECOR_NAMES = ("bow", "lashes", "collar")

# 抖耳朵（姿态键 ear = 1）：有耳朵就抖耳朵（每只往各自外侧倒多少度）；没有耳朵、头顶有
# 蝴蝶结就甩蝴蝶结（转多少度、横着挪几像素）；都没有就整个身子绕脚底极轻微地晃一下（多少度）
EAR_FLICK_DEG = 10.0
BOW_FLICK_DEG = 24.0
BOW_FLICK_DX = 2.0
BODY_SWAY_DEG = 3.0
# 摇尾巴（姿态键 tail，−1 ~ 1）：整条尾巴绕尾巴根转多少度。顺时针转，往身后翘的尾巴尖是往上提的
TAIL_WAG_DEG = 0.8
# 耳尖、尾尖不许戳出画布：站着的时候耳尖最低到哪儿（画面坐标，画面上边是 −12）、
# 摇到最开的那一帧尾尖（中心线的尽头）最左到哪儿（画面左边是 −19）、尾巴最粗的地方
# （连着描边）最低到哪儿（画面下边是 110）。尾巴按站着不动算不够：跳舞时身子绕脚底转、
# 尾巴绕尾巴根摇，都得留出余量
EAR_TIP_MIN_Y = 0.0
TAIL_TIP_MIN_X = -10.0
TAIL_TIP_MAX_Y = SH - ART_DY - 2.0
# 算尾巴留的余量：尾巴绕尾巴根最多往下摇这么多度、身子绕脚底（脚底支点）最多转这么多度
# （姿态表里现在分别到不到 10 度和 9 度，tests/test_template_parts.py 守着）
TAIL_WAG_MARGIN_DEG = 10.0
BODY_TURN_MARGIN_DEG = 10.0
# 身子的描边多宽（和 primitives.outline_ell 的默认宽度对得上）；尾巴的描边同宽
# （和下面画尾巴的对得上）
BODY_PEN = 2.1
TAIL_PEN = 2.1
# 摇到最开的那一帧里身子还要往下沉这么多（姿态键 dy）、呼吸时竖着最多拉长到这么多倍
# （姿态键 br）：算尾巴最低到哪儿时也算上
BODY_SINK = 3.5
BODY_BREATH = 1.06
# 没有耳朵的团子，脸的中心偏向身体中线右边这么多（按身子半宽算）：它朝右看
FACE_SHIFT = 0.38
# 脸往下沉的余量至少留这么多：点头、看书时脸就沉这么深，不能被下面的夹限碰到
MIN_FACE_DROP = 3.6
# 头低得深的时候（叼东西、吃东西）脸最多沉到身体中线以下这么远（按身子高度算）：
# 再低嘴就画到身上边缘外面去了
MAX_FACE_DROP = 0.26
# 项圈（装饰 collar）。团子没有脖子，项圈挂在嘴底下、身子的下半截上，跟着脸走。
# 嘴底（打哈欠张到最大的时候最低）到铃铛顶至少留这么多
COLLAR_GAP = 1.5
# 铃铛底离身子轮廓至少这么多
COLLAR_MARGIN = 2.0
# 戴着项圈的脸往下沉（点头、看书、低头吃东西）最多沉这么多：项圈跟着脸走，到身子底边上面
# 一点就停住（见下面画项圈的那一段），脸再沉嘴就要贴到铃铛上了
COLLAR_NOD = 2.0
# 铃铛顶、铃铛底离项圈中心多远（和 render/parts.py 的 collar 对得上）
COLLAR_BELL_TOP = 9.8
COLLAR_BELL_BOTTOM = 16.6
# 嘴底离脸的中心多远（打哈欠张到最大的时候）
MOUTH_BOTTOM = 18.5
# 嘴闭着的时候最低到哪儿（笑嘴型画得最低）
MOUTH_REST_BOTTOM = 15.5
# 红围巾（尺寸按身形算，见 scarf_spec）：带子中心线到带子外沿多远——带子宽 6.5、描边多 2.4，
# 各算一半（和 render/accessories.py 对得上）；嘴底到带子上沿至少留这么多；带子下沿离身子底边
# 至少留这么多
SCARF_HALF = 4.45
SCARF_GAP = 1.5
SCARF_MARGIN = 1.5
# 脸往下沉的时候眼睛底离围巾带子的上沿至少留这么多（看书、叼东西时眼珠还往下挪一像素）：
# 带子不跟着脸走，眼睛沉进去就被挡住了
SCARF_EYE_GAP = 3.0
# 小领结的结比带子的下沿再往上提这么多（落点是结，见 bow_spot）
BOW_SINK = 1.0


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
    # 耳朵：从身子顶上竖起来的两只尖耳朵。template 里写了 ears 段才画。
    # 默认值就是随程序发布的那只小狐狸的取值（资源包 packs/fox）
    "ear_dx": (0.6, 0.2, 0.9),  # 耳根离两只耳朵的中线多远（按身子半宽算）
    "ear_h": (16.0, 5.0, 26.0),  # 耳朵竖起来多高
    "ear_w": (7.5, 3.0, 13.0),  # 耳根多宽（半边）
    "ear_tilt": (20.0, -10.0, 50.0),  # 往外张开多少度：0 是竖直的，负数往里收
    "ear_shift": (0.1, -0.3, 0.3),  # 耳朵（连同脸）偏离身体中线多远（按身子半宽算，正数朝右）
    # 尾巴：从身后翘起来的一条尾巴。写了 tail 段才画。默认值同上
    "tail_len": (36.0, 12.0, 60.0),  # 从身子里伸出去多长
    "tail_w": (12.0, 3.0, 18.0),  # 最粗的地方多粗（半边）
    "tail_lift": (15.0, 0.0, 85.0),  # 尾巴根翘起来多少度：0 是平的，90 是竖着的
    "tail_curl": (0.6, 0.0, 1.0),  # 尾巴尖往上勾多少
    "tail_tip": (0.25, 0.0, 0.6),  # 末端多大一截换成 tail_tip 那个颜色
    # 口鼻：嘴上面的一小块口鼻和一个鼻头。写了 snout 段才画
    "snout_w": (9.0, 3.0, 16.0),  # 口鼻多宽（半边）
    "snout_h": (6.6, 2.0, 9.0),  # 口鼻多高（半边）
}

KNOWN_TEMPLATE_KEYS = (
    "body",
    "eyes",
    "mouth",
    "blush",
    "belly",
    "feet",
    "colors",
    "ears",
    "tail",
    "snout",
)

# template 里哪一组管哪些参数：(参数前缀, 组名)
PARAM_SECTIONS: Tuple[Tuple[str, str], ...] = (
    ("body_", "body"),
    ("eye_", "eyes"),
    ("blush_", "blush"),
    ("ear_", "ears"),
    ("tail_", "tail"),
    ("snout_", "snout"),
)
# 默认没有、写了才画的部件：组名 -> 有没有
OPTIONAL_PARTS = ("ears", "tail", "snout")


def _section_value(section: Mapping, name: str) -> Tuple[Optional[str], Any]:
    """``PARAM_RANGES`` 里的一个参数在这一组里写在哪个键、写了什么。没写返回 (None, None)。

    先认不带前缀的键（``body.rx``、``eyes.dx``、``blush.dy``），再认带前缀的
    （``body.body_rx``）。两种写法写的不一样时，听不带前缀的那个。
    """
    short = name.split("_", 1)[1]
    if short in section:
        return short, section[short]
    if name in section:
        return name, section[name]
    return None, None


def _as_number(value) -> Optional[float]:
    """JSON 里的一个值当成数字读；读不出来（文字、数组、空值）返回 None。"""
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _collar_scale(t: Template) -> float:
    return min(1.0, t.params["body_rx"] / 36.0)


def _collar_room(t: Template) -> float:
    """戴上项圈时脸最低能到哪儿（画面纵坐标）：再低，铃铛就压到身子轮廓上了。"""
    return (
        t.params["body_cy"]
        + t.params["body_ry"]
        - COLLAR_MARGIN
        - (COLLAR_BELL_BOTTOM - COLLAR_BELL_TOP) * _collar_scale(t)
        - MOUTH_BOTTOM
        - COLLAR_GAP
    )


def _face_y_standing(t: Template, collar: bool) -> float:
    """站着、脸没往下沉时脸的中心在多高（画面纵坐标）。"""
    cy, ry = t.params["body_cy"], t.params["body_ry"]
    y = min(cy + t.params["eye_dy"], cy + ry * 0.5)
    if collar:
        y = min(y, _collar_room(t))
    return max(y, cy - ry * 0.7)


def collar_fits(t: Template) -> bool:
    """这一身形站着的时候挂不挂得下项圈。

    脸太靠下时脸会往上让一让（见 ``_face_y_standing``），让完眼睛还得留在身子里；
    让不出来的，项圈就不画，脸也不动。资源包加载器据此说一声（设置里写在这个包的下面）。
    """
    cy, ry = t.params["body_cy"], t.params["body_ry"]
    room = _collar_room(t)
    if _face_y_standing(t, False) <= room:
        return True  # 脸本来就够高，不用让
    return room >= cy - ry + t.params["eye_ry"] + 1.5


def _section_of(name: str) -> str:
    """``PARAM_RANGES`` 里的一个参数归 template 的哪一组管。"""
    return next(label for prefix, label in PARAM_SECTIONS if name.startswith(prefix))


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

    def group(name: str) -> Mapping:
        return raw.get(name) if isinstance(raw.get(name), Mapping) else {}

    sections: Dict[str, Mapping] = {label: group(label) for _, label in PARAM_SECTIONS}
    blush_raw = sections["blush"]

    # 组里写错的键名不说一声就会被悄悄忽略：身形照默认的画，包作者还以为写对了
    for prefix, label in PARAM_SECTIONS:
        names = [name for name in PARAM_RANGES if name.startswith(prefix)]
        allowed = set(names) | {name[len(prefix) :] for name in names}
        if label in OPTIONAL_PARTS or label == "blush":
            allowed.add("show")
        stray = sorted(str(key) for key in sections[label] if str(key) not in allowed)
        if stray:
            notes.append(f"template.{label} 里不认识的键已忽略: " + ", ".join(stray))

    params: Dict[str, float] = {}
    for name, (default, lo, hi) in PARAM_RANGES.items():
        label = _section_of(name)
        key, written = _section_value(sections[label], name)
        params[name] = value = _clamp(written, default, lo, hi)
        if key is None:
            continue
        # 写了但用不上的数也说一声：悄悄换成别的数，包作者找不到原因
        number = _as_number(written)
        if number is None:
            notes.append(f"template.{label}.{key} 不是数字，已用默认值 {default:g}")
        elif not lo <= number <= hi:
            notes.append(
                f"template.{label}.{key} = {number:g} 超出范围，已夹到 {value:g}（{lo:g} ~ {hi:g}）"
            )

    # 关掉的部件：blush.show=false / belly=false / feet=false
    params["show_blush"] = 1.0 if bool(blush_raw.get("show", True)) else 0.0
    params["show_belly"] = 1.0 if bool(raw.get("belly", True)) else 0.0
    params["show_feet"] = 1.0 if bool(raw.get("feet", True)) else 0.0
    # 默认没有的部件：组里写了东西就画（写成 true 就是「要，都按默认」）；
    # 明写了 show 就听 show 的
    for part in OPTIONAL_PARTS:
        section = sections[part]
        if "show" in section:
            on = bool(section["show"])
        else:
            on = raw.get(part) is True or any(str(key) != "show" for key in section)
        params[f"show_{part}"] = 1.0 if on else 0.0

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


def _on(t: Template, part: str) -> bool:
    return t.params.get(f"show_{part}", 0.0) >= 0.5


def _face_shift(t: Template) -> float:
    """站着的时候脸的中心偏离身体中线多远（按身子半宽算）。有耳朵的脸落在两只耳朵的正中间
    （帽子、眼镜跟着落在脸的正上方）；没有耳朵的还是老样子，偏右边一点，像朝右看。"""
    return t.params["ear_shift"] if _on(t, "ears") else FACE_SHIFT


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
        ear = o.get("ear", 0.0)  # 抖耳朵：有耳朵抖耳朵；没有蝴蝶结可甩的团子，整个身子极轻微地晃
        ears_on, tail_on, snout_on = _on(t, "ears"), _on(t, "tail"), _on(t, "snout")
        sway = ear and not ears_on and "bow" not in decor
        if sway:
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

        # 尾巴和耳朵压在身子后面：露出来的就是身子轮廓外面的那一截，接缝被身子盖住
        if tail_on:
            _tail(p, t, o, pal, cx, cy, rx, ry, lying)
        if ears_on:
            _ears(p, t, pal, ear, cx, cy, rx, ry, lying)

        if t.params["show_feet"] >= 0.5:
            for fx, fy in _feet(o, rx):
                no_pen(p)
                p.setBrush(QColor(*pal["foot"]))
                ell(p, fx, fy, 6.5, 3.6)

        outline_ell(p, cx, cy, rx, ry, pal["body_top"], pal["body_bot"], pal["out"])

        if t.params["show_belly"] >= 0.5:
            no_pen(p)
            p.setBrush(QColor(*pal["belly"]))
            ell(p, cx, cy + ry * 0.55, rx * 0.7, ry * 0.42)

        # 项圈：画在身子上面才看得见（画在身子前面会被整个盖住）。趴着的时候脸偏到
        # 身侧、底下没有地方，就不画；身子太矮挂不下的也不画
        collar_on = "collar" in decor and not lying and collar_fits(t)

        # 脸。趴卧时脸挪到身体右侧（贴着地的团子把脸偏过来）
        face_x = cx + (rx * 0.6 if lying else rx * _face_shift(t))
        face_y = cy - ry * 0.15 if lying else _face_y_standing(t, collar_on)
        face_y = min(max(face_y, cy - ry * 0.7), cy + ry * 0.5)
        drop = o.get("head_dy", 0.0)  # 点头 / 低头: 团子没有分开的头, 就让整张脸下沉
        if drop:
            # 低得深的时候（叼东西、吃东西）嘴得留在身上：脸最多沉到这儿
            limit = max(MIN_FACE_DROP, cy + ry * MAX_FACE_DROP - face_y)
            if collar_on:
                limit = COLLAR_NOD  # 戴着项圈的脸沉不深：再沉嘴就埋进铃铛里了
            elif not lying:
                # 红围巾的带子贴在嘴底下、不跟着脸走：眼睛不能沉到带子底下
                limit = max(MIN_FACE_DROP, min(limit, _scarf_room(t, face_x, face_y)))
            face_y += min(drop, limit)

        if collar_on:
            # 脸往下点，项圈跟着往下，到身子底边上面一点就停住
            k = _collar_scale(t)
            neck_y = min(
                face_y + MOUTH_BOTTOM + COLLAR_GAP - COLLAR_BELL_TOP * k,
                cy + ry - COLLAR_MARGIN - COLLAR_BELL_BOTTOM * k,
            )
            p.save()
            p.translate(face_x, neck_y)
            p.scale(k, k)
            p.translate(-face_x, -neck_y)
            collar(p, face_x, neck_y, pal)
            p.restore()
        if snout_on:
            # 口鼻画在眼睛和嘴的下面：眼睛、嘴都还看得见
            _snout(p, t, pal, face_x, face_y, cx, cy, rx, ry)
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
            # 蝴蝶结戴在头顶：有耳朵的戴在两只耳朵中间；有耳朵抖的就是耳朵，蝴蝶结不甩
            flick = 0.0 if ears_on else ear
            bow(
                p,
                cx + rx * (_face_shift(t) if ears_on else 0.0) + BOW_FLICK_DX * flick,
                cy - ry - 1,
                7.0,
                BOW_PINK,
                pal["out"],
                ang=-8 + BOW_FLICK_DEG * flick,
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
        if sway:
            p.restore()

    return draw


def _thread(path: QPainterPath, points: Sequence[QPointF]) -> None:
    """把一串点连成一条圆滑的线：相邻两点的中点之间用二次曲线接过去，控制点就是这些点。
    给了一串就从头接起（已经在画别的线就直着接过来），最后一针一定落在最后一个点上。"""
    if path.elementCount() == 0:
        path.moveTo(points[0])
    else:
        path.lineTo(points[0])
    for here, after in zip(points[1:-1], points[2:]):
        path.quadTo(here, QPointF((here.x() + after.x()) / 2.0, (here.y() + after.y()) / 2.0))
    path.lineTo(points[-1])


def _ears(
    p: QPainter,
    t: Template,
    pal,
    ear: float,
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    lying: bool,
) -> None:
    """两只尖耳朵。耳根落在身子的轮廓上；趴着的时候耳朵挪向脸的那一头。"""
    h = t.params["ear_h"]
    if not lying:  # 站着的时候耳朵再高也不能让耳尖顶出画面
        h = min(h, cy - ry - EAR_TIP_MIN_Y)
    mid = cx + rx * (0.32 if lying else t.params["ear_shift"])
    span = rx * t.params["ear_dx"] * (0.7 if lying else 1.0)
    for side in (-1.0, 1.0):
        off = mid - cx + side * span
        off = math.copysign(min(abs(off), rx * 0.94), off)  # 耳根最远落在身子快到边上的地方
        x = cx + off
        y = cy - ry * math.sqrt(1.0 - (off / rx) ** 2)
        _ear(
            p,
            x,
            y,
            side * (t.params["ear_tilt"] + EAR_FLICK_DEG * ear),
            h,
            t.params["ear_w"],
            pal,
            cx,
            cy,
            rx,
            ry,
        )


def _ear(
    p: QPainter,
    x: float,
    y: float,
    angle: float,
    h: float,
    w: float,
    pal,
    cx: float,
    cy: float,
    rx: float,
    ry: float,
) -> None:
    """一只耳朵：耳根在身子的轮廓上 (x, y)，竖起来 h 高，绕耳根转 angle 度（正数往画面右边倒）。

    耳根往身子里扎一截，接缝处才不会露出缺口。扎进去的那两个角得整个留在身子里，不然会从
    身子另一侧钻出来一块——能扎多深在这儿从深到浅试出来。
    """
    k = min(1.0, h / 12.0)  # 很矮的耳朵，耳尖那一小段也跟着收小
    rad = math.radians(angle)
    half = w * 0.72
    turn_ = math.cos(rad), math.sin(rad)
    depth = h * 0.5
    while depth > 0.0:
        # 埋进去的两个角（耳朵自己的坐标：x 横着、y 顺着耳朵往下）转过 angle 以后落在身子里才扎得住
        buried = [
            (sx * half * turn_[0] - depth * turn_[1], sx * half * turn_[1] + depth * turn_[0])
            for sx in (-1.0, 1.0)
        ]
        if all(((x + dx - cx) / rx) ** 2 + ((y + dy - cy) / ry) ** 2 <= 1.0 for dx, dy in buried):
            break
        depth -= h * 0.1

    p.save()
    p.translate(x, y)
    p.rotate(angle)
    path = QPainterPath()
    path.moveTo(-w, -h * 0.12)
    path.lineTo(-0.9 * k, -h + 1.8 * k)
    path.quadTo(QPointF(0.0, -h - 0.8 * k), QPointF(0.9 * k, -h + 1.8 * k))
    path.lineTo(w, -h * 0.12)
    path.lineTo(half, depth)
    path.lineTo(-half, depth)
    path.closeSubpath()
    pen(p, pal["out"], 2.1)
    p.setBrush(QColor(*pal["body_top"]))
    p.drawPath(path)
    inner = QPainterPath()  # 耳窝：下半截埋在身子里，露出来的只有尖上这一段
    inner.moveTo(0.0, -h * 0.7)
    inner.lineTo(w * 0.5, -h * 0.08)
    inner.lineTo(w * 0.46, h * 0.45)
    inner.lineTo(-w * 0.46, h * 0.45)
    inner.lineTo(-w * 0.5, -h * 0.08)
    inner.closeSubpath()
    no_pen(p)
    p.setBrush(QColor(*pal["ear_in"]))
    p.drawPath(inner)
    p.restore()


def _tail_width(u: float) -> float:
    """尾巴在全长 u（0 是根，1 是尖）处的半宽，按最粗处的半宽算：根细，七成的地方最粗，尖是圆的。"""
    if u <= 0.7:
        return 0.3 + 0.7 * math.sin(math.pi * u / 1.4)
    return math.sqrt(max(0.0, 1.0 - ((u - 0.7) / 0.3) ** 2))


def _tail(
    p: QPainter, t: Template, o: dict, pal, cx: float, cy: float, rx: float, ry: float, lying: bool
) -> None:
    """一条尾巴，压在身子后面，从身后靠下的地方（屁股那一侧）伸出去、往上勾：
    尾巴根细、七成的地方最粗，尾巴尖是圆的。姿态键 tail 让它绕尾巴根摇。
    趴着的时候摊在身后的地上。

    尾巴够不着的两处在这儿悄悄让一让，都按摇到最开的那一帧算（尾巴绕尾巴根往下摇到底、
    身子绕脚底转到底）：写太长的尾巴缩短，轮廓不戳出画面左边；太靠下的整条往上挪，
    不压到画面下边。"""
    length, width = t.params["tail_len"], t.params["tail_w"]
    lift = t.params["tail_lift"]
    # 摇到最开的那一帧：尾巴绕尾巴根往下摇多少、身子绕脚底转多少。趴着的姿态不摇尾巴、身子也不转
    wag = 0.0 if lying else math.radians(TAIL_WAG_MARGIN_DEG)
    turn_ = 0.0 if lying else math.radians(BODY_TURN_MARGIN_DEG)
    if lying:
        x0, y0 = cx - rx * 0.7, cy + ry * 0.3
        lift, length = min(lift, 10.0), length * 1.1
    else:
        x0, y0 = cx - rx * 0.72, cy + ry * 0.42
    a1, a2 = math.radians(lift), math.radians(lift + t.params["tail_curl"] * 55.0)
    c1, s1 = math.cos(wag), math.sin(wag)
    c2, s2 = math.cos(turn_), math.sin(turn_)
    n = 18

    def trace(size: float, lift_by: float = 0.0) -> List[Tuple[float, float, float, float, float]]:
        """中心线上的采样：(x, y, 法线 x, 法线 y, 半宽)。``size`` 是尾巴长度，
        ``lift_by`` 是整条尾巴往上挪多少。"""
        x1, y1 = x0 - math.cos(a1) * size * 0.62, y0 - math.sin(a1) * size * 0.62
        x2, y2 = x0 - math.cos(a2) * size, y0 - math.sin(a2) * size
        out = []
        for i in range(n + 1):
            u = i / n
            # 二次贝塞尔曲线（尾巴的中心线）上的点和切线
            bx = (1 - u) ** 2 * x0 + 2 * (1 - u) * u * x1 + u * u * x2
            by = (1 - u) ** 2 * y0 + 2 * (1 - u) * u * y1 + u * u * y2 - lift_by
            tx = (1 - u) * (x1 - x0) + u * (x2 - x1)
            ty = (1 - u) * (y1 - y0) + u * (y2 - y1)
            norm = math.hypot(tx, ty) or 1.0
            out.append((bx, by, -ty / norm, tx / norm, _tail_width(u) * width))
        return out

    def reach(points) -> Tuple[float, float]:
        """摇到最开的那一帧（身子往两边转各量一遍，还往下沉、拉长）：轮廓连着描边
        最左到哪儿、最低到哪儿。"""
        left, low = 1e9, -1e9
        for way in (1.0, -1.0):
            for bx, by, nx, ny, w in points:
                for side in (-1.0, 1.0):
                    dx, dy = bx + side * nx * w - x0, by + side * ny * w - y0
                    dx, dy = dx * c1 + dy * s1, -dx * s1 + dy * c1  # 绕尾巴根转 −wag
                    dx, dy = dx + x0 - 62.0, dy + y0 - GROUND
                    drop = dy * (BODY_BREATH if dy >= 0.0 else 1.0 / BODY_BREATH) + BODY_SINK
                    left = min(left, 62.0 + dx * c2 - way * dy * s2 - TAIL_PEN / 2.0)
                    low = max(low, GROUND + way * dx * s2 + drop * c2 + TAIL_PEN / 2.0)  # 绕脚底转
        return left, low

    lift_by = 0.0
    samples = trace(length)
    for _ in range(4):
        left, low = reach(samples)
        if left >= TAIL_TIP_MIN_X and low <= TAIL_TIP_MAX_Y:
            break
        if left < TAIL_TIP_MIN_X:
            # 轮廓上最左的点离尾巴根多远和长度成正比：按一半长的时候量出来的斜率算出该缩到多短
            half = reach(trace(length * 0.5, lift_by))[0]
            slope = (left - half) * 2.0 / length
            if slope < -1e-6:
                length = min(length, max(0.0, length * 0.5 + (TAIL_TIP_MIN_X - half) / slope))
        if low > TAIL_TIP_MAX_Y:
            # 整条尾巴往上挪：挪 1，转到底以后最低点往上回 cos(wag + turn)
            lift_by += (low - TAIL_TIP_MAX_Y) / math.cos(wag + turn_)
        samples = trace(length, lift_by)

    def rim(start: int, inset: float, side: float) -> List[QPointF]:
        """中心线一侧的轮廓，从第 start 个采样到尾巴尖。``inset`` 是往里收多少。"""
        return [
            QPointF(bx + side * nx * max(w - inset, 0.0), by + side * ny * max(w - inset, 0.0))
            for bx, by, nx, ny, w in samples[start:]
        ]

    p.save()
    turn(p, x0, y0, o["tail"] * TAIL_WAG_DEG)
    path = QPainterPath()
    _thread(path, rim(0, 0.0, 1.0))
    _thread(path, list(reversed(rim(0, 0.0, -1.0))))  # 从尾巴尖描回尾巴根
    path.closeSubpath()
    vgrad(
        p,
        min(by - w for _, by, _, _, w in samples),
        max(by + w for _, by, _, _, w in samples),
        pal["body_top"],
        pal["body_bot"],
    )
    pen(p, pal["out"], TAIL_PEN)
    p.drawPath(path)
    tip = t.params["tail_tip"]
    if tip > 0.0:
        # 尾尖换颜色：往里收一点、再按轮廓裁一道，描边不被盖住
        start = max(1, min(n - 1, int(round((1.0 - tip) * n))))
        patch = QPainterPath()
        _thread(patch, rim(start, 1.1, 1.0))
        _thread(patch, list(reversed(rim(start, 1.1, -1.0))))
        patch.closeSubpath()
        p.save()
        p.setClipPath(path)
        no_pen(p)
        p.setBrush(QColor(*pal["tail_tip"]))
        p.drawPath(patch)
        p.restore()
    p.restore()


def _snout(
    p: QPainter,
    t: Template,
    pal,
    face_x: float,
    face_y: float,
    cx: float,
    cy: float,
    rx: float,
    ry: float,
) -> None:
    """口鼻：嘴上面的一小块浅色（和肚皮同一个颜色）和一个鼻头。按身子的轮廓裁住，
    不会画到身子外面；身子很扁、口鼻够到轮廓线的时候也只到描边的里沿，轮廓线不会被
    盖细。画在眼睛、嘴的下面，眼睛和嘴都还看得见。"""
    sw, sh = t.params["snout_w"], t.params["snout_h"]
    body = QPainterPath()
    inset = BODY_PEN / 2.0 + 0.5
    body.addEllipse(
        QRectF(cx - rx + inset, cy - ry + inset, (rx - inset) * 2.0, (ry - inset) * 2.0)
    )
    p.save()
    p.setClipPath(body)
    no_pen(p)
    p.setBrush(QColor(*pal["belly"]))
    ell(p, face_x, face_y + 9.6, sw, sh)
    nw, top = min(2.4, sw * 0.27), face_y + 4.0  # 鼻头：上宽下尖的小圆三角
    nose = QPainterPath()
    nose.moveTo(face_x - nw, top)
    nose.quadTo(QPointF(face_x, top - 0.8), QPointF(face_x + nw, top))
    nose.quadTo(QPointF(face_x + nw * 0.5, top + 1.4), QPointF(face_x, top + 2.4))
    nose.quadTo(QPointF(face_x - nw * 0.5, top + 1.4), QPointF(face_x - nw, top))
    p.setBrush(QColor(*pal["nose"]))
    p.drawPath(nose)
    p.restore()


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
    """节日帽子戴的位置（画面坐标）：团子没有分开的头，就戴在身体顶上、脸的那一侧。
    有耳朵的戴在两只耳朵的正中间（脸也在那儿）。"""
    return (62.0 + t.params["body_rx"] * _face_shift(t), t.params["body_cy"] - t.params["body_ry"])


def head_rect(t: Template) -> Tuple[int, int, int, int]:
    """托盘头像的裁剪框（画布坐标 x, y, w, h）。模板角色没有分离的头，
    就裁身体上部（含眼睛的那一带），按体型比例算；有耳朵的从两只耳朵尖往下裁，
    耳朵整个在框里。能方就方（托盘图标是正方形的，裁框不方头像会缩得更小），不超出画布。
    画面（造型逻辑的那 162 × 122）在画布里往右下偏了 (ART_DX, ART_DY)。"""
    rx, ry, cy = t.params["body_rx"], t.params["body_ry"], t.params["body_cy"]
    if _on(t, "ears"):
        mid = 62.0 + rx * t.params["ear_shift"]
        height = min(t.params["ear_h"], cy - ry - EAR_TIP_MIN_Y)  # 和 _ears 是同一个夹限
        tilt = math.radians(t.params["ear_tilt"])
        tips, outsides = [], []
        for side in (-1.0, 1.0):
            off = mid - 62.0 + side * rx * t.params["ear_dx"]
            off = math.copysign(min(abs(off), rx * 0.94), off)  # 同 _ears
            x = 62.0 + off
            y = cy - ry * math.sqrt(1.0 - (off / rx) ** 2)  # 耳根落在身子的轮廓上
            tips.append((x + side * height * math.sin(tilt), y - height * math.cos(tilt)))
            outsides.append(x + side * t.params["ear_w"])
        right = max(outsides[1], tips[1][0])
        left = min(outsides[0], tips[0][0])
        w = int(min(SW, max(48.0, right - left + 10.0)))
        middle, top = (right + left) / 2.0, min(tips[0][1], tips[1][1]) - 4.0
        h = min(w, SH)
    else:
        w = int(min(SW, max(48.0, rx * 2.0)))
        middle = 62 + rx * 0.38 - w * 0.05  # 脸略偏右
        h, top = w, cy - w * 0.5  # 身子上下居中
    # 以上是画面坐标。换到画布坐标；太靠下放不下的往上挪
    y = int(min(max(0.0, top + ART_DY), SH - h))
    x = int(min(max(0.0, middle - w * 0.5 + ART_DX), SW - w))
    return x, y, w, h


def neck_band(t: Template) -> Optional[Tuple[float, float, float, float]]:
    """身子上「脖子」那一条带子：``(中心 x, 中心 y, 半宽, 半高)``，画面坐标，按站着的样子算。

    团子没有脖子，带子贴着脸底下、身子的下半截绕一圈（红围巾的带、小领结的结都在这儿）。
    中心线最低的一点在闭着的嘴底再往下留一点空，最多年到身子底边上面一点。
    脸底下放不下（身子矮、脸又靠下）返回 None。
    """
    rx, ry, cy = t.params["body_rx"], t.params["body_ry"], t.params["body_cy"]
    band_rx = rx * 0.94
    band_ry = min(band_rx * 0.32, ry * 0.42)
    under_face = _face_y_standing(t, False) + MOUTH_REST_BOTTOM + SCARF_GAP + SCARF_HALF
    low = min(under_face, cy + ry - SCARF_MARGIN - SCARF_HALF)
    if low < under_face:
        return None
    return (62.0, low - band_ry, band_rx, band_ry)


def _scarf_room(t: Template, face_x: float, face_y: float) -> float:
    """脸还能往下沉多少像素，眼睛底才刚碰到红围巾带子的上沿（离脸远的那只眼睛的正下方）。
    带子放不下的身形（见 ``neck_band``）不限。"""
    band = neck_band(t)
    if band is None:
        return float("inf")
    cx, band_cy, band_rx, band_ry = band
    across = (abs(face_x - cx) + t.params["eye_dx"]) / band_rx  # 这只眼睛落在带子椭圆多偏的地方
    if across >= 1.0:
        return float("inf")
    down = math.sqrt(1.0 - across * across)
    nx, ny = across / band_rx, down / band_ry  # 椭圆在这一点上的法线方向（没归一化）
    top = band_cy + band_ry * down - SCARF_HALF * ny / math.hypot(nx, ny)  # 带子上沿，连描边
    return top - SCARF_EYE_GAP - (face_y + t.params["eye_ry"])


def scarf_spec(t: Template) -> Optional[Tuple[float, ...]]:
    """红围巾在这一身形上的尺寸（``characters/accessories.py`` 里 ``ScarfSpec`` 那八个数）：
    带子贴着脸底下、身子的下半截绕一圈（见 ``neck_band``），结打在画面左边、垂下一小截。
    按站着的样子算。

    脸底下放不下带子就返回 None：这样的身形不登记尺寸，画的时候照旧按量出来的轮廓估
    （``render/accessories.py`` 的 ``_guess_scarf``）。
    """
    band = neck_band(t)
    if band is None:
        return None
    cx, band_cy, band_rx, band_ry = band
    return (cx, band_cy, band_rx, band_ry, 193.0, 154.0, cx - band_rx * 0.97, band_cy + 0.5)


def bow_spot(t: Template) -> Optional[Tuple[float, float, float]]:
    """小领结在这一身形上的落点：``(x, y, 缩放)``，画面坐标——结落在嘴的正下方、带子的下沿上，
    就像系在围巾前面；身子和项圈一样按比例缩一点。带子放不下的身形返回 None
    （这样的角色照旧用登记表里默认的落点）。
    """
    band = neck_band(t)
    if band is None:
        return None
    _cx, band_cy, _band_rx, band_ry = band
    return (hat_anchor(t)[0], band_cy + band_ry - BOW_SINK, _collar_scale(t))

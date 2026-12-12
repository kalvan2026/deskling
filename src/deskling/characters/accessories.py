"""配饰登记表：有哪些配饰、怎么才算是「有了」、戴在哪儿、跟不跟着头动、每个角色怎么戴。

纯数据加几个查表的函数，不依赖 Qt。手写的画法在 ``render/accessories.py``；
用图元拼出来的配饰（内置的大多数、资源包里声明的那些）由 ``render/pieces.py`` 照着
``Piece`` 画；一件配饰落在角色身上哪儿、没登记的角色怎么兜底，在 ``render/compose.py``。

加一件配饰只要 ``register()`` 一条：位置、层级、跟头规则、每个角色的落点和图样都写在
那一条里，别处不用改。哪几天由节日给它戴上写在 ``festivals.json`` 里。
资源包里的 ``accessories/<id>.json`` 由 ``accessory_from_dict`` 读成同一个 ``Accessory``，
所以包里的配饰和内置的是一个待遇。
"""

from __future__ import annotations

import builtins
import math
from dataclasses import dataclass, field
from typing import (
    Dict,
    Iterable,
    Iterator,
    List,
    Mapping,
    NamedTuple,
    Optional,
    Tuple,
    Union,
)

# ---------------------------------------------------------------- 位置
# 同一个位置同时只能戴一件：帽子和小灯笼都在头上，谁留下见 resolve / dress
SLOT_HEAD = "head"
SLOT_FACE = "face"  # 架在眼睛上：眼镜
SLOT_NECK = "neck"
SLOT_BACK = "back"  # 背在身后面：背包、披风
SLOT_HELD = "held"  # 举在头顶上的：雨伞（罩着头，不跟头也不跟身子）
SLOT_HAND = "hand"  # 拿在爪里的：扇子。和伞各占一个位置，雨天又热就一手一样
SLOT_ORDER = (
    SLOT_HEAD,
    SLOT_FACE,
    SLOT_NECK,
    SLOT_BACK,
    SLOT_HELD,
    SLOT_HAND,
)  # 衣柜里按这个先后分组

# ---------------------------------------------------------------- 跟头规则
FOLLOW_HEAD = "head"  # 帽子那种：点头、仰起、低头全跟着头动
FOLLOW_NECK = "neck"  # 围巾那种：小幅度的头动不动，头低下去才跟着挪一部分
FOLLOW_NONE = "none"  # 不跟身子也不跟头：钉在画布上、始终竖着（挂在头顶上方的小灯笼）
FOLLOW_BODY = "body"  # 背包那种：只跟着身子动（呼吸、摇摆、跳），头怎么点都不跟
FOLLOW_RULES = (FOLLOW_HEAD, FOLLOW_NECK, FOLLOW_NONE, FOLLOW_BODY)

# 没登记头心的角色（团子没有分开的头）：头低下去时帽子最多跟着往下挪这么多。
# 叼东西那种低法（二十多像素）帽子会整个滑到脸上
HAT_DROP_MAX = 6.0
# 围巾带贴着头的下缘，头一低（叼东西、吃东西）带子就横在脸上。所以头低过
# SCARF_FOLLOW_FROM 之后围巾按比例跟着头动，低到 SCARF_FOLLOW_FULL 时完全跟着头走
# （见 render/compose.py 的 _with_scarf）。老姿势头最多低 3.6，围巾一动不动
SCARF_FOLLOW_FROM = 4.0
SCARF_FOLLOW_FULL = 18.0
# 围巾往下跟的上限：猫的围巾本来就在胸口，离画布底只有二十几像素，头整个低到地上
# （叼东西）时再跟下去带子就压进地里、贴着画布底边被裁平。超过这个数围巾就落后
# 头两三像素，前倾照旧跟着走
SCARF_DROP_MAX = 24.0


class ScarfSpec(NamedTuple):
    """一条围巾带在一个角色身上的尺寸（画面坐标）。

    带子是贴着头下缘绕一圈的弧：椭圆的圆心 ``(cx, cy)``、半径 ``(rx, ry)``、
    从 ``start`` 度起画 ``span`` 度（两头藏到头后面去）；``(kx, ky)`` 是垂下来
    的那一截从哪儿接出来（结打在这儿）。画法在 ``render/accessories.py``。
    """

    cx: float
    cy: float
    rx: float
    ry: float
    start: float
    span: float
    kx: float
    ky: float


# ---------------------------------------------------------------- 帽檐
# 资源包里没写落点的帽子落在哪儿：照着内置的帽子量的，比登记的头顶（耳朵之间）居中一点。
# 头顶上画布只留了十来个像素，鸭子站得又高，跳舞跳到最高的那几帧帽子会探出画布，所以
# 它头上自动小一号（第三个数）。只管戴在头顶的（``head``）；架在眼睛上的、脖子上的还从头顶算
CROWN: Dict[str, Tuple[float, float, float]] = {
    "cat": (89.0, 15.5, 1.0),
    "duck": (92.0, 12.5, 0.85),
    "penguin": (91.0, 14.5, 1.0),
}


# ---------------------------------------------------------------- 怎么才算是「有了」
@dataclass(frozen=True)
class Unlock:
    """一件配饰怎么来。四样只写一样；一样都不写就是一直都有。

    ``level``：羁绊到了这一级就有；``first``：头一回做成一件事就有（``bond.FIRSTS``
    里的一个，比如第一次摸头）；``festival``：陪它过过这个节日就有；``story``：
    看过剧情的这一段就有（``resources/stories/`` 里片段的 id，比如「一百天」章末
    带回来的那枚徽章）。判定的函数在 ``behavior/unlocks.py``。只有往上走的一边：
    有了就不会再没有，也没有倒计时。
    """

    level: int = 0
    first: str = ""
    festival: str = ""
    story: str = ""

    @property
    def always(self) -> bool:
        """不设条件：谁都能挑。"""
        return not (self.level or self.first or self.festival or self.story)


# ---------------------------------------------------------------- 图元
# 一件配饰可以不用写画法，用几个几何图元拼出来。内置的大多数配饰是这么画的，
# 资源包里声明的配饰只能是这么画的——纯数据，没有一行代码。
PIECE_KINDS = ("ellipse", "rect", "poly", "line", "arc")
MAX_PIECES = 120  # 一件配饰在一个角色身上最多这么多图元（再多就是写坏了）
MAX_POINTS = 64  # 一个多边形最多这么多顶点


@dataclass(frozen=True)
class Piece:
    """一个图元。坐标都相对这件配饰的落点（画面坐标，右下为正）。

    ``kind`` 是哪一种：``ellipse``（``at`` 是圆心，``r`` 是 ``(rx, ry)``）、``rect``
    （``at`` 是中心，``r`` 是 ``(宽, 高)``，圆角 ``radius``）、``poly``（``points``
    依次连起来，``smooth`` 的话连成圆润的曲线）、``line``（``points`` 连成一条折线，
    只描边）、``arc``（``at`` 是圆心，``r`` 是 ``(rx, ry, 起始角, 跨度)``，角度是度、
    逆时针为正，只描边）。``rotate`` 绕 ``at``（多边形绕自己的中心）转多少度。
    ``fill`` / ``stroke`` 是颜色：``#rrggbb`` / ``#rrggbbaa``、一张表里的名字（见
    ``COLORS``）、``@键`` 取角色这个形态配色里的那一个（``@out`` 是它的描边色），
    ``none`` 是没有。``width`` 是描边多粗。``under`` 的图元画在角色后面（背包的
    包身、披风）：只对只跟身子的配饰管用。
    """

    kind: str
    at: Tuple[float, float] = (0.0, 0.0)
    r: Tuple[float, ...] = ()
    points: Tuple[Tuple[float, float], ...] = ()
    fill: str = "none"
    stroke: str = "outline"
    width: float = 1.6
    rotate: float = 0.0
    radius: float = 2.0
    smooth: bool = False
    under: bool = False


# 颜色的名字 → RGBA。暖色贴纸风，不用纯黑纯白以外的高饱和色
COLORS: Dict[str, Tuple[int, int, int, int]] = {
    "outline": (90, 70, 58, 255),  # 和气泡描边同一个暖褐
    "ink": (62, 54, 70, 255),  # 眼睛那种深色：画小圆点、缝线
    "black": (58, 48, 46, 255),
    "white": (255, 255, 255, 255),
    "paper": (255, 253, 248, 255),  # 暖白
    "cream": (250, 240, 220, 255),
    "red": (228, 86, 86, 255),
    "red_dark": (198, 68, 72, 255),
    "pink": (255, 170, 196, 255),
    "pink_dark": (246, 150, 182, 255),
    "orange": (240, 150, 70, 255),
    "orange_dark": (222, 118, 54, 255),
    "yellow": (250, 205, 92, 255),
    "gold": (240, 186, 88, 255),
    "gold_dark": (214, 158, 62, 255),
    "green": (132, 190, 120, 255),
    "green_dark": (96, 160, 104, 255),
    "teal": (96, 180, 176, 255),
    "blue": (108, 146, 255, 255),  # 领结、项圈那个蓝
    "blue_dark": (74, 104, 196, 255),
    "navy": (70, 88, 150, 255),
    "purple": (176, 140, 214, 255),
    "brown": (168, 124, 92, 255),
    "brown_dark": (132, 96, 72, 255),
    "tan": (222, 178, 118, 255),
    "straw": (238, 204, 128, 255),
    "straw_dark": (214, 174, 100, 255),
    "grey": (176, 170, 166, 255),
    "grey_dark": (120, 114, 112, 255),
    "glass": (208, 234, 244, 96),  # 镜片：淡淡的一层，透得出后面的眼睛
}


def color_problem(spec: object) -> str:
    """颜色写得对不对：对就返回空串，不对返回一句说明。``@键`` 的键对不对要到画的时候
    拿到配色才知道，这儿只管形状。"""
    text = str(spec or "none").strip()
    if text.lower() in ("none", "transparent"):
        return ""
    if text.startswith("#"):
        digits = text[1:]
        if len(digits) in (6, 8) and builtins.all(c in "0123456789abcdefABCDEF" for c in digits):
            return ""
        return f"颜色 {text!r} 不是 #rrggbb 或 #rrggbbaa"
    if text.startswith("@"):
        key = text[1:]
        if key and builtins.all(c.isalnum() or c == "_" for c in key):
            return ""
        return f"配色键 {text!r} 不合法"
    if text.lower() in COLORS:
        return ""
    return f"颜色 {text!r} 不认识"


def color_of(
    spec: object, palette: Optional[Mapping[str, object]] = None
) -> Optional[Tuple[int, int, int, int]]:
    """把一种写法换成 ``(r, g, b, a)``。没有颜色（``none``）、写坏了、配色里没有那个键，
    都返回 None——画的时候那一笔不描也不填。"""
    if color_problem(spec):
        return None
    text = str(spec or "none").strip()
    if text.lower() in ("none", "transparent"):
        return None
    if text.startswith("#"):
        digits = text[1:] + ("ff" if len(text) == 7 else "")
        return tuple(int(digits[i : i + 2], 16) for i in (0, 2, 4, 6))  # type: ignore[return-value]
    if text.startswith("@"):
        value = (palette or {}).get(text[1:])
        if isinstance(value, (tuple, list)) and len(value) in (3, 4):
            try:
                nums = [int(v) for v in value]
            except (TypeError, ValueError):
                return None
            return (nums[0], nums[1], nums[2], nums[3] if len(nums) == 4 else 255)
        return None
    return COLORS[text.lower()]


# ---------------------------------------------------------------- 手写图元时的小工具
def star_points(
    at: Tuple[float, float], outer: float, inner: float, tips: int = 5
) -> Tuple[Tuple[float, float], ...]:
    """一颗星星的顶点：一个角朝上，``inner`` 是里圈那几个角离中心多远。"""
    pts = []
    for i in range(tips * 2):
        angle = -math.pi / 2.0 + math.pi * i / tips
        radius = outer if i % 2 == 0 else inner
        pts.append((at[0] + math.cos(angle) * radius, at[1] + math.sin(angle) * radius))
    return tuple(pts)


def shifted(
    points: Iterable[Tuple[float, float]], dx: float, dy: float
) -> Tuple[Tuple[float, float], ...]:
    """把一串点整体挪一下。"""
    return tuple((x + dx, y + dy) for x, y in points)


# ---------------------------------------------------------------- 登记表
@dataclass(frozen=True)
class Fit:
    """一件配饰在一个角色身上怎么戴。

    ``anchor`` 是落点（画面坐标，角色绘制用的那套坐标）。不写就用角色登记的头顶
    （``hat_anchor``），再往上加 ``offset``；连头顶都没登记的角色由渲染时量轮廓
    兜底。``scale`` 是整体缩放。``params`` 是这件配饰自己要的尺寸（比如围巾带的
    ``ScarfSpec``），怎么读由画法说了算；留空就是「这个角色没有专门量过」。
    ``art`` 是用图元拼的样子：不写就用 ``Accessory.default`` 里那一份。
    """

    anchor: Optional[Tuple[float, float]] = None
    offset: Tuple[float, float] = (0.0, 0.0)
    scale: float = 1.0
    params: Tuple[float, ...] = ()
    art: Tuple[Piece, ...] = ()


@dataclass(frozen=True)
class Accessory:
    """一件配饰。

    ``slot`` 是戴在哪儿（同位置只能一件）；``z`` 是层级，大的画在上面；
    ``follow`` 是跟头规则（``FOLLOW_*``）；``zh`` / ``en`` 是名字，``icon`` 是
    画面小图用不上时顶替的小图标。``unlock`` 是怎么才算是有了（见 ``Unlock``）。
    ``festival_only`` 的是节日专属的：不进衣柜，主人也挑不了（小灯笼）；圣诞帽、
    红围巾平时主人也能挑，只是过节那几天由节日给它戴上，所以不算。
    ``worn_lying`` 说趴着的时候还戴不戴。``fits`` 按角色 id 登记各自的戴法，
    ``default`` 给没登记的角色。
    """

    id: str
    slot: str
    z: int
    follow: str
    zh: str
    en: str
    icon: str = ""
    festival_only: bool = False
    worn_lying: bool = False
    default: Fit = Fit()
    fits: Mapping[str, Fit] = field(default_factory=dict)
    unlock: Unlock = Unlock()

    def name(self, lang: str = "zh") -> str:
        """名字，跟着界面语言走。"""
        return self.en if str(lang or "").lower().startswith("en") else self.zh

    def fit(self, character_id: Optional[str] = None) -> Fit:
        """这个角色怎么戴：登记了就是登记的，没登记用通用的那套。"""
        return self.fits.get(character_id or "", self.default)

    def params(self, character_id: Optional[str] = None) -> Tuple[float, ...]:
        """这个角色身上这件配饰自己的尺寸；没专门量过就是空的。"""
        return self.fit(character_id).params

    def pieces(self, character_id: Optional[str] = None) -> Tuple[Piece, ...]:
        """这个角色身上这件配饰的图元；这个角色没专门画过，就用通用的那一份。"""
        fit = self.fit(character_id)
        return fit.art or self.default.art

    def has_painting(self) -> bool:
        """画得出来吗：要么写了画法（按 id 登记），要么有图元。"""
        return bool(self.default.art) or any(fit.art for fit in self.fits.values())


_REGISTRY: Dict[str, Accessory] = {}


class AccessoryError(ValueError):
    """配饰登记得不合法。"""


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _pair(value: object) -> bool:
    return (
        isinstance(value, (tuple, list))
        and len(value) == 2
        and builtins.all(_number(v) for v in value)
    )


def _piece_problems(piece: object) -> Tuple[str, ...]:
    if not isinstance(piece, Piece):
        return (f"图元得是 Piece，拿到的是 {type(piece).__name__}",)
    out = []
    if piece.kind not in PIECE_KINDS:
        out.append(f"图元种类 {piece.kind!r} 不认识，只有 {PIECE_KINDS}")
    if not _pair(piece.at):
        out.append("at 得是两个数")
    if not _number(piece.width) or piece.width < 0:
        out.append("width 得是不小于 0 的数")
    if not _number(piece.rotate):
        out.append("rotate 得是数")
    if not _number(piece.radius) or piece.radius < 0:
        out.append("radius 得是不小于 0 的数")
    for label, spec in (("fill", piece.fill), ("stroke", piece.stroke)):
        problem = color_problem(spec)
        if problem:
            out.append(f"{label} {problem}")
    numbers = builtins.all(_number(v) for v in piece.r)
    if not numbers:
        out.append("r 得是数")
    elif piece.kind in ("ellipse",) and len(piece.r) != 2:
        out.append("ellipse 的 r 是 (rx, ry)")
    elif piece.kind == "rect" and len(piece.r) != 2:
        out.append("rect 的 r 是 (宽, 高)")
    elif piece.kind == "arc" and len(piece.r) != 4:
        out.append("arc 的 r 是 (rx, ry, 起始角, 跨度)")
    if piece.kind in ("poly", "line"):
        if len(piece.points) < (3 if piece.kind == "poly" else 2) or len(piece.points) > MAX_POINTS:
            out.append(f"{piece.kind} 的 points 太少或太多（最多 {MAX_POINTS} 个）")
        elif not builtins.all(_pair(pt) for pt in piece.points):
            out.append("points 里每个点得是两个数")
    return tuple(out)


def _fit_problems(fit: object, where: str) -> Tuple[str, ...]:
    if not isinstance(fit, Fit):
        return (f"{where} 得是 Fit",)
    out = []
    if fit.anchor is not None and not _pair(fit.anchor):
        out.append(f"{where} 的 anchor 得是两个数")
    if not _pair(fit.offset):
        out.append(f"{where} 的 offset 得是两个数")
    if not _number(fit.scale) or fit.scale <= 0:
        out.append(f"{where} 的 scale 得是大于 0 的数")
    if not builtins.all(_number(v) for v in fit.params):
        out.append(f"{where} 的 params 得是数")
    if len(fit.art) > MAX_PIECES:
        out.append(f"{where} 的图元太多了（最多 {MAX_PIECES} 个）")
    for index, piece in enumerate(fit.art):
        out.extend(
            f"{where} 第 {index + 1} 个图元：{problem}" for problem in _piece_problems(piece)
        )
    return tuple(out)


def _unlock_problems(unlock: object) -> Tuple[str, ...]:
    if not isinstance(unlock, Unlock):
        return ("unlock 得是 Unlock",)
    out = []
    if not (isinstance(unlock.level, int) and not isinstance(unlock.level, bool)):
        out.append("unlock.level 得是整数")
    elif unlock.level < 0 or unlock.level > 99:
        out.append("unlock.level 在 1 到 99 之间（不设条件写 0）")
    if not isinstance(unlock.first, str):
        out.append("unlock.first 得是字符串")
    if not isinstance(unlock.festival, str):
        out.append("unlock.festival 得是字符串")
    if not isinstance(unlock.story, str):
        out.append("unlock.story 得是字符串")
    if (
        sum(
            1
            for value in (
                unlock.level,
                unlock.first.strip(),
                unlock.festival.strip(),
                unlock.story.strip(),
            )
            if value
        )
        > 1
    ):
        out.append("解锁条件只能写一样：等级、第一次、节日、剧情")
    if unlock.first and not builtins.all(c.isalnum() or c == "_" for c in unlock.first):
        out.append("unlock.first 只能是小写字母、数字和下划线")
    if unlock.festival and not builtins.all(c.isalnum() or c == "_" for c in unlock.festival):
        out.append("unlock.festival 只能是小写字母、数字和下划线")
    if unlock.story and not builtins.all(c.isalnum() or c == "_" for c in unlock.story):
        out.append("unlock.story 只能是小写字母、数字和下划线")
    return tuple(out)


def _problems(accessory: Accessory) -> Tuple[str, ...]:
    out = []
    if not (isinstance(accessory.id, str) and accessory.id.strip()):
        out.append("id 不能是空的")
    if not (isinstance(accessory.slot, str) and accessory.slot.strip()):
        out.append("slot 不能是空的")
    if accessory.follow not in FOLLOW_RULES:
        out.append(f"follow {accessory.follow!r} 不认识，只有 {FOLLOW_RULES}")
    if not isinstance(accessory.z, int):
        out.append("z 得是整数")
    if not (
        isinstance(accessory.zh, str)
        and accessory.zh
        and isinstance(accessory.en, str)
        and accessory.en
    ):
        out.append("中英文名字都得有")
    out.extend(_fit_problems(accessory.default, "default"))
    for cid, fit in accessory.fits.items():
        out.extend(_fit_problems(fit, f"fits[{cid!r}]"))
    out.extend(_unlock_problems(accessory.unlock))
    return tuple(out)


def register(accessory: Accessory, *, replace: bool = False) -> Accessory:
    """登记一件配饰。id 重复了会报错，想盖掉旧的用 ``replace=True``。"""
    if not isinstance(accessory, Accessory):
        raise AccessoryError(f"配饰得是 Accessory，拿到的是 {type(accessory).__name__}")
    problems = _problems(accessory)
    if problems:
        raise AccessoryError(f"配饰 {accessory.id!r} 不合法: " + "; ".join(problems))
    if accessory.id in _REGISTRY and not replace:
        raise AccessoryError(f"配饰 id {accessory.id!r} 已被占用，换一个，或用 replace=True 覆盖")
    _REGISTRY[accessory.id] = accessory
    return accessory


def unregister(accessory_id: str) -> Optional[Accessory]:
    """拿掉一件配饰，返回拿掉的那件（没有就是 None）。"""
    if not isinstance(accessory_id, str):
        return None
    return _REGISTRY.pop(accessory_id, None)


def find(accessory_id: Optional[str]) -> Optional[Accessory]:
    """按 id 找一件配饰，没有就 None（不是字符串也当没有）。"""
    if not isinstance(accessory_id, str):
        return None
    return _REGISTRY.get(accessory_id)


def all() -> Tuple[Accessory, ...]:
    """全部登记了的配饰，按登记的先后。"""
    return tuple(_REGISTRY.values())


def wardrobe() -> Tuple[Accessory, ...]:
    """主人能挑的：节日专属的不算。"""
    return tuple(item for item in _REGISTRY.values() if not item.festival_only)


def by_slot(items: Optional[Iterable[Accessory]] = None) -> Dict[str, Tuple[Accessory, ...]]:
    """按位置归拢，位置按 ``SLOT_ORDER`` 的先后，没见过的位置排在后面。

    ``items`` 省略就是衣柜里能挑的那几件。
    """
    groups: Dict[str, List[Accessory]] = {}
    for item in wardrobe() if items is None else items:
        groups.setdefault(item.slot, []).append(item)
    known = [slot for slot in SLOT_ORDER if slot in groups]
    extra = sorted(slot for slot in groups if slot not in SLOT_ORDER)
    return {slot: tuple(groups[slot]) for slot in known + extra}


Source = Union[str, Accessory, None, Mapping[str, str], Iterable[Union[str, Accessory, None]]]


def _known(source: Source) -> Iterator[Accessory]:
    """把「要戴的配饰」理成配饰，不认识的跳过。

    一个 id、一件配饰、``{位置: id}`` 的字典、一串（里面混着这几种、还套着一串）都行：
    一层一层拆下去，只认得出来的那些。"""
    if source is None:
        return
    if isinstance(source, Accessory):
        yield source
        return
    if isinstance(source, str):
        item = find(source)
        if item is not None:
            yield item
        return
    if isinstance(source, Mapping):
        yield from _known(source.values())
        return
    try:
        for one in source:
            yield from _known(one)
    except TypeError:  # 不是配饰也不是一串（比如一个数、一个开关）：当没看见
        return


def _draw_order(items: Iterable[Accessory]) -> Tuple[Accessory, ...]:
    return tuple(sorted(items, key=lambda item: (item.z, item.id)))


def ids_of(accessory: Optional[str] = None, accessories=None) -> Tuple[str, ...]:
    """把「一件」和「一串」理成一串配饰 id（还没按位置去重、也没排画的先后）。

    ``accessories`` 可以是一个 id、一串 id、``{位置: id}`` 或者配饰本身；``accessory``
    是单独给的那一件，两样一起给就合起来戴。不认识的 id 留在里头，交给 ``resolve`` 丢。
    """
    return tuple(item.id for item in _known(accessory)) + tuple(
        item.id for item in _known(accessories)
    )


def resolve(worn: Source = ()) -> Tuple[Accessory, ...]:
    """把「要戴的一串配饰」理成身上实际戴着的，按画的先后排好（层级低的先画）。

    ``worn`` 可以是一串 id、``{位置: id}`` 或者配饰本身，不认识的 id 当没看见。
    同一个位置只留一件：层级高的留下，一样高留 id 靠后的。
    """
    kept: Dict[str, Accessory] = {}
    for item in _known(worn):
        old = kept.get(item.slot)
        if old is None or (item.z, item.id) > (old.z, old.id):
            kept[item.slot] = item
    return _draw_order(kept.values())


def dress(festival: Source = (), picks: Source = ()) -> Tuple[Accessory, ...]:
    """此刻它身上戴着的：节日要它戴的，加上主人挑的，按画的先后排好。

    两样都可以是一串 id、``{位置: id}`` 或者配饰本身。同一个位置只留一件，节日的
    优先（主人挑的那件这几天先收起来）；节日的几件挤在一个位置（帽子和小灯笼
    都在头上）留层级高的。主人挑不了节日专属的配饰：挑了也当没看见。
    """
    theirs = resolve(festival)
    taken = {item.slot for item in theirs}
    mine = [item for item in resolve(picks) if item.slot not in taken and not item.festival_only]
    return _draw_order(list(theirs) + mine)


# ---------------------------------------------------------------- 从数据读
def _as_mapping(value: object) -> Mapping:
    return value if isinstance(value, Mapping) else {}


def _as_pairs(
    value: object, minimum: int, name: str, issues: List[str]
) -> Tuple[Tuple[float, float], ...]:
    """一串 ``[x, y]`` 理成 ((x, y), …)；不对的那几项丢掉并记一笔。"""
    out = []
    if isinstance(value, (list, tuple)):
        for index, point in enumerate(value):
            if _pair(point):
                out.append((float(point[0]), float(point[1])))
            else:
                issues.append(f"{name} 第 {index + 1} 个点不是 [x, y]，已跳过")
    if len(out) < minimum:
        issues.append(f"{name} 至少要 {minimum} 个点")
    return tuple(out[:MAX_POINTS])


def _as_numbers(value: object, count: int, name: str, issues: List[str]) -> Tuple[float, ...]:
    if not (isinstance(value, (list, tuple)) and builtins.all(_number(v) for v in value)):
        issues.append(f"{name} 得是 {count} 个数")
        return ()
    if len(value) != count:
        issues.append(f"{name} 得是 {count} 个数，拿到 {len(value)} 个")
        return ()
    return tuple(float(v) for v in value)


def _as_color(value: object, fallback: str, name: str, issues: List[str]) -> str:
    text = str(value).strip() if value is not None else fallback
    problem = color_problem(text)
    if problem:
        issues.append(f"{name} {problem}，已用默认色")
        return fallback
    return text


def piece_from_dict(raw: object) -> Tuple[Optional[Piece], Tuple[str, ...]]:
    """一个图元的 JSON → ``Piece``。返回 ``(图元, 问题清单)``；写得不像个图元就是 ``(None, …)``。"""
    if not isinstance(raw, Mapping):
        return None, ("图元得是一个对象",)
    issues: List[str] = []
    kind = str(raw.get("kind") or "").strip().lower()
    if kind not in PIECE_KINDS:
        return None, (f"图元种类 {kind!r} 不认识，只有 {PIECE_KINDS}",)
    at = _as_numbers(raw.get("at", (0, 0)), 2, "at", issues) or (0.0, 0.0)
    size = raw.get("r", ())
    wanted = {"ellipse": 2, "rect": 2, "arc": 4}.get(kind, 0)
    r = _as_numbers(size, wanted, "r", issues) if wanted else ()
    points = (
        _as_pairs(raw.get("points", ()), 3 if kind == "poly" else 2, "points", issues)
        if kind in ("poly", "line")
        else ()
    )
    radius = raw.get("radius", 2.0)
    if not _number(radius) or radius < 0:
        issues.append("radius 得是不小于 0 的数，已按 2 算")
        radius = 2.0
    width = raw.get("width", 1.6)
    if not _number(width) or width < 0:
        issues.append("width 得是不小于 0 的数，已按 1.6 算")
        width = 1.6
    rotate = raw.get("rotate", 0.0)
    if not _number(rotate):
        issues.append("rotate 得是数，已按 0 算")
        rotate = 0.0
    piece = Piece(
        kind=kind,
        at=(at[0], at[1]),
        r=r,
        points=points,
        fill=_as_color(raw.get("fill"), "none", "fill", issues),
        stroke=_as_color(raw.get("stroke"), "outline", "stroke", issues),
        width=float(width),
        rotate=float(rotate),
        radius=float(radius),
        smooth=bool(raw.get("smooth", False)),
        under=bool(raw.get("under", False)),
    )
    return piece, tuple(issues)


def _fit_from_dict(raw: object, issues: List[str], generic: Optional[Fit] = None) -> Fit:
    """一份戴法：``offset`` / ``scale`` / ``anchor`` / ``pieces``。

    ``generic`` 是通用的那一份，读 ``characters`` 里某个角色自己的戴法时给：这一份里没写、
    写坏了的 ``offset``、``scale``，和没写图元（``pieces`` 是空的或者一个都没剩下），都照
    它。落点（``anchor``）同理：这一份没写，就用通用的落点（有的话）再挪这一份的 ``offset``；
    通用的也没有落点，就看这个角色自己的头顶。
    """
    data = _as_mapping(raw)
    fallback = generic is not None
    spot = generic.anchor if generic is not None else None
    offset = _as_numbers(data.get("offset", (0, 0)), 2, "offset", issues)
    if not offset:
        offset = generic.offset if fallback else (0.0, 0.0)
    anchor = data.get("anchor")
    if anchor is not None:
        anchor = _as_numbers(anchor, 2, "anchor", issues) or spot
    if anchor is None and spot is not None:
        anchor = (spot[0] + offset[0], spot[1] + offset[1])
    scale = data.get("scale", generic.scale if fallback else 1.0)
    if not _number(scale) or scale <= 0:
        issues.append("scale 得是大于 0 的数，" + ("照通用的算" if fallback else "已按 1 算"))
        scale = generic.scale if fallback else 1.0
    declared = data.get("pieces")
    if declared is not None and not isinstance(declared, list):
        issues.append("pieces 得是一个列表，已忽略")
        declared = None
    art: List[Piece] = []
    for index, one in enumerate(declared or ()):
        piece, problems = piece_from_dict(one)
        issues.extend(f"第 {index + 1} 个图元：{problem}" for problem in problems)
        if piece is not None and len(art) < MAX_PIECES:
            art.append(piece)
    if declared is not None and len(declared) > MAX_PIECES:
        issues.append(f"图元太多了，只留了前 {MAX_PIECES} 个")
    if not art and fallback:
        art = list(generic.art)
    return Fit(anchor=anchor, offset=(offset[0], offset[1]), scale=float(scale), art=tuple(art))


def _unlock_from_dict(raw: object, issues: List[str]) -> Unlock:
    data = _as_mapping(raw.get("unlock"))
    if not data and raw.get("unlock") is not None:
        issues.append("unlock 得是一个对象，已当不设条件")
    level = data.get("level", 0)
    if not (isinstance(level, int) and not isinstance(level, bool)) or not 0 <= level <= 99:
        issues.append("unlock.level 得是 1 到 99 的整数，已忽略")
        level = 0
    first = str(data.get("first") or "").strip()
    festival = str(data.get("festival") or "").strip()
    story = str(data.get("story") or "").strip()
    unlock = Unlock(level=level, first=first, festival=festival, story=story)
    problems = _unlock_problems(unlock)
    if problems:
        issues.extend(f"unlock {problem}，已当不设条件" for problem in problems)
        return Unlock()
    return unlock


def accessory_from_dict(raw: object) -> Tuple[Optional[Accessory], Tuple[str, ...]]:
    """一份配饰的 JSON（资源包里的 ``accessories/<id>.json``）→ ``Accessory``。

    返回 ``(配饰, 问题清单)``。小的毛病（一个图元写坏了、一个颜色不认识）记进清单、
    那一处按默认办，配饰照装；缺名字、位置、图样这种装不上的，返回 ``(None, 清单)``。
    只读数据，不执行里面的任何东西。

    没写 ``anchor`` 的帽子（``slot`` 是 ``head``）不用给每只角色量落点：落在「帽檐」上
    （见 ``CROWN``，内置的帽子戴的地方），鸭子头上自动小一号；``offset`` 从帽檐再挪。

    ``characters`` 里给某个角色写的那一份是「写什么换什么」：写了的几项用它，没写的照这个
    角色通用的那一份（``anchor``、``offset``、``scale``、``pieces``）。问题清单里带「角色 X」
    的是这一份里的毛病。

    ::

        {
          "id": "chef_hat", "slot": "head", "follow": "head", "zh": "小厨师帽", "en": "Chef hat",
          "unlock": {"level": 3},
          "pieces": [
            {"kind": "rect", "at": [0, -2], "r": [22, 4], "fill": "paper"},
            {"kind": "ellipse", "at": [0, -8.5], "r": [8, 6], "fill": "paper"}
          ],
          "characters": {"duck": {"scale": 0.7}}
        }
    """
    if not isinstance(raw, Mapping):
        return None, ("配饰得是一个对象",)
    issues: List[str] = []
    accessory_id = str(raw.get("id") or "").strip()
    slot = str(raw.get("slot") or "").strip()
    follow = str(raw.get("follow") or "").strip()
    zh, en = str(raw.get("zh") or "").strip(), str(raw.get("en") or "").strip()
    z = raw.get("z", 10)
    if not (isinstance(z, int) and not isinstance(z, bool)):
        issues.append("z 得是整数，已按 10 算")
        z = 10
    if not follow:
        follow = FOLLOW_HEAD  # 不写就是跟着头动（帽子那种）
    elif follow not in FOLLOW_RULES:
        issues.append(f"follow {follow!r} 不认识（只有 {'/'.join(FOLLOW_RULES)}），已按 head 算")
        follow = FOLLOW_HEAD
    if slot and slot not in SLOT_ORDER:
        return None, (f"位置 {slot!r} 不认识，只有 {'/'.join(SLOT_ORDER)}，装不上",)
    default = _fit_from_dict(raw, issues)
    # 没写落点的帽子落在帽檐上（见 CROWN）：那几只角色各自的通用那一份就是自己的落点
    bases: Dict[str, Fit] = {}
    if slot == SLOT_HEAD and default.anchor is None:
        for cid, (cx, cy, ratio) in CROWN.items():
            bases[cid] = Fit(
                anchor=(cx + default.offset[0], cy + default.offset[1]),
                scale=ratio * default.scale,
                art=default.art,
            )
    fits: Dict[str, Fit] = dict(bases)
    declared = raw.get("characters")
    if declared is not None and not isinstance(declared, Mapping):
        issues.append("characters 得是一个对象，已忽略")
    for cid, spec in _as_mapping(declared).items():
        key = str(cid).strip()
        if not key:
            issues.append("characters 里有一格没写角色 id，已跳过")
            continue
        if not isinstance(spec, Mapping):
            issues.append(f"角色 {key} 的戴法得是一个对象，已忽略")
            continue
        here: List[str] = []
        fits[key] = _fit_from_dict(spec, here, generic=bases.get(key, default))
        issues.extend(f"角色 {key}：{problem}" for problem in here)
    accessory = Accessory(
        id=accessory_id,
        slot=slot,
        z=z,
        follow=follow,
        zh=zh,
        en=en,
        icon=str(raw.get("icon") or "").strip(),
        festival_only=bool(raw.get("festival_only", False)),
        worn_lying=bool(raw.get("worn_lying", False)),
        default=default,
        fits=fits,
        unlock=_unlock_from_dict(raw, issues),
    )
    problems = _problems(accessory)  # 这些 register 都会拒：整件装不上，一起报出来
    missing = [
        name
        for name, value in (("id", accessory_id), ("slot", slot), ("zh", zh), ("en", en))
        if not value
    ]
    if missing:
        # 缺的哪一样下面一句说清了，登记处那几句笼统的（「中英文名字都得有」）不再重复一遍
        said = {"id 不能是空的", "slot 不能是空的", "中英文名字都得有"}
        problems = [f"缺 {', '.join(missing)}，装不上"] + [
            problem for problem in problems if problem not in said
        ]
    else:
        problems = list(problems)
    if missing or problems or not accessory.has_painting():
        if not accessory.has_painting():
            problems.append("一件图元都没有（pieces），画不出来，装不上")
        return None, tuple(issues + problems)
    return accessory, tuple(issues)


def _umbrella() -> Tuple[Piece, ...]:
    """一把撑开的小红伞：拱形的伞面、伞尖，底下一小截伞杆没进头发里。
    落点是伞面的中心。"""
    return (
        Piece(
            "poly",
            points=(
                (-26.0, 0.0),
                (-17.5, -8.5),
                (-9.0, -13.0),
                (0.0, -14.5),
                (9.0, -13.0),
                (17.5, -8.5),
                (26.0, 0.0),
            ),
            smooth=True,
            fill="red",
        ),
        Piece("ellipse", at=(0.0, -16.3), r=(2.0, 2.6), fill="red_dark", width=1.2),
        Piece("line", points=((0.0, 0.0), (0.0, 9.0)), stroke="brown", width=2.2),
    )


def _fan() -> Tuple[Piece, ...]:
    """一把小团扇：暖白的圆扇面、一圈扇骨的纹理、底下一截扇柄。
    落点是扇面的圆心。"""
    return (
        Piece("ellipse", r=(8.5, 8.5), fill="paper"),
        Piece("arc", r=(5.2, 5.2, 210.0, 120.0), stroke="outline", width=0.9),
        Piece("line", points=((0.0, 8.0), (0.0, 13.5)), stroke="brown", width=2.2),
    )


def _builtins() -> Tuple[Accessory, ...]:
    """节日的那三件（哪几天戴见 festivals.json）：圣诞帽（圣诞）、红围巾（春节）、
    小灯笼（元宵）。平时能挑的那几件在 ``characters/wardrobe_items.py``，导入那个
    文件的时候自己登记。"""
    return (
        Accessory(
            id="santa_hat",
            slot=SLOT_HEAD,
            z=20,
            follow=FOLLOW_HEAD,
            zh="圣诞帽",
            en="Santa hat",
            icon="🎄",
        ),
        Accessory(
            id="red_scarf",
            slot=SLOT_NECK,
            z=10,
            follow=FOLLOW_NECK,
            zh="红围巾",
            en="Red scarf",
            icon="🧣",
            fits={
                # 猫：带子压住下巴和项圈，铃铛整个藏在围巾里；垂下的一截搭在身侧
                "cat": Fit(params=ScarfSpec(90.0, 44.0, 33.5, 31.7, 228.0, 84.0, 74.0, 72.5)),
                # 鸭：带子压住头和身子的接缝、盖住领结；右边停在嘴的下面，不碰嘴
                "duck": Fit(params=ScarfSpec(92.0, 32.0, 24.5, 24.5, 205.0, 95.0, 72.5, 48.5)),
                # 企鹅：带子贴着头的下缘、盖住企鹅弟弟的蓝白小围巾；右边停在喙的下面，不碰喙
                "penguin": Fit(params=ScarfSpec(91.0, 35.0, 22.5, 22.0, 205.0, 117.0, 73.5, 51.0)),
            },
        ),
        Accessory(
            id="lantern",
            slot=SLOT_HEAD,
            z=30,
            follow=FOLLOW_NONE,
            zh="小灯笼",
            en="Little lantern",
            icon="🏮",
            festival_only=True,
            # 没登记的角色：挂在头顶靠前一点、往上一点的地方（头顶由渲染时量轮廓兜底）
            default=Fit(offset=(10.0, -9.0)),
            fits={
                # 落点是灯身中心（钉在画布上，不跟着身子摇）。头顶正上方只有十来个像素，
                # 还被耳朵、呆毛占着，所以挂在头顶上、靠前一点，灯穗刚够悬在头顶上
                "cat": Fit(anchor=(93.0, 2.0)),
                "duck": Fit(anchor=(105.0, 2.0)),
                "penguin": Fit(anchor=(105.0, 3.0)),
            },
        ),
    )


def _weather_items() -> Tuple[Accessory, ...]:
    """天气给的两件（什么时候戴上，见 ``plugins/weather.py``）：下雨撑的小红伞、
    大热天摇的小绢扇。天气自己给的，主人挑不到（``festival_only``），衣柜里没有。"""
    return (
        Accessory(
            id="umbrella",
            slot=SLOT_HELD,
            z=35,
            follow=FOLLOW_NONE,
            zh="小红伞",
            en="Red umbrella",
            icon="🌂",
            festival_only=True,
            # 没登记的角色：罩在兜底量出来的头顶上头一点
            default=Fit(offset=(0.0, -8.0), art=_umbrella()),
            fits={
                # 落点是伞面的中心：底边悬在头顶上几像素，伞杆刚没进头发
                "cat": Fit(anchor=(89.0, 8.0)),
                "duck": Fit(anchor=(92.0, 5.5)),
                "penguin": Fit(anchor=(91.0, 7.0)),
            },
        ),
        Accessory(
            id="fan",
            slot=SLOT_HAND,
            z=8,
            follow=FOLLOW_BODY,
            zh="小绢扇",
            en="Silk fan",
            icon="🪭",
            festival_only=True,
            # 没登记的角色：挂在兜底量出来的头顶左下（身侧，凑合能拿）
            default=Fit(offset=(-16.0, 26.0), art=_fan()),
            fits={
                # 落点是扇面的圆心：悬在身侧爪边，柄垂到爪上
                "cat": Fit(anchor=(62.0, 76.0)),
                "duck": Fit(anchor=(66.0, 60.0)),
                "penguin": Fit(anchor=(66.0, 66.0)),
            },
        ),
    )


for _item in _builtins() + _weather_items():
    register(_item)

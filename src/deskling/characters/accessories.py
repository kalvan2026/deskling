"""配饰登记表：有哪些配饰、戴在哪儿、跟不跟着头动、每个角色怎么戴。

纯数据加几个查表的函数，不依赖 Qt。怎么画在 ``render/accessories.py``；
一件配饰落在角色身上哪儿、没登记的角色怎么兜底，在 ``render/compose.py``。

加一件配饰只要 ``register()`` 一条：位置、层级、跟头规则、每个角色的尺寸都写在
那一条里，别处不用改。哪几天由节日给它戴上写在 ``festivals.json`` 里。
"""

from __future__ import annotations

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
SLOT_NECK = "neck"
SLOT_ORDER = (SLOT_HEAD, SLOT_NECK)  # 衣柜里按这个先后分组

# ---------------------------------------------------------------- 跟头规则
FOLLOW_HEAD = "head"  # 帽子那种：点头、仰起、低头全跟着头动
FOLLOW_NECK = "neck"  # 围巾那种：小幅度的头动不动，头低下去才跟着挪一部分
FOLLOW_NONE = "none"  # 不跟身子也不跟头：钉在画布上、始终竖着（挂在头顶上方的小灯笼）
FOLLOW_RULES = (FOLLOW_HEAD, FOLLOW_NECK, FOLLOW_NONE)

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


@dataclass(frozen=True)
class Fit:
    """一件配饰在一个角色身上怎么戴。

    ``anchor`` 是落点（画面坐标，角色绘制用的那套坐标）。不写就用角色登记的头顶
    （``hat_anchor``），再往上加 ``offset``；连头顶都没登记的角色由渲染时量轮廓
    兜底。``scale`` 是整体缩放。``params`` 是这件配饰自己要的尺寸（比如围巾带的
    ``ScarfSpec``），怎么读由画法说了算；留空就是「这个角色没有专门量过」。
    """

    anchor: Optional[Tuple[float, float]] = None
    offset: Tuple[float, float] = (0.0, 0.0)
    scale: float = 1.0
    params: Tuple[float, ...] = ()


@dataclass(frozen=True)
class Accessory:
    """一件配饰。

    ``slot`` 是戴在哪儿（同位置只能一件）；``z`` 是层级，大的画在上面；
    ``follow`` 是跟头规则（``FOLLOW_*``）；``zh`` / ``en`` 是名字，``icon`` 是
    画面小图用不上时顶替的小图标。``festival_only`` 的是节日专属的：不进衣柜，
    主人也挑不了（小灯笼）；圣诞帽、红围巾平时主人也能挑，只是过节那几天由
    节日给它戴上，所以不算。``worn_lying`` 说趴着的时候还戴不戴。
    ``fits`` 按角色 id 登记各自的戴法，``default`` 给没登记的角色。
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

    def name(self, lang: str = "zh") -> str:
        """名字，跟着界面语言走。"""
        return self.en if str(lang or "").lower().startswith("en") else self.zh

    def fit(self, character_id: Optional[str] = None) -> Fit:
        """这个角色怎么戴：登记了就是登记的，没登记用通用的那套。"""
        return self.fits.get(character_id or "", self.default)

    def params(self, character_id: Optional[str] = None) -> Tuple[float, ...]:
        """这个角色身上这件配饰自己的尺寸；没专门量过就是空的。"""
        return self.fit(character_id).params


# ---------------------------------------------------------------- 登记表
_REGISTRY: Dict[str, Accessory] = {}


class AccessoryError(ValueError):
    """配饰登记得不合法。"""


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
    if not isinstance(accessory.default, Fit):
        out.append("default 得是 Fit")
    for cid, fit in accessory.fits.items():
        if not isinstance(fit, Fit):
            out.append(f"fits[{cid!r}] 得是 Fit")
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


def _builtins() -> Tuple[Accessory, ...]:
    """内置的三件。哪几天戴见 festivals.json：圣诞帽（圣诞）、红围巾（春节）、
    小灯笼（元宵）。"""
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


for _item in _builtins():
    register(_item)

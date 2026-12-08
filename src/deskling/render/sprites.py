"""精灵图缓存。

每帧只渲染一次，之后主循环只做 drawPixmap，不在每帧里重画矢量图。
面向左的帧由面向右的帧水平镜像得到。

基本帧按「一组」渲染：一组是同一只角色的同一个形态在所有状态下的帧。用到哪一组才渲染
哪一组——启动时只渲染正在养的这一只，别的角色要等你换过去的那一下才花时间。太久没用
的几组会让出内存，再换回来时重新渲染一次（一只角色零点几秒）。

另外两类帧也是按需渲染、用到才花时间：

- **配饰帧**（节日帽子、围巾，衣柜里挑的那一身）：戴着这一身第一次画某个状态时才渲染，
  之后留着；留着的组数有上限，太久没用的重新渲染（一组十几毫秒）。按「一身」记：
  头上一件、脖子上一件各是什么，组合起来算一种；
- **眼神帧**（发呆时眼珠朝鼠标偏一点）：组合太多，只缓存最近用过的几十张。身上戴着的
  照戴：看向鼠标的时候帽子不会消失。

对照图（``make preview``）要一次看全，所以那边的精灵图库是 ``SpriteBank.build()``，
一次把所有组都渲染出来、不回收。
"""

from __future__ import annotations

from collections import OrderedDict
from typing import Dict, Iterable, List, Optional, Tuple

from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QPixmap, QTransform

from deskling.characters import accessories as registry
from deskling.characters import default as default_character
from deskling.characters import find
from deskling.characters import registered as all_characters
from deskling.characters.base import Character
from deskling.layout import SH, SW
from deskling.render.compose import draw_pet, worn_items
from deskling.render.poses import POSES

SCALE = 2  # 默认渲染倍率（逻辑像素 → 位图像素）

# 一张 2 倍图 309KB；一组基本帧（一个形态的全部状态，连同镜像）四百多张、130MB 左右，
# 渲染一次零点二秒。平时只有正在养的这一只在用；换过角色之后，上一只留一阵子
# （换回来不用重新渲染），再往前的那只就让出去。
GROUP_CACHE_MAX = 2  # 最多留几组 (角色, 形态) 的基本帧
# 一组配饰帧是一个状态的全部帧（连同镜像），十几毫秒就渲染得出来。平时来回用的状态
# 也就十个左右，都留得住；很久才来一次的状态（打滚、甩头）让出去，下次用到再画。
ACCESSORY_CACHE_MAX = 16  # 最多留几组 (角色, 形态, 状态, 一身配饰) 的配饰帧
# 眼神帧最多缓存这么多张。鼠标满屏乱飞时也只是偶尔多渲染一张，不会越积越多。
GAZE_CACHE_MAX = 64

Key = Tuple[str, str, str]  # (角色 id, 形态 id, 状态名)
Group = Tuple[str, str]  # 一组基本帧：(角色 id, 形态 id)
Worn = Tuple[str, ...]  # 一身配饰：身上戴着的配饰 id，按画的先后（没戴是空元组）
Flip = Tuple[List[QPixmap], List[QPixmap]]  # [面向右, 面向左]


def worn_ids(accessory: Optional[str] = None, accessories=None) -> Worn:
    """此刻这一身是哪些：节日戴的加上主人挑的，同一个位置留一件，按画的先后排好。

    ``accessories`` 可以是一个 id、一串 id、``{位置: id}`` 或者配饰本身。精灵图库拿它
    当缓存的钥匙——同一身只画一次，给的先后不一样也算同一身。
    """
    return tuple(item.id for item in registry.resolve(registry.ids_of(accessory, accessories)))


def render_frame(
    character: Character,
    variant: str,
    pose: dict,
    dpr: float = SCALE,
    accessory: Optional[str] = None,
    accessories=None,
) -> QPixmap:
    """渲染一帧到位图。需要在 QApplication 创建之后调用。

    ``dpr`` 是设备像素比：屏幕是 125% / 150% 缩放时就按 1.25 / 1.5 渲染，
    边缘才清楚。``pose`` 里可以带 ``gaze=(dx, dy)`` 让眼珠偏移。
    ``accessory`` 是一件配饰，``accessories`` 是一串（或者 ``{位置: id}``），两样一起给就合起来戴。
    """
    scale = max(1.0, float(dpr))
    pm = QPixmap(int(round(SW * scale)), int(round(SH * scale)))
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(scale, scale)
    draw_pet(p, character, pose, variant, accessory=accessory, accessories=accessories)
    p.end()
    pm.setDevicePixelRatio(scale)
    return pm


def _mirrored(frames: List[QPixmap]) -> List[QPixmap]:
    """面向右的帧水平翻过来，就是面向左的。"""
    mirror = QTransform().scale(-1, 1)
    return [pm.transformed(mirror, Qt.SmoothTransformation) for pm in frames]


class SpriteBank:
    """一个设备像素比下的所有基本帧。只读，构建后可以随意共享。

    默认是「用到才渲染」的（``SpriteBank(dpr=…)``）：只认构造时登记着的角色，
    取谁的帧才渲染谁的那一组。``SpriteBank.build()`` 是一次全渲染的，给对照图和
    测试用，不回收。
    """

    def __init__(
        self,
        frames: Optional[Dict[Key, Flip]] = None,
        dpr: float = SCALE,
        *,
        characters: Optional[Iterable[Character]] = None,
    ) -> None:
        self._frames: Dict[Key, Flip] = dict(frames or {})
        self.dpr = max(1.0, float(dpr))
        if characters is not None:
            self._ids = tuple(ch.id for ch in characters)
        elif frames:
            self._ids = tuple({key[0] for key in self._frames})  # 给了现成的帧：只认这些角色
        else:
            self._ids = tuple(ch.id for ch in all_characters())
        # 已经渲染出来的几组，最近用过的排在最后
        self._groups: OrderedDict[Group, None] = OrderedDict()
        for key in self._frames:
            self._groups.setdefault((key[0], key[1]), None)
        self._accessories: OrderedDict[Tuple[str, str, str, Worn], Flip] = OrderedDict()
        self._gaze: OrderedDict[Tuple, QPixmap] = OrderedDict()

    @classmethod
    def build(
        cls, characters: Optional[Iterable[Character]] = None, dpr: float = SCALE
    ) -> SpriteBank:
        """一次把所有角色、形态、状态的帧都渲染出来（不回收）。给对照图和测试用；
        平时运行走 ``sprites()``，那边是用到才渲染。"""
        bank = cls(dpr=dpr, characters=characters)
        for ch in all_characters() if characters is None else characters:
            for variant in ch.variants:
                bank._render_group(ch, variant.id)
        return bank

    def __len__(self) -> int:
        """已经渲染出来的 (角色, 形态, 状态) 有几组。"""
        return len(self._frames)

    def states(self) -> Tuple[str, ...]:
        """状态的名单。不用等帧渲染出来：问的是状态表，不是缓存。"""
        return tuple(sorted(POSES))

    # ------------------------------------------------------------ 取帧
    def frames(
        self,
        character_id: Optional[str],
        variant_id: Optional[str],
        state: str,
        flipped: bool = False,
        accessory: Optional[str] = None,
        accessories=None,
    ) -> List[QPixmap]:
        """取某个状态的帧序列。找不到就逐级退回，保证主循环不会因为
        新加了一个还没画帧的状态而崩掉。退回顺序：这个角色的 idle →
        这个角色的第一个形态 → 默认角色。

        ``accessory`` / ``accessories`` 是此刻戴着的（一件、一串，或者 ``{位置: id}``）。
        只有戴得上的帧才另画一份：整个状态都是趴着的（睡觉）不戴；这个角色一件也
        戴不上（没登记落点、没有画法）、或者没有这些配饰，就是和不传一样的帧。
        """
        worn = worn_ids(accessory, accessories)
        for key in _chain(character_id, variant_id, state):
            base = self._base(key)
            if base is None:
                continue
            if worn:
                with_accessory = self._accessory_frames(key, worn)
                if with_accessory is not None:
                    return with_accessory[1 if flipped else 0]
            return base[1 if flipped else 0]
        return []

    def gaze_frame(
        self,
        character_id: Optional[str],
        variant_id: Optional[str],
        state: str,
        frame_index: int,
        flipped: bool,
        gaze: Tuple[float, float],
        accessory: Optional[str] = None,
        accessories=None,
    ) -> Optional[QPixmap]:
        """某一帧的「眼神版」：眼珠朝 gaze 的方向偏一点。按需渲染并缓存。

        这个状态一帧都没有（退回之后也没有）就返回 None，调用方画基本帧。
        身上戴着的照戴（``accessory`` / ``accessories``，同 ``frames``）：不然它一看向
        鼠标，帽子就没了。这一身这个角色一件也戴不上时，就和不戴的时候一样画。
        """
        if not gaze or gaze == (0.0, 0.0):
            return None
        for key in _chain(character_id, variant_id, state):
            if self._base(key) is not None:
                break
        else:
            return None
        worn = worn_ids(accessory, accessories)
        if worn and self._accessory_frames(key, worn) is None:
            worn = ()
        cache_key = (*key, frame_index, bool(flipped), gaze[0], gaze[1], worn)
        hit = self._gaze.get(cache_key)
        if hit is not None:
            self._gaze.move_to_end(cache_key)
            return hit
        ch = find(key[0])
        poses = POSES.get(key[2])
        if ch is None or not poses:
            return None
        pose = dict(poses[frame_index % len(poses)])
        pose["gaze"] = gaze
        pm = render_frame(ch, key[1], pose, dpr=self.dpr, accessories=worn)
        if flipped:
            pm = pm.transformed(QTransform().scale(-1, 1), Qt.SmoothTransformation)
        self._gaze[cache_key] = pm
        while len(self._gaze) > GAZE_CACHE_MAX:
            self._gaze.popitem(last=False)  # 最久没看过的那个方向让出去
        return pm

    def drop_cached(self) -> None:
        """清掉按需渲染的那部分（换了角色、改了配色之后）。"""
        self._accessories.clear()
        self._gaze.clear()

    # ------------------------------------------------------------ 按需渲染
    def _base(self, key: Key) -> Optional[Flip]:
        """一组基本帧。(角色, 形态) 还没渲染就现在渲染——一只角色的全部状态一次画完，
        之后换状态就不用再等。不归这个精灵图库管的角色（没登记、形态不存在）返回 None。"""
        group = (key[0], key[1])
        if group in self._groups:
            self._groups.move_to_end(group)
            return self._frames.get(key)
        ch = find(key[0])
        if ch is None or key[0] not in self._ids or key[1] not in ch.variant_ids:
            return None
        self._render_group(ch, key[1])
        while len(self._groups) > GROUP_CACHE_MAX:
            self._drop_group(next(iter(self._groups)))  # 最久没用的那一组让出内存
        return self._frames.get(key)

    def _render_group(self, ch: Character, variant_id: str) -> None:
        """渲染一只角色的一个形态在所有状态下的帧（连同面向左的镜像）。"""
        for state, poses in POSES.items():
            normal = [render_frame(ch, variant_id, pose, dpr=self.dpr) for pose in poses]
            self._frames[(ch.id, variant_id, state)] = (normal, _mirrored(normal))
        self._groups[(ch.id, variant_id)] = None
        self._groups.move_to_end((ch.id, variant_id))

    def _drop_group(self, group: Group) -> None:
        """让出一组基本帧，连戴着配饰、带着眼神的那几版一起。"""
        self._groups.pop(group, None)
        for cache in (self._frames, self._accessories, self._gaze):
            for key in [key for key in cache if key[:2] == group]:
                del cache[key]

    def _accessory_frames(self, key: Key, worn: Worn) -> Optional[Flip]:
        """给一组已有的基本帧戴上这一身配饰。只在第一次用到时渲染，之后留着（太久没用会让出去）。

        ``worn`` 是 ``worn_ids`` 理好的那一身（按画的先后）。这个角色一件也戴不上、
        或者整个状态都是趴着的，返回 None：用基本帧就行，不白画一份。
        """
        ch = find(key[0])
        if ch is None:
            return None
        cache_key = (key[0], key[1], key[2], worn)
        hit = self._accessories.get(cache_key)
        if hit is not None:
            self._accessories.move_to_end(cache_key)
            return hit
        poses = POSES.get(key[2]) or POSES["idle"]
        standing = next((pose for pose in poses if not pose["lying"]), None)
        if standing is None:
            return None  # 整个状态都是趴着的（睡觉）：睡着不戴帽子，用基本帧
        if not worn_items(ch, key[1], standing, accessories=worn):
            return None  # 这一身它一件也戴不上（没登记落点、没有画法）：和不戴一样
        normal = [
            render_frame(
                ch, key[1], pose, dpr=self.dpr, accessories=None if pose["lying"] else worn
            )
            for pose in poses
        ]
        hit = (normal, _mirrored(normal))
        self._accessories[cache_key] = hit
        while len(self._accessories) > ACCESSORY_CACHE_MAX:
            self._accessories.popitem(last=False)
        return hit


def _chain(character_id, variant_id, state) -> Tuple[Key, ...]:
    """退回顺序：(角色, 形态, 状态) → (角色, 形态, idle) → (角色, 第一个形态, 状态)
    → (角色, 第一个形态, idle) → 默认角色的第一个形态的 状态 → 它的 idle。"""
    ch = find(character_id) or default_character()
    first = ch.variant_ids[0]
    fallback = default_character()
    return (
        (character_id, variant_id, state),
        (character_id, variant_id, "idle"),
        (ch.id, first, state),
        (ch.id, first, "idle"),
        (fallback.id, fallback.variant_ids[0], state),
        (fallback.id, fallback.variant_ids[0], "idle"),
    )


_banks: Dict[float, SpriteBank] = {}


def sprites(dpr: Optional[float] = None) -> SpriteBank:
    """全局精灵图缓存，按设备像素比各存一份。必须在 QApplication 创建之后调用
    （QPixmap 需要 QGuiApplication）。不传 ``dpr`` 用默认的 2 倍。

    用到才渲染：第一次取谁的帧，才渲染谁那一只；太久没用的角色会让出内存。"""
    scale = round(max(1.0, float(SCALE if dpr is None else dpr)), 2)
    bank = _banks.get(scale)
    if bank is None:
        bank = SpriteBank(dpr=scale)
        _banks[scale] = bank
    return bank


def rebuild_sprites() -> SpriteBank:
    """重建缓存。登记了新角色、或改了配色和姿态表之后调用。"""
    _banks.clear()
    return sprites()

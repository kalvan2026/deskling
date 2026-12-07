"""精灵图缓存。

每帧只渲染一次，之后主循环只做 drawPixmap，不在每帧里重画矢量图。
面向左的帧由面向右的帧水平镜像得到。

启动时渲染的是「基本帧」：每个角色、形态、状态的每一帧。另外两类帧按需
渲染、用到才花时间，启动不受影响：

- **配饰帧**（节日帽子）：第一个节日的第一帧才渲染，渲染一次就一直留着；
- **眼神帧**（发呆时眼珠朝鼠标偏一点）：组合太多，只缓存最近用过的几十张。
"""

from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Tuple

from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QPixmap, QTransform

from deskling.characters import default as default_character
from deskling.characters import find
from deskling.characters import registered as all_characters
from deskling.characters.base import Character
from deskling.layout import SH, SW
from deskling.render.compose import draw_pet
from deskling.render.poses import POSES

SCALE = 2  # 默认渲染倍率（逻辑像素 → 位图像素）

# 眼神帧最多缓存这么多张。一张 2 倍图大约 300KB，64 张不到 20MB；
# 鼠标满屏乱飞时也只是偶尔多渲染一张，不会越积越多。
GAZE_CACHE_MAX = 64

Key = Tuple[str, str, str]  # (角色 id, 形态 id, 状态名)
Flip = Tuple[List[QPixmap], List[QPixmap]]  # [面向右, 面向左]


def render_frame(
    character: Character,
    variant: str,
    pose: dict,
    dpr: float = SCALE,
    accessory: Optional[str] = None,
) -> QPixmap:
    """渲染一帧到位图。需要在 QApplication 创建之后调用。

    ``dpr`` 是设备像素比：屏幕是 125% / 150% 缩放时就按 1.25 / 1.5 渲染，
    边缘才清楚。``pose`` 里可以带 ``gaze=(dx, dy)`` 让眼珠偏移。
    """
    scale = max(1.0, float(dpr))
    pm = QPixmap(int(round(SW * scale)), int(round(SH * scale)))
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(scale, scale)
    draw_pet(p, character, pose, variant, accessory=accessory)
    p.end()
    pm.setDevicePixelRatio(scale)
    return pm


class SpriteBank:
    """一个设备像素比下的所有基本帧。只读，构建后可以随意共享。"""

    def __init__(self, frames: Dict[Key, Flip], dpr: float = SCALE) -> None:
        self._frames = frames
        self.dpr = max(1.0, float(dpr))
        self._accessories: Dict[Tuple[str, str, str, str], Flip] = {}
        self._gaze: Dict[Tuple, QPixmap] = {}

    @classmethod
    def build(
        cls, characters: Optional[Iterable[Character]] = None, dpr: float = SCALE
    ) -> SpriteBank:
        scale = max(1.0, float(dpr))
        characters = all_characters() if characters is None else characters
        frames: Dict[Key, Flip] = {}
        mirror = QTransform().scale(-1, 1)
        for ch in characters:
            for v in ch.variants:
                for state, poses in POSES.items():
                    normal = [render_frame(ch, v.id, pose, dpr=scale) for pose in poses]
                    flipped = [pm.transformed(mirror, Qt.SmoothTransformation) for pm in normal]
                    frames[(ch.id, v.id, state)] = (normal, flipped)
        return cls(frames, dpr=scale)

    def __len__(self) -> int:
        return len(self._frames)

    def states(self) -> Tuple[str, ...]:
        return tuple(sorted({key[2] for key in self._frames}))

    # ------------------------------------------------------------ 取帧
    def frames(
        self,
        character_id: Optional[str],
        variant_id: Optional[str],
        state: str,
        flipped: bool = False,
        accessory: Optional[str] = None,
    ) -> List[QPixmap]:
        """取某个状态的帧序列。找不到就逐级退回，保证主循环不会因为
        新加了一个还没画帧的状态而崩掉。退回顺序：这个角色的 idle →
        这个角色的第一个形态 → 默认角色。

        ``accessory`` 是节日配饰。只有登记了帽子落点的角色、站着的帧才戴；
        戴不上（或者没有这个配饰）就是和不传一样的帧。
        """
        for key in _chain(character_id, variant_id, state):
            base = self._frames.get(key)
            if base is None:
                continue
            if accessory:
                with_hat = self._accessory_frames(key, accessory)
                if with_hat is not None:
                    return with_hat[1 if flipped else 0]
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
    ) -> Optional[QPixmap]:
        """某一帧的「眼神版」：眼珠朝 gaze 的方向偏一点。按需渲染并缓存。

        这个状态一帧都没有（退回之后也没有）就返回 None，调用方画基本帧。
        """
        if not gaze or gaze == (0.0, 0.0):
            return None
        for key in _chain(character_id, variant_id, state):
            if key in self._frames:
                break
        else:
            return None
        cache_key = (*key, frame_index, bool(flipped), gaze[0], gaze[1])
        hit = self._gaze.get(cache_key)
        if hit is not None:
            return hit
        ch = find(key[0])
        poses = POSES.get(key[2])
        if ch is None or not poses:
            return None
        pose = dict(poses[frame_index % len(poses)])
        pose["gaze"] = gaze
        pm = render_frame(ch, key[1], pose, dpr=self.dpr)
        if flipped:
            pm = pm.transformed(QTransform().scale(-1, 1), Qt.SmoothTransformation)
        if len(self._gaze) >= GAZE_CACHE_MAX:
            self._gaze.clear()  # 简单粗暴：满了就全清，反正只有几十张
        self._gaze[cache_key] = pm
        return pm

    def drop_cached(self) -> None:
        """清掉按需渲染的那部分（换了角色、改了配色之后）。"""
        self._accessories.clear()
        self._gaze.clear()

    def _accessory_frames(self, key: Key, accessory: str) -> Optional[Flip]:
        """给一组已有的基本帧戴上配饰。只在第一次用到时渲染，之后一直留着。"""
        ch = find(key[0])
        if ch is None or ch.hat_anchor is None:
            return None  # 这个角色没登记帽子戴在哪：不戴
        cache_key = (key[0], key[1], key[2], accessory)
        hit = self._accessories.get(cache_key)
        if hit is not None:
            return hit
        poses = POSES.get(key[2]) or POSES["idle"]
        if all(pose["lying"] for pose in poses):
            return None  # 整个状态都是趴着的（睡觉）：睡着不戴帽子，用基本帧
        mirror = QTransform().scale(-1, 1)
        normal = [
            render_frame(
                ch, key[1], pose, dpr=self.dpr, accessory=None if pose["lying"] else accessory
            )
            for pose in poses
        ]
        flipped = [pm.transformed(mirror, Qt.SmoothTransformation) for pm in normal]
        hit = (normal, flipped)
        self._accessories[cache_key] = hit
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
    （QPixmap 需要 QGuiApplication）。不传 ``dpr`` 用默认的 2 倍。"""
    scale = round(max(1.0, float(SCALE if dpr is None else dpr)), 2)
    bank = _banks.get(scale)
    if bank is None:
        bank = SpriteBank.build(dpr=scale)
        _banks[scale] = bank
    return bank


def rebuild_sprites() -> SpriteBank:
    """重建缓存。登记了新角色、或改了配色和姿态表之后调用。"""
    _banks.clear()
    return sprites()

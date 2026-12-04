"""精灵图缓存。

每帧在启动时渲染一次，之后主循环只做 drawPixmap，不在每帧里重画矢量图。
面向左的帧由面向右的帧水平镜像得到。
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

SCALE = 2  # 渲染倍率（逻辑像素 → 位图像素）

Key = Tuple[str, str, str]  # (角色 id, 形态 id, 状态名)
Flip = Tuple[List[QPixmap], List[QPixmap]]  # [面向右, 面向左]


def render_frame(character: Character, variant: str, pose: dict) -> QPixmap:
    """渲染一帧到位图。需要在 QApplication 创建之后调用。"""
    pm = QPixmap(SW * SCALE, SH * SCALE)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(SCALE, SCALE)
    draw_pet(p, character, pose, variant)
    p.end()
    pm.setDevicePixelRatio(SCALE)
    return pm


class SpriteBank:
    """所有角色、形态、状态的帧。只读，构建后可以随意共享。"""

    def __init__(self, frames: Dict[Key, Flip]) -> None:
        self._frames = frames

    @classmethod
    def build(cls, characters: Optional[Iterable[Character]] = None) -> SpriteBank:
        characters = all_characters() if characters is None else characters
        frames: Dict[Key, Flip] = {}
        mirror = QTransform().scale(-1, 1)
        for ch in characters:
            for v in ch.variants:
                for state, poses in POSES.items():
                    normal = [render_frame(ch, v.id, pose) for pose in poses]
                    flipped = [pm.transformed(mirror, Qt.SmoothTransformation) for pm in normal]
                    frames[(ch.id, v.id, state)] = (normal, flipped)
        return cls(frames)

    def __len__(self) -> int:
        return len(self._frames)

    def frames(
        self,
        character_id: Optional[str],
        variant_id: Optional[str],
        state: str,
        flipped: bool = False,
    ) -> List[QPixmap]:
        """取某个状态的帧序列。找不到就逐级退回，保证主循环不会因为
        新加了一个还没画帧的状态而崩掉。退回顺序：这个角色的 idle →
        这个角色的第一个形态 → 默认角色。"""
        ch = find(character_id) or default_character()
        first = ch.variant_ids[0]
        fallback = default_character()
        for key in (
            (character_id, variant_id, state),
            (character_id, variant_id, "idle"),
            (ch.id, first, state),
            (ch.id, first, "idle"),
            (fallback.id, fallback.variant_ids[0], state),
            (fallback.id, fallback.variant_ids[0], "idle"),
        ):
            hit = self._frames.get(key)
            if hit is not None:
                return hit[1 if flipped else 0]
        return []

    def states(self) -> Tuple[str, ...]:
        return tuple(sorted({key[2] for key in self._frames}))


_bank: Optional[SpriteBank] = None


def sprites() -> SpriteBank:
    """全局精灵图缓存。必须在 QApplication 创建之后调用（QPixmap 需要 QGuiApplication）。"""
    global _bank
    if _bank is None:
        _bank = SpriteBank.build()
    return _bank


def rebuild_sprites() -> SpriteBank:
    """重建缓存。登记了新角色、或改了配色和姿态表之后调用。"""
    global _bank
    _bank = SpriteBank.build()
    return _bank

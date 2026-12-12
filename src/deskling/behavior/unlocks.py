"""配饰怎么到手。

平时能挑的每一件都写着一个条件（``characters/accessories.py`` 的 ``Unlock``）：一直都有、
熟到某一级、头一回做成一件事、陪它过过某个节、看过某一段剧情。规矩只有一条：
**只有往上走的一边**。有了就不会再没有，不看连续天数，没有倒计时，到手了也不单独
冒一句「你解锁了什么」——想知道怎么来，打开衣柜，还没到手的那一格底下写着一句。

``Wardrobe`` 是跟着存档走的那一小段。条件满没满，平时看此刻的羁绊和节日记录就够了；
它只记下「有过、可此刻推不出来」的那几件：相处记录在隐私中心里清掉之后，已经到手的
配饰不跟着退回去。判定和记下是两回事：``satisfied`` 只看此刻，``is_unlocked`` 才算数。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping, Optional, Tuple

from deskling.characters.accessories import Accessory, Unlock


@dataclass
class Wardrobe:
    """有过、可此刻推不出来的那几件配饰的 id。"""

    granted: Tuple[str, ...] = ()

    def grant(self, accessory_id: str) -> bool:
        """记下「这一件它有过」。已经记着就是 False。"""
        accessory_id = str(accessory_id)
        if not accessory_id or accessory_id in self.granted:
            return False
        self.granted = (*self.granted, accessory_id)
        return True

    def to_dict(self) -> dict:
        return {"granted": list(self.granted)}

    @classmethod
    def from_dict(cls, data: Optional[Mapping]) -> Wardrobe:
        """从存档读。缺的、坏的都当没有——存档里没有这一段的老版本直接能读。"""
        if not isinstance(data, Mapping):
            return cls()
        raw = data.get("granted")
        kept = []
        for value in raw if isinstance(raw, (list, tuple)) else ():
            if isinstance(value, str) and value and value not in kept:
                kept.append(value)
        return cls(granted=tuple(kept))


def satisfied(
    unlock: Unlock,
    *,
    level: int,
    firsts: Iterable[str],
    visited: Iterable[str],
    seen: Iterable[str] = (),
) -> bool:
    """一个条件此刻满没满。``level`` 是现在的羁绊等级，``firsts`` 是做成过的「第一次」，
    ``visited`` 是陪它过过的节日，``seen`` 是看过的剧情片段。"""
    if unlock.always:
        return True
    if unlock.level:
        return int(level) >= int(unlock.level)
    if unlock.first:
        return unlock.first in tuple(firsts or ())
    if unlock.festival:
        return unlock.festival in tuple(visited or ())
    if unlock.story:
        return unlock.story in tuple(seen or ())
    return False


def _met(item: Accessory, level: int, firsts, visited, seen) -> bool:
    return satisfied(item.unlock, level=level, firsts=firsts, visited=visited, seen=seen)


def is_unlocked(
    item: Accessory,
    *,
    level: int,
    firsts: Iterable[str],
    visited: Iterable[str],
    seen: Iterable[str] = (),
    granted: Iterable[str] = (),
) -> bool:
    """这件此刻挑不挑得了：条件已经满了，或者记着它有过。"""
    return item.id in tuple(granted or ()) or _met(item, level, firsts, visited, seen)


def newly_granted(
    items: Iterable[Accessory],
    *,
    level: int,
    firsts: Iterable[str],
    visited: Iterable[str],
    seen: Iterable[str] = (),
    granted: Iterable[str] = (),
) -> Tuple[str, ...]:
    """这几件里条件刚满、还没记下的：该记进 ``Wardrobe`` 的那一些（一直都有的不算）。"""
    known = tuple(granted or ())
    return tuple(
        item.id
        for item in items
        if not item.unlock.always
        and item.id not in known
        and _met(item, level, firsts, visited, seen)
    )

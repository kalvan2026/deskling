"""收藏：它从屏幕边上叼回来的小东西。

一天最多叼一件，没叼过的优先。没有饥饿值，没有集齐奖励，也没有限时：
只是它想给你。东西的说明都是玩笑，图一乐。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Tuple


@dataclass(frozen=True)
class Trinket:
    id: str
    emoji: str
    zh: str
    en: str
    note_zh: str
    note_en: str

    def name(self, lang: str = "zh") -> str:
        return self.en if lang.startswith("en") else self.zh

    def note(self, lang: str = "zh") -> str:
        return self.note_en if lang.startswith("en") else self.note_zh


ITEMS: Tuple[Trinket, ...] = (
    Trinket(
        "bug",
        "🐛",
        "一只小虫",
        "A little bug",
        "它说是从代码里逃出来的，现已收编",
        "It says the bug escaped from the code; now in custody",
    ),
    Trinket(
        "leaf",
        "🍂",
        "一片落叶",
        "A fallen leaf",
        "今年秋天的，替你留一片",
        "One leaf from this autumn, kept for you",
    ),
    Trinket(
        "button",
        "🔘",
        "一颗纽扣",
        "A button",
        "四孔的，不知道是谁掉的",
        "Four holes. Somebody is missing it",
    ),
    Trinket(
        "paperclip",
        "📎",
        "一枚回形针",
        "A paperclip",
        "被掰成了歪歪扭扭的心形",
        "Bent into a lopsided heart",
    ),
    Trinket(
        "candy",
        "🍬",
        "一颗糖",
        "A candy",
        "橘子味的，它没舍得吃",
        "Orange flavour. It couldn't bear to eat it",
    ),
    Trinket(
        "feather",
        "🪶",
        "一根羽毛",
        "A feather",
        "它自己身上掉的，但它不承认",
        "Its own, probably. It denies everything",
    ),
    Trinket(
        "coin",
        "🪙",
        "一枚硬币",
        "A coin",
        "许过愿了，所以特别灵",
        "A wish was made on it, so it works",
    ),
    Trinket(
        "spring",
        "🌀",
        "一个小弹簧",
        "A tiny spring",
        "按一下能响一下午",
        "Press it once and it boings all afternoon",
    ),
    Trinket(
        "sticker",
        "⭐",
        "一张贴纸",
        "A sticker",
        "贴歪了，它说这样才好看",
        "On crooked. It says that's the style",
    ),
    Trinket(
        "marble",
        "🔮",
        "一颗玻璃珠",
        "A glass marble",
        "里面有一小片海",
        "There's a little piece of sea inside",
    ),
    Trinket(
        "peanut",
        "🥜",
        "一颗花生",
        "A peanut",
        "给屏幕外那位留的",
        "Saved for the one beyond the screen",
    ),
    Trinket(
        "stamp",
        "📮",
        "一张旧邮票",
        "An old stamp",
        "慢慢掉的，约好下次还",
        "Dropped by Slowly. To be returned next time",
    ),
)
BY_ID: Dict[str, Trinket] = {item.id: item for item in ITEMS}


def find_trinket(item_id: str) -> Optional[Trinket]:
    return BY_ID.get(item_id)


@dataclass
class Collection:
    """叼回来的东西：id → 什么时候叼回来的（本地时间的 ISO 写法）。"""

    items: Dict[str, str] = field(default_factory=dict)

    def has(self, item_id: str) -> bool:
        return item_id in self.items

    @property
    def count(self) -> int:
        return len(self.items)

    @property
    def full(self) -> bool:
        return all(item.id in self.items for item in ITEMS)

    def missing(self) -> Tuple[Trinket, ...]:
        return tuple(item for item in ITEMS if item.id not in self.items)

    def pick(self, rng: Any) -> Optional[Trinket]:
        """随机挑一件还没叼过的。都齐了返回 None。"""
        left = self.missing()
        if not left:
            return None
        return left[int(rng.random() * len(left))]

    def add(self, item_id: str, now: float) -> bool:
        """记下一件。已经有了的不重复记，返回是不是新收的。"""
        if item_id not in BY_ID or item_id in self.items:
            return False
        self.items[item_id] = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now))
        return True

    def trinkets(self) -> Tuple[Trinket, ...]:
        """按叼回来的先后排。"""
        return tuple(
            BY_ID[key]
            for key in sorted(self.items, key=lambda k: (self.items[k], k))
            if key in BY_ID
        )

    def to_dict(self) -> Dict[str, Any]:
        return {"items": dict(self.items)} if self.items else {}

    @classmethod
    def from_dict(cls, data: Any) -> Collection:
        out = cls()
        if isinstance(data, Mapping):
            raw = data.get("items", data)
            if isinstance(raw, Mapping):
                for key, value in raw.items():
                    if key in BY_ID and isinstance(value, str):
                        out.items[key] = value
        return out


def describe(count: int, lang: str = "zh") -> str:
    """收藏册标题旁的一句。不说「还差几件」。"""
    if lang.startswith("en"):
        return "It brought these back for you. No checklist, no deadline."
    return "这些都是它叼回来给你的。没有进度，也不着急。"


def recent_names(collection: Collection, lang: str = "zh", limit: int = 3) -> List[str]:
    """最近叼回来的几件的名字（给别处提一嘴用）。"""
    return [item.name(lang) for item in reversed(collection.trinkets()[-limit:])]

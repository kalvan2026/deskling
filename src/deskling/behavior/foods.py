"""投喂：每种角色爱吃什么。食物表是数据（``resources/foods.json``）。

没有饥饿值，也没有「必须喂」这回事：不喂它，什么都不会发生。喂了，它会有反应
（最喜欢、还行、不爱吃），羁绊涨一点点，仅此而已。一天最多吃几口，再喂它会摇头。

内置的表按角色分节；主目录下再放一份 ``foods.json`` 可以按角色、按食物覆盖。
第三方角色（资源包带来的）没有自己的表，就吃 ``_shared`` 里的那几样。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Tuple

log = logging.getLogger(__name__)

FOODS_FILE = "foods.json"
SHARED_MENU = "_shared"
TASTES = ("love", "ok", "no")  # 它爱不爱吃


@dataclass(frozen=True)
class Food:
    """一样能喂的东西。"""

    id: str
    emoji: str = ""
    zh: str = ""
    en: str = ""
    like: str = "ok"

    def label(self, lang: str = "zh") -> str:
        """名字：要的语言没写就用中文，中文也没写就用 id。"""
        if _is_en(lang) and self.en:
            return self.en
        return self.zh or self.id

    def pocket(self, lang: str = "zh") -> Tuple[str, str]:
        """(图标, 名字)，给右键菜单用。"""
        return self.emoji or "🍽️", self.label(lang)


def _is_en(lang: str) -> bool:
    return str(lang or "").lower().startswith("en")


def _parse(food_id: str, value: object) -> Optional[Food]:
    if not isinstance(value, Mapping):
        return None
    like = str(value.get("like") or "ok").strip().lower()
    return Food(
        id=food_id,
        emoji=str(value.get("emoji") or "").strip(),
        zh=str(value.get("zh") or food_id).strip(),
        en=str(value.get("en") or "").strip(),
        like=like if like in TASTES else "ok",
    )


def _read_table(path: Path) -> Dict[str, Dict[str, Food]]:
    """读一份食物表：``{角色 id: {食物 id: Food}}``。读不到、写坏了的条目跳过。"""
    out: Dict[str, Dict[str, Food]] = {}
    try:
        with open(str(path), encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return out
    except (OSError, ValueError) as e:
        log.warning("食物表读取失败（%s）: %s", path, e)
        return out
    if not isinstance(data, Mapping):
        log.warning("食物表顶层应该是对象: %s", path)
        return out
    for key, items in data.items():
        cid = str(key).strip()
        if cid.startswith("_") and cid != SHARED_MENU:
            continue  # 说明文字
        if not cid or not isinstance(items, Mapping):
            continue
        table = out.setdefault(cid, {})
        for fid, value in items.items():
            food = _parse(str(fid).strip(), value)
            if food is not None and food.id:
                table[food.id] = food
    return out


class FoodBook:
    """谁爱吃什么。只做查表，不记状态。"""

    def __init__(self, tables: Optional[Mapping[str, Mapping[str, Food]]] = None) -> None:
        self._tables: Dict[str, Dict[str, Food]] = {}
        for cid, items in (tables or {}).items():
            if isinstance(items, Mapping):
                # 不是食物的条目直接丢掉：表是别人给的，到它嘴里才炸就晚了
                self._tables[cid] = {
                    fid: food
                    for fid, food in items.items()
                    if isinstance(food, Food) and str(fid).strip()
                }

    def __len__(self) -> int:
        return len(self._tables)

    @classmethod
    def load(cls, home: Optional[Path] = None) -> FoodBook:
        """内置的表在前，主目录里的那份按角色、按食物覆盖。"""
        from deskling.core import paths

        merged: Dict[str, Dict[str, Food]] = {}
        sources = [paths.resource(FOODS_FILE)]
        if home is not None:
            sources.append(Path(home) / FOODS_FILE)
        for source in sources:
            for cid, items in _read_table(source).items():
                merged.setdefault(cid, {}).update(items)
        return cls(merged)

    def own_menu(self, character_id: str) -> Tuple[Food, ...]:
        """这个角色自己的那张表（没有就是空的）。"""
        return tuple(self._tables.get(character_id, {}).values())

    def shared_menu(self) -> Tuple[Food, ...]:
        return tuple(self._tables.get(SHARED_MENU, {}).values())

    def menu(self, character_id: str, lang: str = "zh") -> List[Tuple[str, str, str]]:
        """右键菜单「喂它」下面该列的几样：``[(id, 名字, 图标), …]``。
        角色有自己的表就只列它那几样；没有（资源包带来的角色）就列大家都吃的。"""
        foods = self.own_menu(character_id) or self.shared_menu()
        return [(food.id, food.label(lang), food.emoji) for food in foods]

    def find(self, character_id: str, food_id: str) -> Optional[Food]:
        """按 id 找一样能喂它的东西：先看它自己的表，再看大家都吃的。"""
        key = str(food_id or "").strip()
        if not key:
            return None
        table = self._tables.get(character_id, {})
        return table.get(key) or self._tables.get(SHARED_MENU, {}).get(key)


EMPTY_FOODS = FoodBook()

_book: Optional[FoodBook] = None


def food_book(home: Optional[Path] = None) -> FoodBook:
    """进程里共用的一份食物表（第一次用到时读；读不到就是空的，投喂项就不出现）。"""
    global _book
    if _book is None:
        try:
            _book = FoodBook.load(home)
        except Exception:  # 食物表是锦上添花，读不出来不该影响启动
            log.warning("食物表加载失败，这次运行里没有投喂", exc_info=True)
            _book = EMPTY_FOODS
    return _book


__all__ = ["Food", "FoodBook", "TASTES", "food_book"]

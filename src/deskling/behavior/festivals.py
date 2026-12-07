"""节日：按日期触发的节日表。节日是数据，不写在代码里。

内置的表在 ``resources/festivals.json``；主目录下再放一份 ``festivals.json``
可以覆盖同 id 的节日、或者加自己的（比如只过其中一个节）。

一个节日长这样::

    {
      "id": "winter_solstice",
      "name": "冬至",
      "start": "12-21", "end": "12-21",      // 月份-日期；跨年的区间也认
      "accessory": "santa_hat",              // 配饰（render/accessories.py 里有的）
      "effect": "snow",                      // 环境效果
      "lines": {"zh": ["今晚最长，我陪你"], "en": [...]}
    }

设置里可以一键关掉所有节日（``behavior.festivals_enabled``）。关了之后
这里所有查询都返回「什么都没有」：没有帽子，没有雪，没有台词，不留残留。
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Tuple

log = logging.getLogger(__name__)

FESTIVALS_FILE = "festivals.json"
ACCESSORIES = ("santa_hat",)  # 画得出来的配饰；表里写了别的名字会被忽略
EFFECTS = ("snow",)


def _is_en(lang: str) -> bool:
    return str(lang or "").lower().startswith("en")


def month_day(now: float) -> str:
    return time.strftime("%m-%d", time.localtime(now))


def in_window(today: str, start: str, end: str) -> bool:
    """今天在不在 ``start ~ end`` 里（含两端）。start 比 end 大的话是跨年的区间。"""
    if not start or not end:
        return False
    if start <= end:
        return start <= today <= end
    return today >= start or today <= end


@dataclass(frozen=True)
class Festival:
    id: str
    name: str
    start: str
    end: str
    accessory: Optional[str] = None
    effect: Optional[str] = None
    lines: Mapping[str, Tuple[str, ...]] = field(default_factory=dict)

    def lines_for(self, lang: str = "zh") -> Tuple[str, ...]:
        """这个节日的台词。要的语言没配就说中文的。"""
        if _is_en(lang):
            return self.lines.get("en") or self.lines.get("zh") or ()
        return self.lines.get("zh") or self.lines.get("en") or ()


def _parse_festival(item: object) -> Optional[Festival]:
    if not isinstance(item, Mapping):
        return None
    fid = str(item.get("id") or "").strip()
    if not fid:
        return None
    accessory = str(item.get("accessory")).strip() if item.get("accessory") else ""
    effect = str(item.get("effect")).strip() if item.get("effect") else ""
    lines: Dict[str, Tuple[str, ...]] = {}
    raw_lines = item.get("lines")
    if isinstance(raw_lines, Mapping):
        for lang, values in raw_lines.items():
            if isinstance(values, list):
                clean = tuple(str(v).strip() for v in values if str(v).strip())
                if clean:
                    lines[str(lang)] = clean
    return Festival(
        id=fid,
        name=str(item.get("name") or fid),
        start=str(item.get("start") or ""),
        end=str(item.get("end") or ""),
        accessory=accessory if accessory in ACCESSORIES else None,
        effect=effect if effect in EFFECTS else None,
        lines=lines,
    )


def _read_table(path: Path) -> Tuple[str, ...]:
    """读一份节日表。读不到、不是 JSON、不是对象，都当成空的并记一条日志。"""
    try:
        with open(str(path), encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return ()
    except (OSError, ValueError) as e:
        log.warning("节日表读取失败（%s）: %s", path, e)
        return ()
    if not isinstance(data, Mapping):
        log.warning("节日表顶层应该是对象: %s", path)
        return ()
    events = data.get("events")
    found = [f for f in (_parse_festival(item) for item in events or ()) if f is not None]
    return tuple(found)


class FestivalEngine:
    """按日期查今天过什么节、戴什么、说什么。"""

    def __init__(
        self,
        events: Optional[Tuple[Festival, ...]] = None,
        *,
        enabled: bool = True,
        home: Optional[Path] = None,
    ) -> None:
        self.enabled = bool(enabled)
        self._events: Tuple[Festival, ...] = ()
        self._greeted: Dict[str, str] = {}  # 节日 id -> 上次问候的日期
        if events is not None:
            self._events = tuple(events)
        else:
            self.reload(home)

    def reload(self, home: Optional[Path] = None) -> None:
        """重读节日表：内置的在前，主目录里的那份按 id 覆盖。"""
        from deskling.core import paths

        sources = [paths.resource(FESTIVALS_FILE)]
        if home is not None:
            sources.append(Path(home) / FESTIVALS_FILE)
        merged: Dict[str, Festival] = {}
        for source in sources:
            for festival in _read_table(source):
                merged[festival.id] = festival
        self._events = tuple(merged.values())

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)

    def active(self, now: float) -> Tuple[Festival, ...]:
        """今天生效的节日。节日关着的话永远是空的。"""
        if not self.enabled:
            return ()
        today = month_day(now)
        return tuple(ev for ev in self._events if in_window(today, ev.start, ev.end))

    def accessory(self, now: float) -> Optional[str]:
        for ev in self.active(now):
            if ev.accessory:
                return ev.accessory
        return None

    def effect(self, now: float) -> Optional[str]:
        for ev in self.active(now):
            if ev.effect:
                return ev.effect
        return None

    def lines(self, now: float, lang: str = "zh") -> List[str]:
        out: List[str] = []
        for ev in self.active(now):
            out.extend(ev.lines_for(lang))
        return out

    def take_greeting(self, now: float) -> Optional[Festival]:
        """今天还没打过招呼的第一个节日，取走并记下（一天只主动说一次节日话）。"""
        today = month_day(now)
        for ev in self.active(now):
            if ev.lines_for() and self._greeted.get(ev.id) != today:
                self._greeted[ev.id] = today
                return ev
        return None

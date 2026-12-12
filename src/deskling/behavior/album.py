"""回忆相册：把存档里已经记下的共同经历，摆上同一条时间线。

相册自己不记录任何事——每一条都来自别处已经有的数据：

- 领养那天（``adopted_at``）
- 陪伴统计里的各个第一次（``stats.days``）
- 它叼回来的每样东西（``collection``）
- 它记住的事（``memory``）
- 剧情里到手的纪念物（``story``，日期由纪念物所在片段的观看时刻反查）
- 一起过过的节日（``festivals`` 的问候记录）

这里只记两样自己的东西，都存在存档的 ``album`` 段::

    {"hidden": ["memory:m_12"],                       你删掉的条目，不再出现
     "snapshot": {"first:pats": {...}}}               里程碑的快照（见下）

**快照**：领养、六个第一次、一起过的节日，这三类是「只增不减」的里程碑——
陪伴统计只留最近几百天，节日的问候记录一年一覆盖，数据源漂走以后条目就不该漂。
所以这三类第一次进相册时把样子固化下来；别的类型（叼回来的、记住的事、纪念物）
跟着数据源走，源头删了条目就消失，和你在别处删掉它们是一个意思。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Mapping, Optional, Tuple

from deskling.behavior.story import Item as StoryItem
from deskling.behavior.story import Story

# 只增不减、要固化快照的三类条目 id 前缀
_SNAPSHOT_PREFIXES = ("adopt", "first:", "fest:")


def _day_of(stamp: str) -> str:
    """时间戳（ISO 或别的写法）里的日期部分；拿不出来就是空串。"""
    text = str(stamp or "").strip()[:10]
    return text if len(text) == 10 and text[4] == "-" else ""


def format_day(day: str, *, today=None) -> str:
    """把日子写成人话：「3月5日」；不是今年的带上年份。认不出来返回空串。

    界面上的相册、徽章、画像都用它；行为层（画像的描述文字）也用，所以住在这。
    """
    from datetime import date as _date

    from deskling.behavior.cards import MONTHS_EN
    from deskling.core import i18n

    text = str(day or "").strip()
    if len(text) != 10:
        return ""
    try:
        d = _date.fromisoformat(text)
    except ValueError:
        return ""
    today = today or _date.today()
    words = {"m": d.month, "mon": MONTHS_EN[d.month - 1], "d": d.day, "y": d.year}
    if d.year != today.year:
        return i18n.tr("album_day_year", **words)
    return i18n.tr("album_day", **words)


def _first_day(days: Mapping[str, object], attr: str) -> str:
    """从头找第一个 ``attr`` 大于 0 的日子。days 里的值是存档里的那一份（dict），
    运行时也可能碰到 DayStat 对象，两种都认。"""
    for key in sorted(days):
        value = days[key]
        number = value.get(attr, 0) if isinstance(value, Mapping) else getattr(value, attr, 0)
        try:
            if number > 0:
                return key
        except TypeError:
            continue
    return ""


@dataclass(frozen=True)
class AlbumEntry:
    """时间线上的一条：id 稳定（删除、快照都靠它），其余是拿来显示的。"""

    id: str
    day: str  # "YYYY-MM-DD"；不知道就是空串（排在最后）
    icon: str  # emoji
    title: str
    detail: str = ""

    def sort_key(self) -> Tuple[str, str]:
        return (0 if self.day else 1, self.day or self.id)

    def to_dict(self) -> Dict[str, str]:
        out = {"id": self.id, "day": self.day, "icon": self.icon, "title": self.title}
        if self.detail:
            out["detail"] = self.detail
        return out

    @classmethod
    def from_dict(cls, data: object) -> Optional[AlbumEntry]:
        if not isinstance(data, Mapping):
            return None
        eid = str(data.get("id") or "").strip()
        title = str(data.get("title") or "").strip()
        if not eid or not title:
            return None
        return cls(
            id=eid,
            day=_day_of(data.get("day")),
            icon=str(data.get("icon") or "").strip(),
            title=title,
            detail=str(data.get("detail") or "").strip(),
        )


@dataclass
class AlbumShelf:
    """相册自己的那一小份存档：删掉的条目、里程碑的快照。"""

    hidden: List[str] = field(default_factory=list)
    snapshot: Dict[str, AlbumEntry] = field(default_factory=dict)

    def hide(self, entry_id: str) -> bool:
        """删掉一条。已经删过返回 False。"""
        if entry_id in self.hidden:
            return False
        self.hidden.append(entry_id)
        return True

    def keep(self, entries: Iterable[AlbumEntry]) -> None:
        """把「只增不减」的里程碑固化下来：第一次见到的才记，记过的日子不跟着改。"""
        for entry in entries:
            if not entry.id.startswith(_SNAPSHOT_PREFIXES) or not entry.day:
                continue
            if entry.id in self.snapshot:
                continue
            self.snapshot[entry.id] = entry

    def entries_with_snapshots(self, live: List[AlbumEntry]) -> List[AlbumEntry]:
        """实时条目换成快照里的样子（有快照的以快照为准），合并去重。"""
        out: List[AlbumEntry] = []
        seen: set = set()
        for entry in live:
            entry = self.snapshot.get(entry.id, entry)
            if entry.id not in seen:
                out.append(entry)
                seen.add(entry.id)
        for entry in self.snapshot.values():
            if entry.id not in seen:  # 数据源漂走了，里程碑还在
                out.append(entry)
                seen.add(entry.id)
        return [e for e in out if e.id not in set(self.hidden)]

    def to_dict(self) -> Dict[str, object]:
        out: Dict[str, object] = {}
        if self.hidden:
            out["hidden"] = list(dict.fromkeys(self.hidden))
        if self.snapshot:
            out["snapshot"] = {k: v.to_dict() for k, v in sorted(self.snapshot.items())}
        return out

    @classmethod
    def from_dict(cls, data: object) -> AlbumShelf:
        shelf = cls()
        if not isinstance(data, Mapping):
            return shelf
        raw_hidden = data.get("hidden")
        if isinstance(raw_hidden, (list, tuple)):
            shelf.hidden = [str(x) for x in raw_hidden if isinstance(x, str) and x]
        raw_snap = data.get("snapshot")
        if isinstance(raw_snap, Mapping):
            for key, value in raw_snap.items():
                entry = AlbumEntry.from_dict(value)
                if entry is not None and entry.id == str(key):
                    shelf.snapshot[str(key)] = entry
        return shelf


def _is_en(lang: str) -> bool:
    return str(lang or "").lower().startswith("en")


# 六个第一次：stats.days 里的字段 → (条目 id 后缀, 图标, 中英标题)
_FIRSTS: Tuple[Tuple[str, str, str, str, str], ...] = (
    ("seconds", "first:seconds", "🌟", "第一次陪着你", "First time together"),
    ("pats", "first:pats", "✋", "第一次摸它", "First pat"),
    ("chats", "first:chats", "💬", "第一次聊天", "First chat"),
    ("pomodoros", "first:pomodoros", "🍅", "第一次一起专注", "First focus together"),
    ("feeds", "first:feeds", "🍡", "第一次喂它", "First treat"),
    ("night", "first:night", "🌙", "第一次熬夜相伴", "First late night"),
)

_MEMORY_ICONS = {"name": "👤", "preference": "⭐", "todo": "📌", "fact": "📝"}


def collect(
    state,
    *,
    stories: Tuple[Story, ...] = (),
    festival_names: Optional[Mapping[str, Tuple[str, str]]] = None,
    lang: str = "zh",
) -> List[AlbumEntry]:
    """把存档里已经有的经历聚合成时间线条目（按日期升序，没日期的排最后）。

    ``stories`` 用来反查纪念物是哪一段剧情送出的（日期取那一段的观看时刻）；
    ``festival_names`` 是节日 id -> (中文名, 英文名)，没有的节日用 id 本身。
    """
    is_en = _is_en(lang)
    entries: List[AlbumEntry] = []

    # 领养那天
    adopt_day = _day_of(state.adopted_at)
    if adopt_day:
        entries.append(
            AlbumEntry(
                id="adopt",
                day=adopt_day,
                icon="🐾",
                title="它来到你的屏幕" if not is_en else "It arrived on your screen",
            )
        )

    # 各个第一次
    stats = state.stats or {}
    days = stats.get("days") if isinstance(stats, Mapping) else None
    if isinstance(days, Mapping):
        for attr, suffix, icon, zh, en in _FIRSTS:
            day = _first_day(days, attr)
            if day:
                entries.append(AlbumEntry(id=suffix, day=day, icon=icon, title=en if is_en else zh))

    # 它叼回来的东西（存的是完整时刻，取日期部分）
    collection = state.collection or {}
    items = collection.get("items") if isinstance(collection, Mapping) else None
    if isinstance(items, Mapping):
        from deskling.behavior.collection import BY_ID

        for key in sorted(items, key=lambda k: str(items.get(k, ""))):
            trinket = BY_ID.get(str(key))
            if trinket is None:
                continue
            entries.append(
                AlbumEntry(
                    id=f"trinket:{trinket.id}",
                    day=_day_of(items.get(key)),
                    icon=trinket.emoji,
                    title=trinket.name(lang),
                    detail=trinket.note(lang),
                )
            )

    # 它记住的事
    memory = state.memory or {}
    raw_items = memory.get("items") if isinstance(memory, Mapping) else None
    if isinstance(raw_items, list):
        for raw in raw_items:
            if not isinstance(raw, Mapping):
                continue
            mid = str(raw.get("id") or "").strip()
            content = str(raw.get("content") or "").strip()
            if not mid or not content:
                continue
            kind = str(raw.get("kind") or "fact")
            entries.append(
                AlbumEntry(
                    id=f"memory:{mid}",
                    day=_memory_day(raw),
                    icon=_MEMORY_ICONS.get(kind, "📝"),
                    title=content[:24],
                    detail=(
                        "它记住了你的名字"
                        if kind == "name"
                        else "你说过喜欢的事"
                        if kind == "preference"
                        else "你叮嘱过的事"
                        if kind == "todo"
                        else "你告诉它的事"
                    )
                    if not is_en
                    else (
                        "Your name"
                        if kind == "name"
                        else "Something you like"
                        if kind == "preference"
                        else "Something to remember"
                        if kind == "todo"
                        else "Something you told it"
                    ),
                )
            )

    # 剧情里到手的纪念物：日期由「送出它的那一段」的观看时刻反查
    story_section = state.story or {}
    owned = story_section.get("items") if isinstance(story_section, Mapping) else None
    if isinstance(owned, (list, tuple)) and owned:
        seen_at = story_section.get("seen_at") if isinstance(story_section, Mapping) else None
        seen_map = seen_at if isinstance(seen_at, Mapping) else {}
        item_map: Dict[str, StoryItem] = {}
        giver: Dict[str, str] = {}
        for story in stories:
            for item_id, item in story.items.items():
                item_map[item_id] = item
            for beat in story.beats:
                for step in beat.steps:
                    if step.give:  # 这一步把纪念物递到你手里：日期取这一段的观看时刻
                        giver.setdefault(step.give, beat.id)
        for item_id in owned:
            item = item_map.get(str(item_id))
            if item is None:
                continue
            beat_id = giver.get(str(item_id), "")
            stamp = seen_map.get(beat_id, "") if beat_id else ""
            entries.append(
                AlbumEntry(
                    id=f"story-item:{item_id}",
                    day=_day_of(stamp),
                    icon=item.emoji or "🎁",
                    title=item.label(lang),
                    detail=("剧情里它送你的" if not is_en else "A gift from the story"),
                )
            )

    # 一起过过的节日（问候记录里有日子）
    festivals = state.festivals or {}
    greeted = festivals.get("greeted") if isinstance(festivals, Mapping) else None
    if isinstance(greeted, Mapping):
        names = festival_names or {}
        for event_id in sorted(greeted, key=lambda k: str(greeted.get(k, ""))):
            pair = names.get(event_id, ())
            name = pair[1] if is_en and len(pair) > 1 and pair[1] else pair[0] if pair else event_id
            entries.append(
                AlbumEntry(
                    id=f"fest:{event_id}",
                    day=_day_of(greeted.get(event_id)),
                    icon="🎉",
                    title=("一起过的" + name) if not is_en else name,
                )
            )

    entries.sort(key=lambda e: e.sort_key())
    return entries


def _memory_day(raw: Mapping) -> str:
    """记忆条目的日期：created_at 是秒数时间戳，转成本地日期。"""
    try:
        ts = float(raw.get("created_at"))
    except (TypeError, ValueError):
        return ""
    if ts <= 0:
        return ""
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def refresh(
    state,
    stories: Tuple[Story, ...] = (),
    *,
    lang: str = "zh",
    festival_names: Optional[Mapping[str, Tuple[str, str]]] = None,
) -> Tuple[List[AlbumEntry], AlbumShelf]:
    """聚合并更新快照，返回（要显示的条目, 相册段）。改过快照时由调用方存盘。"""
    shelf = AlbumShelf.from_dict(getattr(state, "album", None))
    live = collect(state, stories=stories, festival_names=festival_names, lang=lang)
    shelf.keep(live)
    return shelf.entries_with_snapshots(live), shelf

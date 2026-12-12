"""成就：一些不催人的小徽章。得了才知道，没有进度条，也没有稀有度。

判定只用**已经记下的数据**——羁绊的第一次和阶段、陪伴统计、收藏册、记忆、
节日的问候和赢来的小东西、剧情进度、领养时间——不为成就另记一套。
成就自己唯一记的东西是「哪些已经到了手」，存在存档的 ``achievements`` 段::

    {"got": {"night_owl": "2000-01-01", ...}}     成就 id -> 到手那天

没有这个记号的话，每次打开成就页都得从头再算一遍「给过没有」，气泡也会
一遍一遍地冒。到手那天记的是日期，页面上摆的是它。

不催人的三条底线：没有一个成就靠连续签到或者付费；到手时只冒一个安静的小气泡，
正忙着就等一等（等得了再说，不丢）；全部成就都可以在设置里关掉——关了就不再
判定、不再冒泡，已经到手的还摆在页面上。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, Iterable, List, Mapping, Optional, Tuple


@dataclass(frozen=True)
class Achievement:
    """一个徽章：id 稳定（到手记号、成就页都靠它）。"""

    id: str
    icon: str  # emoji
    name_zh: str
    name_en: str

    def name(self, lang: str = "zh") -> str:
        if str(lang or "").lower().startswith("en"):
            return self.name_en
        return self.name_zh


# 全部徽章。判定用的量写在 _evaluate 里，一条一行对着看。
ACHIEVEMENTS: Tuple[Achievement, ...] = (
    Achievement("night_owl", "🌙", "夜猫子同伴", "Night owl"),
    Achievement("night_long", "🌃", "长夜相伴", "Long nights"),
    Achievement("dawn", "🌅", "陪你到天亮", "Up till dawn"),
    Achievement("together_1d", "⏳", "相伴一天", "A day together"),
    Achievement("together_1w", "📅", "相伴一周", "A week together"),
    Achievement("together_1m", "🗓", "相伴一月", "A month together"),
    Achievement("days_100", "🌸", "一百天", "One hundred days"),
    Achievement("pats_100", "✋", "摸过一百下", "One hundred pats"),
    Achievement("pats_1000", "🫶", "摸过一千下", "A thousand pats"),
    Achievement("chats_100", "💬", "聊过一百轮", "A hundred chats"),
    Achievement("chats_500", "🗨", "聊过五百轮", "Five hundred chats"),
    Achievement("pomo_10", "🍅", "一起专注", "Focus together"),
    Achievement("pomo_100", "🧗", "专注成习惯", "Focus, habitually"),
    Achievement("feeds_10", "🍡", "小灶常客", "A regular at the snack"),
    Achievement("trinkets_3", "🧷", "小有收藏", "A small collection"),
    Achievement("trinkets_10", "📦", "收藏成堆", "A pile of trinkets"),
    Achievement("fest_3", "🎉", "一起过三节", "Three festivals"),
    Achievement("fest_10", "🏮", "逢节必在", "Never missed one"),
    Achievement("riddle_win", "🏆", "灯谜高手", "Riddle solver"),
    Achievement("spring_5", "🧧", "年货五样", "New Year goods"),
    Achievement("story_1", "📖", "第一个故事", "The first story"),
    Achievement("story_5", "📚", "故事听了五段", "Five stories"),
    Achievement("keepsake_1", "🎁", "收下一份心意", "A keepsake"),
    Achievement("memory_3", "📝", "记性好", "A good memory"),
    Achievement("memory_name", "👤", "知道你的名字", "Knows your name"),
    Achievement("bond_2", "🤝", "熟络起来", "Warmer"),
    Achievement("bond_5", "🫂", "老朋友", "Old friends"),
)

BY_ID: Dict[str, Achievement] = {a.id: a for a in ACHIEVEMENTS}


@dataclass
class Got:
    """到了手的徽章：id -> 到手那天。这是成就唯一记的东西。"""

    got: Dict[str, str] = field(default_factory=dict)

    def add(self, achievement_id: str, day: str) -> bool:
        """记一个到手。已经记过返回 False。日子要写不出来就不记——
        宁可下次再给一遍，也不摆一个没有来历的日期。"""
        if achievement_id in self.got:
            return False
        if not day:
            return False
        self.got[achievement_id] = day
        return True

    def to_dict(self) -> Dict[str, object]:
        return {"got": dict(sorted(self.got.items()))} if self.got else {}

    @classmethod
    def from_dict(cls, data: object) -> Got:
        out = cls()
        if not isinstance(data, Mapping):
            return out
        raw = data.get("got")
        if isinstance(raw, Mapping):
            for key, value in raw.items():
                aid = str(key).strip()
                day = str(value or "").strip()
                if aid in BY_ID and len(day) == 10 and day[4] == "-":
                    out.got[aid] = day
        return out


def _totals(stats) -> Dict[str, float]:  # noqa: ANN001
    """判定要用的几个总量，从陪伴统计拢一遍。stats 是运行时的 CompanionStats，
    它的 days 只留最近几百天——成就到手的记号不跟着裁（记下了就是有了）。"""

    def number(value, attr: str) -> float:
        v = getattr(value, attr, 0) or 0
        try:
            return float(v)
        except (TypeError, ValueError):
            return 0.0

    days = list(getattr(stats, "days", {}).values())
    return {
        "together_h": sum(number(d, "seconds") for d in days) / 3600.0,
        "pats": sum(number(d, "pats") for d in days),
        "chats": sum(number(d, "chats") for d in days),
        "pomos": sum(number(d, "pomodoros") for d in days),
        "feeds": sum(number(d, "feeds") for d in days),
        "night_h": sum(number(d, "night") for d in days) / 3600.0,
        "longest_night_h": max((number(d, "night") for d in days), default=0.0) / 3600.0,
    }


def _days_since(adopted_at: object, today: date) -> int:
    """领养起了多少个自然日。日子读不出来返回 0。"""
    text = str(adopted_at or "")[:10]
    try:
        return max(0, (today - date.fromisoformat(text)).days)
    except ValueError:
        return 0


def evaluate(
    *,
    stats,
    bond_level: int,
    trinkets: int,
    memories: Iterable[Mapping],
    festival_state,
    story_progress: Mapping,
    adopted_at: object,
    today: Optional[date] = None,
) -> Tuple[str, ...]:
    """此刻满足的全部徽章 id（不看作没看过到手记号，那由调用方减）。

    参数都是现成的本子：``stats`` 是陪伴统计（CompanionStats），``memories`` 是
    它记住的事（原样条目，看条数和有没有你的名字），``festival_state`` 是
    FestivalEngine（问候过的节、赢来的小东西从这里来），``story_progress`` 是
    剧情的进度（``StoryPlayer.progress()`` 的那份）。
    """
    today = today or date.today()
    t = _totals(stats)
    mem = [m for m in memories if isinstance(m, Mapping)]
    fest = festival_state.to_dict() if festival_state is not None else {}
    story_seen = story_progress.get("seen") if isinstance(story_progress, Mapping) else None
    story_items = story_progress.get("items") if isinstance(story_progress, Mapping) else None
    seen = len(story_seen) if isinstance(story_seen, (list, tuple)) else 0
    keepsakes = len(story_items) if isinstance(story_items, (list, tuple)) else 0

    out: List[str] = []
    if t["night_h"] >= 1:
        out.append("night_owl")
    if t["night_h"] >= 10:
        out.append("night_long")
    if t["longest_night_h"] >= 4:
        out.append("dawn")
    if t["together_h"] >= 24:
        out.append("together_1d")
    if t["together_h"] >= 24 * 7:
        out.append("together_1w")
    if t["together_h"] >= 24 * 30:
        out.append("together_1m")
    if _days_since(adopted_at, today) >= 100:
        out.append("days_100")
    if t["pats"] >= 100:
        out.append("pats_100")
    if t["pats"] >= 1000:
        out.append("pats_1000")
    if t["chats"] >= 100:
        out.append("chats_100")
    if t["chats"] >= 500:
        out.append("chats_500")
    if t["pomos"] >= 10:
        out.append("pomo_10")
    if t["pomos"] >= 100:
        out.append("pomo_100")
    if t["feeds"] >= 10:
        out.append("feeds_10")
    if trinkets >= 3:
        out.append("trinkets_3")
    if trinkets >= 10:
        out.append("trinkets_10")
    if len(fest.get("greeted") or ()) >= 3:
        out.append("fest_3")
    if len(fest.get("greeted") or ()) >= 10:
        out.append("fest_10")
    if len(fest.get("rewards") or ()) >= 1:
        out.append("riddle_win")
    if len(fest.get("spring_goods") or ()) >= 5:
        out.append("spring_5")
    if seen >= 1:
        out.append("story_1")
    if seen >= 5:
        out.append("story_5")
    if keepsakes >= 1:
        out.append("keepsake_1")
    if len(mem) >= 3:
        out.append("memory_3")
    if any(str(m.get("kind") or "") == "name" for m in mem):
        out.append("memory_name")
    if bond_level >= 2:
        out.append("bond_2")
    if bond_level >= 5:
        out.append("bond_5")
    return tuple(out)


def due(
    got: Got,
    *,
    stats,
    bond_level: int,
    trinkets: int,
    memories: Iterable[Mapping],
    festival_state,
    story_progress: Mapping,
    adopted_at: object,
    today: Optional[date] = None,
) -> Tuple[Tuple[str, str], ...]:
    """现在该发、还没发过的徽章：[(成就 id, 今天那一天), ...]。

    判定、减去已有的、配上日子，一次做完——调用方拿到手就能记档、冒泡。
    """
    today = today or date.today()
    day = time.strftime("%Y-%m-%d", today.timetuple())
    satisfied = evaluate(
        stats=stats,
        bond_level=bond_level,
        trinkets=trinkets,
        memories=memories,
        festival_state=festival_state,
        story_progress=story_progress,
        adopted_at=adopted_at,
        today=today,
    )
    return tuple((aid, day) for aid in satisfied if aid not in got.got)


__all__ = ["ACHIEVEMENTS", "BY_ID", "Achievement", "Got", "due", "evaluate"]
